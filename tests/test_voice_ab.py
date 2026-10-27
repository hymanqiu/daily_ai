# -*- coding: utf-8 -*-
"""配音串音对比实验（scripts/voice_ab.py）：选句、各方案的改写、按轮切句检测、汇总表。全部离线（假配音）。"""
import os, sys, json, tempfile, shutil
_HERE = os.path.dirname(os.path.abspath(__file__)); _ROOT = os.path.dirname(_HERE)
sys.path.insert(0, os.path.join(_ROOT, "scripts")); os.chdir(_ROOT)
import io
import voice_ab as V

ok = fail = 0
def check(name, cond, extra=""):
    global ok, fail
    if cond: ok += 1; print(f"  ✓ {name}")
    else:    fail += 1; print(f"  ✗ {name}  {extra}")

print("1. 改写")
check("B 拆英文名：驼峰 / 字母数字交界", V.split_names("OpenAI 和 MacBook Pro M4 Max") == "Open AI 和 Mac Book Pro M 4 Max", V.split_names("OpenAI 和 MacBook Pro M4 Max"))
check("C 英文名加引号（连着的英文词算一个名字）", V.quote_names("Fanatics 使用 Shop the Look 功能") == "“Fanatics” 使用 “Shop the Look” 功能", V.quote_names("Fanatics 使用 Shop the Look 功能"))
check("A 是加引号之前的朗读稿（缩写照拆）", V.plain_tts("OpenAI 的 API") == "OpenAI 的 A P I")
check("C 就是线上朗读稿", V.quote_names("OpenAI 的 API") == "“OpenAI” 的 A P I")
check("五个方案：A/B/C 男声往上查、D 女声往下查、E 单人 2.0", [(k, v[3]) for k, *v in V.VARIANTS] == [("A", "up"), ("B", "up"), ("C", "up"), ("D", "down"), ("E", "up")]
      and V.VARIANTS[4][5] == "doubao2" and V.VARIANTS[4][2] == "zh_male_liufei_uranus_bigtts")

TMP = tempfile.mkdtemp()
try:
    import numpy as np
except ImportError:
    np = None
    print("  （没装 numpy：跳过检测部分）")
