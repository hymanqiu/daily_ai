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
    doubao  字节·豆包语音合成大模型（火山引擎），中文最自然；需 VOLC_TTS_APPID/VOLC_TTS_TOKEN。
            （此处给出占位实现路径，密钥就绪后照注释补齐即可。）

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

DEFAULT_PROVIDER = (os.environ.get("TTS_PROVIDER") or "macos").strip().lower()

_DEFAULT_VOICE = {
    # Tingting 是 macOS 自带、始终可用的普通话女声，对中文最稳。
    # 注意：Sonoma 新音色（Sandy/Eddy/Reed…）需先在「系统设置→辅助功能→朗读内容→
    # 管理声音」里下载中文数据，否则对中文只产出 ~0.01s 静音。脚本已加静音检测兜底。
    "macos": "Tingting",     # 备选：Meijia(zh_TW) / Sinji(zh_HK)
    "openai": "onyx",        # 沉稳男声；可用 TTS_VOICE 切 alloy / nova / shimmer
    "doubao": "zh_male_M392_conversation_wvae_bigtts",
}
# 各引擎单次请求安全文本上限（字符）。openai 硬上限 4096；say 基本不限，给个大值。
_CHUNK_LIMIT = {"macos": 100000, "openai": 3500, "doubao": 300}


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
    """豆包·火山引擎占位：密钥就绪后照火山 HTTP V1 协议补齐（见 daily-stock/synd_tts.py）。"""
    raise NotImplementedError(
        "doubao 引擎需补齐火山引擎 HTTP 调用并配置 VOLC_TTS_APPID / VOLC_TTS_TOKEN；"
        "可直接移植 daily-stock 项目的 synd_tts.py。当前请用 TTS_PROVIDER=macos 或 openai。")


_ENGINES = {"macos": _synth_macos, "openai": _synth_openai, "doubao": _synth_doubao}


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
    return {
        "duration_sec": dur,
        "bytes": os.path.getsize(out_path),
        "mime": "audio/mpeg",
        "voice": voice,
        "provider": provider,
    }


if __name__ == "__main__":
    if len(sys.argv) < 3:
        print("用法：python scripts/tts.py '要合成的文本' 输出路径.mp3", file=sys.stderr)
        sys.exit(1)
    meta = synthesize(sys.argv[1], sys.argv[2])
    print(json.dumps(meta, ensure_ascii=False, indent=2))
