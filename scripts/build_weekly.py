#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
周刊：把一周的日报合成一期
══════════════════════════════════════════════════════════════════════════
日报回答「今天发生了什么」，周刊回答「这一周真正变了什么、哪几件值得回头读、下周看什么」。
每周日晚（荷兰时间）自动生成一份**草稿**，作者审过之后在「周刊」工作流里发布，才进归档、发邮件。

命名约定（刻意与日报分开，免得被日报的各种按文件名取「最新一期」的逻辑误选）：
  数据     data/weekly/<ISO 周>.json          如 data/weekly/2026-W40.json（周一到周日）
  页面     site/digests/digest_<周日日期>_weekly.html   与日报同目录，进同一个归档、RSS、订阅页；
           归档里和日报并列，日期旁标「周报」。周日那天的日报是 digest_<日期>.html，两者互不冲突。
  JSON 与日报同构（headline / tldr / themes / keywords / watchlist），所以建站、邮件、发给订阅者全部复用，
  外加几个周刊自己的键：week、week_label、edition="weekly"、issues（这一周用了哪几期）、pipeline。

怎么合成：
  1. 取这一周**已发布**的日报（草稿不算；旧期次没有 status 的算已发布），少于 3 期不出刊；
  2. 一次模型调用（prompts/weekly-roundup.md）：挑 3~4 条跨天线索、5 条最值得回头读的、下周看什么、速读与关键词；
  3. 代码把关：条目 id 必须来自输入，条目正文与链接由脚本按 id 注入（模型改不了、编不出链接）；
     数字在被引用的条目里找不到的，列进 pipeline.check_numbers 给作者核对；解释流程的句子整句删除；
  4. 作者本周批准过的「我的判断」原文照录、逐条列出，**不改写、不让模型代笔**。

用法：
  python scripts/build_weekly.py                       # 默认周（周日 = 本周；其他天 = 上一个完整周）
  python scripts/build_weekly.py --week 2026-W40       # 指定周
  python scripts/build_weekly.py --dry-run             # 只看这一周有哪几期、几条，不调模型
  python scripts/build_weekly.py --force               # 这一周已有草稿时重新生成（已发布的保持已发布）
  环境变量：OPENAI_API_KEY / OPENAI_MODEL、SITE_BASE_URL（把判断链接写成绝对地址）、DAILY_AI_TZ
