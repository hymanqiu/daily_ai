#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
AI内参日报 · 微信公众号分发素材包（图文版 + 封面图）
══════════════════════════════════════════════════════════════════════════
仿照 daily-stock 的 build_syndication.py，但更简单更稳：daily-stock 要用 Playwright
去「爬自己生成的 HTML」抽正文，而本项目有干净的结构化 data/digest_<date>.json，
所以微信正文直接从 JSON 渲染——绝不漏内容、也不受页面结构漂移影响。

产出 site/wechat/<slug>/ 一整包：
  - wechat_<slug>.html   微信图文（全内联样式、单列；可直接全选复制进秀米/135/公众号编辑器）
  - cover_wide.png       封面·宽图 1200×510(2.35:1)，对应微信「头条/分享大图」位
  - cover_square.png     封面·方图 1080×1080(1:1)，对应微信「次条/分享缩略」位
  - wechat_intro.txt      公众号「摘要」用的导语（速读 + 免责）
  - pack.json            上面所有内容的清单，供 publish_wechat.py 建草稿 / 人工排版

微信编辑器只认【内联 style】、会清掉 <style>/class，且不支持 flex/grid——所以本脚本
全部用 <section>/<p>/<span style="…"> 单列块状元素。微信正文里的外链会被清洗成不可点，
因此每条目把原始 url 渲染成可长按复制的灰色文字，真正可点的「阅读原文」指向归档站永久页
（那里所有链接都能点）。

诚实边界：只读 digest JSON 里已有的内容，不臆造；每条都带原始链接；强制附免责声明。

用法：
  python scripts/build_wechat.py data/digest_2026-06-23.json
  python scripts/build_wechat.py data/digest_2026-06-23.json --no-cover   # 跳过封面（无 Playwright 时）
  python scripts/build_wechat.py data/digest_2026-06-23.json --keep-cover # 复用已有封面（审核 my_take 后重发）
  SITE_BASE_URL=https://ai.example.com python scripts/build_wechat.py data/digest_...json
