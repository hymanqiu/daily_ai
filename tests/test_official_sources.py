# -*- coding: utf-8 -*-
"""源 2 扩充：官方信息源直取（scripts/fetch_newsletters.py 的 title_prefix / max_chars / html_index）、
fetch_article 的 gzip 解压、generate_brief 对单源上限的尊重、后台保存不丢细调字段。
全部离线：网络用假的，不联网、不需要密钥。
"""
import os, sys, tempfile
_HERE = os.path.dirname(os.path.abspath(__file__))
_ROOT = os.path.dirname(_HERE)
sys.path.insert(0, os.path.join(_ROOT, "scripts"))
os.chdir(_ROOT)
_TMP = os.path.join(tempfile.gettempdir(), "daily_ai_tests")
os.makedirs(_TMP, exist_ok=True)
os.environ["YOUTUBE_CACHE_PATH"] = os.path.join(_TMP, "yt_cache_test.json")
os.environ["ARTICLE_CACHE_DIR"] = os.path.join(_TMP, "article_cache_official")
os.environ["FETCH_RENDER"] = "0"   # 渲染兜底会真开浏览器、真联网
import io, re, json, gzip, types, datetime

sys.modules.setdefault("resend", types.ModuleType("resend"))

import fetch_newsletters as N
import fetch_article as F
import generate_brief as G
import admin as A

ok = fail = 0
def check(name, cond, extra=""):
    global ok, fail
    if cond: ok += 1; print(f"  ✓ {name}")
    else:    fail += 1; print(f"  ✗ {name}  {extra}")

def raises(fn, needle=""):
    try: fn()
    except Exception as e: return needle in str(e)
    return False

NOW = datetime.datetime(2026, 10, 6, 12, 0, tzinfo=datetime.timezone.utc)

# ─────────────────────────────────────────────────────────
print("1. parse_feed：按标题前缀挑选 / 排除，单篇上限可覆盖")
# ─────────────────────────────────────────────────────────
def item(title, body, when="Tue, 06 Oct 2026 06:00:00 GMT"):
    return (f"<item><title><![CDATA[{title}]]></title><link>https://x.test/{abs(hash(title))}</link>"
            f"<pubDate>{when}</pubDate><content:encoded><![CDATA[<p>{body}</p>]]></content:encoded></item>")
FEED = "<rss><channel>" + item("[AINews] Reflection Beam", "A" * 30000) + item("Inside-Out AI: Airbnb", "B" * 500) \
       + item("[AINews] not much happened", "C" * 100, "Sat, 03 Oct 2026 06:00:00 GMT") + "</channel></rss>"

all_items = N.parse_feed(FEED, 5, None, now=NOW)
check("不加过滤：三条都在", [i["title"] for i in all_items] == ["[AINews] Reflection Beam", "Inside-Out AI: Airbnb", "[AINews] not much happened"])
check("默认上限 CONTENT_MAX 仍生效", len(all_items[0]["content"]) == N.CONTENT_MAX + len(" …[截断]"))

only = N.parse_feed(FEED, 5, None, now=NOW, title_prefix="[AINews]")
check("title_prefix：只剩两条 AINews", [i["title"] for i in only] == ["[AINews] Reflection Beam", "[AINews] not much happened"])
excl = N.parse_feed(FEED, 5, None, now=NOW, title_exclude_prefix="[AINews]")
check("title_exclude_prefix：只剩访谈", [i["title"] for i in excl] == ["Inside-Out AI: Airbnb"])
wide = N.parse_feed(FEED, 5, None, now=NOW, title_prefix="[AINews]", max_chars=40000)
check("max_chars=40000：3 万字全文不再被截", len(wide[0]["content"]) == 30000 and "截断" not in wide[0]["content"])
narrow = N.parse_feed(FEED, 5, None, now=NOW, max_chars=100)
check("max_chars=100：短上限也生效", narrow[0]["content"].endswith("…[截断]") and len(narrow[0]["content"]) < 120)
fresh = N.parse_feed(FEED, 5, 30, now=NOW, title_prefix="[AINews]")
check("新鲜度过滤和前缀过滤叠加：只剩今天那条", [i["title"] for i in fresh] == ["[AINews] Reflection Beam"])
check("max_items 在过滤之后计数：max=1 拿到的是匹配的那条而不是 feed 第 1 条",
      [i["title"] for i in N.parse_feed(FEED, 1, None, now=NOW, title_exclude_prefix="[AINews]")] == ["Inside-Out AI: Airbnb"])

