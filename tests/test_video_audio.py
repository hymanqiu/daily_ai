# -*- coding: utf-8 -*-
"""新闻视频第三步（build_video_audio.py）· 按句配音与时间轴。

全部离线：用假的 TTS（写一个空文件、按字数算时长）替代真实引擎，验证切句、字幕切分、
时间轴单调且与镜头对齐、播客大模型按轮对回与缺轮回退、写回字段。不联网、不需要密钥、不需要 ffmpeg。
串音检查（测音高、拼接）要 numpy：没装就跳过那几条（CI 的测试环境不装第三方库）。
"""

import os, sys, json, copy, tempfile, re
_HERE = os.path.dirname(os.path.abspath(__file__))
_ROOT = os.path.dirname(_HERE)
sys.path.insert(0, os.path.join(_ROOT, "scripts"))
os.chdir(_ROOT)

import build_video_audio as A
import tts

ok = fail = 0
def check(name, cond, extra=""):
    global ok, fail
    if cond: ok += 1; print(f"  ✓ {name}")
    else:    fail += 1; print(f"  ✗ {name}  {extra}")

TMP = tempfile.mkdtemp(prefix="daily_ai_vaudio_")
SL = {
    "date": "2026-10-07", "headline": "x",
    "stories": [{"id": "s1", "url": "https://a.com/1", "title": "t", "source": "Blog"}],
    "shots": [
        {"id": 1, "kind": "hook", "narration": "我更关心验证。而不是 722 篇这个数字！"},
        {"id": 2, "kind": "chapter", "story": "s1", "narration": "第 1 件事，OpenAI 公开了数学研究稿，把 API 评估扩展到开放研究问题，这一句很长，需要按次级标点切成两条字幕才放得下。"},
        {"id": 3, "kind": "screenshot", "story": "s1", "narration": "仓库里有 Lean 证明；部分已经形式化…还会更新吧。"},
        {"id": 4, "kind": "outro", "narration": "以上就是今天的一手 AI 日报，我们明天见。"},
    ],
}

# ── 假引擎：每句 0.1 秒/字，写空文件 ──
def fake_synthesize(text, out_path, voice=None, provider=None):
    open(out_path, "wb").write(b"\xff\xfb")
    return {"duration_sec": round(A.visible_len(text) * 0.1, 3), "voice": voice or "FakeVoice", "provider": provider}
def fake_probe(path):            # 单句文件：返回 None 让它用 synthesize 的估值；整条：用名义值
    return None
def fake_concat(clips, gaps, out_path):
    open(out_path, "wb").write(b"\xff\xfb" * len(clips))
    return True
tts.synthesize, A.probe_duration, A._silence_padded_concat = fake_synthesize, fake_probe, fake_concat

print("1. 切句")
s = A.split_sentences(SL["shots"][2]["narration"])
check("按 。；… 切出 3 句", s == ["仓库里有 Lean 证明；", "部分已经形式化…", "还会更新吧。"], s)
check("孤立短尾并回上一句", A.split_sentences("这样行。吧。") == ["这样行。吧。"])
check("换行也是句界", A.split_sentences("第一行的内容\n第二行的内容") == ["第一行的内容", "第二行的内容"])
check("空文本 → 空列表", A.split_sentences("  ") == [])

