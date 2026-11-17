#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
财经视频 · 第一步：取真实数据（每份数据都带来源和日期；取不到就写「未取得」，绝不补数）
══════════════════════════════════════════════════════════════════════════
产物是一个个「数据信封」JSON，放在这期工程目录的 data/ 下，分镜表里的图表只允许引用这里的数：

  {"id": "nvda_price", "kind": "series" | "race" | "facts",
   "points": [{"t": "2026-11-13", "v": 153.08}, ...]            # series
   "frames": [{"t": "2023-01", "values": {"NVDA": 100, ...}}]    # race
   "source": {"name": "Yahoo Finance · NVDA 复权收盘价", "url": "...", "asOf": "2026-11-13", "status": "ok"},
   "verification": "api" | "primary-page" | "search-excerpt",     # 核验级别：接口直取 / 打开过原始页面 / 只看到搜索摘要
   "fetched_at": "2026-11-17T18:55:00Z"}

取数失败（网络不通、接口变了、这个指标没有）→ 照样写文件，source.status = "未取得"、points / frames 为空，
并把原因记在 reason 里。图表积木遇到「未取得」会在画面上如实标出来，scripts/fin_video.py lint 会把它列成警告。

数据源：
  prices   Yahoo Finance 行情（复权收盘价，免密钥）。一律取日线；--interval 1wk / 1mo 是自己按周 / 按月取最后一个交易日的收盘价，
           日期是那一天的真实日期（Yahoo 自带的周线日期标周一、数值却是周五收盘，会错位）
  race     多只股票同一起点归一化（起点 = base；取日线后按月取最后一个收盘价），给「动态赛跑图」用
  fred     FRED 宏观序列（fredgraph.csv，免密钥）
  sec      SEC EDGAR companyfacts（XBRL 财报指标，免密钥；按 SEC 要求请求头要带联系方式，用环境变量 SEC_USER_AGENT 提供）

用法：
  python scripts/fin_data.py prices NVDA --start 2022-11-01 --interval 1wk --out data/finvideo/<slug>/data/nvda_price.json
  python scripts/fin_data.py race NVDA MSFT AAPL --start 2023-01-01 --base 100 --out .../race.json     # 按月、起点归一
  python scripts/fin_data.py fred DGS10 --start 2020-01-01 --out .../us10y.json
  python scripts/fin_data.py sec 0001045810 Revenues --out .../nvda_revenue.json
  --end 默认是昨天（今天可能还没收盘，盘中价不算收盘价）；不给 --out 就打印到标准输出。
