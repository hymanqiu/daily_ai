#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
AI内参日报 · 归档站构建脚本（结构化 JSON → 杂志风 HTML + 历史索引）
══════════════════════════════════════════════════════════════════════════
设计哲学（沿用 daily-stock：「锁死设计，只换数据」）：
  - 设计是常量，写死在本脚本的 PAGE_CSS / render_page 里，每天不变；
  - 当日内容是变量，由编排者（Claude）产出一个结构化 digest JSON 喂进来；
  - 脚本把 JSON 渲染成与昨天一模一样视觉规范的页面，杜绝「风格漂移」。

输入：data/digest_YYYY-MM-DD.json（schema 见下方 DIGEST_SCHEMA 注释）
产出：
  1. site/digests/digest_YYYY-MM-DD.html   单日永久页（含专题、音频播放器、口播稿）
  2. site/manifest.json                    归档清单（标题/摘要/路径/音频）
  3. site/index.html                       按月分组的历史索引

纯静态、零后端；Vercel / GitHub Pages / 本地 file:// 均可直接打开。

用法：
  python scripts/build_site.py data/digest_2026-06-23.json
  python scripts/build_site.py                 # 不带参数 → 仅按现有 manifest 重建索引
  SITE_BASE_URL=https://ai.example.com python scripts/build_site.py data/digest_...json

