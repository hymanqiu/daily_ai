#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
单人口播 · 可插拔 TTS 接口（被 build_audio.py 复用）
══════════════════════════════════════════════════════════════════════════
只暴露一个函数：

    synthesize(text, out_path, voice=None) -> dict
        返回 {"duration_sec": float, "bytes": int, "mime": "audio/mpeg",
              "voice": str, "provider": str}

引擎由环境变量 TTS_PROVIDER 选择（默认 macos —— 本机零成本、无需密钥）：
    macos   本地 `say`（macOS 自带）→ ffmpeg 转 mp3。无需任何密钥，今天就能跑。
            中文音色推荐：Sandy / Reed / Shelley（zh_CN）。用 TTS_VOICE 覆盖。
    openai  gpt-4o-mini-tts，复用 OPENAI_API_KEY；单人音色 onyx（沉稳）/alloy/nova。
    doubao  字节·豆包语音合成大模型（火山引擎），**中文最自然**，单人长篇解说首选；
            需 VOLC_TTS_APPID/VOLC_TTS_TOKEN（复用 daily-stock 的即可），音色默认「磁性解说男声」。
    doubao2 豆包语音合成模型 2.0（Seed-TTS 2.0，V3 HTTP 单向流式，资源 ID seed-tts-2.0）：单人模型，没有播客模型那种
            「串成另一位主持人」的问题；音色 …_uranus_bigtts（默认刘飞 2.0）。2026-10-27 起是日播旁白的默认引擎
            （对比实验 14 句 × 2 遍：播客模型 6 / 5 句串音，刘飞 2.0 都是 0，语速一样）。

设计原则（与 daily-stock 一致）：
  - build_audio.py 绝不直接 import 厂商 SDK，只调 synthesize()，换引擎只改环境变量。
  - 文本超过单次上限时自动按句切块合成再 ffmpeg 拼接（拿不到 ffmpeg 时二进制兜底）。
  - 时长优先用 ffprobe 探测，否则按中文语速粗估（仅用于页面/索引展示）。

CLI 自测：
  TTS_PROVIDER=macos TTS_VOICE=Sandy python scripts/tts.py "你好，这是一段测试。" /tmp/t.mp3