依赖封面图：playwright（CI: python -m playwright install --with-deps chromium）；本机也可用 Google Chrome。
"""

import os
import re
import sys
import json
import html
import argparse
import datetime

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE)
from digest_take import approved_take   # 「我的判断」审核门控：未审核的草稿绝不渲染
import brand as B                        # 品牌名唯一真源（一手 AI）
from safe_url import safe_url            # digest 里的 url 只放行 http(s)，其余当作没有链接
TEMPLATE_DIR = os.path.join(ROOT, "templates")   # daily_ai 的模板在项目根 templates/
SITE_DIR = os.path.abspath(os.environ.get("SITE_DIR", os.path.join(ROOT, "site")))
WECHAT_SUBDIR = "wechat"
WEEKDAYS = ["周一", "周二", "周三", "周四", "周五", "周六", "周日"]

KICKER = B.FULL_ZH + " · " + B.TAGLINE_ZH
DISCLAIMER = ("本内容由公开信息源（X / 播客 / 博客、订阅简报与 YouTube 频道）自动梳理、归类、改写；"
              "每条均附原始链接，请以原文为准，AI 改写可能有疏漏。")

esc = html.escape

# 来源标签 → 徽标底色（与 build_site.py 的 src_class 配色一致，但这里直接给内联色值）
_SRC_COLOR = {
    "ainews": "#d6336c", "latent": "#1098ad", "valley": "#e8590c",
    "x": "#111111", "podcast": "#7048e8", "blog": "#1f7a4d",
}


def src_color(source):
    s = (source or "").lower()
    if "ainews" in s or "ai news" in s:
        return _SRC_COLOR["ainews"]
    if "latent" in s:
        return _SRC_COLOR["latent"]
    if "valley" in s:
        return _SRC_COLOR["valley"]
    if s == "x" or "twitter" in s or "推" in s:
        return _SRC_COLOR["x"]
    if "podcast" in s or "播客" in s:
        return _SRC_COLOR["podcast"]
    if "blog" in s or "博客" in s:
        return _SRC_COLOR["blog"]
    return "#3b5bdb"   # 默认 accent


# ─────────────────────────────────────────────────────────
# 行内安全标记 → 微信内联样式（digest 里允许 hl / hl-d / term）
# ─────────────────────────────────────────────────────────
_INLINE_STYLE = {
    "hl":   "color:#1f7a4d;font-weight:700;",                 # 绿色高亮（看点/进展）
    "hl-d": "color:#c0392b;font-weight:700;",                 # 红色高亮（争议/风险）
    "term": "background:#faf0d2;font-weight:700;padding:0 2px;",  # 黄底名词高亮（微信安全的纯色）
}


def wx_inline(text):
    """把 digest 字段（可能含 <span class="hl|hl-d|term">）转成微信安全的内联样式 HTML。

    做法与 build_site.safe_inline 同源：先整体转义，再「解封」白名单标签——但这里把 class
    替换成内联 style（微信会清掉 class）。其余一切（含 <script> 等）保持转义，杜绝注入。
    """
    out = esc(str(text or ""), quote=True)
    out = re.sub(
        r"&lt;span class=(?:&quot;|&#x27;)(hl-d|hl|term)(?:&quot;|&#x27;)&gt;",
        lambda m: f'<span style="{_INLINE_STYLE[m.group(1)]}">', out)
    out = out.replace("&lt;/span&gt;", "</span>")
    for t in ("b", "strong", "i", "em"):
        out = out.replace(f"&lt;{t}&gt;", f"<{t}>").replace(f"&lt;/{t}&gt;", f"</{t}>")
    return out


def plain(text):
    """去掉行内标记得纯文本（用于封面/导语/og）。"""
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", "", str(text or ""))).strip()


# ─────────────────────────────────────────────────────────
# 微信图文 HTML（全内联、单列）
# ─────────────────────────────────────────────────────────
def render_item(it):
    title = esc(it.get("title", ""))
    summary = wx_inline(it.get("summary", ""))
    url = safe_url(it.get("url"))
    source = it.get("source", "")
    tag = it.get("tag", "")
    badge = (f'<span style="display:inline-block;font-family:monospace;font-size:11px;'
             f'letter-spacing:.04em;color:#fff;background:{src_color(source)};'
             f'border-radius:20px;padding:2px 9px;margin-right:8px;">{esc(source)}</span>'
             if source else "")
    tag_html = (f'<span style="font-family:monospace;font-size:11px;color:#b8862f;'
                f'border:1px solid #b8862f;border-radius:20px;padding:1px 8px;margin-left:6px;">'
                f'{esc(tag)}</span>' if tag else "")
    # 微信正文外链不可点 → url 渲染成可长按复制的灰色文字（保留溯源诚实）
    url_html = (f'<p style="margin:4px 0 0;font-family:monospace;font-size:12px;color:#8a8378;'
                f'overflow-wrap:break-word;">🔗 {esc(url)}</p>' if url else "")
    return (
        '<section style="background:#ffffff;border:1px solid #e6ddca;border-left:4px solid #3b5bdb;'
        'border-radius:12px;padding:14px 16px;margin:12px 0;">'
        f'<p style="margin:0 0 6px;">{badge}<strong style="font-family:\'Noto Serif SC\',serif;'
        f'font-size:17px;line-height:1.45;">{title}</strong>{tag_html}</p>'
        f'<p style="margin:0;font-size:15px;color:#33302b;line-height:1.8;">{summary}</p>'
        f'{url_html}'
        '</section>'
    )


def render_theme(t):
    emoji = esc(t.get("emoji", "•"))
    title = esc(t.get("title", "专题"))
    lead = t.get("lead", "")
    items = "".join(render_item(it) for it in t.get("items", []) if it.get("title"))
    lead_html = (f'<p style="font-size:14px;color:#6f675c;margin:0 0 6px;">{wx_inline(lead)}</p>'
                 if lead else "")
    analysis = t.get("analysis", "")
    analysis_html = (
        '<section style="background:#fbf7ee;border:1px dashed #b8862f;border-radius:12px;'
        'padding:14px 16px;margin:12px 0 4px;font-size:14.5px;line-height:1.85;color:#403b33;">'
        f'{wx_inline(analysis)}</section>' if analysis else "")
    return (
        '<section style="margin:26px 0 0;">'
        f'<p style="font-family:\'Noto Serif SC\',serif;font-size:21px;font-weight:800;'
        f'border-left:5px solid #1c2b3a;padding-left:12px;margin:0 0 4px;">{emoji} {title}</p>'
        '<p style="height:2px;background:#14110f;margin:8px 0 12px;line-height:2px;">&nbsp;</p>'
        f'{lead_html}{items}{analysis_html}'
        '</section>'
    )


def render_keywords(kws):
    if not kws:
        return ""
    rows = []
    for i, kw in enumerate(kws, 1):
        rows.append(
            '<section style="background:#ffffff;border:1px solid #e6ddca;border-left:5px solid #1c2b3a;'
            'border-radius:10px;padding:12px 14px;margin:8px 0;">'
            f'<p style="margin:0;font-family:monospace;font-size:12px;color:#b8862f;font-weight:700;">'
            f'KEYWORD {i:02d}</p>'
            f'<p style="margin:2px 0 4px;font-family:\'Noto Serif SC\',serif;font-size:16px;'
            f'font-weight:700;">{esc(kw.get("term",""))}</p>'
            f'<p style="margin:0;font-size:13px;color:#55504a;line-height:1.6;">{esc(kw.get("desc",""))}</p>'
            '</section>')
    return (
        '<section style="margin:26px 0 0;">'
        '<p style="font-family:\'Noto Serif SC\',serif;font-size:21px;font-weight:800;'
        'border-left:5px solid #1c2b3a;padding-left:12px;margin:0 0 12px;">🔑 本期三关键词</p>'
        f'{"".join(rows)}</section>'
    )


def render_watchlist(wl):
    if not wl:
        return ""
    lis = "".join(f'<p style="margin:4px 0;">· {esc(x)}</p>' for x in wl)
    return (
        '<section style="background:#e6ebfb;border-left:4px solid #3b5bdb;border-radius:8px;'
        'padding:14px 16px;margin:22px 0 0;font-size:14px;color:#33302b;">'
        '<p style="margin:0 0 6px;font-weight:700;color:#3b5bdb;">值得继续观察（观察坐标，非预测、非建议）</p>'
        f'{lis}</section>'
    )


def render_video_updates(vids):
    """「📺 今日频道更新」：订阅的 YouTube 频道当天发了什么。

    公众号图文里链接点不了（微信只允许「阅读原文」一个外链），所以这里只列频道 + 标题，
    不做成 <a>——读者要看原视频走文末「阅读原文」到网页版。
    数据由 generate_brief.py 从 feed 直接回填；没有这个字段的旧 digest 走空分支，向后兼容。
    """
    rows = []
    for v in vids or []:
        if not v.get("title") or not safe_url(v.get("url")):
            continue                       # 和网页/邮件一致：没链接（含非 http(s)）的不展示
        note = "" if v.get("has_transcript") else (
            '<span style="color:#8a8378;font-size:12px;">（未取到字幕，仅据标题/简介）</span>')
        rows.append(
            f'<p style="margin:5px 0;font-size:14px;line-height:1.6;">'
            f'<span style="color:#ff0000;font-weight:700;">{esc(v.get("channel",""))}</span> · '
            f'{esc(v["title"])} {note}</p>')
    if not rows:
        return ""
    return (
        '<section style="background:#fff5f5;border-left:4px solid #ff0000;border-radius:8px;'
        'padding:14px 16px;margin:22px 0 0;color:#33302b;">'
        f'<p style="margin:0 0 6px;font-weight:700;color:#c92a2a;">📺 今日频道更新 · {len(rows)} 条</p>'
        f'{"".join(rows)}</section>'
    )


def render_take(digest):
    """「我的判断」块（公众号图文）。只渲染已审核（approved:true）的中文判断；否则整块省略。"""
    text = approved_take(digest, "zh")
    if not text:
        return ""
    return (
        '<section style="background:#ffffff;border:1px solid #e6ddca;border-left:5px solid #b8862f;'
        'border-radius:10px;padding:14px 16px;margin:14px 0;">'
        '<p style="margin:0 0 6px;font-family:monospace;font-size:12px;letter-spacing:.14em;'
        'color:#b8862f;font-weight:700;">我的判断</p>'
        f'<p style="margin:0;font-family:\'Noto Serif SC\',serif;font-size:16px;line-height:1.85;'
        f'color:#2b2722;">{esc(text)}</p></section>')


def build_wechat_html(digest, date_disp, sources_note, permalink, audio_line):
    headline = esc(digest.get("headline", "今日 AI 要闻"))
    tldr = wx_inline(digest.get("tldr", ""))
    themes = "".join(render_theme(t) for t in digest.get("themes", []) if t.get("title"))
    keywords = render_keywords(digest.get("keywords") or [])
    watch = render_watchlist(digest.get("watchlist") or [])
    videos = render_video_updates(digest.get("video_updates") or [])

    read_more = (
        f'<p style="text-align:center;margin:22px 0 0;">'
        f'<span style="display:inline-block;background:#1c2b3a;color:#fff;border-radius:8px;'
        f'padding:11px 22px;font-size:14px;font-weight:700;">阅读完整日报（可点全部链接）→ 见文末「阅读原文」</span>'
        f'</p>' if permalink else "")

    body = (
        f'<p style="font-size:23px;font-weight:800;line-height:1.4;margin:0 0 6px;'
        f'font-family:\'Noto Serif SC\',serif;">{headline}</p>'
        f'<p style="color:#8a8378;font-size:13px;margin:0 0 16px;">{esc(date_disp)} · {esc(sources_note)}</p>'
        # 今日速读（深色卡）
        '<section style="background:#1c2b3a;border-radius:12px;padding:18px 20px;margin:0 0 14px;">'
        '<p style="margin:0 0 8px;font-family:monospace;font-size:11px;letter-spacing:.2em;color:#9fb0c4;">今日速读</p>'
        f'<p style="margin:0;font-size:15px;line-height:1.85;color:#e6ddca;">{tldr}</p>'
        '</section>'
        f'{render_take(digest)}'
        f'{audio_line}'
        f'{themes}{keywords}{watch}{videos}{read_more}'
        # 免责声明
        '<p style="color:#8a8378;font-size:12px;border-top:1px solid #eee;padding-top:12px;'
        f'margin-top:22px;line-height:1.75;">{esc(DISCLAIMER)}</p>'
    )

    doc = f"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width,initial-scale=1.0">
<meta name="robots" content="noindex,nofollow">
<title>微信图文 · {headline}</title>
</head>
<body style="margin:0;padding:0;background:#fff;">
<section style="max-width:677px;margin:0 auto;padding:18px 18px 32px;font-family:-apple-system,'PingFang SC','Noto Sans SC',sans-serif;color:#14110f;font-size:16px;line-height:1.8;">
{body}
</section>
</body>
</html>
"""
    return doc


