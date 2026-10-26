#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
监控数据采集（每天一次，metrics.yml）→ metrics 分支 → 编辑台 /metrics 页
══════════════════════════════════════════════════════════════════════════
一期（不用另开权限）汇总六块，算出告警：
  用量      data/usage/（usage_log.py 记的每笔调用）：每天 tokens、配音字数、发信量；填了单价就估花费、对比月预算
  内容源    digest["source_stats"]（source_stats.py）+ config/sources.json：每个源来了多少、用上多少、几天没更新；条目链接的站点分布
  稳定性    GitHub Actions 接口：每个工作流近 7 / 30 天成功率、平均耗时、最近一次失败
  内容质量  digest["pipeline"]（v1/v2、请核对数字、事实核对、链接对不上）+ data/video_*.json（视频质检、YouTube / Shorts 上传）
  订阅      Buttondown 接口：订阅人数、最近几封邮件的数据（拿不到就记 error，不拦）
  容量      GitHub 接口：仓库大小、Actions 产物占用（私有仓库免费 500 MB）、缓存

输出（--out 目录，就是 metrics 分支的 metrics/）：
  latest.json            最新一份完整快照
  daily/<日期>.json      每天一份（同 latest）
  history.json           每天一行的精简数字（面板画趋势）

告警：和上一份快照比，有**新出现**的告警才发邮件（--email；收件人同其他提醒：AUTHOR_EMAIL 或 TO_EMAIL 第一个）。

用法：
  python scripts/collect_metrics.py --out /tmp/metrics                 # 本机：只读仓库里的 data/，GitHub / Buttondown 有密钥才查
  python scripts/collect_metrics.py --out /tmp/metrics --no-network    # 完全离线
  python scripts/collect_metrics.py --out "$OUT" --email               # metrics.yml 里这么跑
  环境变量：GITHUB_TOKEN / GH_TOKEN、GITHUB_REPOSITORY（Actions 自带）、BUTTONDOWN_API_KEY、RESEND_API_KEY / FROM_EMAIL / AUTHOR_EMAIL / TO_EMAIL
