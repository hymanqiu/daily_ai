#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
一手 AI 日报 · 把最近几期的日播成片 mp4 和素材包拉到本机（output/video/<日期>/）
══════════════════════════════════════════════════════════════════════════
news-video.yml 每次都把成片 mp4 + 字幕留成 Actions 产物 news-video-<日期>（只留 1 天，2026-10-26 起；原 3 天）。本脚本：
  1. git fetch origin/main；
  2. 看最近 N 天（默认 3）每一期的 data/video_<日期>.json：已经传上 YouTube、本机还没有 mp4 → 下载；
     本机有、但这期 CI 重跑过（线上成片的渲染时间 / 时长和本机 .video.json 记的对不上，desk_issues.video_fresh）
     → 旧片改名 <日期>_旧版.mp4 留着，再下新版；
  3. 下载复用编辑台的 desk_issues.download_video（gh run download，落到编辑台「视频」页认的那个目录）。
  4. 素材包 news-pack-<日期>（截图 + 配音 + 原文划亮片段，约 80 MB）也一起拉：线上分镜表有时间轴、本机没有或是这期
     重跑之前的旧包（desk_issues.pack_fresh）→ desk_issues.download_pack。竖屏 build_vertical_video.py 要重渲横屏，离不开素材包，
     产物 1 天就过期，过期前没拉下来那一期要用「素材包」模式重跑 news-video.yml 才能出竖屏。
  5. 拉完顺手更新这几期的分发包 output/distribute/<日期>/（build_distribute.py：横屏 / 竖屏硬链接 + 各平台文案；
     本机有成片或竖屏的期次才做，没变化不改文件）。
每期最多试 MAX_TRIES 次，mp4 和素材包分开记（.desk/video_pull.json 的 "video" / "pack"）：10-19 之前的期次产物里没有 mp4、
产物过期了，都别每小时白拉一遍。
不想拉素材包（占地方）：加 --no-pack，或环境变量 / .env 里设 DAILYAI_PULL_PACK=0。

本机定时：~/Library/LaunchAgents/com.chen.dailyai-video-pull.plist 每小时跑一次（部署指南「本地编辑台」一节有装法）。

用法：
  python scripts/pull_videos.py                 # 最近 3 天
  python scripts/pull_videos.py --days 7
  python scripts/pull_videos.py --date 2026-10-19   # 只拉这一期（不受尝试次数限制）
  python scripts/pull_videos.py --no-pack       # 只拉成片，不拉素材包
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
    """{"video": {日期: 失败次数}, "pack": {日期: 失败次数}}。旧版文件是扁平的 {日期: 次数}（只有 mp4）→ 归到 "video"。"""
    try:
        with open(state_path(), encoding="utf-8") as f:
            d = json.load(f)
    except (OSError, ValueError):
        d = {}
    d = d if isinstance(d, dict) else {}
    out = {"video": {}, "pack": {}}
    for k, v in d.items():
        if k in out and isinstance(v, dict):
            out[k].update(v)
        elif isinstance(v, int):
            out["video"][k] = v
    return out


def save_state(st):
    os.makedirs(os.path.dirname(state_path()), exist_ok=True)
    with open(state_path(), "w", encoding="utf-8") as f:
        json.dump(st, f, ensure_ascii=False, indent=1)


def packs_enabled(no_pack=False):
    """--no-pack 或 DAILYAI_PULL_PACK=0/false/no/off → 不拉素材包。"""
    if no_pack:
        return False
    return DI.env_value("DAILYAI_PULL_PACK").lower() not in ("0", "false", "no", "off")


def recent_dates(days, today=None):
    today = today or datetime.date.today()
    return [(today - datetime.timedelta(days=i)).isoformat() for i in range(days)]


def set_aside(date):
    """本机旧成片改名 <日期>_旧版.mp4（已有就 _旧版2、_旧版3…），不删。返回 (原路径, 新路径)；本机没有 → None。"""
    vdir = DI.video_dir(date)
    src = os.path.join(vdir, f"{date}.mp4")
    if not os.path.isfile(src):
        return None
    n = 1
    while True:
        dst = os.path.join(vdir, f"{date}_旧版{n if n > 1 else ''}.mp4")
        if not os.path.exists(dst):
            break
        n += 1
    os.rename(src, dst)
    return src, dst


