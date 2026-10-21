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
check("长截图 → 下滚 crop 按 t 求值（2560×1440 画幅）", "crop=2560:1440:0:'(ih-oh)*(0.0000+(1.0000-0.0000)*min(1,t/" in f)
st, dyn = V.motion_parts(wins[1])
check("动效分成只算一次的静态缩放 + 逐帧的 crop", st.startswith("scale=2560:-2") and dyn.startswith("crop=") and f == st + "," + dyn)
f = V.motion_filter(wins[0])
check("卡片 → 推近（scale 按帧求值），系数起点离开 1（ffmpeg 6.1 透传帧 + 淡出会段错误）", "eval=frame" in f and f"({V.ZOOM_BASE}+{V.ZOOM}*t/" in f and V.ZOOM_BASE > 1)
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
check("最终拼接：concat 视频流直接复制（不再重编）+ 音轨延后片头", "clips.txt" in final and "copy" in final
      and final[final.index("-c:v") + 1] == "copy" and "ass=" not in " ".join(final) and any("adelay=2500:all=1" in a for a in final))
first_clip = calls[1]
_fc = first_clip[first_clip.index("-filter_complex") + 1]
check("字幕在每段渲染时烧：pts 先挪到段在成片里的起点、烧 ASS、再挪回 0",
      f"setpts=PTS+{V.INTRO_SEC:.3f}/TB,ass=2026-10-07.ass,setpts=PTS-STARTPTS" in _fc, _fc)
check("每段按成片参数编码（fast / CRF 20），段长由输出 -t 决定，静态图不用 -loop 1 而用 loop 滤镜",
      "-preset" in first_clip and first_clip[first_clip.index("-preset") + 1] == V.PRESET and first_clip[first_clip.index("-crf") + 1] == V.CRF
      and "-loop" not in first_clip and V.LOOP in _fc and first_clip[first_clip.index("-t") + 1] == f"{wins[0]['dur']:.3f}")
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
check("默认编码参数：一遍 fast / CRF 20，画幅 2560×1440", V.PRESET == "fast" and V.CRF == "20" and (V.W, V.H) == (2560, 1440))

print("背景：非满屏画面模糊放大铺满压暗做底（ffmpeg 6.1 可用的 split / scale / gblur / lutyuv / overlay）")
chain, lab = V.plate_chain({"image_kind": "tweet"})
check("推文：split 两路，底一路缩小→模糊→压暗→放大，主图一路缩到约 1300 宽居中叠上",
      chain.startswith("[0:v]split[bg][fg]") and "gblur=sigma=" in chain and "lutyuv=y=16+(val-16)*" in chain
      and f"scale={V.W}:{V.H}:flags=bicubic[bgd]" in chain and f"scale=w='min({V.TWEET_W},iw*2)'" in chain
      and f"overlay=({V.W}-w)/2:({V.H}-h)/2" in chain and lab == "[plate]" and 1250 <= V.TWEET_W <= 1350)
chain_og, _ = V.plate_chain({"image_kind": "og"})
check("og / 配图：主图最多放大 2 倍、不超过显示框", f"scale=w='min({V.FRAME_W},iw*2)':h='min({V.FRAME_H},ih*2)'" in chain_og
      and V.FRAME_W < V.W and V.FRAME_H < V.H)
chain_bg, _ = V.plate_chain({"image_kind": "bg"})
check("叠层底图：只有模糊压暗底、没有前景、模糊更轻", "split" not in chain_bg and "overlay" not in chain_bg
      and f"gblur=sigma={V.OV_BLUR}" in chain_bg and V.OV_BLUR < V.BG_BLUR)
check("底板取景偏上（长页 / 推文看得到头部）", "(ih-oh)*0.25" in chain_bg)
check("满屏画面（卡片 / 网页截图）不做底板", V.plate_chain({"image_kind": "card"}) == ("", "[0:v]") and V.plate_chain({"image_kind": "page"})[0] == "")
check("所有滤镜都是 ffmpeg 6.1 有的", all(x in chain for x in ("split", "scale=", "crop=", "gblur", "lutyuv", "overlay")) and "eq=" not in chain)

print("段长对齐整帧：每段 -t 是 1/30 的整数倍、首尾相接、总和 = 音轨 -t")
_segs = V.snap_to_frames([{"start": 2.5, "dur": 3.881}, {"start": 6.381, "dur": 3.881}, {"start": 10.262, "dur": 3.88}])
check("按绝对帧号取整：相邻段首尾相接、每段整帧", all(abs(g["dur"] * 30 - round(g["dur"] * 30)) < 1e-4 for g in _segs)
      and abs(_segs[0]["start"] + _segs[0]["dur"] - _segs[1]["start"]) < 1e-9 and abs(sum(g["dur"] for g in _segs) - (round(14.142 * 30) - 75) / 30) < 1e-6, _segs)