"""

import os
import re
import sys
import json
import glob
import argparse
import datetime
import urllib.request
import urllib.error
import urllib.parse
from collections import Counter

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE)
import usage_log  # noqa: E402  用量记账（token / 配音 / 邮件），见 usage_log.py

DATA = os.environ.get("DAILY_AI_DATA_DIR") or os.path.join(ROOT, "data")
CONFIG = os.path.join(ROOT, "config")
HISTORY_DAYS = 400


def load_json(path, default=None):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return default


def days_back(today, n):
    t = datetime.date.fromisoformat(today)
    return [(t - datetime.timedelta(days=i)).isoformat() for i in range(n - 1, -1, -1)]


# ─────────────────────────────────────────────────────────
# 用量
# ─────────────────────────────────────────────────────────
def llm_cost(row, prices):
    p = prices.get(row.get("model") or "") or {}
    if not isinstance(p, dict) or p.get("input") is None or p.get("output") is None:
        return None
    cached = row.get("cached") or 0
    fresh = max(0, (row.get("input") or 0) - cached)
    cin = p.get("cached_input") if p.get("cached_input") is not None else p["input"]
    return (fresh * p["input"] + cached * cin + (row.get("output") or 0) * p["output"]) / 1e6


def usage_summary(usage_dir, today, cfg, days=30):
    prices = {k: v for k, v in (cfg.get("llm_prices_usd_per_million_tokens") or {}).items() if not k.startswith("_")}
    tts_prices = {k: v for k, v in (cfg.get("tts_prices_usd_per_10k_chars") or {}).items() if not k.startswith("_")}
    daily, by_label, by_model = [], Counter(), {}
    priced, unpriced = 0, 0          # 有一笔没单价就不报花费（报了也是少算）
    week = set(days_back(today, 7))
    for day in days_back(today, days):
        rows = usage_log.read_day(day, base=usage_dir)
        d = {"date": day, "llm_calls": 0, "input": 0, "output": 0, "cached": 0, "tts_chars": 0, "tts_seconds": 0.0,
             "emails": {}, "cost_usd": 0.0}
        for r in rows:
            kind = r.get("kind")
            if kind == "llm":
                d["llm_calls"] += 1
                for k in ("input", "output", "cached"):
                    d[k] += r.get(k) or 0
                c = llm_cost(r, prices)
                if c is None:
                    unpriced += 1
                else:
                    priced += 1
                    d["cost_usd"] += c
                m = by_model.setdefault(r.get("model") or "?", {"calls": 0, "input": 0, "output": 0, "cached": 0})
                m["calls"] += 1
                for k in ("input", "output", "cached"):
                    m[k] += r.get(k) or 0
                if day in week:
                    by_label[re.sub(r":.*$", "", r.get("label") or "?")] += (r.get("total") or 0)
            elif kind == "tts":
                d["tts_chars"] += r.get("chars") or 0
                d["tts_seconds"] += r.get("seconds") or 0
                tp = tts_prices.get(r.get("provider") or "")
                if tp is None:
                    unpriced += 1
                else:
                    priced += 1
                    d["cost_usd"] += (r.get("chars") or 0) / 1e4 * tp
            elif kind == "email":
                key = r.get("provider") or "?"
                e = d["emails"].setdefault(key, {"sent": 0, "failed": 0, "recipients": 0})
                e["sent" if r.get("ok", True) else "failed"] += 1
                e["recipients"] += r.get("to") or 0
        d["tts_seconds"] = round(d["tts_seconds"], 1)
        d["cost_usd"] = round(d["cost_usd"], 4)
        daily.append(d)
    month = today[:7]
    mrows = [d for d in daily if d["date"].startswith(month)]
    month_cost = sum(d["cost_usd"] for d in mrows)
    priced = bool(priced) and not unpriced
    if not priced:              # 没单价时别把 0.0 写进趋势，看着像「没花钱」
        for d in daily:
            d["cost_usd"] = None
    budget = cfg.get("budget_usd_month")
    day_of_month = int(today[8:10])
    import calendar
    dim = calendar.monthrange(int(today[:4]), int(today[5:7]))[1]
    return {"daily": daily, "priced": priced,
            "by_label_7d": [{"label": k, "tokens": v} for k, v in by_label.most_common(12)],
            "by_model_30d": by_model,
            "month": {"month": month, "llm_calls": sum(d["llm_calls"] for d in mrows),
                      "tokens": sum(d["input"] + d["output"] for d in mrows), "tts_chars": sum(d["tts_chars"] for d in mrows),
                      "cost_usd": round(month_cost, 2) if priced else None,
                      "projected_usd": round(month_cost / day_of_month * dim, 2) if priced and day_of_month else None,
                      "budget_usd": budget}}


# ─────────────────────────────────────────────────────────
# 内容源 + 内容质量（读仓库里的 digest / video）
# ─────────────────────────────────────────────────────────
def daily_digests(data_dir, dates):
    out = {}
    for day in dates:
        d = load_json(os.path.join(data_dir, f"digest_{day}.json"))
        if isinstance(d, dict):
            out[day] = d
    return out


def host_of(url):
    try:
        h = urllib.parse.urlsplit(url or "").hostname or ""
    except ValueError:
        return ""
    return h[4:] if h.startswith("www.") else h


def configured_sources(config_dir=CONFIG):
    """config/sources.json 里启用的简报和 YouTube 频道（X 名单由上游控制，不在这里）。"""
    c = load_json(os.path.join(config_dir, "sources.json"), {}) or {}
    out = [("简报", n.get("name")) for n in c.get("web_newsletters", []) if n.get("name") and n.get("enabled", True)]
    out += [("YouTube", y.get("name")) for y in c.get("youtube_channels", []) if y.get("name") and y.get("enabled", True)]
    return out


def source_summary(digests, today, configured, stale_days=14, days=30):
    dates = days_back(today, days)
    per = {}
    group_daily = []
    errors = []
    for day in dates:
        st = (digests.get(day) or {}).get("source_stats")
        if not isinstance(st, dict):
            continue
        group_daily.append({"date": day, **{g: v for g, v in (st.get("totals") or {}).items()}})
        if day in days_back(today, 7):
            errors += [{"date": day, "error": e} for e in st.get("errors") or []]
        for r in st.get("sources") or []:
            key = (r.get("group"), r.get("name"))
            p = per.setdefault(key, {"group": key[0], "name": key[1], "days": 0, "entries": 0, "selected": 0, "last_seen": None})
            p["days"] += 1
            p["entries"] += r.get("entries") or 0
            p["selected"] += r.get("selected") or 0
            p["last_seen"] = day
    tracked = bool(group_daily)
    first = group_daily[0]["date"] if group_daily else None
    for key in configured:
        per.setdefault(key, {"group": key[0], "name": key[1], "days": 0, "entries": 0, "selected": 0, "last_seen": None})
    t = datetime.date.fromisoformat(today)
    rows = []
    for p in per.values():
        p["configured"] = (p["group"], p["name"]) in set(configured)
        if p["last_seen"]:
            p["stale_days"] = (t - datetime.date.fromisoformat(p["last_seen"])).days
        else:   # 统计开始以来一次都没来过：从统计开始那天算
            p["stale_days"] = (t - datetime.date.fromisoformat(first)).days + 1 if first else None
        p["use_rate"] = round(p["selected"] / p["entries"], 2) if p["entries"] else None
        p["stale"] = bool(tracked and p["configured"] and p["stale_days"] is not None and p["stale_days"] >= stale_days)
        rows.append(p)
    rows.sort(key=lambda p: (not p["stale"], -(p["selected"] or 0), p["group"], p["name"] or ""))
    hosts = Counter()
    for day in dates:
        for th in (digests.get(day) or {}).get("themes", []):
            for it in th.get("items", []):
                h = host_of(it.get("url"))
                if h:
                    hosts[h] += 1
    return {"tracked_since": first, "sources": rows, "groups_daily": group_daily, "errors_7d": errors[-20:],
            "link_hosts_30d": [{"host": h, "items": n} for h, n in hosts.most_common(15)]}


def quality_summary(digests, data_dir, today, days=30):
    rows = []
    for day in days_back(today, days):
        d = digests.get(day)
        if not d:
            continue
        p = d.get("pipeline") if isinstance(d.get("pipeline"), dict) else {}
        fc = p.get("fact_check") if isinstance(p.get("fact_check"), dict) else {}
        v = load_json(os.path.join(data_dir, f"video_{day}.json"), {}) or {}
        vid = v.get("video") if isinstance(v.get("video"), dict) else {}
        qc = v.get("qc") if isinstance(v.get("qc"), dict) else {}
        rows.append({"date": day, "status": d.get("status"), "pipeline": p.get("version") or "v1",
                     "items": sum(len(t.get("items", [])) for t in d.get("themes", [])),
                     "check_numbers": len(p.get("check_numbers") or []), "weak_links": len(p.get("weak_links") or []),
                     "fact_check": ({"mode": fc.get("mode"), "flagged": fc.get("flagged", 0), "dropped": fc.get("dropped", 0),
                                     "errors": fc.get("errors", 0), "block": bool(fc.get("block"))} if fc else None),
                     "video": bool(vid.get("file") or vid.get("youtube")), "youtube": bool((vid.get("youtube") or {}).get("id")),
                     "shorts": len(vid.get("shorts") or {}),
                     "qc_errors": len(qc.get("errors") or []), "qc_warnings": len(qc.get("warnings") or [])})
    return {"daily": rows}


# ─────────────────────────────────────────────────────────
# GitHub / Buttondown（联网；拿不到就记 error）
# ─────────────────────────────────────────────────────────
def _http_json(url, headers, timeout=30):
    req = urllib.request.Request(url, headers={"User-Agent": "neuronx-metrics/1.0", "Accept": "application/json", **headers})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8"))


def github_api(path, token, repo):
    return _http_json(f"https://api.github.com/repos/{repo}{path}",
                      {"Authorization": f"Bearer {token}", "Accept": "application/vnd.github+json", "X-GitHub-Api-Version": "2022-11-28"})


def fetch_runs(token, repo, since, max_pages=10):
    runs = []
    for page in range(1, max_pages + 1):
        j = github_api(f"/actions/runs?per_page=100&page={page}&created=%3E%3D{since}", token, repo)
        batch = j.get("workflow_runs") or []
        runs += batch
        if len(batch) < 100:
            break
    return runs


def _ts(s):
    try:
        return datetime.datetime.fromisoformat((s or "").replace("Z", "+00:00"))
    except ValueError:
        return None


def runs_summary(runs, today, workflows):
    t = datetime.date.fromisoformat(today)
    out = []
    for wf in workflows:
        mine = [r for r in runs if (r.get("path") or "").endswith("/" + wf)]
        mine.sort(key=lambda r: r.get("created_at") or "", reverse=True)
        row = {"workflow": wf, "name": (mine[0].get("name") if mine else wf)}
        for label, n in (("7d", 7), ("30d", 30)):
            win = [r for r in mine if r.get("status") == "completed" and _ts(r.get("created_at"))
                   and (t - _ts(r["created_at"]).date()).days < n]
            c = Counter(r.get("conclusion") or "?" for r in win)
            judged = c.get("success", 0) + c.get("failure", 0) + c.get("timed_out", 0) + c.get("cancelled", 0)
            mins = [((_ts(r.get("updated_at")) - _ts(r.get("run_started_at") or r.get("created_at"))).total_seconds() / 60)
                    for r in win if _ts(r.get("updated_at")) and _ts(r.get("run_started_at") or r.get("created_at"))]
            row[label] = {"runs": len(win), "success": c.get("success", 0), "failure": c.get("failure", 0) + c.get("timed_out", 0),
                          "cancelled": c.get("cancelled", 0), "skipped": c.get("skipped", 0),
                          "success_rate": round(c.get("success", 0) / judged, 2) if judged else None,
                          "avg_minutes": round(sum(mins) / len(mins), 1) if mins else None}
        last = mine[0] if mine else None
        fail = next((r for r in mine if r.get("conclusion") in ("failure", "timed_out", "cancelled")), None)
        pick = lambda r: {"conclusion": r.get("conclusion") or r.get("status"), "created_at": r.get("created_at"),  # noqa: E731
                          "url": r.get("html_url"), "event": r.get("event")} if r else None
        row["last"], row["last_failure"] = pick(last), pick(fail)
        out.append(row)
    return out


def github_summary(token, repo):
    info = github_api("", token, repo)
    arts, page, total_bytes, count = [], 1, 0, 0
    while page <= 10:
        j = github_api(f"/actions/artifacts?per_page=100&page={page}", token, repo)
        batch = j.get("artifacts") or []
        for a in batch:
            if not a.get("expired"):
                count += 1
                total_bytes += a.get("size_in_bytes") or 0
                arts.append({"name": a.get("name"), "mb": round((a.get("size_in_bytes") or 0) / 1e6, 1), "expires_at": a.get("expires_at")})
        if len(batch) < 100:
            break
        page += 1
    try:
        cache = github_api("/actions/cache/usage", token, repo)
    except (urllib.error.URLError, OSError, ValueError):
        cache = {}
    arts.sort(key=lambda a: -a["mb"])
    return {"repo_size_mb": round((info.get("size") or 0) / 1024, 1), "private": info.get("private"),
            "artifacts": {"count": count, "mb": round(total_bytes / 1e6, 1), "largest": arts[:8]},
            "cache_mb": round((cache.get("active_caches_size_in_bytes") or 0) / 1e6, 1)}


BUTTONDOWN = "https://api.buttondown.com/v1"


def buttondown_summary(key):
    h = {"Authorization": f"Token {key}"}
    out = {}
    for typ in ("regular", "unactivated"):
        try:
            out[f"subscribers_{typ}"] = _http_json(f"{BUTTONDOWN}/subscribers?type={typ}&page_size=1", h).get("count")
        except (urllib.error.URLError, OSError, ValueError) as e:
            out.setdefault("errors", []).append(f"subscribers {typ}: {str(e)[:120]}")
    try:
        emails = (_http_json(f"{BUTTONDOWN}/emails?page_size=8&ordering=-publish_date", h).get("results") or [])[:8]
    except (urllib.error.URLError, OSError, ValueError) as e:
        emails = []
        out.setdefault("errors", []).append(f"emails: {str(e)[:120]}")
    rows = []
    for e in emails:
        row = {"subject": e.get("subject"), "publish_date": e.get("publish_date"), "status": e.get("status")}
        try:   # 每封的打开 / 点击：接口字段以 Buttondown 返回为准，只留数字
            a = _http_json(f"{BUTTONDOWN}/emails/{e.get('id')}/analytics", h)
            row["analytics"] = {k: v for k, v in (a or {}).items() if isinstance(v, (int, float))}
        except (urllib.error.URLError, OSError, ValueError):
            row["analytics"] = None
        rows.append(row)
    out["emails"] = rows
    return out


# ─────────────────────────────────────────────────────────
# 告警
# ─────────────────────────────────────────────────────────
def alerts(snap, cfg):
    th = cfg.get("thresholds") or {}
    out = []
    add = lambda key, level, text: out.append({"key": key, "level": level, "text": text})  # noqa: E731
    for p in (snap.get("sources") or {}).get("sources", []):
        if p.get("stale"):
            add(f"stale:{p['group']}:{p['name']}", "warn", f"信息源「{p['name']}」（{p['group']}）已经 {p['stale_days']} 天没有新内容")
    for e in (snap.get("sources") or {}).get("errors_7d", [])[-3:]:
        # info：单次抓取出错（HN 偶发 502 之类）几乎天天有，不发邮件；源真的挂了由上面的「停更」告警兜
        add(f"srcerr:{e['date']}:{e['error'][:40]}", "info", f"{e['date']} 抓取出错：{e['error'][:120]}")
    for r in snap.get("runs") or []:
        rate = (r.get("7d") or {}).get("success_rate")
        if rate is not None and rate < th.get("workflow_success_min_7d", 0.8):
            add(f"rate:{r['workflow']}", "error", f"工作流 {r['name']} 近 7 天成功率 {int(rate * 100)}%")
        if (r.get("last") or {}).get("conclusion") in ("failure", "timed_out"):
            add(f"lastfail:{r['workflow']}:{r['last']['created_at']}", "error", f"工作流 {r['name']} 最近一次失败：{r['last']['url']}")
    gh = snap.get("github") or {}
    if gh.get("repo_size_mb") and gh["repo_size_mb"] > th.get("repo_size_mb", 1500):
        add("repo_size", "warn", f"仓库已经 {gh['repo_size_mb']} MB（超过 {th.get('repo_size_mb', 1500)} MB）")
    if (gh.get("artifacts") or {}).get("mb", 0) > th.get("artifacts_mb", 400):
        add("artifacts", "warn", f"Actions 产物占用 {gh['artifacts']['mb']} MB（私有仓库免费 500 MB）")
    usage = snap.get("usage") or {}
    daily = [d for d in usage.get("daily", []) if d["llm_calls"]]
    if len(daily) >= 5:
        today = daily[-1]
        prev = sorted(d["input"] + d["output"] for d in daily[:-1])
        med = prev[len(prev) // 2]
        if med and (today["input"] + today["output"]) > med * th.get("token_spike_ratio", 3):
            add(f"spike:{today['date']}", "warn", f"{today['date']} 用了 {today['input'] + today['output']} tokens，是平常的 {round((today['input'] + today['output']) / med, 1)} 倍")
    m = usage.get("month") or {}
    if m.get("projected_usd") and m.get("budget_usd") and m["projected_usd"] > m["budget_usd"] * th.get("budget_alert_ratio", 0.8):
        add(f"budget:{m['month']}", "warn", f"按现在的速度本月要花 ${m['projected_usd']}（预算 ${m['budget_usd']}）")
    for q in ((snap.get("quality") or {}).get("daily") or [])[-1:]:
        if q.get("fact_check") and q["fact_check"].get("block"):
            add(f"fcblock:{q['date']}", "warn", f"{q['date']} 事实核对拿掉太多，停在草稿")
    for name in ("github", "runs", "buttondown"):
        err = (snap.get("errors") or {}).get(name)
        if err:
            add(f"collect:{name}", "info", f"{name} 数据没取到：{err[:120]}")
    return out


def history_row(snap):
    u = (snap.get("usage") or {}).get("daily") or [{}]
    t = u[-1] if u else {}
    q = ((snap.get("quality") or {}).get("daily") or [{}])[-1:] or [{}]
    bd = snap.get("buttondown") or {}
    gh = snap.get("github") or {}
    return {"date": snap["date"], "tokens": (t.get("input") or 0) + (t.get("output") or 0), "llm_calls": t.get("llm_calls"),
            "tts_chars": t.get("tts_chars"), "cost_usd": t.get("cost_usd"), "subscribers": bd.get("subscribers_regular"),
            "repo_size_mb": gh.get("repo_size_mb"), "artifacts_mb": (gh.get("artifacts") or {}).get("mb"),
            "items": q[0].get("items"), "alerts": len(snap.get("alerts") or [])}


def collect(today, data_dir=DATA, config_dir=CONFIG, network=True, log=print):
    cfg = load_json(os.path.join(config_dir, "metrics.json"), {}) or {}
    th = cfg.get("thresholds") or {}
    snap = {"date": today, "generated_at": datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds"), "errors": {}}
    snap["usage"] = usage_summary(os.path.join(data_dir, "usage"), today, cfg)
    digests = daily_digests(data_dir, days_back(today, 30))
    snap["sources"] = source_summary(digests, today, configured_sources(config_dir), th.get("source_stale_days", 14))
    snap["quality"] = quality_summary(digests, data_dir, today)
    token, repo = os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN"), os.environ.get("GITHUB_REPOSITORY")
    if network and token and repo:
        since = days_back(today, 30)[0]
        try:
            snap["runs"] = runs_summary(fetch_runs(token, repo, since), today, cfg.get("workflows") or [])
        except (urllib.error.URLError, OSError, ValueError) as e:
            snap["errors"]["runs"] = str(e)[:200]
        try:
            snap["github"] = github_summary(token, repo)
        except (urllib.error.URLError, OSError, ValueError) as e:
            snap["errors"]["github"] = str(e)[:200]
    else:
        snap["errors"]["runs"] = snap["errors"]["github"] = "没有 GITHUB_TOKEN / GITHUB_REPOSITORY（本机跑时正常）"
    key = (os.environ.get("BUTTONDOWN_API_KEY") or "").strip()
    if network and key:
        snap["buttondown"] = buttondown_summary(key)
        if snap["buttondown"].get("errors"):
            snap["errors"]["buttondown"] = "；".join(snap["buttondown"]["errors"])[:200]
    snap["pending"] = ["YouTube 统计（播放 / 点击率，需要重新授权一次）", "Cloudflare（网站访问、邮件转发、域名到期）",
                       "OpenAI 实际花费（需要管理员密钥）", "Vercel 用量", "火山引擎余额", "小红书 / X（手填）"]
    snap["alerts"] = alerts(snap, cfg)
    return snap


def write_out(snap, out_dir):
    os.makedirs(os.path.join(out_dir, "daily"), exist_ok=True)
    for p in (os.path.join(out_dir, "latest.json"), os.path.join(out_dir, "daily", f"{snap['date']}.json")):
        with open(p, "w", encoding="utf-8") as f:
            json.dump(snap, f, ensure_ascii=False, indent=1)
    hp = os.path.join(out_dir, "history.json")
    hist = [h for h in (load_json(hp, []) or []) if isinstance(h, dict) and h.get("date") != snap["date"]]
    hist.append(history_row(snap))
    hist.sort(key=lambda h: h["date"])
    with open(hp, "w", encoding="utf-8") as f:
        json.dump(hist[-HISTORY_DAYS:], f, ensure_ascii=False, indent=0)


def new_alerts(snap, prev):
    old = {a.get("key") for a in ((prev or {}).get("alerts") or [])}
    return [a for a in snap.get("alerts") or [] if a["key"] not in old and a["level"] != "info"]


def send_alert_email(snap, fresh):
    api_key, from_email = os.environ.get("RESEND_API_KEY"), os.environ.get("FROM_EMAIL")
    to = (os.environ.get("AUTHOR_EMAIL") or "").strip() or (os.environ.get("TO_EMAIL") or "").split(",")[0].strip()
    if not (api_key and from_email and to and fresh):
        return False
    import html
    items = "".join(f"<li>{html.escape(a['text'])}</li>" for a in fresh)
    body = (f"<p>监控面板 {html.escape(snap['date'])} 有 {len(fresh)} 条新告警：</p><ul>{items}</ul>"
            f"<p style='color:#6f675c;font-size:12px'>完整数据在本地编辑台的「数据」页（/metrics）。同一条告警只在第一次出现时发邮件。</p>")
    try:
        import resend
        resend.api_key = api_key
        resend.Emails.send({"from": from_email, "to": [to], "subject": f"[监控告警] {snap['date']} · {len(fresh)} 条", "html": body})
        usage_log.email("resend", to=1, label="metrics_alert")
        return True
    except Exception as e:  # noqa: BLE001
        print(f"告警邮件没发出去：{e}", file=sys.stderr)
        return False


def main(argv=None):
    ap = argparse.ArgumentParser(description="监控数据采集")
    ap.add_argument("--out", required=True, help="输出目录（metrics 分支的 metrics/）")
    ap.add_argument("--date", default=None, help="按哪天汇总（默认今天，Europe/Amsterdam）")
    ap.add_argument("--no-network", action="store_true", help="不查 GitHub / Buttondown")
    ap.add_argument("--email", action="store_true", help="有新告警时发邮件")
    args = ap.parse_args(argv)
    from zoneinfo import ZoneInfo
    today = args.date or datetime.datetime.now(ZoneInfo(os.environ.get("DAILY_AI_TZ") or "Europe/Amsterdam")).date().isoformat()
    prev = load_json(os.path.join(args.out, "latest.json"))
    snap = collect(today, network=not args.no_network)
    write_out(snap, args.out)
    fresh = new_alerts(snap, prev)
    print(f"✓ 监控数据 {today}：告警 {len(snap['alerts'])} 条（新 {len(fresh)} 条）→ {args.out}")
    for a in snap["alerts"]:
        print(f"  [{a['level']}] {a['text']}")
    if args.email and fresh:
        send_alert_email(snap, fresh)
    return 0


if __name__ == "__main__":
    sys.exit(main())
