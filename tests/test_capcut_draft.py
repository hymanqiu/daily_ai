# -*- coding: utf-8 -*-
"""CapCut / 剪映草稿导出（build_capcut_draft.py）：时间线、关键帧、素材复制、字幕、B-roll 清单。离线。"""

import os, sys, json, struct, zlib, tempfile
_HERE = os.path.dirname(os.path.abspath(__file__))
_ROOT = os.path.dirname(_HERE)
sys.path.insert(0, os.path.join(_ROOT, "scripts"))
os.chdir(_ROOT)

import build_capcut_draft as C

ok = fail = 0
def check(name, cond, extra=""):
    global ok, fail
    if cond: ok += 1; print(f"  ✓ {name}")
    else:    fail += 1; print(f"  ✗ {name}  {extra}")

def png(path, w, h):
    """最小合法 PNG（只有 IHDR + IEND），够 png_size 读宽高。"""
    def chunk(t, d): return struct.pack(">I", len(d)) + t + d + struct.pack(">I", zlib.crc32(t + d) & 0xffffffff)
    open(path, "wb").write(b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0)) + chunk(b"IEND", b""))

SHOTS = tempfile.mkdtemp(prefix="daily_ai_capcut_shots_")
OUT = tempfile.mkdtemp(prefix="daily_ai_capcut_out_")
png(os.path.join(SHOTS, "intro.png"), 1920, 1080)
png(os.path.join(SHOTS, "shot_01.png"), 1920, 1080)
png(os.path.join(SHOTS, "shot_02.png"), 1920, 3240)      # 长截图
open(os.path.join(SHOTS, "narration.mp3"), "wb").write(b"\xff\xfb" * 100)
SL = {"date": "2026-10-07", "headline": "标题", "intro_image": "intro.png",
      "audio": {"file": "x/narration.mp3", "duration_sec": 20.0},
      "stories": [{"id": "s1", "url": "https://github.com/openai/math", "title": "OpenAI 数学稿", "source": "Blog"}],
      "shots": [{"id": 1, "kind": "take", "image": "shot_01.png", "image_kind": "card", "image_h": 1080, "start": 0.0, "dur": 8.0,
                 "cues": [{"text": "我更关心验证。", "start": 0.0, "dur": 4.0}, {"text": "而不是数字。", "start": 4.2, "dur": 3.8}]},
                {"id": 2, "kind": "screenshot", "story": "s1", "image": "shot_02.png", "image_kind": "page", "image_h": 3240, "host": "github.com",
                 "start": 8.5, "dur": 11.5, "cues": [{"text": "仓库在这里。", "start": 8.5, "dur": 11.5}], "broll": "官方演示"},
                {"id": 3, "kind": "outro", "image": "", "image_kind": "", "start": 20.0, "dur": 0.0, "cues": []}]}

print("1. PNG 尺寸与动效")
check("png_size 读 IHDR，读不出用画幅", C.png_size(os.path.join(SHOTS, "shot_02.png")) == (1920, 3240) and C.png_size("/nonexistent.png") == (C.W, C.H))
check("画幅 = 2560×1440（scripts/video_frame.py）", (C.W, C.H) == (2560, 1440))
clip, kfs = C.motion_for({"image_kind": "page"}, 2560, 4320, C._us(11.5))
check("长截图：按宽铺满（scale = 3）、从页顶（y=-2）滚到页底（y=+2）、最后 1 秒停住",
      abs(clip["scale"]["x"] - 3.0) < 1e-9 and abs(clip["transform"]["y"] + 2.0) < 1e-9 and kfs[0]["property_type"] == "KFTypePositionY"
      and [round(k["values"][0], 3) for k in kfs[0]["keyframe_list"]] == [-2.0, 2.0, 2.0]
      and kfs[0]["keyframe_list"][1]["time_offset"] == C._us(10.5))
s_cov, y_cov = C.cover_clip(2560, 4320)
check("叠层底图：铺满画布、顶部对齐（高图：按高适配后再放大 3 倍，y=-2）", abs(s_cov - 3.0) < 1e-9 and abs(y_cov + 2.0) < 1e-9
      and C.cover_clip(2560, 1440) == (1.0, 0.0) and abs(C.cover_clip(1600, 900)[0] - 1.0) < 1e-9)
clip_bg, kfs_bg = C.motion_for({"image_kind": "bg"}, 2560, 4320, C._us(5))
check("底图镜头：从铺满推近 5%", abs(clip_bg["scale"]["x"] - 3.0) < 1e-9 and kfs_bg[0]["property_type"] == "UNIFORM_SCALE"
      and abs(kfs_bg[0]["keyframe_list"][-1]["values"][0] - 3.0 * C.ZOOM) < 1e-9)
clip, kfs = C.motion_for({"image_kind": "card"}, 1920, 1080, C._us(8))
check("卡片：推近到 1.05", kfs[0]["property_type"] == "UNIFORM_SCALE" and kfs[0]["keyframe_list"][-1]["values"] == [C.ZOOM])

print("2. 草稿结构")
draft_dir = os.path.join(OUT, "草稿")
content, meta, copied, broll, subs = C.build_draft(SL, SHOTS, draft_dir, "一手 AI 日报 2026-10-07")
tracks = {t["type"]: t for t in content["tracks"]}
check("三条轨：视频 / 音频 / 文本", set(tracks) == {"video", "audio", "text"})
vs = tracks["video"]["segments"]
check("视频轨：片头 + 判断 1 段 + 长截图 3 段（第 3 镜没图留空档），首尾相接", len(vs) == 5 and vs[0]["target_timerange"]["start"] == 0
      and vs[1]["target_timerange"]["start"] == C._us(C.INTRO_SEC) and vs[2]["target_timerange"]["start"] == C._us(C.INTRO_SEC + 8.5)
      and all(vs[i]["target_timerange"]["start"] + vs[i]["target_timerange"]["duration"] == vs[i + 1]["target_timerange"]["start"]
              for i in range(1, 4)))
