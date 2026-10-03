#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
AI内参日报 · 「源 2」直取脚本：从公开网页 / RSS 直接抓订阅简报，无需 Gmail。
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

新鲜度过滤（防「隔夜内容」）：
  默认按 config/sources.json 的 lookbackHours（当前 30h）过滤掉过旧的条目——某源今天没更新时
  不会把几天前的旧文当「最新一期」塞进当天日报，而是返回空 items 并在 errors 里标「近 N h 内无更新」。
  解析不出发布时间的条目一律保留（宁可多收不可误删）；beehiiv_web 源无可靠时间，不参与过滤。

用法：
  python scripts/fetch_newsletters.py                 # 读 config，输出 JSON 到 stdout
  python scripts/fetch_newsletters.py > data/news_$(date +%F).json
  python scripts/fetch_newsletters.py --max 2         # 每源取最近 2 期（仍受 lookbackHours 约束）
  python scripts/fetch_newsletters.py --lookback-hours 168   # 补抓：放宽到 7 天（隔几天没跑时用）
  python scripts/fetch_newsletters.py --lookback-hours 0     # 完全不按时间过滤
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
from email.utils import parsedate_to_datetime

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


# 每篇简报正文的截断长度。保留原始链接后正文变长，上限从 9000 放到 14000，避免排在后面的新闻被截掉。
CONTENT_MAX = 14000

_LINK_NOISE = re.compile(r"(subscribe|unsubscribe|/account|/signup|sign[-_]?in|login|utm_campaign=subscribe|"
                         r"mailto:|/sponsor|advertis|\.(png|jpe?g|gif|webp|svg)(\?|$))", re.I)


def _clean_link(u):
    """去掉 utm_* 之类的跟踪参数；噪音链接（订阅/登录/图片/广告位）返回空。"""
    u = html.unescape(u or "").strip()
    if not u.startswith(("http://", "https://")) or _LINK_NOISE.search(u):
        return ""
    u = re.sub(r"([?&])(utm_[a-z_]+|ref|r|_bhlid|source|publication_id|post_id|isFreemail|triedRedirect)=[^&#]*", r"\1", u)
    return re.sub(r"[?&]+$", "", re.sub(r"\?&+", "?", re.sub(r"&&+", "&", u)))


def strip_html(s, keep_links=False):
    """HTML → 可读纯文本：去 script/style、转段落为换行、去标签、反转义、收紧空白。

    先 unescape 一次：有些 feed 的正文是「实体转义过的 HTML」（&lt;p&gt; 而非 <p>），
    不先还原成真标签就会把 <p> 当文本留下来。还原后再去标签，最后再 unescape 一次清掉
    文本里残留的 &amp; 等实体。

    keep_links=True 时把 <a href="U">文字</a> 写成「文字 [U]」：简报里每条新闻旁边的原始链接
    （公司公告、GitHub、论文）正是「读原文」要用的一手来源，去标签时一并丢掉就再也找不回来了。
    """
    s = s or ""
    s = html.unescape(s)
    s = re.sub(r"(?is)<(script|style|noscript)[^>]*>.*?</\1>", " ", s)
    if keep_links:
        def _a(m):
            link, text = _clean_link(m.group(1)), re.sub(r"<[^>]+>", " ", m.group(2))
            text = " ".join(text.split())
            if not link or not text:
                return " " + text + " "
            return f" {text} [{link}] " if text != link else f" {link} "
        s = re.sub(r'(?is)<a\b[^>]*?\bhref="([^"]+)"[^>]*>(.*?)</a>', _a, s)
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


def parse_pub_date(s):
    """把 RSS(RFC822) / Atom(ISO8601) 的发布时间解析成带时区的 datetime；失败返回 None。

    RSS 是 "Mon, 23 Jun 2026 10:00:00 GMT"，Atom 是 "2026-06-23T10:00:00Z"。
    解析不出来就返回 None —— 调用方据此选择「保留」而非误删（宁可多收不可漏）。
    """
    s = (s or "").strip()
    if not s:
        return None
    try:                                   # RFC822（RSS pubDate）
        dt = parsedate_to_datetime(s)
        if dt is not None:
            return dt if dt.tzinfo else dt.replace(tzinfo=datetime.timezone.utc)
    except (TypeError, ValueError):
        pass
    try:                                   # ISO8601（Atom published/updated）
        dt = datetime.datetime.fromisoformat(s.replace("Z", "+00:00"))
        return dt if dt.tzinfo else dt.replace(tzinfo=datetime.timezone.utc)
    except ValueError:
        return None