# fetch_rss 把 config 字段传下去
_orig_fetch = N.fetch
N.fetch = lambda url, timeout=25: FEED
src = {"name": "AINews", "url": "https://x.test/feed", "title_prefix": "[AINews]", "max_chars": 40000}
got = N.fetch_rss(src, 2, None)
check("fetch_rss 读 config 的 title_prefix / max_chars", len(got) == 2 and len(got[0]["content"]) == 30000)
check("fetch_rss 不配细调字段时行为不变", len(N.fetch_rss({"name": "LS", "url": "u"}, 5, None)) == 3)

# ─────────────────────────────────────────────────────────
print("\n2. parse_pub_date：兼容 claude.com 的 \"Jun 18, 2026\"")
# ─────────────────────────────────────────────────────────
d = N.parse_pub_date("Jun 18, 2026")
check("\"Jun 18, 2026\" → 2026-06-18 UTC", d is not None and (d.year, d.month, d.day) == (2026, 6, 18) and d.tzinfo is not None)
check("\"September 16, 2026\" 全称月份也行", N.parse_pub_date("September 16, 2026").day == 16)
check("ISO 带毫秒 Z", N.parse_pub_date("2026-10-02T23:01:00.000Z").hour == 23)
check("RFC822 不受影响", N.parse_pub_date("Tue, 06 Oct 2026 06:28:43 GMT").day == 6)
check("垃圾字符串 → None（调用方保留条目）", N.parse_pub_date("yesterday-ish") is None)

# ─────────────────────────────────────────────────────────
print("\n3. html_index：索引页抽链接 → 逐篇抓 → 按页面时间过滤排序")
# ─────────────────────────────────────────────────────────
def page(title, when, body, how="meta"):
    if how == "meta":
        date_tag = f'<meta property="article:published_time" content="{when}"/>'
    elif how == "jsonld":
        date_tag = f'<script type="application/ld+json">{{"datePublished": "{when}"}}</script>'
    else:
        date_tag = ""
    return (f'<html><head><title>{title} | Site</title><meta property="og:title" content="{title}"/>{date_tag}</head>'
            f'<body><nav><a href="/news/other">nav</a></nav><article><p>{body}</p><a href="https://ref.test/x">ref</a></article></body></html>')

INDEX = ('<html><body><a href="/news/old-pinned">old</a><a href="/news/fresh-one">f</a>'
         '<a href="/news/fresh-two">g</a><a href="/news/fresh-one">dup</a><a href="/news/no-date">n</a>'
         '<a href="/news/broken">b</a><a href="/about">x</a></body></html>')
PAGES = {
    "https://site.test/news": INDEX,
    "https://site.test/news/old-pinned": page("Old pinned", "2025-11-24T00:00:00.000Z", "old " * 100),
    "https://site.test/news/fresh-one": page("Fresh one", "2026-10-06T08:00:00.000Z", "one " * 100),
    "https://site.test/news/fresh-two": page("Fresh two", "Oct 5, 2026", "two " * 100, how="jsonld"),
    "https://site.test/news/no-date": page("No date", "", "nd " * 100, how="none"),
}
calls = []
def fake_fetch(url, timeout=25):
    calls.append(url)
    if url not in PAGES:
        import urllib.error
        raise urllib.error.HTTPError(url, 404, "nf", {}, None)
    return PAGES[url]
N.fetch = fake_fetch
SRC = {"name": "T", "method": "html_index", "url": "https://site.test/news", "link_pattern": r'href="(/news/[a-z-]+)"'}

