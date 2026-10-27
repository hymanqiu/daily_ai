# -*- coding: utf-8 -*-
"""新闻视频竖屏试水版（build_vertical_video.py）· 折行、标题 / 字幕时间段、单件截取、ffmpeg 调用、干净横屏缓存。

全部离线：用假的 ffmpeg 执行器记录命令而不真的编码；不需要 ffmpeg、不联网、不需要密钥。
"""

import os, sys, json, copy, tempfile
_HERE = os.path.dirname(os.path.abspath(__file__))
_ROOT = os.path.dirname(_HERE)
sys.path.insert(0, os.path.join(_ROOT, "scripts"))
os.chdir(_ROOT)

import build_vertical_video as VV

ok = fail = 0
def check(name, cond, extra=""):
    global ok, fail
    if cond: ok += 1; print(f"  ✓ {name}")
    else:    fail += 1; print(f"  ✗ {name}  {extra}")

TMP = tempfile.mkdtemp(prefix="daily_ai_vertical_")
for n in ("intro.png", "shot_01.png", "shot_02.png", "shot_03.png", "shot_04.png"):
    open(os.path.join(TMP, n), "wb").write(b"png")
open(os.path.join(TMP, "narration.mp3"), "wb").write(b"mp3")

SL = {
    "date": "2026-10-18", "take_approved": True, "intro_image": "intro.png", "headline": "整期标题",
    "audio": {"file": os.path.join(TMP, "narration.mp3"), "duration_sec": 30.0},
    "stories": [{"id": "s1", "title": "第一件事的标题"}],
    "shots": [
        {"id": 1, "kind": "hook", "image": "shot_01.png", "image_kind": "card", "image_h": 1080, "start": 0.0, "dur": 9.0,
         "cues": [{"text": "开场一句，", "start": 0.0, "dur": 4.0}]},
        {"id": 2, "kind": "chapter", "story": "s1", "image": "shot_02.png", "image_kind": "bg", "image_h": 1080,
         "start": 9.5, "dur": 5.0, "cues": [{"text": "首先看{这件事}。", "start": 9.5, "dur": 5.0}]},
        {"id": 3, "kind": "screenshot", "story": "s1", "image": "shot_03.png", "image_kind": "page", "image_h": 3240,
         "host": "github.com", "start": 15.0, "dur": 10.0, "cues": [{"text": "仓库在这里。", "start": 15.0, "dur": 10.0}]},
        {"id": 4, "kind": "outro", "image": "shot_04.png", "image_kind": "card", "image_h": 1080,
         "start": 25.5, "dur": 4.5, "cues": [{"text": "明天见。", "start": 25.5, "dur": 4.5}]},
    ],
}

print("1. 折行")
check("短句不折", VV.wrap("一句话。", 15, 3) == ["一句话。"])
ls = VV.wrap("据Mistral官方公告，本轮融资由三星电子领投，参与领投的是工业科技企业。", 15, 3)
check("长句均衡折成多行、每行不超宽", len(ls) >= 2 and all(sum(w for _, w in VV._tokens(x)) <= 15.5 for x in ls), ls)
check("英文单词不拆开", any("Mistral" in x for x in ls))
check("标点不落行首", all(x[0] not in VV.PUNCT_HEAD for x in ls), ls)
ls = VV.wrap("字" * 80, 10, 3)
check("超出行数 → 截断加省略号", len(ls) == 3 and ls[-1].endswith("…"), ls)

print("2. 标题与字幕")
from build_news_video import shot_windows
wins, intro = shot_windows(SL)
spans = VV.title_spans(SL, wins, intro)
check("片头 + 开场 = 整期标题（合并成一段），件内 = 这件事标题，收尾回整期标题",
      [t for _, _, t in spans] == ["整期标题", "第一件事的标题", "整期标题"] and spans[0][0] == 0.0, spans)
sl_c = dict(SL, cover_title="封面短标题")
check("有 cover_title → 开场镜顶部用它，收尾仍是整期标题",
      [t for _, _, t in VV.title_spans(sl_c, wins, intro)] == ["整期标题", "封面短标题", "第一件事的标题", "整期标题"]
      or [t for _, _, t in VV.title_spans(sl_c, wins, intro)][:2] == ["整期标题", "封面短标题"], VV.title_spans(sl_c, wins, intro))
