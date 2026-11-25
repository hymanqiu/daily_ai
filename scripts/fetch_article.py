#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
读原文：把一条新闻的原始链接抓成可喂给模型的正文（标准库；JS 渲染兜底可选用 playwright，没装就跳过）
══════════════════════════════════════════════════════════════════════════
旧流水线只看简报的转述和推文的 400 字，模型从没读过原文，写出来是「转述的转述」。
新流水线（pipeline_v2）在选题之后、写作之前，用本模块把每条候选的一手链接抓回来：

  - 普通网页：取 <article> / <main> / 最大的正文块，去掉导航、脚注、脚本，折叠成段落，截到 max_chars；
  - 推文（x.com / twitter.com）：走 publish.twitter.com 的 oEmbed（免登录、免 key），拿到推文全文；
    推文里的 t.co 短链会展开，调用方可以继续抓它指向的文章；
  - YouTube / PDF / 二进制：不抓（返回空），交给调用方降级为「只用素材里已有的描述」；
  - 静态 HTML 正文太短（< RENDER_BELOW 字，多半是 JS 壳或只出了导语），或静态请求被挡（403 / 5xx）：有 playwright 时用浏览器渲染一次再抽（见 render_html）。

结果按 URL 哈希缓存在 data/raw/articles/（gitignore 之内），同一天重跑不重复抓。
所有失败都吞成空结果，绝不让一条抓不到的链接毁掉整期。

用法（手动试）：
  python scripts/fetch_article.py https://example.com/post        # 打印抽到的正文
  python scripts/fetch_article.py https://x.com/u/status/123 --json
