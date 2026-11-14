#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""到点没出刊的看门狗（scripts/issue_watchdog.py + .github/workflows/watchdog.yml）。离线、不发任何消息。"""
import os, sys, json, tempfile, datetime
_HERE = os.path.dirname(os.path.abspath(__file__))
_ROOT = os.path.dirname(_HERE)
sys.path.insert(0, os.path.join(_ROOT, "scripts"))
os.chdir(_ROOT)
for _k in ("TELEGRAM_BOT_TOKEN", "TELEGRAM_CHAT_ID", "RESEND_API_KEY", "AUTO_PUBLISH", "WATCHDOG_AFTER"):
    os.environ.pop(_k, None)
import issue_watchdog as W

ok = fail = 0
def check(name, cond, extra=""):
    global ok, fail
    if cond: ok += 1; print(f"  ✓ {name}")
    else:    fail += 1; print(f"  ✗ {name}  {extra}")

TZ = W._tz()
def at(s):
    return datetime.datetime.fromisoformat(s).replace(tzinfo=TZ)
DD = tempfile.mkdtemp()
def put(date, obj):
    with open(os.path.join(DD, f"digest_{date}.json"), "w", encoding="utf-8") as f:
        json.dump(obj, f)

print("1. 该查哪一期")
check("过了 18:30 查今天", W.due_date(at("2026-11-14T18:30")).isoformat() == "2026-11-14" and W.due_date(at("2026-11-14T23:59")).isoformat() == "2026-11-14")
check("没到 18:30 查昨天（含拖过午夜才触发的定时器）", W.due_date(at("2026-11-14T18:29")).isoformat() == "2026-11-13" and W.due_date(at("2026-11-15T01:30")).isoformat() == "2026-11-14")
check("截止时间可配；写错了用默认 18:30", W.parse_after("17:45") == (17, 45) and W.parse_after("abc") == (18, 30) and W.parse_after("") == (18, 30) and W.parse_after("25:00") == (18, 30)
      and W.due_date(at("2026-11-14T17:50"), (17, 45)).isoformat() == "2026-11-14")

print("2. 状态与动作")
r = W.check(at("2026-11-14T19:00"), data_dir=DD)
check("当天这期文件都没有 → 提醒 + 补跑", r["state"] == "missing" and r["alert"] and r["heal"] and r["date"] == "2026-11-14"
      and "今天（2026-11-14）的日报没出" in r["subject"] and "cron-job.org" in r["text"] and "已自动补跑" in r["text"], r)
r = W.check(at("2026-11-14T23:10"), data_dir=DD)
check("23 点后不再补跑（会拖过午夜），照样提醒", r["state"] == "missing" and r["alert"] and not r["heal"] and "补不了" in r["text"])
r = W.check(at("2026-11-15T02:00"), data_dir=DD)
check("拖过午夜才发现：提醒说的是昨天、不补跑（出刊按当天日期生成）", r["date"] == "2026-11-14" and r["alert"] and not r["heal"] and "昨天（2026-11-14）" in r["subject"])
put("2026-11-14", {"status": "published"})
r = W.check(at("2026-11-14T19:00"), data_dir=DD)
check("已发布 → 什么都不做", r == {"date": "2026-11-14", "state": "ok", "alert": False, "heal": False, "subject": "", "text": ""}, r)
v2 = {"status": "draft", "pipeline": {"version": "v2", "fact_check": {"block": False}}}
put("2026-11-14", v2)
r = W.check(at("2026-11-14T19:00"), data_dir=DD, auto_publish="1")
check("草稿、本该自动发布 → 提醒，不补跑（已经生成了）", r["state"] == "draft" and r["alert"] and not r["heal"] and "没发布" in r["subject"] and "审核与发布" in r["text"])
check("草稿、AUTO_PUBLISH=0（等作者审核）→ 不提醒", W.check(at("2026-11-14T19:00"), data_dir=DD, auto_publish="0")["state"] == "waiting"
      and not W.check(at("2026-11-14T19:00"), data_dir=DD, auto_publish="0")["alert"])
put("2026-11-14", {"status": "draft", "pipeline": {"version": "v2", "fact_check": {"block": True}}})
check("草稿、事实核对拦下（出刊时已发过审核提醒）→ 不提醒", not W.check(at("2026-11-14T19:00"), data_dir=DD, auto_publish="1")["alert"])
put("2026-11-14", {"status": "draft", "pipeline": {"version": "v1"}})
check("草稿、v2 回落 v1 → 不提醒", W.check(at("2026-11-14T19:00"), data_dir=DD, auto_publish="1")["state"] == "waiting")
with open(os.path.join(DD, "digest_2026-11-13.json"), "w") as f:
    f.write("{坏掉的 json")
check("文件坏了当成没有", W.check(at("2026-11-14T10:00"), data_dir=DD)["state"] == "missing")

print("3. 命令行与工作流")
out = os.path.join(DD, "gh_out")
os.environ["GITHUB_OUTPUT"] = out
W.DATA = DD
check("main 正常返回、不发消息（没带 --notify）", W.main(["--now", "2026-11-16T19:00"]) == 0)
kv = dict(l.split("=", 1) for l in open(out).read().split())
check("写进 GITHUB_OUTPUT：date / state / alert / heal", kv == {"date": "2026-11-16", "state": "missing", "alert": "1", "heal": "1"}, kv)
os.environ.pop("GITHUB_OUTPUT")
check("没配 Telegram / 邮件时 --notify 不抛错（尽力而为）", W.main(["--now", "2026-11-16T19:00", "--notify"]) == 0)
wf = open(".github/workflows/watchdog.yml", encoding="utf-8").read()
check("工作流：读最新的 main、只在没提醒过时提醒 / 补跑、提醒后记缓存", "ref: main" in wf and wf.count("steps.seen.outputs.cache-hit != 'true'") == 4
      and "actions/cache/restore@v4" in wf and "actions/cache/save@v4" in wf and "gh workflow run daily-ai.yml" in wf and "timeout-minutes" in wf)
daily = open(".github/workflows/daily-ai.yml", encoding="utf-8").read()
check("出刊工作流：有并发组、检出最新的 main、有超时；兜底 cron 提前（不再是 18:17 UTC）",
      "group: daily-ai" in daily and "cancel-in-progress: false" in daily and "ref: ${{ github.ref }}" in daily and "timeout-minutes: 45" in daily
      and '"17 18 * * *"' not in daily and '"17 13 * * *"' in daily)

print(f"\n{ok} passed, {fail} failed")
sys.exit(1 if fail else 0)