print("2. 字幕切分")
long = SL["shots"][1]["narration"]
cues = A.split_cue(long)
check("长句按次级标点切成多条，每条 ≤ 1.3×上限", len(cues) >= 3 and all(A.visible_len(c) <= A.MAX_CUE_CHARS * 1.3 for c in cues), cues)
check("切完拼回去等于原句", "".join(cues).replace(" ", "") == long.replace(" ", ""))
check("短句不切", A.split_cue("我更关心验证。") == ["我更关心验证。"])
check("数字区间的破折号不切（2—3 倍）", all("—" not in c or not c.endswith("—") for c in A.split_cue("Kimi 发布 K3.1 Pro，高速版的速度达到标准版的 2—3 倍。")))
check("普通破折号后照样能切", A.split_cue("这是一个非常非常长的句子里面有破折号—后面接着说明一些很长的内容，然后再继续讲很多很多字的内容。")[0].endswith("—"))
cs = A.cues_for(long, 10.0, 6.0)
check("字幕时间连续、落在句子区间内", abs(cs[0]["start"] - 10.0) < 1e-6 and abs(cs[-1]["start"] + cs[-1]["dur"] - 16.0) < 1e-6
      and all(abs(cs[i]["start"] + cs[i]["dur"] - cs[i + 1]["start"]) < 1e-6 for i in range(len(cs) - 1)))

print("3. 句单元：朗读版拆缩写，字幕保留原文")
units = A.units_of(SL["shots"])
check("单元数 = 各镜句数之和", len(units) == 2 + 1 + 3 + 1, len(units))
u = next(u for u in units if "API" in u["text"])
check("tts 用 A P I，text 保留 API", "A P I" in u["tts"] and "API" in u["text"])

print("4. 逐句合成路径：时间轴单调、镜头对齐、写回字段")
sl = copy.deepcopy(SL)
audio = A.build(sl, TMP, provider="macos", voice="Tingting", log=lambda m: None)
shots = sl["shots"]
check("每镜有 start/dur/cues", all(s.get("start") is not None and s["dur"] > 0 and s["cues"] for s in shots))
check("普通镜头之间留镜间停顿", all(shots[i + 1]["start"] > shots[i]["start"] + shots[i]["dur"] for i in (1, 2)))
check("镜间停顿 ≈ GAP_SHOT，句间 ≈ GAP_SENT",
      abs((shots[2]["start"] - shots[1]["start"] - shots[1]["dur"]) - A.GAP_SHOT) < 0.02
      and abs((shots[0]["cues"][1]["start"] - shots[0]["cues"][0]["start"] - shots[0]["cues"][0]["dur"]) - A.GAP_SENT) < 0.02)
check("换下一件新闻前停 GAP_STORY，章节镜头从停顿开始（画面先切到章节卡）",
      abs(shots[1]["start"] - (shots[0]["start"] + shots[0]["dur"])) < 1e-6
      and abs(shots[1]["cues"][0]["start"] - shots[1]["start"] - A.GAP_STORY) < 0.02, (shots[0], shots[1]["start"], shots[1]["cues"][0]))
check("第一镜从 0 开始", shots[0]["start"] == 0.0)
check("audio 元数据：相对路径 + 时长 + 引擎", audio["file"].endswith(A.AUDIO_NAME) and not os.path.isabs(audio["file"])
      and audio["duration_sec"] > 0 and audio["provider"] == "macos" and audio["voice"] == "Tingting" and audio["units"] == 7)
check("最后一镜结束 ≈ 音频总长", abs(shots[-1]["start"] + shots[-1]["dur"] - audio["duration_sec"]) < 0.02)
check("音频文件落盘", os.path.exists(os.path.join(TMP, A.AUDIO_NAME)))

print("5. 重标定：实际总长与名义值不一致时按比例拉伸")
tl = A.rescale([{"start": 0, "dur": 1}, {"start": 1, "dur": 1}], 2.0, 2.2)
check("按比例拉伸到实际总长", abs(tl[-1]["start"] + tl[-1]["dur"] - 2.2) < 1e-6)
check("偏差 ≤ 0.05 秒不动", A.rescale([{"start": 0, "dur": 1}], 1.0, 1.03) == [{"start": 0, "dur": 1}])

print("6. 播客大模型路径：按 round 号对回；缺轮 → 回退逐句合成")
def fake_podcast(text, out_path, voice=None, rounds=None):
    open(out_path, "wb").write(b"\xff\xfb")
    segs, t = [], 0.0
    for i, r in enumerate(rounds):
        d = round(A.visible_len(r) * 0.08, 3)
        segs.append({"round": i, "text": r, "start": t, "dur": d})
        t += d
    return {"segments": segs, "voice": voice or "PodVoice", "provider": "doubao_podcast", "duration_sec": t}
