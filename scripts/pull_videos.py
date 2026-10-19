#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
一手 AI 日报 · 把最近几期的日播成片 mp4 拉到本机（output/video/<日期>/<日期>.mp4 + .srt）
══════════════════════════════════════════════════════════════════════════
news-video.yml 每次都把成片 mp4 + 字幕留成 Actions 产物 news-video-<日期>（只留 3 天）。本脚本：
  1. git fetch origin/main；
  2. 看最近 N 天（默认 3）每一期的 data/video_<日期>.json：已经传上 YouTube、本机还没有 mp4 → 下载；
  3. 下载复用编辑台的 desk_issues.download_video（gh run download，落到编辑台「视频」页认的那个目录）。
每期最多试 MAX_TRIES 次（记在 .desk/video_pull.json）：10-19 之前的期次产物里没有 mp4、产物过期了，都别每小时白拉一遍。

本机定时：~/Library/LaunchAgents/com.chen.dailyai-video-pull.plist 每小时跑一次（部署指南「本地编辑台」一节有装法）。

用法：
  python scripts/pull_videos.py                 # 最近 3 天
  python scripts/pull_videos.py --days 7
  python scripts/pull_videos.py --date 2026-10-19   # 只拉这一期（不受尝试次数限制）
"""

import os
import sys
import json
import argparse
import datetime

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import desk_issues as DI  # noqa: E402

MAX_TRIES = 3


def state_path():
    return os.path.join(DI.desk_dir(), "video_pull.json")


def load_state():
    try:
        with open(state_path(), encoding="utf-8") as f:
            d = json.load(f)
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def save_state(st):
    os.makedirs(os.path.dirname(state_path()), exist_ok=True)
    with open(state_path(), "w", encoding="utf-8") as f:
        json.dump(st, f, ensure_ascii=False, indent=1)


def recent_dates(days, today=None):
    today = today or datetime.date.today()
    return [(today - datetime.timedelta(days=i)).isoformat() for i in range(days)]


def pull(dates, force=False, log=print, video_state=None, download_video=None, state=None):
    """逐期检查、该拉就拉。返回 {日期: 结果}，结果是 "ok" / "local" / "no-video" / "gave-up" / "failed: …"。
    force=True（--date 指定一期）不看尝试次数。video_state / download_video 默认用编辑台的实现，测试可替换。"""
    video_state = video_state or DI.video_state
    download_video = download_video or DI.download_video
    state = load_state() if state is None else state
    out = {}
    for d in dates:
        try:
            st = video_state(d)
        except DI.DeskError as e:
            out[d] = f"failed: {e}"
            continue
        if st.get("local"):
            out[d] = "local"
            continue
        if not st.get("youtube"):            # 还没出片 / 没传上 YouTube：不拉（日播在跑或这期没视频）
            out[d] = "no-video"
            continue
        tries = int(state.get(d, 0))
        if tries >= MAX_TRIES and not force:
            out[d] = "gave-up"
            continue
        try:
            path = download_video(d)
            out[d] = "ok"
            state.pop(d, None)
            log(f"✓ {d} 成片已下载：{path}")
        except DI.DeskError as e:
            state[d] = tries + 1
            out[d] = f"failed: {e}"
            log(f"✗ {d} 没拉下来（第 {tries + 1} 次）：{e}")
    return out


def main():
    ap = argparse.ArgumentParser(description="把最近几期的日播成片 mp4 拉到本机")
    ap.add_argument("--days", type=int, default=3, help="往前看几天（默认 3，和产物保留天数一致）")
    ap.add_argument("--date", help="只拉这一期 YYYY-MM-DD（不受尝试次数限制）")
    args = ap.parse_args()
    stamp = datetime.datetime.now().strftime("%Y-%m-%d %H:%M")
    try:
        DI.fetch()
    except DI.DeskError as e:
        print(f"[{stamp}] git fetch 失败，用本地已有的 origin/main：{e}", file=sys.stderr)
    dates = [DI.check_date(args.date)] if args.date else recent_dates(max(1, args.days))
    state = load_state()
    res = pull(dates, force=bool(args.date), state=state)
    save_state(state)
    print(f"[{stamp}] " + "  ".join(f"{d}:{r}" for d, r in res.items()))
    return 0


if __name__ == "__main__":
    sys.exit(main())
