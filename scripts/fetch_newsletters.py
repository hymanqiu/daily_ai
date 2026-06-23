#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
AI 每日观察 · 「源 2」直取脚本：从公开网页 / RSS 直接抓订阅简报，无需 Gmail。
══════════════════════════════════════════════════════════════════════════
目的：让你可以**退订这些邮件**（邮箱不再被刷屏），改由本脚本每天直接从源头取最新一期，
      最终只收到「你自己的那一份日报」。

支持两种取法（在 config/sources.json 的 web_newsletters[] 里给每个源配 method）：
  - "rss"        标准 RSS/Atom（Substack、smol.ai 等）→ 取最新 N 条
  - "beehiiv_web" beehiiv 自建站（如 AI Valley，无公开 RSS）→ 读首页拿最新文章 slug，
                  再抓 /p/<slug> 服务端渲染的正文

已验证可直取（截至 2026-06）：
  - AINews        https://news.smol.ai/rss.xml          (rss)
  - Latent Space  https://www.latent.space/feed         (rss；source 1 也有播客版)
  - Peter Yang    https://peteryang.substack.com/feed   (rss，"Behind the Craft")
  - AI Valley     https://www.theaivalley.com/          (beehiiv_web)
注意：Every (every.to) 是付费墙、无公开 feed，脚本抓不到正文——它的旗舰 AI 内容
      "AI & I" 播客已由 source 1 (follow-builders) 覆盖；如需 Every 简报全文请保留其邮件。

只用标准库，无第三方依赖。

用法：
  python scripts/fetch_newsletters.py                 # 读 config，输出 JSON 到 stdout
  python scripts/fetch_newsletters.py > data/news_$(date +%F).json
  python scripts/fetch_newsletters.py --max 2         # 每源取最近 2 期
"""

import os
import re
import sys
import json
import html
import argparse
import datetime
import urllib.request
import urllib.error

UA = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 daily_ai/1.0"
CONFIG_PATH = os.path.join(os.path.dirname(__file__), "..", "config", "sources.json")


def fetch(url, timeout=25):
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "*/*"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        raw = r.read()
    # 尽量按声明编码解码，兜底 utf-8
    enc = "utf-8"
    ctype = r.headers.get("Content-Type", "") if hasattr(r, "headers") else ""
    m = re.search(r"charset=([\w-]+)", ctype or "")
    if m:
        enc = m.group(1)
    return raw.decode(enc, errors="replace")


def strip_html(s):
    """HTML → 可读纯文本：去 script/style、转段落为换行、去标签、反转义、收紧空白。

    先 unescape 一次：有些 feed 的正文是「实体转义过的 HTML」（&lt;p&gt; 而非 <p>），
    不先还原成真标签就会把 <p> 当文本留下来。还原后再去标签，最后再 unescape 一次清掉
    文本里残留的 &amp; 等实体。
    """
    s = s or ""
    s = html.unescape(s)
    s = re.sub(r"(?is)<(script|style|noscript)[^>]*>.*?</\1>", " ", s)
    s = re.sub(r"(?i)</(p|div|li|h[1-6]|tr|figure|section)>", "\n", s)
    s = re.sub(r"(?i)<br\s*/?>", "\n", s)
    s = re.sub(r"<[^>]+>", " ", s)
    s = html.unescape(s)
    s = re.sub(r"[ \t]+", " ", s)
    s = re.sub(r"\n\s*\n\s*\n+", "\n\n", s)
    return s.strip()


def _unwrap_cdata(s):
    s = s or ""
    m = re.search(r"<!\[CDATA\[(.*?)\]\]>", s, re.S)
    return m.group(1) if m else s


def parse_feed(xml, max_items):
    """正则提取 RSS <item> 或 Atom <entry>，对各源（含命名空间）足够稳。"""
    blocks = re.findall(r"(?is)<item\b.*?</item>", xml) or re.findall(r"(?is)<entry\b.*?</entry>", xml)
    items = []
    for b in blocks[:max_items]:
        def tag(name):
            m = re.search(rf"(?is)<{name}\b[^>]*>(.*?)</{name}>", b)
            return _unwrap_cdata(m.group(1)).strip() if m else ""
        title = strip_html(tag("title"))
        # link：RSS 是 <link>text</link>；Atom 是 <link href="...">
        link = strip_html(tag("link"))
        if not link or link.startswith("<"):
            m = re.search(r'(?is)<link\b[^>]*\bhref="([^"]+)"', b)
            link = m.group(1) if m else link
        published = tag("pubDate") or tag("published") or tag("updated")
        content_raw = tag("content:encoded") or tag("content") or tag("description") or tag("summary")
        content = strip_html(content_raw)
        if len(content) > 9000:
            content = content[:9000] + " …[截断]"
        items.append({"title": title, "url": link, "published": published, "content": content})
    return items


def fetch_rss(src, max_items):
    xml = fetch(src["url"])
    return parse_feed(xml, max_items)


def fetch_beehiiv_web(src, max_items):
    """beehiiv 自建站（无 RSS）：首页内嵌的文章按最新在前，取最新 slug 抓正文。"""
    home = fetch(src["url"])
    slugs = []
    for m in re.finditer(r'"slug":"([a-z0-9][a-z0-9-]+)"', home):
        s = m.group(1)
        if s not in slugs and s not in ("subscribe", "about"):
            slugs.append(s)
    if not slugs:  # 兜底：直接从 HTML 里的 /p/ 链接取
        for m in re.finditer(r'/p/([a-z0-9-]+)', home):
            if m.group(1) not in slugs:
                slugs.append(m.group(1))
    base = src.get("post_base") or (src["url"].rstrip("/") + "/p/")
    items = []
    for slug in slugs[:max_items]:
        try:
            page = fetch(base.rstrip("/") + "/" + slug)
        except (urllib.error.URLError, urllib.error.HTTPError):
            continue
        # 取 <article> 或 <main>，否则整页
        m = re.search(r"(?is)<article\b.*?</article>", page) or re.search(r"(?is)<main\b.*?</main>", page)
        body = strip_html(m.group(0) if m else page)
        if len(body) > 9000:
            body = body[:9000] + " …[截断]"
        items.append({"title": slug.replace("-", " "), "url": base.rstrip("/") + "/" + slug,
                      "published": "", "content": body})
    return items


METHODS = {"rss": fetch_rss, "beehiiv_web": fetch_beehiiv_web}


def main():
    ap = argparse.ArgumentParser(description="直取订阅简报（RSS / beehiiv 网页），无需 Gmail")
    ap.add_argument("--max", type=int, default=1, help="每个源取最近几期（默认 1）")
    args = ap.parse_args()

    with open(CONFIG_PATH, encoding="utf-8") as f:
        cfg = json.load(f)
    feeds = cfg.get("web_newsletters", [])

    out = {"generatedAt": datetime.datetime.now().isoformat(timespec="seconds"),
           "newsletters": [], "errors": []}
    for src in feeds:
        if not src.get("enabled", True):
            continue
        method = src.get("method", "rss")
        fn = METHODS.get(method)
        if not fn:
            out["errors"].append(f"{src.get('name')}: 未知 method {method}")
            continue
        try:
            items = fn(src, args.max)
            out["newsletters"].append({"name": src.get("name"), "method": method,
                                       "url": src.get("url"), "items": items})
        except Exception as e:  # 单源失败不影响其它源
            out["errors"].append(f"{src.get('name')}: {type(e).__name__}: {e}")

    json.dump(out, sys.stdout, ensure_ascii=False, indent=2)
    print()


if __name__ == "__main__":
    main()