# ─────────────────────────────────────────────────────────
# 封面图（Playwright 截图 card_wechat.html）
# ─────────────────────────────────────────────────────────
def _theme_chips(themes, limit=4):
    chips = []
    for t in themes[:limit]:
        if not t.get("title"):
            continue
        chips.append(f'<span class="chip">{esc(t.get("emoji",""))} {esc(t.get("title",""))}</span>')
    return "".join(chips)


def _fill_card(tpl, fmt, ctx):
    return (tpl.replace("{{FORMAT}}", fmt)
               .replace("{{KICKER}}", esc(KICKER))
               .replace("{{HEADLINE}}", esc(ctx["headline"]))
               .replace("{{DATE}}", esc(ctx["date"]))
               .replace("{{TLDR}}", esc(ctx["tldr"]))
               .replace("{{THEMES}}", ctx["themes_html"])
               .replace("{{SITE}}", esc(ctx["site"])))


NEURON_PATH = os.path.join(ROOT, "assets", "neuron_accent.png")   # 从 NeuronX 横幅裁出的神经元配图


def _neuron_data_uri():
    """把神经元配图编成 data URI 内联进模板——set_content 下 file:// 外链图会被同源策略挡掉，
    内联最稳。配图不存在则返回 None（调用方回退到生成式卡片封面）。"""
    if not os.path.exists(NEURON_PATH):
        return None
    import base64
    with open(NEURON_PATH, "rb") as f:
        return "data:image/png;base64," + base64.b64encode(f.read()).decode("ascii")


