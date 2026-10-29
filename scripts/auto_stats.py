#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
各平台数据自动填（B站 / YouTube）→ data/platform_stats.json（metrics.yml 每天跑一次）
══════════════════════════════════════════════════════════════════════════
「数据」页 →「各平台」原本全靠手填。B站、YouTube 有公开接口，按发布时记下的视频号自动抓 24 小时左右的数：
  · B站：分镜表 video.bilibili.bvid（横屏）+ video.bilibili_shorts[*].bvid（竖屏），
    公开接口 api.bilibili.com/x/web-interface/view → 播放 / 点赞 / 收藏 / 评论（不用登录）；
  · YouTube：video.youtube.id（日播）+ video.shorts[*].id（Shorts），YouTube Data API videos.list（要 YOUTUBE_API_KEY，
    公开数据用 API Key 就行，不动上传用的 OAuth 授权）→ 播放 / 点赞 / 评论（YouTube 没有收藏数）。
  同一平台当天几条加起来写进「这一期日期 × 平台」那一行，条数 = 抓到的视频数；涨粉拿不到，留给手填。
哪一期：成片渲染时间（video.rendered_at）距现在 20～48 小时的期次——metrics.yml 每天荷兰 22:30 跑一次，正好落在前一期发布后
约 29 小时，每期只填一次；--date 指定某一期则不看时间。
**不覆盖手填**：这一行已经有、且不是自动填的（没有 "source": "auto"）→ 这个平台跳过。自动填的行在编辑台里改过一次
（编辑台保存时不带 source）就变成手填，以后也不再覆盖。还没公开 / 审核中的稿件接口拿不到，跳过那一条。

用法：
  python scripts/auto_stats.py                      # 按时间挑期次，改 data/platform_stats.json（不提交；metrics.yml 负责提交）
  python scripts/auto_stats.py --date 2026-10-29    # 只填这一期
  python scripts/auto_stats.py --dry-run            # 只打印抓到的数，不写文件
