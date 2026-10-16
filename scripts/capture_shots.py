#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
一手 AI 日报 · 新闻视频第二步：按分镜表抓画面（data/video_<date>.json → output/video/<date>/shot_NN.png）
══════════════════════════════════════════════════════════════════════════
每个镜头落一张 1920 宽的 PNG，并把文件名 / 画面来源 / 高度写回分镜表（供第四步 ffmpeg 合成）：

  镜头类型            画面                                   image_kind
  screenshot          推文 → 嵌入页截图套黑底外框              tweet
                      其它 → 来源页面截图（最高 3 屏，供下滚）   page
                      抓不到 → og:image 套外框                  og
                      再抓不到 → 标题卡                         card
  take/hook/chapter/number/quote/outro → 卡片（templates/video_card.html）  card

原文划亮：网页截图镜头（page）若这件事带英文摘要 summary_en，截图时顺手取页面句子，挑与摘要最吻合的一句
写进 shot["evidence"]（原句 + 截图像素坐标，见 scripts/evidence.py）；第四步据此渲染「推近 → 划亮 → 淡化」。
同一件事的几个截图镜头各划不同的句子；挑不到合格的句子就不写，照旧滚动截图。

画面原则（路线图）：来源画面必须是真实的，推文走官方嵌入页、网页直接截图；不用 AI 生成画面冒充新闻。
不碰登录墙、不过人机验证：遇到「Just a moment」这类拦截页直接回退到 og:image / 卡片。
cookie 横幅只「拒绝」或用 CSS 隐藏，不点「接受」。

依赖：playwright（CI 已装 chromium）；og:image 抓取用标准库。无 playwright 时整步跳过（exit 0），
由第四步据 image 字段缺失再跳过出片——绝不阻断日报。

用法：
  python scripts/capture_shots.py data/video_2026-10-07.json
  python scripts/capture_shots.py data/video_...json --only 3,7      # 只重抓这几镜
  python scripts/capture_shots.py data/video_...json --cards-only    # 不联网，只渲染卡片（排版调试）
