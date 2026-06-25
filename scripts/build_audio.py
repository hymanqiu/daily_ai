#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
AI内参日报 · 单人口播音频合成
══════════════════════════════════════════════════════════════════════════
作用：吃下当天的 digest JSON，取其中 podcast.script（编排者已写好的【单人讲述】口播稿），
      用单一音色合成一段 mp3，写入 site/audio/，并把音频文件名/时长回填进同一个 JSON
      （供 build_site.py 在页面上渲染播放器 + 在索引标「🎧 有音频」）。

为什么是「单人讲述」而非「双人对话」：
  - 用户明确要单人、通俗易懂的讲述形式；
  - 口播稿由编排者按 prompts/narrate-podcast.md 生成（一个人把今天的专题娓娓道来），
    本脚本不改写内容，只负责把文字稿合成成声音 —— 内容与声音解耦，互不污染。

诚实边界：脚本不臆造内容，只读 JSON 里已有的 script；script 为空就跳过音频、明确报告。

用法：
  python scripts/build_audio.py data/digest_2026-06-23.json
  TTS_PROVIDER=macos TTS_VOICE=Sandy python scripts/build_audio.py data/digest_...json
  TTS_PROVIDER=openai TTS_VOICE=onyx python scripts/build_audio.py data/digest_...json
依赖：tts.py（同目录）。macos 引擎需要 `say`（+ ffmpeg 转 mp3），云引擎需对应密钥。
"""

import os
import sys
import json
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import tts  # noqa: E402

SITE_DIR = os.path.abspath(os.environ.get("SITE_DIR",
                          os.path.join(os.path.dirname(__file__), "..", "site")))
AUDIO_DIR = os.path.join(SITE_DIR, "audio")

# 口播稿结尾如果还没有免责声明，补一句（与页面/索引口径一致）。
SPOKEN_DISCLAIMER = "以上就是今天这期《AI内参日报》。所有内容均来自公开信息源，仅供参考，不构成任何投资或决策建议。"


def hms(sec):
    return time.strftime("%H:%M:%S", time.gmtime(int(round(sec or 0))))


def ensure_disclaimer(script):
    """口播稿没有免责声明就在结尾补一句（容错，正常情况下 narrate-podcast.md 已含）。"""
    tail = script[-120:]
    if "不构成" in script or "仅供参考" in tail:
        return script
    return script.rstrip() + "\n\n" + SPOKEN_DISCLAIMER


def main():
    if len(sys.argv) < 2:
        print("用法：python scripts/build_audio.py data/digest_YYYY-MM-DD.json", file=sys.stderr)
        sys.exit(1)
    digest_path = sys.argv[1]
    if not os.path.exists(digest_path):
        print(f"错误：找不到 {digest_path}", file=sys.stderr)
        sys.exit(1)

    with open(digest_path, encoding="utf-8") as f:
        digest = json.load(f)

    date_iso = digest.get("date")
    edition = digest.get("edition", "")
    slug = date_iso + (f"_{edition}" if edition else "")
    pod = digest.setdefault("podcast", {})
    script = (pod.get("script") or "").strip()

    if not script:
        print("提示：digest 里没有 podcast.script，跳过音频合成。"
              "请先按 prompts/narrate-podcast.md 写好单人口播稿填进 JSON。", file=sys.stderr)
        sys.exit(2)

    script = ensure_disclaimer(script)
    pod["script"] = script  # 回写补过免责声明的版本

    os.makedirs(AUDIO_DIR, exist_ok=True)
    out_name = f"digest_{slug}.mp3"
    out_path = os.path.join(AUDIO_DIR, out_name)

    provider = (os.environ.get("TTS_PROVIDER") or tts.DEFAULT_PROVIDER).lower()
    print(f"开始合成单人口播（provider={provider}）… 约 {len(script)} 字")
    try:
        if provider in ("doubao_podcast", "podcast"):
            # 豆包·播客语音大模型：一次性自然生成，最像真人、无拼接空白，模型回传精确时序
            try:
                meta = tts.synthesize_podcast(script, out_path)
            except Exception as e:
                # 播客大模型失败（如服务未开通/403）→ 回退普通豆包分段合成，别让整期挂掉。
                fb = (os.environ.get("PODCAST_FALLBACK_PROVIDER") or "doubao").lower()
                print(f"⚠️ 播客大模型失败（{e}）→ 回退 {fb} 分段合成。", file=sys.stderr)
                meta = tts.synthesize_segments(script, out_path, provider=fb)
        else:
            # 分段合成：返回每段时序 segments（供视频字幕严格对齐音频）
            meta = tts.synthesize_segments(script, out_path)
    except Exception as e:
        pod["audio"] = ""
        pod["audio_error"] = str(e)
        pod.pop("segments", None)   # 清掉上一期残留的 segments，避免视频拿旧时序配错音频
        with open(digest_path, "w", encoding="utf-8") as f:
            json.dump(digest, f, ensure_ascii=False, indent=2)
        print(f"警告：音频合成失败（{e}）。已在 JSON 记录 audio_error，本期将无音频。\n"
              f"      本机零成本方案：TTS_PROVIDER=macos（需 macOS 的 say + ffmpeg）。", file=sys.stderr)
        sys.exit(3)

    pod["audio"] = out_name
    pod["duration_sec"] = meta["duration_sec"]
    pod["duration_hms"] = hms(meta["duration_sec"])
    pod["voice"] = meta["voice"]
    pod["provider"] = meta["provider"]
    pod["segments"] = meta["segments"]      # [{text,start,dur,speaker}]，build_podcast_video.py 消费
    pod.pop("audio_error", None)

    with open(digest_path, "w", encoding="utf-8") as f:
        json.dump(digest, f, ensure_ascii=False, indent=2)

    print(f"单人口播合成完成 ✓ {pod['duration_hms']} · {meta['bytes']} bytes · {len(meta['segments'])} 段 · "
          f"{meta['provider']}/{meta['voice']} → {out_path}")
    print(f"已回填 {digest_path} 的 podcast 字段（含 segments）。"
          f"下一步：build_site.py 出网页 / build_podcast_video.py 出视频")


if __name__ == "__main__":
    main()
