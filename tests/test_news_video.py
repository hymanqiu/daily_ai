# -*- coding: utf-8 -*-
"""新闻视频第四步（build_news_video.py）· 时间线、动效滤镜、字幕、审核门控、ffmpeg 调用序列。

全部离线：用假的 ffmpeg 执行器记录命令而不真的编码；不需要 ffmpeg、不联网、不需要密钥。
"""

import os, sys, json, copy, tempfile
_HERE = os.path.dirname(os.path.abspath(__file__))
_ROOT = os.path.dirname(_HERE)
sys.path.insert(0, os.path.join(_ROOT, "scripts"))
os.chdir(_ROOT)

import build_news_video as V

ok = fail = 0
def check(name, cond, extra=""):
    global ok, fail
    if cond: ok += 1; print(f"  ✓ {name}")
    else:    fail += 1; print(f"  ✗ {name}  {extra}")

TMP = tempfile.mkdtemp(prefix="daily_ai_video_")
for n in ("intro.png", "shot_01.png", "shot_02.png", "shot_03.png"):      # 没有 shot_04.png → 黑场
    open(os.path.join(TMP, n), "wb").write(b"png")
open(os.path.join(TMP, "narration.mp3"), "wb").write(b"mp3")

SL = {
    "date": "2026-10-07", "take_approved": False, "intro_image": "intro.png",
    "audio": {"file": os.path.join(TMP, "narration.mp3"), "duration_sec": 30.0},
    "shots": [
        {"id": 1, "kind": "take", "image": "shot_01.png", "image_kind": "card", "image_h": 1080, "start": 0.0, "dur": 9.0,
         "cues": [{"text": "我更关心{验证}。", "start": 0.0, "dur": 4.0}, {"text": "而不是数字。", "start": 4.2, "dur": 4.8}]},
        {"id": 2, "kind": "screenshot", "story": "s1", "image": "shot_02.png", "image_kind": "page", "image_h": 3240, "host": "github.com",
         "start": 9.5, "dur": 10.0, "cues": [{"text": "仓库在这里。", "start": 9.5, "dur": 10.0}]},
        {"id": 3, "kind": "quote", "story": "s1", "image": "shot_03.png", "image_kind": "card", "image_h": 1080,
         "start": 20.0, "dur": 5.0, "cues": [{"text": "一句话。", "start": 20.0, "dur": 5.0}]},
        {"id": 4, "kind": "outro", "image": "shot_04.png", "image_kind": "card", "image_h": 1080,
         "start": 25.5, "dur": 4.5, "cues": [{"text": "明天见。", "start": 25.5, "dur": 4.5}]},
    ],
}

print("1. 镜头窗口：片头偏移、窗口到下一镜、片尾停留")
wins, intro = V.shot_windows(SL)
check("有片头图 → 偏移 2.5s", intro == V.INTRO_SEC and wins[0]["start"] == V.INTRO_SEC)
check("窗口 = 到下一镜 start", abs(wins[0]["dur"] - 9.5) < 1e-6 and abs(wins[1]["dur"] - 10.5) < 1e-6)
check("最后一镜到音频结束 + 片尾停留", abs(wins[-1]["dur"] - (30.0 - 25.5 + V.TAIL_SEC)) < 1e-6)
check("截图镜带 host", wins[1]["host"] == "github.com")
sl2 = copy.deepcopy(SL); sl2.pop("intro_image")
check("没有片头图 → 偏移 0", V.shot_windows(sl2)[1] == 0.0 and V.shot_windows(sl2)[0][0]["start"] == 0.0)
sl3 = copy.deepcopy(SL); sl3["shots"][1]["start"] = 9.05
check("窗口有下限", V.shot_windows(sl3)[0][0]["dur"] >= V.MIN_SHOT)

print("2. 动效滤镜")
f = V.motion_filter(wins[1])
check("长截图 → 下滚 crop 按 t 求值", "crop=1920:1080:0:'(ih-oh)*(0.0000+(1.0000-0.0000)*min(1,t/" in f)
f = V.motion_filter(wins[0])
check("卡片 → 推近（scale 按帧求值）", "eval=frame" in f and f"1+{V.ZOOM}*t/" in f)
short = dict(wins[1], image_h=1080)
check("不够高的截图不下滚、按卡片推近", "eval=frame" in V.motion_filter(short))
cf = V.clip_filter(wins[0])
check("首尾淡入淡出 + 30fps + yuv420p", "fade=t=in" in cf and "fade=t=out" in cf and "fps=30" in cf and "yuv420p" in cf)

print("3. 字幕：偏移、转义、角标只给截图镜")
ass, srt = V.build_subtitles(SL, wins, intro)
check("ASS 含样式与逐句 Dialogue", "Style: Sub," in ass and ass.count("Dialogue: 0,") == 5)
check("花括号被去掉（ASS 控制符）", "{验证}" not in ass and "我更关心验证。" in ass)
check("时间含片头偏移", "Dialogue: 0,0:00:02.50,0:00:06.50,Sub" in ass)
check("角标只有截图镜一条", ass.count("Style: Badge") == 1 and ass.count(",Badge,") == 1 and "来源 · github.com" in ass)
check("SRT 编号与时间格式", srt.startswith("1\n00:00:02,500 --> 00:00:06,500\n我更关心验证。") and "\n5\n" in srt)
check("字体按平台 / 环境变量", V.SUB_FONT)