────────────────────────────────────────────────────────────────────────────
DIGEST_SCHEMA（编排者必须按此产出；build_audio.py 也消费同一文件）：
{
  "date": "2026-06-23",                 # 必填，ISO 日期
  "edition": "",                        # 可选："" / "morning" / "weekly"
  "headline": "主标题（一行抓住今天的主线）",
  "subhead": "副标题（补充一层，可空）",
  "tldr": "今日一句话：3-4 句话讲清今天 AI 圈最值得知道的事。"
          "可用 <span class='hl'>高亮</span> 标重点。",
  "sources_note": "follow-builders feed · AINews · Latent Space · AI Valley · YouTube",
  "themes": [                           # 1~6 个专题，按重要性排序
    {
      "emoji": "🚀",
      "title": "模型与发布",
      "lead": "一句话点出本专题今天的看点（可空）",
      "items": [
        {
          "title": "条目标题",
          "summary": "一段通俗易懂的总结，讲清是什么 + 为什么有意思。",
          "source": "AINews",          # 来源标签：AINews / Latent Space / AI Valley / X / Podcast / Blog / YouTube
          "url": "https://...",         # 必填，溯源链接（无链接的条目不要收录）
          "tag": "发布"                 # 可选，小标签
        }
      ],
      "analysis": "🔍 深度解读：把这个专题串成一条逻辑，讲清它意味着什么（可空但强烈建议保留）"
    }
  ],
  "keywords": [                         # 3 个本期关键词
    {"term": "关键词", "desc": "一句话解释"}
  ],
  "watchlist": ["值得继续观察的点1", "点2"],   # 可空；是「观察坐标」非「预测」
  "video_updates": [                    # 可空；订阅的 YouTube 频道当天更新，由 generate_brief.py
    {"channel": "Anthropic",            # 从 feed 元数据直接回填，不经过 LLM
     "title": "视频标题", "url": "https://www.youtube.com/watch?v=...",
     "published": "2026-09-29T10:00:00+00:00", "has_transcript": true}
  ],
  "podcast": {                          # build_audio.py 负责回填 audio/duration
    "script": "单人口播稿全文（纯文本，TTS 用）",
    "audio": "digest_2026-06-23.mp3",
    "duration_hms": "00:06:12"
  }
}
"""

import os
import re
import sys
import json
import html
import datetime
from collections import OrderedDict

SITE_DIR = os.environ.get("SITE_DIR", os.path.join(os.path.dirname(__file__), "..", "site"))
SITE_DIR = os.path.abspath(SITE_DIR)
DIGESTS_SUBDIR = "digests"
AUDIO_SUBDIR = "audio"
MANIFEST_NAME = "manifest.json"
WEEKDAYS = ["周一", "周二", "周三", "周四", "周五", "周六", "周日"]
EDITION_LABEL = {"": "", "morning": "早报", "weekly": "周报", "evening": "晚报"}

# ════════════════════════════════════════════════════════════════════════
# 视觉规范（锁死，勿改）—— 在 daily-stock 杂志风基础上为「专题式 AI 日报」调整：
#   保留：报头双线 / 衬线大标题 / 今日速读深色卡 / 🔍 金色虚线解读框 / 关键词条 / 脚注配色
#   新增：专题卡（.theme）、条目卡（.item）含来源徽标、音频播放器（.player）
# ════════════════════════════════════════════════════════════════════════
PAGE_CSS = """
  @import url('https://fonts.googleapis.com/css2?family=Noto+Serif+SC:wght@400;600;700;900&family=Noto+Sans+SC:wght@400;500;700&family=Spline+Sans+Mono:wght@500;700&display=swap');
  :root{
    --ink:#14110f; --paper:#f7f4ee; --paper-deep:#efe9df;
    --accent:#3b5bdb; --accent-soft:#e6ebfb; --good:#1f7a4d; --good-soft:#e2f0e7;
    --warn:#c0392b; --warn-soft:#f6e3e0; --gold:#b8862f; --rule:#d8d0c2;
    --muted:#6f675c; --navy:#1c2b3a;
  }
  *{box-sizing:border-box;}
  body{margin:0; background:var(--paper); color:var(--ink); font-family:'Noto Sans SC',sans-serif; line-height:1.75; -webkit-font-smoothing:antialiased;}
  .wrap{max-width:1080px; margin:0 auto; padding:0 26px 90px;}

  header.mast{ border-bottom:3px double var(--ink); padding:34px 0 18px; margin-bottom:8px; }
  .kicker{ font-family:'Spline Sans Mono',monospace; font-size:12px; letter-spacing:.32em; text-transform:uppercase; color:var(--accent); font-weight:700; }
  h1.title{ font-family:'Noto Serif SC',serif; font-weight:900; font-size:clamp(32px,5.4vw,50px); line-height:1.08; margin:8px 0 6px; letter-spacing:-.5px; }
  h1.title .sub{ display:block; font-size:.62em; color:var(--muted); font-weight:700; margin-top:6px; }
  .mast-meta{ display:flex; flex-wrap:wrap; gap:8px 22px; align-items:baseline; font-family:'Spline Sans Mono',monospace; font-size:12.5px; color:var(--muted); border-top:1px solid var(--rule); padding-top:12px; margin-top:14px; }
  .mast-meta b{color:var(--ink);}

  .disclaimer{ background:var(--paper-deep); border-left:4px solid var(--gold); padding:12px 16px; margin:22px 0 6px; font-size:13px; color:#5a5247; border-radius:0 6px 6px 0; }

  .tldr{ background:var(--navy); color:#f3eee4; border-radius:12px; padding:26px 28px; margin:28px 0 8px; position:relative; overflow:hidden; }
  .tldr::before{ content:"今日速读"; position:absolute; top:14px; right:18px; font-family:'Noto Serif SC',serif; font-size:13px; letter-spacing:.3em; color:rgba(255,255,255,.32); font-weight:600; }
  .tldr h2{margin:0 0 10px; font-family:'Noto Serif SC',serif; font-size:21px; color:#fff;}
  .tldr p{margin:0; font-size:15.5px; line-height:1.85; color:#e6ddca;}
  .tldr .hl{color:#7fd1a3; font-weight:700;} .tldr .hl-d{color:#ef9a8e; font-weight:700;}

  /* 音频播放器 */
  .player{ display:flex; align-items:center; gap:14px; background:#fff; border:1.5px solid var(--rule); border-left:5px solid var(--accent); border-radius:12px; padding:14px 18px; margin:20px 0; }
  .player .pico{ font-size:22px; }
  .player .pmeta{ flex:1; }
  .player .pmeta .pt{ font-family:'Noto Serif SC',serif; font-weight:700; font-size:16px; }
  .player .pmeta .pd{ font-family:'Spline Sans Mono',monospace; font-size:12px; color:var(--muted); }
  .player audio{ width:300px; max-width:42vw; height:36px; }
  @media(max-width:600px){ .player{flex-wrap:wrap;} .player audio{width:100%; max-width:100%;} }

  /* 专题 */
  section.theme{margin:42px 0 0;}
  h2.sec{ font-family:'Noto Serif SC',serif; font-weight:700; font-size:24px; margin:0 0 4px; display:flex; align-items:center; gap:12px; }
  h2.sec .emo{ font-size:24px; flex:none; }
  .sec-rule{height:2px; background:var(--ink); margin:10px 0 18px;}
  .sec-lead{ font-size:15px; color:#4a463f; margin:0 0 16px; }

  .item{ background:#fff; border:1.5px solid var(--rule); border-radius:12px; padding:18px 20px; margin:12px 0; transition:border-color .15s,transform .15s; }
  .item:hover{ border-left:5px solid var(--accent); transform:translateX(2px); }
  .item .ihead{ display:flex; align-items:baseline; gap:10px; flex-wrap:wrap; margin-bottom:6px; }
  .item .it{ font-family:'Noto Serif SC',serif; font-weight:700; font-size:17.5px; line-height:1.4; }
  .item .src{ font-family:'Spline Sans Mono',monospace; font-size:10.5px; letter-spacing:.06em; text-transform:uppercase; color:#fff; background:var(--accent); padding:2px 8px; border-radius:20px; flex:none; }
  .item .src.x{background:#111;} .item .src.podcast{background:#7048e8;} .item .src.blog{background:var(--good);}
  .item .src.ainews{background:#d6336c;} .item .src.latent{background:#1098ad;} .item .src.valley{background:#e8590c;}
  .item .src.youtube{background:#ff0000;}
  .item .tagchip{ font-family:'Spline Sans Mono',monospace; font-size:10.5px; color:var(--gold); border:1px solid var(--gold); border-radius:20px; padding:1px 8px; flex:none; }
  .item p{ margin:0; font-size:15px; color:#33302b; }
  .item a.more{ display:inline-block; margin-top:8px; font-family:'Spline Sans Mono',monospace; font-size:12px; color:var(--accent); text-decoration:none; }
  .item a.more:hover{ text-decoration:underline; }

  .analysis{ border:1.5px dashed var(--gold); border-radius:12px; padding:18px 20px; margin:18px 0 4px; background:#fbf7ee; }
  .analysis p{margin:0; font-size:14.5px; color:#403b33; line-height:1.8;}
  .term{ background:linear-gradient(transparent 62%, #f3e6c4 62%); font-weight:700; padding:0 1px; }

  /* 关键词 + 观察清单 */
  .keyword-strip{display:flex; flex-wrap:wrap; gap:10px; margin:18px 0;}
  .kw{flex:1 1 200px; background:#fff; border:1.5px solid var(--rule); border-left:5px solid var(--navy); border-radius:8px; padding:14px 16px;}
  .kw .n{font-family:'Spline Sans Mono',monospace; font-size:12px; color:var(--gold); font-weight:700;}
  .kw .t{font-family:'Noto Serif SC',serif; font-size:17px; font-weight:700; margin:2px 0 4px;}
  .kw .d{font-size:13px; color:#55504a; line-height:1.6;}
  .watch{ background:var(--accent-soft); border-radius:8px; padding:14px 18px; font-size:14px; margin:16px 0; border-left:4px solid var(--accent); }
  .vids{ margin-top:22px; padding:16px 18px; border:1px solid var(--rule); border-radius:10px; }
  .vids>b{ display:block; font-size:13px; letter-spacing:.04em; margin-bottom:10px; }
  .vids ul{ margin:0; padding:0; list-style:none; }
  .vids li{ padding:7px 0; border-top:1px dashed var(--rule); font-size:14px; line-height:1.5; }
  .vids li:first-child{ border-top:none; }
  .vids .ch{ font-family:'Spline Sans Mono',monospace; font-size:10.5px; letter-spacing:.06em; text-transform:uppercase;
             color:#fff; background:#ff0000; padding:2px 7px; border-radius:20px; margin-right:8px; white-space:nowrap; }
  .vids a{ color:inherit; }
  .vids .no-sub{ font-size:11.5px; color:var(--muted); margin-left:6px; white-space:nowrap; }
  .watch b{color:var(--accent);} .watch ul{margin:8px 0 0; padding-left:20px;} .watch li{margin:4px 0;}

  footer{margin-top:54px; padding-top:18px; border-top:3px double var(--ink); font-size:12px; color:var(--muted); font-family:'Spline Sans Mono',monospace; line-height:1.7;}
  details.transcript{ margin:18px 0; }
  details.transcript summary{ cursor:pointer; font-family:'Spline Sans Mono',monospace; font-size:12.5px; color:var(--accent); }
  details.transcript .body{ white-space:pre-wrap; font-size:14px; color:#444; background:#fff; border:1px solid var(--rule); border-radius:8px; padding:16px 18px; margin-top:10px; line-height:1.85; }
"""

DISCLAIMER_HTML = ('<b>关于本期：</b>本日报由公开信息源（X/播客/博客、订阅简报与 YouTube 频道）自动梳理、归类、改写。'
                   '每条均附原始链接，请以原文为准；AI 改写可能有疏漏，欢迎对照核查。')

INDEX_TEMPLATE = """<!DOCTYPE html>
<html lang="zh">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<link rel="icon" type="image/png" href="favicon.png">
<title>AI内参日报 · 历史归档</title>
<style>
  @import url('https://fonts.googleapis.com/css2?family=Noto+Serif+SC:wght@600;700;900&family=Noto+Sans+SC:wght@400;500;700&family=Spline+Sans+Mono:wght@500;700&display=swap');
  :root{--ink:#14110f;--paper:#f7f4ee;--paper-deep:#efe9df;--accent:#3b5bdb;--gold:#b8862f;--rule:#d8d0c2;--muted:#6f675c;--navy:#1c2b3a;}
  *{box-sizing:border-box;}
  body{margin:0;background:var(--paper);color:var(--ink);font-family:'Noto Sans SC',sans-serif;line-height:1.7;-webkit-font-smoothing:antialiased;}
  .wrap{max-width:1080px;margin:0 auto;padding:0 26px 90px;}
  header.mast{border-bottom:3px double var(--ink);padding:40px 0 20px;margin-bottom:10px;}
  .kicker{font-family:'Spline Sans Mono',monospace;font-size:12px;letter-spacing:.32em;text-transform:uppercase;color:var(--accent);font-weight:700;}
  h1{font-family:'Noto Serif SC',serif;font-weight:900;font-size:clamp(30px,5vw,46px);margin:8px 0 12px;letter-spacing:-.5px;}
  .intro{color:var(--muted);font-size:14.5px;max-width:60ch;margin:0;}
  .meta{font-family:'Spline Sans Mono',monospace;font-size:12px;color:var(--muted);margin-top:14px;border-top:1px solid var(--rule);padding-top:12px;}
  section.month{margin:34px 0 0;}
  section.month>h2{font-family:'Spline Sans Mono',monospace;font-size:22px;color:var(--ink);margin:0 0 12px;border-bottom:1px solid var(--rule);padding-bottom:6px;}
  ul.list{list-style:none;margin:0;padding:0;}
  ul.list li{margin:0 0 10px;}
  ul.list a{display:block;text-decoration:none;color:inherit;background:#fff;border:1.5px solid var(--rule);border-left:5px solid var(--navy);border-radius:10px;padding:14px 18px;transition:border-color .15s,transform .15s;}
  ul.list a:hover{border-left-color:var(--gold);transform:translateX(2px);}
  .d{display:inline-block;font-family:'Spline Sans Mono',monospace;font-size:12px;font-weight:700;color:var(--gold);}
  .au{font-family:'Spline Sans Mono',monospace;font-size:11px;color:var(--accent);margin-left:8px;}
  .t{display:block;font-family:'Noto Serif SC',serif;font-size:18px;font-weight:700;margin:3px 0 5px;line-height:1.35;}
  .s{display:block;font-size:13.5px;color:#55504a;line-height:1.6;}
  .empty{color:var(--muted);margin:40px 0;font-size:15px;}
  footer{margin-top:54px;padding-top:18px;border-top:3px double var(--ink);font-size:12px;color:var(--muted);font-family:'Spline Sans Mono',monospace;line-height:1.7;}
</style>
</head>
<body>
<div class="wrap">
  <header class="mast">
    <div class="kicker">AI内参日报 · NeuronX</div>
    <h1>AI内参日报 · 历史归档</h1>
    <p class="intro">每天一份 AI 圈要闻：来自顶尖 builder 的 X 动态、AI 播客，以及 AINews / Latent Space / AI Valley 等订阅简报，自动按专题归类、通俗改写，并配一段单人口播。下方按日期收录全部历史，点击任意一天查看当日完整内容。</p>
    <div class="meta">共 {{COUNT}} 期 · 最近更新 {{UPDATED}}</div>
  </header>
  {{BODY}}
  <footer>AI内参日报 · 公开信息梳理 · 每条均附原始链接，请以原文为准</footer>
</div>
</body>
</html>
"""


# ════════════════════════════════════════════════════════════════════════
# 小工具
# ════════════════════════════════════════════════════════════════════════
def weekday_cn(date_iso):
    y, m, d = map(int, date_iso.split("-"))
    return WEEKDAYS[datetime.date(y, m, d).weekday()]


def esc(s):
    return html.escape(str(s or ""), quote=True)


# 允许在 summary / analysis / tldr 里保留的少量行内排版标签（其余一律转义）。
# 设计：内容来自 LLM 改写的第三方简报正文，若直接原样注入 HTML，混入 <script> 在公网
# 部署后会执行（XSS）。做法是先整体转义，再「解封」白名单里的精确标签字符串。
_ALLOWED_SPAN = {"hl", "hl-d", "term"}
_ALLOWED_BARE = ("b", "i", "strong", "em")


def safe_inline(s):
    """转义所有 HTML，仅放行白名单内的行内标签（<span class="hl|hl-d|term">、<b>、<i> 等）。"""
    out = esc(str(s or ""))
    # 还原 <span class="hl">（单/双引号都接受），class 必须在白名单内
    out = re.sub(
        r"&lt;span class=(?:&quot;|&#x27;)(hl-d|hl|term)(?:&quot;|&#x27;)&gt;",
        lambda m: f'<span class="{m.group(1)}">', out)
    out = out.replace("&lt;/span&gt;", "</span>")
    for t in _ALLOWED_BARE:                       # <b></b> 等无属性标签
        out = out.replace(f"&lt;{t}&gt;", f"<{t}>").replace(f"&lt;/{t}&gt;", f"</{t}>")
    return out


def src_class(source):
    """把来源标签映射成徽标配色 class。"""
    s = (source or "").lower()
    if "ainews" in s or "ai news" in s:
        return "ainews"
    if "latent" in s:
        return "latent"
    if "valley" in s:
        return "valley"
    if s == "x" or "twitter" in s or "推" in s:
        return "x"
    if "podcast" in s or "播客" in s:
        return "podcast"
    if "blog" in s or "博客" in s:
        return "blog"
    if "youtube" in s or "油管" in s or s == "yt":
        return "youtube"
    return ""


def digest_path_for(date_iso, edition=""):
    slug = date_iso + (f"_{edition}" if edition else "")
    return slug


# ════════════════════════════════════════════════════════════════════════
# 渲染单日页面
# ════════════════════════════════════════════════════════════════════════
def render_item(it):
    title = esc(it.get("title", ""))
    summary = safe_inline(it.get("summary", ""))  # 仅放行白名单行内标签，其余转义
    url = it.get("url", "")
    source = it.get("source", "")
    tag = it.get("tag", "")
    src_html = f'<span class="src {src_class(source)}">{esc(source)}</span>' if source else ""
    tag_html = f'<span class="tagchip">{esc(tag)}</span>' if tag else ""
    more = f'<a class="more" href="{esc(url)}" target="_blank" rel="noopener">读原文 →</a>' if url else ""
    return (
        '<div class="item">'
        f'<div class="ihead">{src_html}<span class="it">{title}</span>{tag_html}</div>'
        f'<p>{summary}</p>{more}'
        '</div>'
    )


def render_theme(t):
    emo = esc(t.get("emoji", "•"))
    title = esc(t.get("title", "专题"))
    lead = t.get("lead", "")
    items = "".join(render_item(it) for it in t.get("items", []) if it.get("title"))
    lead_html = f'<p class="sec-lead">{lead}</p>' if lead else ""
    analysis = t.get("analysis", "")
    analysis_html = f'<div class="analysis"><p>{safe_inline(analysis)}</p></div>' if analysis else ""
    return (
        '<section class="theme">'
        f'<h2 class="sec"><span class="emo">{emo}</span>{title}</h2>'
        '<div class="sec-rule"></div>'
        f'{lead_html}{items}{analysis_html}'
        '</section>'
    )


def render_player(digest):
    pod = digest.get("podcast") or {}
    audio = pod.get("audio")
    if not audio:
        return ""
    # 页面在 site/digests/ 下，音频在 site/audio/ 下 → 相对路径 ../audio/
    audio_rel = f"../{AUDIO_SUBDIR}/{audio}"
    dur = pod.get("duration_hms", "")
    dur_html = f'<span class="pd">单人口播 · {esc(dur)}</span>' if dur else '<span class="pd">单人口播</span>'
    return (
        '<div class="player">'
        '<span class="pico">🎧</span>'
        f'<span class="pmeta"><span class="pt">听今天这一期</span><br>{dur_html}</span>'
        f'<audio controls preload="none" src="{esc(audio_rel)}"></audio>'
        '</div>'
    )


def render_transcript(digest):
    pod = digest.get("podcast") or {}
    script = pod.get("script", "")
    if not script:
        return ""
    return (
        '<details class="transcript">'
        '<summary>展开口播文字稿</summary>'
        f'<div class="body">{esc(script)}</div>'
        '</details>'
    )


def render_keywords(digest):
    kws = digest.get("keywords") or []
    if not kws:
        return ""
    cards = []
    for i, kw in enumerate(kws, 1):
        cards.append(
            '<div class="kw">'
            f'<div class="n">KEYWORD {i:02d}</div>'
            f'<div class="t">{esc(kw.get("term",""))}</div>'
            f'<div class="d">{esc(kw.get("desc",""))}</div>'
            '</div>'
        )
    return (
        '<section class="theme">'
        '<h2 class="sec"><span class="emo">🔑</span>本期三关键词</h2>'
        '<div class="sec-rule"></div>'
        f'<div class="keyword-strip">{"".join(cards)}</div>'
        '</section>'
    )


def render_watchlist(digest):
    wl = digest.get("watchlist") or []
    if not wl:
        return ""
    lis = "".join(f"<li>{esc(x)}</li>" for x in wl)
    return f'<div class="watch"><b>值得继续观察（观察坐标，非预测、非建议）</b><ul>{lis}</ul></div>'


def render_video_updates(digest):
    """末尾的「今日频道更新」清单：订阅频道当天发了什么，标题 + 原链接。

    数据由 generate_brief.py 从 YouTube feed 直接回填（不经过 LLM），所以这里只做转义和排版。
    没订阅频道、或当天没有频道更新时返回空串——不留空壳区块。
    旧的 digest（本字段出现之前生成的）自然走这条空分支，向后兼容。
    """
    vids = digest.get("video_updates") or []
    if not vids:
        return ""
    lis = []
    for v in vids:
        url, title = v.get("url", ""), v.get("title", "")
        if not url or not title:
            continue                       # 铁律 B：没链接不展示
        # 没取到字幕的视频，日报正文里可能没怎么展开（甚至没收录），这里标一下，
        # 免得读者以为「上面没提 = 不重要」。
        note = "" if v.get("has_transcript") else '<span class="no-sub">（未取到字幕，仅据标题/简介）</span>'
        lis.append(f'<li><span class="ch">{esc(v.get("channel", ""))}</span>'
                   f'<a href="{esc(url)}" target="_blank" rel="noopener">{esc(title)}</a>{note}</li>')
    if not lis:
        return ""
    return (f'<div class="vids"><b>📺 今日频道更新 · {len(lis)} 条</b>'
            f'<ul>{"".join(lis)}</ul></div>')


def render_page(digest, slug, site_base=None):
    date_iso = digest.get("date") or ""
    if not re.match(r"^\d{4}-\d{2}-\d{2}$", date_iso):
        raise ValueError(f"digest 的 date 非法或缺失：{date_iso!r}（应为 YYYY-MM-DD）")
    edition = digest.get("edition", "")
    ed_label = EDITION_LABEL.get(edition, edition)
    wd = weekday_cn(date_iso)
    y, m, d = date_iso.split("-")
    date_disp = f"{int(y)}年{int(m)}月{int(d)}日"

    headline = esc(digest.get("headline", "今日 AI 要闻"))
    subhead = digest.get("subhead", "")
    sub_html = f'<span class="sub">{esc(subhead)}</span>' if subhead else ""
    tldr = digest.get("tldr", "")
    sources_note = esc(digest.get("sources_note", "follow-builders · 订阅简报 · YouTube"))

    themes_html = "".join(render_theme(t) for t in digest.get("themes", []) if t.get("title"))
    player_html = render_player(digest)
    transcript_html = render_transcript(digest)
    keywords_html = render_keywords(digest)
    watch_html = render_watchlist(digest)
    vids_html = render_video_updates(digest)

    kicker = "AI内参日报 · NeuronX" + (f" · {ed_label}" if ed_label else "")
    title_attr = esc(re.sub("<[^>]+>", "", digest.get("headline", "AI内参日报")))

    # 社媒分享卡（可选，部署后有 SITE_BASE_URL 才注入）
    og = ""
    if site_base:
        base = site_base.rstrip('/')
        permalink = f"{base}/{DIGESTS_SUBDIR}/digest_{slug}.html"
        # og:image 用当天 NeuronX 封面（build_wechat 已回填 digest.wechat.cover_wide，且工作流里先于建站跑）
        cover_rel = (digest.get("wechat") or {}).get("cover_wide") or ""
        img = (f'<meta property="og:image" content="{esc(base + "/" + cover_rel)}">\n'
               if cover_rel else "")
        og = (
            f'<meta property="og:type" content="article">\n'
            f'<meta property="og:site_name" content="AI内参日报 · NeuronX">\n'
            f'<meta property="og:locale" content="zh_CN">\n'
            f'<meta property="og:title" content="{title_attr}">\n'
            f'<meta property="og:description" content="{esc(plain(tldr)[:180])}">\n'
            f'<meta property="og:url" content="{esc(permalink)}">\n'
            f'{img}'
            f'<meta name="twitter:card" content="{"summary_large_image" if cover_rel else "summary"}">\n'
        )

    return f"""<!DOCTYPE html>
<html lang="zh">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<meta name="robots" content="noindex,nofollow">
<link rel="icon" type="image/png" href="../favicon.png">
{og}<title>AI内参日报 · {date_disp}{(' · ' + ed_label) if ed_label else ''}</title>
<style>{PAGE_CSS}</style>
</head>
<body>
<div style="max-width:1080px;margin:0 auto;padding:16px 26px 0;font-family:monospace;font-size:12.5px;">
  <a href="../index.html" style="color:#b8862f;text-decoration:none;">&larr; 返回历史归档</a>
</div>
<div class="wrap">
  <header class="mast">
    <div class="kicker">{esc(kicker)}</div>
    <h1 class="title">{headline}{sub_html}</h1>
    <div class="mast-meta">
      <span><b>{date_disp}</b> {wd}</span>
      <span>来源 · {sources_note}</span>
      <span>形式 · <b>专题归类 + 单人口播</b></span>
    </div>
  </header>
  <div class="disclaimer">{DISCLAIMER_HTML}</div>
  <div class="tldr"><h2>今日一句话</h2><p>{safe_inline(tldr)}</p></div>
  {player_html}
  {transcript_html}
  {themes_html}
  {keywords_html}
  {watch_html}
  {vids_html}
  <footer>AI内参日报 · {date_disp} · 公开信息梳理 · 每条均附原始链接，请以原文为准</footer>
</div>
</body>
</html>
"""


# ════════════════════════════════════════════════════════════════════════
# 归档清单 + 索引
# ════════════════════════════════════════════════════════════════════════
def load_manifest(path):
    if os.path.exists(path):
        try:
            with open(path, encoding="utf-8") as f:
                return json.load(f)
        except (json.JSONDecodeError, OSError):
            print("提示：manifest 解析失败，将重建。", file=sys.stderr)
    return []


def save_manifest(path, entries):
    with open(path, "w", encoding="utf-8") as f:
        json.dump(entries, f, ensure_ascii=False, indent=2)


def plain(text):
    """去掉行内 HTML 标记，得到纯文本（用于索引摘要 / og:description）。"""
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", "", text or "")).strip()


def ingest(digest):
    """渲染单日页面，写入 site/digests/，返回 manifest 条目。"""
    date_iso = digest["date"]
    edition = digest.get("edition", "")
    slug = digest_path_for(date_iso, edition)
    site_base = os.environ.get("SITE_BASE_URL")

    os.makedirs(os.path.join(SITE_DIR, DIGESTS_SUBDIR), exist_ok=True)
    page = render_page(digest, slug, site_base)
    fname = f"digest_{slug}.html"
    with open(os.path.join(SITE_DIR, DIGESTS_SUBDIR, fname), "w", encoding="utf-8") as f:
        f.write(page)

    pod = digest.get("podcast") or {}
    return {
        "date": date_iso,
        "edition": edition,
        "title": plain(digest.get("headline", "")),
        "summary": plain(digest.get("tldr", ""))[:200],
        "path": f"{DIGESTS_SUBDIR}/{fname}",
        "audio": (f"{AUDIO_SUBDIR}/{pod['audio']}" if pod.get("audio") else ""),
        "themes": [t.get("title", "") for t in digest.get("themes", [])],
    }


def upsert(entries, entry):
    entries = [e for e in entries if e.get("path") != entry["path"]]
    entries.append(entry)
    entries.sort(key=lambda e: (e["date"], e.get("edition", "")), reverse=True)
    return entries


def render_index(entries):
    groups = OrderedDict()
    for e in entries:  # 已倒序
        year, month, _ = e["date"].split("-")
        groups.setdefault(f"{year}-{month}", []).append(e)

    parts = []
    for ym, items in groups.items():
        year, month = ym.split("-")
        parts.append(f'<section class="month"><h2>{year} 年 {int(month)} 月</h2><ul class="list">')
        for e in items:
            ed = EDITION_LABEL.get(e.get("edition", ""), "")
            edtag = (" · " + ed) if ed else ""
            au = '<span class="au">🎧 有音频</span>' if e.get("audio") else ""
            parts.append(
                '<li><a href="%s">'
                '<span class="d">%s %s%s</span>%s'
                '<span class="t">%s</span>'
                '<span class="s">%s</span>'
                "</a></li>" % (
                    esc(e["path"]),
                    e["date"][5:], weekday_cn(e["date"]), esc(edtag), au,
                    esc(e["title"]), esc(e["summary"]),
                )
            )
        parts.append("</ul></section>")

    body = "\n".join(parts) if entries else (
        '<p class="empty">暂无归档，第一期生成后这里会自动出现。</p>')
    return (INDEX_TEMPLATE
            .replace("{{COUNT}}", str(len(entries)))
            .replace("{{UPDATED}}", entries[0]["date"] if entries else "—")
            .replace("{{BODY}}", body))


def main():
    os.makedirs(SITE_DIR, exist_ok=True)
    # 站点 favicon：用 NeuronX icon（assets/）拷到 site/favicon.png，页面 <link rel=icon> 引用它
    icon_src = os.path.join(os.path.dirname(__file__), "..", "assets", "neuronx_icon_180.png")
    if os.path.exists(icon_src):
        import shutil
        shutil.copyfile(icon_src, os.path.join(SITE_DIR, "favicon.png"))
    manifest_path = os.path.join(SITE_DIR, MANIFEST_NAME)
    entries = load_manifest(manifest_path)

    digest_path = sys.argv[1] if len(sys.argv) > 1 else os.environ.get("DIGEST_PATH", "")
    if digest_path and os.path.exists(digest_path):
        with open(digest_path, encoding="utf-8") as f:
            digest = json.load(f)
        entry = ingest(digest)
        entries = upsert(entries, entry)
        save_manifest(manifest_path, entries)
        print(f"已归档：{entry['date']} — {entry['title']}")
    elif digest_path:
        print(f"提示：未找到 {digest_path}，仅重建索引。", file=sys.stderr)
    else:
        print("提示：未提供 digest JSON，仅重建索引。", file=sys.stderr)

    index_path = os.path.join(SITE_DIR, "index.html")
    with open(index_path, "w", encoding="utf-8") as f:
        f.write(render_index(entries))
    print(f"索引已重建：{len(entries)} 期 → {index_path}")


if __name__ == "__main__":
    main()
