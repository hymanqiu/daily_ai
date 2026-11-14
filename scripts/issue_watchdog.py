#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
到点还没出刊？（watchdog.yml 调用）
══════════════════════════════════════════════════════════════════════════
日报靠外部定时器（cron-job.org）在荷兰时间 17:00 触发。它哑火的时候（服务故障、令牌过期）**没有任何失败的运行**，
也就没有任何告警——以前只能等作者自己发现今天没收到。失败告警（notify_failure.py）管的是「跑了但失败」，
这个脚本管的是「根本没跑」和「生成了但没发出去」。

判断哪一期该出了：荷兰时间过了 WATCHDOG_AFTER（默认 18:30）看今天这期；没过就看昨天那期
（GitHub 的定时器常晚几个小时，拖过午夜才触发时查的是昨天）。

  ok        已发布
  waiting   还是草稿，但本来就在等作者（AUTO_PUBLISH=0、v2 回落 v1、事实核对拦下——这些情况出刊时已经发过审核提醒）
  draft     还是草稿，而它本该自动发布 → 告警
  missing   这一期的文件都没有 → 告警；还在当天（23 点前）就顺手补跑一次出刊（heal=1，由工作流触发 daily-ai.yml）

同一期只提醒一次、只补跑一次：由 watchdog.yml 用缓存键记着，不在这里管。

用法：
  python scripts/issue_watchdog.py                 # 打印结论；在 Actions 里把 date / state / alert / heal 写进 GITHUB_OUTPUT
  python scripts/issue_watchdog.py --notify        # 有问题就发 Telegram（不行再邮件）
  python scripts/issue_watchdog.py --now 2026-11-14T19:00   # 测试 / 排查：假装现在是这个荷兰时间
"""

import os
import sys
import json
import argparse
import datetime

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
DATA = os.path.join(ROOT, "data")
sys.path.insert(0, HERE)

HEAL_BEFORE_HOUR = 23         # 这个点之后不再补跑：生成 + 发布要十来分钟，拖过午夜会和第二天那期搅在一起


def _tz():
    from zoneinfo import ZoneInfo
    return ZoneInfo(os.environ.get("DAILY_AI_TZ") or "Europe/Amsterdam")


def parse_after(s):
    """"18:30" → (18, 30)。写错了用默认值，不让看门狗自己先挂掉。"""
    try:
        h, m = str(s or "").strip().split(":")
        h, m = int(h), int(m)
        if 0 <= h <= 23 and 0 <= m <= 59:
            return h, m
    except ValueError:
        pass
    return 18, 30


def due_date(now, after=(18, 30)):
    """该出的是哪一期：过了截止时间看今天，没过看昨天。now 是荷兰时间。"""
    if (now.hour, now.minute) >= tuple(after):
        return now.date()
    return now.date() - datetime.timedelta(days=1)


def _load(path):
    try:
        with open(path, encoding="utf-8") as f:
            d = json.load(f)
        return d if isinstance(d, dict) else None
    except (OSError, ValueError):
        return None


def check(now, data_dir=None, after=(18, 30), auto_publish=None):
    """→ {date, state, alert, heal, subject, text}。subject / text 是给作者的那条消息（纯文字，按行），没问题时为空。"""
    import daily_report                      # 「这期本该自动发布吗」和每日汇总用同一个判断
    data_dir = data_dir or DATA
    date = due_date(now, after)
    iso = date.isoformat()
    same_day = date == now.date()
    digest = _load(os.path.join(data_dir, f"digest_{iso}.json"))
    out = {"date": iso, "state": "ok", "alert": False, "heal": False, "subject": "", "text": ""}
    when = "今天" if same_day else "昨天"
    if digest is None:
        heal = same_day and now.hour < HEAL_BEFORE_HOUR
        out.update(state="missing", alert=True, heal=heal, subject=f"⚠️ {when}（{iso}）的日报没出", text=(
            f"荷兰时间 {now:%H:%M} 了，仓库里还没有这一期。多半是 17:00 的外部定时器（cron-job.org）没触发："
            f"去它的后台看执行记录，GitHub 令牌过期也是这个表现。\n"
            + ("已自动补跑一次出刊，十来分钟后看每日汇总；再不行到 Actions →「每日自动出刊」手动 Run workflow。" if heal
               else "这一期已经补不了（出刊按当天日期生成）。先把定时器修好，免得明天再漏。")))
    elif digest.get("status") != "published":
        if daily_report.auto_publish_follows(digest, auto_publish):
            out.update(state="draft", alert=True, subject=f"⚠️ {when}（{iso}）的日报生成了，但没发布", text=(
                "它本该自动发布（流水线和事实核对都没拦）。多半是末尾触发「审核与发布」那一步没成："
                "到 Actions →「审核与发布」手动发布这一期，或在编辑台点「发布这期」。"))
        else:
            out["state"] = "waiting"
    return out


def main(argv=None):
    ap = argparse.ArgumentParser(description="到点还没出刊？")
    ap.add_argument("--notify", action="store_true", help="有问题就发给作者（Telegram，不行再邮件）")
    ap.add_argument("--now", default=None, help="假装现在是这个荷兰时间（YYYY-MM-DDTHH:MM），测试 / 排查用")
    args = ap.parse_args(argv)
    tz = _tz()
    now = datetime.datetime.fromisoformat(args.now).replace(tzinfo=tz) if args.now else datetime.datetime.now(tz)
    res = check(now, after=parse_after(os.environ.get("WATCHDOG_AFTER")))
    print(f"荷兰时间 {now:%Y-%m-%d %H:%M} · 该出的是 {res['date']} · 状态：{res['state']}"
          + ("（已过可补跑的时间）" if res["state"] == "missing" and not res["heal"] else ""))
    gh_out = os.environ.get("GITHUB_OUTPUT")
    if gh_out:
        with open(gh_out, "a", encoding="utf-8") as f:
            f.write(f"date={res['date']}\nstate={res['state']}\n"
                    f"alert={'1' if res['alert'] else '0'}\nheal={'1' if res['heal'] else '0'}\n")
    if args.notify and res["alert"]:
        import notify_author
        import html
        body = "".join(f"<p>{html.escape(line)}</p>" for line in res["text"].split("\n") if line)
        way = notify_author.send(res["subject"], body, to=[notify_author.author_address()], label="watchdog")
        print(f"提醒已发（{way}）" if way else "提醒没发出去（Telegram 和邮件都没配好）", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