print("4. 审核门控")
calls = []
def fake_runner(args, cwd, timeout=0):
    calls.append(args)
    out = args[-1]
    open(os.path.join(cwd, out) if not os.path.isabs(out) else out, "wb").write(b"mp4")
try:
    V.build(copy.deepcopy(SL), TMP, TMP, runner=fake_runner, log=lambda m: None, burn=True)
    check("未审核拒绝出片", False)
except PermissionError:
    check("未审核拒绝出片", True)
check("拒绝时没调 ffmpeg", calls == [])

print("5. 合成序列：片头 + 每镜片段 + 最终拼接；缺图黑场；写回 video 元数据")
calls.clear()
sl = copy.deepcopy(SL)
V.probe = lambda p: 33.0
v = V.build(sl, TMP, TMP, allow_draft=True, keep_clips=True, runner=fake_runner, log=lambda m: None, burn=True)
check("调用次数 = 片头 + 6 段（判断 1、截图 3、引语 1、收尾 1）+ 1 次拼接", len(calls) == 8, len(calls))
check("片头片段用 intro.png", any("intro.png" in a for a in calls[0]) and calls[0][-1] == "intro.mp4")
check("缺图镜用黑场", any("color=c=black" in a for a in calls[6]) and calls[6][-1] == "clip_04_0.mp4")
final = calls[-1]
check("最终拼接：concat + 烧字幕 + 音轨延后片头", "clips.txt" in final and any("ass=2026-10-07.ass" in a for a in final)
      and any("adelay=2500:all=1" in a for a in final))
_t = final[final.index("-t") + 1] if "-t" in final else ""
_fc = next((a for a in final if "apad" in a), "")
check("音频补到明确的总时长（apad=whole_dur）并用 -t 截断，不再用 -shortest（ffmpeg 6.1 下会空转报 No space left）",
      "-shortest" not in final and _t and f"apad=whole_dur={_t}" in _fc and float(_t) > V.INTRO_SEC, (_t, _fc))
check("片段清单与字幕文件落盘", os.path.exists(os.path.join(TMP, "clips", "clips.txt")) and os.path.exists(os.path.join(TMP, "2026-10-07.srt"))
      and os.path.exists(os.path.join(TMP, "2026-10-07.ass")))
check("video 元数据", v["file"].endswith("2026-10-07.mp4") and v["duration_sec"] == 33.0 and v["shots"] == 4 and v["segments"] == 6
      and v["missing_images"] == 1 and v["intro_sec"] == V.INTRO_SEC and v["subtitles_burned"] is True)
calls.clear()
V.build(copy.deepcopy(SL), TMP, TMP, allow_draft=True, runner=fake_runner, log=lambda m: None, burn=False)
check("无 libass → 不烧字幕", not any("ass=" in a for a in calls[-1]))
check("不保留中间片段时清掉 clips/", not os.path.exists(os.path.join(TMP, "clips")))

print("6. 片头图登记了但文件不在 → 不加片头，不渲染黑场")
calls.clear()
sl = copy.deepcopy(SL); sl["intro_image"] = "missing_intro.png"
v = V.build(sl, TMP, TMP, allow_draft=True, runner=fake_runner, log=lambda m: None, burn=True)
check("跳过片头：5 次调用、偏移 0、音轨不延后", len(calls) == 7 and v["intro_sec"] == 0 and any("adelay=0:all=1" in a for a in calls[-1]))

print("7. 缺配音 → 报错")
sl = copy.deepcopy(SL); sl["audio"] = {"file": "/nonexistent/x.mp3"}
d2 = tempfile.mkdtemp()
try:
    V.build(sl, d2, d2, allow_draft=True, runner=fake_runner, log=lambda m: None, burn=True)
    check("找不到配音抛错", False)
except FileNotFoundError:
    check("找不到配音抛错", True)


print("ffmpeg 报错：坏帧噪音折叠、真正的错误留下、返回码 / 信号写清楚")
_err = "\n".join(["[mp3float @ 0x1] Header missing", "[aist#1:0/mp3 @ 0x2] Error submitting packet to decoder: Invalid data found when processing input"] * 150
                 + ["[out#0/mp4 @ 0x3] Error opening output files: No space left on device", "Conversion failed!"])
_t = V.ffmpeg_error_text(_err)
check("噪音折叠成一行计数", "另有 300 行解码坏帧警告已折叠" in _t and "Header missing" not in _t, _t[:200])
check("真正的错误保留", "No space left on device" in _t and "Conversion failed!" in _t)
_e = V.FfmpegError(1, _err, ["ffmpeg"])
check("异常信息带退出码和真正的错误", "退出码 1" in str(_e) and "Conversion failed!" in str(_e))
check("被信号终止写明可能是内存不足", "信号 9" in str(V.FfmpegError(-9, "", ["ffmpeg"])))
check("没有输出也有一句说明", "没有输出报错" in V.ffmpeg_error_text(""))
check("默认编码参数：成片 fast / CRF 23，片段 ultrafast", V.PRESET == "fast" and V.CRF == "23" and V.CLIP_PRESET == "ultrafast")

print(f"\n{ok} passed, {fail} failed")
sys.exit(1 if fail else 0)
