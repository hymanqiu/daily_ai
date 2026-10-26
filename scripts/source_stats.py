# -*- coding: utf-8 -*-
"""
信息源统计：每期每个源来了多少条、多少字、最后被日报用了几条（写进 digest["source_stats"]，监控面板读）
══════════════════════════════════════════════════════════════════════════
不改三路抓取的代码，直接解析喂给模型的素材文本（generate_brief 拼出来的格式）：
  源 1  「## 名字 (简介)」下的「- 推文」/「### PODCAST: 名字 — 标题」/「### BLOG: 名字 — 标题」
  源 2  「## NEWSLETTER: 名字」下的「### 标题」
  源 3  「## YOUTUBE 频道: 名字」下的「### VIDEO: 标题」
  抓取失败的那一行（「[source2 部分源失败(忽略): …]」）记进 errors。

「被用上」= 日报条目的链接（url + extra_urls）出现在这个源的那一节里。v1 / v2 都能算。
只记今天有内容的源；配置里有、今天没内容的源由 collect_metrics.py 对照 config/sources.json 算「几天没更新」。
"""

import re

URL_RE = re.compile(r"https?://[A-Za-z0-9\-._~:/?#@!$&*+,;=%]+")
ERR_RE = re.compile(r"^\[(source\d)[^\n]*?(失败|failed)[^\n]*$", re.M)


def _sections(src, group_of):
    """按「## 」切节；group_of(标题行) → (group, name) 或 None（不算源的节）。"""
    out = []
    cur = None
    for line in (src or "").split("\n"):
        if line.startswith("## "):
            g = group_of(line[3:].strip())
            cur = {"group": g[0], "name": g[1], "lines": []} if g else None
            if cur:
                out.append(cur)
            continue
        if cur is not None:
            cur["lines"].append(line)
    return out


def _src1(src):
    rows = []
    for sec in _sections(src, lambda h: ("X", h.split(" (", 1)[0].strip() or h)):      # 简介里可能还有括号，只取第一个「 (」之前
        lines = sec["lines"]
        cut = next((i for i, l in enumerate(lines) if l.startswith("### ")), len(lines))   # 后面的播客 / 博客不算这个账号的
        tweets = [l for l in lines[:cut] if l.startswith("- ")]
        if tweets:
            rows.append(_row("X", sec["name"], len(tweets), "\n".join(lines[:cut])))
    # 播客 / 博客是「### PODCAST: 名字 — 标题」，不在 ## 节里
    for kind, group in (("PODCAST", "播客"), ("BLOG", "博客")):
        for m in re.finditer(rf"^### {kind}: (.+?) — .*?(?=^### |^## |\Z)", src or "", re.M | re.S):
            rows.append(_row(group, m.group(1).strip(), 1, m.group(0)))
    return rows


def _src_named(src, prefix, group, entry_prefix):
    rows = []
    for sec in _sections(src, lambda h: (group, re.sub(r"（.*）$", "", h[len(prefix):]).strip()) if h.startswith(prefix) else None):
        n = sum(1 for l in sec["lines"] if l.startswith(entry_prefix))
        if n:
            rows.append(_row(group, sec["name"], n, "\n".join(sec["lines"])))
    return rows


def _real_errors(line):
    """「近 30h 内无更新」是周更源的常态，不算出错：列表里只剩无更新的整行丢掉，混着的只留真错误。"""
    entries = re.findall(r"'([^']*)'", line)
    if not entries:
        return line[:300]
    bad = [e for e in entries if "无更新" not in e]
    if not bad:
        return ""
    return (line.split(":", 1)[0] + ": " + "；".join(bad)).lstrip("[")[:300]


def _row(group, name, entries, text):
    return {"group": group, "name": name, "entries": entries, "chars": len(text),
            "_urls": {u.rstrip(".,;:!?)") for u in URL_RE.findall(text)}}


def _item_urls(digest):
    for th in digest.get("themes", []):
        for it in th.get("items", []):
            us = {it.get("url")} | {e.get("url") for e in (it.get("extra_urls") or []) if isinstance(e, dict)}
            yield {u for u in us if u}


def compute(src1, src2, src3, digest):
    """→ {"sources": [{group, name, entries, chars, selected}], "errors": [...], "totals": {group: {entries, selected}}}"""
    rows = _src1(src1) + _src_named(src2, "NEWSLETTER:", "简报", "### ") + _src_named(src3, "YOUTUBE 频道:", "YouTube", "### VIDEO:")
    items = list(_item_urls(digest))
    for r in rows:
        r["selected"] = sum(1 for us in items if us & r["_urls"])
    errors = [e for s in (src1, src2, src3) for m in ERR_RE.finditer(s or "") for e in [_real_errors(m.group(0).strip())] if e]
    totals = {}
    for r in rows:
        t = totals.setdefault(r["group"], {"sources": 0, "entries": 0, "selected": 0})
        t["sources"] += 1
        t["entries"] += r["entries"]
        t["selected"] += r["selected"]
    return {"sources": [{k: v for k, v in r.items() if k != "_urls"} for r in rows], "errors": errors, "totals": totals}