calls.clear()
V.build(copy.deepcopy(SL), TMP, TMP, allow_draft=True, runner=fake_runner, log=lambda m: None, burn=True)
_ts = [float(c[len(c) - c[::-1].index("-t")]) for c in calls[:-1]]          # 每段最后一个 -t（输出选项）
_tot = float(calls[-1][calls[-1].index("-t") + 1])
check("整条合成：各段 -t 都是整帧、总和等于音轨截断的 -t", all(abs(t * 30 - round(t * 30)) < 1e-4 for t in _ts) and abs(sum(_ts) - _tot) < 1e-3, (_ts, _tot))

print("视频素材段 / 角标 / 品牌字")
_calls = []
def _rec(args, cwd, timeout=0): _calls.append(args)
open(os.path.join(TMP, "v.mp4"), "wb").write(b"mp4")
V.render_clip(os.path.join(TMP, "v.mp4"), {"dur": 5.0, "start": 10.0, "image_kind": "video", "offset": 5.0, "first": False, "last": True}, "c.mp4", TMP, _rec, ass_name="x.ass")
a = _calls[-1]; fcv = a[a.index("-filter_complex") + 1]
check("视频素材：-ss 从起点截、统一帧率、末尾停帧、模糊底 + 居中、淡出、烧字幕、输出 -t 截到段长",
      a[a.index("-ss") + 1] == "5.000" and fcv.startswith("[0:v]fps=30,tpad=stop=-1:stop_mode=clone[s0];[s0]split")
      and "fade=t=out" in fcv and "fade=t=in" not in fcv and "setpts=PTS+10.000/TB,ass=x.ass" in fcv and V.LOOP not in fcv
      and a[a.index("-t") + 1] == "5.000" and "-an" in a)
V.render_clip("", {"dur": 3.0, "start": 0.0, "image_kind": "card", "first": True, "last": True}, "c.mp4", TMP, _rec)
check("缺图 → lavfi 黑场，同样走 -t", any("color=c=black" in x for x in _calls[-1]) and V.LOOP not in _calls[-1][_calls[-1].index("-filter_complex") + 1])
check("来源角标：截图 / 推文 / og 镜都有", any(",Badge," in ln and "x.com" in ln for ln in V.build_subtitles(
      {"shots": []}, [{"id": 1, "kind": "screenshot", "start": 0, "dur": 5, "image_kind": "tweet", "host": "x.com"}], 0)[0].splitlines()))
_wins = [{"id": 1, "kind": "take", "start": 2.5, "dur": 5, "image_kind": "card", "host": ""},
         {"id": 2, "kind": "chapter", "start": 7.5, "dur": 5, "image_kind": "bg", "host": ""},
         {"id": 3, "kind": "screenshot", "start": 12.5, "dur": 5, "image_kind": "page", "host": "a.com"},
         {"id": 4, "kind": "outro", "start": 17.5, "dur": 5, "image_kind": "card", "host": ""}]
check("品牌角标：只盖在没有品牌字的镜头上，相邻合并成一段", V.brand_spans(_wins) == [(7.5, 17.5)])
_ass = V.build_subtitles({"shots": []}, _wins, 2.5)[0]
check("ASS：PlayRes = 画幅、字号按 4/3 放大、Brand 样式在右下", "PlayResX: 2560" in _ass and f"Style: Sub,{V.SUB_FONT},77," in _ass
      and "Style: Brand," in _ass and ",Brand,,0,0,0,,NeuronX · 一手 AI 日报" in _ass)

_c0 = V.audio_chain(0, 20.0)
_c1 = V.audio_chain(0, 20.0, "/x/bgm.mp3")
check("背景音乐：没有 bgm 时旁白链原样（只有 apad，没有 amix）", "amix" not in _c0 and _c0.endswith("[a]") and "apad=whole_dur=20.000" in _c0)
check("背景音乐：有 bgm 时压低音量 + 旁白压音 + 片尾淡出 + 以旁白定长", f"volume={V.BGM_VOLUME}" in _c1 and "sidechaincompress" in _c1
      and "afade=t=out:st=18.000" in _c1 and "amix=inputs=2:duration=first" in _c1 and "apad=whole_dur=20.000" in _c1, _c1)
_calls2 = []
V.assemble(["a.mp4"], "/n.mp3", 0, "o.mp4", tempfile.mkdtemp(), runner=lambda a, c: _calls2.append(a), total=20.0, bgm="/x/bgm.mp3")
_a = _calls2[0]
check("背景音乐：作为第 3 个输入，-stream_loop -1 循环，仍用 -t 截断", "-stream_loop" in _a and _a[_a.index("-stream_loop") + 1:_a.index("-stream_loop") + 4] == ["-1", "-i", "/x/bgm.mp3"] and "-t" in _a and "-shortest" not in _a, _a)

print(f"\n{ok} passed, {fail} failed")
sys.exit(1 if fail else 0)