check("片段都带 clip / 关键帧 / 四个伴随素材引用", all(s.get("clip") and s["common_keyframes"] and len(s["extra_material_refs"]) == 4 for s in vs))
mats = content["materials"]
check("图片素材 type=photo、3 小时时长、尺寸正确", all(m["type"] == "photo" and m["duration"] == C.PHOTO_DUR_US for m in mats["videos"])
      and (mats["videos"][2]["width"], mats["videos"][2]["height"]) == (1920, 3240) and len(mats["videos"]) == 5)
check("素材路径指向草稿文件夹里的副本", all(os.path.dirname(m["path"]) == os.path.abspath(draft_dir) and os.path.isfile(m["path"]) for m in mats["videos"] + mats["audios"]))
a = tracks["audio"]["segments"][0]
check("音轨从片头之后开始、长度不超过时间线", a["target_timerange"]["start"] == C._us(C.INTRO_SEC) and a["target_timerange"]["duration"] <= content["duration"])
ts = tracks["text"]["segments"]
check("字幕 3 条，时间含片头偏移，位置在底部", len(ts) == 3 and ts[0]["target_timerange"]["start"] == C._us(C.INTRO_SEC) and ts[0]["clip"]["transform"]["y"] == C.SUB_Y)
check("文本素材 content 是 JSON 字符串、range 按 UTF-16", json.loads(mats["texts"][0]["content"])["styles"][0]["range"] == [0, 7])
check("版本标记：new_version 与 app_version", content["new_version"] == C.NEW_VERSION and content["platform"]["app_version"] == C.APP_VERSION)
check("meta 指向文件夹、时长一致", meta["draft_fold_path"] == os.path.abspath(draft_dir) and meta["tm_duration"] == content["duration"])
check("复制了 4 个素材文件", sorted(copied) == ["intro.png", "narration.mp3", "shot_01.png", "shot_02.png"])

print("3. SRT 与 B-roll 清单")
srt = C.build_srt(subs)
check("SRT 从 1 编号、时间格式", srt.startswith("1\n00:00:02,500 --> 00:00:06,500\n我更关心验证。"))
check("清单：每镜时间段、旁白、建议；截图镜带来源", "## 02 · 截图 · 00:11–00:22" in broll and "github.com/openai/math" in broll and "官方演示" in broll and "## 01 · 判断" in broll)

print("4. 片头图登记了但文件不在 → 不加片头，音轨 / 字幕不后移")
sl2 = dict(SL, intro_image="missing_intro.png")
c2, _, copied2, _, subs2 = C.build_draft(sl2, SHOTS, os.path.join(OUT, "草稿2"), "x")
t2 = {t["type"]: t for t in c2["tracks"]}
check("视频轨从 0 开始、音轨 / 字幕也从 0 开始", t2["video"]["segments"][0]["target_timerange"]["start"] == 0
      and t2["audio"]["segments"][0]["target_timerange"]["start"] == 0 and t2["text"]["segments"][0]["target_timerange"]["start"] == 0)
check("没有复制片头图", "intro.png" not in copied2)

print("5. 草稿文件名：新旧两个都写")
check("DRAFT_FILES 含 draft_info.json 与 draft_content.json", set(C.DRAFT_FILES) == {"draft_info.json", "draft_content.json"})

print("6. export_draft：暂存 + 安装；已有同名草稿绝不覆盖；软件目录发现")
SL3 = dict(SL, take_approved=True)
inst = tempfile.mkdtemp(prefix="daily_ai_capcut_inst_")
r1 = C.export_draft(SL3, SHOTS, os.path.join(OUT, "root"), install_dir=inst)
check("装进软件目录，名字 = 文件夹名", os.path.basename(r1["installed"]) == "一手_AI_日报_2026-10-07" and r1["installed_name"] == "一手_AI_日报_2026-10-07" and not r1["warnings"])
open(os.path.join(r1["installed"], "mine.txt"), "w").write("keep")
r2 = C.export_draft(SL3, SHOTS, os.path.join(OUT, "root"), install_dir=inst)
r3 = C.export_draft(SL3, SHOTS, os.path.join(OUT, "root"), install_dir=inst)
check("同名再装 → _2、_3，原草稿与改动都在", r2["installed_name"].endswith("_2") and r3["installed_name"].endswith("_3") and os.path.isfile(os.path.join(r1["installed"], "mine.txt")))
d2 = json.load(open(os.path.join(r2["installed"], "draft_info.json")))
check("副本里的素材路径指向副本自己", all(m["path"].startswith(r2["installed"]) for m in d2["materials"]["videos"] + d2["materials"]["audios"]))
check("没批准 → 警告", C.export_draft(dict(SL, take_approved=False), SHOTS, os.path.join(OUT, "root2"))["warnings"])
check("unique_dir", C.unique_dir(inst, "不存在") == "不存在" and C.unique_dir(inst, "一手_AI_日报_2026-10-07") == "一手_AI_日报_2026-10-07_4")
try:
    C.export_draft(SL3, SHOTS, os.path.join(OUT, "root"), install_dir="/nonexistent/dir"); check("软件目录不存在 → 报错", False)
except FileNotFoundError:
    check("软件目录不存在 → 报错", True)
ad = C.app_dirs()
check("app_dirs 返回 capcut / jianying 两个键", set(ad) == {"capcut", "jianying"})

print(f"\n{ok} passed, {fail} failed")
sys.exit(1 if fail else 0)