tts.synthesize_podcast = fake_podcast
_polish = A.polish_podcast
polished = []
def fake_polish(units, timeline, path, voice=None, log=print, info=None):
    polished.append(voice)
    return timeline, [1], None
A.polish_podcast = fake_polish
sl = copy.deepcopy(SL)
audio = A.build(sl, TMP, provider="doubao_podcast", log=lambda m: None)
check("播客路径：引擎标 doubao_podcast、无镜间静音", audio["provider"] == "doubao_podcast"
      and abs(sl["shots"][2]["start"] - (sl["shots"][1]["start"] + sl["shots"][1]["dur"])) < 1e-6)
check("播客路径会过一遍后处理，重配过的句子记进 voice_fixed（1 起）", polished == ["PodVoice"] and audio["voice_fixed"] == [2])
def boom_polish(*a, **kw):
    raise RuntimeError("ffmpeg 挂了")
A.polish_podcast = boom_polish
logs = []
audio = A.build(copy.deepcopy(SL), TMP, provider="doubao_podcast", log=logs.append)
check("后处理失败 → 用原配音、不报错", audio["provider"] == "doubao_podcast" and audio["voice_fixed"] == []
      and any("后处理失败" in m for m in logs))
A.polish_podcast = _polish
def broken_podcast(text, out_path, voice=None, rounds=None):
    m = fake_podcast(text, out_path, voice, rounds); m["segments"].pop(2); return m
tts.synthesize_podcast = broken_podcast
os.environ["PODCAST_FALLBACK_PROVIDER"] = "doubao"
logs = []
sl = copy.deepcopy(SL)
audio = A.build(sl, TMP, provider="doubao_podcast", log=logs.append)
check("缺一轮 → 回退到 doubao 逐句合成", audio["provider"] == "doubao" and any("回退" in m for m in logs))

print("6b. 豆包 2.0（日播默认）：逐句合成、不过串音检查；某句失败 → 整期回退播客大模型")
tts.synthesize_podcast = fake_podcast
A.polish_podcast = fake_polish
polished.clear()
sl = copy.deepcopy(SL)
audio = A.build(sl, TMP, provider="doubao2", log=lambda m: None)
check("doubao2：引擎标 doubao2、留镜间停顿、不做串音后处理", audio["provider"] == "doubao2" and not polished
      and sl["shots"][2]["start"] > sl["shots"][1]["start"] + sl["shots"][1]["dur"] and "fallback" not in audio)
def flaky(text, out_path, voice=None, provider=None):
    if provider == "doubao2" and "Lean" in text:
        raise RuntimeError("quota exceeded")
    return fake_synthesize(text, out_path, voice, provider)
tts.synthesize = flaky
logs = []
audio = A.build(copy.deepcopy(SL), TMP, provider="doubao2", log=logs.append)
check("doubao2 某句失败 → 回退播客大模型、记 fallback、照样过串音检查", audio["provider"] == "doubao_podcast"
      and "quota exceeded" in audio.get("fallback", "") and polished == ["PodVoice"] and any("回退播客" in m for m in logs))
tts.synthesize = fake_synthesize
A.polish_podcast = _polish

print("7. 轮号对回：0 起 / 1 起 / 无轮号都能对；缺席位置为 None")
segs0 = [{"round": 0, "start": 0, "dur": 1}, {"round": 2, "start": 2, "dur": 1}]
m = A.map_rounds(segs0, 3)
check("0 起：第 2 轮缺席", m[0] is segs0[0] and m[1] is None and m[2] is segs0[1])
segs1 = [{"round": 1, "start": 0, "dur": 1}, {"round": 2, "start": 1, "dur": 1}, {"round": 3, "start": 2, "dur": 1}]
m = A.map_rounds(segs1, 3)
check("1 起且齐全：整体平移", m[0] is segs1[0] and m[2] is segs1[2])
m = A.map_rounds([{"start": 0, "dur": 1}, {"start": 1, "dur": 1}], 3)
check("无轮号：按顺序，不够的为 None", m[0] is not None and m[1] is not None and m[2] is None)

