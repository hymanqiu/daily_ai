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
check("顺手渲染封面并登记 cover_image，但默认不进时间轴（冷开场）",
      sl.get("cover_image") == C.INTRO_NAME and "intro_image" not in sl and os.path.exists(os.path.join(TMP, C.INTRO_NAME)))
os.environ["VIDEO_INTRO_SEC"] = "2.5"
sl2 = copy.deepcopy(SL); sl2["intro_image"] = "stale.png"
C.capture_all(sl2, TMP, Fake({}), log=lambda m: None)
check("设了 VIDEO_INTRO_SEC>0 才把封面放进时间轴当片头", sl2.get("intro_image") == C.INTRO_NAME)
del os.environ["VIDEO_INTRO_SEC"]
sl3 = copy.deepcopy(SL); sl3["intro_image"] = "stale.png"
C.capture_all(sl3, TMP, Fake({}), log=lambda m: None)
check("没设就清掉旧分镜里残留的 intro_image", "intro_image" not in sl3)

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
ctx = {"brand": "NeuronX", "product": "一手 AI 日报", "site": "yishou.neuronxlab.com",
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
check("收尾卡：网址 + 栏目名，没有口号", "yishou.neuronxlab.com" in h and "一手 AI 日报" in h and "打破焦虑" not in h)
h = C.card_html(SL["shots"][2], stories["s2"], ctx, tpl)
check("截图兜底 → 标题卡", 'class="title"' in h and "Anthropic 三档准入" in h)
check("图片卡 / 底图卡已经不存在：推文 / og / 配图存原图，外框与模糊底在合成时做", ".image" not in tpl and ".bgfull" not in tpl)
try:
    C.raw_image_html("javascript:alert(1)")
    check("非 http(s) 的原图地址被拒绝", False)
except ValueError:
    check("非 http(s) 的原图地址被拒绝", True)
evil = 'https://b.com/t.jpg")</div><script>alert(1)</script><div x="'
check("og:image 地址里的引号 / 标签被转义，原图页不被破坏", "<script>" not in C.raw_image_html(evil) and "&lt;script&gt;" in C.raw_image_html(evil))
check("模板没有残留占位符", not re.search(r"\{\{[A-Z]+\}\}", h))
check("headline 里的标签被转义", "&lt;b&gt;" in C.card_html({"kind": "hook"}, None, ctx, tpl))
ctx_h = dict(ctx, cover_title="扩散模型提速到每秒 1068 词", agenda=["DeepSeek 开源推理框架", "谷歌改进智能体"])
h = C.card_html({"kind": "hook", "number": "1068", "label": "词元每秒"}, None, ctx_h, tpl)
check("开场卡：大数字 + 说明 + 目录条", 'class="n' in h and "1068" in h and "词元每秒" in h and 'class="agenda"' in h and "DeepSeek 开源推理框架" in h)
h = C.card_html({"kind": "hook"}, None, ctx_h, tpl)
check("build_ctx 的目录条不含头条（第一件）", C.build_ctx(SL)["agenda"] == [x["label"] for x in SL["shots"] if x["kind"] == "chapter"][1:])
check("开场卡没给数字 → 封面标题（不再用整期长标题）", "扩散模型提速到每秒 1068 词" in h and 'class="n' not in h)
h = C.card_html({"kind": "hook", "cover": True, "number": "1068", "label": "x"}, None, ctx_h, tpl)
check("封面：只有封面标题，没有目录条", "扩散模型提速到每秒 1068 词" in h and 'class="agenda"' not in h)
check("没有 cover_title → 回退 headline", "&lt;b&gt;" in C.card_html({"kind": "hook"}, None, ctx, tpl))

print("6b. 视频素材解析（假数据，不联网）")
TWV = {"mediaDetails": [
          {"type": "photo", "media_url_https": "https://pbs.twimg.com/media/AAA.jpg"},
          {"type": "video", "media_url_https": "https://pbs.twimg.com/ext_tw_video_thumb/1/pu/img/c.jpg",
           "video_info": {"duration_millis": 24500, "variants": [
               {"content_type": "application/x-mpegURL", "url": "https://video.twimg.com/a.m3u8"},
               {"bitrate": 832000, "content_type": "video/mp4", "url": "https://video.twimg.com/a_832.mp4"},
               {"bitrate": 2176000, "content_type": "video/mp4", "url": "https://video.twimg.com/a_2176.mp4"},
               {"bitrate": 288000, "content_type": "video/mp4", "url": "https://video.twimg.com/a_288.mp4"}]}}],
       "quoted_tweet": {"mediaDetails": [{"type": "animated_gif", "video_info": {"variants": [
           {"bitrate": 0, "content_type": "video/mp4", "url": "https://video.twimg.com/gif.mp4"}]}}]}}
tv = C.tweet_video_urls(TWV)
check("推文视频：取最高码率的 mp4（跳过 m3u8），带时长；被引用推文的 gif 也收", tv == [{"url": "https://video.twimg.com/a_2176.mp4", "dur_sec": 24.5},
      {"url": "https://video.twimg.com/gif.mp4", "dur_sec": 0.0}], tv)
check("推文视频：封面图仍走图片那条路", C.tweet_media_urls(TWV)[0].startswith("https://pbs.twimg.com/media/AAA.jpg"))
check("推文视频：空 / 非字典不报错", C.tweet_video_urls({}) == [] and C.tweet_video_urls(None) == [])
VHTML = '''<html><head><meta property="og:video" content="https://cdn.a.com/demo.mp4">
<meta property="og:video:secure_url" content="https://cdn.a.com/demo.mp4">
<meta property="og:video" content="https://www.youtube.com/embed/xyz"></head><body>
<video src="/media/intro.webm" poster="/p.jpg"></video>
<video controls><source src="https://cdn.a.com/clip2.mp4" type="video/mp4"><source src="javascript:alert(1)"></video>
<video src="https://player.vimeo.com/video/1"></video></body></html>'''
av = C.article_videos(VHTML, "https://a.com/post")
check("文章视频：og:video + <video src> + <source src>，去重、补绝对地址、跳过 YouTube / Vimeo 播放器页与非 http(s)",
      av == ["https://cdn.a.com/demo.mp4", "https://a.com/media/intro.webm", "https://cdn.a.com/clip2.mp4"], av)
check("文章视频：空文档不报错、最多 limit 条", C.article_videos("", "https://a.com/") == [] and len(C.article_videos(VHTML, "https://a.com/", limit=1)) == 1)
check("YouTube 片段默认关（VIDEO_YT_CLIPS=1 才开）", C.is_youtube("https://youtu.be/x") and C.is_youtube("https://www.youtube.com/watch?v=1")
      and not C.is_youtube("https://a.com/x") and not C.yt_clips_enabled())
_env = os.environ.pop("VIDEO_YT_CLIPS", None)
try:
    C.youtube_clip("https://youtu.be/x", os.path.join(TMP, "yt.mp4"))
    check("开关关着时 youtube_clip 直接拒绝、不碰网络", False)
except RuntimeError as e:
    check("开关关着时 youtube_clip 直接拒绝、不碰网络", "VIDEO_YT_CLIPS" in str(e))
os.environ["VIDEO_YT_CLIPS"] = "1"
check("开关打开后才算启用", C.yt_clips_enabled())
os.environ.pop("VIDEO_YT_CLIPS", None)
if _env is not None: os.environ["VIDEO_YT_CLIPS"] = _env
try:
    C.fetch_video_clip("https://cdn.a.com/long.mp4", os.path.join(TMP, "v.mp4"), dur_hint=45.0)
    check("原视频超过 30 秒（事先知道时长）→ 不下载直接拒绝", False)
except RuntimeError as e:
    check("原视频超过 30 秒（事先知道时长）→ 不下载直接拒绝", "超过" in str(e) and not os.path.exists(os.path.join(TMP, "v.mp4")))
_tr = []
def _fake_ff(args): _tr.append(args); return type("R", (), {"returncode": 0, "stderr": ""})()
d = C.trim_video("/x/src.mp4", "/x/out.mp4", runner=_fake_ff)
check("截片段：头 15 秒、静音、≤ 画幅宽、30fps、H.264", d == 15.0 and "-an" in _tr[0] and _tr[0][_tr[0].index("-t") + 1] == "15.000"
      and any(f"min({C.W},iw)" in a for a in _tr[0]) and "libx264" in _tr[0])
class _CapVid(C.Capturer):
    def __init__(self): pass
    def render_raw_image(self, img, out_png, min_w=0, max_w=0): open(out_png, "wb").write(b"x"); return 1200, 630
_orig = (C.http_get, C.fetch_video_clip, C.video_clips_enabled)
C.http_get = lambda url, timeout=15: (url, "application/json", json.dumps(TWV))
C.fetch_video_clip = lambda url, dst, dur_hint=0.0, max_sec=None, keep_sec=None: (open(dst, "wb").write(b"mp4"), 15.0)[1]
C.video_clips_enabled = lambda: True
try:
    _d = tempfile.mkdtemp(prefix="daily_ai_capture_vid_")
    media = _CapVid().collect_media({"id": "s9", "url": TWEET}, _d)
finally:
    C.http_get, C.fetch_video_clip, C.video_clips_enabled = _orig
check("collect_media：图片是文件名、视频是 {file, kind, dur_sec, src}，视频按 story_<id>_vK.mp4 命名",
      media[0] == "story_s9_m1.png" and {"file": "story_s9_v1.mp4", "kind": "video", "dur_sec": 15.0, "src": "https://video.twimg.com/a_2176.mp4"} in media
      and os.path.isfile(os.path.join(_d, "story_s9_v1.mp4")), media)
check("VIDEO_CLIPS=0 / 没有 ffmpeg → 一段视频都不收", _CapVid().collect_videos([{"url": "https://v/a.mp4"}], _d, "s9") == [] or C.video_clips_enabled())

print("7. 隐私：cookie 只拒绝不接受；拦截页不绕过")
check("拒绝按钮清单不含 Accept", not any("accept" in t.lower() or "同意" in t for t in C.REJECT_TEXTS))
check("人机验证页标题被识别", C.BLOCK_TITLES.search("Just a moment...") and C.BLOCK_TITLES.search("Attention Required! | Cloudflare"))
check("正文里的人机验证（YouTube 标题照常）也算拦截",
      C.BOT_WALL_RE.search("请登录，以便我们确认你不是聊天机器人") and C.BOT_WALL_RE.search("Sign in to confirm you’re not a bot")
      and not C.BOT_WALL_RE.search("Using Agents for Long-Horizon Financial Work — Aman Singh, Arca"))
check("隐藏 CSS 覆盖 cookie / consent", "cookie" in C.HIDE_CSS and "consent" in C.HIDE_CSS)
check("整页截图前把 fixed / sticky 放回文档流", "fixed" in C.UNSTICK_JS and "sticky" in C.UNSTICK_JS and "absolute" in C.UNSTICK_JS)

print("推文链接卡片 → 原文：截图镜头轮换、原文抓不到退回推文")
CARD = {"card": {"url": "https://t.co/abc", "binding_values": {
            "photo_image_full_size_original": {"image_value": {"url": "https://pbs.twimg.com/card_img/1.jpg"}}}},
        "entities": {"urls": []}}
check("卡片链接 + 大图", C.tweet_link_card(CARD) == ("https://t.co/abc", "https://pbs.twimg.com/card_img/1.jpg"))
check("没卡片时取正文里第一个非推特链接", C.tweet_link_card({"entities": {"urls": [
      {"expanded_url": "https://x.com/a/status/1"}, {"expanded_url": "https://openai.com/index/x"}]}})[0] == "https://openai.com/index/x")
check("note_tweet 里的链接也认", C.tweet_link_card({"note_tweet": {"entities": {"urls": [{"expanded_url": "https://a.com/p"}]}}})[0] == "https://a.com/p")
check("什么都没有 → 空", C.tweet_link_card({}) == ("", "") and C.tweet_link_card(None) == ("", ""))
check("javascript: 链接不要", C.tweet_link_card({"card": {"url": "javascript:alert(1)"}})[0] == "")
ART = "https://openai.com/index/securing-training"
st2 = {"s1": {"id": "s1", "url": TWEET, "linked_url": ART}}
check("第 1 个截图镜头截推文", C.plan_for({"kind": "screenshot", "story": "s1"}, st2, 0) == ("tweet", TWEET))
check("其余截图镜头截原文", C.plan_for({"kind": "screenshot", "story": "s1"}, st2, 1) == ("page", ART)
      and C.plan_for({"kind": "screenshot", "story": "s1"}, st2, 3) == ("page", ART))
check("没找到原文 → 都截推文", C.plan_for({"kind": "screenshot", "story": "s1"}, {"s1": {"url": TWEET}}, 2) == ("tweet", TWEET))

class FakeLinked(Fake):
    def __init__(self, behave, linked):
        super().__init__(behave); self.linked = linked
    def linked_article(self, url):
        self.calls.append("linked"); return self.linked
SL3 = {"date": "2026-10-24", "stories": [{"id": "s1", "url": TWEET, "title": "t", "source": "X"}],
       "shots": [{"id": 1, "kind": "chapter", "story": "s1", "label": "第一件事"},
                 {"id": 2, "kind": "screenshot", "story": "s1", "narration": "x"},
                 {"id": 3, "kind": "screenshot", "story": "s1", "narration": "x"},
                 {"id": 4, "kind": "screenshot", "story": "s1", "narration": "x"},
                 {"id": 5, "kind": "outro", "narration": "明天见"}]}
sl3 = copy.deepcopy(SL3); f3 = FakeLinked({}, ART)
C.capture_all(sl3, TMP, f3, log=lambda m: None)
kinds = [s.get("image_kind") for s in sl3["shots"] if s["kind"] == "screenshot"]
check("找到原文：推文 → 原文 → 原文", kinds == ["tweet", "page", "page"], kinds)
check("原文地址写回 story，复用时不再找", sl3["stories"][0]["linked_url"] == ART and f3.calls.count("linked") == 1)
check("原文镜头的来源标成原文站点", sl3["shots"][2].get("host") == "openai.com", sl3["shots"][2].get("host"))
sl4 = copy.deepcopy(SL3); f4 = FakeLinked({"page": False, "og": False}, ART)
C.capture_all(sl4, TMP, f4, log=lambda m: None)
check("原文页和 og 都抓不到 → 退回截推文", [s.get("image_kind") for s in sl4["shots"] if s["kind"] == "screenshot"] == ["tweet", "tweet", "tweet"])
check("退回截推文的镜头角标标 x.com、不标原文站点", [s.get("host") for s in sl4["shots"] if s["kind"] == "screenshot"] == ["x.com"] * 3,
      [s.get("host") for s in sl4["shots"] if s["kind"] == "screenshot"])
sl5 = copy.deepcopy(SL3); sl5["stories"][0]["linked_url"] = ""; f5 = FakeLinked({}, ART)
C.capture_all(sl5, TMP, f5, log=lambda m: None)
check("上次已经找过（空）就不再找", "linked" not in f5.calls)

print("配图：相关文章不要、同一张图不收两次")
DOC = ('<main><h1>Securing</h1><img src="/img/diagram.png" width="1600">'
       '<a href="/img/big.png"><img src="/img/zoomable.png"></a>'
       '<a href="/index/other-post/"><img src="/img/other-cover.png"></a>'
       '<h2>Keep reading</h2><img src="/img/related.png"></main>')
imgs = C.article_images(DOC, "https://openai.com/index/x/")
check("正文图收", "https://openai.com/img/diagram.png" in imgs, imgs)
check("链到图片大图的 <a> 里的图照收", "https://openai.com/img/zoomable.png" in imgs, imgs)
check("链到别的文章的缩略图不要", not any("other-cover" in u for u in imgs), imgs)
check("「Keep reading」以下不要", not any("related" in u for u in imgs), imgs)
check("论文式的「Related work」小节不算相关文章", "https://a.com/fig.png" in C.article_images('<article><h2>Related work</h2><img src="/fig.png"></article>', "https://a.com/"))
check("中文「相关文章」也认", not C.article_images('<article><p>x</p><h3>相关文章</h3><img src="/r.png"></article>', "https://a.com/"))
print("arXiv：摘要页没图，去 HTML 版拿正文插图")
check("摘要页 → HTML 版", C.arxiv_html_url("https://arxiv.org/abs/2610.29162") == "https://arxiv.org/html/2610.29162"
      and C.arxiv_html_url("https://arxiv.org/pdf/2610.29162v2.pdf") == "https://arxiv.org/html/2610.29162v2")
check("不是 arXiv / 不是论文页 → ''", not C.arxiv_html_url("https://a.com/abs/2610.29162") and not C.arxiv_html_url("https://arxiv.org/list/cs.AI/new"))
AXDOC = ('<img alt="arXiv logo" class="logo" src="/static/arxiv-logo.svg">'
         '<figure id="S1.F1" class="ltx_figure"><div class="ltx_flex_figure"><figure class="ltx_figure ltx_figure_panel">'
         '<object type="image/svg+xml" data="2610.29162v1/a.svg" class="ltx_graphics"></object></figure></div></figure>'
         '<figure class="ltx_figure"><img src="2610.29162v1/x.svg" class="ltx_graphics"></figure>'
         '<figure class="ltx_figure"><img src="2610.29162v1/fig1.png" id="S1.F2.g1" class="ltx_graphics ltx_centering" width="471"></figure>'
         '<img src="2610.29162v1/fig2.png" class="ltx_graphics"><img src="2610.29162v1/fig3.png" class="ltx_graphics">')
figs = C.arxiv_figures(AXDOC, "https://arxiv.org/html/2610.29162")
check("只收 ltx_graphics 位图、跳过 SVG 和 logo、按顺序最多两张、相对地址拼对",
      figs == ["https://arxiv.org/html/2610.29162v1/fig1.png", "https://arxiv.org/html/2610.29162v1/fig2.png"], figs)
if C.shutil.which("ffmpeg"):
    def mk(name, vf):
        path = os.path.join(TMP, name)
        C.subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", vf, "-frames:v", "1", path], check=True)
        return path
    a1 = mk("a1.png", "testsrc=size=1280x720"); a2 = mk("a2.png", "testsrc=size=640x360")
    b1 = mk("b1.png", "mandelbrot=size=1280x720")
    ha1, ha2, hb1 = C.image_dhash(a1), C.image_dhash(a2), C.image_dhash(b1)
    check("同一张图不同尺寸 → 判重", C.near_dup(ha2, [ha1]), (ha1, ha2))
    check("不同的图 → 不判重", not C.near_dup(hb1, [ha1]))
    check("读不了的文件 → None、不判重", C.image_dhash(os.path.join(TMP, "nope.png")) is None and not C.near_dup(None, [ha1]))

print(f"\n{ok} passed, {fail} failed")
sys.exit(1 if fail else 0)
