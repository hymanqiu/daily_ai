#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
AI内参日报 · 「源 2」直取脚本：从公开网页 / RSS 直接抓订阅简报，无需 Gmail。
══════════════════════════════════════════════════════════════════════════
目的：让你可以**退订这些邮件**（邮箱不再被刷屏），改由本脚本每天直接从源头取最新一期，
      最终只收到「你自己的那一份日报」。

支持三种取法（在 config/sources.json 的 web_newsletters[] 里给每个源配 method）：
  - "rss"        标准 RSS/Atom（Substack、smol.ai、各厂商官方博客等）→ 取最新 N 条
  - "beehiiv_web" beehiiv 自建站（如 AI Valley，无公开 RSS）→ 读首页拿最新文章 slug，
                  再抓 /p/<slug> 服务端渲染的正文
  - "html_index" 没有 RSS 的官方博客（Anthropic news / engineering、claude.com/blog）→ 读索引页按
                  link_pattern 抽文章链接，逐篇抓正文，并从页面 meta（article:published_time /
                  datePublished）取发布时间参与新鲜度过滤；取不到时间的条目保留。

  - "techmeme_river" Techmeme 的全天列表页（techmeme.com/river）→ 回看窗口内、标题对得上 keywords 的头条合成**一条**素材，
                  每行「- 标题（作者 / 媒体）[原始报道链接]」。它的 RSS 只留最新 15 条（两三个小时的量），所以读网页。

每个源可选的细调字段（都只对 rss 生效，除 max_chars 对三种都生效）：
  - title_prefix          只要标题以它开头的条目（AINews 现在发在 Latent Space 的 feed 里，靠 "[AINews]" 挑出来）
  - title_exclude_prefix  丢掉标题以它开头的条目（同一个 feed 的另一份订阅用它排除 AINews，避免两边重复）
  - max_chars             单篇正文上限，覆盖默认的 CONTENT_MAX（AINews 全文 1.5–4 万字，默认上限会砍掉大半）
  - max_items             这个源每次最多取几条，覆盖命令行 --max（Hacker News 一天几十条、Simon Willison 一天几条，2 条不够）
  - scan                  html_index / beehiiv_web：索引页最多翻几篇文章再按时间挑（默认 8 / 4）
  - date_pattern          html_index：页面 meta 里没有发布时间时的兜底正则，先在文章链接里找、再在页面里找。
                          1 个分组 = 日期字符串（"April 8, 2026"）；3 个分组 = 两位年、月、日（DeepSeek 的 /news/news261017）
  - keywords              techmeme_river：标题要匹配的正则（不分大小写），默认 TECHMEME_KEYWORDS（AI 公司 / 模型 / 芯片 / 机器人 / 对华与监管 / 人物）

已验证可直取（截至 2026-10）：
  - AINews               https://www.latent.space/feed（rss + title_prefix "[AINews]"；news.smol.ai 的旧 feed 2026-09 起停更）
  - Latent Space         https://www.latent.space/feed（rss，排除 [AINews]）
  - Peter Yang           https://creatoreconomy.so/feed（rss，"Behind the Craft"；*.substack.com 对 GitHub 机房回 403）
  - AI Valley            https://www.theaivalley.com/（beehiiv_web）
  - OpenAI News          https://openai.com/news/rss.xml（rss；feed 只给标题+一句话，正文靠 v2 流水线读原文）
  - Hugging Face Blog    https://huggingface.co/blog/feed.xml（rss；同上只有标题）
  - Google DeepMind Blog https://deepmind.google/blog/rss.xml（rss）
  - Import AI            https://jack-clark.net/feed/（rss，周刊全文；importai.substack.com 对 GitHub 机房回 403）
  - Anthropic News / Engineering、Claude Blog（html_index；三个站都没有 RSS，索引页是服务端渲染）
  - 播客 show notes：Training Data、No Priors、Unsupervised Learning、MAD Podcast、AI & I（rss）
  - Simon Willison       https://simonwillison.net/atom/everything/（rss，短评 + 链接，max_items 4）
  - Hacker News          https://hnrss.org/newest?points=150（rss，只有标题+链接、不限 AI 话题，由选题步骤筛；max_items 20）
注意：Every (every.to) 是付费墙、无公开 feed，脚本抓不到正文；其 "AI & I" 播客的 show notes 走上面的 rss。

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
    try:                                   # ISO8601（Atom published/updated、页面 meta）
        dt = datetime.datetime.fromisoformat(s.replace("Z", "+00:00"))
        return dt if dt.tzinfo else dt.replace(tzinfo=datetime.timezone.utc)
    except ValueError:
        pass
    for fmt in ("%b %d, %Y", "%B %d, %Y", "%Y-%m-%d"):   # claude.com 的 JSON-LD 写成 "Jun 18, 2026"
        try:
            return datetime.datetime.strptime(s, fmt).replace(tzinfo=datetime.timezone.utc)
        except ValueError:
            continue
    return None


