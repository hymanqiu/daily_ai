#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
一手 AI 日报 · 新闻视频第二步：按分镜表抓画面（data/video_<date>.json → output/video/<date>/shot_NN.png）
══════════════════════════════════════════════════════════════════════════
每个镜头落一张 PNG，并把文件名 / 画面来源 / 高度写回分镜表（供第四步 ffmpeg 合成）。成片 2560×1440（scripts/video_frame.py）：
卡片与网页仍按 1920 宽的设计稿排版，用 device_scale_factor=4/3 截成 2560 宽；推文嵌入页按 5 倍截（显示约 1300 宽，保持 2 倍清晰度）。

  镜头类型            画面                                                    image_kind
  screenshot          推文 → 官方嵌入页里推文本体的截图（原图，不套外框）          tweet
                      其它 → 来源页面截图（最高 3 屏，供下滚）                    page
                      抓不到 → og:image 原图                                     og
                      再抓不到 → 标题卡                                          card
  chapter/number/quote → 底图 = 这件事的来源截图 / 推文 / 配图（同一件事同一张，合成时模糊压暗铺满）   bg
                         + 透明文字层 shot_NN_overlay.png；没有底图可用时回退整张黑底卡          card
  take/hook/outro     → 卡片（templates/video_card.html）                           card
  推文 / og / 配图都存原图，黑底外框不再预渲染：第四步用画面本身模糊放大铺满做背景、主图居中。

配图与视频素材（story["media"]）：推文媒体图 / 文章大图 / 其它出处的 og:image 存原图 story_<id>_mK.png；
推文 syndication JSON 里的视频取最高码率 mp4、文章页的 <video src> / og:video 直链也收，只要 ≤ VIDEO_SRC_MAX_SEC（30 秒）的，
截头 VIDEO_CLIP_SEC（15 秒）、静音、重编成 story_<id>_vK.mp4（media 里记 {"file","kind":"video","dur_sec"}），
第四步轮换画面时优先用它。YouTube 页面的视频默认**不**下载（违反 YouTube 条款、有 Content ID 风险）；
设 VIDEO_YT_CLIPS=1 且本机装了 yt-dlp 才截前 15 秒，自担风险。

原文划亮：网页截图镜头（page）若这件事带英文摘要 summary_en，截图时顺手取页面句子，挑与摘要最吻合的一句
写进 shot["evidence"]（原句 + 截图像素坐标，见 scripts/evidence.py）；第四步据此渲染「推近 → 划亮 → 淡化」。
同一件事的几个截图镜头各划不同的句子；挑不到合格的句子就不写，照旧滚动截图。

卡片入场动效（2026-11-17 起，VIDEO_CARD_ANIM=1 时）：章节 / 数字 / 引语的文字层除了那张静态透明 PNG，再用**同一份模板**
逐帧截出入场的 1 秒（数字从 0 数上去、文字块滑入、标签升起；动效代码在 templates/video_card_anim.js，截帧时注入），存成 anim_NN_000.png…，
并在分镜表里记 shot["overlay_anim"] = {pattern, frames, fps}。第四步先放这几帧、再接静态文字层——最后一帧和静态层是同一份
模板的终态，接上不会跳。这些帧不进素材包（文件名不带 shot_ 前缀），本机拿素材包重渲时没有它们，就照旧用静态文字层。
截不出来只记一行日志，不影响这一镜。

画面原则（路线图）：来源画面必须是真实的，推文走官方嵌入页、网页直接截图；不用 AI 生成画面冒充新闻。
不碰登录墙、不过人机验证：遇到「Just a moment」这类拦截页直接回退到 og:image / 卡片。
cookie 横幅只「拒绝」或用 CSS 隐藏，不点「接受」。

依赖：playwright（CI 已装 chromium）；og:image 抓取用标准库。无 playwright 时整步跳过（exit 0），
由第四步据 image 字段缺失再跳过出片——绝不阻断日报。

用法：
  python scripts/capture_shots.py data/video_2026-10-07.json
  python scripts/capture_shots.py data/video_...json --only 3,7      # 只重抓这几镜
  python scripts/capture_shots.py data/video_...json --cards-only    # 不联网，只渲染卡片（排版调试）
环境变量：VIDEO_OUTPUT_DIR（默认 output/）、SITE_BASE_URL（收尾卡的网址）、VIDEO_YT_CLIPS（默认 0，设 1 才下载 YouTube 片段）、
         VIDEO_CLIPS（默认 1；设 0 不收任何视频素材）、
         VIDEO_CARD_ANIM（默认 0；设 1 给章节 / 数字 / 引语的文字层截入场动效帧。CI 默认开，仓库变量 VIDEO_CARD_ANIM=0 关）。
