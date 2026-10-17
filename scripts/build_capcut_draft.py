#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
一手 AI 日报 · 新闻视频 → CapCut / 剪映 草稿 + 素材包（方案 2：流水线铺好，你在剪辑软件里换画面、套模板、导出）
══════════════════════════════════════════════════════════════════════════
吃下前三步的产物（每镜画面、配音、每镜 start/dur 与逐句 cues），生成一个 CapCut 能直接打开的草稿文件夹：

  视频轨   片头卡 → 每镜一张图（截图：按宽铺满、从页顶缓慢滚到页底；卡片 / 推文：缓慢推近 5%）→ 片尾停留；
           带 evidence 的截图镜头，第一段换成原文划亮视频片段 fx_NN.mp4（推近到原句 → 逐行划亮 → 其余淡化，
           fx_clips.py；素材包里有就用，缺了且本机装了 video_fx 的 Node 依赖就补渲，否则照旧放截图）
  音频轨   narration.mp3（整体延后片头时长）
  文本轨   逐句字幕（底部居中；样式你在 CapCut 里改一次存成预设即可）
  附件     subtitles.srt（CapCut「文本 → 本地字幕」可重导入）、broll_<date>.md（哪几镜建议换成官方演示片段 / AI 画面，
           附旁白与时长，方便你去 TapNow / 官方视频找素材）

草稿格式是逆向出来的、随版本变化；字段形状沿用 Occam Cut（videocut/backend/capcut.py）与 pyJianYingDraft：
  - 时间单位微秒；素材与片段解耦（片段只带 material_id）；图片素材 type=photo、duration 固定 3 小时；
  - 关键帧挂在片段的 common_keyframes：UNIFORM_SCALE（推近）、KFTypePositionY（下滚；1.0 = 半个画布高）。
剪映国内版 6+ 的草稿落盘加密，这里**只写入**明文草稿（它能打开并自行加密），不读回。

用法：
  python scripts/build_capcut_draft.py data/video_2026-10-07.json                 # → output/video/<date>/capcut/<草稿名>/
  python scripts/build_capcut_draft.py data/video_...json --install               # 顺手复制进 CapCut 的草稿目录（自动找）
  python scripts/build_capcut_draft.py data/video_...json --install --capcut-dir "~/Movies/CapCut/User Data/Projects/com.lveditor.draft"
  python scripts/build_capcut_draft.py data/video_...json --no-fx-render          # 原文划亮片段缺了也不在本机补渲（有就照用）