环境变量：VIDEO_OUTPUT_DIR（默认 output/）、SITE_BASE_URL（收尾卡的网址）。
"""

import os
import re
import sys
import json
import base64
import html as _html
import argparse
import datetime
import urllib.parse

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE)
from brand import BRAND_ZH, PRODUCT_ZH, TAGLINE_ZH, DOMAIN  # noqa: E402
import evidence as EV  # noqa: E402
from fetch_article import _get as http_get, host_of, TWEET_HOSTS  # noqa: E402
from safe_url import safe_url  # noqa: E402

TEMPLATE = os.path.join(ROOT, "templates", "video_card.html")
ASSETS = os.path.join(ROOT, "assets")
OUTPUT_BASE = os.path.abspath(os.environ.get("VIDEO_OUTPUT_DIR") or os.path.join(ROOT, "output"))
W, H = 1920, 1080
MAX_PAGE_H = H * 3                      # 长页面最多留 3 屏给下滚
TWEET_EMBED = "https://platform.twitter.com/embed/Tweet.html?id={id}&theme=dark&dnt=true&lang=zh-cn&width=550"
UA = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/125.0 Safari/537.36"
ERROR_PAGE_RE = re.compile(r"couldn.t load|could not be loaded|something went wrong|access denied|enable javascript|"
                           r"are you a (?:human|robot)|page not found|404|not found|unusual traffic|请完成验证|页面不存在", re.I)
BLOCK_TITLES = re.compile(r"just a moment|attention required|access denied|are you a human|verify you are|请完成验证|403 forbidden", re.I)
# cookie / 订阅弹窗：先试「拒绝」类按钮（不点接受），再用 CSS 隐藏常见容器
REJECT_TEXTS = ["Reject all", "Reject All", "Reject", "Decline", "Necessary only", "Only necessary",
                "拒绝", "仅必要", "全部拒绝", "Alle ablehnen", "Ablehnen"]
HIDE_CSS = ("[id*='cookie' i],[class*='cookie' i],[id*='consent' i],[class*='consent' i],"
            "[aria-label*='cookie' i],[id*='gdpr' i],[class*='gdpr' i],[class*='newsletter-popup' i],"
            "[class*='modal-backdrop' i]{display:none !important}"
            "html,body{overflow:visible !important}")
UNSTICK_JS = """() => {
  for (const el of document.querySelectorAll('body *')) {
    const pos = getComputedStyle(el).position;
    if (pos === 'fixed') { el.style.setProperty('position', 'absolute', 'important'); }
    else if (pos === 'sticky') { el.style.setProperty('position', 'static', 'important'); }
  }
}"""
# 推文嵌入页：找到「无法播放该媒体 / 重新载入」按钮，往上找到整块媒体容器并隐藏（只留推文文字）
HIDE_BROKEN_MEDIA_JS = """() => {
  const btn = [...document.querySelectorAll('button,[role=button]')]
    .find(b => /重新载入|Reload|Retry/.test(b.textContent || ''));
  if (!btn) return false;
  // 往上找：不包含推文正文（tweetText / 带 lang 的文本块）的最大那层就是整块媒体容器
  let el = btn, best = null;
  while (el && el.tagName !== 'ARTICLE' && el !== document.body) {
    if (el.querySelector('[data-testid="tweetText"],[lang]')) break;
    best = el;
    el = el.parentElement;
  }
  if (best) { best.style.setProperty('display', 'none', 'important'); return true; }
  return false;
}"""
OG_RE = re.compile(r"<meta[^>]+(?:property|name)=[\"'](?:og:image|twitter:image)[\"'][^>]*content=[\"']([^\"']+)[\"']", re.I)
OG_RE2 = re.compile(r"<meta[^>]+content=[\"']([^\"']+)[\"'][^>]*(?:property|name)=[\"'](?:og:image|twitter:image)[\"']", re.I)
WEEKDAYS = ["周一", "周二", "周三", "周四", "周五", "周六", "周日"]
INTRO_NAME = "intro.png"
OVERLAY_KINDS = ("chapter", "number", "quote")      # 这几类不再是黑底整卡：真实画面做底 + 透明文字叠层
MEDIA_PER_STORY = 3                                 # 每件事最多收几张配图
MEDIA_MIN_W = 600                                   # 配图最窄像素（太小放大了糊）
SYNDICATION = "https://cdn.syndication.twimg.com/tweet-result?id={id}&token={token}&lang=en"
IMG_SKIP_RE = re.compile(r"logo|icon|avatar|sprite|pixel|tracking|badge|emoji|favicon|button|banner-ad|/ads?/|gravatar|"
                         r"\.svg(\?|$)|\.gif(\?|$)|data:image|1x1|spacer|subscribe|newsletter-", re.I)


# ─────────────────────────────────────────────────────────
# 小工具
# ─────────────────────────────────────────────────────────
def esc(s):
    return _html.escape(str(s or ""), quote=True)


def tweet_id(url):
    """x.com/twitter.com 的 /status/<id> → id；不是推文返回 ''。"""
    try:
        p = urllib.parse.urlparse(url)
    except ValueError:
        return ""
    if host_of(url) not in TWEET_HOSTS:
        return ""
    m = re.search(r"/status(?:es)?/(\d{5,25})", p.path)
    return m.group(1) if m else ""


def og_image(html_doc, base_url):
    m = OG_RE.search(html_doc or "") or OG_RE2.search(html_doc or "")
    if not m:
        return ""
    u = _html.unescape(m.group(1).strip())
    return urllib.parse.urljoin(base_url, u) if u else ""


def plain_path(png):
    """shot_03.png → shot_03_plain.png（无品牌字的图片卡，叠层镜头用作底图）。"""
    return re.sub(r"\.png$", "_plain.png", png)


def article_images(html_doc, base_url, limit=6):
    """文章页里值得做配图的大图地址：og:image 优先，再取 <article>/<main>/<figure> 里的 <img>。
    跳过 logo / 头像 / 图标 / 追踪像素 / svg / gif，以及标注了很小尺寸的图。纯解析，不联网、不调模型。"""
    out = []

    def add(u):
        u = _html.unescape((u or "").strip())
        if not u or u.startswith("data:"):
            return
        full = urllib.parse.urljoin(base_url, u)
        if not safe_url(full) or IMG_SKIP_RE.search(full) or full in out:
            return
        out.append(full)

    add(og_image(html_doc, base_url))
    doc = html_doc or ""
    # 正文区：优先 <article>，其次 <main>，都没有就整页
    m = re.search(r"<article\b.*?</article>", doc, re.S | re.I) or re.search(r"<main\b.*?</main>", doc, re.S | re.I)
    region = m.group(0) if m else doc
    for tag in re.findall(r"<img\b[^>]*>", region, re.I):
        attrs = {k: v for k, v in ((a[0].lower(), a[2]) for a in re.findall(r"([\w:-]+)\s*=\s*([\"'])(.*?)\2", tag, re.S))}
        alt = (attrs.get("alt") or "") + " " + (attrs.get("class") or "")
        if IMG_SKIP_RE.search(alt):
            continue
        try:
            wv, hv = int(re.sub(r"\D", "", attrs.get("width", "") or "0") or 0), int(re.sub(r"\D", "", attrs.get("height", "") or "0") or 0)
        except ValueError:
            wv = hv = 0
        if (wv and wv < 300) or (hv and hv < 160):
            continue
        src = attrs.get("src") or attrs.get("data-src") or attrs.get("data-lazy-src") or ""
        if not src and attrs.get("srcset"):
            cands = [c.strip().split(" ")[0] for c in attrs["srcset"].split(",") if c.strip()]
            src = cands[-1] if cands else ""        # srcset 里最后一个通常最大
        add(src)
        if len(out) >= limit:
            break
    return out[:limit]


def syndication_token(tid):
    """推文 syndication 接口要一个由推文 id 算出的 token（和官方嵌入脚本同一算法）。"""
    n = (int(tid) / 1e15) * 3.141592653589793
    digits = "0123456789abcdefghijklmnopqrstuvwxyz"
    ip, fp = int(n), n - int(n)
    s = ""
    while ip:
        ip, r = divmod(ip, 36)
        s = digits[r] + s
    s = s or "0"
    frac = ""
    for _ in range(12):
        fp *= 36
        d = int(fp)
        frac += digits[d]
        fp -= d
    return re.sub(r"(0+|\.)", "", s + "." + frac)


def tweet_media_urls(data, _depth=0):
    """syndication JSON → 媒体图地址（推文本身，其次被回复的上级推文、被引用的推文）。视频只取封面图。"""
    out = []
    if not isinstance(data, dict) or _depth > 2:
        return out
    for m in data.get("mediaDetails") or []:
        u = (m or {}).get("media_url_https") or ""
        if u:
            out.append(u + ("?name=large" if "pbs.twimg.com" in u and "?" not in u else ""))
    for p in data.get("photos") or []:
        u = (p or {}).get("url") or ""
        if u and u not in out and not any(u == o.split("?")[0] for o in out):
            out.append(u)
    for key in ("parent", "quoted_tweet"):
        out += [u for u in tweet_media_urls(data.get(key), _depth + 1) if u not in out]
    return out


def date_display(date_iso):
    try:
        y, m, d = (int(x) for x in date_iso.split("-"))
        return f"{y}.{m:02d}.{d:02d} · {WEEKDAYS[datetime.date(y, m, d).weekday()]}"
    except (ValueError, AttributeError):
        return date_iso or ""


def _data_uri(path, mime="image/png"):
    try:
        with open(path, "rb") as f:
            return f"data:{mime};base64,{base64.b64encode(f.read()).decode()}"
    except OSError:
        return ""


def plan_for(shot, stories):
    """镜头 → (method, url)。method ∈ card / tweet / page。"""
    if shot.get("kind") != "screenshot":
        return "card", ""
    url = (stories.get(shot.get("story")) or {}).get("url", "")
    if not url:
        return "card", ""
    return ("tweet", url) if tweet_id(url) else ("page", url)


# ─────────────────────────────────────────────────────────
# 卡片 HTML
# ─────────────────────────────────────────────────────────
def _len_class(text, long_at, xlong_at=None):
    n = len(text or "")
    if xlong_at and n > xlong_at:
        return "xlong"
    return "long" if n > long_at else ""


def card_body(shot, story, ctx):
    """各类卡片的主体 HTML。story 是该镜头指向的事件（可为 None）。"""
    kind = shot.get("kind")
    src = ""
    if story:
        src = f'<div class="src">来源 · <b>{esc(story.get("source"))}</b> · {esc(host_of(story.get("url", "")))}</div>'
    if kind == "take":
        t = shot.get("narration", "")
        return (f'<div class="body"><div class="kicker">我的判断 · MY TAKE</div><div class="bar"></div>'
                f'<div class="big {_len_class(t, 90)}">{esc(t)}</div><div class="who">— {esc(ctx["brand"])}</div></div>')
    if kind == "hook":
        return (f'<div class="body"><div class="kicker">今日 AI</div><div class="bar"></div>'
                f'<div class="big">{esc(ctx["headline"])}</div></div>')
    if kind == "chapter":
        n, total = shot.get("n", 1), shot.get("total", 1)
        return (f'<div class="body"><div class="num">{n:02d}<span>/ {total:02d}</span></div>'
                f'<div class="big">{esc(shot.get("label"))}</div>'
                f'<div class="story">{esc((story or {}).get("title"))}</div>{src}</div>')
    if kind == "number":
        num = shot.get("number", "")
        return (f'<div class="body"><div class="n {_len_class(num, 6, 10)}">{esc(num)}</div>'
                f'<div class="label">{esc(shot.get("label"))}</div>{src}</div>')
    if kind == "quote":
        q = shot.get("quote", "")
        return (f'<div class="body"><div class="mark">“</div><div class="big {_len_class(q, 36)}">{esc(q)}</div>{src}</div>')
    if kind == "outro":
        return (f'<div class="body"><div class="kicker">明天见</div><div class="bar"></div>'
                f'<div class="big">{esc(ctx["product"])}</div>'
                f'<div class="tag">{esc(ctx["tagline"])}</div><div class="url">{esc(ctx["site"])}</div></div>')
    if kind == "bg":
        img = shot.get("img") or ""
        if not img.startswith("data:image/"):
            img = safe_url(img)
        if not img:
            raise ValueError("底图没有可用的图片地址")
        return f'<div class="bgimg" style="background-image:url(&quot;{esc(img)}&quot;)"></div><div class="scrim"></div>'
    if kind == "image":
        # img 要么是我们自己截的推文 data URI，要么是第三方页面 meta 里的 og:image 地址——后者是不可信输入，
        # 只放行 http(s)，并转义后再进属性，防止 meta 里带引号 / 括号破坏模板。
        img = shot.get("img") or ""
        if not img.startswith("data:image/"):
            img = safe_url(img)
        if not img:
            raise ValueError("图片卡没有可用的图片地址")
        cls = "tweet" if shot.get("image_kind") == "tweet" else ""
        bg = "" if cls else f'<div class="bg" style="background-image:url(&quot;{esc(img)}&quot;)"></div>'
        return f'{bg}<div class="frame"><img class="{cls}" src="{esc(img)}"></div>{src}'
    # title：截图兜底
    return (f'<div class="body"><div class="kicker">{esc((story or {}).get("source") or "来源")}</div><div class="bar"></div>'
            f'<div class="big">{esc((story or {}).get("title"))}</div>{src}</div>')


def card_html(shot, story, ctx, tpl=None):
    tpl = tpl or open(TEMPLATE, encoding="utf-8").read()
    kind = shot.get("kind")
    body_cls = {"image": "image", "screenshot": "title", "bg": "bgfull"}.get(kind, kind)
    if shot.get("overlay"):
        body_cls += " overlay"
    if shot.get("plain"):
        body_cls += " plain"
    neuron = f'<img class="neuron" src="{ctx["neuron"]}">' if ctx.get("neuron") and kind not in ("image", "bg") else ""
    return (tpl.replace("{{KIND}}", body_cls).replace("{{BODY}}", card_body(shot, story, ctx))
            .replace("{{DATE}}", esc(ctx["date"])).replace("{{BRAND}}", esc(ctx["brand"]))
            .replace("{{PRODUCT}}", esc(ctx["product"])).replace("{{TAGLINE}}", esc(ctx["tagline"]))
            .replace("{{NEURON}}", neuron))


# ─────────────────────────────────────────────────────────
# Playwright 抓取
# ─────────────────────────────────────────────────────────
class Capturer:
    """一个浏览器抓完整期。三个 public 方法都返回 (image_kind, height) 或抛异常。"""

    def __init__(self, browser, ctx, tpl):
        self.browser, self.ctx, self.tpl = browser, ctx, tpl

    def _page(self, w=W, h=H, dsf=1):
        return self.browser.new_page(viewport={"width": w, "height": h}, device_scale_factor=dsf,
                                     color_scheme="dark", user_agent=UA, locale="zh-CN")

    def render_card(self, shot, story, out_png, transparent=False):
        page = self._page()
        try:
            try:
                page.set_content(card_html(shot, story, self.ctx, self.tpl), wait_until="networkidle", timeout=20000)
                page.evaluate("() => document.fonts.ready")
            except Exception as e:      # 字体 / 网络慢：按现状截
                print(f"    提示：卡片等字体超时，按现状截图（{e.__class__.__name__}）", file=sys.stderr)
            if shot.get("kind") == "image":
                # og:image 可能 404 / 防盗链：图没加载出来就抛错，让调用方回退到标题卡，别截一张空框
                size = page.evaluate("() => { const i = document.querySelector('.frame img');"
                                     " return (i && i.complete) ? [i.naturalWidth, i.naturalHeight] : [0, 0]; }")
                if not size or size[0] <= 0:
                    raise RuntimeError("图片没有加载出来")
                mw = int(shot.get("min_w") or 0)
                if mw and (size[0] < mw or not (0.4 <= size[0] / max(size[1], 1) <= 3.6)):
                    raise RuntimeError(f"图片太小或比例不合适（{size[0]}×{size[1]}）")
            page.locator(".stage").screenshot(path=out_png, omit_background=transparent)
        finally:
            page.close()
        return "card", H

    def render_overlay(self, shot, story, out_png):
        """章节 / 数字 / 引语的文字层：透明 PNG，叠在真实画面上。"""
        self.render_card(dict(shot, overlay=True), story, out_png, transparent=True)
        return "overlay", H

    def render_bg(self, img, out_png):
        """叠层的底图：把一张真实画面铺满 + 压暗。img 是 data URI 或 http(s) 地址。"""
        self.render_card({"kind": "bg", "img": img}, None, out_png)
        return "bg", H

    def collect_media(self, story, out_dir, limit=MEDIA_PER_STORY):
        """这件事的配图：推文媒体（含上级推文）/ 文章里的大图 / 其它出处页面的 og:image → story_<id>_mK.png（1920×1080 图片卡）。
        拿不到就少拿，不抛错。返回文件名列表。"""
        cands = []
        url = story.get("url", "")
        tid = tweet_id(url)
        try:
            if tid:
                _, _, raw = http_get(SYNDICATION.format(id=tid, token=syndication_token(tid)), timeout=15)
                cands += tweet_media_urls(json.loads(raw))
            else:
                final, _, doc = http_get(url, timeout=15)
                cands += article_images(doc, final or url)
        except Exception as e:
            print(f"    提示：{story.get('id')} 取配图候选失败（{str(e)[:60]}）", file=sys.stderr)
        for eu in (story.get("extra_urls") or [])[:3]:
            u = eu.get("url") if isinstance(eu, dict) else eu
            if not u or tweet_id(u):
                continue
            try:
                final, _, doc = http_get(u, timeout=15)
                og = og_image(doc, final or u)
                if og:
                    cands.append(og)
            except Exception:
                continue
        seen, files = set(), []
        sid = re.sub(r"[^A-Za-z0-9_-]", "_", str(story.get("id") or "x"))[:24]     # 事件编号来自模型输出，别直接进文件名
        for c in cands:
            key = re.sub(r"[?#].*$", "", c)
            if key in seen or len(files) >= limit:
                continue
            seen.add(key)
            name = f"story_{sid}_m{len(files) + 1}.png"
            try:
                self.render_card({"kind": "image", "image_kind": "media", "img": c, "min_w": MEDIA_MIN_W, "plain": True},
                                 story, os.path.join(out_dir, name))
                files.append(name)
            except Exception as e:
                print(f"    提示：配图不可用 {c[:70]}（{str(e)[:50]}）", file=sys.stderr)
        return files

    def capture_page(self, url, out_png, want_sentences=False):
        """网页整页截图 → ("page", 高度)。want_sentences=True 时再多返回一项：截图范围内的正文句子及逐行位置
        （evidence.SENTENCES_JS；取不到就是空列表，不影响截图本身）。"""
        page = self._page()
        try:
            resp = page.goto(url, wait_until="domcontentloaded", timeout=30000)
            if resp is not None and resp.status >= 400:
                raise RuntimeError(f"HTTP {resp.status}")
            try:
                page.wait_for_load_state("networkidle", timeout=8000)
            except Exception:
                pass
            if BLOCK_TITLES.search(page.title() or ""):
                raise RuntimeError(f"拦截页：{page.title()[:40]}")
            try:                                  # 标题正常但内容是错误页（「This page couldn't load」之类）
                body_text = (page.evaluate("() => document.body ? document.body.innerText : ''") or "").strip()
            except Exception:
                body_text = ""
            if len(body_text) < 40 or (len(body_text) < 800 and ERROR_PAGE_RE.search(body_text)):
                raise RuntimeError(f"页面没有正文或是错误页：{body_text[:40]!r}")
            for t in REJECT_TEXTS:                      # 只点「拒绝」，不点「接受」
                try:
                    btn = page.get_by_role("button", name=t, exact=False).first
                    if btn.is_visible(timeout=300):
                        btn.click(timeout=1000)
                        break
                except Exception:
                    continue
            page.add_style_tag(content=HIDE_CSS)
            # 滚一下触发懒加载图片，再回顶
            page.evaluate("() => { window.scrollTo(0, Math.min(document.body.scrollHeight, 2400)); }")
            page.wait_for_timeout(600)
            page.evaluate("() => window.scrollTo(0, 0)")
            page.wait_for_timeout(300)
            # 整页截图时 fixed / sticky 的导航会被钉在截图中段（按截图时的滚动位置拼接）。
            # 把它们放回文档流：fixed → absolute（留在页顶原位），sticky → static。
            page.evaluate(UNSTICK_JS)
            total = page.evaluate("() => Math.max(document.body.scrollHeight, document.documentElement.scrollHeight)")
            h = int(max(H, min(total or H, MAX_PAGE_H)))
            page.screenshot(path=out_png, full_page=True, clip={"x": 0, "y": 0, "width": W, "height": h})
            sentences = []
            if want_sentences:
                try:
                    sentences = page.evaluate(EV.SENTENCES_JS, h) or []
                except Exception as e:
                    print(f"    提示：取原文句子失败，这镜不划亮（{str(e)[:60]}）", file=sys.stderr)
        finally:
            page.close()
        return ("page", h, sentences) if want_sentences else ("page", h)

    def capture_tweet(self, url, out_png, story):
        tid = tweet_id(url)
        page = self._page(640, 1400, dsf=2)      # 两倍清晰度：卡片要放大到 1000 宽显示
        raw = out_png + ".tweet.png"
        try:
            page.goto(TWEET_EMBED.format(id=tid), wait_until="domcontentloaded", timeout=30000)
            el = page.locator("article").first
            el.wait_for(state="visible", timeout=15000)
            page.wait_for_timeout(2500)      # 图片 / 头像 / 视频封面
            # 视频推文在无头浏览器里播不了，会显示「无法播放该媒体」占位框：先点一次「重新载入」，
            # 还不行就把那块媒体整个藏掉（只留文字），别让成片里出现灰框。
            try:
                reload_btn = el.get_by_role("button", name=re.compile("重新载入|Reload|Retry")).first
                if reload_btn.is_visible(timeout=300):
                    reload_btn.click(timeout=1000)
                    page.wait_for_timeout(2500)
                if reload_btn.is_visible(timeout=300):
                    page.evaluate(HIDE_BROKEN_MEDIA_JS)
                    page.wait_for_timeout(300)
            except Exception:
                pass
            el.screenshot(path=raw)
        finally:
            page.close()
        try:
            shot = {"kind": "image", "image_kind": "tweet", "img": _data_uri(raw)}
            self.render_card(shot, story, out_png)
            try:                      # 无品牌字版本：给叠层镜头当底图（失败不影响主图）
                self.render_card(dict(shot, plain=True), story, plain_path(out_png))
            except Exception:
                pass
        finally:
            if os.path.exists(raw):     # 中间文件不留，失败也不留
                os.remove(raw)
        return "tweet", H

    def capture_og(self, url, out_png, story):
        final, ctype, doc = http_get(url, timeout=15)
        img = og_image(doc, final or url)
        if not img:
            raise RuntimeError("页面没有 og:image")
        shot = {"kind": "image", "image_kind": "og", "img": img}
        self.render_card(shot, story, out_png)
        try:
            self.render_card(dict(shot, plain=True), story, plain_path(out_png))
        except Exception:
            pass
        return "og", H


# ─────────────────────────────────────────────────────────
# 编排
# ─────────────────────────────────────────────────────────
def number_chapters(shots):
    """给章节卡编「第 N 件 / 共 M 件」。"""
    chapters = [s for s in shots if s.get("kind") == "chapter"]
    for i, s in enumerate(chapters, 1):
        s["n"], s["total"] = i, len(chapters)


def capture_all(sl, out_dir, cap, only=None, cards_only=False, log=print):
    """按分镜表抓每一镜；写回 image / image_kind / image_h / host。返回失败数。
    cap 需提供 render_card / capture_page / capture_tweet / capture_og（测试可用假对象）。"""
    stories = {s["id"]: s for s in sl.get("stories", [])}
    number_chapters(sl["shots"])
    failed = 0
    overlay_shots = []
    quoted = {}                                 # story_id -> 已经被前面截图镜头划亮过的原句（同一件事不重复划同一句）
    for shot in sl["shots"]:                    # --only 重抓时，没重抓的镜头已经占用的句子也算
        if only and shot["id"] not in only and (shot.get("evidence") or {}).get("quote"):
            quoted.setdefault(shot.get("story"), set()).add(shot["evidence"]["quote"])
    for shot in sl["shots"]:
        if only and shot["id"] not in only:
            continue
        if shot.get("kind") in OVERLAY_KINDS and not cards_only and hasattr(cap, "render_overlay"):
            overlay_shots.append(shot)          # 第二步统一处理：要等本件事的截图 / 配图都落盘才知道拿哪张做底
            continue
        story = stories.get(shot.get("story"))
        method, url = plan_for(shot, stories)
        fname = f"shot_{shot['id']:02d}.png"
        out_png = os.path.join(out_dir, fname)
        chain = []
        if method == "tweet" and not cards_only:
            chain = [("tweet", lambda: cap.capture_tweet(url, out_png, story)),
                     ("og", lambda: cap.capture_og(url, out_png, story))]
        elif method == "page" and not cards_only:
            # 有英文摘要才取句子挑原文划亮（没有就照旧只截图）
            summary = (story or {}).get("summary_en") or ""
            chain = [("page", (lambda: cap.capture_page(url, out_png, want_sentences=True)) if summary
                      else (lambda: cap.capture_page(url, out_png))),
                     ("og", lambda: cap.capture_og(url, out_png, story))]
        chain.append(("card", lambda: cap.render_card(shot, story, out_png)))
        shot.pop("image", None)
        shot.pop("evidence", None)
        for name, fn in chain:
            try:
                kind, h, *rest = fn()
                shot.update({"image": fname, "image_kind": kind, "image_h": int(h)})
                if url:
                    shot["host"] = host_of(url)
                note = ""
                if kind == "page" and rest:
                    sid = shot.get("story")
                    picks = [p for p in EV.rank(rest[0], story.get("summary_en"), int(h),
                                                shot.get("narration") or "", story.get("title") or "")
                             if p["text"] not in quoted.get(sid, set())]
                    if picks:
                        shot["evidence"] = EV.to_evidence(picks[0])
                        quoted.setdefault(sid, set()).add(picks[0]["text"])
                        note = f" · 划亮原文（{picks[0]['score']} 分）"
                    else:
                        note = " · 没有可划亮的原文"
                log(f"  [{shot['id']:02d}] {shot['kind']:<10} → {kind}{'' if kind == 'card' else ' ' + url[:70]}{note}")
                break
            except Exception as e:
                log(f"  [{shot['id']:02d}] {name} 失败（{str(e)[:90]}）→ 回退")
        if "image" not in shot:
            failed += 1
            log(f"  [{shot['id']:02d}] 所有方式都失败，没有画面")
    # 配图：每件事的文章大图 / 推文媒体 / 其它出处的 og:image。已经抓过且文件还在就不重抓。
    if not cards_only and hasattr(cap, "collect_media"):
        for st in sl.get("stories", []):
            have = [m for m in (st.get("media") or []) if os.path.isfile(os.path.join(out_dir, m))]
            if have and (not only or not any(sh.get("story") == st["id"] for sh in sl["shots"] if sh["id"] in only)):
                st["media"] = have
                continue
            try:
                st["media"] = cap.collect_media(st, out_dir)
            except Exception as e:
                st["media"] = []
                log(f"  [配图] {st['id']} 失败（{str(e)[:80]}）")
            log(f"  [配图] {st['id']} → {len(st['media'])} 张")
    # 叠层镜头（章节 / 数字 / 引语）：底图 = 本件事的真实画面（截图顶部 / 配图轮流用），文字另出一张透明 PNG。
    # 任何一步失败就回退成原来的黑底整卡。
    pool_used = {}
    for shot in overlay_shots:
        story = stories.get(shot.get("story"))
        fname = f"shot_{shot['id']:02d}.png"
        out_png = os.path.join(out_dir, fname)
        ov_name = f"shot_{shot['id']:02d}_overlay.png"
        sources = []
        for x in sl["shots"]:                  # 本件事的来源画面：网页截图直接用；推文 / og 用无品牌字版本
            if x.get("kind") != "screenshot" or x.get("story") != shot.get("story") or not x.get("image"):
                continue
            if x.get("image_kind") == "page":
                sources.append(os.path.join(out_dir, x["image"]))
            elif x.get("image_kind") in ("tweet", "og"):
                sources.append(plain_path(os.path.join(out_dir, x["image"])))
            break
        sources += [os.path.join(out_dir, m) for m in (story or {}).get("media") or []]
        sources = [x for x in sources if os.path.isfile(x)]
        shot.pop("overlay", None)
        done = False
        if sources:
            k = pool_used.get(shot.get("story"), 0)
            pool_used[shot.get("story")] = k + 1
            src = sources[k % len(sources)]
            try:
                cap.render_bg(_data_uri(src), out_png)
                cap.render_overlay(shot, story, os.path.join(out_dir, ov_name))
                shot.update({"image": fname, "image_kind": "bg", "image_h": H, "overlay": ov_name})
                log(f"  [{shot['id']:02d}] {shot['kind']:<10} → 叠层 · 底图 {os.path.basename(src)}")
                done = True
            except Exception as e:
                log(f"  [{shot['id']:02d}] 叠层失败（{str(e)[:80]}）→ 回退整卡")
        if not done:
            try:
                kind, h = cap.render_card(shot, story, out_png)
                shot.update({"image": fname, "image_kind": kind, "image_h": int(h)})
                log(f"  [{shot['id']:02d}] {shot['kind']:<10} → card")
            except Exception as e:
                shot.pop("image", None)
                failed += 1
                log(f"  [{shot['id']:02d}] 所有方式都失败，没有画面（{str(e)[:60]}）")
    # 片头卡（第四步放在正片前 2.5 秒）：今日标题。失败不算失败，第四步没有它就直接从第一镜开始。
    if not only:
        try:
            cap.render_card({"kind": "hook"}, None, os.path.join(out_dir, INTRO_NAME))
            sl["intro_image"] = INTRO_NAME
            log(f"  [片头] hook → card")
        except Exception as e:
            sl.pop("intro_image", None)
            log(f"  [片头] 渲染失败（{str(e)[:80]}），第四步将不加片头")
    return failed


def build_ctx(sl):
    site = (os.environ.get("SITE_BASE_URL") or f"https://{DOMAIN}").replace("https://", "").replace("http://", "").rstrip("/")
    return {"brand": BRAND_ZH, "product": PRODUCT_ZH, "tagline": TAGLINE_ZH, "site": site,
            "date": date_display(sl.get("date", "")), "headline": sl.get("headline", ""),
            "neuron": _data_uri(os.path.join(ASSETS, "neuron_accent.png"))}


def main():
    ap = argparse.ArgumentParser(description="按分镜表抓来源截图 / 渲染卡片")
    ap.add_argument("shotlist_path")
    ap.add_argument("--only", help="只抓这些镜头编号，逗号分隔")
    ap.add_argument("--cards-only", action="store_true", help="不联网，只渲染卡片")
    ap.add_argument("--out-dir", help="PNG 输出目录（默认 output/video/<date>/）")
    args = ap.parse_args()

    with open(args.shotlist_path, encoding="utf-8") as f:
        sl = json.load(f)
    slug = sl.get("date", "") + (f"_{sl['edition']}" if sl.get("edition") else "")
    out_dir = os.path.abspath(args.out_dir or os.path.join(OUTPUT_BASE, "video", slug))
    os.makedirs(out_dir, exist_ok=True)
    only = {int(x) for x in args.only.split(",") if x.strip()} if args.only else None

    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        print("提示：未安装 playwright，跳过抓画面（视频这期不出）。", file=sys.stderr)
        sys.exit(0)

    ctx = build_ctx(sl)
    tpl = open(TEMPLATE, encoding="utf-8").read()
    print(f"抓画面：{len(sl['shots'])} 镜 → {out_dir}")

    def _run(launch):
        with sync_playwright() as p:
            browser = launch(p)
            try:
                return capture_all(sl, out_dir, Capturer(browser, ctx, tpl), only, args.cards_only)
            finally:
                browser.close()
    try:
        failed = _run(lambda p: p.chromium.launch())
    except Exception as e:
        print(f"提示：playwright 自带 chromium 启动失败（{e.__class__.__name__}），回退本机 Chrome", file=sys.stderr)
        failed = _run(lambda p: p.chromium.launch(channel="chrome"))

    sl["captured_at"] = datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds")
    # 存相对仓库根的路径（分镜表可能被提交 / 换机器读），不存本机绝对路径
    try:
        sl["shots_dir"] = os.path.relpath(out_dir, ROOT)
    except ValueError:                  # Windows 跨盘符
        sl["shots_dir"] = out_dir
    with open(args.shotlist_path, "w", encoding="utf-8") as f:
        json.dump(sl, f, ensure_ascii=False, indent=2)
    kinds = {}
    for s in sl["shots"]:
        kinds[s.get("image_kind", "缺")] = kinds.get(s.get("image_kind", "缺"), 0) + 1
    print(f"完成 ✓ {' · '.join(f'{k} {v}' for k, v in kinds.items())}" + (f" · {failed} 镜没有画面" if failed else ""))
    print(f"已回填 {args.shotlist_path} 的 image 字段。下一步：按镜头配音（build_video_audio.py）")


if __name__ == "__main__":
    main()