def _fill_branded(tpl, neuron_uri, fmt, title, date_disp):
    long_cls = "long" if len(title) > 22 else ""   # 标题过长自动缩一档，避免溢出
    return (tpl.replace("{{FORMAT}}", fmt)
               .replace("{{NEURON}}", neuron_uri)
               .replace("{{TITLE_CLASS}}", long_cls)
               .replace("{{TITLE}}", esc(title))
               .replace("{{DATE}}", esc(date_disp)))


def render_covers(out_dir, ctx):
    """用 Playwright 截封面 PNG。返回 {wide, square} 文件名。

    有 NeuronX 神经元配图 assets/neuron_accent.png 时 → 黑白 NeuronX 风格封面（标题为主角，
    wide 1376×768 / square 1080×1080）；否则回退生成式卡片。
    优先 playwright 自带 chromium；没装则回退本机 Google Chrome(channel=chrome)。两者都不行抛异常，
    由 main 优雅降级（落盘卡片 HTML 便于手动截图）。
    """
    from playwright.sync_api import sync_playwright

    card_tpl = open(os.path.join(TEMPLATE_DIR, "card_wechat.html"), encoding="utf-8").read()
    neuron_uri = _neuron_data_uri()
    branded_tpl = (open(os.path.join(TEMPLATE_DIR, "cover_branded.html"), encoding="utf-8").read()
                   if neuron_uri else None)
    covers = {}

    def _shoot(page, html, selector, fname):
        # 内容已进 DOM；networkidle/字体只是「等好看」。CI 里 Google Fonts 被墙/变慢就超时照常截图。
        try:
            page.set_content(html, wait_until="networkidle", timeout=20000)
            page.evaluate("() => document.fonts.ready")
        except Exception as e:
            print(f"提示：封面 {fname} 等字体/网络超时，按现状截图（{e}）", file=sys.stderr)
        page.locator(selector).screenshot(path=os.path.join(out_dir, fname))

    # (fmt, 宽, 高, 文件名)；品牌风用 NeuronX 黑白模板，否则回退生成式卡片
    specs = ([("wide", 1376, 768, "cover_wide.png"), ("square", 1080, 1080, "cover_square.png")]
             if branded_tpl else
             [("wide", 1200, 510, "cover_wide.png"), ("square", 1080, 1080, "cover_square.png")])

    def _run(launch):
        with sync_playwright() as p:
            browser = launch(p)
            try:
                for fmt, w, h, fname in specs:
                    page = browser.new_page(viewport={"width": w, "height": h},
                                            device_scale_factor=2)
                    if branded_tpl:
                        _shoot(page, _fill_branded(branded_tpl, neuron_uri, fmt,
                                                   ctx["headline"], ctx["date"]), ".stage", fname)
                    else:
                        _shoot(page, _fill_card(card_tpl, fmt, ctx), ".card", fname)
                    covers[fmt] = fname   # 截图已落盘，先记账再 close（close 万一抛错不影响登记）
                    page.close()
            finally:
                browser.close()

    try:
        _run(lambda p: p.chromium.launch())
    except Exception:
        covers.clear()
        _run(lambda p: p.chromium.launch(channel="chrome"))   # 回退本机 Chrome
    return covers


