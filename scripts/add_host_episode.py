#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
真人主持单集 → 播客订阅源（site/podcast.xml）
══════════════════════════════════════════════════════════════════════════
日播是 AI 合成语音（build_podcast_feed.py）；每周作者自己录一期点评，用这个脚本放进同一个订阅源：

  1. 把录音（m4a / wav / mp3 都行）转成单声道 mp3 → site/audio/host_<date>.mp3
  2. 登记进 data/podcast_episodes.json（kind=host；同一天重跑只替换），日播不受影响、互不挤占
  3. 重写 site/podcast.xml

不调模型、不联网。之后把 site/、data/podcast_episodes.json 提交并推送，部署后各平台自动收到新单集。

用法：
  python scripts/add_host_episode.py --audio ~/录音.m4a --title "本周 AI 三件大事" --notes notes.txt
  python scripts/add_host_episode.py --audio ~/录音.m4a --title "..." --date 2026-10-25 --description "一句话简介"
  --notes 是文字稿 / 要点（文本文件），会写进节目简介；没给就只用 --description。
"""

import os
import re
import sys
import argparse
import datetime

DESC_MAX = 3900
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import build_podcast_feed as P  # noqa: E402


def make_episode(date, title, description, notes, size, dur, base=None):
    """主持单集的索引记录（命令行和编辑台共用）。校验标题 / 日期；简介 = 一句话 + 要点，末尾订阅链接，整体不超过 Apple 的上限。"""
    title = re.sub(r"\s+", " ", title or "").strip()
    if not title:
        raise ValueError("缺标题（--title）")
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", date or ""):
        raise ValueError("--date 要 YYYY-MM-DD")
    desc = "\n\n".join(x.strip() for x in (description, notes) if x and x.strip())
    tail = f"订阅邮件版：{P.subscribe_link(base)}"
    desc = desc[:DESC_MAX - len(tail) - 2].rstrip()          # Apple Podcasts 简介上限 4000 字符，超了会被拒
    desc = "\n\n".join(x for x in (desc, tail) if x)
    return {"date": date, "kind": "host", "title": title, "description": desc,
            "audio": f"host_{date}.mp3", "bytes": size, "duration_sec": dur}


def run(audio, title, date, description="", notes="", log=print):
    make_episode(date, title, description, notes, 0, 0)       # 先校验，免得白转一遍码
    if not os.path.isfile(audio):
        raise ValueError(f"找不到录音文件：{audio}")
    audio_dir = os.path.join(P.SITE_DIR, "audio")
    name = f"host_{date}.mp3"
    size = P.encode_mp3(audio, os.path.join(audio_dir, name))
    dur = P.probe_duration(os.path.join(audio_dir, name)) or 0
    ep = make_episode(date, title, description, notes, size, dur)
    idx_path = os.path.join(P.DATA, P.INDEX_NAME)
    idx = P.load_index(idx_path)
    for gone in P.add_episode(idx, ep):
        if gone.get("audio", "").startswith("host_"):
            try:
                os.remove(os.path.join(audio_dir, gone["audio"]))
            except OSError:
                pass
    P.save_index(idx, idx_path)
    P.write_feed(idx)
    log(f"主持单集 ✓ {name} · {P.hms(dur)} · {size / 1e6:.1f} MB · 订阅源共 {len(idx['episodes'])} 期")
    return ep


def main():
    ap = argparse.ArgumentParser(description="真人录音 → 播客订阅源")
    ap.add_argument("--audio", required=True, help="录音文件（m4a / wav / mp3）")
    ap.add_argument("--title", required=True)
    ap.add_argument("--date", default=datetime.date.today().isoformat(), help="默认今天")
    ap.add_argument("--description", default="", help="一句话简介")
    ap.add_argument("--notes", help="文字稿 / 要点文件（文本），附在简介里")
    args = ap.parse_args()
    notes = ""
    if args.notes:
        with open(os.path.expanduser(args.notes), encoding="utf-8") as f:
            notes = f.read()
    try:
        run(os.path.expanduser(args.audio), args.title, args.date, args.description, notes)
    except (ValueError, RuntimeError) as e:
        print(f"错误：{e}", file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    main()