"""

import os
import re
import sys
import json
import base64
import html as _html
import shutil
import argparse
import inspect
import datetime
import tempfile
import subprocess
import urllib.parse
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE)
from brand import BRAND_ZH, PRODUCT_ZH, DOMAIN  # noqa: E402
import evidence as EV  # noqa: E402
from fetch_article import _get as http_get, host_of, TWEET_HOSTS  # noqa: E402
from safe_url import safe_url  # noqa: E402
from video_frame import W, H, DESIGN_W, DESIGN_H, SCALE, FPS  # noqa: E402

TEMPLATE = os.path.join(ROOT, "templates", "video_card.html")
ANIM_JS = os.path.join(ROOT, "templates", "video_card_anim.js")      # 卡片入场动效（截帧时注入；模板本身不带脚本）
ASSETS = os.path.join(ROOT, "assets")
OUTPUT_BASE = os.path.abspath(os.environ.get("VIDEO_OUTPUT_DIR") or os.path.join(ROOT, "output"))
VIEW_W, VIEW_H = DESIGN_W, DESIGN_H     # 卡片 / 网页的视口（CSS 像素）：排版不变，按 DSF 截成成片像素
DSF = SCALE                             # device_scale_factor：1920 → 2560
MAX_PAGE_H = VIEW_H * 3                 # 长页面最多留 3 屏给下滚（CSS 像素）
TWEET_DSF = 5                           # 推文嵌入页 550 CSS 宽 × 5 ≈ 2750 像素，显示约 1300 宽 → 2 倍清晰度
MEDIA_MAX_W = 2600                      # 原图最宽存这么多像素（够 2560 画幅）
TWEET_EMBED = "https://platform.twitter.com/embed/Tweet.html?id={id}&theme=dark&dnt=true&lang=zh-cn&width=550"
UA = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/125.0 Safari/537.36"
ERROR_PAGE_RE = re.compile(r"couldn.t load|could not be loaded|something went wrong|access denied|enable javascript|"
                           r"are you a (?:human|robot)|page not found|404|not found|unusual traffic|请完成验证|页面不存在", re.I)
BLOCK_TITLES = re.compile(r"just a moment|attention required|access denied|are you a human|verify you are|请完成验证|403 forbidden", re.I)
# 标题正常、正文里才有的人机验证（YouTube 在 CI 机房 IP 上：标题照旧是视频名，播放器位置写「请登录，以便我们确认你不是聊天机器人」，
# 11-01 精修版截到了这块）：正文多长都算拦截，退回 og:image（YouTube 的就是视频封面）
BOT_WALL_RE = re.compile(r"confirm you.?re not a bot|确认你不是(?:聊天)?机器人|确认您不是(?:聊天)?机器人", re.I)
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
# 入场动画（淡入 / 模糊渐显 / 上移）：10-24 Kimi 博客在 CI 上截到时正文还是透明的，整页一片灰白。
# 先让动画 / 过渡瞬间到终态，再把正文区里仍几乎透明（< 0.5）/ 模糊的文字块直接显出来。
# 不动：导航 / 页眉页脚 / 弹窗 / 菜单 / aria-hidden；绝对 / 固定定位的块（轮播里叠着的非当前页、下拉层，显出来会叠成一团）；
# 有意做浅的文字（日期、图注常是 0.6~0.8）。
FINISH_ANIM_CSS = ("*,*::before,*::after{animation-duration:0s !important;animation-delay:0s !important;"
                   "transition-duration:0s !important;transition-delay:0s !important}")
REVEAL_JS = """() => {
  const skip = 'nav,header,footer,dialog,[role=dialog],[role=menu],[role=listbox],[aria-hidden=true],[hidden]';
  let n = 0;
  for (const el of document.querySelectorAll('body *')) {
    if (el.closest(skip)) continue;
    const cs = getComputedStyle(el);
    if (cs.display === 'none' || cs.visibility === 'hidden') continue;
    const faded = parseFloat(cs.opacity) < 0.5, blurred = /blur\\(/.test(cs.filter || '');
    if (!faded && !blurred) continue;
    if (cs.position === 'absolute' || cs.position === 'fixed') continue;
    if (!(el.innerText || '').trim()) continue;
    const r = el.getBoundingClientRect();
    if (r.width < 2 || r.height < 2) continue;
    el.style.setProperty('opacity', '1', 'important');
    el.style.setProperty('filter', 'none', 'important');
    n++;
  }
  return n;
}"""
# 截图范围内「看得见」的正文字数：文字所在元素连同祖先的不透明度连乘 ≥ 0.6、没被模糊、在 [0, h) 之内才算；
# 导航 / 页眉页脚里的字不算（空白页光导航就有 70 来字）。
VISIBLE_TEXT_JS = """(h) => {
  const skip = 'nav,header,footer,[role=navigation],[role=banner],[role=contentinfo]';
  const w = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
  let total = 0, node;
  while ((node = w.nextNode())) {
    const t = (node.textContent || '').trim();
    if (t.length < 2) continue;
    let el = node.parentElement, op = 1, ok = true;
    if (!el || el.closest(skip)) continue;
    const r = el ? el.getBoundingClientRect() : null;
    if (!r || r.width < 2 || r.height < 2 || r.top + window.scrollY >= h || r.bottom + window.scrollY <= 0) continue;
    for (; el && el !== document.documentElement; el = el.parentElement) {
      const cs = getComputedStyle(el);
      if (cs.visibility === 'hidden' || cs.display === 'none' || /blur\\(/.test(cs.filter || '')) { ok = false; break; }
      op *= parseFloat(cs.opacity);
      if (op < 0.6) { ok = false; break; }
    }
    if (ok) total += t.length;
  }
  return total;
}"""
VISIBLE_TEXT_MIN = 150                  # 截图范围内看得见的正文少于这么多字 → 再等一轮；几轮后仍不够就判失败，回退 og:image
REVEAL_ROUNDS = 3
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
META_REFRESH_RE = re.compile(r"<meta[^>]+http-equiv=[\"']?refresh[\"']?[^>]*content=[\"'][^\"']*?url=([^\"'>\s]+)", re.I)
RELATED_RE = re.compile(r"<h[1-6]\b[^>]*>\s*(?:<[^>]+>\s*)*(?:related(?!\s+work)|keep reading|read next|more from|recent (?:news|posts)|you (?:may|might) also like|further reading|相关(?:文章|阅读)|延伸阅读|推荐阅读)", re.I)
IMG_LINK_RE = re.compile(r"href\s*=\s*[\"'][^\"']+\.(?:png|jpe?g|webp|gif|avif)(?:\?[^\"']*)?[\"']", re.I)
OG_RE = re.compile(r"<meta[^>]+(?:property|name)=[\"'](?:og:image|twitter:image)[\"'][^>]*content=[\"']([^\"']+)[\"']", re.I)
OG_RE2 = re.compile(r"<meta[^>]+content=[\"']([^\"']+)[\"'][^>]*(?:property|name)=[\"'](?:og:image|twitter:image)[\"']", re.I)
WEEKDAYS = ["周一", "周二", "周三", "周四", "周五", "周六", "周日"]
INTRO_NAME = "intro.png"
OVERLAY_KINDS = ("chapter", "number", "quote")      # 这几类不再是黑底整卡：真实画面做底 + 透明文字叠层
MEDIA_PER_STORY = 3                                 # 每件事最多收几张配图
MEDIA_MIN_W = 600                                   # 配图最窄像素（太小放大了糊）
VIDEO_PER_STORY = 2                                 # 每件事最多收几段视频素材
VIDEO_CLIP_SEC = float(os.environ.get("VIDEO_CLIP_SEC") or 15)        # 只截头这么多秒
VIDEO_SRC_MAX_SEC = float(os.environ.get("VIDEO_SRC_MAX_SEC") or 30)  # 原视频长过这个就不要（多半是整场演讲，不是演示）
VIDEO_MAX_BYTES = 80 * 1024 * 1024                  # 原视频下载上限
VIDEO_HOSTS_YT = ("youtube.com", "m.youtube.com", "youtu.be", "music.youtube.com")
VIDEO_EXT_RE = re.compile(r"\.(mp4|m4v|mov|webm)(\?|$)", re.I)
OG_VIDEO_RE = re.compile(r"<meta[^>]+(?:property|name)=[\"'](?:og:video(?::url|:secure_url)?|twitter:player:stream)[\"'][^>]*content=[\"']([^\"']+)[\"']", re.I)
OG_VIDEO_RE2 = re.compile(r"<meta[^>]+content=[\"']([^\"']+)[\"'][^>]*(?:property|name)=[\"'](?:og:video(?::url|:secure_url)?|twitter:player:stream)[\"']", re.I)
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
    # 「相关文章 / 继续阅读」以下不要；包在指向别的页面的 <a> 里的图是相关文章卡片的缩略图，也不要
    # （10-24 openai.com 原文页的 <main> 里收进了另外两篇文章的封面：一张渐变底、一张「Biome Discovery」）
    cut = RELATED_RE.search(region)
    region = region[:cut.start()] if cut else region
    region = re.sub(r"<a\b([^>]*)>(.*?)</a>",
                    lambda mm: mm.group(0) if "<img" not in mm.group(2).lower() or IMG_LINK_RE.search(mm.group(1)) else "",
                    region, flags=re.S | re.I)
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


ARXIV_ID_RE = re.compile(r"^/(?:abs|pdf|html)/(\d{4}\.\d{4,5}(?:v\d+)?)(?:\.pdf)?/?$")


def arxiv_html_url(url):
    """arXiv 摘要 / PDF 页 → 它的 HTML 版（arxiv.org/html/<id>，结尾不带斜杠：页里的图写成「<id>v5/fig.png」，相对这个地址拼）；
    不是 arXiv 论文页返回 ''。摘要页本身只有文字，没图可配（10-25 那篇论文两镜同一张摘要页，连着约 40 秒）。"""
    if host_of(url) not in ("arxiv.org", "www.arxiv.org"):
        return ""
    m = ARXIV_ID_RE.match(urllib.parse.urlparse(url).path)
    return f"https://arxiv.org/html/{m.group(1)}" if m else ""


def arxiv_figures(html_doc, base_url, limit=2):
    """arXiv HTML 版里论文正文的插图（LaTeXML 给的 <img class="ltx_graphics">），按出现顺序；
    SVG（<object> 或 .svg）跳过：矢量图本身只标 ~450 像素宽，过不了配图下限（10-25 那篇的图全是 SVG，所以那天仍拿不到）。纯解析，不联网。"""
    out = []
    for tag in re.findall(r"<img\b[^>]*>", html_doc or "", re.I):
        if not re.search(r"\bclass\s*=\s*[\"'][^\"']*\bltx_graphics\b", tag, re.I):
            continue
        m = re.search(r"\bsrc\s*=\s*([\"'])(.*?)\1", tag, re.S | re.I)
        if not m:
            continue
        full = urllib.parse.urljoin(base_url, _html.unescape(m.group(2).strip()))
        if safe_url(full) and not IMG_SKIP_RE.search(full) and full not in out:     # IMG_SKIP_RE 已含 .svg
            out.append(full)
        if len(out) >= limit:
            break
    return out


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
    """syndication JSON → 媒体图地址（推文本身，其次被回复的上级推文、被引用的推文）。视频在这里只取封面图，
    视频本身见 tweet_video_urls。"""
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


def tweet_link_card(data):
    """syndication JSON → (链接, 卡片大图)。官方账号发重要消息几乎都附自家博客链接（链接卡片），
    推文本身没有图（10-24 OpenAI / Anthropic 两条都是这样，配图 0 张、一张推文截图撑了 50 秒）。
    链接取卡片的 t.co，其次正文里第一个非推特链接；都是原样返回，要跟一次跳转才是原文地址。"""
    if not isinstance(data, dict):
        return "", ""
    card = data.get("card") or {}
    bv = card.get("binding_values") or {}
    link = card.get("url") or ((bv.get("card_url") or {}).get("string_value") or "")
    if not link:
        ents = [(data.get("entities") or {}), ((data.get("note_tweet") or {}).get("entities") or {})]
        for e in ents:
            for u in e.get("urls") or []:
                x = (u or {}).get("expanded_url") or ""
                if x and host_of(x) not in TWEET_HOSTS:
                    link = x
                    break
            if link:
                break
    img = ""
    for k in ("photo_image_full_size_original", "summary_photo_image_original", "thumbnail_image_original",
              "photo_image_full_size_large", "summary_photo_image_large"):
        img = (((bv.get(k) or {}).get("image_value") or {}).get("url") or "")
        if img:
            break
    return safe_url(link), safe_url(img)


def tweet_video_urls(data, _depth=0):
    """syndication JSON → 视频：每条 {url, dur_sec}（mediaDetails 里 type=video / animated_gif 的 video_info.variants 取最高码率的 mp4；
    推文本身，其次上级 / 被引用推文）。dur_sec 没有就是 0（下载后再量）。"""
    out = []
    if not isinstance(data, dict) or _depth > 2:
        return out
    for m in data.get("mediaDetails") or []:
        if not isinstance(m, dict) or m.get("type") not in ("video", "animated_gif"):
            continue
        info = m.get("video_info") or {}
        best, best_br = "", -1
        for v in info.get("variants") or []:
            if not isinstance(v, dict) or "mp4" not in (v.get("content_type") or ""):
                continue
            try:
                br = int(v.get("bitrate") or 0)
            except (TypeError, ValueError):
                br = 0
            u = v.get("url") or ""
            if u and br > best_br and safe_url(u):
                best, best_br = u, br
        if best and best not in [o["url"] for o in out]:
            try:
                dur = float(info.get("duration_millis") or info.get("durationMillis") or 0) / 1000
            except (TypeError, ValueError):
                dur = 0.0
            out.append({"url": best, "dur_sec": round(dur, 2)})
    for key in ("parent", "quoted_tweet"):
        out += [v for v in tweet_video_urls(data.get(key), _depth + 1) if v["url"] not in [o["url"] for o in out]]
    return out


def article_videos(html_doc, base_url, limit=3):
    """文章页里的视频直链：og:video / og:video:url / og:video:secure_url / twitter:player:stream，以及 <video src> / <video><source src>。
    只收 http(s) 且看起来是文件（.mp4 / .webm / .mov，或 og:video:type 说是 video/*）的地址；YouTube / Vimeo 这类播放器页不算
    （YouTube 由 youtube_clip 单独处理，默认关）。纯解析，不联网。"""
    out = []
    doc = html_doc or ""

    def add(u):
        u = _html.unescape((u or "").strip())
        if not u or u.startswith("data:"):
            return
        full = urllib.parse.urljoin(base_url, u)
        if not safe_url(full) or full in out or host_of(full) in VIDEO_HOSTS_YT or "vimeo.com" in host_of(full):
            return
        if not VIDEO_EXT_RE.search(full) and "video" not in full.lower():
            return
        out.append(full)

    for m in list(OG_VIDEO_RE.finditer(doc)) + list(OG_VIDEO_RE2.finditer(doc)):
        add(m.group(1))
    for tag in re.findall(r"<video\b[^>]*>", doc, re.I):
        m = re.search(r"\bsrc\s*=\s*([\"'])(.*?)\1", tag, re.S | re.I)
        if m:
            add(m.group(2))
    for block in re.findall(r"<video\b.*?</video>", doc, re.S | re.I):
        for m in re.finditer(r"<source\b[^>]*\bsrc\s*=\s*([\"'])(.*?)\1", block, re.S | re.I):
            add(m.group(2))
    return out[:limit]


def is_youtube(url):
    return host_of(url) in VIDEO_HOSTS_YT


def yt_clips_enabled():
    """YouTube 片段下载开关：默认关（下载违反 YouTube 服务条款，上传后可能被 Content ID 认领）。"""
    return os.environ.get("VIDEO_YT_CLIPS", "0") == "1"


def video_clips_enabled():
    return os.environ.get("VIDEO_CLIPS", "1") != "0" and bool(shutil.which("ffmpeg")) and bool(shutil.which("ffprobe"))


def download_file(url, dst, max_bytes=VIDEO_MAX_BYTES, timeout=30):
    """把一个 http(s) 文件流式下到 dst（超过 max_bytes 就停并抛错）。"""
    if not safe_url(url):
        raise ValueError("不是可用的 http(s) 地址")
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "*/*"})
    got = 0
    with urllib.request.urlopen(req, timeout=timeout) as r, open(dst, "wb") as f:
        while True:
            chunk = r.read(1 << 20)
            if not chunk:
                break
            got += len(chunk)
            if got > max_bytes:
                raise RuntimeError(f"文件超过 {max_bytes >> 20} MB")
            f.write(chunk)
    return got


def probe_duration(path):
    try:
        out = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration",
                              "-of", "default=noprint_wrappers=1:nokey=1", path], capture_output=True, text=True, timeout=60)
        return float(out.stdout.strip())
    except Exception:
        return 0.0


