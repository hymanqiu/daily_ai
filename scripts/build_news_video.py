#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
一手 AI 日报 · 新闻视频第四步：ffmpeg 合成（data/video_<date>.json → output/video/<date>/<date>.mp4）
══════════════════════════════════════════════════════════════════════════
吃下前三步的产物（每镜画面 shot_NN.png、narration.mp3、每镜 start/dur 与逐句 cues、每件事的配图 / 视频片段），出成片：

  画幅     2560×1440 · 30fps（scripts/video_frame.py；1080p 传 YouTube 会被压糊）。
  时间线   [片头卡 2.5s] → 镜 1 → 镜 2 → … → 镜 N（+ 片尾停 1.5s）；镜头窗口 = [start_i, start_{i+1})，
           音轨整体延后片头时长。
  画面节拍 每镜按 ≈5 秒切成多段（scripts/video_beats.py）：主画面 → 这件事的视频片段（5 秒一截）→ 配图轮流 → 推近 / 拉远交替；
           长截图按段数均分整页滚动。
  背景     非满屏画面（推文截图 tweet / og 图 / 配图 media / 视频片段 video）不用纯黑底：同一张画面模糊放大铺满全屏并压暗做背景，
           主图居中（推文约 1300 宽、其它最多放大 2 倍）——ffmpeg split → 缩小 → gblur → 压暗 → 放大 → overlay（6.1 可用）。
           章节 / 数字 / 引语（bg）：这件事的来源页截图 / 推文 / 配图本身模糊铺满压暗做底 + 透明文字层 shot_NN_overlay.png。
  动效     长截图：缓慢下滚（滚到页底的那一段停 1 秒）；其它：缓慢推近或拉远 5%；每镜第一段淡入、最后一段淡出，镜内硬切。
  入场动效 章节 / 数字 / 引语的文字层（2026-11-17 起）：capture_shots.py 用同一份卡片模板截了入场的 1 秒（anim_NN_000.png…，
           数字从 0 数上去、文字块滑入），这一镜第一段先放这几帧、停在最后一帧——它和静态文字层 shot_NN_overlay.png 是同一个终态，
           后面几段接静态文字层不会跳。帧不在（素材包里不带）/ VIDEO_CARD_ANIM=0 / 接入失败 → 照旧用静态文字层。
  图表     截图镜头带 chart 字段（对比 / 时间线 / 关系；build_shotlist 校验过，数字都出自日报原文）时，这一镜的第一段换成
           chart_clips.py 的图表片段 chart_NN.mp4，后面几段照旧是截图 / 配图。拿不到片段（没依赖 / VIDEO_CHARTS=0 / 渲染失败）→ 照旧放截图。
  原文划亮 网页截图镜头带 evidence（第二步挑出的原句 + 坐标）时，这一镜的第一段换成 fx_clips.py 的划亮片段 fx_NN.mp4
           「推近到原句 → 逐行划亮 → 其余淡化」（素材包里有且最新就复用，缺了在装有 Node 依赖时补渲），
           缩放到成片画幅（旧的 1080p 片段 lanczos 放大）、裁到段长、加同样的首尾淡入淡出后进 concat；
           拿不到片段（没依赖 / VIDEO_FX=0 / 渲染失败）→ 回退原来的下滚。
  字幕     逐句 ASS 烧录（底部居中、半透明黑底）+ 来源角标（截图 / 推文 / og 镜右上角「来源 · host」）+ 品牌角标
           （右下角小字，片头 / 判断 / 收尾卡自带品牌字的镜头不叠）；另出 .srt 供平台 CC。
  编码     只编一遍：每段各自渲染（并行、单段失败可重做）时就按成片参数编码并烧好字幕（ASS 时间按段起点偏移），
           拼接时视频流直接复制（-c:v copy）、只合音轨。原来「中间片段 ultrafast + 整片再编一遍」在 2 核 CI 上 1080p 就要 14 分钟，
           1440p 会翻倍；现在 1440p 全片一遍 fast / CRF 20。

审核门控：分镜表 take_approved 不是 true（作者判断还是草稿）→ 拒绝出片（--allow-draft 可强制，本机试片用）。
依赖：ffmpeg（需 libass 烧字幕；没有 libass 就不烧、只出 .srt）。macOS 用 /opt/homebrew/opt/ffmpeg-full/bin。

用法：
  python scripts/build_news_video.py data/video_2026-10-07.json
  python scripts/build_news_video.py data/video_...json --allow-draft --keep-clips
环境变量：VIDEO_OUTPUT_DIR（默认 output/）、SUB_FONT（默认 CI Noto Sans CJK SC / macOS PingFang SC）、
         VIDEO_CRF（默认 20）、VIDEO_PRESET（默认 fast）、VIDEO_JOBS（默认 CPU 数）、VIDEO_INTRO_SEC（片头秒数，默认 2.5；只有分镜表里有 intro_image 才加，capture_shots 默认不再写它：冷开场）、
         VIDEO_TAIL_SEC（默认 1.5）、VIDEO_FX（默认 1；设 0 关掉原文划亮，全部走 ffmpeg）、
         VIDEO_CARD_ANIM（默认 1：分镜表里有 overlay_anim 且帧文件在就用入场动效；设 0 一律用静态文字层）、
         BGM_FILE（背景音乐，默认 assets/bgm/ 下第一个 mp3；设 0 不加）、BGM_VOLUME（默认 0.07，约 -23 dB；旁白出声时再自动压低）。
