# -*- coding: utf-8 -*-
"""新闻视频第二步（capture_shots.py）· 抓画面的编排与回退链。

全部离线：用假的抓取器代替 Playwright，验证「推文 → og → 卡片」「网页 → og → 卡片」回退顺序、
回填字段、章节编号、卡片 HTML 的转义与类型，以及推文 id / og:image 解析。不联网、不需要密钥。
"""

import os, sys, json, io, copy, tempfile, re
_HERE = os.path.dirname(os.path.abspath(__file__))
_ROOT = os.path.dirname(_HERE)
sys.path.insert(0, os.path.join(_ROOT, "scripts"))
os.chdir(_ROOT)

import capture_shots as C

ok = fail = 0
def check(name, cond, extra=""):
    global ok, fail
    if cond: ok += 1; print(f"  ✓ {name}")
    else:    fail += 1; print(f"  ✗ {name}  {extra}")

TMP = tempfile.mkdtemp(prefix="daily_ai_capture_")
TWEET = "https://x.com/OpenAI/status/1843221234567890123"
BLOG = "https://www.anthropic.com/news/cyber-verification-program"
SL = {
    "date": "2026-10-07", "headline": "开源追平前沿 <b>安全</b>成了主战场",
    "stories": [{"id": "s1", "url": TWEET, "title": "OpenAI 发了推", "source": "X"},
                {"id": "s2", "url": BLOG, "title": "Anthropic 三档准入", "source": "Blog"}],
    "shots": [
        {"id": 1, "kind": "take", "narration": "我更关心验证 <script>alert(1)</script>"},
        {"id": 2, "kind": "chapter", "story": "s1", "label": "第一件事"},
        {"id": 3, "kind": "screenshot", "story": "s1", "narration": "x"},
        {"id": 4, "kind": "number", "story": "s1", "number": "12.9万", "label": "个漏洞"},
        {"id": 5, "kind": "chapter", "story": "s2", "label": "第二件事"},
        {"id": 6, "kind": "screenshot", "story": "s2", "narration": "x"},
        {"id": 7, "kind": "quote", "story": "s2", "quote": "红队档仅向组织开放"},
        {"id": 8, "kind": "outro", "narration": "明天见"},
    ],
}

class Fake:
    """假抓取器：按 behave 决定每种方法成功还是抛错；成功时真的落一个文件。"""
    def __init__(self, behave):
        self.behave, self.calls = behave, []
    def _do(self, name, out_png, kind, h):
        self.calls.append(name)
        if not self.behave.get(name, True):
            raise RuntimeError(f"{name} boom")
        open(out_png, "wb").write(b"png")
        return kind, h
    def render_card(self, shot, story, out_png): return self._do("card", out_png, "card", 1080)
    def capture_page(self, url, out_png):        return self._do("page", out_png, "page", 2400)
    def capture_tweet(self, url, out_png, story): return self._do("tweet", out_png, "tweet", 1080)
    def capture_og(self, url, out_png, story):    return self._do("og", out_png, "og", 1080)

print("1. 推文 id / og:image / 日期解析")
check("x.com status → id", C.tweet_id(TWEET) == "1843221234567890123")
check("twitter.com 也认", C.tweet_id("https://twitter.com/a/status/123456?s=20") == "123456")
check("非推文 → 空", C.tweet_id(BLOG) == "" and C.tweet_id("https://x.com/OpenAI") == "")
doc = '<html><head><meta property="og:image" content="/img/cover.png?x=1&amp;y=2"></head></html>'
check("og:image 相对路径补全 + 反转义", C.og_image(doc, "https://a.com/p/q") == "https://a.com/img/cover.png?x=1&y=2")
doc2 = '<meta content="https://b.com/t.jpg" name="twitter:image">'
check("content 在前的写法也认", C.og_image(doc2, "https://b.com/") == "https://b.com/t.jpg")
check("没有 og → 空", C.og_image("<html></html>", "https://a.com") == "")
check("日期显示带星期", C.date_display("2026-10-07") == "2026.10.07 · 周三")

print("2. 镜头 → 抓取方式")
stories = {s["id"]: s for s in SL["stories"]}
check("推文 → tweet", C.plan_for(SL["shots"][2], stories) == ("tweet", TWEET))
check("网页 → page", C.plan_for(SL["shots"][5], stories) == ("page", BLOG))
check("卡片类 → card", C.plan_for(SL["shots"][0], stories)[0] == "card" and C.plan_for(SL["shots"][3], stories)[0] == "card")
check("截图镜头没有 story → card", C.plan_for({"kind": "screenshot"}, stories)[0] == "card")

print("3. 全部成功：回填字段 + 章节编号")
sl = copy.deepcopy(SL); f = Fake({})
n = C.capture_all(sl, TMP, f, log=lambda m: None)
check("没有失败", n == 0)
check("每镜都有 image 文件名", all(s.get("image") == f"shot_{s['id']:02d}.png" for s in sl["shots"]))
check("推文镜 image_kind=tweet、网页镜=page 且带高度", sl["shots"][2]["image_kind"] == "tweet"
      and sl["shots"][5]["image_kind"] == "page" and sl["shots"][5]["image_h"] == 2400)
check("截图镜记 host", sl["shots"][5]["host"] == "anthropic.com" and sl["shots"][2]["host"] == "x.com")
check("章节编号 1/2、2/2", (sl["shots"][1]["n"], sl["shots"][1]["total"], sl["shots"][4]["n"]) == (1, 2, 2))
check("文件真的落盘", os.path.exists(os.path.join(TMP, "shot_06.png")))
check("顺手渲染片头卡并登记", sl.get("intro_image") == C.INTRO_NAME and os.path.exists(os.path.join(TMP, C.INTRO_NAME)))