def trim_video(src, dst, keep_sec=None, runner=None):
    """原视频 → 头 keep_sec 秒、静音、≤ 画幅宽、30fps、H.264（合成时还会按段重编，这里只求小而干净）。返回成片里能用的秒数。"""
    keep = float(keep_sec or VIDEO_CLIP_SEC)
    run = runner or (lambda args: subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y"] + args,
                                                 capture_output=True, text=True, timeout=600))
    r = run(["-i", src, "-t", f"{keep:.3f}", "-an", "-vf", f"scale='min({W},iw)':-2,fps=30", "-c:v", "libx264",
             "-preset", "veryfast", "-crf", "20", "-pix_fmt", "yuv420p", "-movflags", "+faststart", dst])
    if getattr(r, "returncode", 0) != 0:
        raise RuntimeError((getattr(r, "stderr", "") or "ffmpeg 失败")[-200:])
    dur = probe_duration(dst) if runner is None else keep
    if not dur:
        raise RuntimeError("截出来的片段读不出时长")
    return round(min(dur, keep), 2)


def fetch_video_clip(url, dst, dur_hint=0.0, max_sec=None, keep_sec=None):
    """一个视频直链 → dst（story_<id>_vK.mp4）。原视频比 max_sec 长（事先知道或下载后量出）就不要。返回片段秒数；不合格抛错。"""
    max_sec = float(max_sec or VIDEO_SRC_MAX_SEC)
    if dur_hint and dur_hint > max_sec:
        raise RuntimeError(f"原视频 {dur_hint:.0f}s，超过 {max_sec:.0f}s 不收")
    tmp = dst + ".src.tmp"
    try:
        download_file(url, tmp)
        dur = probe_duration(tmp)
        if not dur:
            raise RuntimeError("下载的文件不是可读的视频")
        if dur > max_sec + 0.5:
            raise RuntimeError(f"原视频 {dur:.0f}s，超过 {max_sec:.0f}s 不收")
        return trim_video(tmp, dst, keep_sec)
    finally:
        if os.path.exists(tmp):
            os.remove(tmp)


