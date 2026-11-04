#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
各平台周报（每周一，Telegram）：上周一～周日各平台的发布数据 + 同期邮件订阅变化
══════════════════════════════════════════════════════════════════════════
数据：data/platform_stats.json（编辑台「数据」→「各平台」手填 + auto_stats.py 自动填）；邮件订阅数取监控快照的
history.json（metrics 分支，每天一行 subscribers）。metrics.yml 每晚跑一次本脚本：
  · 周一（荷兰时间）发上周的；定时常延迟几个小时，周二也算（还没发过就补发）；
  · 发过的周记在 platform_stats.json 的 weekly_review_sent（ISO 周，比如 2026-W44），同一周不重复发；--force 不管这些。

  📊 各平台周报 · 10/26–11/01
  B站：7 天 · 21 条 · 播放 1.2万（每条 571，比上周 ↑32%）· 互动 4.1% · 涨粉 +35
  小红书：5 天 · 5 条 · 播放 3,100（每条 620）· 互动 8.0% · 涨粉 +12
  这周没填：抖音、X
  📬 邮件订阅：+12（230 → 242）
  🏆 每条播放最高：小红书（620）· 每条涨粉最高：小红书（+2.4）
  ⚠️ 数据不全：视频号只填了 2/7 天，先别下结论

用法：
  python scripts/weekly_review.py --history <metrics/history.json>          # 工作流里：周一 / 周二、这周没发过才发
  python scripts/weekly_review.py --history <...> --force --print           # 本机：不看日子，只打印、不发、不记