got = N.fetch_html_index(SRC, 2, 48, now=NOW)
check("按时间降序取最新 2 篇，置顶的旧文被新鲜度过滤掉", [i["title"] for i in got] == ["Fresh one", "Fresh two"], [i["title"] for i in got])
check("link_base 缺省取索引页的 scheme://host", got[0]["url"] == "https://site.test/news/fresh-one")
check("页面 meta 的时间进了 published", got[0]["published"] == "2026-10-06T08:00:00.000Z")
check("JSON-LD 的 \"Oct 5, 2026\" 也解析到了", got[1]["published"] == "Oct 5, 2026")
check("正文来自 <article>，且保留原始链接", "one one" in got[0]["content"] and "[https://ref.test/x]" in got[0]["content"])
check("索引页去重 + 不匹配 pattern 的 /about 不抓", calls.count("https://site.test/news/fresh-one") == 1 and not any("about" in c for c in calls))
check("抓不到的文章页（404）跳过不炸", "https://site.test/news/broken" in calls)
check("没有 _dt 泄漏到输出", all("_dt" not in i for i in got))

got_all = N.fetch_html_index(SRC, 10, None, now=NOW)
check("不过滤时：无日期的条目保留并排最后", [i["title"] for i in got_all] == ["Fresh one", "Fresh two", "Old pinned", "No date"], [i["title"] for i in got_all])
got_cap = N.fetch_html_index(dict(SRC, max_chars=50), 1, None, now=NOW)
check("html_index 也吃 max_chars", got_cap[0]["content"].endswith("…[截断]"))
calls.clear()
N.fetch_html_index(dict(SRC, scan=2), 5, None, now=NOW)
check("scan=2：只翻前 2 篇", len([c for c in calls if "/news/" in c]) == 2)
check("link_base 可显式指定", N.fetch_html_index(dict(SRC, link_base="https://site.test/"), 1, None, now=NOW)[0]["url"].startswith("https://site.test/news/"))
check("METHODS 注册了 html_index", N.METHODS.get("html_index") is N.fetch_html_index)
got_rd = N.fetch_html_index(dict(SRC, require_date=True), 10, None, now=NOW)
check("require_date：没日期的页面（分类页）不收", "No date" not in [i["title"] for i in got_rd] and len(got_rd) == 3, [i["title"] for i in got_rd])
try:
    N.fetch_html_index(dict(SRC, link_pattern=r'href="(/gone/[a-z-]+)"'), 5, None, now=NOW); check("索引页匹配不到链接 → 抛错", False)
except ValueError as e:
    check("索引页匹配不到链接 → 抛错（说明 link_pattern 可能过期），不静默当成没更新", "link_pattern" in str(e), str(e))
N.fetch = _orig_fetch

# ─────────────────────────────────────────────────────────
print("\n3b. beehiiv_web：文章页的 datePublished 参与新鲜度过滤，没新文的日子不重复进料")
# ─────────────────────────────────────────────────────────
def bh_page(title, when, body):
    return (f'<html><head><meta property="og:title" content="{title}"/>'
            f'<script type="application/ld+json">{{"@type":"Article","datePublished":"{when}","dateModified":"{when}"}}</script></head>'
            f'<body><article><p>{body}</p></article></body></html>')
BH_HOME = '<html><body><script>window.__d={"posts":[{"slug":"newest-post"},{"slug":"yesterday-post"},{"slug":"old-post"},{"slug":"subscribe"}]}</script></body></html>'
BH_PAGES = {
    "https://bh.test/": BH_HOME,
    "https://bh.test/p/newest-post": bh_page("Newest", "2026-10-06T08:00:00.000Z", "new " * 50),
    "https://bh.test/p/yesterday-post": bh_page("Yesterday", "2026-10-05T14:57:44.566Z", "yd " * 50),
    "https://bh.test/p/old-post": bh_page("Old", "2026-10-01T10:00:00.000Z", "old " * 50),
}
bh_calls = []
def bh_fetch(url, timeout=25):
    bh_calls.append(url)
    return BH_PAGES[url]