def youtube_clip(url, dst, keep_sec=None):
    """VIDEO_YT_CLIPS=1 时用 yt-dlp 截 YouTube 视频前 keep_sec 秒（≤1440p、无声）。默认不启用：
    下载 YouTube 视频违反其服务条款，把片段放进成片上传后可能被 Content ID 认领 / 下架，作者自担风险。"""
    if not yt_clips_enabled():
        raise RuntimeError("YouTube 片段下载默认关闭（VIDEO_YT_CLIPS=1 才开）")
    if not shutil.which("yt-dlp"):
        raise RuntimeError("没有 yt-dlp")
    keep = float(keep_sec or VIDEO_CLIP_SEC)
    tmp = dst + ".yt.mp4"
    r = subprocess.run(["yt-dlp", "--no-playlist", "--quiet", "--no-warnings", "-f", "bv*[height<=1440][ext=mp4]/bv*[ext=mp4]/bv*",
                        "--download-sections", f"*0-{int(keep)}", "--force-keyframes-at-cuts", "-o", tmp, url],
                       capture_output=True, text=True, timeout=600)
    if r.returncode != 0 or not os.path.exists(tmp):
        raise RuntimeError((r.stderr or "yt-dlp 失败")[-200:])
    try:
        return trim_video(tmp, dst, keep)
    finally:
        if os.path.exists(tmp):
            os.remove(tmp)


IMG_DUP_BITS = 10                    # 两张图 64 位差异哈希相差不超过这么多位 → 当成同一张（只是尺寸 / 压缩 / 裁边不同）


def image_dhash(path):
    """64 位差异哈希（ffmpeg 缩成 9×8 灰度）；没有 ffmpeg / 读不了 → None（不去重，照旧收）。
    10-24：推文卡片大图、原文 og:image、原文头图是同一张火车图的三个地址，按地址去重拦不住。"""
    if not shutil.which("ffmpeg") or not os.path.isfile(path):
        return None
    try:
        r = subprocess.run(["ffmpeg", "-v", "error", "-i", path, "-vf", "scale=9:8:flags=area,format=gray",
                            "-frames:v", "1", "-f", "rawvideo", "-"], capture_output=True, timeout=20)
    except Exception:
        return None
    px = r.stdout
    if r.returncode or len(px) != 72:
        return None
    bits = 0
    for y in range(8):
        for x in range(8):
            bits = (bits << 1) | (px[y * 9 + x] > px[y * 9 + x + 1])
    return bits


def near_dup(h, known):
    return h is not None and any(k is not None and bin(h ^ k).count("1") <= IMG_DUP_BITS for k in known)


def raw_image_html(img):
    """原图页：只放一张图（不套外框、不带品牌字），由 render_raw_image 截这张图本身。img 是 data URI 或 http(s) 地址——
    后者来自第三方页面 meta / 正文，是不可信输入，只放行 http(s) 并转义。"""
    if not img.startswith("data:image/"):
        img = safe_url(img)
    if not img:
        raise ValueError("没有可用的图片地址")
    return ('<!DOCTYPE html><html><head><meta charset="UTF-8"><style>*{margin:0;padding:0}html,body{background:#000}'
            'img{display:block}</style></head><body>'
            f'<img id="raw" src="{esc(img)}"></body></html>')