print("8. 没有旁白 → 报错，不写文件")
try:
    A.build({"shots": [{"id": 1, "kind": "take", "narration": ""}]}, TMP, provider="macos", log=lambda m: None)
    check("空旁白抛错", False)
except ValueError:
    check("空旁白抛错", True)


print("9. 换下一件新闻：章节镜头的第一句（第一镜不算）")
us = A.units_of(SL["shots"])
check("只有章节镜头的第一句算", [i for i in range(len(us)) if A.story_break(us, i)] == [2])
check("第 0 句不算", not A.story_break([{"shot": 1, "kind": "chapter"}], 0))

print("10. 串音判定：超过 max(PITCH_MAX_HZ, 中位数×1.3) 才算；测不出的不参与")
P = [130, 125, 140, 0, 135, 128, 214, 174, 241]
bad, lim = A.voice_outliers(P)
check("10-18 实测：214 / 241Hz 判串音，174Hz 不算", bad == [6, 8] and lim == max(A.PITCH_MAX_HZ, 140 * A.PITCH_RATIO), (bad, lim))
check("整体偏高的音色按中位数×1.3 算上限", A.pitch_limit([200, 210, 205, 198, 202]) == 202 * A.PITCH_RATIO)
check("有声句太少 → 不判", A.voice_outliers([0, 0, 250, 130]) == ([], None))

try:
    import numpy as np
except ImportError:
    np = None
    print("  （没装 numpy：跳过测音高 / 拼接）")