"""

import os
import re
import sys
import json
import shutil
import subprocess
import tempfile
import usage_log  # 用量记账（token / 配音 / 邮件），见 usage_log.py

DEFAULT_PROVIDER = (os.environ.get("TTS_PROVIDER") or "macos").strip().lower()

_DEFAULT_VOICE = {
    # Tingting 是 macOS 自带、始终可用的普通话女声，对中文最稳。
    # 注意：Sonoma 新音色（Sandy/Eddy/Reed…）需先在「系统设置→辅助功能→朗读内容→
    # 管理声音」里下载中文数据，否则对中文只产出 ~0.01s 静音。脚本已加静音检测兜底。
    "macos": "Tingting",     # 备选：Meijia(zh_TW) / Sinji(zh_HK)
    "openai": "onyx",        # 沉稳男声；可用 TTS_VOICE 切 alloy / nova / shimmer
    # 单人深度讲述用「磁性解说男声」，中文最自然、像一档科技播客主讲；
    # 备选 zh_female_zhixingnvsheng_mars_bigtts(知性女声) 等，用 TTS_VOICE 覆盖。
    "doubao": "zh_male_jieshuonansheng_mars_bigtts",
    "doubao2": "zh_male_liufei_uranus_bigtts",   # 刘飞 2.0：逻辑清晰、理性稳重的男声
}
# 各引擎单次请求安全文本上限（字符）。openai 硬上限 4096；say 基本不限，给个大值。
_CHUNK_LIMIT = {"macos": 100000, "openai": 3500, "doubao": 300, "doubao2": 300}


# ─────────────────────────────────────────────────────────
# 时长 / 切块 / 拼接
# ─────────────────────────────────────────────────────────
def _estimate_duration(text):
    """无 ffprobe 时按中文播报语速粗估（约 4.2 字/秒）。仅用于元数据。"""
    n = len(re.sub(r"\s+", "", text or ""))
    return round(max(1.0, n / 4.2), 1)


def _probe_duration(path):
    if not shutil.which("ffprobe"):
        return None
    try:
        out = subprocess.run(
            ["ffprobe", "-v", "error", "-show_entries", "format=duration",
             "-of", "default=noprint_wrappers=1:nokey=1", path],
            capture_output=True, text=True, check=True)
        return round(float(out.stdout.strip()), 1)
    except (subprocess.CalledProcessError, ValueError):
        return None


# 去首尾静音：截首段静音 → 反转 → 再截（原尾段）→ 反转回。保留 0.05s，自然但不留长空白。
_TRIM_AF = ("silenceremove=start_periods=1:start_silence=0.05:start_threshold=-40dB:detection=peak,"
            "areverse,"
            "silenceremove=start_periods=1:start_silence=0.05:start_threshold=-40dB:detection=peak,"
            "areverse")


def _trim_silence(path):
    """去掉单个音频片段的首尾静音。豆包 V1 偶发给某些分块返回几十秒~几分钟的尾部静音，
    不去掉会让最终音频中段出现大段空白（实测一期 34 分里有 23 分是静音）。成功则原地覆盖。"""
    if not shutil.which("ffmpeg"):
        return None
    tmp = path + ".trim.mp3"
    try:
        subprocess.run(["ffmpeg", "-y", "-i", path, "-af", _TRIM_AF, tmp],
                       capture_output=True, timeout=120, check=True)
        if os.path.exists(tmp) and os.path.getsize(tmp) > 0:
            os.replace(tmp, path)
            return _probe_duration(path)
    except (subprocess.SubprocessError, OSError):
        if os.path.exists(tmp):
            os.remove(tmp)
    return None


def _split_chunks(text, limit):
    """按中文/英文句末标点切句，再贪心打包到 limit 以内。"""
    sentences = re.split(r"(?<=[。！？!?\.\n])", text)
    chunks, cur = [], ""
    for s in sentences:
        if not s:
            continue
        if len(cur) + len(s) > limit and cur:
            chunks.append(cur)
            cur = s
        else:
            cur += s
    if cur.strip():
        chunks.append(cur)
    return chunks or [text]


def _concat_mp3(parts, out_path):
    """优先 ffmpeg concat 合并多段 mp3，失败则二进制拼接兜底。"""
    if len(parts) == 1:
        shutil.move(parts[0], out_path)
        return
    if shutil.which("ffmpeg"):
        listf = out_path + ".txt"
        with open(listf, "w") as f:
            for p in parts:
                f.write(f"file '{os.path.abspath(p)}'\n")
        try:
            subprocess.run(["ffmpeg", "-y", "-f", "concat", "-safe", "0",
                            "-i", listf, "-c", "copy", out_path],
                           capture_output=True, check=True)
            os.remove(listf)
            return
        except subprocess.CalledProcessError:
            pass
    with open(out_path, "wb") as out:                    # 二进制兜底
        for p in parts:
            with open(p, "rb") as fp:
                out.write(fp.read())


# ─────────────────────────────────────────────────────────
# 引擎实现
# ─────────────────────────────────────────────────────────
def _synth_macos(text, out_path, voice):
    """macOS `say` 合成 aiff → ffmpeg 转 mp3。无需密钥。"""
    if not shutil.which("say"):
        raise RuntimeError("本机没有 `say` 命令（非 macOS？）。请改用 TTS_PROVIDER=openai 等云引擎。")
    # 用干净的 .aiff 路径（不要叠成 .mp3.aiff，否则 say 推断不出格式报 "fmt?"）；
    # 用默认 aiff 格式（--data-format 在部分音色/系统上会触发 "Opening output file failed"）。
    aiff = re.sub(r"\.mp3$", "", out_path) + ".aiff"
    # 用 `say -f <文件>` 从文件读取文本，而非作为命令行参数传入：
    # 长稿（多字节中文）直接当 argv 传有撞 ARG_MAX(~256KB) 的风险，且能避开特殊字符问题。
    txtf = aiff + ".txt"
    with open(txtf, "w", encoding="utf-8") as f:
        f.write(text)
    try:
        subprocess.run(["say", "-v", voice, "-f", txtf, "-o", aiff], check=True)
    finally:
        try:
            os.remove(txtf)
        except OSError:
            pass
    # 静音检测：某些 Sonoma 新音色未下载中文数据时，say 不报错却只产出 ~0.01s 静音。
    # 一旦发现合成时长远低于文本应有时长，直接报错并指路稳定音色，避免静默产出哑音频。
    dur = _probe_duration(aiff)
    if dur is not None and len(re.sub(r"\s+", "", text)) >= 8 and dur < 0.3:
        os.remove(aiff)
        raise RuntimeError(
            f"音色「{voice}」对中文只产出 {dur}s 静音——该音色很可能未下载中文数据。"
            f"请改用稳定音色：TTS_VOICE=Tingting（或 Meijia / Sinji），"
            f"或在「系统设置→辅助功能→朗读内容→管理声音」里下载该音色的中文。")
    if shutil.which("ffmpeg"):
        subprocess.run(["ffmpeg", "-y", "-i", aiff, "-codec:a", "libmp3lame",
                        "-qscale:a", "4", out_path], capture_output=True, check=True)
        os.remove(aiff)
    else:                                                # 没 ffmpeg 就直接留 aiff，改扩展名
        shutil.move(aiff, out_path)
    return out_path


def _synth_openai(text, out_path, voice):
    """OpenAI gpt-4o-mini-tts（复用 OPENAI_API_KEY）。"""
    from openai import OpenAI
    client = OpenAI()
    with client.audio.speech.with_streaming_response.create(
            model=os.environ.get("OPENAI_TTS_MODEL", "gpt-4o-mini-tts"),
            voice=voice, input=text, response_format="mp3") as resp:
        resp.stream_to_file(out_path)
    return out_path


def _synth_doubao(text, out_path, voice):
    """字节·豆包语音合成大模型（火山引擎 openspeech）—— 中文最自然，适合单人长篇解说。

    只用标准库（urllib），不引入 httpx。鉴权头是火山特有的 `Bearer;<token>`；音频在响应 data
    字段里是 base64 mp3。单次文本 ≤300 字（由 _CHUNK_LIMIT 控制，≈900 字节 < 火山 1024 上限）。
    需要 VOLC_TTS_APPID / VOLC_TTS_TOKEN（复用 daily-stock 的即可）；语速 VOLC_TTS_SPEED（默认 1.0）。
    带轻量退避重试：单个分块偶发抖动不至于让整条 30 分钟长音频前功尽弃。
    """
    import base64
    import uuid
    import time as _time
    import urllib.request
    import urllib.error
    appid = os.environ.get("VOLC_TTS_APPID")
    token = os.environ.get("VOLC_TTS_TOKEN")
    if not (appid and token):
        raise RuntimeError("doubao 引擎需要 VOLC_TTS_APPID / VOLC_TTS_TOKEN 环境变量"
                           "（复用 daily-stock 的火山引擎密钥即可）。")
    cluster = os.environ.get("VOLC_TTS_CLUSTER") or "volcano_tts"
    payload = {
        "app": {"appid": appid, "token": token, "cluster": cluster},
        "user": {"uid": "daily_ai"},
        "audio": {"voice_type": voice, "encoding": "mp3",
                  "speed_ratio": float(os.environ.get("VOLC_TTS_SPEED") or 1.0)},
        "request": {"reqid": str(uuid.uuid4()), "text": text, "operation": "query"},
    }
    body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    headers = {"Authorization": f"Bearer;{token}", "Content-Type": "application/json"}
    last = None
    for attempt in range(3):
        try:
            req = urllib.request.Request("https://openspeech.bytedance.com/api/v1/tts",
                                         data=body, headers=headers, method="POST")
            with urllib.request.urlopen(req, timeout=120) as r:
                data = json.loads(r.read().decode("utf-8", "replace"))
            if data.get("code") != 3000 or not data.get("data"):
                raise RuntimeError(f"火山引擎合成失败：code={data.get('code')} msg={data.get('message')}")
            with open(out_path, "wb") as f:
                f.write(base64.b64decode(data["data"]))
            _trim_silence(out_path)   # 去掉豆包偶发的超长尾部静音（否则成片中段大段空白）
            return out_path
        except Exception as e:
            last = e
            if attempt < 2:
                _time.sleep(2 ** attempt)   # 1s, 2s
    raise last


def _v3_credentials():
    """seed-tts-2.0 用哪组火山密钥：VOLC_TTS2_* → 播客那组 → 语音合成那组，依次试（2.0 开在哪个应用下各账号不一样）。"""
    out = []
    for a, t in (("VOLC_TTS2_APPID", "VOLC_TTS2_TOKEN"), ("VOLC_PODCAST_APPID", "VOLC_PODCAST_TOKEN"), ("VOLC_TTS_APPID", "VOLC_TTS_TOKEN")):
        if os.environ.get(a) and os.environ.get(t) and (os.environ[a], os.environ[t]) not in out:
            out.append((os.environ[a], os.environ[t]))
    return out


def _synth_doubao2(text, out_path, voice):
    """豆包语音合成模型 2.0（V3 HTTP 单向流式）。响应是一行一个 JSON：data 是 base64 音频块，code 20000000 = 结束。"""
    import base64
    import uuid
    import urllib.request
    creds = _v3_credentials()
    if not creds:
        raise RuntimeError("doubao2 引擎需要火山密钥（VOLC_TTS2_* / VOLC_PODCAST_* / VOLC_TTS_* 任一组）")
    body = json.dumps({"user": {"uid": "daily_ai"},
                       "req_params": {"text": text, "speaker": voice,
                                      "audio_params": {"format": "mp3", "sample_rate": 24000,
                                                       "speech_rate": int(os.environ.get("TTS2_SPEECH_RATE") or 0)}}},
                      ensure_ascii=False).encode("utf-8")
    errors = []
    for attempt, (appid, token) in enumerate([c for c in creds for _ in range(2)]):   # 每组密钥试两次（偶发网络抖动）
        if attempt:
            import time as _time
            _time.sleep(1.5)
        req = urllib.request.Request("https://openspeech.bytedance.com/api/v3/tts/unidirectional", data=body, method="POST",
                                     headers={"X-Api-App-Id": appid, "X-Api-Access-Key": token,
                                              "X-Api-Resource-Id": os.environ.get("VOLC_TTS2_RESOURCE_ID") or "seed-tts-2.0",
                                              "X-Api-Request-Id": str(uuid.uuid4()), "Content-Type": "application/json"})
        try:
            audio, end = bytearray(), None
            with urllib.request.urlopen(req, timeout=120) as r:
                for line in r.read().decode("utf-8", "replace").splitlines():
                    line = line.strip()
                    if not line:
                        continue
                    msg = json.loads(line)
                    if msg.get("data"):
                        audio += base64.b64decode(msg["data"])
                    if msg.get("code") not in (0, None):
                        end = msg
            if end and end.get("code") != 20000000:
                raise RuntimeError(f"code={end.get('code')} msg={end.get('message')}")
            if not audio:
                raise RuntimeError(f"没有音频（{end}）")
            with open(out_path, "wb") as f:
                f.write(audio)
            return out_path
        except Exception as e:  # noqa: BLE001  换下一组密钥试
            detail = getattr(e, "read", lambda: b"")()
            errors.append(f"{str(e)[:120]} {detail[:200].decode('utf-8', 'replace') if detail else ''}".strip())
    raise RuntimeError("豆包 2.0 合成失败：" + " | ".join(errors))


_ENGINES = {"macos": _synth_macos, "openai": _synth_openai, "doubao": _synth_doubao, "doubao2": _synth_doubao2}


def synthesize(text, out_path, voice=None, provider=None):
    provider = (provider or DEFAULT_PROVIDER).lower()
    if provider not in _ENGINES:
        raise ValueError(f"未知 TTS_PROVIDER：{provider}（可选 {list(_ENGINES)}）")
    voice = voice or os.environ.get("TTS_VOICE") or _DEFAULT_VOICE.get(provider)
    text = (text or "").strip()
    if not text:
        raise ValueError("待合成文本为空")

    os.makedirs(os.path.dirname(os.path.abspath(out_path)) or ".", exist_ok=True)
    limit = _CHUNK_LIMIT.get(provider, 3000)
    chunks = _split_chunks(text, limit)
    engine = _ENGINES[provider]

    tmpdir = tempfile.mkdtemp(prefix="tts_")
    parts = []
    try:
        for i, ch in enumerate(chunks):
            part = os.path.join(tmpdir, f"part_{i:03d}.mp3")
            engine(ch, part, voice)
            parts.append(part)
        _concat_mp3(parts, out_path)
    finally:
        shutil.rmtree(tmpdir, ignore_errors=True)

    dur = _probe_duration(out_path) or _estimate_duration(text)
    usage_log.tts(provider, len(text), dur, label="synthesize")
    return {
        "duration_sec": dur,
        "bytes": os.path.getsize(out_path),
        "mime": "audio/mpeg",
        "voice": voice,
        "provider": provider,
    }


# ─────────────────────────────────────────────────────────
# 分段合成（带时序）—— 供视频字幕用
# ─────────────────────────────────────────────────────────
def _split_narration(text, max_chars=380):
    """把长口播稿切成「段」：先按空行分段，过长的段再按句末标点贪心打包到 max_chars 内。

    段是合成 + 字幕时序的最小单位（每段实测一个时长）。粒度取「段/数句」而非「逐句」：
    一篇 15–30 分钟稿子只需十几~几十段、十几~几十次 TTS 调用，省时省钱；视频端再把每段
    按字数比例细分成更短的字幕条（见 build_podcast_video.cues_from_segments）。
    """
    paras = [p.strip() for p in re.split(r"\n\s*\n", text or "") if p.strip()]
    out = []
    for p in paras:
        p = re.sub(r"\s+", " ", p).strip()
        if len(p) <= max_chars:
            out.append(p)
            continue
        cur = ""
        for s in re.split(r"(?<=[。！？!?…])", p):
            if not s:
                continue
            if len(cur) + len(s) > max_chars and cur:
                out.append(cur.strip())
                cur = s
            else:
                cur += s
        if cur.strip():
            out.append(cur.strip())
    # 兜底：极少数「整段无句末标点」的超长句仍可能 > max_chars，按字数硬切，保证每段有界
    bounded = []
    for s in out:
        if len(s) <= max_chars * 1.2:
            bounded.append(s)
        else:
            bounded += [s[i:i + max_chars] for i in range(0, len(s), max_chars)]
    return bounded or ([text.strip()] if (text or "").strip() else [])


def synthesize_segments(text, out_path, voice=None, provider=None):
    """单人长稿分段合成：逐段合成→实测时长→拼接成整条 mp3，并返回每段时序（供视频字幕）。

    返回除 synthesize() 的字段外，多一个 segments: [{text, start, dur, speaker:"narrator"}]，
    start/dur 为实测（ffprobe）秒；与音频严格对齐。某段合成失败则整体抛出（由调用方降级）。
    """
    provider = (provider or DEFAULT_PROVIDER).lower()
    if provider not in _ENGINES:
        raise ValueError(f"未知 TTS_PROVIDER：{provider}（可选 {list(_ENGINES)}）")
    voice = voice or os.environ.get("TTS_VOICE") or _DEFAULT_VOICE.get(provider)
    segs = _split_narration(text)
    if not segs:
        raise ValueError("待合成文本为空")

    os.makedirs(os.path.dirname(os.path.abspath(out_path)) or ".", exist_ok=True)
    tmpdir = tempfile.mkdtemp(prefix="tts_seg_")
    clips, segments, cursor = [], [], 0.0
    try:
        for i, seg in enumerate(segs):
            clip = os.path.join(tmpdir, f"seg_{i:03d}.mp3")
            meta = synthesize(seg, clip, voice=voice, provider=provider)
            dur = _probe_duration(clip) or meta["duration_sec"] or _estimate_duration(seg)
            segments.append({"text": seg, "start": round(cursor, 3),
                             "dur": round(dur, 3), "speaker": "narrator"})
            cursor += dur
            clips.append(clip)
        _concat_mp3(clips, out_path)
    finally:
        shutil.rmtree(tmpdir, ignore_errors=True)

    total = _probe_duration(out_path) or round(cursor, 1)
    # 拼接后的整条时长可能与各段实测之和有微小出入（编码边界/帧对齐）。按比例重标定每段 start/dur，
    # 让最后一段恰好结束在总时长——否则视频字幕会比音频早结束几百毫秒（末句没字幕）。
    if total and cursor > 0 and abs(total - cursor) > 0.05:
        scale = total / cursor
        acc = 0.0
        for seg in segments:
            seg["start"] = round(acc, 3)
            seg["dur"] = round(seg["dur"] * scale, 3)
            acc += seg["dur"]
        if segments:
            segments[-1]["dur"] = round(max(total - segments[-1]["start"], 0.1), 3)
    return {
        "duration_sec": total,
        "bytes": os.path.getsize(out_path),
        "mime": "audio/mpeg",
        "voice": voice,
        "provider": provider,
        "segments": segments,
    }


# ─────────────────────────────────────────────────────────
# 豆包·播客语音大模型（WebSocket V3）—— 单人讲述，最像真人、无拼接空白
# ─────────────────────────────────────────────────────────
_PODCAST_ENDPOINT = "wss://openspeech.bytedance.com/api/v3/sami/podcasttts"
# 播客大模型的「saturn_bigtts」系自然口播音色（比 HTTP 的解说腔更像真人）。可用 TTS_VOICE 覆盖。
_PODCAST_DEFAULT_VOICE = os.environ.get("PODCAST_DM_VOICE") or "zh_male_dayixiansheng_v2_saturn_bigtts"


def _split_rounds(text, max_chars=120):
    """把口播稿切成「轮」（每轮 1~数句、≤max_chars）。播客大模型按轮生成、逐轮回传精确时间戳。"""
    paras = [p.strip() for p in re.split(r"\n\s*\n", text or "") if p.strip()]
    rounds = []
    for p in paras:
        p = re.sub(r"\s+", " ", p).strip()
        cur = ""
        for s in re.split(r"(?<=[。！？!?…])", p):
            if not s:
                continue
            if len(cur) + len(s) > max_chars and cur:
                rounds.append(cur.strip())
                cur = s
            else:
                cur += s
        if cur.strip():
            rounds.append(cur.strip())
    return [r for r in rounds if r]


async def _podcast_ws(appid, token, nlp, fmt):
    import uuid as _uuid
    import websockets
    from volc_podcast_protocol import (MsgType, EventType, start_connection, finish_connection,
                                       finish_session, start_session, receive_message, wait_for_event)
    # Resource-Id / App-Key 可被环境变量覆盖：不同火山账号/服务套餐的值可能不同（403 多半是这里或权限）
    headers = {
        "X-Api-App-Id": appid,
        "X-Api-App-Key": os.environ.get("VOLC_PODCAST_APP_KEY") or "aGjiRDfUWi",
        "X-Api-Access-Key": token,
        "X-Api-Resource-Id": os.environ.get("VOLC_PODCAST_RESOURCE_ID") or "volc.service_type.10050",
        "X-Api-Connect-Id": str(_uuid.uuid4()),
    }
    req = {
        "input_id": "daily_ai", "action": 3, "nlp_texts": nlp,
        "use_head_music": False, "use_tail_music": False,
        "speaker_info": {"random_order": False},
        "audio_config": {"format": fmt, "sample_rate": 24000,
                         "speech_rate": int(os.environ.get("PODCAST_SPEECH_RATE") or 0)},
    }
    audio, segments, cur = bytearray(), [], None
    ws = await websockets.connect(_PODCAST_ENDPOINT, additional_headers=headers, max_size=None)
    try:
        await start_connection(ws)
        await wait_for_event(ws, MsgType.FullServerResponse, EventType.ConnectionStarted)
        sid = str(_uuid.uuid4())
        await start_session(ws, json.dumps(req, ensure_ascii=False).encode(), sid)
        await wait_for_event(ws, MsgType.FullServerResponse, EventType.SessionStarted)
        await finish_session(ws, sid)
        while True:
            msg = await receive_message(ws)
            if msg.type == MsgType.AudioOnlyServer and msg.event == EventType.PodcastRoundResponse:
                audio.extend(msg.payload)
            elif msg.type == MsgType.Error:
                raise RuntimeError(f"播客服务错误: {msg.payload.decode('utf-8', 'ignore')}")
            elif msg.type == MsgType.FullServerResponse:
                if msg.event == EventType.PodcastRoundStart:
                    d = json.loads(msg.payload.decode("utf-8") or "{}")
                    rid = d.get("round_id")
                    cur = None if rid in (-1, 9999) else {"text": (d.get("text") or "").strip()}
                elif msg.event == EventType.PodcastRoundEnd:
                    d = json.loads(msg.payload.decode("utf-8") or "{}")
                    if cur and not d.get("is_error") and cur["text"]:
                        segments.append({"speaker": "narrator", "text": cur["text"],
                                         "round": d.get("round_id"),      # 轮次号：调用方按它对回自己的分句
                                         "start": round(float(d.get("start_time", 0.0)), 3),
                                         "dur": round(float(d.get("audio_duration", 0.0)), 3)})
                    cur = None
            if msg.event == EventType.SessionFinished:
                break
        await finish_connection(ws)
    finally:
        await ws.close()
    return bytes(audio), segments


def synthesize_podcast(text, out_path, voice=None, rounds=None):
    """豆包·播客语音大模型：单人讲述一次性自然生成（最像真人、无拼接空白；segments 用模型回传的
    逐句精确时间戳，字幕完美对齐）。需开通「大模型语音合成-播客」服务（Resource-Id volc.service_type.10050）+
    VOLC_PODCAST_APPID(默认取 VOLC_TTS_APPID) / VOLC_PODCAST_TOKEN(默认取 VOLC_TTS_TOKEN)。
    rounds：调用方已切好的「轮」列表（如新闻视频按句切）；给了就不再按 text 自动切，segments 里的
    round 号与这个列表的下标一一对应（出错的轮会缺席，调用方按 round 号对回）。"""
    import asyncio
    appid = os.environ.get("VOLC_PODCAST_APPID") or os.environ.get("VOLC_TTS_APPID")
    token = os.environ.get("VOLC_PODCAST_TOKEN") or os.environ.get("VOLC_TTS_TOKEN")
    if not (appid and token):
        raise RuntimeError("doubao_podcast 需要 VOLC_PODCAST_APPID(或 VOLC_TTS_APPID) / "
                           "VOLC_PODCAST_TOKEN(或 VOLC_TTS_TOKEN)。")
    voice = voice or os.environ.get("TTS_VOICE") or _PODCAST_DEFAULT_VOICE
    rounds = [r.strip() for r in rounds if (r or "").strip()] if rounds is not None else _split_rounds(text)
    if not rounds:
        raise ValueError("待合成文本为空")
    nlp = [{"speaker": voice, "text": r} for r in rounds]

    audio, segments, last = b"", [], None
    for _ in range(3):          # 握手偶发失败 → 重试
        try:
            audio, segments = asyncio.run(_podcast_ws(appid, token, nlp, "mp3"))
            if audio:
                break
            last = RuntimeError("播客大模型未返回音频")
        except Exception as e:
            last = e
    if not audio:
        raise last or RuntimeError("播客大模型合成失败")

    os.makedirs(os.path.dirname(os.path.abspath(out_path)) or ".", exist_ok=True)
    with open(out_path, "wb") as f:
        f.write(audio)
    dur = _probe_duration(out_path) or round(sum(s["dur"] for s in segments), 1)
    usage_log.tts("doubao_podcast", sum(len(r) for r in rounds), dur, label="podcast")
    return {
        "duration_sec": dur,
        "bytes": os.path.getsize(out_path),
        "mime": "audio/mpeg",
        "voice": voice,
        "provider": "doubao_podcast",
        "segments": segments,
    }


if __name__ == "__main__":
    if len(sys.argv) < 3:
        print("用法：python scripts/tts.py '要合成的文本' 输出路径.mp3", file=sys.stderr)
        sys.exit(1)
    meta = synthesize(sys.argv[1], sys.argv[2])
    print(json.dumps(meta, ensure_ascii=False, indent=2))