def scale_sentences(sentences, k):
    """SENTENCES_JS 给的是 CSS 像素坐标；截图按 device_scale_factor=k 截，坐标也按 k 放大成截图像素。"""
    if not k or abs(k - 1) < 1e-9:
        return sentences
    out = []
    for c in sentences or []:
        if not isinstance(c, dict):
            continue
        d = dict(c)
        d["lines"] = [{**l, "x": l["x"] * k, "y": l["y"] * k, "width": l["width"] * k, "height": l["height"] * k}
                      for l in (c.get("lines") or []) if isinstance(l, dict)]
        out.append(d)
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


def plan_for(shot, stories, nth=0):
    """镜头 → (method, url)。method ∈ card / tweet / page。
    nth = 这一镜是这件事的第几个截图镜头（0 起）。推文类且找到了它链接的原文（story.linked_url）时，
    第一个截图镜头截推文，其余截原文页（各划亮一句不同的原文），不再一张推文图反复用。"""
    if shot.get("kind") != "screenshot":
        return "card", ""
    story = stories.get(shot.get("story")) or {}
    url = story.get("url", "")
    if not url:
        return "card", ""
    if not tweet_id(url):
        return "page", url
    linked = story.get("linked_url") or ""
    return ("page", linked) if (nth and linked) else ("tweet", url)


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
        agenda = "".join(f"<span><b>{i:02d}</b> {esc(t)}</span>" for i, t in enumerate(ctx.get("agenda") or [], 1))
        agenda = f'<div class="agenda">{agenda}</div>' if agenda and not shot.get("cover") else ""
        if shot.get("number") and not shot.get("cover"):
            num = shot["number"]
            return (f'<div class="body"><div class="kicker">今日 AI</div><div class="bar"></div>'
                    f'<div class="n {_len_class(num, 6, 10)}">{esc(num)}</div>'
                    f'<div class="label">{esc(shot.get("label"))}</div>{agenda}</div>')
        return (f'<div class="body"><div class="kicker">今日 AI</div><div class="bar"></div>'
                f'<div class="big">{esc(ctx.get("cover_title") or ctx["headline"])}</div>{agenda}</div>')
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
                f'<div class="url">{esc(ctx["site"])}</div></div>')
    # title：截图兜底
    return (f'<div class="body"><div class="kicker">{esc((story or {}).get("source") or "来源")}</div><div class="bar"></div>'
            f'<div class="big">{esc((story or {}).get("title"))}</div>{src}</div>')


def card_html(shot, story, ctx, tpl=None):
    tpl = tpl or open(TEMPLATE, encoding="utf-8").read()
    kind = shot.get("kind")
    body_cls = {"screenshot": "title"}.get(kind, kind)
    if shot.get("overlay"):
        body_cls += " overlay"
    neuron = f'<img class="neuron" src="{ctx["neuron"]}">' if ctx.get("neuron") else ""
    return (tpl.replace("{{KIND}}", body_cls).replace("{{BODY}}", card_body(shot, story, ctx))
            .replace("{{DATE}}", esc(ctx["date"])).replace("{{BRAND}}", esc(ctx["brand"]))
            .replace("{{PRODUCT}}", esc(ctx["product"]))
            .replace("{{NEURON}}", neuron))


def card_anim_enabled():
    return os.environ.get("VIDEO_CARD_ANIM", "0") == "1"


def anim_js():
    with open(ANIM_JS, encoding="utf-8") as f:
        return f.read()


def anim_pattern(shot_id):
    """入场动效帧的文件名模式。故意不用 shot_ 前缀：素材包按 shot_*.png 收文件，这些帧（每镜 30 张）不该进去。"""
    return f"anim_{int(shot_id):02d}_%03d.png"


def clear_anim(out_dir, shot_id):
    prefix = f"anim_{int(shot_id):02d}_"
    try:
        for name in os.listdir(out_dir):
            if name.startswith(prefix) and name.endswith(".png"):
                os.remove(os.path.join(out_dir, name))
    except OSError:
        pass