if np is not None:
    print("11. 测音高 / 拼接（numpy）")
    sr = A.PCM_SR
    def tone(hz, sec):
        t = np.arange(int(sr * sec)) / sr
        return (0.3 * np.sin(2 * np.pi * hz * t)).astype(np.float32)
    check("130Hz 测出 ≈130", abs(A.median_pitch(tone(130, 1.0)) - 130) < 4, A.median_pitch(tone(130, 1.0)))
    check("220Hz 测出 ≈220", abs(A.median_pitch(tone(220, 1.0)) - 220) < 6, A.median_pitch(tone(220, 1.0)))
    check("静音 → 0", A.median_pitch(np.zeros(sr, dtype=np.float32)) == 0.0)
    def harm(hz, sec):     # 带泛音的声音：最高的自相关峰可能落在两倍周期上（低一个八度）
        t = np.arange(int(sr * sec)) / sr
        return (0.2 * np.sin(2 * np.pi * hz * t) + 0.15 * np.sin(2 * np.pi * hz * 2 * t) + 0.1 * np.sin(2 * np.pi * hz * 3 * t)).astype(np.float32)
    check("带泛音的 250Hz 测出 ≈250（不被判成低八度 125Hz）", abs(A.median_pitch(harm(250, 1.0)) - 250) < 8, A.median_pitch(harm(250, 1.0)))
    fp = A.frame_pitches(np.concatenate([tone(130, 3.0), tone(260, 0.8), tone(130, 3.0)]))
    base = A.base_pitch(fp)
    sp = A.switch_spans(fp, base)
    check("句内女声片段：男声基线 ≈130、找到一段 3.0~3.8 秒附近", abs(base - 130) < 4 and len(sp) == 1 and 2.6 <= sp[0][0] <= 3.1 and 3.7 <= sp[0][1] <= 4.2, (base, sp))
    check("全是男声 → 没有片段；男声语调上扬到 200Hz 也不算", A.switch_spans(A.frame_pitches(tone(130, 3.0)), 130) == []
          and A.switch_spans(A.frame_pitches(np.concatenate([tone(130, 2.0), tone(200, 1.0)])), 130) == [])
    check("高于 380Hz 的（擦音 / 杂音测错）不算女声", A.switch_spans(A.frame_pitches(tone(395, 1.0)), 130) == [])
    gap = np.zeros(int(sr * 0.2), dtype=np.float32)
    pcm = np.concatenate([tone(130, 1.0), gap, tone(220, 1.0), gap, tone(130, 1.0)])
    tl = [{"start": 0.0, "dur": 1.0}, {"start": 1.2, "dur": 1.0}, {"start": 2.4, "dur": 1.0}]
    # polish 用：6 句（有声句够 5 句才判串音），第 2 句是 220Hz、第 5 句是下一件新闻的章节
    pcm6 = np.concatenate([np.concatenate([tone(220 if i == 1 else 130, 1.0), gap]) for i in range(6)])
    tl6 = [{"start": round(i * 1.2, 3), "dur": 1.0} for i in range(6)]
    out, tl2 = A.splice(pcm, tl, replace={1: tone(130, 1.5)}, gaps={2: 0.8})
    check("换掉一句、插一段停顿：总长 = 原长 + 0.5 + 0.8", abs(len(out) / sr - (len(pcm) / sr + 1.3)) < 1e-3, len(out) / sr)
    check("新时间轴：被换的句子时长变、后面整体后移", tl2[1] == {"start": 1.2, "dur": 1.5} and tl2[2] == {"start": 1.2 + 1.5 + 0.2 + 0.8, "dur": 1.0}, tl2)
    check("拼完那一句回到男声音高", abs(A.median_pitch(out[int(1.2 * sr):int(2.7 * sr)]) - 130) < 4)
    check("原有的句间间隙保留", float(np.abs(out[int(2.75 * sr):int(2.85 * sr)]).max()) == 0.0)
    _which, _dec, _enc, _re = A.shutil.which, A.decode_pcm, A.encode_mp3, A.resynth_one
    written, asked = {}, []
    A.shutil.which = lambda x: "/usr/bin/" + x
    A.decode_pcm = lambda path, sr=sr: pcm6
    A.encode_mp3 = lambda data, path, sr=sr: (written.update(pcm=data), open(path, "wb").write(b"x"))
    A.resynth_one = lambda text, voice, limit, log=print, **kw: (asked.append((text, voice)), tone(130, 1.0))[1]
    try:
        f = os.path.join(TMP, "p.mp3"); open(f, "wb").write(b"orig")
        us = [{"shot": 1 if i < 4 else 2, "kind": "hook" if i < 4 else "chapter", "text": t, "tts": t} for i, t in enumerate("abcdef")]
        logs = []
        tl3, fixed, tot3 = A.polish_podcast(us, tl6, f, voice="V", log=logs.append)
        check("polish：只把 220Hz 那句送去重配，带原音色", fixed == [1] and asked == [("b", "V")], (fixed, asked))
        check("polish：章节句前插停顿、原文件被替换", abs(tl3[4]["start"] - (4.8 + A.GAP_STORY)) < 1e-3 and open(f, "rb").read() == b"x"
              and "pcm" in written and any("重配 1 句" in m for m in logs) and abs(tot3 - len(written["pcm"]) / sr) < 1e-3, tl3)
        A.resynth_one = lambda text, voice, limit, log=print, **kw: None
        tl4, fixed, _ = A.polish_podcast(us, tl6, f, voice="V", log=logs.append)
        check("polish：重配失败 → 保留原句，停顿照插", fixed == [] and abs(tl4[4]["start"] - (4.8 + A.GAP_STORY)) < 1e-3)
        A.shutil.which = lambda x: None
        check("polish：没有 ffmpeg → 原样返回", A.polish_podcast(us, tl6, f, voice="V", log=logs.append) == (tl6, [], None))
        # 句内串音（10-26）：一句男声中间夹 0.7 秒女声，整句中位数还是男声 → 也要送去重配，且不换回退引擎
        mixed = np.concatenate([tone(130, 0.8), tone(260, 0.7), tone(130, 0.8)])
        pcm_in = np.concatenate([np.concatenate([(mixed if i == 2 else tone(130, 2.3)), gap]) for i in range(6)])
        tl_in = [{"start": round(i * 2.5, 3), "dur": 2.3} for i in range(6)]
        A.decode_pcm = lambda path, sr=sr: pcm_in
        A.shutil.which = lambda x: "/usr/bin/" + x
        calls = []
        A.resynth_one = lambda text, voice, limit, log=print, **kw: (calls.append((text, kw.get("fallback"), round(kw.get("base") or 0))), tone(130, 2.3))[1]
        open(f, "wb").write(b"orig"); logs = []
        tl5, fixed, _ = A.polish_podcast(us, tl_in, f, voice="V", log=logs.append)
        check("polish：句内夹一小段女声（整句中位数正常）也送去重配，只用播客大模型（不换引擎）",
              fixed == [2] and calls and calls[0][0] == "c" and calls[0][1] is False and 125 <= calls[0][2] <= 135, (fixed, calls, logs))
        check("polish：日志写明句内女声的时间和音高", any("句内女声" in m and re.search(r"2[56]\dHz", m) for m in logs), logs)
        A.decode_pcm = lambda path, sr=sr: pcm6
        padded = np.concatenate([np.zeros(sr), tone(130, 0.5), np.zeros(sr)]).astype(np.float32)
        check("重配的句子裁掉首尾静音，各留 0.05 秒", abs(len(A.trim_silence(padded)) / sr - 0.6) < 0.01, len(A.trim_silence(padded)) / sr)
        check("全静音不裁", len(A.trim_silence(np.zeros(100, dtype=np.float32))) == 100)
    finally:
        A.shutil.which, A.decode_pcm, A.encode_mp3, A.resynth_one = _which, _dec, _enc, _re