"""

import os
import re
import sys
import json
import shutil
import platform
import argparse
import datetime
import subprocess

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE)
from video_frame import W, H, FPS, px  # noqa: E402
from video_beats import expand  # noqa: E402
from brand import BRAND_ZH, PRODUCT_ZH  # noqa: E402
import fx_clips as FX  # noqa: E402
import chart_clips as CH  # noqa: E402

OUTPUT_BASE = os.path.abspath(os.environ.get("VIDEO_OUTPUT_DIR") or os.path.join(ROOT, "output"))
INTRO_SEC = float(os.environ.get("VIDEO_INTRO_SEC") or 2.5)
TAIL_SEC = float(os.environ.get("VIDEO_TAIL_SEC") or 1.5)
BGM_DIR = os.path.join(ROOT, "assets", "bgm")
BGM_VOLUME = float(os.environ.get("BGM_VOLUME") or 0.07)
BGM_FADE_SEC = 2.0
FADE = 0.25
ZOOM = 0.05                                   # 卡片推近幅度
# 推近 / 拉远的缩放系数永远不等于 1：系数正好是 1 时 scale 原样透传、后面的 fade 就地改写这帧，ffmpeg 6.1.1 会直接段错误
# （拉远段的最后一帧 + 淡出，Docker 里稳定复现；只要起止点离开 1 就好，0.2% 肉眼看不出）
ZOOM_BASE = 1.002
# 编码只做一遍（每段按成片参数编码、拼接时流复制），所以这组参数就是成片画质。
CRF = os.environ.get("VIDEO_CRF") or "20"
PRESET = os.environ.get("VIDEO_PRESET") or "fast"
JOBS = max(1, int(os.environ.get("VIDEO_JOBS") or (os.cpu_count() or 2)))
SUB_FONT = os.environ.get("SUB_FONT") or ("PingFang SC" if platform.system() == "Darwin" else "Noto Sans CJK SC")
SUB_SIZE = int(os.environ.get("SUB_FONTSIZE") or px(58))      # 字幕字号按 1080p 设计稿 58 等比放大
BADGE_SIZE = px(30)
BRAND_SIZE = px(24)                           # 角标也不小于 24（1080 设计稿）：再小手机上读不出
MIN_SHOT = 0.8                                # 镜头窗口下限，防止 0 长度片段
CARD_ANIM = os.environ.get("VIDEO_CARD_ANIM", "1") != "0"     # 文字层入场动效：有帧就用（帧由 capture_shots 截）；设 0 一律用静态文字层

# 画面类型
FRAMED_KINDS = ("tweet", "og", "media", "video")   # 非满屏：模糊底 + 居中主图
BG_KIND = "bg"                                      # 叠层底图：只要模糊压暗的底，文字另叠
BRANDED_KINDS = ("take", "hook", "outro")           # 自带品牌字的文字卡：不叠品牌角标
TWEET_W = int(W * 0.51)                             # 推文截图显示宽（≈1300）
FRAME_W, FRAME_H = W - 2 * px(160), H - 2 * px(70)  # 其它主图的最大显示框
BG_DOWN = 4                                         # 模糊在 1/4 分辨率上做（省时间，效果一样）
BG_BLUR, BG_DARK = 10, 0.42                         # 非满屏画面的底：模糊 sigma（1/4 分辨率下）、亮度保留比例
OV_BLUR, OV_DARK = 5, 0.48                          # 叠层底图：模糊轻一点，还看得出是哪张画面


# ─────────────────────────────────────────────────────────
# 时间线
# ─────────────────────────────────────────────────────────
def shot_windows(sl):
    """每镜在成片里的窗口（含片头偏移）。返回 [{id, start, dur, image, image_kind, image_h, host}]，
    以及片头时长（没有片头图 → 0）。窗口 = 本镜 start 到下一镜 start；最后一镜到音频结束 + 片尾停留。"""
    shots = [s for s in sl.get("shots", []) if s.get("start") is not None]
    if not shots:
        raise ValueError("分镜表没有时间轴（先跑 build_video_audio.py）")
    intro = INTRO_SEC if sl.get("intro_image") else 0.0
    audio_end = float((sl.get("audio") or {}).get("duration_sec") or (shots[-1]["start"] + shots[-1]["dur"]))
    wins = []
    for i, s in enumerate(shots):
        nxt = shots[i + 1]["start"] if i + 1 < len(shots) else audio_end + TAIL_SEC
        dur = max(nxt - s["start"], MIN_SHOT)
        wins.append({"id": s["id"], "kind": s.get("kind"), "start": round(intro + s["start"], 3), "dur": round(dur, 3),
                     "image": s.get("image"), "image_kind": s.get("image_kind"), "image_h": int(s.get("image_h") or H),
                     "host": s.get("host") or "", "overlay": s.get("overlay"), "overlay_anim": s.get("overlay_anim")})
    return wins, intro


def motion_parts(win):
    """按画面类型给动效的 ffmpeg 滤镜，分成 (静态部分, 逐帧部分)：静态部分只算一次（见 render_clip 的 loop 技巧），
    逐帧部分按 t 求值。win 可带 scroll=(f0,f1)（长截图这一段滚整页路程的哪一截）和 zoom='in'/'out'（推近 / 拉远）；
    没有这两个键时按旧规则：长截图整页下滚，其它推近。"""
    d = win["dur"]
    scroll = win.get("scroll")
    if scroll is None and "scroll" not in win and win["image_kind"] == "page" and win["image_h"] > H + 40:
        scroll = (0.0, 1.0)
    if scroll is not None and win["image_kind"] == "page" and win["image_h"] > H + 40:
        f0, f1 = scroll
        # 只有滚到页底的那一段才停 1 秒；中间段连续滚，下一段接着从这里开始
        hold = 1.0 if (f1 >= 0.999 and d > 3) else 0.0
        travel = max(d - hold, 0.5)
        return (f"scale={W}:-2:flags=lanczos",
                f"crop={W}:{H}:0:'(ih-oh)*({f0:.4f}+({f1:.4f}-{f0:.4f})*min(1,t/{travel:.3f}))'")
    # 卡片 / 底板：居中缓慢推近（或拉远）ZOOM（scale 按帧求值，亚像素缩放，不抖）
    k = (f"({ZOOM_BASE}+{ZOOM}*t/{d:.3f})" if win.get("zoom", "in") != "out" else f"({ZOOM_BASE}+{ZOOM}*(1-t/{d:.3f}))")
    return (f"scale={W}:{H}:force_original_aspect_ratio=increase,crop={W}:{H}",
            f"scale=w='trunc(iw*{k}/2)*2':h=-2:eval=frame,crop={W}:{H}")


def motion_filter(win):
    """动效滤镜串（静态 + 逐帧两段连起来）。"""
    return ",".join(motion_parts(win))


def bg_steps(blur, dark):
    """一张画面 → 铺满全屏的模糊压暗底：缩到 1/4 → 按比例铺满（偏上取景，长页 / 推文看得到头部）→ gblur → 压暗 → 放大回画幅。"""
    w4, h4 = W // BG_DOWN, H // BG_DOWN
    return (f"scale={w4}:{h4}:force_original_aspect_ratio=increase,crop={w4}:{h4}:(iw-ow)/2:(ih-oh)*0.25,"
            f"format=yuv420p,gblur=sigma={blur},lutyuv=y=16+(val-16)*{dark},scale={W}:{H}:flags=bicubic")


def plate_chain(win, src="[0:v]"):
    """画面 → 铺满画幅的底板。返回 (filter_complex 片段, 输出标签)：
    tweet / og / media / video：模糊底 + 居中主图；bg：只要模糊底；其它（card / page / 黑场）原样。"""
    kind = win.get("image_kind")
    if kind in FRAMED_KINDS:
        fw, fh = (TWEET_W, FRAME_H) if kind == "tweet" else (FRAME_W, FRAME_H)
        return (f"{src}split[bg][fg];[bg]{bg_steps(BG_BLUR, BG_DARK)}[bgd];"
                f"[fg]scale=w='min({fw},iw*2)':h='min({fh},ih*2)':force_original_aspect_ratio=decrease:flags=lanczos[fgs];"
                f"[bgd][fgs]overlay=({W}-w)/2:({H}-h)/2:format=auto[plate]"), "[plate]"
    if kind == BG_KIND:
        return f"{src}{bg_steps(OV_BLUR, OV_DARK)}[plate]", "[plate]"
    return "", src


def snap_to_frames(segs, fps=FPS):
    """把每段的起止时间对齐到整帧：ffmpeg 的输出 -t 只保留「结束时刻 ≤ t」的帧，段长不是整帧数时每段少掉零点几帧，
    128 段累计能比音轨短 2 秒（10-16 样片实测每段少 0.2~0.9 帧）。按绝对时间的帧号取整，相邻段首尾相接、总帧数 = round(总时长 × fps)。
    dur_src 留着原始段长：只给 fx_clips.legacy_key 认旧素材包用。"""
    out = []
    for g in segs:
        f0 = int(round(float(g["start"]) * fps))
        f1 = int(round((float(g["start"]) + float(g["dur"])) * fps))
        n = max(f1 - f0, 1)
        out.append(dict(g, start=round(f0 / fps, 6), dur=round(n / fps, 6), dur_src=g.get("dur_src", g["dur"])))
    return out


def fade_filters(win):
    d = win["dur"]
    out = []
    if win.get("first", True):
        out.append(f"fade=t=in:st=0:d={FADE}")
    if win.get("last", True):
        out.append(f"fade=t=out:st={max(d - FADE, 0):.3f}:d={FADE}")
    return out


def sub_filters(win, ass_name):
    """这一段烧字幕：ASS 的时间是成片绝对时间，先把本段 pts 挪到它在成片里的位置，烧完再挪回 0。"""
    if not ass_name:
        return []
    return [f"setpts=PTS+{float(win.get('start') or 0):.3f}/TB", f"ass={ass_name}", "setpts=PTS-STARTPTS"]


def clip_filter(win, ass_name=None):
    """一段画面（无叠层）的滤镜串：底板 → 动效 → 淡入淡出 → 帧率 → 字幕 → yuv420p。淡入只在镜头第一段、淡出只在最后一段。"""
    chain, lab = plate_chain(win)
    post = ",".join([motion_filter(win)] + fade_filters(win) + [f"fps={FPS}"] + sub_filters(win, ass_name) + ["format=yuv420p"])
    return (chain + ";" if chain else "") + f"{lab}{post}[v]"


# ─────────────────────────────────────────────────────────
# 字幕
# ─────────────────────────────────────────────────────────
def _ass_time(sec):
    sec = max(sec, 0)
    h = int(sec // 3600); m = int(sec % 3600 // 60); s = sec % 60
    return f"{h}:{m:02d}:{s:05.2f}"


def _srt_time(sec):
    ms = int(round(max(sec, 0) * 1000))
    return f"{ms // 3600000:02d}:{ms % 3600000 // 60000:02d}:{ms % 60000 // 1000:02d},{ms % 1000:03d}"


def _esc_ass(s):
    return re.sub(r"[{}]", "", str(s or "")).replace("\\", "").replace("\n", " ").strip()


def ass_header():
    return (
        f"[Script Info]\nScriptType: v4.00+\nPlayResX: {W}\nPlayResY: {H}\nWrapStyle: 0\nScaledBorderAndShadow: yes\n\n"
        "[V4+ Styles]\nFormat: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, "
        "Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, "
        "Alignment, MarginL, MarginR, MarginV, Encoding\n"
        # BorderStyle=3：每行字幕带半透明黑底框（BackColour 的 &H80 = 50% 透明），压在网页截图上也看得清；Outline 当内边距
        f"Style: Sub,{SUB_FONT},{SUB_SIZE},&H00FFFFFF,&H00FFFFFF,&H80000000,&H80000000,1,0,0,0,100,100,1,0,3,{px(10)},0,2,"
        f"{px(120)},{px(120)},{px(88)},1\n"
        f"Style: Badge,{SUB_FONT},{BADGE_SIZE},&H00DDDDDD,&H00FFFFFF,&HA0000000,&H90000000,1,0,0,0,100,100,1,0,1,{px(2)},0,9,"
        f"{px(96)},{px(96)},{px(64)},1\n"
        # 品牌角标：右下角小字，在字幕框下方（字幕 MarginV 88 起，这里 28）
        f"Style: Brand,{SUB_FONT},{BRAND_SIZE},&H00BBBBBB,&H00FFFFFF,&HA0000000,&H90000000,1,0,0,0,100,100,{px(2)},0,1,{px(1)},0,3,"
        f"{px(96)},{px(96)},{px(28)},1\n\n"
        "[Events]\nFormat: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text\n"
    )


def brand_spans(wins):
    """品牌角标覆盖的时间段：自带品牌字的文字卡（判断 / 开场 / 收尾）之外的镜头，相邻的合并成一段。"""
    spans = []
    for w in wins:
        if w.get("kind") in BRANDED_KINDS:
            continue
        st, en = w["start"], w["start"] + w["dur"]
        if spans and abs(spans[-1][1] - st) < 1e-3:
            spans[-1][1] = en
        else:
            spans.append([st, en])
    return [(a, b) for a, b in spans]


def build_subtitles(sl, wins, intro):
    """逐句字幕 + 截图 / 推文 / og 镜的来源角标 + 品牌角标。返回 (ass_text, srt_text)。时间都含片头偏移。"""
    lines, srt, n = [], [], 0
    for s in sl.get("shots", []):
        for c in s.get("cues") or []:
            st, en = intro + c["start"], intro + c["start"] + c["dur"]
            text = _esc_ass(c["text"])
            if not text:
                continue
            lines.append(f"Dialogue: 0,{_ass_time(st)},{_ass_time(en)},Sub,,0,0,0,,{text}")
            n += 1
            srt.append(f"{n}\n{_srt_time(st)} --> {_srt_time(en)}\n{text}\n")
    for w in wins:
        if w["host"] and w["image_kind"] in ("page", "tweet", "og"):
            lines.append(f"Dialogue: 1,{_ass_time(w['start'])},{_ass_time(w['start'] + w['dur'])},Badge,,0,0,0,,"
                         f"来源 · {_esc_ass(w['host'])}")
    for a, b in brand_spans(wins):
        lines.append(f"Dialogue: 1,{_ass_time(a)},{_ass_time(b)},Brand,,0,0,0,,{_esc_ass(BRAND_ZH + ' · ' + PRODUCT_ZH)}")
    return ass_header() + "\n".join(lines) + "\n", "\n".join(srt)


# ─────────────────────────────────────────────────────────
# ffmpeg
# ─────────────────────────────────────────────────────────
# 解码器对坏帧的逐包报错：同一句会刷上百行，把真正的错误挤出截取窗口（10-17 那次只看见这些，没看见致命原因）
NOISE_RE = re.compile(r"Header missing|Error submitting packet to decoder|Invalid data found when processing input|"
                      r"invalid new backstep|big_values too big|overread|Error while decoding stream")


def ffmpeg_error_text(stderr, limit=4000):
    """ffmpeg 报错去噪：重复的解码坏帧行折叠成一行计数，其余原样保留，取末尾 limit 字。"""
    keep, noise = [], 0
    for ln in (stderr or "").splitlines():
        if NOISE_RE.search(ln):
            noise += 1
        elif ln.strip():
            keep.append(ln)
    head = [f"（另有 {noise} 行解码坏帧警告已折叠）"] if noise else []
    return "\n".join(head + keep)[-limit:] or "（ffmpeg 没有输出报错）"


class FfmpegError(RuntimeError):
    def __init__(self, returncode, stderr, cmd):
        self.returncode, self.cmd = returncode, cmd
        sig = f"（被信号 {-returncode} 终止，可能是内存不足或被 kill）" if returncode < 0 else ""
        super().__init__(f"ffmpeg 退出码 {returncode}{sig}\n{ffmpeg_error_text(stderr)}")


def run_ffmpeg(args, cwd, timeout=3600):
    cmd = ["ffmpeg", "-hide_banner", "-loglevel", "error", "-y"] + args
    try:
        r = subprocess.run(cmd, cwd=cwd, capture_output=True, text=True, timeout=timeout)
    except subprocess.TimeoutExpired as e:
        raise FfmpegError(-9, f"超时 {timeout} 秒\n" + (e.stderr or "" if isinstance(e.stderr, str) else ""), cmd)
    if r.returncode != 0:
        raise FfmpegError(r.returncode, r.stderr, cmd)


def has_libass():
    try:
        out = subprocess.run(["ffmpeg", "-hide_banner", "-filters"], capture_output=True, text=True, timeout=20).stdout
        return bool(re.search(r"(?m)^\s*\S+\s+ass\s+", out))
    except Exception:
        return False


def encode_args():
    """每段的编码参数：就是成片参数（拼接时流复制，不再重编）。各段必须完全一致，concat 才能直接复制。"""
    return ["-c:v", "libx264", "-preset", PRESET, "-crf", CRF, "-r", str(FPS), "-pix_fmt", "yuv420p", "-an"]


LOOP = "loop=loop=-1:size=1"      # 静态图：前面的滤镜只算一次，这一帧之后无限重复，输出用 -t 截到段长


def anim_ready(shots_dir, anim):
    """文字层入场动效（capture_shots 截的 anim_NN_000.png…）能不能用：开关没关、帧数合理、第一帧和最后一帧都在。
    返回 (帧文件的模式路径, fps) 或 None。素材包里不带这些帧，本机重渲时自然走 None → 静态文字层。"""
    if not CARD_ANIM or not isinstance(anim, dict):
        return None
    try:
        n, fps, pat = int(anim["frames"]), int(anim.get("fps") or FPS), os.path.join(shots_dir, anim["pattern"])
        if n < 2 or not (os.path.exists(pat % 0) and os.path.exists(pat % (n - 1))):
            return None
    except (KeyError, TypeError, ValueError):
        return None
    return pat, fps


def render_clip(image_path, win, out_name, cwd, runner=run_ffmpeg, overlay_path=None, ass_name=None, overlay_anim=None):
    """一段画面 → 无声小片段（已烧字幕）。没有画面文件就用黑场；overlay_path（透明 PNG，章节 / 数字 / 引语的文字层）叠在上面。
    overlay_anim = anim_ready() 的返回值：文字层换成入场动效的帧序列，放完停在最后一帧（它和静态文字层是同一份模板的终态）。
    image_kind=video 时 image_path 是视频素材：从 win['offset'] 秒截起、静音、不够长就停在最后一帧。
    静态图不用 -loop 1（那样模糊底 / 缩放每帧都重算，PNG 也每帧重新解码）：只读一帧，底板和静态缩放算一次，
    再用 loop 滤镜无限重复，之后只剩逐帧的推近 / 下滚 / 淡入淡出 / 字幕；段长由输出的 -t 决定，各版本 ffmpeg 帧数一致。"""
    d = win["dur"]
    ok = bool(image_path and os.path.exists(image_path))
    is_video = ok and win.get("image_kind") == "video"
    if not ok:
        src = ["-f", "lavfi", "-i", f"color=c=black:s={W}x{H}:r={FPS}"]
        win = dict(win, image_kind="card")
    elif is_video:
        src = ["-ss", f"{float(win.get('offset') or 0):.3f}", "-i", image_path]
    else:
        src = ["-framerate", str(FPS), "-i", image_path]
    # 视频素材：先统一帧率，并把末尾停住（素材比段短时不够的部分停在最后一帧；-t 截到段长）
    head = f"[0:v]fps={FPS},tpad=stop=-1:stop_mode=clone[s0];" if is_video else ""
    chain, lab = plate_chain(win, "[s0]" if is_video else "[0:v]")
    static, dynamic = motion_parts(win)
    once = static if (is_video or not ok) else f"{static},{LOOP}"
    tail = ",".join(fade_filters(win) + [f"fps={FPS}"] + sub_filters(win, ass_name) + ["format=yuv420p"])
    if overlay_anim:
        pat, afps = overlay_anim
        src += ["-framerate", str(afps), "-i", pat]
        fc = (head + (chain + ";" if chain else "") + f"{lab}{once},{dynamic}[b];"
              f"[1:v]fps={FPS},format=rgba,tpad=stop=-1:stop_mode=clone[o];[b][o]overlay=0:0:format=auto,{tail}[v]")
    elif overlay_path and os.path.exists(overlay_path):
        src += ["-framerate", str(FPS), "-i", overlay_path]
        fc = (head + (chain + ";" if chain else "") + f"{lab}{once},{dynamic}[b];[1:v]format=rgba,{LOOP}[o];"
              f"[b][o]overlay=0:0:format=auto,{tail}[v]")
    else:
        fc = head + (chain + ";" if chain else "") + f"{lab}{once},{dynamic},{tail}[v]"
    runner(src + ["-filter_complex", fc, "-map", "[v]"] + encode_args() + ["-t", f"{d:.3f}", out_name], cwd)
    if is_video and runner is run_ffmpeg:
        out_path = out_name if os.path.isabs(out_name) else os.path.join(cwd, out_name)
        if not os.path.exists(out_path) or os.path.getsize(out_path) == 0 or probe(out_path) is None:
            raise RuntimeError(f"视频素材从 {float(win.get('offset') or 0):.0f}s 起没有画面（素材比登记的短？）")


def render_fx_clip(clip_path, win, out_name, cwd, runner=run_ffmpeg, ass_name=None):
    """原文划亮片段（fx_clips.py 出的 fx_NN.mp4，不带淡入淡出）→ 本段小片段：缩放到成片画幅（旧的 1080p 片段 lanczos 放大）、
    裁到段长，按与 render_clip 相同的规则在镜头首段淡入、末段淡出、烧字幕，编码参数与其它片段一致（concat 要求）。"""
    d = win["dur"]
    vf = [f"fps={FPS}", f"scale={W}:{H}:flags=lanczos"] + fade_filters(win) + sub_filters(win, ass_name) + ["format=yuv420p"]
    runner(["-i", clip_path, "-t", f"{d:.3f}", "-vf", ",".join(vf)] + encode_args() + [out_name], cwd)


def render_intro(image_path, out_name, cwd, runner=run_ffmpeg, ass_name=None):
    win = {"dur": INTRO_SEC, "start": 0.0, "image_kind": "card", "image_h": H}
    render_clip(image_path, win, out_name, cwd, runner, ass_name=ass_name)


def find_bgm():
    """背景音乐：BGM_FILE（0 = 不加）→ assets/bgm/ 下按文件名排第一个 mp3 → 没有就不加。"""
    env = os.environ.get("BGM_FILE")
    if env == "0":
        return None
    if env:
        return env if os.path.exists(env) else None
    if os.path.isdir(BGM_DIR):
        mp3s = sorted(f for f in os.listdir(BGM_DIR) if f.lower().endswith(".mp3"))
        if mp3s:
            return os.path.join(BGM_DIR, mp3s[0])
    return None


def audio_chain(delay_ms, total, bgm=None, volume=BGM_VOLUME):
    """旁白链（延后片头、补静音到片尾）；有背景音乐就再混一层：音乐循环、按 volume 压低、旁白出声时由 sidechaincompress 再压一截、
    片尾淡出。音乐是第 3 个输入（-stream_loop -1，循环交给输入端，滤镜图里不放无限流）；amix 以旁白为准，总长不变。"""
    narr = f"[1:a]adelay={delay_ms}:all=1,apad" + (f"=whole_dur={total:.3f}" if total else "")
    if not bgm:
        return narr + "[a]"
    fade = f",afade=t=out:st={max(total - BGM_FADE_SEC, 0):.3f}:d={BGM_FADE_SEC}" if total else ""
    return (f"{narr},asplit=2[nm][nk];"
            f"[2:a]aresample=48000,volume={volume}{fade}[b0];"
            f"[b0][nk]sidechaincompress=threshold=0.03:ratio=6:attack=20:release=500[bd];"
            f"[nm][bd]amix=inputs=2:duration=first:normalize=0[a]")


def assemble(clip_names, audio_path, intro, out_name, cwd, runner=run_ffmpeg, total=None, bgm=None):
    """concat 所有片段（视频流直接复制，字幕已在各段烧好）→ 合音轨（延后片头时长，补静音到片尾）。
    total = 成片总时长（片头 + 各段之和）：音频用 apad=whole_dur 补到正好这么长、输出用 -t 截断。
    不能用「apad 无限补静音 + -shortest」：CI 的 ffmpeg 6.1.1 在滤镜图里不认这个截断，空转后报
    「Error while filtering: No space left on device」（退出码 228）——10-16 两次实跑都死在这里，Docker 里 10 秒的小样也能复现。"""
    listf = os.path.join(cwd, "clips.txt")
    with open(listf, "w", encoding="utf-8") as f:
        for c in clip_names:
            f.write(f"file '{c}'\n")
    delay_ms = int(round(intro * 1000))
    achain = audio_chain(delay_ms, total, bgm)
    stop = ["-t", f"{total:.3f}"] if total else ["-shortest"]
    args = ["-f", "concat", "-safe", "0", "-i", "clips.txt", "-i", audio_path] + (["-stream_loop", "-1", "-i", bgm] if bgm else []) + [
            "-filter_complex", achain, "-map", "0:v", "-map", "[a]",
            "-c:v", "copy", "-c:a", "aac", "-b:a", "160k", "-ar", "48000"] + stop + ["-movflags", "+faststart", out_name]
    runner(args, cwd)


def probe(path):
    try:
        out = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration",
                              "-of", "default=noprint_wrappers=1:nokey=1", path],
                             capture_output=True, text=True, check=True, timeout=60)
        return round(float(out.stdout.strip()), 2)
    except Exception:
        return None


def _emit(ok, video_path=""):
    gh = os.environ.get("GITHUB_OUTPUT")
    if gh:
        with open(gh, "a", encoding="utf-8") as f:
            f.write(f"video_ok={'1' if ok else '0'}\n")
            if video_path:
                f.write(f"video_path={video_path}\n")


def build(sl, shots_dir, out_dir, allow_draft=False, keep_clips=False, log=print, runner=run_ffmpeg, burn=None, fx=None, charts=None):
    """主流程。返回 video 元数据并写进 sl['video']。
    fx：原文划亮片段的渲染器（fx_clips.FxRenderer 或测试替身）；None = 需要补渲时环境具备就自动建一个。"""
    if not sl.get("take_approved") and not allow_draft:
        raise PermissionError("作者判断还没审核通过（take_approved 不是 true）→ 不出片。本机试片可加 --allow-draft。")
    audio = sl.get("audio") or {}
    audio_path = os.path.join(ROOT, audio["file"]) if audio.get("file") and not os.path.isabs(audio["file"]) else audio.get("file")
    if not audio_path or not os.path.exists(audio_path):
        alt = os.path.join(shots_dir, "narration.mp3")
        if os.path.exists(alt):
            audio_path = alt
        else:
            raise FileNotFoundError("找不到配音文件（先跑 build_video_audio.py）")
    if sl.get("intro_image") and not os.path.exists(os.path.join(shots_dir, sl["intro_image"])):
        log("提示：片头图不在，不加片头")
        sl["intro_image"] = None                     # 别渲染 2.5 秒黑场当片头
    wins, intro = shot_windows(sl)
    slug = sl.get("date", "") + (f"_{sl['edition']}" if sl.get("edition") else "")
    work = os.path.join(out_dir, "clips")
    os.makedirs(work, exist_ok=True)
    burn = has_libass() if burn is None else burn
    if not burn:
        log("提示：ffmpeg 无 libass，不烧字幕（.srt 已另出）")

    # 字幕先落盘：每段渲染时就烧（ASS 时间按段起点偏移），拼接时视频流直接复制
    ass_text, srt_text = build_subtitles(sl, wins, intro)
    ass_name, srt_name, mp4_name = f"{slug}.ass", f"{slug}.srt", f"{slug}.mp4"
    with open(os.path.join(work, ass_name), "w", encoding="utf-8") as f:
        f.write(ass_text)
    with open(os.path.join(out_dir, srt_name), "w", encoding="utf-8") as f:
        f.write(srt_text)
    ass_arg = ass_name if burn else None

    names = []
    if intro:
        render_intro(os.path.join(shots_dir, sl["intro_image"]), "intro.mp4", work, runner, ass_name=ass_arg)
        names.append("intro.mp4")
        log(f"  [片头] {INTRO_SEC:.1f}s")
    missing = fx_done = 0
    segs = snap_to_frames(expand(wins, sl, exists=lambda n: os.path.exists(os.path.join(shots_dir, n))))
    # 原文划亮片段（fx_NN.mp4）：素材包里已有且最新就复用，缺了 / 过期了在环境具备时补渲；拿不到的镜头照旧下滚
    fx_ready = FX.ensure_clips(sl, segs, shots_dir, renderer=fx, log=log)
    # 图表片段（chart_NN.mp4，截图镜头带 chart 字段时）：同样是有就复用、缺了补渲、拿不到照旧放截图
    chart_ready = CH.ensure_clips(sl, segs, shots_dir, renderer=charts, log=log)
    def one(g):
        """渲染一段，返回 (片段名, 是否用了划亮片段, 日志行, 划亮失败提示)。各段互不依赖，可以并行。"""
        img = os.path.join(shots_dir, g["image"]) if g.get("image") else ""
        ov = os.path.join(shots_dir, g["overlay"]) if g.get("overlay") else None
        name = f"clip_{g['id']:02d}_{g['beat']}.mp4"
        tag, warn = "", ""
        clip = fx_ready.get(g["id"]) if g["beat"] == 0 else None
        chart = chart_ready.get(g["id"]) if g["beat"] == 0 else None
        if chart:               # 图表优先于原文划亮；接不上再试划亮、再不行放截图
            try:
                render_fx_clip(os.path.join(shots_dir, chart["file"]), g, name, work, runner, ass_name=ass_arg)
                tag = " +图表"
            except Exception as e:
                warn = f"  [{g['id']:02d}] 图表片段接入失败（{str(e)[-160:].strip()}）→ 照旧放截图"
        if clip and not tag:
            try:
                render_fx_clip(os.path.join(shots_dir, clip["file"]), g, name, work, runner, ass_name=ass_arg)
                tag = " +原文划亮"
            except Exception as e:
                warn = f"  [{g['id']:02d}] 原文划亮片段接入失败（{str(e)[-160:].strip()}）→ 照旧下滚"
        anim = anim_ready(shots_dir, g.get("overlay_anim")) if ov and os.path.exists(ov) else None
        if not tag and anim:
            try:                # 文字层入场动效：出问题就退回下面的静态文字层，这一段不因此失败
                render_clip(img, g, name, work, runner, overlay_path=ov, ass_name=ass_arg, overlay_anim=anim)
                tag = " +入场动效"
            except Exception as e:
                warn = f"  [{g['id']:02d}] 文字层入场动效接入失败（{str(e)[-160:].strip()}）→ 照旧用静态文字层"
        if not tag:
            try:
                render_clip(img, g, name, work, runner, overlay_path=ov, ass_name=ass_arg)
            except Exception as e:
                if g.get("image_kind") != "video" or not g.get("fallback"):
                    raise
                # 视频素材出了问题（坏文件 / 比登记的短）→ 这一段改用本镜主画面，整期不因此失败
                warn = f"  [{g['id']:02d}] 视频素材 {g['image']} 用不了（{str(e)[-120:].strip()}）→ 改用主画面"
                g = dict(g, image=g["fallback"], image_kind=g.get("fallback_kind"), image_h=g.get("fallback_h") or H)
                render_clip(os.path.join(shots_dir, g["image"]), g, name, work, runner, overlay_path=ov, ass_name=ass_arg)
        line = (f"  [{g['id']:02d}.{g['beat'] + 1}/{g['beats']}] {g['kind']:<10} {g['image_kind'] or '黑场':<6} {g['dur']:5.1f}s"
                + (f" @{g['offset']:.0f}s" if g.get("image_kind") == "video" else "")
                + (" +叠层" if ov and os.path.exists(ov) else "") + tag)
        return name, tag, line, warn

    for g in segs:
        img = os.path.join(shots_dir, g["image"]) if g.get("image") else ""
        if not (img and os.path.exists(img)):
            missing += 1
    # 真 ffmpeg 才并行（测试注入的假执行器按顺序跑，断言稳定）；片段名按 segs 顺序，concat 顺序不受并行影响
    jobs = JOBS if runner is run_ffmpeg else 1
    if jobs > 1:
        from concurrent.futures import ThreadPoolExecutor
        log(f"  并行渲染 {len(segs)} 段 · {jobs} 路 · {W}×{H} · {PRESET}/CRF {CRF}（一遍编码，拼接只复制流）")
        with ThreadPoolExecutor(max_workers=jobs) as pool:
            results = list(pool.map(one, segs))
    else:
        results = [one(g) for g in segs]
    anim_done = chart_done = 0
    for name, tag, line, warn in results:
        if warn:
            log(warn)
        fx_done += "原文划亮" in tag
        anim_done += "入场动效" in tag
        chart_done += "图表" in tag
        names.append(name)
        log(line)

    total = round((INTRO_SEC if intro else 0.0) + sum(float(g["dur"]) for g in segs), 3)      # 各段已对齐整帧，这就是成片帧数 / FPS
    assemble(names, os.path.abspath(audio_path), intro, os.path.join(out_dir, mp4_name), work, runner, total=total, bgm=find_bgm())
    shutil.copy(os.path.join(work, ass_name), os.path.join(out_dir, ass_name))
    if not keep_clips:
        shutil.rmtree(work, ignore_errors=True)

    mp4 = os.path.join(out_dir, mp4_name)
    try:
        rel = os.path.relpath(mp4, ROOT)
    except ValueError:
        rel = mp4
    # 重跑合成时留住已经上传 / 投过的记录：publish_youtube / publish_shorts / B站两个脚本据此跳过，不重复传
    kept = {k: v for k, v in (sl.get("video") or {}).items() if k in ("youtube", "shorts", "bilibili", "bilibili_shorts")}   # 同 build_shotlist.UPLOAD_KEYS
    sl["video"] = {"file": rel, "srt": os.path.basename(srt_name), "duration_sec": probe(mp4),
                   "size_mb": round(os.path.getsize(mp4) / 1e6, 1) if os.path.exists(mp4) else None,
                   "width": W, "height": H,
                   "shots": len(wins), "segments": len(segs), "missing_images": missing, "evidence_clips": fx_done,
                   "card_anims": anim_done, "chart_clips": chart_done,
                   "video_clips": sum(1 for g in segs if g.get("image_kind") == "video"),
                   "intro_sec": intro, "subtitles_burned": burn,
                   "rendered_at": datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds"), **kept}
    return sl["video"]


def main():
    ap = argparse.ArgumentParser(description="把分镜表合成为新闻视频")
    ap.add_argument("shotlist_path")
    ap.add_argument("--shots-dir", help="画面与配音所在目录（默认 output/video/<date>/）")
    ap.add_argument("--out-dir", help="成片输出目录（默认同 shots-dir）")
    ap.add_argument("--allow-draft", action="store_true", help="判断未审核也出片（本机试片用）")
    ap.add_argument("--keep-clips", action="store_true", help="保留每镜的中间片段")
    args = ap.parse_args()

    with open(args.shotlist_path, encoding="utf-8") as f:
        sl = json.load(f)
    slug = sl.get("date", "") + (f"_{sl['edition']}" if sl.get("edition") else "")
    shots_dir = os.path.abspath(args.shots_dir or (os.path.join(ROOT, sl["shots_dir"]) if sl.get("shots_dir") and not os.path.isabs(sl["shots_dir"])
                                                  else sl.get("shots_dir") or os.path.join(OUTPUT_BASE, "video", slug)))
    out_dir = os.path.abspath(args.out_dir or shots_dir)
    if not shutil.which("ffmpeg"):
        print("提示：未找到 ffmpeg，跳过合成。", file=sys.stderr)
        _emit(False)
        sys.exit(0)
    try:
        v = build(sl, shots_dir, out_dir, allow_draft=args.allow_draft, keep_clips=args.keep_clips)
    except PermissionError as e:
        print(f"跳过：{e}", file=sys.stderr)
        _emit(False)
        sys.exit(0)
    except Exception as e:
        print(f"错误：合成失败：{type(e).__name__}\n{e}", file=sys.stderr)
        _emit(False)
        sys.exit(3)
    with open(args.shotlist_path, "w", encoding="utf-8") as f:
        json.dump(sl, f, ensure_ascii=False, indent=2)
    _emit(True, os.path.join(out_dir, os.path.basename(v["file"])))
    print(f"成片 ✓ {v['file']} · {v['duration_sec']}s · {v['size_mb']} MB · {W}×{H} · {v['shots']} 镜"
          + (f" · {v['missing_images']} 镜黑场" if v["missing_images"] else "")
          + (f" · {v['evidence_clips']} 镜原文划亮" if v["evidence_clips"] else "")
          + (f" · {v['card_anims']} 镜文字层入场动效" if v.get("card_anims") else "")
          + (f" · {v['chart_clips']} 镜图表" if v.get("chart_clips") else "")
          + (f" · {v['video_clips']} 段视频素材" if v["video_clips"] else "")
          + ("" if v["subtitles_burned"] else " · 未烧字幕"))


if __name__ == "__main__":
    main()