def _cap(text, max_chars=None):
    """按单篇上限截断正文；max_chars 为空就用默认 CONTENT_MAX。"""
    limit = int(max_chars) if max_chars else CONTENT_MAX
    return text[:limit] + " …[截断]" if len(text) > limit else text


def parse_feed(xml, max_items, max_age_hours=None, now=None, title_prefix="", title_exclude_prefix="", max_chars=None):
    """正则提取 RSS <item> 或 Atom <entry>，对各源（含命名空间）足够稳。

    max_age_hours 给定时，按发布时间过滤掉「超过该时长」的旧条目——避免某源今天没更新时
    把几天前的旧文当「最新一期」塞进当天日报。解析不出发布时间的条目一律保留（宁可多收）。
    title_prefix / title_exclude_prefix 按标题开头挑选或排除（同一个 feed 里混着两种内容时用）；
    max_chars 覆盖单篇正文上限。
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
        if title_prefix and not title.startswith(title_prefix):
            continue
        if title_exclude_prefix and title.startswith(title_exclude_prefix):
            continue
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
        content = _cap(strip_html(content_raw, keep_links=True), max_chars)
        items.append({"title": title, "url": link, "published": published, "content": content})
    return items


def fetch_rss(src, max_items, max_age_hours=None):
    xml = fetch(src["url"])
    return parse_feed(xml, max_items, max_age_hours,
                      title_prefix=src.get("title_prefix") or "",
                      title_exclude_prefix=src.get("title_exclude_prefix") or "",
                      max_chars=src.get("max_chars"))


def _page_meta(page):
    """从文章页抽标题和发布时间：og:title / <title>；article:published_time / datePublished / <time dateTime>。"""
    def meta(prop):
        m = (re.search(rf'(?is)<meta\b[^>]*(?:property|name)="{prop}"[^>]*\bcontent="([^"]*)"', page)
             or re.search(rf'(?is)<meta\b[^>]*\bcontent="([^"]*)"[^>]*(?:property|name)="{prop}"', page))
        return html.unescape(m.group(1)).strip() if m else ""
    title = meta("og:title")
    if not title:
        m = re.search(r"(?is)<title[^>]*>(.*?)</title>", page)
        title = strip_html(m.group(1)) if m else ""
    published = meta("article:published_time")
    if not published:
        m = (re.search(r'"datePublished"\s*:\s*"([^"]+)"', page)
             or re.search(r'(?is)<time\b[^>]*\bdatetime="([^"]+)"', page))
        published = html.unescape(m.group(1)).strip() if m else ""
    return title, published


def _latest_possible(dt):
    """只有日期、没有时刻的发布时间（解析出来是 00:00:00）：按当天最后一刻算新鲜度。
    不然「11-09」的文章在 11-09 17:00 出刊时可能还没发、11-10 17:00 出刊时已经「40 小时前」被滤掉，两头都赶不上。
    连续两天进料没关系：选过的那条第二天按链接去重。"""
    if (dt.hour, dt.minute, dt.second) == (0, 0, 0):
        return dt + datetime.timedelta(days=1) - datetime.timedelta(seconds=1)
    return dt


def _date_by_pattern(pattern, url, page):
    """date_pattern 兜底：先在文章链接里找、再在页面文字里找。3 个分组当成「两位年、月、日」，否则取第 1 个分组。找不到返回 ""。"""
    m = re.search(pattern, url) or re.search(pattern, strip_html(page))
    if not m:
        return ""
    g = m.groups()
    if len(g) == 3:
        return f"20{g[0]}-{g[1]}-{g[2]}"
    return (g[0] if g else m.group(0)).strip()


# Techmeme 是科技商业头条的聚合页，不只讲 AI：按标题里的词先筛一遍，免得每天塞一百多条无关头条给选题。
TECHMEME_KEYWORDS = (r"\bAI\b|A\.I\.|OpenAI|ChatGPT|\bGPT|Anthropic|Claude|Gemini|DeepMind|Nvidia|\bxAI\b|Grok|Mistral|DeepSeek|"
                     r"Llama|Copilot|\bLLMs?\b|chatbot|\bagents?\b|agentic|superintelligence|\bAGI\b|machine learning|"
                     r"data cent(?:er|re)|\bGPUs?\b|\bchips?\b|semiconductor|TSMC|humanoid|robot|Waymo|self-driving|inference|"
                     r"foundation model|\bmodels?\b|"
                     # 2026-11-16：对华 / 监管 / 人物。11-11～11-16 的 223 条头条里，英伟达对华销售这条线有 13 条因为标题里没有
                     # AI / 芯片字样被滤掉（「贝森特称财政部支持把 Megaspeed 列入实体清单」「黄仁勋同意赴国会作证」「中芯国际财报」）。
                     r"China|Chinese|Beijing|export controls?|entity list|tariffs?|sanctions?|Huawei|SMIC|ByteDance|Alibaba|Tencent|Baidu|"
                     r"Jensen Huang|Altman|Musk|Pichai|Nadella|Zuckerberg|Amodei|Bessent|Lutnick|Commerce Department")
_RIVER_DAY = re.compile(r"(?is)<h2>\s*([A-Z][a-z]+ \d{1,2}, \d{4})\s*</h2>(.*?)(?=<h2>|\Z)")
_RIVER_ROW = re.compile(r'(?is)<tr class="ritem">\s*<td>\s*(\d{1,2}):(\d{2})\s*([AP]M).*?<cite>(.*?)</cite>.*?<a href="([^"]+)"[^>]*>(.*?)</a>')


def parse_river(page, max_items, max_age_hours=None, now=None, keywords=None):
    """techmeme.com/river → [(发布时间, 标题, 作者 / 媒体, 原始报道链接)]，新的在前。页面上的时间是美东时间。"""
    try:
        from zoneinfo import ZoneInfo
        tz = ZoneInfo("America/New_York")
    except Exception:                      # 没有时区库（极少见）：按 UTC-5 算，差一小时不影响 30 小时的窗口
        tz = datetime.timezone(datetime.timedelta(hours=-5))
    cutoff = None
    if max_age_hours:
        cutoff = (now or datetime.datetime.now(datetime.timezone.utc)) - datetime.timedelta(hours=max_age_hours)
    kw = re.compile(keywords or TECHMEME_KEYWORDS, re.I)
    rows = []
    for day, block in _RIVER_DAY.findall(page):
        try:
            d = datetime.datetime.strptime(day.strip(), "%B %d, %Y")
        except ValueError:
            continue
        for row in re.split(r'(?i)(?=<tr class="ritem">)', block):      # 先按行切开，免得一行缺字段时正则跨到下一行去凑
            m = _RIVER_ROW.match(row)
            if not m:
                continue
            hh, mm, ap, cite, url, title = m.groups()
            hour = int(hh) % 12 + (12 if ap.upper() == "PM" else 0)
            dt = d.replace(hour=hour, minute=int(mm), tzinfo=tz)
            title = strip_html(title)
            url = html.unescape(url).strip()
            if (cutoff is not None and dt < cutoff) or not url.startswith(("http://", "https://")) or not kw.search(title):
                continue
            rows.append((dt, title, strip_html(cite).rstrip(":： ").strip(), url))
    rows.sort(key=lambda r: r[0], reverse=True)
    return rows[:max_items]


def fetch_techmeme_river(src, max_items, max_age_hours=None, now=None):
    """Techmeme 全天头条 → 一条素材（和 AINews 一样是「一篇里很多条新闻、每条后面方括号里是原始链接」，选题步骤认这个格式）。
    一行都解析不出来 → 抛错（页面改版），和 html_index 一样不静默。"""
    page = fetch(src["url"])
    if not parse_river(page, 1, None, now, keywords="."):
        raise ValueError(f"{src['url']} 没解析出任何头条，页面结构可能变了")
    rows = parse_river(page, max_items, max_age_hours, now, src.get("keywords"))
    if not rows:
        return []
    lines = [f"- {title}（{cite}）[{url}]" if cite else f"- {title} [{url}]" for _, title, cite, url in rows]
    body = "科技商业头条（Techmeme 汇总，按时间从新到旧；每行末尾方括号里是原始报道）：\n" + "\n".join(lines)
    newest = rows[0][0]
    return [{"title": f"Techmeme 头条 · {newest.strftime('%Y-%m-%d')}（{len(rows)} 条）", "url": src["url"],
             "published": newest.astimezone(datetime.timezone.utc).isoformat(timespec="seconds"),
             "content": _cap(body, src.get("max_chars"))}]


def fetch_html_index(src, max_items, max_age_hours=None, now=None):
    """没有 RSS 的官方博客：索引页抽链接 → 逐篇抓正文 → 按页面里的发布时间过滤、排序。

    config 字段：url（索引页）、link_pattern（正则，第 1 个分组是文章路径或完整链接）、
    link_base（相对路径的前缀，默认取索引页的 scheme://host）、scan（最多翻几篇，默认 8）、max_chars、
    require_date（true = 取不到时间的页面不收，用来挡分类页这类非文章页）。
    索引页一个链接都匹配不到 → 抛错（多半是网站改版、link_pattern 过期）：以前静默返回空，看起来像「这个源没更新」，
    Anthropic Engineering / Claude Blog 就这样断了几周没人发现；抛错后会进这期的 source_stats.errors。
    索引页不保证最新在前（Anthropic engineering 会把旧文置顶），所以先翻 scan 篇再按时间挑最新的 max_items 篇；
    取不到时间的条目保留并排在最后（宁可多收不可误删）。
    """
    index = fetch(src["url"])
    base = src.get("link_base")
    if not base:
        m = re.match(r"(https?://[^/]+)", src["url"])
        base = m.group(1) if m else ""
    links = []
    for m in re.finditer(src["link_pattern"], index):
        path = html.unescape(m.group(1))
        url = path if path.startswith(("http://", "https://")) else base.rstrip("/") + "/" + path.lstrip("/")
        if url not in links and url.rstrip("/") != src["url"].rstrip("/"):
            links.append(url)
    if not links:
        raise ValueError(f"索引页 {src['url']} 没匹配到任何文章链接，link_pattern 可能过期（网站改版？）")
    cutoff = None
    if max_age_hours:
        cutoff = (now or datetime.datetime.now(datetime.timezone.utc)) - datetime.timedelta(hours=max_age_hours)
    items = []
    for url in links[:int(src.get("scan") or 8)]:
        try:
            page = fetch(url, timeout=15)
        except Exception:                 # 404 / 超时 / 半截响应……一篇抓不到不该让整个源空掉
            continue
        title, published = _page_meta(page)
        if not published and src.get("date_pattern"):      # meta 里没有时间：按配置的正则从链接 / 页面里找
            published = _date_by_pattern(src["date_pattern"], url, page)
        dt = parse_pub_date(published)
        if cutoff is not None and dt is not None and _latest_possible(dt) < cutoff:
            continue
        if dt is None and src.get("require_date"):
            continue
        m = re.search(r"(?is)<article\b.*?</article>", page) or re.search(r"(?is)<main\b.*?</main>", page)
        body = _cap(strip_html(m.group(0) if m else page, keep_links=True), src.get("max_chars"))
        items.append({"title": title or url.rstrip("/").rsplit("/", 1)[-1].replace("-", " "),
                      "url": url, "published": published, "content": body, "_dt": dt})
    items.sort(key=lambda it: (it["_dt"] is None, -(it["_dt"].timestamp() if it["_dt"] else 0)))
    for it in items:
        it.pop("_dt", None)
    return items[:max_items]


def fetch_beehiiv_web(src, max_items, max_age_hours=None, now=None):
    """beehiiv 自建站（无 RSS）：首页内嵌的文章按最新在前，取最新 slug 抓正文。

    发布时间从文章页的 JSON-LD datePublished / meta 里取（beehiiv 页面都带），参与 max_age_hours 过滤——
    否则该源没新文的日子会把同一篇再喂一次。取不到时间的条目保留（宁可多收）。
    为了过滤后还能凑够 max_items 篇，先多翻几篇再筛。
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
    cutoff = None
    if max_age_hours:
        cutoff = (now or datetime.datetime.now(datetime.timezone.utc)) - datetime.timedelta(hours=max_age_hours)
    items = []
    for slug in slugs[:max(max_items, int(src.get("scan") or 4))]:
        if len(items) >= max_items:
            break
        try:
            page = fetch(base.rstrip("/") + "/" + slug, timeout=15)
        except Exception:                 # 一篇抓不到不该让整个源空掉
            continue
        title, published = _page_meta(page)
        dt = parse_pub_date(published)
        if cutoff is not None and dt is not None and dt < cutoff:
            break                         # 首页最新在前：这一篇已过期，后面的更旧，不用再翻
        # 取 <article> 或 <main>，否则整页
        m = re.search(r"(?is)<article\b.*?</article>", page) or re.search(r"(?is)<main\b.*?</main>", page)
        body = _cap(strip_html(m.group(0) if m else page, keep_links=True), src.get("max_chars"))
        items.append({"title": title or slug.replace("-", " "), "url": base.rstrip("/") + "/" + slug,
                      "published": published, "content": body})
    return items


METHODS = {"rss": fetch_rss, "beehiiv_web": fetch_beehiiv_web, "html_index": fetch_html_index,
           "techmeme_river": fetch_techmeme_river}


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
            items = fn(src, int(src.get("max_items") or args.max), max_age)
            if not items:
                out["errors"].append(f"{src.get('name')}: 近 {max_age}h 内无更新（已跳过）"
                                     if max_age else f"{src.get('name')}: 无内容")
            entry = {"name": src.get("name"), "method": method, "url": src.get("url"), "items": items}
            if src.get("max_chars"):       # 让下游（generate_brief）知道这个源允许更长的正文
                entry["max_chars"] = int(src["max_chars"])
            out["newsletters"].append(entry)
        except Exception as e:  # 单源失败不影响其它源
            out["errors"].append(f"{src.get('name')}: {type(e).__name__}: {e}")

    json.dump(out, sys.stdout, ensure_ascii=False, indent=2)
    print()


if __name__ == "__main__":
    main()