print("配音清洗（clean_mp3）：重编码去掉夹在中间的 ID3 / 坏帧")
import types, shutil as _sh
_tmpd = tempfile.mkdtemp()
_mp3 = os.path.join(_tmpd, "narration.mp3")
open(_mp3, "wb").write(b"ID3raw")
_calls = []
def _ok_runner(cmd, **kw):
    _calls.append(cmd); open(cmd[-1], "wb").write(b"clean"); return types.SimpleNamespace(returncode=0, stderr="Header missing\nHeader missing\n")
_logs = []
_which = A.shutil.which
A.shutil.which = lambda x: "/usr/bin/" + x
try:
    r = A.clean_mp3(_mp3, log=_logs.append, runner=_ok_runner)
    check("成功：原地替换成清洗后的文件", r is True and open(_mp3, "rb").read() == b"clean" and not os.path.exists(_mp3 + ".clean.mp3"))
    check("去掉元数据、只取第一条音轨、重编码 libmp3lame", "-map_metadata" in _calls[0] and "0:a:0" in _calls[0] and "libmp3lame" in _calls[0])
    check("日志报出原文件的解码报错行数", any("解码报错 2 行" in l for l in _logs), _logs)
    open(_mp3, "wb").write(b"ID3raw")
    r = A.clean_mp3(_mp3, log=_logs.append, runner=lambda cmd, **kw: types.SimpleNamespace(returncode=1, stderr="boom"))
    check("失败：保留原文件、返回 False、不留临时文件", r is False and open(_mp3, "rb").read() == b"ID3raw" and not os.path.exists(_mp3 + ".clean.mp3"))
    A.shutil.which = lambda x: None
    check("没有 ffmpeg：跳过", A.clean_mp3(_mp3, log=_logs.append, runner=_ok_runner) is False and open(_mp3, "rb").read() == b"ID3raw")
finally:
    A.shutil.which = _which
    _sh.rmtree(_tmpd, ignore_errors=True)

print(f"\n{ok} passed, {fail} failed")
sys.exit(1 if fail else 0)