ass = VV.build_ass(SL, wins, intro)
check("竖屏 PlayRes 1080×1920", "PlayResX: 1080" in ass and "PlayResY: 1920" in ass)
check("字幕去掉花括号、句末逗号", "首先看这件事。" in ass and "开场一句，" not in ass and ",Sub,,0,0,0,,开场一句" in ass)
check("来源角标只给截图镜", ass.count(",Badge,") == 1 and "来源 · github.com" in ass)
check("顶部账号名 + 合集 + 日期（小红书 / 抖音用 AI晨读，不再是 NeuronX）", "AI晨读 · 每日晨读  10.18" in ass and "NeuronX" not in ass)
t0, t1 = VV.story_range(SL, wins, "s1")
check("单件时间段 = 章节镜起点到最后一镜终点", abs(t0 - (2.5 + 9.5)) < 1e-6 and abs(t1 - (2.5 + 25.5)) < 1e-6, (t0, t1))
a1 = VV.build_ass(SL, wins, intro, t0, t1)
check("单件 ASS：时间从 0 起、只留这段", ",Sub,,0,0,0,,首先看这件事。" in a1 and "Dialogue: 2,0:00:00.00," in a1 and "明天见" not in a1)
try:
    VV.story_range(SL, wins, "s9"); check("没有这件事 → 报错", False)
except ValueError:
    check("没有这件事 → 报错", True)

print("3. 渲染流程（假 ffmpeg）")
calls = []
def fake_runner(args, cwd, timeout=0):
    calls.append(args)
    out = args[-1]
    open(os.path.join(cwd, out) if not os.path.isabs(out) else out, "wb").write(b"mp4")
OUT = os.path.join(TMP, "vertical")
logs = []
outs = VV.build(copy.deepcopy(SL), TMP, OUT, stories=(None, "s1"), runner=fake_runner, log=logs.append)
check("出整期 + 单件两条", [os.path.basename(p) for p in outs] == ["2026-10-18_vertical.mp4", "2026-10-18_s1_vertical.mp4"])
check("干净横屏不烧字幕", not any(any("ass=" in str(x) for x in c) for c in calls[:-2]))
check("干净横屏落到缓存 clean.mp4", os.path.exists(os.path.join(OUT, "clean.mp4")) and os.path.exists(os.path.join(OUT, "clean.json")))
whole, one = calls[-2], calls[-1]
fc = whole[whole.index("-filter_complex") + 1]
check("竖屏合成：模糊铺底 1080×1920 + 横屏裁 4:3 缩到 1080×810 放在 VID_Y + 烧 ASS",
      "gblur" in fc and "scale=1080:1920" in fc and f"crop={VV.CROP_W}:" in fc and f"scale=1080:{VV.VID_H}" in fc
      and VV.VID_H == 810 and f"overlay=0:{VV.VID_Y}" in fc and "ass=2026-10-18_vertical.ass" in fc)
check("整期不截取、不淡入淡出", "-ss" not in whole and "fade=t=in" not in fc)
fc1 = one[one.index("-filter_complex") + 1]
check("单件：-ss / -t 截取 + 音画淡入淡出", one[:2] == ["-ss", f"{t0:.3f}"] and "-t" in one and "fade=t=in" in fc1 and "-af" in one)
_o = one[one.index("-filter_complex"):]
check("单件：输出端也 -t 截到这段长度（黑底是无限长的，不截结尾会多出一段纯黑）", "-t" in _o and _o[_o.index("-t") + 1] == f"{t1 - t0:.3f}")
_w = whole[whole.index("-filter_complex"):]
check("整期：量不出横屏时长 → -shortest 兜底", "-shortest" in _w)
n = len(calls)
VV.build(copy.deepcopy(SL), TMP, OUT, stories=("s1",), runner=fake_runner, log=logs.append)
check("素材与分镜没变 → 复用干净横屏，只合成一次", len(calls) == n + 1 and "干净横屏：复用缓存" in logs)
sl2 = copy.deepcopy(SL); sl2["shots"][2]["cues"][0]["text"] = "改过的旁白。"
VV.build(sl2, TMP, OUT, stories=("s1",), runner=fake_runner, log=logs.append)
check("分镜表改了 → 重渲干净横屏", len(calls) > n + 2)
check("横屏分镜表不被回写 video 字段", "video" not in SL)

vs = VV.vertical_shots(SL)
check("竖屏章节镜：去掉章节卡，改放这件事的第一张素材", vs["shots"][1]["image"] == "shot_03.png"
      and vs["shots"][1]["image_kind"] == "page" and vs["shots"][1]["image_h"] == 3240 and not vs["shots"][1].get("overlay"))
