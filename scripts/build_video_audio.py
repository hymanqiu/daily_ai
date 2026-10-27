#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
一手 AI 日报 · 新闻视频第三步：按镜头配音，拿时间轴（data/video_<date>.json → output/video/<date>/narration.mp3）
══════════════════════════════════════════════════════════════════════════
把分镜表每个镜头的旁白**按句**送 TTS，拼成一条音频，并把每镜、每句的起止时间写回分镜表：

  shots[i].start / dur          镜头在成片里的起止（第四步按它切换画面）
  shots[i].cues[] {text,start,dur}   逐句字幕（文字用 narration 原句，朗读用 tts_text 的对应句）
  audio {file, duration_sec, provider, voice}

合成单位是「句」而不是「镜」：句子短（通常 ≤ 60 字），字幕按句出就几乎不漂；镜头时长 = 其各句之和。
两条路径：
  - doubao_podcast：所有句子作为「轮」一次送播客大模型，模型逐轮回传精确时间戳（最像真人，无拼接感）；
    某轮出错就整体回退到下面的分句合成，别让这期没声音。
    之后再过一遍（polish_podcast）：这个模型是为双人对话做的，偶尔会把某一轮念成另一位（女声）主播——
    10-16 那期 4 句、10-18 那期 2 句。逐句测音高，明显偏高的句子单独重配、拼回原位；换下一件新闻前插一段停顿。
  - 其它引擎（doubao2 / macos / openai / doubao）：逐句合成 → ffmpeg 探测每句时长 → 句间 / 镜间补一点静音再拼接。
    **doubao2（豆包语音合成 2.0，刘飞 2.0）是日播默认**（2026-10-27 起）：单人模型不会串成另一位主持人，不用串音检查；
    任一句重试后还失败 → 整期回退播客大模型（再走串音检查）。
拼接后用 ffprobe 的总时长把各句时间按比例重标定，保证最后一句恰好结束在音频末尾。

用法：
  python scripts/build_video_audio.py data/video_2026-10-07.json
  TTS_PROVIDER=macos TTS_VOICE=Tingting python scripts/build_video_audio.py data/video_...json   # 本机零成本
环境变量：TTS_PROVIDER / TTS_VOICE（同 build_audio.py）、PODCAST_FALLBACK_PROVIDER（默认 doubao）、
         VIDEO_OUTPUT_DIR（默认 output/）、VIDEO_GAP_SHOT / VIDEO_GAP_SENT（镜间 / 句间静音秒数，默认 0.45 / 0.15）、
         VIDEO_GAP_STORY（换下一件新闻前的停顿，默认 0.8）、VIDEO_VOICE_GUARD（=0 关掉串音检查）、
         VIDEO_PITCH_MAX_HZ（句子音高超过它、且超过全片中位数 1.3 倍才算串音，默认 180）。