N.fetch = bh_fetch
BH = {"name": "AI Valley", "method": "beehiiv_web", "url": "https://bh.test/", "post_base": "https://bh.test/p/"}
got = N.fetch_beehiiv_web(BH, 2, 30, now=NOW)
check("30h 窗口：只剩今天和昨天下午那篇", [i["title"] for i in got] == ["Newest", "Yesterday"], [i["title"] for i in got])
check("标题改用 og:title，published 来自 JSON-LD", got[1]["published"] == "2026-10-05T14:57:44.566Z")
check("subscribe 这种非文章 slug 不抓", not any("subscribe" in c for c in bh_calls))
bh_calls.clear()
got = N.fetch_beehiiv_web(BH, 2, 6, now=NOW)
check("6h 窗口：只剩今天那篇，没新文时 → 空（主流程会记「无更新」而不是重复喂旧文）", [i["title"] for i in got] == ["Newest"])
check("首页最新在前：碰到第一篇过期的就停，不再翻后面更旧的", "https://bh.test/p/old-post" not in bh_calls)
got = N.fetch_beehiiv_web(BH, 2, None, now=NOW)
check("不过滤时行为同以前：按首页顺序取 max_items 篇", [i["title"] for i in got] == ["Newest", "Yesterday"])
N.fetch = _orig_fetch

# ─────────────────────────────────────────────────────────
print("\n3c. 每个源可配 max_items，覆盖命令行 --max")
# ─────────────────────────────────────────────────────────
MAIN_SRC = io.open("scripts/fetch_newsletters.py", encoding="utf-8").read()
check("main() 把 src.max_items 传给取法（没配则用 --max）", 'int(src.get("max_items") or args.max)' in MAIN_SRC)
hn = next(c for c in cfg_all["web_newsletters"] if c["name"] == "Hacker News") if (cfg_all := json.load(io.open("config/sources.json", encoding="utf-8"))) else None
check("Hacker News 配了 max_items≥10（一天几十条，2 条不够）", hn and hn.get("max_items", 0) >= 10 and hn["enabled"])
sw = next(c for c in cfg_all["web_newsletters"] if c["name"] == "Simon Willison")
check("Simon Willison 已启用并配 max_items", sw["enabled"] and sw.get("max_items", 0) >= 3)
check("admin 的整数字段包含 max_items", "max_items" in A.OPTIONAL_INT_FIELDS and "'max_items'" in A.PAGE_HTML)

# ─────────────────────────────────────────────────────────
print("\n4. fetch_article：CDN 强制 gzip 的页面能解出正文")
# ─────────────────────────────────────────────────────────
HTML = "<html><head><title>Gemini</title></head><body><article>" + "".join(f"<p>Paragraph number {i} of the DeepMind post with enough words to count.</p>" for i in range(20)) + "</article></body></html>"
GZ = gzip.compress(HTML.encode("utf-8"))
check("_decompress：按响应头 gzip 解压", F._decompress(GZ, "gzip") == HTML.encode())
check("_decompress：没有响应头但有 gzip 魔数也解压", F._decompress(GZ, None) == HTML.encode())
check("_decompress：普通字节原样返回", F._decompress(HTML.encode(), None) == HTML.encode())
check("_decompress：声称 gzip 但解不开 → 原样返回不抛", F._decompress(b"not gzip", "gzip") == b"not gzip")
import zlib
check("_decompress：deflate（zlib 封装）", F._decompress(zlib.compress(b"abc"), "deflate") == b"abc")
check("_decompress：deflate（裸）", F._decompress(zlib.compress(b"abc")[2:-4], "deflate") == b"abc")

class _Resp:
    def __init__(self, body, headers):
        self._b, self.headers = body, headers
    def read(self, n=-1): return self._b
    def geturl(self): return "https://deepmind.test/blog/x"
    def __enter__(self): return self
    def __exit__(self, *a): return False
class _Headers(dict):
    def get_content_charset(self): return "utf-8"