check("竖屏章节镜：时间轴不动、原分镜表不改", vs["shots"][1]["start"] == 9.5 and SL["shots"][1]["image"] == "shot_02.png")
check("开场 / 收尾镜不受影响", vs["shots"][0] == SL["shots"][0] and vs["shots"][3] == SL["shots"][3])
_alone = copy.deepcopy(SL); _alone["shots"] = _alone["shots"][:2]
check("这件事只有章节镜 → 保持原样", VV.vertical_shots(_alone)["shots"][1]["image"] == "shot_02.png")
_ls = VV.left_spans(SL, wins, intro)
check("靠左裁的时间段：片头 + 开场卡合并，章节镜换成截图后不算，收尾卡算", _ls == [[0.0, 2.5 + 9.5], [wins[3]["start"], wins[3]["start"] + wins[3]["dur"]]], _ls)
check("crop 表达式：卡片段取 0、其余居中（单件按 t0 平移、截掉段外）",
      VV.crop_x(_ls, t0, t1) == str((VV.V.W - VV.CROP_W) // 2) and "between(t\\,0.000\\,12.000)" in VV.crop_x(_ls))

# ── 单件开头的串场话 ──
_comma = {"cues": [{"text": "接下来，DeepSeek开源推理框架DeepInfer，", "start": 10.0, "dur": 3.2},
                   {"text": "此次开放的是离线推理能力。", "start": 13.2, "dur": 2.1}]}
_p = VV.plan_trim(_comma, lambda a, b: [(9.6, 10.1), (10.5, 10.72), (11.3, 11.42)])
check("逗号型：在「接下来，」后的停顿处切，字幕删掉这几个字", _p and abs(_p[0] - 10.68) < 1e-6
      and _p[1][0]["text"] == "DeepSeek开源推理框架DeepInfer，" and _p[1][0]["start"] == _p[0] and len(_p[1]) == 2, _p)
check("逗号型：转折词附近没有停顿 → 不切", VV.plan_trim(_comma, lambda a, b: [(9.6, 10.1), (12.5, 12.7)]) is None)
_own = {"cues": [{"text": "另外，", "start": 5.0, "dur": 0.5}, {"text": "Google开源Harness，", "start": 5.5, "dur": 2.0}]}
_p = VV.plan_trim(_own, lambda a, b: [(4.6, 5.1), (5.55, 5.7)])
check("转折词单独一个 cue：整个 cue 去掉", _p and _p[1][0]["text"] == "Google开源Harness，" and len(_p[1]) == 1, _p)
_sent = {"cues": [{"text": "再来看vLLM。", "start": 20.0, "dur": 1.9}, {"text": "这个推理框架发布v0.32.0，", "start": 21.9, "dur": 2.7}]}
_p = VV.plan_trim(_sent, lambda a, b: [(19.6, 20.4), (21.8, 22.2)])
check("「再来看X。」型：整句拿掉，从下一句开始", _p and abs(_p[0] - 22.16) < 1e-6 and [c["text"] for c in _p[1]] == ["这个推理框架发布v0.32.0，"]
      and _p[1][0]["start"] == _p[0], _p)
check("开头不是串场话 → 不切", VV.plan_trim({"cues": [{"text": "OpenAI发布GPT-7。", "start": 1.0, "dur": 2.0}]}, lambda a, b: []) is None)
check("没有配音原轨（找不到停顿）→ 不切", VV.plan_trim(_comma, lambda a, b: []) is None)

_look = {"cues": [{"text": "再来看生物研究，", "start": 30.0, "dur": 1.6}, {"text": "Claude内部研究模型参与设计的蛋白，", "start": 31.6, "dur": 2.8}]}
_p = VV.plan_trim(_look, lambda a, b: [(29.6, 30.2), (31.55, 31.8)])
check("「再来看X，」型：切到逗号后，从下一个 cue 开始", _p and [c["text"] for c in _p[1]] == ["Claude内部研究模型参与设计的蛋白，"] and "再来看生物研究，" in _p[2], _p)

check("长的转折词优先匹配（「最后看」不被「最后」截走）", VV.TRANSITION_RE.match("最后看安全，").group(0) == "最后看")

print(f"\n{ok} passed, {fail} failed")
sys.exit(1 if fail else 0)
