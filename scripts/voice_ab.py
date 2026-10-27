#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
配音串音对比实验（voice-ab.yml 手动跑）：哪种写法 / 音色念英文词最不容易串音
══════════════════════════════════════════════════════════════════════════
豆包播客大模型念英文专有名词（OpenAI、MacBook Pro…）时，偶尔有零点几秒串成另一位主持人的声音（10-26）。
这里拿最近几期分镜里带英文的句子，按几种方案各配几遍，用 build_video_audio 的检测数串音：

  A 男声 · 原文                 加引号之前的朗读稿（只拆缩写，对照组）
  B 男声 · 英文名拆开           OpenAI → Open AI、MacBook → Mac Book、M4 → M 4
  C 男声 · 英文名加引号         “OpenAI”——就是现在 build_shotlist.tts_text 出的朗读稿（2026-10-27 起）
  D 女声 · 原文                 换成女声主播（串音会反过来变成男声，所以按「突然变低」检测）
  E 单人 2.0 · 加引号           豆包语音合成模型 2.0（tts.py 的 doubao2，默认刘飞 2.0）：单人模型、一句一请求，
                                没有第二位主持人可串；主要听自然度，检测数只是兜底看有没有怪音
句子取分镜的 narration 原文，各方案自己生成朗读稿（tts_text 已经带引号了，不能拿来当 A）。

和日常一样，一次请求送整组句子（一句一轮），按服务端回的每轮时间切开再检测。
结果：Step Summary 一张表 + 产物 voice-ab（每次请求的整段 mp3、每个被判串音的句子单独一段、results.json）。

用法：
  python scripts/voice_ab.py --out /tmp/voice_ab --repeats 3
  python scripts/voice_ab.py --out /tmp/voice_ab --dry-run          # 只列出会用哪些句子、各方案的文本，不调接口
  python scripts/voice_ab.py --out /tmp/voice_ab --only A,C          # 只跑其中几个方案
  python scripts/voice_ab.py --out /tmp/voice_ab --full 2026-10-27   # 整期试配：用默认引擎（TTS_PROVIDER，默认 doubao2）重配这期，
                                                                     # 出 narration.mp3 + 带新时间轴的 video_<date>.json（不提交、不上传）
  环境变量：VOLC_PODCAST_APPID / VOLC_PODCAST_TOKEN（或 VOLC_TTS_*）、VOICE_AB_FEMALE（女声音色 ID）、
           VOICE_AB_TTS2（E 方案的 2.0 音色 ID）