import urllib.request
_orig_open = urllib.request.urlopen
urllib.request.urlopen = lambda req, timeout=15: _Resp(GZ, _Headers({"Content-Type": "text/html", "Content-Encoding": "gzip"}))
final, ctype, body = F._get("https://deepmind.test/blog/x")
check("_get：gzip 响应解码成 HTML", body.startswith("<html>") and "Paragraph number 3" in body)
rec = F.fetch_text("https://deepmind.test/blog/x")
check("fetch_text：抽到正文（之前是乱码 → 正文太短被跳过）", rec["kind"] == "article" and "Paragraph number 3" in rec["text"], rec)
urllib.request.urlopen = _orig_open

# ─────────────────────────────────────────────────────────
print("\n5. generate_brief.fetch_source2_text：尊重单源 max_chars，空源和「无更新」不进 prompt")
# ─────────────────────────────────────────────────────────
import subprocess
FAKE_OUT = {"generatedAt": "x", "lookbackHours": 30, "newsletters": [
    {"name": "AINews", "method": "rss", "url": "u", "max_chars": 40000,
     "items": [{"title": "[AINews] big day", "url": "https://a.test/1", "published": "", "content": "X" * 30000}]},
    {"name": "Latent Space", "method": "rss", "url": "u", "items": []},
    {"name": "OpenAI News", "method": "rss", "url": "u",
     "items": [{"title": "Dots", "url": "https://openai.test/dots", "published": "", "content": "Y" * 20000}]},
], "errors": ["Latent Space: 近 30h 内无更新（已跳过）", "No Priors: 近 30h 内无更新（已跳过）", "AI Valley: HTTPError: 503"]}
_orig_run = subprocess.run
def fake_run(*a, **k):
    return types.SimpleNamespace(stdout=json.dumps(FAKE_OUT), returncode=0)
subprocess.run = fake_run
txt = G.fetch_source2_text()
subprocess.run = _orig_run
check("AINews 按自己的 max_chars=40000 放行 3 万字", "X" * 30000 in txt)
check("没配 max_chars 的源仍按 NEWSLETTER_CHARS 截", ("Y" * G.NEWSLETTER_CHARS) in txt and ("Y" * (G.NEWSLETTER_CHARS + 1)) not in txt)
check("空源不出现", "NEWSLETTER: Latent Space" not in txt)
check("「无更新」不算失败，不进 prompt", "无更新" not in txt)
check("真正的抓取错误仍告诉模型", "AI Valley: HTTPError: 503" in txt)

# ─────────────────────────────────────────────────────────
print("\n6. config/sources.json：每条订阅源字段合法，覆盖了官方源")
# ─────────────────────────────────────────────────────────
cfg = json.load(io.open("config/sources.json", encoding="utf-8"))
chans = cfg["web_newsletters"]
names = [c["name"] for c in chans]
check("method 都是脚本支持的", all(c.get("method") in N.METHODS for c in chans), [c["name"] for c in chans if c.get("method") not in N.METHODS])
check("html_index 的源都带 link_pattern 且正则有分组", all(re.compile(c["link_pattern"]).groups >= 1 for c in chans if c["method"] == "html_index"))
check("名字不重复", len(names) == len(set(names)))
for must in ("OpenAI News", "Anthropic News", "Anthropic Engineering", "Claude Blog", "Hugging Face Blog", "Google DeepMind Blog", "Import AI"):
    check(f"  官方/高信号源已配置：{must}", must in names and next(c for c in chans if c["name"] == must).get("enabled", True))
ainews = next(c for c in chans if c["name"] == "AINews")
check("AINews 走 Latent Space feed + 前缀 + 4 万字上限", ainews["url"] == "https://www.latent.space/feed" and ainews["title_prefix"] == "[AINews]" and ainews["max_chars"] >= 30000)
ls = next(c for c in chans if c["name"] == "Latent Space")
check("Latent Space 排除 [AINews] 避免重复", ls.get("title_exclude_prefix") == "[AINews]")
smol = [c for c in chans if "smol.ai" in c["url"]]
check("news.smol.ai 旧 feed 已禁用", smol and not smol[0].get("enabled", True))
check("max_chars / scan 是正整数", all(isinstance(c[k], int) and c[k] > 0 for c in chans for k in ("max_chars", "scan") if k in c))