"""

import os
import re
import sys
import gzip
import json
import time
import zlib
import hashlib
import html as _html
import argparse
import urllib.parse
import urllib.request
import urllib.error
from html.parser import HTMLParser

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
CACHE_DIR = os.environ.get("ARTICLE_CACHE_DIR") or os.path.join(ROOT, "data", "raw", "articles")
CACHE_TTL = 7 * 24 * 3600
UA = ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) "
      "Chrome/124.0 Safari/537.36 daily_ai/1.0 (+reads articles to summarize them)")
MAX_BYTES = 2_000_000
SKIP_HOSTS = ("youtube.com", "youtu.be", "spotify.com", "apple.com/podcast")
SKIP_EXT = (".pdf", ".mp3", ".mp4", ".zip", ".png", ".jpg", ".jpeg", ".gif", ".webp")
TWEET_HOSTS = ("x.com", "twitter.com", "mobile.twitter.com")
# 正文靠 JS 渲染的页面（静态 HTML 只有一个壳）：用 playwright 的浏览器渲染一次再抽正文。
# 2026-11-16 头条 Qwen4-Max 的官方博客 qwen.ai/blog 静态抓只有整站通用的一句描述，渲染后是完整的发布文。
# 只在「静态抓到的正文太短」或「静态请求被挡（403 / 5xx）」时才渲染；付费墙站点渲染了也读不到，直接跳过；一次运行最多渲染 RENDER_MAX 次、串行（省时间、不并发开浏览器）。
# 没装 playwright / 浏览器起不来 → 静默退回原来的结果，绝不因此失败。FETCH_RENDER=0 关掉。
RENDER_MAX = int(os.environ.get("FETCH_RENDER_MAX") or "10")
# 静态正文少于这么多字就渲染一次再看（和 pipeline_v2.FULL_TEXT_CHARS 一致：少于这个数在定稿排序里也算「没读全」）。
# 原来是 200：2026-11-19 派拓网络收购的投资者关系页静态只出了 294 字，没渲染，那条就按这点内容写了。
RENDER_BELOW = 400
RENDER_WAIT_MS = 6000
PAYWALL_HOSTS = ("wsj.com", "bloomberg.com", "ft.com", "theinformation.com", "nytimes.com", "economist.com",
                 "barrons.com", "businessinsider.com", "washingtonpost.com")
_render_lock = __import__("threading").Lock()
_render_count = [0]
TCO = re.compile(r"https?://t\.co/[A-Za-z0-9]+")
URL_RE = re.compile(r"https?://[A-Za-z0-9\-._~:/?#@!$&*+,;=%]+")

# 不是正文的容器：整棵子树丢掉
_DROP = {"script", "style", "noscript", "svg", "nav", "header", "footer", "aside", "form", "iframe",
         "button", "select", "template", "figure"}
_BLOCK = {"p", "div", "li", "h1", "h2", "h3", "h4", "h5", "h6", "blockquote", "pre", "td", "section",
          "article", "main", "br", "tr", "ul", "ol", "dd", "dt"}


class _Extractor(HTMLParser):
    """收集 <article> / <main> / <body> 三层的段落文本，以及 <title> / og:title。"""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.title, self.og_title = "", ""
        self._in_title = False
        self._drop = 0
        self._stack = []
        self.buckets = {"article": [], "main": [], "body": []}
        self._cur = []

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag == "meta" and a.get("property") == "og:title" and a.get("content"):
            self.og_title = a["content"].strip()
        if tag == "title":
            self._in_title = True
        if tag in _DROP:
            self._drop += 1
        if tag in ("article", "main"):
            self._stack.append(tag)
        if tag in _BLOCK:
            self._flush()

    def handle_endtag(self, tag):
        if tag == "title":
            self._in_title = False
        if tag in _DROP and self._drop:
            self._drop -= 1
        if tag in _BLOCK:
            self._flush()
        if tag in ("article", "main") and tag in self._stack:
            self._stack.remove(tag)

    def handle_data(self, data):
        if self._in_title:
            self.title += data
            return
        if self._drop:
            return
        self._cur.append(data)

    def _flush(self):
        text = " ".join("".join(self._cur).split())
        self._cur = []
        if not text:
            return
        for scope in ("article", "main"):
            if scope in self._stack:
                self.buckets[scope].append(text)
        self.buckets["body"].append(text)

    def close(self):
        self._flush()
        super().close()


def html_to_text(doc, max_chars=6000, min_para=40):
    """HTML → (title, 正文)。优先 article，其次 main，否则 body；丢掉太短的碎片（导航、按钮文字）。"""
    p = _Extractor()
    try:
        p.feed(doc)
        p.close()
    except Exception:
        pass
    scope = next((k for k in ("article", "main", "body") if sum(len(x) for x in p.buckets[k]) >= 400), "body")
    paras = p.buckets[scope]
    seen, out, n = set(), [], 0
    for t in paras:
        # 短碎片多半是导航 / 按钮，丢掉。但正文区（article / main）里带数字的短行是价格表、跑分、要点列表
        # （「Input: $2 / 1M tokens」「SWE-bench: 71.5%」），丢了以后写作只能用简报转述的数字、核对也看不到原文。
        short_fact = scope != "body" and len(t) >= 8 and re.search(r"\d", t)
        if (len(t) < min_para and not short_fact) or t in seen:
            continue
        seen.add(t)
        out.append(t)
        n += len(t) + 1
        if n >= max_chars:
            break
    text = "\n".join(out)[:max_chars]
    title = " ".join((p.og_title or p.title or "").split())
    return title, text


def _cache_path(url):
    return os.path.join(CACHE_DIR, hashlib.sha1(url.encode("utf-8")).hexdigest()[:20] + ".json")


def _cache_get(url):
    try:
        with open(_cache_path(url), encoding="utf-8") as f:
            rec = json.load(f)
        if time.time() - rec.get("ts", 0) < CACHE_TTL:
            return rec
    except (OSError, ValueError):
        pass
    return None


def _cache_put(url, rec):
    try:
        os.makedirs(CACHE_DIR, exist_ok=True)
        with open(_cache_path(url), "w", encoding="utf-8") as f:
            json.dump({**rec, "ts": time.time()}, f, ensure_ascii=False)
    except OSError:
        pass


def _decompress(raw, encoding):
    """有的 CDN（deepmind.google）不管请求有没有带 Accept-Encoding 都返回 gzip，
    urllib 不会自动解压，直接 decode 会得到一串乱码、正文抽不出来。按响应头或 gzip 魔数解压；
    解压失败就原样返回（宁可拿到乱码也不抛异常，调用方会按「正文太短」跳过）。"""
    enc = (encoding or "").lower()
    try:
        if enc == "gzip" or raw[:2] == b"\x1f\x8b":
            return gzip.decompress(raw)
        if enc == "deflate":
            try:
                return zlib.decompress(raw)
            except zlib.error:
                return zlib.decompress(raw, -zlib.MAX_WBITS)
    except (OSError, EOFError, zlib.error):
        pass
    return raw


def _get(url, timeout=15, max_bytes=MAX_BYTES):
    """GET → (final_url, content_type, body_text)。非文本 / 太大 → body 为空。"""
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "text/html,application/json;q=0.9,*/*;q=0.5",
                                               "Accept-Language": "en,zh;q=0.8"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        final = r.geturl()
        ctype = (r.headers.get("Content-Type") or "").lower()
        if not any(x in ctype for x in ("text/", "json", "xml")):
            return final, ctype, ""
        raw = r.read(max_bytes + 1)
        if len(raw) > max_bytes:
            return final, ctype, ""
        raw = _decompress(raw, r.headers.get("Content-Encoding"))
        charset = r.headers.get_content_charset() or "utf-8"
        try:
            return final, ctype, raw.decode(charset, errors="replace")
        except LookupError:
            return final, ctype, raw.decode("utf-8", errors="replace")


def host_of(url):
    try:
        return (urllib.parse.urlparse(url).netloc or "").lower().removeprefix("www.")
    except ValueError:
        return ""


def expand_url(url, timeout=10):
    """展开 t.co 等短链，拿到最终地址；失败返回原链接。

    t.co 对浏览器 UA 不发 30x，而是回一个带 meta refresh / JS 跳转的 HTML 页；对非浏览器 UA 才直接 301。
    所以这里用 curl 的 UA 去取，并在拿到 HTML 时再从页面里把目标地址抠出来兜底。
    """
    if not url:
        return url
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "curl/8.4.0", "Accept": "*/*"})
        with urllib.request.urlopen(req, timeout=timeout) as r:
            final = r.geturl()
            if final != url:
                return final
            body = r.read(20000).decode("utf-8", errors="replace")
        m = (re.search(r'(?i)http-equiv="refresh"[^>]*url=([^"\'>\s]+)', body)
             or re.search(r'location\.replace\("([^"]+)"\)', body) or re.search(r'<title>(https?://[^<]+)</title>', body))
        return _html.unescape(m.group(1)).replace("\\/", "/") if m else url
    except urllib.error.HTTPError as e:
        return e.geturl() or url
    except Exception:
        return url


def skip_reason(url):
    h = host_of(url)
    if not url.startswith(("http://", "https://")):
        return "不是 http 链接"
    if any(h == s or h.endswith("." + s) or s in url for s in SKIP_HOSTS):
        return "视频/播客站点不抓正文"
    if urllib.parse.urlparse(url).path.lower().endswith(SKIP_EXT):
        return "二进制文件"
    return ""


def fetch_tweet(url, timeout=15):
    """x.com 状态页免登录抓不到；走官方 oEmbed 拿推文全文（含作者名）。"""
    q = urllib.parse.urlencode({"url": url, "omit_script": "1", "dnt": "1", "lang": "en"})
    final, ctype, body = _get(f"https://publish.twitter.com/oembed?{q}", timeout=timeout)
    data = json.loads(body) if body else {}
    frag = data.get("html") or ""
    text = " ".join(re.sub(r"<[^>]+>", " ", _html.unescape(frag)).split())
    text = re.sub(r"\s*—\s*.*?\(@\w+\)\s*\w+ \d{1,2}, \d{4}\s*$", "", text)   # 去掉 oEmbed 末尾的署名时间戳
    return {"url": url, "final_url": url, "title": f"Tweet by {data.get('author_name', '')}".strip(),
            "text": text, "links": sorted(set(TCO.findall(frag) + URL_RE.findall(text))), "kind": "tweet"}


def should_render(url):
    if (os.environ.get("FETCH_RENDER") or "1") == "0":
        return False
    host = host_of(url)
    return not any(host == h or host.endswith("." + h) for h in PAYWALL_HOSTS + TWEET_HOSTS)


def render_html(url, timeout=15):
    """用浏览器渲染页面，返回渲染后的 HTML；做不到（没装 / 起不来 / 超时 / 次数用完）返回 ""。从不抛异常。"""
    with _render_lock:
        if _render_count[0] >= RENDER_MAX:
            return ""
        _render_count[0] += 1
        try:
            from playwright.sync_api import sync_playwright
        except ImportError:
            return ""
        try:
            with sync_playwright() as p:
                try:
                    browser = p.chromium.launch()
                except Exception:
                    browser = p.chromium.launch(channel="chrome")     # 本机没装 playwright 自带的 chromium 时用系统 Chrome
                try:
                    page = browser.new_page(user_agent=UA)
                    page.goto(url, wait_until="domcontentloaded", timeout=(timeout + 10) * 1000)
                    page.wait_for_timeout(RENDER_WAIT_MS)              # 等前端把正文拉回来；networkidle 在有长连接的站上永远等不到
                    return page.content()
                finally:
                    browser.close()
        except Exception:
            return ""


def fetch_text(url, max_chars=6000, timeout=15, expand_links=True):
    """抓一条链接的正文。返回 dict：
       {url, final_url, title, text, kind: 'article'|'tweet'|'skipped'|'error', reason?, links?}
    任何失败都返回 kind=error/skipped 且 text=''，绝不抛异常。"""
    url = (url or "").strip()
    if TCO.fullmatch(url):
        url = expand_url(url)          # 短链先展开，按真实地址抓和缓存
    cached = _cache_get(url)
    if cached:
        return cached
    rec = {"url": url, "final_url": url, "title": "", "text": "", "kind": "error"}
    why = skip_reason(url)
    if why:
        rec.update(kind="skipped", reason=why)
        return rec
    try:
        if host_of(url) in TWEET_HOSTS and "/status/" in url:
            rec = fetch_tweet(url, timeout=timeout)
            if expand_links and rec.get("links"):
                rec["links"] = [expand_url(u) if TCO.match(u) else u for u in rec["links"]][:5]
        else:
            final, ctype, body = _get(url, timeout=timeout)
            rec["final_url"] = final
            if not body:
                rec.update(kind="skipped", reason=f"非文本内容（{ctype or '未知类型'}）")
            elif "json" in ctype:
                rec.update(kind="skipped", reason="JSON 接口")
            else:
                title, text = html_to_text(body, max_chars=max_chars)
                if len(text) < RENDER_BELOW and should_render(final):
                    doc = render_html(final, timeout=timeout)
                    if doc:
                        t2, x2 = html_to_text(doc, max_chars=max_chars)
                        if len(x2) > len(text):
                            title, text = t2 or title, x2
                            rec["rendered"] = True
                rec.update(title=title, text=text, kind="article" if len(text) >= 200 else "skipped")
                if rec["kind"] == "skipped":
                    rec["reason"] = f"正文太短（{len(text)} 字），可能是付费墙 / 需要 JS 渲染"
    except Exception as e:  # 网络、超时、解析——都只是「这条没抓到」
        rec.update(kind="error", reason=str(e)[:160])
        # 静态请求被挡（403 / 429 / 5xx，或连接被重置）→ 浏览器渲染再试一次。2026-11-18 头条 GPT-6.2 的官方发布页
        # openai.com 静态抓返回 403，退回去用了一条第三方推文；浏览器打开能读到全文。腾讯 hy.tencent.ai 返回 567，同样。
        if rec.get("kind") == "error" and host_of(url) not in TWEET_HOSTS and should_render(url):
            doc = render_html(url, timeout=timeout)
            if doc:
                title, text = html_to_text(doc, max_chars=max_chars)
                if len(text) >= 200:
                    rec.update(title=title, text=text, kind="article", rendered=True)
                    rec.pop("reason", None)
    _cache_put(url, rec)
    return rec


def main():
    ap = argparse.ArgumentParser(description="抓一条链接的正文（读原文）")
    ap.add_argument("url")
    ap.add_argument("--json", action="store_true", help="输出完整 JSON")
    ap.add_argument("--max-chars", type=int, default=6000)
    args = ap.parse_args()
    rec = fetch_text(args.url, max_chars=args.max_chars)
    if args.json:
        print(json.dumps(rec, ensure_ascii=False, indent=2))
    else:
        print(f"[{rec['kind']}] {rec.get('title') or ''} ← {rec.get('final_url')}" + (f"  ({rec.get('reason')})" if rec.get("reason") else ""))
        print(rec.get("text", ""))
    return 0


if __name__ == "__main__":
    sys.exit(main())