"""

import os
import sys
import csv
import io
import json
import time
import argparse
import datetime
import urllib.error
import urllib.parse
import urllib.request

UA = "Mozilla/5.0 (X11; Linux x86_64) finvideo/0.1"
MISSING = "未取得"


def now_iso():
    return datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def http_get(url, headers=None, timeout=30, tries=3):
    """取文本；失败抛异常（调用方转成「未取得」）。"""
    last = None
    for i in range(tries):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": UA, **(headers or {})})
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return r.read().decode("utf-8", "replace")
        except (urllib.error.URLError, TimeoutError, OSError) as e:
            last = e
            time.sleep(1.5 * (i + 1))
    raise RuntimeError(f"{type(last).__name__}: {last}")


def envelope(id_, kind, name, url, verification="api", **body):
    return {"id": id_, "kind": kind, **body,
            "source": {"name": name, "url": url, "asOf": body.get("as_of") or "", "status": "ok"},
            "verification": verification, "fetched_at": now_iso()}


def missing(id_, kind, name, url, reason):
    empty = {"points": []} if kind == "series" else {"frames": []} if kind == "race" else {"facts": []}
    return {"id": id_, "kind": kind, **empty, "reason": str(reason)[:300],
            "source": {"name": name, "url": url, "asOf": "", "status": MISSING},
            "verification": "none", "fetched_at": now_iso()}


def _finish(env):
    """as_of 从信封体挪进 source.asOf（信封体里不重复留一份）。"""
    if "as_of" in env:
        env["source"]["asOf"] = env.pop("as_of")
    return env


# ─────────────────────────────────────────────────────────
# Yahoo Finance
# ─────────────────────────────────────────────────────────
def _ts(date_str):
    d = datetime.datetime.strptime(date_str, "%Y-%m-%d").replace(tzinfo=datetime.timezone.utc)
    return int(d.timestamp())


def yahoo_url(symbol, start, end, interval):
    q = urllib.parse.urlencode({"period1": _ts(start), "period2": _ts(end) + 86400, "interval": interval, "events": "div,split"})
    return f"https://query1.finance.yahoo.com/v8/finance/chart/{urllib.parse.quote(symbol)}?{q}"


def parse_yahoo(text):
    """Yahoo chart JSON → [(date, 复权收盘价)]；空值（停牌 / 当天未收盘）丢掉。"""
    res = (json.loads(text).get("chart") or {}).get("result") or []
    if not res:
        raise ValueError("Yahoo 没有返回 result")
    r = res[0]
    ts = r.get("timestamp") or []
    ind = r.get("indicators") or {}
    adj = ((ind.get("adjclose") or [{}])[0].get("adjclose")) or ((ind.get("quote") or [{}])[0].get("close")) or []
    by_date = {}
    for t, v in zip(ts, adj):
        if v is None:
            continue
        by_date[datetime.datetime.fromtimestamp(t, datetime.timezone.utc).strftime("%Y-%m-%d")] = float(v)   # 同一天重复的行留最后一条
    out = sorted(by_date.items())
    if not out:
        raise ValueError("Yahoo 返回了空序列")
    return out


def resample_last(rows, interval):
    """日线 → 周线 / 月线：每周（ISO 周）/ 每月取最后一个交易日的收盘价，日期就是那一天。

    不直接用 Yahoo 的 1wk / 1mo：它给的日期是周一 / 月初，数值却是周五 / 月末的收盘价（日期错位最多四天 / 一个月），
    而且对还没走完的当周 / 当月取值不稳定。事件标注要对准真实日期，所以自己重采样。"""
    if interval == "1d":
        return list(rows)
    last = {}
    for t, v in rows:
        d = datetime.date.fromisoformat(t)
        key = d.isocalendar()[:2] if interval == "1wk" else (d.year, d.month)
        last[key] = (t, v)                                   # rows 已按日期升序，后面的覆盖前面的
    return [last[k] for k in sorted(last)]


def fetch_prices(symbol, start, end, interval, fetch=http_get):
    url = yahoo_url(symbol, start, end, "1d")
    name = f"Yahoo Finance · {symbol} 复权收盘价"
    try:
        rows = resample_last(parse_yahoo(fetch(url)), interval)
    except Exception as e:                                   # noqa: BLE001  任何失败都如实记成未取得
        return missing(symbol.lower() + "_price", "series", name, url, e)
    return _finish(envelope(symbol.lower() + "_price", "series", name, url, symbol=symbol, interval=interval, unit="USD",
                            points=[{"t": t, "v": round(v, 4)} for t, v in rows], as_of=rows[-1][0]))


def build_race(series, base=100.0):
    """{symbol: [(date, v)]} → 赛跑图帧：每个时间点各家相对自己起点的归一化值。只保留所有标的都有数的时间点。"""
    months = None
    by = {}
    for sym, rows in series.items():
        m = {}
        for t, v in rows:
            m[t[:7]] = v                                     # 同一个月取最后一个值
        by[sym] = m
        months = set(m) if months is None else months & set(m)
    order = sorted(months or [])
    if len(order) < 2:
        raise ValueError("各标的没有足够的共同时间点")
    first = order[0]
    return [{"t": t, "values": {s: round(by[s][t] / by[s][first] * base, 2) for s in series}} for t in order]


def fetch_race(symbols, start, end, base, fetch=http_get):
    """取日线、自己按月取最后一个收盘价：Yahoo 的月线对「还没走完的当月」取值不稳定（实测会停在上周五）。"""
    interval = "1d"
    name = f"Yahoo Finance · 复权收盘价（{start[:7]} = {base:g}）"
    url = "https://finance.yahoo.com/"
    series, failed = {}, []
    as_of = ""
    for s in symbols:
        try:
            rows = parse_yahoo(fetch(yahoo_url(s, start, end, interval)))
            series[s] = rows
            as_of = max(as_of, rows[-1][0])
        except Exception as e:                               # noqa: BLE001
            failed.append(f"{s}: {e}")
    if failed:
        # 少一家就不是完整的比较了：整份标成未取得，由编导决定去掉这一家重取，而不是悄悄少画一条
        return missing("race", "race", name, url, "；".join(failed))
    try:
        frames = build_race(series, base)
    except Exception as e:                                   # noqa: BLE001
        return missing("race", "race", name, url, e)
    return _finish(envelope("race", "race", name, url, symbols=symbols, base=base, frames=frames, as_of=as_of))


# ─────────────────────────────────────────────────────────
# FRED / SEC
# ─────────────────────────────────────────────────────────
def parse_fred_csv(text):
    rows = []
    for r in csv.reader(io.StringIO(text)):
        if len(r) < 2 or not r[0][:4].isdigit():
            continue
        try:
            rows.append((r[0], float(r[1])))
        except ValueError:                                   # FRED 用 "." 表示当天无数据
            continue
    if not rows:
        raise ValueError("FRED 返回了空序列")
    return rows


def fetch_fred(series_id, start, fetch=http_get):
    url = f"https://fred.stlouisfed.org/graph/fredgraph.csv?id={urllib.parse.quote(series_id)}&cosd={start}"
    name = f"FRED · {series_id}"
    try:
        rows = parse_fred_csv(fetch(url))
    except Exception as e:                                   # noqa: BLE001
        return missing(series_id.lower(), "series", name, url, e)
    return _finish(envelope(series_id.lower(), "series", name, f"https://fred.stlouisfed.org/series/{series_id}",
                            points=[{"t": t, "v": v} for t, v in rows], as_of=rows[-1][0]))


def parse_sec_concept(text, concept, form_prefix="10-"):
    """companyfacts JSON → 某个 us-gaap 指标的单季 / 年度值 [(期末日, 值, 表单, 财期)]，同一期末日取最新申报。"""
    facts = (json.loads(text).get("facts") or {}).get("us-gaap") or {}
    node = facts.get(concept)
    if not node:
        raise KeyError(f"us-gaap:{concept} 不在这家公司的 XBRL 里")
    units = node.get("units") or {}
    rows = units.get("USD") or next(iter(units.values()), [])
    best = {}
    for r in rows:
        if not str(r.get("form", "")).startswith(form_prefix) or not r.get("end"):
            continue
        key = (r.get("start") or "", r["end"])
        if key not in best or r.get("filed", "") > best[key].get("filed", ""):
            best[key] = r
    out = sorted(({"t": r["end"], "start": r.get("start"), "v": r["val"], "form": r.get("form"), "fp": r.get("fp"), "fy": r.get("fy")}
                  for r in best.values()), key=lambda x: (x["t"], x["start"] or ""))
    if not out:
        raise ValueError(f"us-gaap:{concept} 没有 {form_prefix}* 申报值")
    return out


def fetch_sec(cik, concept, fetch=http_get):
    cik10 = str(cik).lstrip("CIK").zfill(10)
    url = f"https://data.sec.gov/api/xbrl/companyfacts/CIK{cik10}.json"
    name = f"SEC EDGAR · CIK{cik10} · {concept}"
    ua = os.environ.get("SEC_USER_AGENT")
    if not ua:
        return missing(concept.lower(), "series", name, url, "没设 SEC_USER_AGENT（SEC 要求请求头带联系方式，如「公司名 邮箱」）")
    try:
        rows = parse_sec_concept(fetch(url, headers={"User-Agent": ua}), concept)
    except Exception as e:                                   # noqa: BLE001
        return missing(concept.lower(), "series", name, url, e)
    return _finish(envelope(concept.lower(), "series", name, url, unit="USD", points=rows, as_of=rows[-1]["t"]))


# ─────────────────────────────────────────────────────────
def write(env, out):
    text = json.dumps(env, ensure_ascii=False, indent=1)
    if out:
        os.makedirs(os.path.dirname(os.path.abspath(out)), exist_ok=True)
        with open(out, "w", encoding="utf-8") as f:
            f.write(text + "\n")
    else:
        print(text)
    st = env["source"]["status"]
    n = len(env.get("points") or env.get("frames") or env.get("facts") or [])
    print(f"[fin_data] {env['id']}: {st}"
          + (f" · {n} 条 · 截至 {env['source']['asOf']}" if st == "ok" else f" · {env.get('reason', '')}"), file=sys.stderr)
    return 0


def main(argv=None):
    # 默认取到昨天：今天的行情可能还没收盘，盘中价不是「收盘价」，不进图表
    today = (datetime.date.today() - datetime.timedelta(days=1)).strftime("%Y-%m-%d")
    ap = argparse.ArgumentParser(description="财经视频取数（带来源和日期；取不到写「未取得」）")
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("prices"); p.add_argument("symbol")
    p.add_argument("--start", required=True); p.add_argument("--end", default=today)
    p.add_argument("--interval", default="1wk", choices=["1d", "1wk", "1mo"]); p.add_argument("--out")
    p = sub.add_parser("race"); p.add_argument("symbols", nargs="+")
    p.add_argument("--start", required=True); p.add_argument("--end", default=today)
    p.add_argument("--base", type=float, default=100.0); p.add_argument("--out")
    p = sub.add_parser("fred"); p.add_argument("series"); p.add_argument("--start", default="2000-01-01"); p.add_argument("--out")
    p = sub.add_parser("sec"); p.add_argument("cik"); p.add_argument("concept"); p.add_argument("--out")
    a = ap.parse_args(argv)
    if a.cmd == "prices":
        env = fetch_prices(a.symbol, a.start, a.end, a.interval)
    elif a.cmd == "race":
        env = fetch_race(a.symbols, a.start, a.end, a.base)
    elif a.cmd == "fred":
        env = fetch_fred(a.series, a.start)
    else:
        env = fetch_sec(a.cik, a.concept)
    return write(env, a.out)


if __name__ == "__main__":
    sys.exit(main())