"""

import os
import sys
import json
import html
import argparse
import datetime

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE)
import platform_stats as PS  # noqa: E402

DATA = os.environ.get("DAILY_AI_DATA_DIR") or os.path.join(ROOT, "data")
STATS_PATH = os.path.join(DATA, "platform_stats.json")
FULL_DAYS = 5                              # 一周填了不到 5 天：数据不全，不拿来下结论
SEND_WEEKDAYS = (0, 1)                     # 周一发；定时延迟到周二也补发


# 2026-11-04 起国内三个平台不用手填：每周把创作者中心「作品数据」列表截图转发给机器人，stats_inbox.py 识图自动记（每 4 小时收一次）
SCREENSHOT_TIP = ("📸 现在顺手把小红书 / 抖音 / 视频号创作者中心「作品数据」列表各截一张，直接发到这个聊天"
                  "（图片说明写平台名更准），几小时内自动记好、回你一条对上了几条。")


def local_today(now=None):
    """荷兰时间的今天（DAILY_AI_TZ，默认 Europe/Amsterdam）。"""
    try:
        from zoneinfo import ZoneInfo
        tz = ZoneInfo(os.environ.get("DAILY_AI_TZ") or "Europe/Amsterdam")
    except Exception:  # noqa: BLE001  没有时区库就按 UTC+1
        tz = datetime.timezone(datetime.timedelta(hours=1))
    return (now or datetime.datetime.now(datetime.timezone.utc)).astimezone(tz).date()


def last_week(today):
    """today 之前最近一个完整的周一～周日 → (周一, 周日, ISO 周标签)。"""
    sunday = today - datetime.timedelta(days=today.weekday() + 1)
    monday = sunday - datetime.timedelta(days=6)
    y, w, _ = sunday.isocalendar()
    return monday, sunday, f"{y}-W{w:02d}"


def _n(x):
    """数字 → 好读的写法：12,345 → 1.2万；None → —。"""
    if x is None:
        return "—"
    if abs(x) >= 10000:
        return f"{x / 10000:.1f}万"
    return f"{x:,}"


def subs_change(history, monday, sunday):
    """邮件订阅：这周第一天之前最后一行 → 这周最后一行。返回 (前, 后) 或 None。"""
    rows = [h for h in history or [] if isinstance(h, dict) and h.get("subscribers") is not None and h.get("date")]
    before = [h for h in rows if h["date"] < monday.isoformat()]
    within = [h for h in rows if monday.isoformat() <= h["date"] <= sunday.isoformat()]
    start = before[-1] if before else (within[0] if within else None)
    end = within[-1] if within else None
    if not start or not end or start is end:
        return None
    return start["subscribers"], end["subscribers"]


def build(stats, history, today):
    """→ (消息 HTML, 周标签)。纯函数。"""
    monday, sunday, week = last_week(today)
    cur = PS.summary(stats, sunday.isoformat(), days=7)["platforms"]
    prev = {p["platform"]: p for p in PS.summary(stats, (sunday - datetime.timedelta(days=7)).isoformat(), days=7)["platforms"]}
    lines = [f"📊 <b>各平台周报 · {monday.month}/{monday.day}–{sunday.month}/{sunday.day}</b>"]
    has, empty, partial = [], [], []
    for p in cur:
        if not p["days"]:
            empty.append(p["name"])
            continue
        has.append(p)
        parts = [f"{p['days']} 天", f"{p['posts']} 条"]
        if p["views"] is not None:
            v = f"播放 {_n(p['views'])}（每条 {_n(p['views_per_post'])}"
            pv = prev.get(p["platform"], {}).get("views_per_post")
            if pv and p["views_per_post"] is not None:
                ch = (p["views_per_post"] - pv) / pv
                v += f"，比上周 {'↑' if ch >= 0 else '↓'}{abs(ch) * 100:.0f}%"
            parts.append(v + "）")
        if p["engagement_rate"] is not None:
            parts.append(f"互动 {p['engagement_rate'] * 100:.1f}%")
        if p["followers"] is not None:
            parts.append(f"涨粉 {p['followers']:+d}")
        lines.append(f"<b>{html.escape(p['name'])}</b>：" + " · ".join(parts))
        if p["days"] < FULL_DAYS:
            partial.append(f"{p['name']}只填了 {p['days']}/7 天")
    if not has:
        lines.append("这周各平台都没有数据（YouTube 会自动填；国内三个平台靠截图，见下一行）。")
    elif empty:
        lines.append("这周没填：" + "、".join(empty))
    sc = subs_change(history, monday, sunday)
    if sc:
        lines.append(f"📬 邮件订阅：{sc[1] - sc[0]:+d}（{sc[0]} → {sc[1]}）")
    full = [p for p in has if p["days"] >= FULL_DAYS]
    best = []
    vp = [p for p in full if p["views_per_post"] is not None]
    if len(vp) >= 2:
        b = max(vp, key=lambda p: p["views_per_post"])
        best.append(f"每条播放最高：{b['name']}（{_n(b['views_per_post'])}）")
    fp = [p for p in full if p["followers_per_post"] is not None]
    if len(fp) >= 2:
        b = max(fp, key=lambda p: p["followers_per_post"])
        best.append(f"每条涨粉最高：{b['name']}（{b['followers_per_post']:+g}）")
    if best:
        lines.append("🏆 " + " · ".join(best))
    if partial:
        lines.append("⚠️ 数据不全：" + "；".join(partial) + "，先别下结论")
    weeks = {datetime.date.fromisoformat(d).isocalendar()[:2] for d in (stats.get("entries") or {})
             if d <= sunday.isoformat()}
    if len(weeks) >= 2:
        lines.append(f"已经攒了 {len(weeks)} 周：编辑台「数据」→「各平台」看近 14 天对比，决定留哪几个平台。")
    lines.append(SCREENSHOT_TIP)
    return "\n".join(lines), week


def due(stats, today, force=False):
    """今天该不该发：周一 / 周二、上周还没发过（--force 不管）。"""
    if force:
        return True
    return today.weekday() in SEND_WEEKDAYS and stats.get("weekly_review_sent") != last_week(today)[2]


def main(argv=None):
    ap = argparse.ArgumentParser(description="各平台周报（每周一发到 Telegram）")
    ap.add_argument("--history", help="监控快照的 history.json（邮件订阅数；没有就不写订阅那行）")
    ap.add_argument("--force", action="store_true", help="不看今天是不是周一 / 发没发过")
    ap.add_argument("--print", dest="only_print", action="store_true", help="只打印，不发、不记")
    args = ap.parse_args(argv)
    try:
        stats = json.load(open(STATS_PATH, encoding="utf-8"))
    except FileNotFoundError:
        stats = {"about": PS.ABOUT, "entries": {}}
    except ValueError:
        print(f"警告：{STATS_PATH} 不是合法 JSON，周报不发。", file=sys.stderr)
        return 0
    today = local_today()
    if not due(stats, today, args.force):
        print(f"周报：今天（{today}）不用发。")
        return 0
    history = []
    if args.history:
        try:
            history = json.load(open(args.history, encoding="utf-8")) or []
        except (OSError, ValueError):
            print(f"  没读到 {args.history}，周报里不写邮件订阅。")
    text, week = build(stats, history, today)
    print(text)
    if args.only_print:
        return 0
    import notify_author
    if not notify_author.telegram(text, label="weekly_review"):
        print("周报没发出去（Telegram 没配好或出错），明天再试。", file=sys.stderr)
        return 0
    stats["weekly_review_sent"] = week
    with open(STATS_PATH, "w", encoding="utf-8") as f:
        f.write(json.dumps(stats, ensure_ascii=False, indent=1) + "\n")
    print(f"周报已发（{week}）。")
    return 0


if __name__ == "__main__":
    sys.exit(main())