"""

import os
import sys
import json
import glob
import argparse
import datetime
import urllib.parse
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE)
import platform_stats as PS  # noqa: E402

DATA = os.environ.get("DAILY_AI_DATA_DIR") or os.path.join(ROOT, "data")
STATS_PATH = os.path.join(DATA, "platform_stats.json")
WINDOW_H = (20, 48)
BILI_VIEW = "https://api.bilibili.com/x/web-interface/view?bvid={}"
YT_VIDEOS = "https://www.googleapis.com/youtube/v3/videos?part=statistics&id={}&key={}"
UA = "Mozilla/5.0 (Macintosh; Intel Mac OS X 14_0) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126 Safari/537.36"


def _get_json(url, headers=None, timeout=20):
    req = urllib.request.Request(url, headers=dict({"User-Agent": UA}, **(headers or {})))
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8"))


BILI_NOT_VISIBLE = (-404, 62002, 62004, 62012)   # 稿件不存在 / 不可见 / 审核中 / 仅自己可见：还没公开，跳过不算出错


def bili_stat(bvid, get=_get_json):
    """一条 B站稿件的 {views, likes, saves, comments}；还没公开 / 审核中 → None；
    别的错误码（比如海外 IP 被风控的 -352 / -412）→ ValueError，带上 B站给的原因（别当成「审核中」糊弄过去）。"""
    d = get(BILI_VIEW.format(urllib.parse.quote(bvid)), {"Referer": "https://www.bilibili.com/"})
    code = d.get("code") if isinstance(d, dict) else None
    if code in BILI_NOT_VISIBLE:
        return None
    if code != 0:
        raise ValueError(f"B站返回 code {code}：{(d or {}).get('message') if isinstance(d, dict) else d}")
    st = (d.get("data") or {}).get("stat") or {}
    return {"views": st.get("view"), "likes": st.get("like"), "saves": st.get("favorite"), "comments": st.get("reply")}


def youtube_stats(ids, key, get=_get_json):
    """{视频 id: {views, likes, comments}}（一次最多 50 个）；查不到的 id 不在结果里。"""
    if not ids:
        return {}
    d = get(YT_VIDEOS.format(",".join(urllib.parse.quote(i) for i in ids[:50]), urllib.parse.quote(key)))
    out = {}
    for it in (d or {}).get("items") or []:
        st = it.get("statistics") or {}
        out[it.get("id")] = {"views": _int(st.get("viewCount")), "likes": _int(st.get("likeCount")),
                             "comments": _int(st.get("commentCount"))}
    return out


def _int(v):
    try:
        return int(v)
    except (TypeError, ValueError):
        return None


def video_ids(sl):
    """{"bilibili": [bvid…], "youtube": [id…]}：横屏在前，竖屏 / Shorts 按 story 顺序。"""
    v = sl.get("video") or {}
    bili = [(v.get("bilibili") or {}).get("bvid")] + [(r or {}).get("bvid") for r in (v.get("bilibili_shorts") or {}).values()]
    yt = [(v.get("youtube") or {}).get("id")] + [(r or {}).get("id") for r in (v.get("shorts") or {}).values()]
    return {"bilibili": [b for b in bili if b], "youtube": [y for y in yt if y]}


def _sum(stats):
    """几条视频的数加起来 → 一行（某个字段所有条都拿不到就不写这个字段）。"""
    row = {"posts": len(stats)}
    for f in ("views", "likes", "saves", "comments"):
        vals = [s[f] for s in stats if s.get(f) is not None]
        if vals:
            row[f] = sum(int(x) for x in vals)
    return row


def collect(sl, yt_key=None, get=_get_json, log=print):
    """一期的 {平台: 一行}（抓不到任何一条的平台不在结果里）。"""
    ids = video_ids(sl)
    rows = {}
    got = []
    for b in ids["bilibili"]:
        try:
            s = bili_stat(b, get=get)
        except Exception as e:  # noqa: BLE001  一条失败不影响别的
            log(f"  B站 {b} 没取到：{str(e)[:120]}")
            continue
        if s:
            got.append(s)
        else:
            log(f"  B站 {b} 还没公开 / 审核中，跳过")
    if got:
        rows["bilibili"] = _sum(got)
    if ids["youtube"]:
        if not yt_key:
            log("  没配 YOUTUBE_API_KEY，YouTube 跳过（部署指南「各平台数据自动填」）")
        else:
            try:
                ys = youtube_stats(ids["youtube"], yt_key, get=get)
                if ys:
                    rows["youtube"] = _sum([ys[i] for i in ids["youtube"] if i in ys])
            except Exception as e:  # noqa: BLE001
                log(f"  YouTube 没取到：{str(e)[:120]}")
    return rows


def merge(stats, date, rows, now=None):
    """把自动抓的数写进 stats（就地改）。手填过的平台不动。返回改了哪些平台。"""
    stats.setdefault("about", PS.ABOUT)
    day = stats.setdefault("entries", {}).setdefault(date, {})
    stamp = (now or datetime.datetime.now(datetime.timezone.utc)).isoformat(timespec="seconds")
    changed = []
    for p, row in rows.items():
        old = day.get(p)
        if old and old.get("source") != "auto":
            continue                                   # 手填的不覆盖
        clean = PS.clean_row(p, row) or {}
        new = dict(clean, source="auto")
        if {k: v for k, v in (old or {}).items() if k != "updated_at"} != new:
            day[p] = dict(new, updated_at=stamp)
            changed.append(p)
    if not day:
        stats["entries"].pop(date, None)
    stats["entries"] = dict(sorted(stats["entries"].items()))
    return changed


def _ts(s):
    try:
        return datetime.datetime.fromisoformat(str(s).replace("Z", "+00:00")).timestamp()
    except ValueError:
        return None


def pick_dates(data_dir, now=None):
    """成片渲染时间距现在 WINDOW_H 小时内的期次。"""
    now = now if now is not None else datetime.datetime.now(datetime.timezone.utc).timestamp()
    out = []
    for p in sorted(glob.glob(os.path.join(data_dir, "video_*.json")))[-10:]:
        try:
            sl = json.load(open(p, encoding="utf-8"))
        except (OSError, ValueError):
            continue
        t = _ts(((sl.get("video") or {}).get("rendered_at")) or "")
        if t and WINDOW_H[0] * 3600 <= now - t <= WINDOW_H[1] * 3600 and sl.get("date"):
            out.append(sl["date"])
    return out


def main(argv=None):
    ap = argparse.ArgumentParser(description="B站 / YouTube 数据自动填进 data/platform_stats.json")
    ap.add_argument("--date", help="只填这一期 YYYY-MM-DD（不看时间窗口）")
    ap.add_argument("--dry-run", action="store_true", help="只打印，不写文件")
    args = ap.parse_args(argv)
    dates = [args.date] if args.date else pick_dates(DATA)
    if not dates:
        print("各平台自动填：没有发布约 24 小时的期次，跳过。")
        return 0
    try:
        stats = json.load(open(STATS_PATH, encoding="utf-8"))
    except FileNotFoundError:
        stats = {"about": PS.ABOUT, "entries": {}}
    except ValueError:
        print(f"警告：{STATS_PATH} 不是合法 JSON，不覆盖（先修好它）。", file=sys.stderr)
        return 0
    key = (os.environ.get("YOUTUBE_API_KEY") or "").strip()
    total = []
    for d in dates:
        try:
            sl = json.load(open(os.path.join(DATA, f"video_{d}.json"), encoding="utf-8"))
        except (OSError, ValueError):
            print(f"  {d}：没有分镜表，跳过")
            continue
        rows = collect(sl, yt_key=key)
        print(f"  {d}：" + ("；".join(f"{p} {r}" for p, r in rows.items()) or "什么都没取到"))
        if not args.dry_run:
            ch = merge(stats, d, rows)
            total += [f"{d}/{p}" for p in ch]
    if args.dry_run or not total:
        print("各平台自动填：没有要写的。" if not args.dry_run else "（dry-run，不写文件）")
        return 0
    with open(STATS_PATH, "w", encoding="utf-8") as f:
        f.write(json.dumps(stats, ensure_ascii=False, indent=1) + "\n")
    print(f"各平台自动填：更新了 {'、'.join(total)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