def write_cards_html(out_dir, ctx):
    """封面渲染失败时的兜底：把两张填好占位符的卡片 HTML 落盘，便于手动截图。"""
    tpl = open(os.path.join(TEMPLATE_DIR, "card_wechat.html"), encoding="utf-8").read()
    for fmt in ("wide", "square"):
        with open(os.path.join(out_dir, f"cover_{fmt}.html"), "w", encoding="utf-8") as f:
            f.write(_fill_card(tpl, fmt, ctx))


# ─────────────────────────────────────────────────────────
# 主流程
# ─────────────────────────────────────────────────────────
def main():
    ap = argparse.ArgumentParser(description="生成微信公众号分发素材包（图文 + 封面）")
    ap.add_argument("digest_path", help="data/digest_<date>.json 路径")
    ap.add_argument("--no-cover", action="store_true", help="跳过封面图（无 Playwright/浏览器时）")
    ap.add_argument("--keep-cover", action="store_true",
                    help="复用已有封面图、不重新渲染（审核「我的判断」后重新发布用：封面只含标题/日期，没变）")
    args = ap.parse_args()

    if not os.path.exists(args.digest_path):
        print(f"错误：找不到 {args.digest_path}", file=sys.stderr)
        sys.exit(1)
    with open(args.digest_path, encoding="utf-8") as f:
        digest = json.load(f)

    date_iso = digest.get("date")
    if not date_iso:
        print("错误：digest JSON 缺少必填字段 'date'（应为 ISO 日期，如 2026-06-23）", file=sys.stderr)
        sys.exit(1)
    edition = digest.get("edition", "")
    slug = date_iso + (f"_{edition}" if edition else "")
    y, m, d = date_iso.split("-")
    wd = WEEKDAYS[datetime.date(int(y), int(m), int(d)).weekday()]
    date_disp = f"{int(y)}年{int(m)}月{int(d)}日 {wd}"
    sources_note = digest.get("sources_note", "follow-builders · 订阅简报 · YouTube")

    site_base = (os.environ.get("SITE_BASE_URL") or "").rstrip("/")
    permalink = f"{site_base}/digests/digest_{slug}.html" if site_base else ""

    pod = digest.get("podcast") or {}
    audio_line = ""
    if pod.get("audio"):
        dur = pod.get("duration_hms", "")
        audio_line = (
            '<section style="background:#fff;border:1px solid #e6ddca;border-left:5px solid #3b5bdb;'
            'border-radius:12px;padding:12px 16px;margin:0 0 14px;font-size:14px;color:#33302b;">'
            f'🎧 <strong>本期单人口播</strong>{(" · " + esc(dur)) if dur else ""}'
            '，在网页版（文末「阅读原文」）可在线收听。</section>')

    out_dir = os.path.join(SITE_DIR, WECHAT_SUBDIR, slug)
    os.makedirs(out_dir, exist_ok=True)

    # 1) 微信图文 HTML
    wechat_html_doc = build_wechat_html(digest, date_disp, sources_note, permalink, audio_line)
    wechat_html_name = f"wechat_{slug}.html"
    with open(os.path.join(out_dir, wechat_html_name), "w", encoding="utf-8") as f:
        f.write(wechat_html_doc)

    # 2) 导语（公众号摘要用）
    intro = plain(digest.get("tldr", ""))
    intro_full = f"{intro}\n\n（本文为公开信息整理与通俗解读，每条均附原始链接，以原文为准。）"
    with open(os.path.join(out_dir, "wechat_intro.txt"), "w", encoding="utf-8") as f:
        f.write(intro_full)

    # 3) 封面图
    site_disp = re.sub(r"^https?://", "", site_base) if site_base else B.PRODUCT_ZH
    ctx = {"headline": plain(digest.get("headline", "今日 AI 要闻")), "date": date_disp,
           "tldr": intro, "themes_html": _theme_chips(digest.get("themes", [])), "site": site_disp}
    covers = {}
    if args.keep_cover:
        covers = {k: f for k, f in (("wide", "cover_wide.png"), ("square", "cover_square.png"))
                  if os.path.exists(os.path.join(out_dir, f))}
        print(f"复用已有封面：{', '.join(covers.values()) or '（没有已有封面）'}")
    elif args.no_cover:
        write_cards_html(out_dir, ctx)
        print("已跳过封面图（--no-cover），改写出卡片 HTML 便于手动截图。")
    else:
        try:
            covers = render_covers(out_dir, ctx)
            print(f"封面图完成 ✓ {', '.join(covers.values())}")
        except ImportError:
            write_cards_html(out_dir, ctx)
            print("警告：未安装 playwright，已改写卡片 HTML。安装：pip install playwright && "
                  "python -m playwright install chromium，或加 --no-cover。", file=sys.stderr)
        except Exception as e:
            write_cards_html(out_dir, ctx)
            print(f"警告：封面渲染失败（{e}），已改写卡片 HTML 便于手动截图。", file=sys.stderr)

    # 4) pack.json 清单
    pack = {
        "date": date_iso,
        "slug": slug,
        "edition": edition,
        "headline": plain(digest.get("headline", "")),
        "permalink": permalink,
        "intro": intro_full,
        "wechat_html": wechat_html_name,
        "images": {"cover_wide": covers.get("wide"), "cover_square": covers.get("square")},
        "audio": pod.get("audio") or "",
        "duration_hms": pod.get("duration_hms", ""),
        "disclaimer": DISCLAIMER,
    }
    with open(os.path.join(out_dir, "pack.json"), "w", encoding="utf-8") as f:
        json.dump(pack, f, ensure_ascii=False, indent=2)

    # 回填进 digest JSON（像 build_audio 回填音频那样）：站点相对路径，供 send_email 拼绝对 URL
    # 渲染「封面图 + 微信版」入口。封面缺失时留空，下游据此优雅省略。
    rel = f"{WECHAT_SUBDIR}/{slug}"
    digest["wechat"] = {
        "html": f"{rel}/{wechat_html_name}",
        "cover_wide": f"{rel}/{covers['wide']}" if covers.get("wide") else "",
        "cover_square": f"{rel}/{covers['square']}" if covers.get("square") else "",
    }
    with open(args.digest_path, "w", encoding="utf-8") as f:
        json.dump(digest, f, ensure_ascii=False, indent=2)

    print(f"\n微信分发素材包已生成：{out_dir}/")
    print(f"  · 图文：{wechat_html_name}（全内联样式，可直接粘进秀米/135/公众号编辑器）")
    print(f"  · 封面：{', '.join(covers.values()) or '（已跳过，见 cover_*.html）'}")
    print(f"  · 导语：wechat_intro.txt · 清单：pack.json")
    print(f"下一步：python scripts/publish_wechat.py {args.digest_path}（建草稿或看手动排版指引）")

    gh = os.environ.get("GITHUB_OUTPUT")
    if gh:
        with open(gh, "a", encoding="utf-8") as f:
            f.write(f"wechat_dir={out_dir}\nslug={slug}\n")


if __name__ == "__main__":
    main()