串音检查要 numpy + ffmpeg（news-video.yml 会装）；缺了就跳过，只在日志里说一声。
"""

import os
import re
import sys
import json
import shutil
import tempfile
import argparse
import datetime
import subprocess

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE)
import tts  # noqa: E402
from build_shotlist import tts_text  # noqa: E402

OUTPUT_BASE = os.path.abspath(os.environ.get("VIDEO_OUTPUT_DIR") or os.path.join(ROOT, "output"))
GAP_SHOT = float(os.environ.get("VIDEO_GAP_SHOT") or 0.45)     # 镜头之间的停顿（画面切换的呼吸）
GAP_SENT = float(os.environ.get("VIDEO_GAP_SENT") or 0.15)     # 句子之间的停顿
GAP_STORY = float(os.environ.get("VIDEO_GAP_STORY") or 0.8)    # 换下一件新闻（章节镜头）前的停顿：听得出「这件讲完了」
VOICE_GUARD = (os.environ.get("VIDEO_VOICE_GUARD") or "1") != "0"
# 男声旁白实测 100~160Hz（10-18 全片中位 130），串进来的女声 200~250Hz；两条都超才算，免得把一句激动的男声误判
PITCH_MAX_HZ = float(os.environ.get("VIDEO_PITCH_MAX_HZ") or 180)
PITCH_RATIO = 1.3
# 句内串音（2026-10-26）：豆包播客大模型常常只在念英文词（OpenAI、MacBook Pro…）那零点几秒变成女声，整句中位数被男声拉住看不出来。
# 所以再按 0.6 秒小窗扫：窗内有声帧的中位数超过 max(SWITCH_MIN_HZ, 全片男声基线 × SWITCH_RATIO) 就算这句串了。
# 10-26 实测：男声基线约 140Hz，串成女声的窗在 255~300Hz；男声念英文时语调上扬最多 ~220Hz，不算。
SWITCH_MIN_HZ = float(os.environ.get("VIDEO_SWITCH_MIN_HZ") or 220)
SWITCH_RATIO = 1.6
SWITCH_MAX_HZ = 380                                             # 高于它多半是擦音 / 杂音测错，不算女声
SWITCH_WIN, SWITCH_STEP, SWITCH_MIN_FRAMES = 0.6, 0.2, 15       # 秒、秒、窗内至少几个有声帧（10ms 一帧）
PCM_SR = 24000                                                  # 播客大模型出 24kHz，拼接就按这个采样率
VOICE_RETRIES = 2                                               # 串音的句子单独重配几次，仍不对就换回退引擎
MAX_CUE_CHARS = 22                                              # 单条字幕的可见字数上限（按句内字数比例再切）
AUDIO_NAME = "narration.mp3"


# ─────────────────────────────────────────────────────────
# 切句 / 字幕
# ─────────────────────────────────────────────────────────
def visible_len(s):
    """朗读时长权重：CJK 一个字记 1，ASCII 字母数字记 0.5，标点空白记 0；下限 1。"""
    n = 0.0
    for ch in s or "":
        if ch.isspace():
            continue
        if ord(ch) > 0x2E7F:
            n += 1.0
        elif ch.isalnum():
            n += 0.5
    return max(n, 1.0)


def split_sentences(text):
    """按句末标点切成「句」（TTS 的最小单位）。保留标点，去空白。"""
    parts = re.split(r"(?<=[。！？!?；;…])\s*|\n+", (text or "").strip())
    out = []
    for p in parts:
        p = (p or "").strip()
        if not p:
            continue
        if out and visible_len(p) < 4:          # 「吧。」「呢？」这种孤立短尾并回上一句
            out[-1] += p
        else:
            out.append(p)
    return out


def split_cue(sentence, max_chars=MAX_CUE_CHARS):
    """一句太长时按次级标点切成几条字幕；仍超长按字数硬切。
    数字区间里的破折号（「2—3 倍」）不是停顿，不在它后面切（10-24 开场字幕切成了「…标准版的 2—」+「3 倍。」）；
    「——」两半之间也不切。"""
    if visible_len(sentence) <= max_chars:
        return [sentence]
    out, cur = [], ""
    for sub in re.split(r"(?<=[，、,：:])|(?<=—)(?![—\s　]*\d)(?!—)", sentence):
        if not sub:
            continue
        if cur and visible_len(cur + sub) > max_chars:
            out.append(cur)
            cur = sub
        else:
            cur += sub
    if cur:
        out.append(cur)
    final = []
    for s in out:
        if visible_len(s) <= max_chars * 1.3:
            final.append(s)
        else:
            step = max(int(max_chars), 8)
            final += [s[i:i + step] for i in range(0, len(s), step)]
    return [s.strip() for s in final if s.strip()]


def cues_for(sentence, start, dur):
    """一句 → 若干字幕条，时长在 [start, start+dur] 内按字数比例分配。"""
    pieces = split_cue(sentence)
    weights = [visible_len(p) for p in pieces]
    total_w = sum(weights) or 1.0
    cues, acc, t = [], 0.0, start
    for i, p in enumerate(pieces):
        acc += weights[i]
        end = start + dur if i == len(pieces) - 1 else start + dur * acc / total_w
        cues.append({"text": p, "start": round(t, 3), "dur": round(max(end - t, 0.05), 3)})
        t = end
    return cues


def units_of(shots):
    """分镜表 → 句单元列表 [{shot, kind, text, tts}]。"""
    units = []
    for s in shots:
        for sent in split_sentences(s.get("narration")):
            units.append({"shot": s["id"], "kind": s.get("kind"), "text": sent, "tts": tts_text(sent)})
    return units


def story_break(units, i):
    """第 i 句是不是「换下一件新闻」的第一句：章节镜头的第一句，且前面已经有内容。"""
    return 0 < i < len(units) and units[i].get("kind") == "chapter" and units[i - 1]["shot"] != units[i]["shot"]


# ─────────────────────────────────────────────────────────
# 合成
# ─────────────────────────────────────────────────────────
def probe_duration(path):
    """ffprobe 探测时长，保留毫秒（tts._probe_duration 只留一位小数，51 句累积会差两秒多）。没有 ffprobe → None。"""
    if not shutil.which("ffprobe"):
        return None
    try:
        out = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration",
                              "-of", "default=noprint_wrappers=1:nokey=1", path],
                             capture_output=True, text=True, check=True, timeout=60)
        return round(float(out.stdout.strip()), 3)
    except (subprocess.SubprocessError, ValueError, OSError):
        return None


def _silence_padded_concat(clips, gaps, out_path):
    """每段后面补 gaps[i] 秒静音再拼接（ffmpeg apad + concat，统一重编码）。无 ffmpeg → 直接拼、不补静音。"""
    if not shutil.which("ffmpeg"):
        tts._concat_mp3(list(clips), out_path)
        return False
    cmd = ["ffmpeg", "-y"]
    for c in clips:
        cmd += ["-i", c]
    # 各引擎的采样率 / 声道不一（say 22050 单声道、OpenAI 24000、豆包 24000），concat 滤镜要求一致，先统一
    chains = "".join(f"[{i}:a]aresample=24000,aformat=sample_fmts=fltp:channel_layouts=mono,"
                     f"apad=pad_dur={gaps[i]:.3f}[a{i}];" for i in range(len(clips)))
    fc = chains + "".join(f"[a{i}]" for i in range(len(clips))) + f"concat=n={len(clips)}:v=0:a=1[out]"
    cmd += ["-filter_complex", fc, "-map", "[out]", "-c:a", "libmp3lame", "-b:a", "128k", out_path]
    subprocess.run(cmd, capture_output=True, check=True, timeout=1800)
    return True


def synth_by_sentence(units, out_path, provider, voice=None, log=print):
    """逐句合成 → 实测时长 → 补静音拼接。返回 (timeline, meta)；timeline 与 units 等长：[{start, dur}]。"""
    tmpdir = tempfile.mkdtemp(prefix="video_tts_")
    clips, durs, gaps = [], [], []
    try:
        for i, u in enumerate(units):
            clip = os.path.join(tmpdir, f"u_{i:03d}.mp3")
            meta = tts.synthesize(u["tts"], clip, voice=voice, provider=provider)
            d = probe_duration(clip) or meta["duration_sec"] or tts._estimate_duration(u["tts"])
            clips.append(clip)
            durs.append(float(d))
            last_of_shot = (i == len(units) - 1) or units[i + 1]["shot"] != u["shot"]
            gaps.append(0.0 if i == len(units) - 1 else
                        GAP_STORY if story_break(units, i + 1) else (GAP_SHOT if last_of_shot else GAP_SENT))
            if (i + 1) % 10 == 0 or i == len(units) - 1:
                log(f"  已合成 {i + 1}/{len(units)} 句")
        padded = _silence_padded_concat(clips, gaps, out_path)
    finally:
        shutil.rmtree(tmpdir, ignore_errors=True)
    timeline, t = [], 0.0
    for d, g in zip(durs, gaps):
        timeline.append({"start": t, "dur": d})
        t += d + (g if padded else 0.0)
    return timeline, {"provider": provider, "voice": meta["voice"], "nominal_total": t}


def map_rounds(segments, n):
    """把播客大模型回传的 segments 对回 n 个送入的轮。轮号可能 0 起也可能 1 起（协议文档没写死），
    按首个轮号自适应；没有轮号时按顺序对。返回长度为 n 的列表，缺席的位置是 None。"""
    with_id = [s for s in segments if isinstance(s.get("round"), int)]
    if not with_id:
        return [segments[i] if i < len(segments) else None for i in range(n)]
    ids = sorted(s["round"] for s in with_id)
    offset = 1 if (ids[0] == 1 and ids[-1] == n) else 0
    by_round = {s["round"] - offset: s for s in with_id}
    return [by_round.get(i) for i in range(n)]


def synth_by_podcast(units, out_path, voice=None, log=print):
    """所有句子作为「轮」一次送豆包播客大模型；按 round 号对回。任一轮缺席 → 抛错，调用方回退。"""
    rounds = [u["tts"] for u in units]
    meta = tts.synthesize_podcast("", out_path, voice=voice, rounds=rounds)
    timeline = []
    for i, s in enumerate(map_rounds(meta["segments"], len(units))):
        if not s:
            raise RuntimeError(f"播客大模型第 {i + 1} 轮没有返回（共 {len(units)} 轮）")
        timeline.append({"start": float(s["start"]), "dur": float(s["dur"])})
    log(f"  播客大模型一次合成 {len(units)} 句")
    return timeline, {"provider": "doubao_podcast", "voice": meta["voice"], "nominal_total": timeline[-1]["start"] + timeline[-1]["dur"]}


# ─────────────────────────────────────────────────────────
# 播客大模型的后处理：串音句重配 + 新闻之间的停顿
# ─────────────────────────────────────────────────────────
def decode_pcm(path, sr=PCM_SR):
    """ffmpeg 解成单声道 float 数组（-1~1）。"""
    import numpy as np
    r = subprocess.run(["ffmpeg", "-v", "error", "-err_detect", "ignore_err", "-i", path,
                        "-ac", "1", "-ar", str(sr), "-f", "s16le", "-"], capture_output=True, timeout=600)
    if not r.stdout:
        raise RuntimeError(f"解码失败：{(r.stderr or b'').decode('utf-8', 'ignore')[-200:]}")
    return np.frombuffer(r.stdout, dtype=np.int16).astype(np.float32) / 32768.0


def trim_silence(pcm, sr=PCM_SR, keep=0.05, floor=0.01):
    """裁掉一段配音首尾的静音，各留 keep 秒。单独重配的一句常带较长的首尾空白，拼回去会多出一截停顿。"""
    import numpy as np
    loud = np.flatnonzero(np.abs(pcm) > floor)
    if not len(loud):
        return pcm
    pad = int(keep * sr)
    return pcm[max(int(loud[0]) - pad, 0):min(int(loud[-1]) + pad + 1, len(pcm))]


def encode_mp3(pcm, path, sr=PCM_SR):
    import numpy as np
    raw = (np.clip(pcm, -1.0, 1.0) * 32767).astype(np.int16).tobytes()
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "s16le", "-ar", str(sr), "-ac", "1", "-i", "-",
                    "-c:a", "libmp3lame", "-b:a", CLEAN_BITRATE, path], input=raw, capture_output=True, check=True, timeout=600)


def frame_pitches(x, sr=PCM_SR, hop=0.01):
    """逐帧基频（Hz，没声音 / 不成周期的帧记 0）：40ms 帧、10ms 步长、自相关找 70~400Hz。
    取「第一个够高的峰」（≥ 最高峰的 0.85）而不是最高峰：女声 250Hz 的周期翻一倍正好落在男声范围，
    取最高峰会把女声判成低一个八度的男声（10-26 的串音就是这样漏掉的）。"""
    import numpy as np
    fr, step = int(0.04 * sr), max(1, int(hop * sr))
    lo, hi = int(sr / 400), int(sr / 70)
    n = 1 << (2 * fr - 1).bit_length()
    out = []
    for i in range(0, max(0, len(x) - fr), step):
        w = x[i:i + fr]
        if float(np.sqrt(np.mean(w * w))) < 0.02:
            out.append(0.0)
            continue
        w = w - w.mean()
        f = np.fft.rfft(w, n)
        ac = np.fft.irfft(f * np.conj(f), n)[:fr]
        if ac[0] <= 0:
            out.append(0.0)
            continue
        r = ac[lo:hi] / ac[0]
        top = float(r.max())
        if top < 0.45:
            out.append(0.0)
            continue
        k = next((k for k in range(1, len(r) - 1) if r[k] >= 0.85 * top and r[k] >= r[k - 1] and r[k] >= r[k + 1]), int(r.argmax()))
        out.append(sr / (lo + k))
    return np.array(out, dtype=np.float32)


def median_pitch(x, sr=PCM_SR):
    """一段语音的基频中位数（Hz）；有声帧太少（<5）→ 0。"""
    import numpy as np
    p = frame_pitches(x, sr, hop=0.03)
    v = p[p > 0]
    return float(np.median(v)) if len(v) >= 5 else 0.0


def switch_limit(base):
    return max(SWITCH_MIN_HZ, base * SWITCH_RATIO)


def switch_spans(pitches, base, hop=0.01, offset=0.0):
    """句内串成女声的片段：0.6 秒窗、0.2 秒步长，窗内有声帧中位数在 (上限, SWITCH_MAX_HZ] 之间就算；相邻的并成一段。
    → [(开始秒, 结束秒, 中位数 Hz)]（加上 offset，方便换算成整条音频里的时间）。"""
    import numpy as np
    if not base:
        return []
    lim, win, step = switch_limit(base), int(round(SWITCH_WIN / hop)), int(round(SWITCH_STEP / hop))
    hits = []
    for a in range(0, max(1, len(pitches) - win + 1), step):
        w = pitches[a:a + win]
        v = w[w > 0]
        if len(v) >= SWITCH_MIN_FRAMES:
            med = float(np.median(v))
            if lim < med <= SWITCH_MAX_HZ:
                hits.append((a * hop, (a + win) * hop, med))
    spans = []
    for a, b, med in hits:
        if spans and a <= spans[-1][1]:
            spans[-1] = (spans[-1][0], b, max(spans[-1][2], med))
        else:
            spans.append((a, b, med))
    return [(round(a + offset, 2), round(b + offset, 2), round(m)) for a, b, m in spans]


def base_pitch(pitches):
    """全片男声基线：所有有声帧的中位数（串音只占一小部分，拉不动它）。"""
    import numpy as np
    v = pitches[pitches > 0]
    return float(np.median(v)) if len(v) >= 50 else 0.0


def pitch_limit(pitches):
    """全片音高上限：超过它的句子算串了音色。测不出音高的句子（0）不参与。"""
    voiced = sorted(p for p in pitches if p > 0)
    if len(voiced) < 5:
        return None
    base = voiced[len(voiced) // 2]
    return max(PITCH_MAX_HZ, base * PITCH_RATIO)


def voice_outliers(pitches):
    limit = pitch_limit(pitches)
    return ([i for i, p in enumerate(pitches) if p > limit], limit) if limit else ([], None)


def splice(pcm, timeline, replace=None, gaps=None, sr=PCM_SR):
    """按句时间轴重拼整条配音：replace {句下标: 新的一段} 换掉原句，gaps {句下标: 秒} 在该句前插静音。
    句与句之间原有的间隙原样保留。返回 (新 pcm, 新 timeline)。"""
    import numpy as np
    replace, gaps = replace or {}, gaps or {}
    parts, tl, cur, pos = [], [], 0, 0
    for i, t in enumerate(timeline):
        a = max(int(round(t["start"] * sr)), cur)
        b = max(int(round((t["start"] + t["dur"]) * sr)), a)
        for seg in (pcm[cur:a], np.zeros(int(round(gaps.get(i, 0.0) * sr)), dtype=pcm.dtype)):
            parts.append(seg)
            pos += len(seg)
        seg = replace[i] if i in replace else pcm[a:b]
        tl.append({"start": round(pos / sr, 3), "dur": round(len(seg) / sr, 3)})
        parts.append(seg)
        pos += len(seg)
        cur = b
    parts.append(pcm[cur:])
    return np.concatenate(parts), tl


def span_seconds(spans):
    return sum(b - a for a, b, _ in spans)


def resynth_one(text, voice, limit, log=print, base=0.0, fallback=True):
    """单独重配一句串了音色的：用播客大模型再试 VOICE_RETRIES 次，整句音高回到上限以内、句内也没有女声片段就用它。
    都不行时：fallback=True（整句都串了）换回退引擎念这一句；fallback=False（只有句内一小段串音）
    不换引擎（换了整句音色都变，比一闪而过的女声更显眼），从几次重配里挑女声最少、且比原句少的那次。失败返回 None。"""
    tmpdir = tempfile.mkdtemp(prefix="video_fix_")
    best = None
    try:
        clip = os.path.join(tmpdir, "one.mp3")
        for _ in range(VOICE_RETRIES + (0 if fallback else 1)):
            try:
                tts.synthesize_podcast("", clip, voice=voice, rounds=[text])
                pcm = trim_silence(decode_pcm(clip))
                p = median_pitch(pcm)
                spans = switch_spans(frame_pitches(pcm), base) if base else []
                if 0 < p <= limit and not spans:
                    return pcm
                if 0 < p <= limit and (best is None or span_seconds(spans) < best[0]):
                    best = (span_seconds(spans), pcm)
                log(f"    重配还是不对（整句 {p:.0f}Hz" + (f"、句内 {len(spans)} 处女声" if spans else "") + "），再试")
            except Exception as e:
                log(f"    播客大模型重配失败（{str(e)[:80]}）")
        if not fallback:
            if best is not None:
                log(f"    取女声最少的一次（还剩 {best[0]:.1f} 秒）")
                return best[1]
            return None
        fb = (os.environ.get("PODCAST_FALLBACK_PROVIDER") or "doubao").lower()
        try:
            tts.synthesize(text, clip, provider=fb)
            log(f"    改用 {fb} 念这一句")
            return trim_silence(decode_pcm(clip))
        except Exception as e:
            log(f"    ⚠️ {fb} 也失败（{str(e)[:80]}），保留原句")
            return None
    finally:
        shutil.rmtree(tmpdir, ignore_errors=True)


def polish_podcast(units, timeline, path, voice=None, log=print, info=None):
    """播客大模型出来的整条配音再过一遍：串成别的音色的句子单独重配换回；换下一件新闻前插 GAP_STORY 秒停顿。
    path 要是清洗过的 mp3（clean_mp3 之后、时间轴也已按它重标定）：原始的按轮拼接文件夹着 ID3 和坏帧，按时间切句会错位。
    原地改写 path，返回 (新 timeline, 重配了的句子下标, 新总长秒数；没改动为 None)。缺 numpy / ffmpeg → 原样返回。
    info（可选 dict）：记下没做成的事给视频质检看——skipped（跳过串音检查的原因）、voice_unfixed（串音但重配失败的句子下标）。"""
    info = {} if info is None else info
    gaps = {i: GAP_STORY for i in range(len(units)) if story_break(units, i)}
    try:
        import numpy  # noqa: F401
    except ImportError:
        log("  ⚠️ 没装 numpy：跳过串音检查和新闻间停顿")
        info["skipped"] = "没装 numpy"
        return timeline, [], None
    if not shutil.which("ffmpeg"):
        log("  ⚠️ 没有 ffmpeg：跳过串音检查和新闻间停顿")
        info["skipped"] = "没有 ffmpeg"
        return timeline, [], None
    pcm = decode_pcm(path)
    replace = {}
    if VOICE_GUARD:
        sr = PCM_SR
        pitches = [median_pitch(pcm[int(t["start"] * sr):int((t["start"] + t["dur"]) * sr)]) for t in timeline]
        bad, limit = voice_outliers(pitches)
        why = {i: f"整句 {pitches[i]:.0f}Hz（上限 {limit:.0f}Hz）" for i in bad}
        inner = {}                       # 只有句内一小段串音的句子 → 原句的女声秒数（重配要比它少才换）
        # 句内串音：整条算一次逐帧音高和男声基线，再按句切开扫小窗
        frames = frame_pitches(pcm)
        base = base_pitch(frames)
        for i, t in enumerate(timeline):
            if i in why:
                continue
            sp = switch_spans(frames[int(t["start"] / 0.01):int((t["start"] + t["dur"]) / 0.01)], base, offset=t["start"])
            if sp:
                why[i] = "句内女声 " + "、".join(f"{a:.1f}s {m}Hz" for a, _, m in sp) + f"（基线 {base:.0f}Hz）"
                inner[i] = span_seconds(sp)
        limit = limit or max(PITCH_MAX_HZ, base * PITCH_RATIO)
        for i in sorted(why):
            log(f"  串音：第 {i + 1} 句 {why[i]} → 单独重配：{units[i]['text'][:30]}")
            clip = resynth_one(units[i]["tts"], voice, limit, log=log, base=base, fallback=i not in inner)
            if clip is not None and i in inner and span_seconds(switch_spans(frame_pitches(clip), base)) >= inner[i]:
                log("    重配没比原句好，保留原句")
                clip = None
            if clip is not None:
                replace[i] = clip
            else:
                info.setdefault("voice_unfixed", []).append(i)
    if not replace and not gaps:
        return timeline, [], None
    out, tl = splice(pcm, timeline, replace, gaps)
    tmp = path + ".polish.mp3"
    try:
        encode_mp3(out, tmp)
        os.replace(tmp, path)
    finally:
        if os.path.exists(tmp):
            os.remove(tmp)
    log(f"  后处理：重配 {len(replace)} 句、{len(gaps)} 处新闻间停顿")
    return tl, sorted(replace), round(len(out) / PCM_SR, 3)


def absorb_story_pauses(shots):
    """章节镜头往前吃掉它前面的停顿：停顿期间画面已经切到下一件新闻的章节卡，而不是停在上一件的最后一张图上。"""
    prev = None
    for s in shots:
        if s.get("start") is None:
            continue
        if prev and s.get("kind") == "chapter":
            gap = round(s["start"] - (prev["start"] + prev["dur"]), 3)
            if gap > 0:
                s["start"] = round(s["start"] - gap, 3)
                s["dur"] = round(s["dur"] + gap, 3)
        prev = s


def rescale(timeline, nominal_total, actual_total):
    """拼接 / 编码后的实际总时长与名义值有微小出入时，按比例重标定，让最后一句恰好结束在音频末尾。"""
    if not timeline or not actual_total or nominal_total <= 0 or abs(actual_total - nominal_total) <= 0.05:
        return timeline
    k = actual_total / nominal_total
    return [{"start": round(t["start"] * k, 3), "dur": round(t["dur"] * k, 3)} for t in timeline]


def apply_timeline(sl, units, timeline):
    """把句时间轴写回分镜表：每镜 start/dur/cues。"""
    per_shot = {}
    for u, t in zip(units, timeline):
        per_shot.setdefault(u["shot"], []).append((u, t))
    for s in sl["shots"]:
        items = per_shot.get(s["id"]) or []
        if not items:
            s["start"], s["dur"], s["cues"] = None, 0.0, []
            continue
        first, last = items[0][1], items[-1][1]
        s["start"] = round(first["start"], 3)
        s["dur"] = round(last["start"] + last["dur"] - first["start"], 3)
        s["cues"] = [c for u, t in items for c in cues_for(u["text"], t["start"], t["dur"])]


CLEAN_BITRATE = os.environ.get("NARRATION_BITRATE") or "128k"


def clean_mp3(path, log=print, runner=subprocess.run):
    """配音出厂前清洗：重编码成一条干净的 mp3（去掉中间夹的 ID3 标签 / 坏帧，补 Xing 头让时长可靠）。
    豆包播客大模型按轮返回的 mp3 是直接首尾相接的，每轮自带 ID3 头——10-16 那期一个文件里夹了 103 个 ID3、
    完整解码报 204 处「Header missing」；本地 ffmpeg 只当警告，CI 上的合成却在混音那一步失败。
    没有 ffmpeg / 失败 → 保留原文件并返回 False（不阻断）；成功原地替换并返回 True。"""
    if not shutil.which("ffmpeg"):
        return False
    tmp = path + ".clean.mp3"
    r = runner(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-err_detect", "ignore_err", "-i", path,
                "-map", "0:a:0", "-map_metadata", "-1", "-c:a", "libmp3lame", "-b:a", CLEAN_BITRATE, tmp],
               capture_output=True, text=True, timeout=600)
    noise = len([ln for ln in (getattr(r, "stderr", "") or "").splitlines() if ln.strip()])
    if getattr(r, "returncode", 1) != 0 or not os.path.isfile(tmp) or os.path.getsize(tmp) == 0:
        log(f"  ⚠️ 配音清洗失败，保留原文件（{(getattr(r, 'stderr', '') or '')[-200:].strip()}）")
        if os.path.exists(tmp):
            os.remove(tmp)
        return False
    os.replace(tmp, path)
    log(f"  配音已清洗重编码（{CLEAN_BITRATE}）" + (f"：原文件解码报错 {noise} 行" if noise else ""))
    return True


def build(sl, out_dir, provider=None, voice=None, log=print):
    """主流程（不含读写文件）。返回 audio 元数据并原地修改 sl。"""
    provider = (provider or os.environ.get("TTS_PROVIDER") or tts.DEFAULT_PROVIDER).lower()
    voice = voice or os.environ.get("TTS_VOICE")
    units = units_of(sl["shots"])
    if not units:
        raise ValueError("分镜表没有任何旁白")
    os.makedirs(out_dir, exist_ok=True)
    out_path = os.path.join(out_dir, AUDIO_NAME)
    log(f"配音：{len(sl['shots'])} 镜 / {len(units)} 句 · provider={provider}")
    fixed, podcast, issues = [], False, {}          # issues：回退 / 后处理没做成，写进 audio 给视频质检（check_video.py）
    if provider in ("doubao_podcast", "podcast"):
        try:
            timeline, meta = synth_by_podcast(units, out_path, voice=voice, log=log)
            podcast = True
        except Exception as e:
            fb = (os.environ.get("PODCAST_FALLBACK_PROVIDER") or "doubao").lower()
            log(f"  ⚠️ 播客大模型失败（{str(e)[:120]}）→ 回退 {fb} 逐句合成")
            issues["fallback"] = f"{type(e).__name__}: {str(e)[:200]}"
            timeline, meta = synth_by_sentence(units, out_path, fb, voice=None, log=log)
    else:
        try:
            timeline, meta = synth_by_sentence(units, out_path, provider, voice=voice, log=log)
        except Exception as e:
            if provider != "doubao2":
                raise
            # 2.0 某句重试后还失败（额度用完 / 服务出错）→ 整期改走播客大模型，别让这期没声音；质检会提示引擎不是预期的
            log(f"  ⚠️ 豆包 2.0 失败（{str(e)[:120]}）→ 回退播客大模型")
            issues["fallback"] = f"{type(e).__name__}: {str(e)[:200]}"
            timeline, meta = synth_by_podcast(units, out_path, voice=None, log=log)
            podcast = True
    clean_mp3(out_path, log=log)                     # 先清洗再量时长：时间轴按清洗后的文件重标定
    total = probe_duration(out_path) or round(meta["nominal_total"], 3)
    timeline = rescale(timeline, meta["nominal_total"], total)
    if podcast:                                      # 在清洗过、时间轴对齐的文件上做串音检查和新闻间停顿
        try:
            info = {}
            timeline, fixed, new_total = polish_podcast(units, timeline, out_path, voice=meta["voice"], log=log, info=info)
            if info.get("skipped"):
                issues["polish_skipped"] = info["skipped"]
            if info.get("voice_unfixed"):
                issues["voice_unfixed"] = [i + 1 for i in info["voice_unfixed"]]
            if new_total:
                total = probe_duration(out_path) or new_total
                timeline = rescale(timeline, new_total, total)
        except Exception as e:                       # 后处理只是锦上添花：失败就用原配音，别让这期没声音
            log(f"  ⚠️ 配音后处理失败（{str(e)[:120]}），用原配音")
            issues["polish_error"] = f"{type(e).__name__}: {str(e)[:200]}"
    apply_timeline(sl, units, timeline)
    absorb_story_pauses(sl["shots"])
    try:
        rel = os.path.relpath(out_path, ROOT)
    except ValueError:
        rel = out_path
    sl["audio"] = {"file": rel, "duration_sec": round(float(total), 3), "provider": meta["provider"],
                   "voice": meta["voice"], "units": len(units),
                   "voice_fixed": [i + 1 for i in fixed],          # 串了音色、单独重配过的句子（1 起）
                   **issues,
                   "synthesized_at": datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds")}
    return sl["audio"]


def hms(sec):
    sec = int(round(sec or 0))
    return f"{sec // 60:02d}:{sec % 60:02d}"


def main():
    ap = argparse.ArgumentParser(description="按镜头配音，把时间轴写回分镜表")
    ap.add_argument("shotlist_path")
    ap.add_argument("--out-dir", help="音频输出目录（默认 output/video/<date>/）")
    ap.add_argument("--provider", help="覆盖 TTS_PROVIDER")
    ap.add_argument("--voice", help="覆盖 TTS_VOICE")
    args = ap.parse_args()

    with open(args.shotlist_path, encoding="utf-8") as f:
        sl = json.load(f)
    slug = sl.get("date", "") + (f"_{sl['edition']}" if sl.get("edition") else "")
    out_dir = os.path.abspath(args.out_dir or os.path.join(OUTPUT_BASE, "video", slug))
    try:
        audio = build(sl, out_dir, provider=args.provider, voice=args.voice)
    except Exception as e:
        print(f"错误：配音失败（{e}）。这期视频不出；分镜表未改动。", file=sys.stderr)
        sys.exit(3)
    with open(args.shotlist_path, "w", encoding="utf-8") as f:
        json.dump(sl, f, ensure_ascii=False, indent=2)
    print(f"配音完成 ✓ {hms(audio['duration_sec'])} · {audio['units']} 句 · {audio['provider']}/{audio['voice']} → {audio['file']}")
    print(f"已回填 {args.shotlist_path} 的 start/dur/cues。下一步：ffmpeg 合成（build_news_video.py）")


if __name__ == "__main__":
    main()