# ─────────────────────────────────────────────────────────
# Playwright 抓取
# ─────────────────────────────────────────────────────────
class Capturer:
    """一个浏览器抓完整期。三个 public 方法都返回 (image_kind, height) 或抛异常。"""

    def __init__(self, browser, ctx, tpl):
        self.browser, self.ctx, self.tpl = browser, ctx, tpl

    def _page(self, w=VIEW_W, h=VIEW_H, dsf=DSF):
        return self.browser.new_page(viewport={"width": w, "height": h}, device_scale_factor=dsf,
                                     color_scheme="dark", user_agent=UA, locale="zh-CN")

    def render_card(self, shot, story, out_png, transparent=False):
        """卡片：模板按 1920×1080 排版，dsf=4/3 截成 2560×1440（文字层透明 PNG 同一条路，口号 / 字号完全一致）。"""
        page = self._page()
        try:
            try:
                page.set_content(card_html(shot, story, self.ctx, self.tpl), wait_until="networkidle", timeout=20000)
                page.evaluate("() => document.fonts.ready")
            except Exception as e:      # 字体 / 网络慢：按现状截
                print(f"    提示：卡片等字体超时，按现状截图（{e.__class__.__name__}）", file=sys.stderr)
            page.locator(".stage").screenshot(path=out_png, omit_background=transparent)
        finally:
            page.close()
        return "card", H

    def render_card_anim(self, shot, story, out_dir, transparent=True, static_png=None):
        """卡片的入场动效：同一份模板逐帧截图（注入 video_card_anim.js，逐帧调 window.__seek(秒)），存成 anim_NN_000.png…（与静态卡同一画幅）。
        返回 {"pattern", "frames", "fps"}。模板没有动效、截图失败都抛异常（调用方照旧用静态卡）。
        static_png：全部帧截成之后，把同一个页面的终态再截一张覆盖到这个路径（静态文字层）。两个页面各自加载字体，
        时机不同就可能差几个像素、甚至一边是回退字体；静态层和动效帧出自同一个页面，接上才一定不跳。"""
        pattern = anim_pattern(shot["id"])
        clear_anim(out_dir, shot["id"])
        page = self._page()
        try:
            try:
                page.set_content(card_html(shot, story, self.ctx, self.tpl), wait_until="networkidle", timeout=20000)
                page.evaluate("() => document.fonts.ready")
            except Exception as e:      # 字体 / 网络慢：按现状截（和静态卡同一个策略，两边一致）
                print(f"    提示：卡片等字体超时，按现状截图（{e.__class__.__name__}）", file=sys.stderr)
            page.evaluate(anim_js())                 # 模板不带脚本：动效代码现注入（templates/video_card_anim.js）
            sec = float(page.evaluate("() => (typeof window.__seek === 'function' && window.__animSec) || 0"))
            n = int(round(sec * FPS))
            if n < 2:
                raise RuntimeError("模板里没有入场动效（window.__seek）")
            stage = page.locator(".stage")
            for i in range(n):
                page.evaluate("(t) => window.__seek(t)", i / FPS)
                stage.screenshot(path=os.path.join(out_dir, pattern % i), omit_background=transparent)
            if static_png:
                page.evaluate("(t) => window.__seek(t)", sec + 1.0)          # 终态
                tmp_png = static_png + ".tmp.png"
                stage.screenshot(path=tmp_png, omit_background=transparent)
                os.replace(tmp_png, static_png)                              # 截成了才换上，原来那张不会被半截文件顶掉
        except Exception:
            clear_anim(out_dir, shot["id"])          # 半截的帧不留
            raise
        finally:
            page.close()
        return {"pattern": pattern, "frames": n, "fps": FPS}

    def render_overlay(self, shot, story, out_png):
        """章节 / 数字 / 引语的文字层：透明 PNG，叠在真实画面上。"""
        self.render_card(dict(shot, overlay=True), story, out_png, transparent=True)
        return "overlay", H

    def render_raw_image(self, img, out_png, min_w=0, max_w=MEDIA_MAX_W):
        """一张图（http(s) 地址或 data URI）→ 原图 PNG（不套外框、不带品牌字；合成时再做模糊底 + 居中）。
        宽超过 max_w 的按比例缩到 max_w；比 min_w 窄或比例离谱的抛错（让调用方回退）。返回 (宽, 高) 像素。"""
        page = self._page(VIEW_W, VIEW_H, dsf=1)
        try:
            page.set_content(raw_image_html(img), wait_until="load", timeout=20000)
            try:
                page.wait_for_function("() => { const i = document.getElementById('raw'); return i && i.complete; }", timeout=15000)
            except Exception:
                pass
            size = page.evaluate("() => { const i = document.getElementById('raw');"
                                 " return (i && i.complete) ? [i.naturalWidth, i.naturalHeight] : [0, 0]; }")
            if not size or size[0] <= 0 or size[1] <= 0:
                raise RuntimeError("图片没有加载出来")
            nw, nh = int(size[0]), int(size[1])
            if min_w and (nw < min_w or not (0.4 <= nw / max(nh, 1) <= 3.6)):
                raise RuntimeError(f"图片太小或比例不合适（{nw}×{nh}）")
            w = min(nw, max_w)
            h = max(1, int(round(nh * w / nw)))
            page.set_viewport_size({"width": w, "height": h})
            page.evaluate("([w, h]) => { const i = document.getElementById('raw'); i.width = w; i.height = h; }", [w, h])
            page.locator("#raw").screenshot(path=out_png)
        finally:
            page.close()
        return w, h

    def linked_article(self, url):
        """推文 → 它链接的原文地址（跟一次 t.co 跳转）；没有链接 / 链到推特自己 / 打不开 → ""。"""
        tid = tweet_id(url)
        if not tid:
            return ""
        _, _, raw = http_get(SYNDICATION.format(id=tid, token=syndication_token(tid)), timeout=15)
        link, _ = tweet_link_card(json.loads(raw))
        if not link:
            return ""
        final, _, doc = http_get(link, timeout=15)
        if host_of(final or "") == "t.co":             # t.co 对脚本不发 30x，回一页 meta refresh：从里面取目标地址
            m = META_REFRESH_RE.search(doc or "")
            final = _html.unescape(m.group(1)) if m else ""
        final = safe_url(final or "")
        return "" if not final or host_of(final) in TWEET_HOSTS + ("t.co",) else final

    def collect_media(self, story, out_dir, limit=MEDIA_PER_STORY, avoid=()):
        """这件事的素材：配图（推文媒体含上级推文 / 文章里的大图 / 其它出处页面的 og:image → story_<id>_mK.png 原图）
        和视频片段（推文视频 / 文章页 <video> / og:video 直链 → story_<id>_vK.mp4，头 15 秒、静音；YouTube 只在 VIDEO_YT_CLIPS=1 时）。
        拿不到就少拿，不抛错。返回 media 列表：图片是文件名，视频是 {file, kind, dur_sec, src}。
        avoid = 这件事已经用作镜头画面的图片路径：和它们（或彼此）看起来是同一张的配图不收，换下一个候选。"""
        cands, vcands = [], []
        url = story.get("url", "")
        tid = tweet_id(url)
        try:
            if tid:
                _, _, raw = http_get(SYNDICATION.format(id=tid, token=syndication_token(tid)), timeout=15)
                data = json.loads(raw)
                cands += tweet_media_urls(data)
                vcands += tweet_video_urls(data)
                _, card_img = tweet_link_card(data)          # 链接卡片的大图 + 原文里的大图
                if card_img:
                    cands.append(card_img)
                linked = story.get("linked_url")
                if linked:
                    final, _, doc = http_get(linked, timeout=15)
                    cands += article_images(doc, final or linked)
            elif is_youtube(url):
                vcands.append({"url": url, "dur_sec": 0.0, "youtube": True})
            else:
                final, _, doc = http_get(url, timeout=15)
                cands += article_images(doc, final or url)
                vcands += [{"url": v, "dur_sec": 0.0} for v in article_videos(doc, final or url)]
                ax = arxiv_html_url(final or url)
                if ax:                                   # arXiv：摘要页没图，去 HTML 版拿正文插图（没有 HTML 版就算了）
                    try:
                        _, _, hdoc = http_get(ax, timeout=15)
                        cands = arxiv_figures(hdoc, ax) + cands
                    except Exception:
                        pass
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
        known = [image_dhash(p) for p in avoid]
        sid = re.sub(r"[^A-Za-z0-9_-]", "_", str(story.get("id") or "x"))[:24]     # 事件编号来自模型输出，别直接进文件名
        for c in cands:
            key = re.sub(r"[?#].*$", "", c)
            if key in seen or len(files) >= limit:
                continue
            seen.add(key)
            name = f"story_{sid}_m{len(files) + 1}.png"
            path = os.path.join(out_dir, name)
            try:
                self.render_raw_image(c, path, min_w=MEDIA_MIN_W)
            except Exception as e:
                print(f"    提示：配图不可用 {c[:70]}（{str(e)[:50]}）", file=sys.stderr)
                continue
            h = image_dhash(path)
            if near_dup(h, known):
                os.remove(path)
                continue
            known.append(h)
            files.append(name)
        files += self.collect_videos(vcands, out_dir, sid)
        return files

    def collect_videos(self, vcands, out_dir, sid, limit=VIDEO_PER_STORY):
        """视频候选 → story_<id>_vK.mp4。没有 ffmpeg / VIDEO_CLIPS=0 → 一个不收。YouTube 候选只在 VIDEO_YT_CLIPS=1 时处理。"""
        out = []
        if not vcands or not video_clips_enabled():
            return out
        seen = set()
        for v in vcands:
            u = v.get("url") or ""
            key = re.sub(r"[?#].*$", "", u)
            if not u or key in seen or len(out) >= limit:
                continue
            seen.add(key)
            if v.get("youtube") and not yt_clips_enabled():
                print(f"    提示：{sid} 是 YouTube 页面，视频片段默认不下载（VIDEO_YT_CLIPS=1 才开；见部署指南）", file=sys.stderr)
                continue
            name = f"story_{sid}_v{len(out) + 1}.mp4"
            dst = os.path.join(out_dir, name)
            try:
                dur = youtube_clip(u, dst) if v.get("youtube") else fetch_video_clip(u, dst, dur_hint=float(v.get("dur_sec") or 0))
                out.append({"file": name, "kind": "video", "dur_sec": dur, "src": u})
            except Exception as e:
                if os.path.exists(dst):
                    os.remove(dst)
                print(f"    提示：视频素材不可用 {u[:70]}（{str(e)[:60]}）", file=sys.stderr)
        return out

    def _prepare_page(self, page):
        """截图前的整理：藏 cookie 条 → 逐屏下滚触发懒加载 / 入场动画 → 动画到终态 → 取消吸顶 → 确认正文看得见。返回截图高度（CSS 像素）。"""
        page.add_style_tag(content=HIDE_CSS)
        # 一屏一屏往下滚到截图范围底部，触发懒加载图片和「滚到才出现」的入场动画，再回顶
        page.evaluate("""async (maxH) => {
          const end = Math.min(document.body.scrollHeight, maxH);
          for (let y = 0; y < end; y += Math.round(window.innerHeight * 0.8)) {
            window.scrollTo(0, y); await new Promise(r => setTimeout(r, 150));
          }
          window.scrollTo(0, end);
        }""", MAX_PAGE_H)
        page.wait_for_timeout(600)
        page.evaluate("() => window.scrollTo(0, 0)")
        page.wait_for_timeout(300)
        page.add_style_tag(content=FINISH_ANIM_CSS)
        # 整页截图时 fixed / sticky 的导航会被钉在截图中段（按截图时的滚动位置拼接）。
        # 把它们放回文档流：fixed → absolute（留在页顶原位），sticky → static。
        page.evaluate(UNSTICK_JS)
        total = page.evaluate("() => Math.max(document.body.scrollHeight, document.documentElement.scrollHeight)")
        h_css = int(max(VIEW_H, min(total or VIEW_H, MAX_PAGE_H)))
        # 正文还没显出来（入场动画没走完 / 按滚动位置渐显）：强制显出、等一下再数，几轮都不够就判失败走 og:image
        for rnd in range(REVEAL_ROUNDS):
            page.evaluate(REVEAL_JS)
            page.wait_for_timeout(300)
            seen = page.evaluate(VISIBLE_TEXT_JS, h_css)
            if seen >= VISIBLE_TEXT_MIN:
                break
            if rnd == REVEAL_ROUNDS - 1:
                raise RuntimeError(f"截图范围内看得见的正文只有 {seen} 字（入场动画没走完 / 正文在很下面）")
            page.wait_for_timeout(2500)
        return h_css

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
            if BOT_WALL_RE.search(body_text):
                raise RuntimeError("拦截页：正文里是人机验证")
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
            # 有的站加载完还会再跳（openai.com/news 按语言连跳两次到 /zh-Hans-CN/news/），整理到一半页面就换了：等它停下来重来，最多 3 次
            for attempt in range(3):
                try:
                    h_css = self._prepare_page(page)
                    break
                except Exception as e:
                    if attempt == 2 or not re.search(r"context was destroyed|navigat", str(e), re.I):
                        raise
                    try:
                        page.wait_for_load_state("networkidle", timeout=8000)
                    except Exception:
                        pass
                    page.wait_for_timeout(1000)
            page.screenshot(path=out_png, full_page=True, clip={"x": 0, "y": 0, "width": VIEW_W, "height": h_css})
            h = int(round(h_css * DSF))                     # 分镜表 / 合成 / 划亮片段都用截图像素
            sentences = []
            if want_sentences:
                try:
                    sentences = scale_sentences(page.evaluate(EV.SENTENCES_JS, h_css) or [], DSF)
                except Exception as e:
                    print(f"    提示：取原文句子失败，这镜不划亮（{str(e)[:60]}）", file=sys.stderr)
        finally:
            page.close()
        return ("page", h, sentences) if want_sentences else ("page", h)

    def capture_tweet(self, url, out_png, story):
        """官方嵌入页里推文本体（article）的截图，存原图（约 2750 像素宽；合成时居中显示约 1300 宽，模糊底）。"""
        tid = tweet_id(url)
        page = self._page(640, 1400, dsf=TWEET_DSF)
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
            box = el.bounding_box() or {}
            el.screenshot(path=out_png)
        finally:
            page.close()
        return "tweet", int(round(float(box.get("height") or VIEW_H) * TWEET_DSF))

    def capture_og(self, url, out_png, story):
        """og:image 原图（不套外框；合成时模糊底 + 居中）。"""
        final, ctype, doc = http_get(url, timeout=15)
        img = og_image(doc, final or url)
        if not img:
            raise RuntimeError("页面没有 og:image")
        _, h = self.render_raw_image(img, out_png, min_w=MEDIA_MIN_W)
        return "og", int(h)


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
    # 推文类事件：先找出推文链接的原文（写回 story.linked_url，复用分镜时不再重找）
    if not cards_only and hasattr(cap, "linked_article"):
        for st in sl.get("stories", []):
            if tweet_id(st.get("url", "")) and "linked_url" not in st:
                try:
                    st["linked_url"] = cap.linked_article(st["url"])
                except Exception as e:                  # 网络错误不记空值：下次重跑还会再找（空值只记「确实没链接」）
                    log(f"  [原文] {st['id']} 找推文链接的原文失败（{str(e)[:60]}）")
                    continue
                if st["linked_url"]:
                    log(f"  [原文] {st['id']} 推文链接到 {st['linked_url'][:80]}")
    nth_of, seen_n = {}, {}
    for shot in sl["shots"]:
        if shot.get("kind") == "screenshot":
            k = shot.get("story")
            nth_of[shot["id"]] = seen_n.get(k, 0)
            seen_n[k] = seen_n.get(k, 0) + 1
    for shot in sl["shots"]:
        if only and shot["id"] not in only:
            continue
        if shot.get("kind") in OVERLAY_KINDS and not cards_only and hasattr(cap, "render_overlay"):
            overlay_shots.append(shot)          # 第二步统一处理：要等本件事的截图 / 配图都落盘才知道拿哪张做底
            continue
        story = stories.get(shot.get("story"))
        method, url = plan_for(shot, stories, nth_of.get(shot["id"], 0))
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
            if url != (story or {}).get("url") and tweet_id((story or {}).get("url", "")):     # 原文页抓不到 → 退回截推文
                turl = story["url"]
                chain.append(("tweet", lambda: cap.capture_tweet(turl, out_png, story)))
        chain.append(("card", lambda: cap.render_card(shot, story, out_png)))
        shot.pop("image", None)
        shot.pop("evidence", None)
        shot.pop("source", None)
        for name, fn in chain:
            try:
                kind, h, *rest = fn()
                shot.update({"image": fname, "image_kind": kind, "image_h": int(h)})
                if url:
                    # 原文页退回截推文时，角标和来源都跟推文走（不然推文图上标着原文站点）
                    src = url if kind != "tweet" else (story or {}).get("url", url)
                    shot["host"] = host_of(src)
                    if kind != "card":                    # 画面来源：合成时同一来源的几张截图算同一张画面（连续上屏限时）
                        shot["source"] = src
                note = ""
                if kind == "page" and rest:
                    sid = shot.get("story")
                    picks = [p for p in EV.rank(rest[0], story.get("summary_en"), int(h),
                                                shot.get("narration") or "", story.get("title") or "", image_w=W)
                             if p["text"] not in quoted.get(sid, set())]
                    if picks:
                        shot["evidence"] = dict(EV.to_evidence(picks[0]), image_w=W)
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
    # 配图 / 视频素材：每件事的文章大图 / 推文媒体 / 其它出处的 og:image / 视频片段。已经抓过且文件还在就不重抓。
    if not cards_only and hasattr(cap, "collect_media"):
        for st in sl.get("stories", []):
            have = [m for m in (st.get("media") or []) if media_file(m) and os.path.isfile(os.path.join(out_dir, media_file(m)))]
            if have and (not only or not any(sh.get("story") == st["id"] for sh in sl["shots"] if sh["id"] in only)):
                st["media"] = have
                continue
            used = [os.path.join(out_dir, sh["image"]) for sh in sl["shots"]
                    if sh.get("story") == st["id"] and sh.get("image_kind") in ("tweet", "og") and sh.get("image")]
            try:
                takes_avoid = "avoid" in inspect.signature(cap.collect_media).parameters     # 测试用的假抓取器可能没有这个参数
                st["media"] = (cap.collect_media(st, out_dir, avoid=used) if used and takes_avoid else cap.collect_media(st, out_dir))
            except Exception as e:
                st["media"] = []
                log(f"  [配图] {st['id']} 失败（{str(e)[:80]}）")
            nv = sum(1 for m in st["media"] if isinstance(m, dict) and m.get("kind") == "video")
            log(f"  [配图] {st['id']} → {len(st['media']) - nv} 张" + (f" + {nv} 段视频" if nv else ""))
    # 叠层镜头（章节 / 数字 / 引语）：底图 = 本件事的来源画面（网页截图 / 推文原图 / og 原图，其次第一张配图），
    # 同一件事的几张卡用同一张底图（不同事件自然换色调）；合成时模糊压暗铺满，文字另出一张透明 PNG。
    # 没有底图可用或文字层失败 → 回退成原来的黑底整卡。
    for shot in overlay_shots:
        story = stories.get(shot.get("story"))
        fname = f"shot_{shot['id']:02d}.png"
        out_png = os.path.join(out_dir, fname)
        ov_name = f"shot_{shot['id']:02d}_overlay.png"
        src = overlay_source(sl, shot.get("story"), out_dir)
        shot.pop("overlay", None)
        shot.pop("overlay_anim", None)
        done = False
        if src:
            try:
                cap.render_overlay(shot, story, os.path.join(out_dir, ov_name))
                shot.update({"image": src, "image_kind": "bg", "image_h": H, "overlay": ov_name})
                anim = ""
                if card_anim_enabled() and hasattr(cap, "render_card_anim"):
                    try:                        # 入场动效：同一份模板再逐帧截 1 秒；失败照旧只用静态文字层
                        shot["overlay_anim"] = cap.render_card_anim(dict(shot, overlay=True), story, out_dir,
                                                                    static_png=os.path.join(out_dir, ov_name))
                        anim = f" · 入场动效 {shot['overlay_anim']['frames']} 帧"
                    except Exception as e:
                        anim = f" · 入场动效没截成（{str(e)[:60]}）"
                log(f"  [{shot['id']:02d}] {shot['kind']:<10} → 叠层 · 底图 {src}{anim}")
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
    # 封面（YouTube 缩略图用，publish_youtube 读 intro.png）：封面标题大字。冷开场之后它不再进时间轴；
    # 只有显式设了 VIDEO_INTRO_SEC>0 才把它放进正片前面当片头（老行为）。失败不算失败。
    if not only:
        try:
            cap.render_card({"kind": "hook", "cover": True}, None, os.path.join(out_dir, INTRO_NAME))
            sl["cover_image"] = INTRO_NAME
            if float(os.environ.get("VIDEO_INTRO_SEC") or 0) > 0:
                sl["intro_image"] = INTRO_NAME
            else:
                sl.pop("intro_image", None)
            log("  [封面] cover → card" + ("（并作片头）" if sl.get("intro_image") else "（不进时间轴）"))
        except Exception as e:
            sl.pop("intro_image", None)
            sl.pop("cover_image", None)
            log(f"  [封面] 渲染失败（{str(e)[:80]}），缩略图将不设")
    return failed