# ─────────────────────────────────────────────────────────
print("\n7. admin.py 保存：细调字段原样保留并校验")
# ─────────────────────────────────────────────────────────
check("VALID_METHODS 与 fetch_newsletters.METHODS 一致", set(A.VALID_METHODS) == set(N.METHODS))
base = {"deliveryTime": "18:30", "lookbackHours": 30, "groupEnabled": {}, "gmail_senders": [], "youtube_channels": []}
def save(chs):
    return A._validate_and_normalize(dict(base, web_newsletters=chs), cfg)
out = save(chans)
check("把当前配置原样保存一遍：细调字段一个不丢", all(
    all(c.get(k) == o.get(k) for k in ("title_prefix", "title_exclude_prefix", "max_chars", "max_items", "link_pattern", "link_base", "scan", "post_base"))
    for c, o in zip(chans, out["web_newsletters"])))
check("后台表单里没有的字段（require_date / date_pattern / keywords）保存时从原配置带过来，不被抹掉",
      all(c.get(k) == o.get(k) for c, o in zip(chans, out["web_newsletters"]) for k in A.PASSTHROUGH_FIELDS)
      and any(o.get("require_date") for o in out["web_newsletters"]) and any(o.get("date_pattern") for o in out["web_newsletters"])
      and all(o.get(k) == c.get(k) for c, o in zip(chans, save([{k: v for k, v in c.items() if k not in A.PASSTHROUGH_FIELDS} for c in chans])["web_newsletters"]) for k in A.PASSTHROUGH_FIELDS))
check("html_index 没填 link_pattern → 拒绝",
      raises(lambda: save([{"name": "A", "method": "html_index", "url": "https://a.test/"}]), "link_pattern"))
check("link_pattern 没有分组 → 拒绝",
      raises(lambda: save([{"name": "A", "method": "html_index", "url": "https://a.test/", "link_pattern": "href=/news/"}]), "分组"))
check("max_chars 不是正整数 → 拒绝",
      raises(lambda: save([{"name": "A", "method": "rss", "url": "https://a.test/", "max_chars": "lots"}]), "正整数"))
check("link_base 不是 http(s) → 拒绝",
      raises(lambda: save([{"name": "A", "method": "html_index", "url": "https://a.test/", "link_pattern": "(x)", "link_base": "a.test"}]), "http"))
ok_out = save([{"name": "A", "method": "rss", "url": "https://a.test/", "max_chars": "40000", "title_prefix": "[AINews]", "bogus": 1}])
check("合法值：字符串数字转 int，不认识的键丢掉", ok_out["web_newsletters"][0]["max_chars"] == 40000 and ok_out["web_newsletters"][0]["title_prefix"] == "[AINews]" and "bogus" not in ok_out["web_newsletters"][0])
check("后台页面有 html_index 选项和高级字段输入框", 'value="html_index"' in A.PAGE_HTML and "c_extra" in A.PAGE_HTML and "parseExtra" in A.PAGE_HTML)


# ─────────────────────────────────────────────────────────
print("\n新增源（2026-11-12）：Techmeme 全天列表、只有日期的发布时间、date_pattern")
# ─────────────────────────────────────────────────────────
def row(t, cite, url, title):
    return (f'<tr class="ritem"><td>{t} &nbsp;&bull;</td><td><div class="rshr" id="s0" twurl="https://twitter.com/Techmeme/status/1"></div>'
            f'<cite>{cite}:</cite>&nbsp; <a href="{url}">{title}</a></td></tr>\n')