if np is not None:
    print("2. 选句与检测")
    d = os.path.join(TMP, "data"); os.makedirs(d)
    json.dump({"shots": [{"tts_text": "“OpenAI” 发布新模型。", "narration": "OpenAI 发布新模型。这句没有英文。Reddit Proto 上线了。"}]}, open(os.path.join(d, "video_2026-10-26.json"), "w"), ensure_ascii=False)
    check("只挑带英文名的句子", V.pick_sentences(d) == ["OpenAI 发布新模型。", "Reddit Proto 上线了。"], V.pick_sentences(d))
    sr = 24000
    tone = lambda hz, s: (0.3 * np.sin(2 * np.pi * hz * np.arange(int(sr * s)) / sr)).astype(np.float32)  # noqa: E731
    male = np.concatenate([tone(130, 2.0), np.zeros(int(sr * .2), np.float32), tone(130, .7), tone(260, .7), tone(130, .6)] + [tone(130, 2.0)] * 3)
    female = np.concatenate([tone(240, 2.0), tone(240, .7), tone(120, .7), tone(240, .6)] + [tone(240, 2.0)] * 3)
    segs = [{"round": 0, "start": 0.0, "dur": 2.0}, {"round": 1, "start": 2.2, "dur": 2.0}]
    sp, base = V.measure(male, segs, 2, "up")
    check("男声：第 2 句中间那段女声被抓到、第 1 句没有", sp[0] == [] and len(sp[1]) == 1 and abs(base - 130) < 5, (sp, base))
    segs_f = [{"round": 0, "start": 0.0, "dur": 2.0}, {"round": 1, "start": 2.0, "dur": 2.0}]
    sp, base = V.measure(female, segs_f, 2, "down")
    check("女声：第 2 句中间那段男声被抓到（反方向）", sp[0] == [] and len(sp[1]) == 1 and abs(base - 240) < 8, (sp, base))
    check("没拿到某句的时间 → 记 None", V.measure(male, segs[:1], 2, "up")[0][1] is None)
    segs1 = [dict(s, round=s["round"] + 1) for s in segs]
    sp1, _ = V.measure(male, segs1, 2, "up")
    check("服务端轮号 1 起也能对上（10-26 那次 14 句全落空）", sp1[0] == [] and len(sp1[1]) == 1, sp1)

    print("3. 跑一遍（假配音）与汇总")
    calls = []
    def synth(rounds, path, voice):
        calls.append((voice, rounds[0]))
        if voice.startswith("zh_female") and "bad" in voice:
            raise RuntimeError("speaker not found")
        open(path, "wb").write(b"x")
        return {"segments": [{"round": i, "start": i * 2.2, "dur": 2.0} for i in range(len(rounds))]}
    os.environ["VOICE_AB_FEMALE"] = "x"
    V.VARIANTS[3] = ("D", "女声 · 原文", "zh_female_bad", lambda s: s, "down")
    singles = []
    def single(rounds, path, voice):
        singles.append((voice, list(rounds)))
        open(path, "wb").write(b"x")
        return {"segments": [{"round": i, "start": i * 2.2, "dur": 2.0} for i in range(len(rounds))]}
    res = V.run(["OpenAI 发布。", "Reddit 上线。"], os.path.join(TMP, "out"), repeats=2, synth=synth, decode=lambda p: male, log=lambda m: None, single=single)
    check("A/B/C 各配 2 遍；D 音色不对 → 记失败、不影响别的方案", [len(r["runs"]) for r in res] == [2, 2, 2, 0, 2] and "speaker not found" in res[3]["error"])
    check("E 走单人引擎（不进播客模型）、送的是加引号的朗读稿", len(singles) == 2 and singles[0][1][0] == "“OpenAI” 发布。"
          and not any(v == singles[0][0] for v, _ in calls), singles)
    import tts as _T
    _parts = []
    _seg = V.synth_single(["一句。", "两句话。"], os.path.join(TMP, "single.mp3"), "v",
                          one=lambda t, out: (_parts.append(t), open(out, "wb").write(b"ab")), probe=lambda p: 1.5)
    check("单人引擎：一句一请求、按时长排出 segments、拼成一个文件", _parts == ["一句。", "两句话。"]
          and _seg["segments"] == [{"round": 0, "start": 0.0, "dur": 1.5}, {"round": 1, "start": 1.5, "dur": 1.5}]
          and os.path.exists(os.path.join(TMP, "single.mp3")), _seg)
    n0 = len(calls)
    res2 = V.run(["OpenAI 发布。"], os.path.join(TMP, "out2"), repeats=1, synth=synth, decode=lambda p: male, log=lambda m: None, only={"A", "C"})
    check("--only A,C 只跑这两个方案", [r["key"] for r in res2] == ["A", "C"] and len(calls) == n0 + 2
          and calls[-1][1] == "“OpenAI” 发布。" and calls[-2][1] == "OpenAI 发布。", calls[n0:])
    check("B 方案送去配音的是改写后的文本", any(v.startswith("zh_male") and t == "Open AI 发布。" for v, t in calls))
    tab = V.summarize(res, 2)
    check("汇总表：每遍串音句数、合计秒数、失败原因", "| A 男声 · 原文 | 1 / 1 |" in tab and "失败：speaker not found" in tab, tab)
    wf = io.open(".github/workflows/voice-ab.yml", encoding="utf-8").read()
    check("voice-ab.yml：手动跑、带豆包密钥、音频留作产物 1 天", "workflow_dispatch" in wf and "VOLC_PODCAST_TOKEN" in wf and "retention-days: 1" in wf and "voice_ab.py" in wf and "--only" in wf and "VOICE_AB_TTS2" in wf and "apt-mirrors.txt" in wf and "ffprobe" in wf and "--full" in wf)

print("4. 整期试配")
d = os.path.join(TMP, "data2"); os.makedirs(d)
json.dump({"date": "2026-10-27", "shots": [{"id": 1, "narration": "OpenAI 发布。"}]}, open(os.path.join(d, "video_2026-10-27.json"), "w"), ensure_ascii=False)
V.DATA = d
seen = {}
def fake_build(sl, out_dir, provider=None, voice=None, log=print):
    seen.update(provider=provider, out=out_dir)
    sl["shots"][0]["start"] = 0.0
    return {"voice": "zh_male_liufei_uranus_bigtts", "duration_sec": 3.2, "units": 1}
os.environ.pop("TTS_PROVIDER", None)
V.full_episode("2026-10-27", os.path.join(TMP, "full"), build=fake_build, log=lambda m: None)
out = json.load(open(os.path.join(TMP, "full", "video_2026-10-27.json"), encoding="utf-8"))
check("整期试配：默认 doubao2、新时间轴的分镜表写到输出目录", seen["provider"] == "doubao2" and out["shots"][0]["start"] == 0.0)
shutil.rmtree(TMP, ignore_errors=True)
print(f"\n{ok} passed, {fail} failed")
sys.exit(1 if fail else 0)