def media_file(m):
    """media 里的一项 → 文件名（图片是 str，视频是 {file,…}）。"""
    if isinstance(m, str):
        return m
    if isinstance(m, dict) and isinstance(m.get("file"), str):
        return m["file"]
    return ""


def overlay_source(sl, story_id, out_dir):
    """章节 / 数字 / 引语卡的底图文件名：这件事第一个有画面的截图镜头（网页截图 / 推文原图 / og 原图），
    其次第一张配图（视频不算）。同一件事每张卡都拿到同一张。没有就返回 ''。"""
    for x in sl.get("shots") or []:
        if x.get("kind") == "screenshot" and x.get("story") == story_id and x.get("image") \
                and x.get("image_kind") in ("page", "tweet", "og") and os.path.isfile(os.path.join(out_dir, x["image"])):
            return x["image"]
    for st in sl.get("stories") or []:
        if st.get("id") != story_id:
            continue
        for m in st.get("media") or []:
            if isinstance(m, str) and os.path.isfile(os.path.join(out_dir, m)):
                return m
    return ""


def build_ctx(sl):
    site = (os.environ.get("SITE_BASE_URL") or f"https://{DOMAIN}").replace("https://", "").replace("http://", "").rstrip("/")
    return {"brand": BRAND_ZH, "product": PRODUCT_ZH, "site": site,
            "date": date_display(sl.get("date", "")), "headline": sl.get("headline", ""),
            "cover_title": sl.get("cover_title", ""),
            # 目录条 = 除头条外的其余几件（头条在开场卡上已经是大数字，不再列）；口播不报件数，名字只在画面上
            "agenda": [x.get("label") for x in sl.get("shots") or [] if x.get("kind") == "chapter" and x.get("label")][1:],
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