"""

import os
import re
import sys
import json
import argparse
import datetime
import glob

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
PROMPTS = os.path.join(ROOT, "prompts")
sys.path.insert(0, HERE)
import brand as B  # noqa: E402
from digest_take import approved_take  # noqa: E402
from issue_status import STATUS_DRAFT, STATUS_PUBLISHED, status_of, is_draft  # noqa: E402
import pipeline_v2 as P  # noqa: E402  复用：extract_json / strip_process / ground_numbers / GUARD / _seal / similarity
from set_take import TakeError, write_digest, _append  # noqa: E402

WEEK_RE = re.compile(r"^(\d{4})-W(\d{2})$")
MIN_ISSUES = 3
MAX_ITEM_CHARS = 260          # 喂给模型的每条摘要长度
MAX_THREADS = 4


# ─────────────────────────────────────────────────────────
# 周
# ─────────────────────────────────────────────────────────
def parse_week(s):
    """'2026-W40' → (周一, 周日)；非法抛 TakeError。"""
    m = WEEK_RE.match((s or "").strip())
    if not m:
        raise TakeError("week 格式应为 YYYY-Www（例如 2026-W40）。")
    try:
        start = datetime.date.fromisocalendar(int(m.group(1)), int(m.group(2)), 1)
    except ValueError:
        raise TakeError("week 不是一个真实存在的 ISO 周。") from None
    return start, start + datetime.timedelta(days=6)


def week_key(d):
    y, w, _ = d.isocalendar()
    return f"{y}-W{w:02d}"


def default_week(today):
    """周日 = 刚过完的这一周（日报 17:00 已出，周刊在它之后）；其他天 = 上一个完整周。"""
    return week_key(today if today.isoweekday() == 7 else today - datetime.timedelta(days=today.isoweekday()))


def week_label(start, end):
    return f"{start.month}月{start.day}日–{end.month}月{end.day}日"


def weekly_path(data_dir, week):
    return os.path.join(data_dir, "weekly", f"{week}.json")


# ─────────────────────────────────────────────────────────
# 取材
# ─────────────────────────────────────────────────────────
def _plain(s):
    return " ".join(re.sub(r"<[^>]+>", "", str(s or "")).split())


def collect(data_dir, start, end):
    """这一周已发布的日报 → (issues, items, takes)。items 去重（同链接只留最早一条），带稳定的 id w1..wN。"""
    issues, items, takes, seen = [], [], [], set()
    for f in sorted(glob.glob(os.path.join(data_dir, "digest_*.json"))):
        m = re.search(r"digest_(\d{4}-\d{2}-\d{2})\.json$", f)
        if not m or not (start.isoformat() <= m.group(1) <= end.isoformat()):
            continue
        try:
            with open(f, encoding="utf-8") as fh:
                d = json.load(fh)
        except (OSError, ValueError):
            continue
        if not isinstance(d, dict) or is_draft(d):
            continue
        date = m.group(1)
        issues.append({"date": date, "headline": _plain(d.get("headline"))})
        themes = d.get("themes") if isinstance(d.get("themes"), list) else []      # 形态不对的日报（themes 不是列表等）按没有条目处理
        for t in themes:
            if not isinstance(t, dict):
                continue
            for it in t.get("items") if isinstance(t.get("items"), list) else []:
                if not isinstance(it, dict):
                    continue
                url = (it.get("url") or "").strip()
                if not url or url in seen or not (it.get("title") or "").strip():
                    continue
                seen.add(url)
                items.append({"id": f"w{len(items) + 1}", "date": date, "theme": _plain(t.get("title")), "title": _plain(it.get("title")),
                              "summary": _plain(it.get("summary")), "source": it.get("source", ""), "url": url, "tag": it.get("tag", "")})
        zh = approved_take(d, "zh")
        if zh:
            takes.append({"date": date, "zh": zh})
    return issues, items, takes


def previous_weeklies(data_dir, week, n=4):
    out = []
    for f in sorted(glob.glob(os.path.join(data_dir, "weekly", "*.json"))):
        wk = os.path.basename(f)[:-5]
        if WEEK_RE.match(wk) and wk < week:
            try:
                with open(f, encoding="utf-8") as fh:
                    out.append(f"- [{wk}] {_plain(json.load(fh).get('headline'))}")
            except (OSError, ValueError):
                pass
    return out[-n:]


# ─────────────────────────────────────────────────────────
# 模型
# ─────────────────────────────────────────────────────────
def weekly_prompt(week, issues, items, prev):
    lines = [f"[{it['id']}] {it['date']} · {it['source']} · {it['theme']} · {it['title']}\n    {it['summary'][:MAX_ITEM_CHARS]}" for it in items]
    heads = "\n".join(f"- {i['date']}：{i['headline']}" for i in issues)
    with open(os.path.join(PROMPTS, "weekly-roundup.md"), encoding="utf-8") as f:
        rules = f.read()
    return (f"{rules}\n\n{P.GUARD}========\n本周：{week}\n**只输出规则里的那个 JSON 对象**，不要任何多余文字或 markdown 围栏。\n\n"
            f"<每日主线>\n{P._seal(heads)}\n</每日主线>\n\n<近几周标题>\n{P._seal(chr(10).join(prev) or '（无）')}\n</近几周标题>\n\n"
            f"<条目>\n{P._seal(chr(10).join(lines))}\n</条目>\n")


def parse_weekly(obj, items):
    """校验模型输出，返回 (threads, top, headline, subhead, tldr, watchlist, keywords, notes)。"""
    if not isinstance(obj, dict):
        raise ValueError("周刊输出不是 JSON 对象")
    by_id = {it["id"]: it for it in items}
    notes, used, threads = [], set(), []
    for t in obj.get("threads") or []:
        if not isinstance(t, dict):
            continue
        ids = [i for i in (t.get("item_ids") or []) if isinstance(i, str) and i in by_id and i not in used]
        bad = [i for i in (t.get("item_ids") or []) if not (isinstance(i, str) and i in by_id)]
        if bad:
            notes.append(f"线索「{P._clean(t.get('title'))[:12]}」引用了不存在的条目 {bad}，已忽略")
        body, _ = P.strip_process(str(t.get("body") or "").strip())
        if len(ids) < 2 or not P._clean(t.get("title")) or len(body) < 40:
            notes.append(f"线索「{P._clean(t.get('title'))[:12]}」有效条目不足 2 条或正文过短，丢弃")
            continue
        used.update(ids)
        threads.append({"emoji": P._clean(t.get("emoji"))[:4] or "🧵", "title": P._clean(t.get("title")), "body": body, "ids": ids})
    if len(threads) < 2:
        raise ValueError(f"有效线索只有 {len(threads)} 条（<2），不足以成刊")
    top, seen = [], set()
    for x in obj.get("top") or []:
        iid = x.get("item_id") if isinstance(x, dict) else None
        why, _ = P.strip_process(str((x or {}).get("why") or "").strip()) if isinstance(x, dict) else ("", 0)
        if iid in by_id and iid not in seen and why:
            seen.add(iid)
            top.append({"id": iid, "why": why})
    headline = P._clean(obj.get("headline"))
    tldr, _ = P.strip_process(str(obj.get("tldr") or "").strip())
    if not headline or not tldr:
        raise ValueError("周刊输出缺 headline 或 tldr")
    kws = [{"term": P._clean(k.get("term")), "desc": P._clean(k.get("desc"))} for k in (obj.get("keywords") or [])
           if isinstance(k, dict) and P._clean(k.get("term"))][:3]
    wl = [P._clean(w) for w in (obj.get("watchlist") or []) if P._clean(w)][:3]
    return threads[:MAX_THREADS], top[:5], headline, P._clean(obj.get("subhead")), tldr, wl, kws, notes


def assemble(week, start, end, issues, items, takes, parsed, site_base=""):
    """把模型的输出与脚本持有的条目拼成与日报同构的 digest。条目正文、链接一律来自原日报。"""
    threads, top, headline, subhead, tldr, wl, kws, notes = parsed
    by_id = {it["id"]: it for it in items}
    pub = lambda it: {"title": it["title"], "summary": it["summary"], "source": it["source"], "url": it["url"], "tag": it["tag"]}  # noqa: E731
    themes = [{"emoji": t["emoji"], "title": t["title"], "lead": "", "items": [pub(by_id[i]) for i in t["ids"]],
               "analysis": "🔍 本周观察：" + t["body"]} for t in threads]
    if top:
        themes.append({"emoji": "🏆", "title": "本周最值得回头读", "lead": "", "analysis": "",
                       "items": [{"title": by_id[x["id"]]["title"], "summary": x["why"], "source": by_id[x["id"]]["source"],
                                  "url": by_id[x["id"]]["url"], "tag": by_id[x["id"]]["date"][5:].replace("-", "/")} for x in top]})
    if takes:
        base = site_base.rstrip("/")
        themes.append({"emoji": "💬", "title": "这一周的判断", "lead": "作者本周署名的判断，原文照录。", "analysis": "",
                       "items": [{"title": f"{t['date'][5:].replace('-', '/')} · 我的判断", "summary": t["zh"], "source": "我的判断",
                                  "url": f"{base}/digests/digest_{t['date']}.html" if base else "", "tag": "判断"} for t in takes]})
    # 数字核对：线索正文的数字要能在它引用的条目里找到；速读的数字要能在整周条目里找到
    check = []
    for t in threads:
        _, _, miss = P.ground_numbers(t["body"], "", " ".join(by_id[i]["title"] + " " + by_id[i]["summary"] for i in t["ids"]))
        if miss:
            check.append({"title": t["title"], "numbers": sorted(miss)})
    _, _, miss = P.ground_numbers(tldr, "", " ".join(it["title"] + " " + it["summary"] for it in items))
    if miss:
        check.append({"title": "速读", "numbers": sorted(miss)})
    return {
        "week": week, "week_label": week_label(start, end), "date": end.isoformat(), "edition": "weekly", "status": STATUS_DRAFT,
        "headline": headline, "subhead": subhead, "tldr": tldr,
        "sources_note": f"{B.PRODUCT_ZH} · {len(issues)} 期（{week_label(start, end)}）",
        "themes": themes, "keywords": kws, "watchlist": wl, "podcast": {"script": "", "audio": "", "duration_hms": ""},
        "issues": [i["date"] for i in issues],
        "pipeline": {"version": "weekly-v1", "issues": len(issues), "items_in": len(items), "threads": len(threads), "top": len(top),
                     "takes": len(takes), "check_numbers": check, "notes": notes},
    }


def generate(week, data_dir, llm, site_base="", min_issues=MIN_ISSUES):
    start, end = parse_week(week)
    issues, items, takes = collect(data_dir, start, end)
    if len(issues) < min_issues:
        raise TakeError(f"{week}（{week_label(start, end)}）只有 {len(issues)} 期已发布的日报，少于 {min_issues} 期，不出周刊。")
    if len(items) < 8:
        raise TakeError(f"这一周去重后只有 {len(items)} 条，不够合成周刊。")
    parsed = parse_weekly(P.extract_json(llm(weekly_prompt(week, issues, items, previous_weeklies(data_dir, week)), 9000, label="weekly")), items)
    return assemble(week, start, end, issues, items, takes, parsed, site_base)


def main(argv=None, llm=None, today=None):
    ap = argparse.ArgumentParser(description="把一周的日报合成一期周刊（草稿）")
    ap.add_argument("--week", default=os.environ.get("WEEKLY_WEEK", ""), help="YYYY-Www；留空 = 默认周")
    ap.add_argument("--force", action="store_true", help="这一周已有周刊时重新生成（已发布的保持已发布）")
    ap.add_argument("--dry-run", action="store_true", help="只看这一周有哪几期、几条，不调模型")
    ap.add_argument("--min-issues", type=int, default=MIN_ISSUES)
    ap.add_argument("--data-dir", default=os.environ.get("DAILY_AI_DATA_DIR") or os.path.join(ROOT, "data"))
    args = ap.parse_args(argv)
    try:
        tz = None
        try:
            from zoneinfo import ZoneInfo
            tz = ZoneInfo(os.environ.get("DAILY_AI_TZ") or "Europe/Amsterdam")
        except Exception:
            pass
        today = today or datetime.datetime.now(tz).date()
        week = (args.week or "").strip() or default_week(today)
        start, end = parse_week(week)
        path = weekly_path(args.data_dir, week)
        old = None
        if os.path.exists(path):
            with open(path, encoding="utf-8") as f:
                old = json.load(f)
            if not args.force and not args.dry_run:
                print(f"{week} 的周刊已经存在（{status_of(old)}），跳过。要重新生成加 --force。")
                _append("GITHUB_OUTPUT", f"week={week}\nskipped=true\npath={os.path.relpath(path)}\n")
                return 0
        issues, items, takes = collect(args.data_dir, start, end)
        print(f"{week}（{week_label(start, end)}）：已发布日报 {len(issues)} 期 · 条目 {len(items)} 条 · 本周批准的判断 {len(takes)} 条")
        for i in issues:
            print(f"  {i['date']}  {i['headline'][:50]}")
        if args.dry_run:
            return 0
        if llm is None:
            if not os.environ.get("OPENAI_API_KEY"):
                raise TakeError("没有 OPENAI_API_KEY。")
            import generate_brief
            llm = generate_brief.call_openai
        weekly = generate(week, args.data_dir, llm, (os.environ.get("SITE_BASE_URL") or "").strip(), args.min_issues)
        if old and status_of(old) == STATUS_PUBLISHED and "status" in old:       # 强制重生成不把已发布的退回草稿
            weekly["status"], weekly["published_at"] = STATUS_PUBLISHED, old.get("published_at", "")
        os.makedirs(os.path.dirname(path), exist_ok=True)
        write_digest(path, weekly, trailing_newline=False)
        p = weekly["pipeline"]
        print(f"✓ 周刊已生成：{os.path.relpath(path)} · {p['threads']} 条线索 · {p['top']} 条回头读 · {p['takes']} 条判断 · 状态 {weekly['status']}")
        for c in p["check_numbers"]:
            print(f"  ⚠️ 待核对数字：「{c['title'][:20]}」→ {', '.join(c['numbers'])}", file=sys.stderr)
        for n in p["notes"]:
            print(f"  · {n}", file=sys.stderr)
        _append("GITHUB_OUTPUT", f"week={week}\nskipped=false\npath={os.path.relpath(path)}\n")
        _append("GITHUB_STEP_SUMMARY", f"## 周刊草稿 · {week}（{weekly['week_label']}）\n\n**{weekly['headline']}**\n\n> {_plain(weekly['tldr'])}\n\n"
                + (f"- ⚠️ 请核对数字：{'；'.join(c['title'] + ' → ' + '、'.join(c['numbers']) for c in p['check_numbers'])}\n" if p["check_numbers"] else "")
                + f"\n状态：📝 草稿（不在归档，未发邮件）。看过之后在 Actions →「周刊」里选「发布」。\n")
        return 0
    except TakeError as e:
        print(f"错误：{e}", file=sys.stderr)
        _append("GITHUB_STEP_SUMMARY", f"## 周刊 · 未生成\n\n❌ {e}\n")
        _append("GITHUB_OUTPUT", "skipped=true\n")
        return 1
    except ValueError as e:                     # 模型输出不合格：不写文件，下次重来
        print(f"错误：{e}", file=sys.stderr)
        _append("GITHUB_STEP_SUMMARY", f"## 周刊 · 未生成\n\n❌ 模型输出不合格：{e}\n")
        return 1


if __name__ == "__main__":
    sys.exit(main())