"""

import os
import re
import sys
import json
import glob
import argparse
import subprocess

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE)

DATA = os.environ.get("DAILY_AI_DATA_DIR") or os.path.join(ROOT, "data")
MALE = os.environ.get("PODCAST_DM_VOICE") or "zh_male_dayixiansheng_v2_saturn_bigtts"
FEMALE = os.environ.get("VOICE_AB_FEMALE") or "zh_female_mizaitongxue_v2_saturn_bigtts"
TTS2 = os.environ.get("VOICE_AB_TTS2") or "zh_male_liufei_uranus_bigtts"


def pick_sentences(data_dir=DATA, n=14, max_chars=60):
    """最近几期分镜里带英文专有名词的句子（narration 原文），去重，越新越优先。"""
    import build_video_audio as A
    out, seen = [], set()
    for p in sorted(glob.glob(os.path.join(data_dir, "video_*.json")), reverse=True):
        try:
            v = json.load(open(p, encoding="utf-8"))
        except (OSError, ValueError):
            continue
        for s in v.get("shots") or []:
            for sent in A.split_sentences(s.get("narration") or ""):
                sent = sent.strip()
                if re.search(r"[A-Za-z]{3,}", sent) and len(sent) <= max_chars and sent not in seen:
                    seen.add(sent)
                    out.append(sent)
                    if len(out) >= n:
                        return out
    return out


def plain_tts(s):
    """A / B / D 的底稿：加引号之前的朗读稿（只拆缩写）。"""
    from build_shotlist import tts_text
    return tts_text(s, quote=False)


def split_names(s):
    """B：英文名拆开读——驼峰、字母数字交界处加空格（OpenAI → Open AI，MacBook → Mac Book，M4 → M 4）。"""
    s = plain_tts(s)
    s = re.sub(r"(?<=[a-z])(?=[A-Z])", " ", s)
    s = re.sub(r"(?<=[A-Z])(?=[A-Z][a-z])", " ", s)
    return re.sub(r"(?<=[A-Za-z])(?=\d)|(?<=\d)(?=[A-Za-z])", " ", s)


def quote_names(s):
    """C：线上朗读稿（拆缩写 + 英文名加引号）。"""
    from build_shotlist import tts_text
    return tts_text(s, quote=True)


VARIANTS = [
    ("A", "男声 · 原文", MALE, plain_tts, "up"),
    ("B", "男声 · 英文名拆开", MALE, split_names, "up"),
    ("C", "男声 · 英文名加引号", MALE, quote_names, "up"),
    ("D", "女声 · 原文", FEMALE, plain_tts, "down"),
    ("E", "单人 2.0 · 加引号", TTS2, quote_names, "up", "doubao2"),
]


def synth_single(rounds, path, voice, provider="doubao2", one=None, probe=None):
    """单人引擎：一句一请求，拼成一段，按每句时长排出和播客模型一样的 segments（round 0 起，句间不留空）。"""
    import shutil
    import tempfile
    import tts
    one = one or (lambda text, out: tts.synthesize(text, out, voice=voice, provider=provider))
    probe = probe or tts._probe_duration
    tmp = tempfile.mkdtemp(prefix="voice_ab_")
    try:
        parts, segs, t = [], [], 0.0
        for i, text in enumerate(rounds):
            part = os.path.join(tmp, f"{i:03d}.mp3")
            one(text, part)
            d = float(probe(part) or 0)
            parts.append(part)
            segs.append({"round": i, "start": round(t, 3), "dur": round(d, 3)})
            t += d
        tts._concat_mp3(parts, path)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    return {"segments": segs}


def down_spans(pitches, base, hop=0.01, offset=0.0):
    """女声主播串成男声：0.6 秒窗、有声帧中位数低于 min(170Hz, 基线 ÷ 1.5) 且高于 70Hz 算一段（和 switch_spans 方向相反）。"""
    import numpy as np
    if not base:
        return []
    lim, win, step = min(170.0, base / 1.5), 60, 20
    hits = []
    for a in range(0, max(1, len(pitches) - win + 1), step):
        w = pitches[a:a + win]
        v = w[w > 0]
        if len(v) >= 15:
            med = float(np.median(v))
            if 70 < med < lim:
                hits.append((a * hop, (a + win) * hop, med))
    spans = []
    for a, b, med in hits:
        if spans and a <= spans[-1][1]:
            spans[-1] = (spans[-1][0], b, min(spans[-1][2], med))
        else:
            spans.append((a, b, med))
    return [(round(a + offset, 2), round(b + offset, 2), round(m)) for a, b, m in spans]


def measure(pcm, segments, n, direction):
    """→ [每句的串音片段]（按服务端回的轮次时间切句；没回时间的句子记 None）。
    轮号 0 起还是 1 起服务端没写死，和日常配音一样交给 build_video_audio.map_rounds 对位
    （10-26 第一次跑直接按 round 取，轮号是 1 起的，14 句全落空成「没拿到时间」）。"""
    import build_video_audio as A
    frames = A.frame_pitches(pcm)
    base = A.base_pitch(frames)
    out = []
    for s in A.map_rounds(segments, n):
        if not s:
            out.append(None)
            continue
        a, b = int(s["start"] / 0.01), int((s["start"] + s["dur"]) / 0.01)
        f = (A.switch_spans if direction == "up" else down_spans)
        out.append(f(frames[a:b], base, offset=s["start"]))
    return out, base


def run(sentences, out_dir, repeats=3, synth=None, decode=None, log=print, only=None, single=None):
    import tts
    import build_video_audio as A
    synth = synth or (lambda rounds, path, voice: tts.synthesize_podcast("", path, voice=voice, rounds=rounds))
    single = single or synth_single
    decode = decode or A.decode_pcm
    os.makedirs(out_dir, exist_ok=True)
    results = []
    for key, name, voice, rewrite, direction, *engine in VARIANTS:
        if only and key not in only:
            continue
        do = single if engine else synth
        texts = [rewrite(s) for s in sentences]
        row = {"key": key, "name": name, "voice": voice, "texts": texts, "runs": [], "error": None}
        for r in range(repeats):
            path = os.path.join(out_dir, f"{key}_{r + 1}.mp3")
            try:
                meta = do(texts, path, voice)
                spans, base = measure(decode(path), meta.get("segments") or [], len(texts), direction)
                row["runs"].append({"file": os.path.basename(path), "base_hz": round(base), "spans": spans})
                bad = [i for i, sp in enumerate(spans) if sp]
                log(f"  {key} 第 {r + 1} 遍：基线 {base:.0f}Hz，串音 {len(bad)} / {len(texts)} 句")
                for i in bad:
                    clip = os.path.join(out_dir, f"{key}_{r + 1}_句{i + 1:02d}.mp3")
                    a, b = spans[i][0][0] - 0.8, spans[i][-1][1] + 0.8
                    subprocess.run(["ffmpeg", "-loglevel", "error", "-y", "-ss", f"{max(0, a):.2f}", "-t", f"{b - max(0, a):.2f}",
                                    "-i", path, "-c:a", "libmp3lame", "-q:a", "4", clip], capture_output=True)
            except Exception as e:  # noqa: BLE001  一个方案失败（比如音色 ID 不对）不影响别的方案
                row["error"] = str(e)[:300]
                log(f"  {key} 失败：{row['error']}")
                break
        results.append(row)
    return results


def summarize(results, n):
    lines = ["| 方案 | 每遍串音的句子（共 %d 句） | 串音合计秒数 | 说明 |" % n, "|---|---|---|---|"]
    for row in results:
        if row["error"] and not row["runs"]:
            lines.append(f"| {row['key']} {row['name']} | — | — | 失败：{row['error'][:80]} |")
            continue
        per = [sum(1 for sp in run["spans"] if sp) for run in row["runs"]]
        secs = sum(b - a for run in row["runs"] for sp in run["spans"] if sp for a, b, _ in sp)
        miss = sum(1 for run in row["runs"] for sp in run["spans"] if sp is None)
        lines.append(f"| {row['key']} {row['name']} | {' / '.join(map(str, per))} | {secs:.1f} | 基线 {', '.join(str(r['base_hz']) for r in row['runs'])}Hz"
                     + (f"；{miss} 句没拿到时间" if miss else "") + (f"；{row['error'][:60]}" if row["error"] else "") + " |")
    return "\n".join(lines)


def full_episode(date, out_dir, build=None, log=print):
    """整期试配：读 data/video_<date>.json，用 build_video_audio 照日播流程重配，写 narration.mp3 + 新时间轴的分镜表到 out_dir。"""
    import build_video_audio as A
    build = build or A.build
    with open(os.path.join(DATA, f"video_{date}.json"), encoding="utf-8") as f:
        sl = json.load(f)
    os.makedirs(out_dir, exist_ok=True)
    provider = os.environ.get("TTS_PROVIDER") or "doubao2"
    audio = build(sl, out_dir, provider=provider, voice=os.environ.get("TTS_VOICE") or None, log=log)
    with open(os.path.join(out_dir, f"video_{date}.json"), "w", encoding="utf-8") as f:
        json.dump(sl, f, ensure_ascii=False, indent=1)
    chars = sum(len(re.sub(r"\s+", "", s.get("narration") or "")) for s in sl.get("shots") or [])
    line = f"整期试配 {date}：{provider}/{audio.get('voice')} · {audio.get('duration_sec')} 秒 · {audio.get('units')} 句 · {chars} 字"
    log(line)
    gh = os.environ.get("GITHUB_STEP_SUMMARY")
    if gh:
        with open(gh, "a", encoding="utf-8") as f:
            f.write(f"## {line}\n")
    return 0


def main(argv=None):
    ap = argparse.ArgumentParser(description="配音串音对比实验")
    ap.add_argument("--out", required=True, help="输出目录（mp3、片段、results.json）")
    ap.add_argument("--repeats", type=int, default=3, help="每个方案配几遍（默认 3）")
    ap.add_argument("--sentences", type=int, default=14, help="用几句（默认 14）")
    ap.add_argument("--dry-run", action="store_true", help="只列出句子和各方案的文本")
    ap.add_argument("--only", default="", help="只跑这几个方案，逗号分隔（如 A,C）；不填全跑")
    ap.add_argument("--full", default="", help="整期试配这一天（YYYY-MM-DD），不跑对比")
    args = ap.parse_args(argv)
    if args.full:
        return full_episode(args.full, args.out)
    sents = pick_sentences(n=args.sentences)
    if not sents:
        print("最近的分镜里找不到带英文的句子", file=sys.stderr)
        return 1
    print(f"{len(sents)} 句：")
    for i, s in enumerate(sents):
        print(f"  {i + 1:02d}. {s}")
    only = {k.strip().upper() for k in args.only.split(",") if k.strip()} or None
    if args.dry_run:
        for key, name, voice, rewrite, *_ in VARIANTS:
            if only and key not in only:
                continue
            print(f"\n[{key}] {name}（{voice}）")
            for s in sents[:4]:
                print("   ", rewrite(s))
        return 0
    results = run(sents, args.out, repeats=args.repeats, only=only)
    with open(os.path.join(args.out, "results.json"), "w", encoding="utf-8") as f:
        json.dump({"sentences": sents, "results": results}, f, ensure_ascii=False, indent=1)
    table = summarize(results, len(sents))
    print("\n" + table)
    gh = os.environ.get("GITHUB_STEP_SUMMARY")
    if gh:
        with open(gh, "a", encoding="utf-8") as f:
            f.write("## 配音串音对比\n\n" + table + "\n\n句子：\n" + "\n".join(f"{i + 1}. {s}" for i, s in enumerate(sents)) + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