RIVER = ('<DIV ID="countercol">\n<H2>November 12, 2026</H2>\n<TABLE>\n'
         + row("7:05 AM", 'Jess W / <A HREF="https://www.theverge.com/">The Verge</A>', "https://www.theverge.com/a?x=1&amp;y=2", "Google launches an AI platform")
         + row("6:20 AM", '<A HREF="https://www.bloomberg.com/">Bloomberg</A>', "https://www.bloomberg.com/b", "Nintendo sold 5.2M copies of a remake")
         + row("12:10 AM", "Reuters", "https://www.reuters.com/c", "Chinese firms rent Nvidia compute overseas")
         + '</TABLE>\n<H2>November 11, 2026</H2>\n<TABLE>\n'
         + row("11:30 PM", "WSJ", "https://www.wsj.com/d", "OpenAI &ldquo;weighs&rdquo; a new chip deal")
         + row("9:00 AM", "FT", "https://www.ft.com/e", "Anthropic IPO draws orders")
         + '<tr class="ritem"><td>8:00 AM</td><td>坏掉的一行，没有链接</td></tr>\n'
         + row("7:00 AM", "Axios", "/relative/f", "AI chips story with a relative link")
         + '</TABLE>\n')
R_NOW = datetime.datetime(2026, 11, 12, 16, 0, tzinfo=datetime.timezone.utc)      # 美东 11:00
rows = N.parse_river(RIVER, 99, None, now=R_NOW)
check("按标题关键词只留 AI / 芯片相关（任天堂那条不要）；坏行、相对链接跳过", [r[1][:6] for r in rows] == ["Google", "Chines", "OpenAI", "Anthro"], [r[1] for r in rows])
check("时间按美东换算、新的在前；链接里的 &amp; 还原；作者 / 媒体去掉标签和冒号",
      rows[0][0].astimezone(datetime.timezone.utc).hour == 12 and rows[0][3] == "https://www.theverge.com/a?x=1&y=2" and rows[0][2] == "Jess W / The Verge"
      and rows[2][0].astimezone(datetime.timezone.utc).strftime("%d %H") == "12 04")
check("回看窗口：30 小时内的留下、更早的不要", [r[1][:6] for r in N.parse_river(RIVER, 99, 30, now=R_NOW)] == ["Google", "Chines", "OpenAI", "Anthro"]
      and [r[1][:6] for r in N.parse_river(RIVER, 99, 14, now=R_NOW)] == ["Google", "Chines", "OpenAI"])
check("max_items 取最新的几条；keywords 可在配置里改", len(N.parse_river(RIVER, 2, None, now=R_NOW)) == 2
      and [r[1][:8] for r in N.parse_river(RIVER, 9, None, now=R_NOW, keywords="Nintendo")] == ["Nintendo"])
N.fetch = lambda url, timeout=25: RIVER
got = N.fetch_techmeme_river({"name": "Techmeme", "url": "https://www.techmeme.com/river", "max_chars": 16000}, 40, 30, now=R_NOW)
check("合成一条素材：每行「- 标题（媒体）[原始链接]」，链接逐字可用", len(got) == 1 and "（4 条）" in got[0]["title"]
      and "- Google launches an AI platform（Jess W / The Verge）[https://www.theverge.com/a?x=1&y=2]" in got[0]["content"]
      and got[0]["url"] == "https://www.techmeme.com/river" and N.parse_pub_date(got[0]["published"]) is not None, got)
check("窗口内没有对得上的头条 → 空列表（算「无更新」，不算失败）", N.fetch_techmeme_river({"url": "u", "keywords": "zzzz"}, 40, 30, now=R_NOW) == [])
N.fetch = lambda url, timeout=25: "<html><body>改版了</body></html>"
try:
    N.fetch_techmeme_river({"url": "https://www.techmeme.com/river"}, 40, 30, now=R_NOW); check("页面改版、一行都解析不出 → 抛错", False)
except ValueError as e:
    check("页面改版、一行都解析不出 → 抛错", "页面结构" in str(e))
check("METHODS 里注册了 techmeme_river", N.METHODS.get("techmeme_river") is N.fetch_techmeme_river)