"""

import os
import sys
import json
import time
import uuid
import shutil
import struct
import argparse
import datetime

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE)
from brand import PRODUCT_ZH  # noqa: E402
from build_news_video import shot_windows, INTRO_SEC, TAIL_SEC, W, H  # noqa: E402
from video_beats import expand, media_entry  # noqa: E402
import fx_clips as FX  # noqa: E402

US = 1_000_000
PHOTO_DUR_US = 10_800_000_000           # CapCut 给图片素材的固定时长（3 小时）
DRAFT_VERSION = 360000
NEW_VERSION = os.environ.get("CAPCUT_NEW_VERSION") or "169.0.0"   # CapCut 8.4+ 自己写的值；读取时不按它拦
# 新版 CapCut（macOS 9.x 实测）草稿主文件叫 draft_info.json，老版叫 draft_content.json：两个都写，哪个版本都能认
DRAFT_FILES = ("draft_info.json", "draft_content.json")


def capcut_app_version():
    """装着的 CapCut 版本（Info.plist）；读不到用 CAPCUT_APP_VERSION 或 9.5.0。"""
    env = os.environ.get("CAPCUT_APP_VERSION")
    if env:
        return env
    for app in ("/Applications/CapCut.app", "/Applications/JianyingPro.app"):
        plist = os.path.join(app, "Contents", "Info.plist")
        if os.path.isfile(plist):
            try:
                import plistlib
                with open(plist, "rb") as f:
                    v = plistlib.load(f).get("CFBundleShortVersionString")
                if v:
                    return str(v)
            except Exception:
                pass
    return "9.5.0"


APP_VERSION = capcut_app_version()
ZOOM = 1.05
HOLD_SEC = 1.0                          # 长截图滚到底后停住
SUB_Y = -0.72                           # 字幕位置（半个画布高为 1）
SUB_SIZE = 7.0
CAPCUT_DIR_CANDIDATES = [
    "~/Movies/CapCut/User Data/Projects/com.lveditor.draft",
    "~/Library/Application Support/CapCut/User Data/Projects/com.lveditor.draft",
    "~/Movies/JianyingPro/User Data/Projects/com.lveditor.draft",
    "~/Library/Application Support/JianyingPro/User Data/Projects/com.lveditor.draft",
]
KIND_ZH = {"take": "判断", "hook": "开场", "chapter": "章节", "screenshot": "截图", "number": "数字", "quote": "引语", "outro": "收尾"}


# ─────────────────────────────────────────────────────────
# 小工具
# ─────────────────────────────────────────────────────────
def _uid():
    return str(uuid.uuid4()).upper()


def _us(sec):
    return int(round(float(sec) * US))


def png_size(path):
    """PNG 的宽高（IHDR），不依赖 PIL。读不出 → (1920, 1080)。"""
    try:
        with open(path, "rb") as f:
            head = f.read(24)
        if head[:8] == b"\x89PNG\r\n\x1a\n" and head[12:16] == b"IHDR":
            w, h = struct.unpack(">II", head[16:24])
            return int(w), int(h)
    except OSError:
        pass
    return W, H


def _timerange(start_us, dur_us):
    return {"start": int(start_us), "duration": int(dur_us)}


def _platform():
    return {"app_id": 359289, "app_source": "lv", "app_version": APP_VERSION, "device_id": "",
            "hard_disk_id": "", "mac_address": "", "os": "mac", "os_version": ""}


def _crop():
    return {"upper_left_x": 0.0, "upper_left_y": 0.0, "upper_right_x": 1.0, "upper_right_y": 0.0,
            "lower_left_x": 0.0, "lower_left_y": 1.0, "lower_right_x": 1.0, "lower_right_y": 1.0}


# ─────────────────────────────────────────────────────────
# 素材
# ─────────────────────────────────────────────────────────
def photo_material(path, w, h, name):
    mid = _uid()
    return mid, {
        "audio_fade": None, "category_id": "", "category_name": "local", "check_flag": 63487,
        "crop": _crop(), "crop_ratio": "free", "crop_scale": 1.0, "duration": PHOTO_DUR_US,
        "height": int(h), "width": int(w), "id": mid, "local_material_id": "", "material_id": mid,
        "material_name": str(name)[:120], "media_path": "", "path": str(path), "type": "photo",
        "has_audio": False, "is_ai_generate_content": False, "is_unified_beauty_mode": False,
        "reverse_path": "", "reverse_intensifies_audio_path": "", "source": 0, "source_platform": 0,
        "aigc_type": "none", "audio_fade_in": None, "audio_fade_out": None,
    }


def video_material(path, w, h, dur_us, name):
    """视频素材（原文划亮片段 fx_NN.mp4）：字段同图片素材，type=video、duration 是真实时长、无音轨。
    形状沿用 Occam Cut 已在 CapCut 实测能打开的视频素材。"""
    mid, m = photo_material(path, w, h, name)
    m.update({"type": "video", "duration": int(dur_us), "has_audio": False})
    return mid, m


def audio_material(path, dur_us, name):
    mid = _uid()
    return mid, {
        "id": mid, "music_id": _uid(), "type": "extract_music", "name": str(name)[:120], "path": str(path),
        "duration": int(dur_us), "category_id": "", "category_name": "local", "check_flag": 1,
        "copyright_limit_type": "none", "effect_id": "", "formula_id": "", "intensifies_path": "",
        "is_ai_clone_tone": False, "is_text_edit_overdub": False, "is_ugc": False, "local_material_id": "",
        "query": "", "request_id": "", "resource_id": "", "search_id": "", "source_from": "",
        "source_platform": 0, "team_id": "", "text_id": "", "tone_category_id": "", "tone_category_name": "",
        "tone_effect_id": "", "tone_effect_name": "", "tone_platform": "", "tone_second_category_id": "",
        "tone_second_category_name": "", "tone_speaker": "", "tone_type": "", "video_id": "", "wave_points": [],
    }


def _speed():
    sid = _uid()
    return sid, {"curve_speed": None, "id": sid, "mode": 0, "speed": 1.0, "type": "speed"}


def _canvas():
    cid = _uid()
    return cid, {"id": cid, "type": "canvas_color", "album_image": "", "blur": 0.0, "color": "", "image": "",
                 "image_id": "", "image_name": "", "source_platform": 0, "team_id": ""}


def _sound_mapping():
    sid = _uid()
    return sid, {"id": sid, "type": "none", "audio_channel_mapping": 0, "is_config_open": False, "config_open": False}


def _vocal_separation():
    vid = _uid()
    return vid, {"id": vid, "type": "vocal_separation", "choice": 0, "production_path": "", "removed_sounds": [], "time_range": None}


def _utf16_len(s):
    return len(s.encode("utf-16-le")) // 2


def text_material(text, size=SUB_SIZE):
    mid = _uid()
    content = json.dumps({"text": text, "styles": [{
        "range": [0, _utf16_len(text)], "size": size, "bold": True, "italic": False, "underline": False,
        "fill": {"alpha": 1.0, "content": {"render_type": "solid", "solid": {"alpha": 1.0, "color": [1.0, 1.0, 1.0]}}},
        "strokes": [{"content": {"render_type": "solid", "solid": {"alpha": 1.0, "color": [0.0, 0.0, 0.0]}}, "width": 0.06}],
        "font": {"id": "", "path": ""}, "useLetterColor": False}]}, ensure_ascii=False)
    return mid, {
        "id": mid, "content": content, "type": "subtitle", "typesetting": 0, "alignment": 1, "letter_spacing": 0.0,
        "line_spacing": 0.02, "line_feed": 1, "line_max_width": 0.82, "force_apply_line_max_width": False,
        "check_flag": 7, "global_alpha": 1.0, "font_size": size, "font_name": "", "font_path": "", "font_id": "",
        "font_resource_id": "", "font_title": "none", "text_color": "#FFFFFF", "text_alignment": 1,
        "text_to_audio_ids": [], "add_type": 0, "is_rich_text": False, "background_color": "", "background_alpha": 1.0,
        "has_shadow": False, "border_color": "", "border_width": 0.08, "border_alpha": 1.0, "shadow_color": "",
        "underline": False, "bold_width": 0.0, "italic_degree": 0, "ktv_color": "", "fixed_width": -1.0, "fixed_height": -1.0,
    }


# ─────────────────────────────────────────────────────────
# 片段 + 关键帧
# ─────────────────────────────────────────────────────────
def _clip(scale=1.0, y=0.0):
    return {"alpha": 1.0, "flip": {"horizontal": False, "vertical": False}, "rotation": 0.0,
            "scale": {"x": float(scale), "y": float(scale)}, "transform": {"x": 0.0, "y": float(y)}}


def _keyframes(prop, points):
    """points: [(time_offset_us, value)] → CapCut 的关键帧列表。"""
    return {"id": _uid(), "property_type": prop, "material_id": "",
            "keyframe_list": [{"id": _uid(), "time_offset": int(t), "values": [float(v)], "curveType": "Line",
                               "graphID": "", "left_control": {"x": 0.0, "y": 0.0}, "right_control": {"x": 0.0, "y": 0.0}}
                              for t, v in points]}


def _base_segment(material_id, target_us, dur_us, extra_refs, source):
    return {
        "id": _uid(), "material_id": material_id, "target_timerange": _timerange(target_us, dur_us),
        "source_timerange": (_timerange(*source) if source else None),
        "common_keyframes": [], "keyframe_refs": [], "extra_material_refs": list(extra_refs),
        "enable_adjust": True, "enable_color_correct_adjust": False, "enable_color_curves": True,
        "enable_color_match_adjust": False, "enable_color_wheels": True, "enable_lut": True,
        "enable_smart_color_adjust": False, "last_nonzero_volume": 1.0, "reverse": False, "track_attribute": 0,
        "track_render_index": 0, "visible": True, "speed": 1.0, "volume": 1.0, "is_tone_modify": False,
        "uniform_scale": {"on": True, "value": 1.0}, "render_index": 0, "group_id": "", "template_id": "",
        "template_scene": "default", "caption_info": None, "cartoon": False, "intensifies_audio": False,
        "is_placeholder": False, "is_loop": False, "lyric_keyframes": None,
        "responsive_layout": {"enable": False, "horizontal_pos_layout": 0, "size_layout": 0, "target_follow": "", "vertical_pos_layout": 0},
    }


def cover_clip(img_w, img_h):
    """叠层底图（这件事的来源截图 / 推文原图 / 配图）：CapCut 默认把图「适配」进画布，这里改成铺满画布、对齐顶部。
    返回 (scale, y)：适配时显示尺寸 (dw, dh)，铺满要再放大 max(W/dw, H/dh)；位置单位是半个画布高，顶部对齐 = 往下挪 (显示高-H)/H。"""
    if not (img_w and img_h):
        return 1.0, 0.0
    if img_w / img_h >= W / H:
        dw, dh = W, W * img_h / img_w
    else:
        dw, dh = H * img_w / img_h, H
    s = max(W / dw, H / dh)
    return s, -max(dh * s - H, 0) / H


def motion_for(win, img_w, img_h, dur_us):
    """(初始 clip, 关键帧列表)。长截图：按宽铺满画布、从页顶滚到页底（最后 HOLD_SEC 停住）；叠层底图：铺满画布、顶部对齐、推近；
    其它：推近 5%（zoom='out' 则拉远）。win 可带 scroll=(f0,f1)：这一段只滚整页路程的哪一截（镜内换画面后接着往下滚）。"""
    if win.get("image_kind") == "bg":
        s, y = cover_clip(img_w, img_h)
        if win.get("zoom") == "out":
            return _clip(s * ZOOM, y), [_keyframes("UNIFORM_SCALE", [(0, s * ZOOM), (dur_us, s)])]
        return _clip(s, y), [_keyframes("UNIFORM_SCALE", [(0, s), (dur_us, s * ZOOM)])]
    page = win.get("image_kind") == "page" and img_h > H + 40 and img_w
    scroll = win.get("scroll")
    if scroll is None and "scroll" not in win and page:
        scroll = (0.0, 1.0)
    if scroll is not None and page:
        # CapCut 默认把图「适配」进画布：高图按高适配，显示宽 = W*H/img_h。要铺满宽，scale = img_h/H；
        # 此时显示高 = img_h，可滚动距离 = img_h - H；位置单位是半个画布高，所以端点 = ±(img_h-H)/H。
        # 看页顶要把图往下挪（y 为负），再滚到页底（y 为正）。
        f0, f1 = scroll
        scale = img_h / H
        y = (img_h - H) / H
        y0, y1 = -y + 2 * y * f0, -y + 2 * y * f1
        hold = _us(HOLD_SEC) if (f1 >= 0.999 and dur_us > _us(3)) else 0
        return _clip(scale, y0), [_keyframes("KFTypePositionY", [(0, y0), (max(dur_us - hold, 1), y1), (dur_us, y1)])]
    if win.get("zoom") == "out":
        return _clip(ZOOM, 0.0), [_keyframes("UNIFORM_SCALE", [(0, ZOOM), (dur_us, 1.0)])]
    return _clip(1.0, 0.0), [_keyframes("UNIFORM_SCALE", [(0, 1.0), (dur_us, ZOOM)])]


def photo_segment(material_id, target_us, dur_us, extra_refs, clip, keyframes):
    seg = _base_segment(material_id, target_us, dur_us, extra_refs, source=(0, dur_us))
    seg["clip"] = clip
    seg["common_keyframes"] = keyframes
    seg["hdr_settings"] = {"intensity": 1.0, "mode": 1, "nits": 1000}
    return seg


def audio_segment(material_id, target_us, dur_us, extra_refs):
    seg = _base_segment(material_id, target_us, dur_us, extra_refs, source=(0, dur_us))
    return seg


def text_segment(material_id, target_us, dur_us):
    seg = _base_segment(material_id, target_us, dur_us, [], source=None)
    seg["clip"] = _clip(1.0, SUB_Y)
    return seg


# ─────────────────────────────────────────────────────────
# 组装
# ─────────────────────────────────────────────────────────
def _track(kind, segments):
    return {"id": _uid(), "type": kind, "attribute": 0, "flag": 0, "is_default_name": True, "name": "", "segments": segments}


def build_draft(sl, shots_dir, draft_dir, name, render_fx=True, fx_renderer=None):
    """返回 (draft_content, draft_meta_info, 已复制进草稿文件夹的文件名列表, B-roll 清单文本)。素材复制进 draft_dir，路径写绝对路径。
    原文划亮：带 evidence 的截图镜头，第一段放 fx_NN.mp4 视频素材（素材包里有且最新就用；render_fx=True 时缺了 / 过期了
    在本机装有 Node 依赖时补渲，fx_renderer 可注入测试替身）；拿不到就照旧放截图。"""
    if sl.get("intro_image") and not os.path.isfile(os.path.join(shots_dir, sl["intro_image"])):
        print("  提示：片头图不在，草稿不加片头", file=sys.stderr)
        sl = dict(sl, intro_image=None)          # 否则字幕 / 音轨会按「有片头」后移、视频轨却从 0 开始，整体错位
    wins, intro = shot_windows(sl)
    os.makedirs(draft_dir, exist_ok=True)
    copied = []

    def take(src_name):
        src = os.path.join(shots_dir, src_name)
        if not os.path.isfile(src):
            return ""
        dst = os.path.join(draft_dir, src_name)
        if src_name not in copied:               # 同一张图被多段用到只复制一次
            shutil.copy2(src, dst)
            copied.append(src_name)
        return os.path.abspath(dst)

    mats = {"videos": [], "audios": [], "texts": [], "speeds": [], "canvases": [], "sound_channel_mappings": [], "vocal_separations": []}
    vseg, aseg, tseg = [], [], []

    def add_photo(src_name, target_us, dur_us, win, label, track=None, static=False):
        path = take(src_name)
        if not path:
            return False
        w, h = png_size(path)
        mid, m = photo_material(path, w, h, label)
        sid, sm = _speed(); cid, cm = _canvas(); mm_id, mm = _sound_mapping(); vs_id, vs = _vocal_separation()
        mats["videos"].append(m); mats["speeds"].append(sm); mats["canvases"].append(cm)
        mats["sound_channel_mappings"].append(mm); mats["vocal_separations"].append(vs)
        clip, kfs = (_clip(1.0, 0.0), []) if static else motion_for(win, w, h, dur_us)
        (vseg if track is None else track).append(photo_segment(mid, target_us, dur_us, [sid, cid, mm_id, vs_id], clip, kfs))
        return True

    def add_video(src_name, target_us, dur_us, mat_us, label):
        """视频片段：原样铺满画布、不加关键帧；片段时长不超过素材时长（素材按帧向上取整，正常总是够长）。"""
        path = take(src_name)
        if not path:
            return False
        mid, m = video_material(path, W, H, mat_us, label)
        sid, sm = _speed(); cid, cm = _canvas(); mm_id, mm = _sound_mapping(); vs_id, vs = _vocal_separation()
        mats["videos"].append(m); mats["speeds"].append(sm); mats["canvases"].append(cm)
        mats["sound_channel_mappings"].append(mm); mats["vocal_separations"].append(vs)
        vseg.append(photo_segment(mid, target_us, min(dur_us, mat_us), [sid, cid, mm_id, vs_id], _clip(1.0, 0.0), []))
        return True

    t = 0
    if intro and sl.get("intro_image"):
        d = _us(INTRO_SEC)
        if add_photo(sl["intro_image"], 0, d, {"image_kind": "card"}, "片头"):
            t = d
    # 视频素材（story_<id>_vK.mp4）不排进时间线：复制进草稿文件夹、写进素材清单，由作者决定放哪一镜
    segs = expand(wins, sl, exists=lambda n: os.path.isfile(os.path.join(shots_dir, n)), videos=False)
    videos = story_videos(sl, shots_dir)
    for v in videos:
        take(v["file"])
    fx_ready = FX.ensure_clips(sl, segs, shots_dir, render=render_fx, renderer=fx_renderer,
                               log=lambda m: print(m, file=sys.stderr))
    base_us = t                                  # 片头之后；各段起点用分镜时间轴的绝对值，避免逐段取整的累计误差
    oseg, ov_start = [], None
    for i, g in enumerate(segs):
        st = _us(g["start"])
        en = _us(segs[i + 1]["start"]) if i + 1 < len(segs) else st + _us(g["dur"])
        label = f"{g['id']:02d}.{g['beat'] + 1} {KIND_ZH.get(g['kind'], g['kind'])}"
        fx = fx_ready.get(g["id"]) if g["beat"] == 0 else None
        if fx and add_video(fx["file"], st, en - st, _us(fx["dur_sec"]), label + " 原文划亮"):
            pass
        elif not (g.get("image") and add_photo(g["image"], st, en - st, g, label)):
            print(f"  提示：第 {g['id']} 镜没有画面文件，草稿里留空档", file=sys.stderr)
        if g["first"]:
            ov_start = st
        if g["last"] and g.get("overlay") and ov_start is not None:
            if not add_photo(g["overlay"], ov_start, en - ov_start, {}, f"{g['id']:02d} 文字层", track=oseg, static=True):
                print(f"  提示：第 {g['id']} 镜的文字层文件不在，草稿里没有叠层", file=sys.stderr)
    total = max([base_us] + [_us(g["start"]) + _us(g["dur"]) for g in segs])

    audio = sl.get("audio") or {}
    apath = take("narration.mp3") if audio else ""
    if apath:
        adur = _us(audio.get("duration_sec") or 0) or (total - _us(intro))
        amid, am = audio_material(apath, adur, "旁白")
        sid, sm = _speed()
        mats["audios"].append(am); mats["speeds"].append(sm)
        aseg.append(audio_segment(amid, _us(intro), min(adur, total - _us(intro)), [sid]))

    subs = []
    for s in sl.get("shots", []):
        for c in s.get("cues") or []:
            text = (c.get("text") or "").strip()
            if not text:
                continue
            st, du = _us(intro + c["start"]), _us(c["dur"])
            tmid, tm = text_material(text)
            mats["texts"].append(tm)
            tseg.append(text_segment(tmid, st, du))
            subs.append((st, du, text))

    tracks = [_track("video", vseg)]
    if oseg:
        tracks.append(_track("video", oseg))     # 文字叠层：压在画面轨上面，不想要可整段删掉
    if aseg:
        tracks.append(_track("audio", aseg))
    if tseg:
        tracks.append(_track("text", tseg))

    draft_id = _uid()
    now_us = int(time.time() * US)
    empty = {k: [] for k in ("stickers", "effects", "transitions", "material_animations", "audio_balances", "audio_effects",
                             "audio_fades", "beats", "drafts", "images", "log_color_wheels", "loudnesses", "manual_deformations",
                             "masks", "placeholders", "plugin_effects", "primary_framerates", "realtime_denoises", "shapes",
                             "smart_crops", "smart_relights", "text_templates", "time_marks", "videos_alpha", "color_curves",
                             "common_masks", "digital_humans", "filters", "green_screens", "hsl", "video_effects", "ai_translates", "flowers")}
    content = {
        "id": draft_id, "name": name[:120], "duration": total, "fps": 30.0,
        "canvas_config": {"width": W, "height": H, "ratio": "original"},
        "color_space": 0, "platform": _platform(), "last_modified_platform": _platform(),
        "version": DRAFT_VERSION, "new_version": NEW_VERSION,
        "free_render_index_mode_on": False, "render_index_track_mode_on": True,
        "extra_info": None, "cover": None, "create_time": 0, "update_time": 0, "keyframe_graph_list": [],
        "keyframes": {"adjusts": [], "audios": [], "effects": [], "filters": [], "handwrites": [], "stickers": [], "texts": [], "videos": []},
        "materials": dict(empty, **mats),
        "tracks": tracks,
        "config": {"adjust_max_index": 1, "attachment_info": [], "combination_max_index": 1, "export_range": None,
                   "extract_audio_last_index": 1, "lyrics_recognition_id": "", "lyrics_sync": True, "lyrics_taskinfo": [],
                   "maintrack_adsorb": True, "material_save_mode": 0, "original_sound_last_index": 1,
                   "record_audio_last_index": 1, "sticker_max_index": 1, "subtitle_recognition_id": "", "subtitle_sync": True,
                   "subtitle_taskinfo": [], "system_font_list": [], "video_mute": False, "zoom_info_params": None},
    }
    meta = {
        "draft_id": draft_id, "draft_name": name[:120], "draft_fold_path": os.path.abspath(draft_dir), "draft_root_path": "",
        "draft_timeline_materials_size": 0, "draft_removable_storage_device": "", "tm_draft_create": now_us,
        "tm_draft_modified": now_us, "tm_duration": total, "draft_cover": "", "draft_deeplink_url": "",
        "draft_is_ai_packaging_used": False, "draft_is_article_video_draft": False, "draft_type": "", "draft_materials": [],
        "draft_virtual_store": [],
        "draft_enterprise_info": {"draft_enterprise_extra": "", "draft_enterprise_id": "", "draft_enterprise_name": "", "enterprise_material": []},
    }
    return content, meta, copied, broll_list(sl, wins, intro, fx_ready, videos), subs


def story_videos(sl, shots_dir):
    """每件事的视频素材：[{story, file, dur_sec, src}]，只收文件真在的。"""
    out = []
    for st in sl.get("stories") or []:
        for m in st.get("media") or []:
            e = media_entry(m)
            if e and e["kind"] == "video" and os.path.isfile(os.path.join(shots_dir, e["file"])):
                out.append({"story": st.get("id"), "title": st.get("title", ""), "file": e["file"], "dur_sec": e["dur_sec"],
                            "src": (m.get("src") if isinstance(m, dict) else "") or ""})
    return out


def _srt_time(us):
    ms = int(us // 1000)
    return f"{ms // 3600000:02d}:{ms % 3600000 // 60000:02d}:{ms % 60000 // 1000:02d},{ms % 1000:03d}"


def build_srt(subs):
    return "\n".join(f"{i}\n{_srt_time(st)} --> {_srt_time(st + du)}\n{text}\n" for i, (st, du, text) in enumerate(subs, 1))


def _mmss(sec):
    sec = int(round(sec))
    return f"{sec // 60:02d}:{sec % 60:02d}"


def broll_list(sl, wins, intro, fx_ready=None, videos=None):
    """给你换画面用的清单：每镜时间、类型、旁白，哪些建议换成官方演示片段 / AI 概念画面。
    fx_ready：{镜头号: 划亮片段}，这些镜头注明开头是原文划亮片段与划的是哪句。
    videos：流水线自动截下的视频素材（已复制进草稿文件夹、没上时间线），列在清单开头。"""
    fx_ready = fx_ready or {}
    stories = {s["id"]: s for s in sl.get("stories") or []}
    byid = {s["id"]: s for s in sl.get("shots") or []}
    lines = [f"# B-roll 清单 · {sl.get('date')} · {sl.get('headline', '')}", "",
             f"草稿时间线：片头 {INTRO_SEC:.1f}s → {len(wins)} 镜 → 片尾停 {TAIL_SEC:.1f}s。下面每镜给出草稿里的时间段、现在的画面和建议。",
             "「建议换」的镜头优先用来源方的官方演示片段（5~15 秒、静音、标出处），其次用 AI 生成的抽象概念画面（不冒充新闻画面）。", ""]
    if videos:
        lines += ["## 视频素材（已在草稿文件夹里，没上时间线；拖到对应镜头上即可）"]
        lines += [f"- {v['file']} · {v['dur_sec']:.0f}s · {v['title'] or v['story']}" + (f" · {v['src']}" if v["src"] else "") for v in videos]
        lines.append("")
    for w in wins:
        s = byid.get(w["id"], {})
        st = _mmss(w["start"]); en = _mmss(w["start"] + w["dur"])
        kind = KIND_ZH.get(w["kind"], w["kind"])
        story = stories.get(s.get("story") or "", {})
        src = f"{story.get('source', '')} {story.get('url', '')}".strip()
        b = s.get("broll")
        if b == "官方演示":
            advice = "建议换：找这条来源的官方演示视频 / 产品页动图截 5~15 秒（静音、标出处）；没有就保留截图下滚。"
        elif b == "概念画面":
            advice = "建议换：用下面的提示词生成一段抽象 AI 画面（无文字、无真实人物与品牌）。"
        elif b == "保留":
            advice = "保留现在的画面。"
        elif w["kind"] == "screenshot":
            advice = "可换：找这条来源的官方演示视频截 5~15 秒；没有就保留截图下滚。"
        elif w["kind"] in ("quote", "number"):
            advice = "可换：AI 概念画面（抽象、不出现真实人物/品牌），或保留卡片。"
        else:
            advice = "保留卡片。"
        lines += [f"## {w['id']:02d} · {kind} · {st}–{en}（{w['dur']:.0f}s）" + (f" · {story.get('title', '')}" if story else ""),
                  f"- 现在的画面：{w.get('image_kind') or '无'}" + (f"（{src}）" if src and w["kind"] == "screenshot" else ""),
                  *( [f"- 开头 {fx_ready[w['id']]['dur_sec']:.1f}s 是原文划亮片段 {fx_ready[w['id']]['file']}：「{(s.get('evidence') or {}).get('quote', '')}」"]
                     if w["id"] in fx_ready else [] ),
                  f"- 旁白：{s.get('narration', '')}",
                  f"- {advice}",
                  *( [f"- AI 画面提示词：{s['visual_prompt']}"] if s.get("visual_prompt") else [] ),
                  ""]
    return "\n".join(lines)


def find_capcut_dir(explicit=""):
    if explicit:
        return os.path.expanduser(explicit)
    for c in CAPCUT_DIR_CANDIDATES:
        p = os.path.expanduser(c)
        if os.path.isdir(p):
            return p
    return ""


def app_dirs():
    """本机装了哪些剪辑软件（草稿目录存在才算）：{"capcut": 路径或 "", "jianying": 路径或 ""}。"""
    out = {"capcut": "", "jianying": ""}
    for key, cands in (("capcut", CAPCUT_DIR_CANDIDATES[:2]), ("jianying", CAPCUT_DIR_CANDIDATES[2:])):
        for c in cands:
            p = os.path.expanduser(c)
            if os.path.isdir(p):
                out[key] = p
                break
    return out


def unique_dir(parent, name):
    """parent/name 不存在就用它；存在就 name_2、name_3……绝不覆盖——同名草稿里可能有你在剪辑软件里改过的内容。"""
    cand, n = name, 1
    while os.path.exists(os.path.join(parent, cand)):
        n += 1
        cand = f"{name}_{n}"
    return cand


def _dump(path, obj):
    with open(path, "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False)


def export_draft(sl, shots_dir, out_root, name=None, install_dir="", render_fx=True, fx_renderer=None):
    """生成草稿（先在 out_root 里留一份），install_dir 非空再装进剪辑软件的草稿目录（不覆盖已有同名草稿）。
    返回 {"draft_dir", "installed", "name", "broll", "segments", "subs", "duration_sec", "copied", "warnings", "fx_clips"}。
    render_fx / fx_renderer 见 build_draft（原文划亮片段缺了时是否在本机补渲）。"""
    date = sl.get("date", "")
    base_name = name or f"{PRODUCT_ZH} {date}"
    folder = base_name.replace("/", "-").replace(" ", "_")
    warnings = []
    if sl.get("take_approved") is not True:
        warnings.append("这期的「我的判断」还没批准：第一镜是草稿判断，发出去之前请先批准并重新出素材包。")
    os.makedirs(out_root, exist_ok=True)
    draft_dir = os.path.join(out_root, folder)
    if os.path.isdir(draft_dir):
        shutil.rmtree(draft_dir)                       # 这是我们自己的暂存目录，可以重做
    content, meta, copied, broll, subs = build_draft(sl, shots_dir, draft_dir, base_name, render_fx, fx_renderer)
    for fn in DRAFT_FILES:
        _dump(os.path.join(draft_dir, fn), content)
    _dump(os.path.join(draft_dir, "draft_meta_info.json"), meta)
    with open(os.path.join(draft_dir, "subtitles.srt"), "w", encoding="utf-8") as f:
        f.write(build_srt(subs))
    broll_path = os.path.join(out_root, f"broll_{date}.md")
    with open(broll_path, "w", encoding="utf-8") as f:
        f.write(broll)
    res = {"draft_dir": draft_dir, "installed": "", "name": base_name, "broll": broll_path,
           "segments": len(content["tracks"][0]["segments"]), "subs": len(subs),
           "duration_sec": round(content["duration"] / US, 1), "copied": copied, "warnings": warnings,
           "fx_clips": sum(1 for m in content["materials"]["videos"] if m.get("type") == "video")}

    if install_dir:
        if not os.path.isdir(install_dir):
            raise FileNotFoundError(f"剪辑软件的草稿目录不存在：{install_dir}")
        final = unique_dir(install_dir, folder)        # 同名就加后缀，绝不删你已经在软件里改过的草稿
        dst = os.path.join(install_dir, final)
        shutil.copytree(draft_dir, dst)
        shown = base_name if final == folder else f"{base_name} ({final[len(folder) + 1:]})"
        content["name"], meta["draft_name"], meta["draft_fold_path"] = shown[:120], final, dst
        for m in content["materials"]["videos"] + content["materials"]["audios"]:
            m["path"] = os.path.join(dst, os.path.basename(m["path"]))
        for fn in DRAFT_FILES:
            _dump(os.path.join(dst, fn), content)
        _dump(os.path.join(dst, "draft_meta_info.json"), meta)
        res["installed"], res["installed_name"] = dst, final
    return res


def main():
    ap = argparse.ArgumentParser(description="分镜表 → CapCut / 剪映 草稿 + 素材包")
    ap.add_argument("shotlist_path")
    ap.add_argument("--shots-dir", help="画面与配音所在目录（默认分镜表里的 shots_dir 或 output/video/<date>/）")
    ap.add_argument("--out-dir", help="草稿输出目录（默认 output/video/<date>/capcut/）")
    ap.add_argument("--name", help="草稿名（默认「一手 AI 日报 <date>」）")
    ap.add_argument("--install", action="store_true", help="复制进 CapCut 的草稿目录（打开 CapCut 就能看到；已有同名草稿不会被覆盖）")
    ap.add_argument("--capcut-dir", default="", help="CapCut / 剪映草稿目录（不给就自动找 CapCut 的）")
    ap.add_argument("--no-fx-render", action="store_true", help="原文划亮片段缺了 / 过期了也不在本机补渲（已有的照用）")
    args = ap.parse_args()

    with open(args.shotlist_path, encoding="utf-8") as f:
        sl = json.load(f)
    date = sl.get("date", "")
    shots_dir = os.path.abspath(args.shots_dir or (os.path.join(ROOT, sl["shots_dir"]) if sl.get("shots_dir") and not os.path.isabs(sl["shots_dir"]) else sl.get("shots_dir") or os.path.join(ROOT, "output", "video", date)))
    out_root = os.path.abspath(args.out_dir or os.path.join(ROOT, "output", "video", date, "capcut"))
    cdir = ""
    if args.install:
        cdir = find_capcut_dir(args.capcut_dir)
        if not cdir:
            print("  没找到 CapCut 的草稿目录（先打开一次 CapCut 再试，或用 --capcut-dir 指定）。", file=sys.stderr)
            sys.exit(2)
    res = export_draft(sl, shots_dir, out_root, args.name, cdir, render_fx=not args.no_fx_render)
    print(f"草稿 ✓ {res['draft_dir']}\n  {res['segments']} 段画面 · {res['subs']} 条字幕 · {len(res['copied'])} 个素材文件 · 时长 {res['duration_sec']}s"
          + (f" · {res['fx_clips']} 段原文划亮" if res["fx_clips"] else ""))
    print(f"  B-roll 清单：{res['broll']}")
    for w in res["warnings"]:
        print(f"  ⚠ {w}")
    if res["installed"]:
        print(f"  已装进：{res['installed']}（打开软件，草稿列表里找「{res['installed_name']}」；已有同名草稿不会被覆盖）")


if __name__ == "__main__":
    main()