print("4. 回退链：推文→og→卡片，网页→og→卡片")
sl = copy.deepcopy(SL); f = Fake({"tweet": False, "page": False})
C.capture_all(sl, TMP, f, log=lambda m: None)
check("推文失败 → og", sl["shots"][2]["image_kind"] == "og")
check("网页失败 → og", sl["shots"][5]["image_kind"] == "og")
sl = copy.deepcopy(SL); f = Fake({"tweet": False, "page": False, "og": False})
C.capture_all(sl, TMP, f, log=lambda m: None)
check("og 也失败 → 标题卡", sl["shots"][2]["image_kind"] == "card" and sl["shots"][5]["image_kind"] == "card")
sl = copy.deepcopy(SL); f = Fake({"tweet": False, "page": False, "og": False, "card": False})
n = C.capture_all(sl, TMP, f, log=lambda m: None)
check("全失败 → 计数且不写 image", n == 8 and all("image" not in s for s in sl["shots"]))

print("5. --only 与 --cards-only")
sl = copy.deepcopy(SL); f = Fake({})
C.capture_all(sl, TMP, f, only={3}, log=lambda m: None)
check("only 只抓指定镜头", "image" in sl["shots"][2] and "image" not in sl["shots"][5] and f.calls == ["tweet"])
sl = copy.deepcopy(SL); f = Fake({})
C.capture_all(sl, TMP, f, cards_only=True, log=lambda m: None)
check("cards-only 不联网，截图镜也出标题卡", "tweet" not in f.calls and "page" not in f.calls
      and sl["shots"][2]["image_kind"] == "card")

print("6. 卡片 HTML：类型、转义、品牌、来源行")
ctx = {"brand": "NeuronX", "product": "一手 AI 日报", "tagline": "一手信息，打破焦虑", "site": "yishou.neuronxlab.com",
       "date": "2026.10.07 · 周三", "headline": SL["headline"], "neuron": ""}
tpl = open(os.path.join(_ROOT, "templates", "video_card.html"), encoding="utf-8").read()
h = C.card_html(SL["shots"][0], None, ctx, tpl)
check("take 卡：body class + 转义脚本", 'class="take"' in h and "<script>" not in h and "&lt;script&gt;" in h)
h = C.card_html(dict(SL["shots"][1], n=1, total=2), stories["s1"], ctx, tpl)
check("章节卡：01 / 02 + 标题 + 来源", "01<span>/ 02</span>" in h and "第一件事" in h and "x.com" in h)
h = C.card_html(SL["shots"][3], stories["s1"], ctx, tpl)
check("数字卡：数字与说明", "12.9万" in h and "个漏洞" in h and 'class="number"' in h)
h = C.card_html(SL["shots"][6], stories["s2"], ctx, tpl)
check("引语卡：引语 + anthropic.com", "红队档仅向组织开放" in h and "anthropic.com" in h)
h = C.card_html(SL["shots"][7], None, ctx, tpl)
check("收尾卡：网址 + 口号", "yishou.neuronxlab.com" in h and "一手信息，打破焦虑" in h)
h = C.card_html(SL["shots"][2], stories["s2"], ctx, tpl)
check("截图兜底 → 标题卡", 'class="title"' in h and "Anthropic 三档准入" in h)
h = C.card_html({"kind": "image", "image_kind": "og", "img": "https://b.com/t.jpg"}, stories["s2"], ctx, tpl)
check("图片卡：模糊底图 + 主图", 'class="image"' in h and "background-image:url(&quot;https://b.com/t.jpg&quot;)" in h and '<img class="" src="https://b.com/t.jpg">' in h)
h = C.card_html({"kind": "image", "image_kind": "tweet", "img": "data:image/png;base64,AA"}, stories["s1"], ctx, tpl)
check("推文卡：不加模糊底图", 'class="bg"' not in h and 'class="tweet"' in h)
evil = 'https://b.com/t.jpg")</div><script>alert(1)</script><div x="'
h = C.card_html({"kind": "image", "image_kind": "og", "img": evil}, stories["s2"], ctx, tpl)
check("og:image 地址里的引号 / 标签被转义，模板不被破坏", "<script>" not in h and "&quot;" in h and "&lt;script&gt;" in h)
try:
    C.card_html({"kind": "image", "image_kind": "og", "img": "javascript:alert(1)"}, stories["s2"], ctx, tpl)
    check("非 http(s) 的图片地址被拒绝", False)
except ValueError:
    check("非 http(s) 的图片地址被拒绝", True)
check("模板没有残留占位符", not re.search(r"\{\{[A-Z]+\}\}", h))
check("headline 里的标签被转义", "&lt;b&gt;" in C.card_html({"kind": "hook"}, None, ctx, tpl))

print("7. 隐私：cookie 只拒绝不接受；拦截页不绕过")
check("拒绝按钮清单不含 Accept", not any("accept" in t.lower() or "同意" in t for t in C.REJECT_TEXTS))
check("人机验证页标题被识别", C.BLOCK_TITLES.search("Just a moment...") and C.BLOCK_TITLES.search("Attention Required! | Cloudflare"))
check("隐藏 CSS 覆盖 cookie / consent", "cookie" in C.HIDE_CSS and "consent" in C.HIDE_CSS)
check("整页截图前把 fixed / sticky 放回文档流", "fixed" in C.UNSTICK_JS and "sticky" in C.UNSTICK_JS and "absolute" in C.UNSTICK_JS)

print(f"\n{ok} passed, {fail} failed")
sys.exit(1 if fail else 0)