D_NOW = datetime.datetime(2026, 11, 10, 16, 0, tzinfo=datetime.timezone.utc)
DPAGES = {"https://m.test/blog": '<a href="/blog/day-only">a</a><a href="/blog/two-days">b</a><a href="/blog/timed">c</a>',
          "https://m.test/blog/day-only": page("Day only", "2026-11-09T00:00:00.000Z", "x " * 100),
          "https://m.test/blog/two-days": page("Two days", "2026-11-08T00:00:00.000Z", "y " * 100),
          "https://m.test/blog/timed": page("Timed", "2026-11-09T09:00:00.000Z", "z " * 100)}
N.fetch = lambda url, timeout=25: DPAGES[url]
got = N.fetch_html_index({"url": "https://m.test/blog", "link_pattern": r'href="(/blog/[a-z-]+)"', "require_date": True}, 9, 30, now=D_NOW)
check("只有日期的发布时间按当天最后一刻算：昨天发的今天还能进，前天的不进；带时刻的照旧按时刻算",
      [g["title"] for g in got] == ["Day only"], [g["title"] for g in got])
DS = {"https://d.test/news": '<a href="/news/news261110">a</a><a href="/news/news261017">b</a>',
      "https://d.test/news/news261110": page("V5 发布", "", "n " * 100, how="none"),
      "https://d.test/news/news261017": page("V4.1", "", "o " * 100, how="none")}
N.fetch = lambda url, timeout=25: DS[url]
dsrc = {"url": "https://d.test/news", "link_pattern": r'href="(/news/news[0-9]+)"', "require_date": True, "date_pattern": r"/news/news(\d{2})(\d{2})(\d{2})"}
got = N.fetch_html_index(dsrc, 9, 30, now=D_NOW)
check("date_pattern（3 个分组 = 年月日）：页面没有时间时从链接里取，过期的滤掉", [(g["title"], g["published"]) for g in got] == [("V5 发布", "2026-11-10")], got)
check("date_pattern（1 个分组）：从页面文字里取日期", N._date_by_pattern(r"([A-Z][a-z]+ \d{1,2}, 20\d{2})", "https://x.test/a", "<p>Posted <b>April 8, 2026</b></p>") == "April 8, 2026"
      and N._date_by_pattern(r"(\d{4}-\d{2}-\d{2})", "https://x.test/a", "<p>none</p>") == "")
N.fetch = _orig_fetch
import pipeline_v2 as _P
check("Techmeme 的页面算聚合页，不当一手链接；原始报道算", not _P.is_primary("https://www.techmeme.com/river") and _P.is_primary("https://www.theverge.com/a"))
_cfg = json.load(open(os.path.join(_ROOT, "config", "sources.json"), encoding="utf-8"))["web_newsletters"]
_by = {n["name"]: n for n in _cfg}
check("配置里有四个新源，method 都认识，html_index 的正则能编译",
      all(k in _by and _by[k]["enabled"] and _by[k]["method"] in N.METHODS for k in ("Techmeme", "Meta AI", "DeepSeek", "Microsoft Blog"))
      and all(re.compile(n[f]) for n in _cfg for f in ("link_pattern", "date_pattern") if n.get(f)))

_kw = re.compile(N.TECHMEME_KEYWORDS, re.I)
check("Techmeme 关键词（2026-11-16）：对华 / 监管 / 人物的头条不带 AI、芯片字样也留下；无关的照旧不要",
      all(_kw.search(t) for t in ("Scott Bessent says Treasury favored putting Megaspeed on the entity list",
                                  "Jensen Huang has agreed to testify under oath to Congress",
                                  "SMIC reports Q3 revenue up 34% YoY", "Beijing says the US should stop fabricating a spy narrative"))
      and not _kw.search("Nintendo sold 5.2M copies of a remake") and not _kw.search("Kalshi ends an advisory contract"))
check("配置里有两个新闻源（2026-11-16）：TechCrunch AI、SCMP Tech，走 rss",
      all(k in _by and _by[k]["enabled"] and _by[k]["method"] == "rss" for k in ("TechCrunch AI", "SCMP Tech")))

print(f"\n{ok} passed, {fail} failed")
sys.exit(1 if fail else 0)
