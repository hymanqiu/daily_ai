#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
竖屏实拍解说（vertical-clip）：一条长录像 → 「原声片段 + 旁白配实拍」的竖屏短片
══════════════════════════════════════════════════════════════════════════
给听证会、发布会、访谈这类「有一条完整官方录像」的题材用。画面全是录像本身，没有图表积木：
  · sot  原声片段：放现场原声，中文大字幕 + 英文原话小字，画框左下角标说话人。
         时间点不手填：分镜里每条字幕写英文原话（en），到逐词转写（asr/<key>.json）里逐词对上，
         片段的入点 / 出点、每条字幕的起止都由此算出——对不上就报错，不猜。
  · vo   旁白：TTS 配一句中文，画面是录像里另一段（broll 秒数起）静音实拍，长度跟着配音走。
同一段录像全片只用一次：任意两个场景取用的时间段重叠就报错。

用法：
  python scripts/fin_short.py build  data/finvideo/<slug>/storyboard.json           # 切片段 + 配音 + 时间轴（有缓存）
  python scripts/fin_short.py render data/finvideo/<slug>/storyboard.json --scale 0.5
  python scripts/fin_short.py sheets data/finvideo/<slug>/storyboard.json           # 逐秒截图 + 每个场景中间一帧，给人看
环境变量：SHORT_SPEED（旁白语速，默认 1.08，同日报竖屏）、SHORT_TTS_PROVIDER（默认 doubao2，本机没有火山密钥时自动退到 openai）、TTS_VOICE、FIN_SHORT_BRAND（默认 NeuronX）。
工程目录 output/finvideo/<slug>/：raw/（整条录像）、asr/（逐词转写）、pub/（渲染用的片段和配音）、<slug>_vertical.mp4、qc/。
"""

import argparse
import json
import os
import re
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE)

FPS = 30
VO_PAD = 0.35          # 旁白后留的气口（秒）
SOT_HEAD, SOT_TAIL = 0.25, 0.45
SUB_MAX = 17           # 旁白字幕一屏最多字数（56px，版心 936px）
SPEED = float(os.environ.get("SHORT_SPEED") or 1.08)   # 和日报竖屏（build_short.py）同一个语速


def load_env():
    try:
        from dotenv import load_dotenv
        load_dotenv(os.path.join(ROOT, ".env"))
    except ImportError:
        pass


def norm(w):
    return re.sub(r"[^a-z0-9']", "", w.lower().replace("’", "'"))


def match_words(words, en, start_at=0):
    """en 这句英文在逐词转写里的位置 → (首词下标, 末词下标)。从 start_at 往后找第一处整句逐词相同的。"""
    want = [norm(w) for w in re.split(r"[\s\-–—]+", en) if norm(w)]
    have = [norm(w["word"]) for w in words]
    for i in range(start_at, len(have) - len(want) + 1):
        if have[i:i + len(want)] == want:
            return i, i + len(want) - 1
    raise SystemExit(f"转写里找不到这句原话（检查拼写 / 是否在转写窗口内）：{en}")


def chunks(text, limit=SUB_MAX):
    """旁白 → 字幕段：按标点断，拼到不超过 limit 字。"""
    parts = [p for p in re.split(r"(?<=[，。；：？！、—])", text) if p.strip()]
    out, cur = [], ""
    for p in parts:
        if cur and len((cur + p).replace("*", "")) > limit:
            out.append(cur)
            cur = p
        else:
            cur += p
    if cur:
        out.append(cur)
    return [re.sub(r"[，。；：、]$", "", c) or c for c in out]


def probe(path):
    r = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", path],
                       capture_output=True, text=True)
    return float(r.stdout.strip())


def ffmpeg(args):
    r = subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y"] + args, capture_output=True, text=True)
    if r.returncode:
        raise SystemExit("ffmpeg 失败：" + r.stderr[-400:])


def cut(raw, t0, dur, out, sound):
    if os.path.exists(out) and abs(probe(out) - dur) < 0.08:
        return
    a = ["-c:a", "aac", "-b:a", "160k", "-ar", "48000"] if sound else ["-an"]
    ffmpeg(["-ss", f"{t0:.3f}", "-i", raw, "-t", f"{dur:.3f}", "-c:v", "libx264", "-preset", "veryfast", "-crf", "17",
            "-pix_fmt", "yuv420p", "-r", str(FPS)] + a + [out])


def tts_provider():
    import tts
    want = (os.environ.get("SHORT_TTS_PROVIDER") or "doubao2").lower()
    if want == "doubao2" and not tts._v3_credentials():
        print("  本机没有火山（豆包）密钥 → 小样先用 openai 配音；正片请在有密钥的环境重配", file=sys.stderr)
        return "openai"
    return want


def voice(text, out, provider):
    import tts
    key = out + ".txt"
    stamp = f"{provider}|{os.environ.get('TTS_VOICE', '')}|{SPEED}|{text}"
    if os.path.exists(out) and os.path.exists(key) and open(key, encoding="utf-8").read() == stamp:
        return probe(out)
    tmp = out + ".raw.mp3"
    tts.synthesize(text.replace("*", ""), tmp, voice=os.environ.get("TTS_VOICE") or tts._DEFAULT_VOICE.get(provider), provider=provider)
    tempo = f",atempo={SPEED:.3f}" if abs(SPEED - 1) > 1e-3 else ""
    ffmpeg(["-i", tmp, "-af", tts._TRIM_AF + ",areverse," + tts._TRIM_AF + ",areverse" + tempo, "-ar", "48000", out])
    os.remove(tmp)
    open(key, "w", encoding="utf-8").write(stamp)
    return probe(out)


def paths(sb_path):
    sb = json.load(open(sb_path, encoding="utf-8"))
    work = os.path.join(ROOT, "output", "finvideo", sb["meta"]["slug"])
    return sb, work


def build(sb_path):
    load_env()
    sb, work = paths(sb_path)
    meta = sb["meta"]
    raw = os.path.join(ROOT, meta["source_video"]["path"])
    pub = os.path.join(work, "pub")
    for d in ("clips", "vo"):
        os.makedirs(os.path.join(pub, d), exist_ok=True)
    provider = tts_provider()
    speakers = meta.get("speakers", {})
    used, scenes, label = [], [], ""
    for sc in sb["scenes"]:
        label = sc.get("label") or label
        if sc["type"] == "sot":
            asr = json.load(open(os.path.join(work, "asr", sc["asr"] + ".json"), encoding="utf-8"))
            words, off = asr["words"], asr["offset"]
            spans, at = [], 0
            for c in sc["cues"]:
                i, j = match_words(words, c["en"], at)
                spans.append((off + words[i]["start"], off + words[j]["end"]))
                at = j + 1
            t0, t1 = spans[0][0] - SOT_HEAD, spans[-1][1] + SOT_TAIL
            dur = round(round((t1 - t0) * FPS) / FPS, 4)
            rel = f"clips/{sc['id']}.mp4"
            cut(raw, t0, dur, os.path.join(pub, rel), True)
            cues = []
            for k, (c, (a, b)) in enumerate(zip(sc["cues"], spans)):
                nxt = spans[k + 1][0] - t0 if k + 1 < len(spans) else dur
                cues.append({"t": round(a - t0 - 0.08, 3), "d": round(max(b - a, nxt - (a - t0)) , 3),
                             "text": c["zh"], "en": c["en"], "who": speakers.get(c.get("who"), c.get("who"))})
            cues[0]["d"] = round(cues[0]["d"] + cues[0]["t"], 3)   # 第一条拉到场景开头，结束点不变，免得和下一条之间空一下
            cues[0]["t"] = 0.0
            scenes.append({"id": sc["id"], "kind": "clip", "dur": dur, "props": {"label": label},
                           "clip": {"src": rel, "sound": True}, "cues": cues, "_src": [t0, t1]})
        else:
            rel_a = f"vo/{sc['id']}.mp3"
            d_audio = voice(sc["text"], os.path.join(pub, rel_a), provider)
            dur = round(round((d_audio + VO_PAD) * FPS) / FPS, 4)
            t0 = float(sc["broll"])
            rel = f"clips/{sc['id']}.mp4"
            cut(raw, t0, dur, os.path.join(pub, rel), False)
            parts = chunks(sc["text"])
            total = sum(len(p) for p in parts)
            cues, t = [], 0.0
            for p in parts:
                d = d_audio * len(p) / total
                cues.append({"t": round(t, 3), "d": round(d if p is not parts[-1] else dur - t, 3), "text": p})
                t += d
            scenes.append({"id": sc["id"], "kind": "clip", "dur": dur, "props": {"label": label},
                           "clip": {"src": rel, "sound": False}, "audio": rel_a, "cues": cues, "_src": [t0, t0 + dur]})
        a, b = scenes[-1]["_src"]
        for sid, (x, y) in used:
            if a < y and x < b:
                raise SystemExit(f"录像同一段用了两次：{sc['id']} 和 {sid} 在 {max(a, x):.1f}–{min(b, y):.1f} 秒重叠")
        used.append((sc["id"], (a, b)))
    board = {"meta": {"title": meta["title"], "headline": meta.get("headline"), "footer": meta.get("footer"),
                      "brand": os.environ.get("FIN_SHORT_BRAND", "NeuronX"), "date": meta.get("date", ""), "tag": meta.get("tag")},
             "scenes": [{k: v for k, v in s.items() if not k.startswith("_")} for s in scenes]}
    json.dump({"board": board}, open(os.path.join(work, "board.json"), "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    total = sum(s["dur"] for s in scenes)
    sot = sum(s["dur"] for s in scenes if s["clip"]["sound"])
    print(f"场景 {len(scenes)} 个 · 总长 {total:.1f} 秒 · 原声 {sot:.1f} 秒 · 旁白配音 {provider}")
    for s in scenes:
        a, b = s["_src"]
        print(f"  {s['id']}  {s['dur']:5.1f}s  {'原声' if s['clip']['sound'] else '旁白'}  录像 {int(a // 3600)}:{int(a % 3600 // 60):02d}:{a % 60:04.1f}  {s['cues'][0]['text'][:22]}")
    return board


def render(sb_path, scale):
    import fx_clips as FX
    sb, work = paths(sb_path)
    out = os.path.join(work, f"{sb['meta']['slug']}_vertical{'' if scale == 1 else '_s' + str(scale)}.mp4")
    FX.run_remotion(["render", "src/fin/index.tsx", "FinShort", out, f"--props={os.path.join(work, 'board.json')}",
                     f"--public-dir={os.path.join(work, 'pub')}", "--codec=h264", "--pixel-format=yuv420p", "--crf=18",
                     f"--scale={scale}", "--audio-codec=aac", "--audio-bitrate=192k"], timeout=3600)
    # 响度统一到 -14 LUFS（短视频平台的常用标准）：原声和旁白本来就在同一档，整体提上去，手机外放不发虚
    tmp = out + ".norm.mp4"
    ffmpeg(["-i", out, "-c:v", "copy", "-af", "loudnorm=I=-14:TP=-1.5:LRA=11", "-ar", "48000", "-c:a", "aac", "-b:a", "192k",
            "-movflags", "+faststart", tmp])
    os.replace(tmp, out)
    print("成片：", out, f"{probe(out):.1f} 秒")
    return out


def sheets(sb_path, video=None):
    sb, work = paths(sb_path)
    video = video or sorted((f for f in os.listdir(work) if f.endswith(".mp4") and "_vertical" in f),
                            key=lambda f: os.path.getmtime(os.path.join(work, f)))[-1]
    video = os.path.join(work, video)
    qc = os.path.join(work, "qc")
    os.makedirs(qc, exist_ok=True)
    for f in os.listdir(qc):
        os.remove(os.path.join(qc, f))
    ffmpeg(["-i", video, "-vf", "fps=1,scale=270:-1,tile=8x3", os.path.join(qc, "sheet_%02d.jpg")])
    board = json.load(open(os.path.join(work, "board.json"), encoding="utf-8"))["board"]
    t = 0.0
    for s in board["scenes"]:
        ffmpeg(["-ss", f"{t + s['dur'] * 0.6:.2f}", "-i", video, "-frames:v", "1", "-vf", "scale=540:-1", os.path.join(qc, f"scene_{s['id']}.jpg")])
        t += s["dur"]
    print("质检截图：", qc)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("cmd", choices=["build", "render", "sheets"])
    ap.add_argument("storyboard")
    ap.add_argument("--scale", type=float, default=1)
    a = ap.parse_args()
    if a.cmd == "build":
        build(a.storyboard)
    elif a.cmd == "render":
        render(a.storyboard, int(a.scale) if a.scale == int(a.scale) else a.scale)
    else:
        sheets(a.storyboard)


if __name__ == "__main__":
    main()