def parse_feed(xml, max_items, max_age_hours=None, now=None):
    """正则提取 RSS <item> 或 Atom <entry>，对各源（含命名空间）足够稳。

    max_age_hours 给定时，按发布时间过滤掉「超过该时长」的旧条目——避免某源今天没更新时
    把几天前的旧文当「最新一期」塞进当天日报。解析不出发布时间的条目一律保留（宁可多收）。
    """
    blocks = re.findall(r"(?is)<item\b.*?</item>", xml) or re.findall(r"(?is)<entry\b.*?</entry>", xml)
    cutoff = None
    if max_age_hours:
        now = now or datetime.datetime.now(datetime.timezone.utc)
        cutoff = now - datetime.timedelta(hours=max_age_hours)
    items = []
    for b in blocks:
        if len(items) >= max_items:
            break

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
        if cutoff is not None:
            dt = parse_pub_date(published)
            if dt is not None and dt < cutoff:
                continue                   # 太旧，跳过；解析失败(dt is None)则保留
        content_raw = tag("content:encoded") or tag("content") or tag("description") or tag("summary")
        content = strip_html(content_raw, keep_links=True)
        if len(content) > CONTENT_MAX:
            content = content[:CONTENT_MAX] + " …[截断]"
        items.append({"title": title, "url": link, "published": published, "content": content})
    return items


def fetch_rss(src, max_items, max_age_hours=None):
    xml = fetch(src["url"])
    return parse_feed(xml, max_items, max_age_hours)


def fetch_beehiiv_web(src, max_items, max_age_hours=None):
    """beehiiv 自建站（无 RSS）：首页内嵌的文章按最新在前，取最新 slug 抓正文。

    无可靠发布时间，无法按 max_age_hours 过滤；依赖「首页最新在前」语义只取最新 max_items 篇。
    """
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
        body = strip_html(m.group(0) if m else page, keep_links=True)
        if len(body) > CONTENT_MAX:
            body = body[:CONTENT_MAX] + " …[截断]"
        items.append({"title": slug.replace("-", " "), "url": base.rstrip("/") + "/" + slug,
                      "published": "", "content": body})
    return items


METHODS = {"rss": fetch_rss, "beehiiv_web": fetch_beehiiv_web}


def main():
    ap = argparse.ArgumentParser(description="直取订阅简报（RSS / beehiiv 网页），无需 Gmail")
    ap.add_argument("--max", type=int, default=1, help="每个源取最近几期（默认 1）")
    ap.add_argument("--lookback-hours", type=float, default=None,
                    help="只保留发布时间在 N 小时内的条目（默认读 config 的 lookbackHours；0/负数=不过滤）")
    args = ap.parse_args()

    with open(CONFIG_PATH, encoding="utf-8") as f:
        cfg = json.load(f)
    feeds = cfg.get("web_newsletters", [])

    # 优先用命令行 --lookback-hours，否则取 config 的 lookbackHours；<=0 视为不过滤。
    lookback = args.lookback_hours if args.lookback_hours is not None else cfg.get("lookbackHours")
    max_age = lookback if (lookback and lookback > 0) else None

    out = {"generatedAt": datetime.datetime.now().isoformat(timespec="seconds"),
           "lookbackHours": max_age, "newsletters": [], "errors": []}
    for src in feeds:
        if not src.get("enabled", True):
            continue
        method = src.get("method", "rss")
        fn = METHODS.get(method)
        if not fn:
            out["errors"].append(f"{src.get('name')}: 未知 method {method}")
            continue
        try:
            items = fn(src, args.max, max_age)
            if not items:
                out["errors"].append(f"{src.get('name')}: 近 {max_age}h 内无更新（已跳过）"
                                     if max_age else f"{src.get('name')}: 无内容")
            out["newsletters"].append({"name": src.get("name"), "method": method,
                                       "url": src.get("url"), "items": items})
        except Exception as e:  # 单源失败不影响其它源
            out["errors"].append(f"{src.get('name')}: {type(e).__name__}: {e}")

    json.dump(out, sys.stdout, ensure_ascii=False, indent=2)
    print()


if __name__ == "__main__":
    main()