def pull(dates, force=False, log=print, video_state=None, download_video=None, state=None, video_local_ok=None):
    """逐期检查、该拉就拉。返回 {日期: 结果}，结果是 "ok" / "updated" / "local" / "no-video" / "gave-up" / "failed: …"。
    本机有 mp4 但不是线上这一版（CI 重跑过）→ 旧片改名留着、下新版（"updated"）；没下成就把旧片改回来。
    force=True（--date 指定一期）不看尝试次数。video_state / download_video / video_local_ok 默认用编辑台的实现，测试可替换。"""
    video_state = video_state or DI.video_state
    download_video = download_video or DI.download_video
    video_local_ok = video_local_ok or DI.video_fresh
    state = load_state() if state is None else state
    out = {}
    for d in dates:
        try:
            st = video_state(d)
        except DI.DeskError as e:
            out[d] = f"failed: {e}"
            continue
        stale = bool(st.get("local")) and not video_local_ok(d)
        if st.get("local") and not stale:
            out[d] = "local"
            continue
        if not st.get("youtube"):            # 还没出片 / 没传上 YouTube：不拉（日播在跑或这期没视频）
            out[d] = "local" if st.get("local") else "no-video"
            continue
        tries = int(state.get(d, 0))
        if tries >= MAX_TRIES and not force:
            out[d] = "gave-up"
            continue
        moved = set_aside(d) if stale else None
        try:
            path = download_video(d)
            out[d] = "updated" if stale else "ok"
            state.pop(d, None)
            log(f"✓ {d} 成片已下载：{path}" + (f"（这期重跑过，旧片留作 {os.path.basename(moved[1])}）" if moved else ""))
        except DI.DeskError as e:
            if moved and not os.path.exists(moved[0]):
                os.rename(moved[1], moved[0])
            state[d] = tries + 1
            out[d] = f"failed: {e}"
            log(f"✗ {d} 没拉下来（第 {tries + 1} 次）：{e}")
    return out


def pull_packs(dates, force=False, log=print, video_state=None, download_pack=None, pack_local_ok=None, state=None):
    """素材包：线上分镜表有时间轴（pack_remote）、本机没有 → 下载。结果 "ok" / "local" / "no-pack" / "gave-up" / "failed: …"。
    state 是素材包自己的失败次数（和 mp4 分开记）；其余同 pull()。"""
    video_state = video_state or DI.video_state
    download_pack = download_pack or DI.download_pack
    pack_local_ok = pack_local_ok or DI.pack_fresh       # 本机有、且是线上这一版分镜表的包才算有（重跑过要重新拉）
    state = {} if state is None else state
    out = {}
    for d in dates:
        if pack_local_ok(d):
            out[d] = "local"
            state.pop(d, None)
            continue
        try:
            st = video_state(d)
        except DI.DeskError as e:
            out[d] = f"failed: {e}"
            continue
        if not st.get("pack_remote"):         # 这期没出分镜 / 配音：没有素材包
            out[d] = "no-pack"
            continue
        tries = int(state.get(d, 0))
        if tries >= MAX_TRIES and not force:
            out[d] = "gave-up"
            continue
        try:
            download_pack(d)
            out[d] = "ok"
            state.pop(d, None)
            log(f"✓ {d} 素材包已下载")
        except DI.DeskError as e:
            state[d] = tries + 1
            out[d] = f"failed: {e}"
            log(f"✗ {d} 素材包没拉下来（第 {tries + 1} 次）：{e}")
    return out


def refresh_distribute(dates, log=print, build=None, has_media=None):
    """本机有横屏成片或竖屏的期次 → 更新分发包。返回 {日期: "ok" / "same" / "skip" / "failed: …"}；出错不影响拉片。"""
    if build is None:
        try:
            import build_distribute as BD
        except Exception as e:  # noqa: BLE001  分发包模块本身坏了也不能拖垮拉片
            log(f"✗ 分发包模块载入失败：{e}")
            return {d: f"failed: {e}" for d in dates}
        build = BD.build_online
    has_media = has_media or (lambda d: os.path.isfile(os.path.join(DI.video_dir(d), f"{d}.mp4"))
                              or os.path.isdir(DI.vertical_dir(d)))
    out = {}
    for d in dates:
        if not has_media(d):
            out[d] = "skip"
            continue
        try:
            res = build(d)
            out[d] = "ok" if res["changed"] else "same"
            if res["changed"]:
                log(f"✓ {d} 分发包已更新：{res['path']}")
        except Exception as e:  # noqa: BLE001  分发包只是顺手做，挂了不影响拉片
            out[d] = f"failed: {e}"
            log(f"✗ {d} 分发包没做成：{e}")
    return out


def main():
    ap = argparse.ArgumentParser(description="把最近几期的日播成片 mp4 和素材包拉到本机")
    ap.add_argument("--days", type=int, default=3, help="往前看几天（默认 3，和产物保留天数一致）")
    ap.add_argument("--date", help="只拉这一期 YYYY-MM-DD（不受尝试次数限制）")
    ap.add_argument("--no-pack", action="store_true", help="不拉素材包（也可设 DAILYAI_PULL_PACK=0）")
    args = ap.parse_args()
    stamp = datetime.datetime.now().strftime("%Y-%m-%d %H:%M")
    try:
        DI.fetch()
    except DI.DeskError as e:
        print(f"[{stamp}] git fetch 失败，用本地已有的 origin/main：{e}", file=sys.stderr)
    dates = [DI.check_date(args.date)] if args.date else recent_dates(max(1, args.days))
    state = load_state()
    res = pull(dates, force=bool(args.date), state=state["video"])
    line = "  ".join(f"{d}:{r}" for d, r in res.items())
    if packs_enabled(args.no_pack):
        pres = pull_packs(dates, force=bool(args.date), state=state["pack"])
        line += "  | 素材包 " + "  ".join(f"{d}:{r}" for d, r in pres.items())
    save_state(state)
    dres = refresh_distribute(dates)
    line += "  | 分发包 " + "  ".join(f"{d}:{r}" for d, r in dres.items())
    print(f"[{stamp}] " + line)
    return 0


if __name__ == "__main__":
    sys.exit(main())
