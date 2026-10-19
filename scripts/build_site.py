#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
AI内参日报 · 归档站构建脚本（结构化 JSON → 杂志风 HTML + 历史索引）
══════════════════════════════════════════════════════════════════════════
设计哲学（沿用 daily-stock：「锁死设计，只换数据」）：
  - 设计是常量，写死在本脚本的 PAGE_CSS / render_page 里，每天不变；
  - 当日内容是变量，由编排者（Claude）产出一个结构化 digest JSON 喂进来；
  - 脚本把 JSON 渲染成与昨天一模一样视觉规范的页面，杜绝「风格漂移」。

中英双语（长期功能）：
  - 同一套锁死 CSS，只切换文案。digest JSON 里为「网页可见字段」新增内联 `_en`
    兄弟字段（headline_en / subhead_en / tldr_en / themes[].{title_en,lead_en,
    analysis_en} / items[].{title_en,summary_en,tag_en} / keywords[].{term_en,
    desc_en} / watchlist_en / sources_note_en），由编排者/翻译步骤回填。
  - 每期渲染两页：中文 `digest_<slug>.html`（路径不变，老链接照常）+ 英文
    `digest_<slug>.en.html`；两页顶部互相切换。英文页不含口播播放器/文字稿
    （那是中文单人口播音频），但日播视频（YouTube 嵌入）两版都出。
  - 缺 `_en` 字段（老 digest）→ 只出中文页，完全向后兼容。

输入：data/digest_YYYY-MM-DD.json（schema 见下方 DIGEST_SCHEMA 注释）
产出：
  1. site/digests/digest_YYYY-MM-DD.html      中文单日永久页（专题、音频播放器、口播稿）
  1b.site/digests/digest_YYYY-MM-DD.en.html   英文单日永久页（有 _en 字段时才出）
  2. site.manifest.json（site/ 旁边，不部署）  归档清单（标题/摘要/路径/音频，含草稿；放在 site/ 里会被公开）
  3. site/index.html / site/index.en.html      按月分组的中/英历史索引
  4. site/feed.xml / feed.en.xml / sitemap.xml / robots.txt   RSS 订阅 + 搜索引擎收录（仅设了 SITE_BASE_URL 时生成）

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
  "headline_en": "English headline",    # 可选：网页英文版；缺省则不出英文页
  "subhead": "副标题（补充一层，可空）",
  "subhead_en": "English subhead",      # 可选
  "tldr": "今日一句话：3-4 句话讲清今天 AI 圈最值得知道的事。"
          "可用 <span class='hl'>高亮</span> 标重点。",
  "tldr_en": "English TL;DR（同样可用 hl / hl-d 高亮）",   # 可选
  "sources_note": "follow-builders feed · AINews · Latent Space · AI Valley · YouTube",
  "sources_note_en": "follow-builders feed · AINews · Latent Space · AI Valley",  # 可选
  "themes": [                           # 1~6 个专题，按重要性排序
    {
      "emoji": "🚀",                    # 中英共用，不翻译
      "title": "模型与发布",
      "title_en": "Models & Releases",  # 可选
      "lead": "一句话点出本专题今天的看点（可空）",
      "lead_en": "English lead（可空）",  # 可选
      "items": [
        {
          "title": "条目标题",
          "title_en": "English item title",   # 可选
          "summary": "一段通俗易懂的总结，讲清是什么 + 为什么有意思。",
          "summary_en": "English summary",     # 可选
          "source": "AINews",          # 来源标签：AINews / Latent Space / AI Valley / X / Podcast / Blog / YouTube（不翻译）
          "url": "https://...",         # 必填，溯源链接（无链接的条目不要收录）
          "tag": "发布",                # 可选，小标签
          "tag_en": "Launch"            # 可选
        }
      ],
      "analysis": "🔍 深度解读：把这个专题串成一条逻辑，讲清它意味着什么（可空但强烈建议保留）",
      "analysis_en": "🔍 Analysis: English deep-dive"   # 可选
    }
  ],
  "keywords": [                         # 3 个本期关键词
    {"term": "关键词", "desc": "一句话解释",
     "term_en": "keyword", "desc_en": "one-line English explanation"}  # _en 可选
  ],
  "my_take": {                          # 可选：作者署名的「我的判断」。AI 起草、人审核——
    "zh": "2~3 句中文判断", "en": "2-3 sentences, English",   # approved 不是布尔 true 就绝不渲染
    "approved": false                   # 你改完文字后设为 true，网页/邮件/微信/X 才会显示（见 digest_take.py）
  },
  "watchlist": ["值得继续观察的点1", "点2"],   # 可空；是「观察坐标」非「预测」
  "watchlist_en": ["Worth watching 1", "2"],  # 可选，与 watchlist 一一对应
  "video_updates": [                    # 可空；订阅的 YouTube 频道当天更新，由 generate_brief.py
    {"channel": "Anthropic",            # 从 feed 元数据直接回填，不经过 LLM。标题不翻译（是原始标题）
     "title": "视频标题", "url": "https://www.youtube.com/watch?v=...",
     "published": "2026-09-29T10:00:00+00:00", "has_transcript": true}
  ],
  "podcast": {                          # build_podcast_feed.py（日播）/ build_audio.py 回填 audio/duration（中文口播，英文页不展示）
    "script": "单人口播稿全文（纯文本，TTS 用）",
    "audio": "daily_2026-10-15.mp3",
    "duration_hms": "00:11:31"
  },
  "youtube": {                          # publish_youtube.py 上传成功回写；有 url 就在播放器下方嵌 YouTube（草稿页不出），首页列表标「▶ 有视频」
    "id": "…", "url": "https://youtu.be/…", "privacy": "unlisted"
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

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from digest_take import approved_take   # 「我的判断」审核门控：未审核的草稿绝不渲染
from issue_status import status_of, is_draft, entry_is_published   # 草稿闸门：草稿不进索引/RSS，页面 noindex
import brand as B                         # 品牌名唯一真源（一手 AI）
from safe_url import safe_url             # digest 里的 url 进 href 前只放行 http(s)

SITE_DIR = os.environ.get("SITE_DIR", os.path.join(os.path.dirname(__file__), "..", "site"))
SITE_DIR = os.path.abspath(SITE_DIR)
DATA_DIR = os.path.abspath(os.environ.get("DAILY_AI_DATA_DIR") or os.path.join(os.path.dirname(__file__), "..", "data"))
DIGESTS_SUBDIR = "digests"
AUDIO_SUBDIR = "audio"
MANIFEST_NAME = "manifest.json"   # 旧位置（曾在 site/ 里随站点公开）；只用于迁移，见 manifest_path()
WEEKDAYS = ["周一", "周二", "周三", "周四", "周五", "周六", "周日"]
WEEKDAYS_EN = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]
WEEKDAYS_EN_SHORT = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]
MONTHS_EN = ["January", "February", "March", "April", "May", "June",
             "July", "August", "September", "October", "November", "December"]
EDITION_LABEL = {"": "", "morning": "早报", "weekly": "周报", "evening": "晚报"}
EDITION_LABEL_EN = {"": "", "morning": "Morning", "weekly": "Weekly", "evening": "Evening"}

# 语言：中文页文件名不变（老链接照常），英文页加 .en 后缀
LANGS = ("zh", "en")


def is_en(lang):
    return lang == "en"


def feed_href(lang):
    """RSS 文件名（站点根下）：中文 feed.xml，英文 feed.en.xml。"""
    return "feed.en.xml" if lang == "en" else "feed.xml"

# ════════════════════════════════════════════════════════════════════════
# 视觉规范（锁死，勿改）—— 在 daily-stock 杂志风基础上为「专题式 AI 日报」调整：
#   保留：报头双线 / 衬线大标题 / 今日速读深色卡 / 🔍 金色虚线解读框 / 关键词条 / 脚注配色
#   新增：专题卡（.theme）、条目卡（.item）含来源徽标、音频播放器（.player）
#   双语：`今日速读` 角标改用 CSS 变量 --tldr-label，英文页覆盖成 "TODAY IN BRIEF"
# ════════════════════════════════════════════════════════════════════════
PAGE_CSS = """
  @import url('https://fonts.googleapis.com/css2?family=Noto+Serif+SC:wght@400;600;700;900&family=Noto+Sans+SC:wght@400;500;700&family=Spline+Sans+Mono:wght@500;700&display=swap');
  :root{
    --ink:#14110f; --paper:#f7f4ee; --paper-deep:#efe9df;
    --accent:#3b5bdb; --accent-soft:#e6ebfb; --good:#1f7a4d; --good-soft:#e2f0e7;
    --warn:#c0392b; --warn-soft:#f6e3e0; --gold:#b8862f; --rule:#d8d0c2;
    --muted:#6f675c; --navy:#1c2b3a;
    --tldr-label:"今日速读";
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
  .draft-banner{ background:#fff3cd; border:1.5px dashed #b8862f; color:#5a4a1a; padding:10px 16px; margin:18px 0 0; font-size:13.5px; border-radius:8px; font-family:'Spline Sans Mono',monospace; }

  .tldr{ background:var(--navy); color:#f3eee4; border-radius:12px; padding:26px 28px; margin:28px 0 8px; position:relative; overflow:hidden; }
  .tldr::before{ content:var(--tldr-label); position:absolute; top:14px; right:18px; font-family:'Noto Serif SC',serif; font-size:13px; letter-spacing:.3em; color:rgba(255,255,255,.32); font-weight:600; }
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

  /* 日播视频（YouTube 嵌入，16:9 响应式） */
  .yt{ background:#fff; border:1.5px solid var(--rule); border-left:5px solid #ff0000; border-radius:12px; padding:14px 18px; margin:20px 0; }
  .yt .yhead{ display:flex; align-items:baseline; justify-content:space-between; gap:12px; flex-wrap:wrap; margin-bottom:10px; }
  .yt .yt-title{ font-family:'Noto Serif SC',serif; font-weight:700; font-size:16px; }
  .yt .yt-link{ font-family:'Spline Sans Mono',monospace; font-size:12px; color:var(--accent); text-decoration:none; }
  .yt .yt-link:hover{ text-decoration:underline; }
  .yt .yframe{ position:relative; width:100%; aspect-ratio:16/9; background:#000; border-radius:8px; overflow:hidden; }
  .yt .yframe iframe{ position:absolute; inset:0; width:100%; height:100%; border:0; }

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

  /* 我的判断（作者署名观点；仅审核通过后才渲染）+ 订阅入口 */
  .take{ border-left:5px solid var(--gold); background:#fff; border-radius:0 12px 12px 0; padding:16px 20px; margin:18px 0 6px; box-shadow:0 0 0 1.5px var(--rule) inset; }
  .take .tk{ font-family:'Spline Sans Mono',monospace; font-size:11.5px; letter-spacing:.18em; text-transform:uppercase; color:var(--gold); font-weight:700; margin:0 0 6px; }
  .take p.tb{ margin:0; font-family:'Noto Serif SC',serif; font-size:16.5px; line-height:1.85; color:#2b2722; }
  .subscribe{ margin:34px 0 0; padding:18px 20px; background:var(--paper-deep); border-radius:12px; display:flex; flex-wrap:wrap; align-items:center; gap:12px 18px; }
  .subscribe .st{ flex:1 1 240px; font-size:14px; color:#4a463f; }
  .subscribe .st b{ font-family:'Noto Serif SC',serif; font-size:16px; color:var(--ink); }
  .subscribe a.btn{ display:inline-block; font-family:'Spline Sans Mono',monospace; font-size:13px; font-weight:700; text-decoration:none; padding:9px 18px; border-radius:8px; }
  .subscribe a.primary{ background:var(--navy); color:#fff; }
  .subscribe a.ghost{ border:1.5px solid var(--navy); color:var(--navy); }

  /* 顶部导航条：返回归档 + 语言切换 */
  .topbar{ max-width:1080px; margin:0 auto; padding:16px 26px 0; font-family:'Spline Sans Mono',monospace; font-size:12.5px; display:flex; justify-content:space-between; gap:12px; flex-wrap:wrap; }
  .topbar a{ color:var(--gold); text-decoration:none; }
  .topbar a:hover{ text-decoration:underline; }
  .topbar .langswitch a{ color:var(--accent); }

  footer{margin-top:54px; padding-top:18px; border-top:3px double var(--ink); font-size:12px; color:var(--muted); font-family:'Spline Sans Mono',monospace; line-height:1.7;}
  details.transcript{ margin:18px 0; }
  details.transcript summary{ cursor:pointer; font-family:'Spline Sans Mono',monospace; font-size:12.5px; color:var(--accent); }
  details.transcript .body{ white-space:pre-wrap; font-size:14px; color:#444; background:#fff; border:1px solid var(--rule); border-radius:8px; padding:16px 18px; margin-top:10px; line-height:1.85; }
"""

# ════════════════════════════════════════════════════════════════════════
# i18n 文案表（只切文字，不动设计）
# ════════════════════════════════════════════════════════════════════════
UI = {
    "zh": {
        "html_lang": "zh",
        "og_locale": "zh_CN",
        "brand_kicker": B.FULL_ZH + " · " + B.TAGLINE_ZH,
        "tldr_css_label": "今日速读",
        "tldr_css_label_weekly": "本周速读",
        "tldr_h2_weekly": "本周一句话",
        "draft_banner_weekly": "预览稿 · 尚未发布：不在归档和 RSS 里，也没有发邮件。审核后在 Actions →「周刊」里选「发布」。",
        "disclaimer_weekly": ("<b>关于本期：</b>本周刊由这一周已发布的日报合成，条目与链接都来自原日报，每条均附原始链接，请以原文为准；"
                              "AI 合成可能有疏漏，欢迎对照核查。"),
        "tldr_h2": "今日一句话",
        "sources_prefix": "来源 · ",
        "back": "← 返回历史归档",
        "lang_switch": "English",           # 指向另一语言的链接文字
        "read_more": "读原文 →",
        "keywords_title": "本期三关键词",
        "watch_title": "值得继续观察（观察坐标，非预测、非建议）",
        "videos_title": "📺 今日频道更新",
        "videos_nosub": "（未取到字幕，仅据标题/简介）",
        "draft_banner": "预览稿 · 尚未发布：不在归档和 RSS 里，也没有发邮件。审核后在「审核与发布」表单里发布。",
        "audio_title": "听今天这一期",
        "audio_meta": "单人口播",
        "video_title": "看今天这一期",
        "video_link": "在 YouTube 看 →",
        "transcript_summary": "展开口播文字稿",
        "disclaimer": ('<b>关于本期：</b>本日报由公开信息源（X/播客/博客、订阅简报与 YouTube 频道）自动梳理、归类、改写。'
                       '每条均附原始链接，请以原文为准；AI 改写可能有疏漏，欢迎对照核查。'),
        "footer_suffix": "公开信息梳理 · 每条均附原始链接，请以原文为准",
        "page_title": B.FULL_ZH,
        # 索引页
        "index_title": B.FULL_ZH + " · 历史归档",
        "index_h1": B.PRODUCT_ZH + " · 历史归档",
        "index_intro": ("每天一份 AI 圈要闻：来自顶尖 builder 的 X 动态、AI 播客，以及 AINews / "
                        "Latent Space / AI Valley 等订阅简报，自动按专题归类、通俗改写。"
                        "下方按日期收录全部历史，点击任意一天查看当日完整内容。"),
        "index_meta": "共 {count} 期 · 最近更新 {updated}",
        "index_footer": B.FULL_ZH + " · 公开信息梳理 · 每条均附原始链接，请以原文为准",
        "index_empty": "暂无归档，第一期生成后这里会自动出现。",
        "index_audio_chip": "🎧 有音频",
        "index_video_chip": "▶ 有视频",
        # 我的判断 / 订阅入口
        "take_label": "我的判断",
        "sub_title": B.BRAND_ZH + " · " + B.TAGLINE_ZH,
        "sub_blurb": B.BLURB_ZH + "每条附原始链接。",
        "sub_page": "📮 免费订阅",
        "subpage_title": "订阅 " + B.FULL_ZH,
        "subpage_points": ["每天一封，5 分钟读完当天 AI 圈真正重要的 6~9 件事", "读原文再写：每条都链到一手来源，不是转述的转述",
                           "作者署名的「我的判断」：在企业里落地过 AI 的人怎么看今天的事"],
        "subpage_placeholder": "你的邮箱",
        "subpage_button": "订阅",
        "subpage_privacy": "邮箱只用来发这份日报，不会转给任何人；每封邮件底部都能一键退订。",
        "subpage_after": "点「订阅」会在新标签页打开订阅服务的确认页；请以那一页和邮箱里收到的确认邮件为准（点邮件里的链接才算订阅成功）。没出现确认页、或几分钟后仍没收到邮件，请检查垃圾箱，或稍后再试。",
        "subpage_soon": "邮件订阅即将开放。现在可以先用 RSS 订阅。",
        "subpage_recent": "最近几期",
        "subpage_follow": "在 X 上关注",
        "subpage_back": "← 返回全部日报",
        "sub_email": "📮 订阅每日邮件",
        "sub_rss": "RSS 订阅",
        "meta_desc_fallback": "每天一份 AI 圈要闻：顶尖 builder 的 X 动态、AI 播客与订阅简报，按专题归类、通俗改写，每条附原始链接。",
    },
    "en": {
        "html_lang": "en",
        "og_locale": "en_US",
        "brand_kicker": B.PRODUCT_EN,
        "tldr_css_label": "TODAY IN BRIEF",
        "tldr_h2": "In one paragraph",
        "sources_prefix": "Sources · ",
        "back": "← Back to archive",
        "lang_switch": "中文",
        "read_more": "Read original →",
        "keywords_title": "Key terms this issue",
        "watch_title": "Worth watching (reference points, not predictions or advice)",
        "videos_title": "📺 Channel updates today",
        "videos_nosub": "(no transcript; title and description only)",
        "draft_banner": "Preview draft · not published yet: not listed in the archive or RSS, no email sent.",
        "audio_title": "",
        "audio_meta": "",
        "transcript_summary": "",
        "video_title": "Watch today's issue",
        "video_link": "Watch on YouTube →",
        "disclaimer": ('<b>About this issue:</b> This brief is automatically compiled, grouped and rewritten '
                       'from public sources (X / podcasts / blogs and newsletters). Every item links to its '
                       'original source — please defer to the original; AI rewriting may contain errors, and '
                       'corrections against the source are welcome.'),
        "footer_suffix": "Compiled from public sources · every item links to its original — please defer to the source",
        "page_title": B.PRODUCT_EN,
        # 索引页
        "index_title": B.PRODUCT_EN + " · Archive",
        "index_h1": B.PRODUCT_EN + " · Archive",
        "index_intro": ("A daily brief on AI: posts from top builders on X, AI podcasts, and newsletters such as "
                        "AINews / Latent Space / AI Valley — automatically grouped by theme and rewritten in plain "
                        "language. All past issues are listed below by date; click any day for the full issue."),
        "index_meta": "{count} {issue_word} · last updated {updated}",
        "index_footer": B.PRODUCT_EN + " · compiled from public sources · every item links to its original",
        "index_empty": "No issues archived yet. The first English issue will appear here once generated.",
        "index_audio_chip": "🎧 audio",
        "index_video_chip": "▶ video",
        # My take / subscribe
        "take_label": "My take",
        "sub_title": B.BRAND_EN + " · " + B.TAGLINE_EN,
        "sub_blurb": B.BLURB_EN,
        "sub_page": "📮 Subscribe free",
        "subpage_title": "Subscribe to " + B.PRODUCT_EN,
        "subpage_points": ["One email a day: the 6–9 things in AI that actually mattered, in five minutes", "Written from the originals — every item links to its primary source",
                           "A signed take from someone who has shipped AI inside companies"],
        "subpage_placeholder": "you@example.com",
        "subpage_button": "Subscribe",
        "subpage_privacy": "Your address is used only to send this daily. Unsubscribe with one click from any email.",
        "subpage_after": "Subscribing opens the signup service's confirmation page in a new tab. Go by that page and the confirmation email in your inbox: you are subscribed only after you click the link in it. If no confirmation page appears, or no email arrives within a few minutes, check spam or try again later.",
        "subpage_soon": "Email signup is opening soon. For now, subscribe via RSS.",
        "subpage_recent": "Recent issues",
        "subpage_follow": "Follow on X",
        "subpage_back": "← All issues",
        "sub_email": "📮 Subscribe by email",
        "sub_rss": "RSS",
        "meta_desc_fallback": "A daily brief on AI: posts from top builders on X, AI podcasts and newsletters, grouped by theme and rewritten in plain language. Every item links to its original.",
    },
}


# ════════════════════════════════════════════════════════════════════════
# 小工具
# ════════════════════════════════════════════════════════════════════════
def weekday_idx(date_iso):
    y, m, d = map(int, date_iso.split("-"))
    return datetime.date(y, m, d).weekday()


def weekday_cn(date_iso):
    return WEEKDAYS[weekday_idx(date_iso)]


def date_display(date_iso, lang):
    """当日日期的显示串：中文 2026年9月29日，英文 September 29, 2026。"""
    y, m, d = map(int, date_iso.split("-"))
    if is_en(lang):
        return f"{MONTHS_EN[m - 1]} {d}, {y}"
    return f"{y}年{m}月{d}日"


def esc(s):
    return html.escape(str(s or ""), quote=True)


def dk(node, key=""):
    """编辑台预览专用的定位标记：这一块对应表单里的哪个字段（见 desk_issues.annotate_preview）。

    node 里没有 _desk 就什么也不输出——正式建站的 digest 永远没有这个键，所以页面和以前逐字节一样。
    """
    base = node.get("_desk") if isinstance(node, dict) else None
    if base is None:
        return ""
    path = f"{base}.{key}" if base and key else (base or key)
    return f' data-desk="{esc(path)}"'


def pick(obj, key, lang):
    """取字段：英文页优先取 <key>_en，缺省（None/""/[]）回退中文 <key>。"""
    if is_en(lang):
        v = obj.get(f"{key}_en")
        if v not in (None, "", []):
            return v
    return obj.get(key)


def has_english(digest):
    """digest 是否带英文网页内容（以 headline_en 为锚，两条生成路径都会回填它）。"""
    return bool((digest.get("headline_en") or "").strip())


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


def digest_filename(slug, lang):
    """中文页 digest_<slug>.html（路径不变），英文页 digest_<slug>.en.html。"""
    return f"digest_{slug}.en.html" if is_en(lang) else f"digest_{slug}.html"


def index_filename(lang):
    return "index.en.html" if is_en(lang) else "index.html"


def _remove_if_exists(path, label="旧文件"):
    """best-effort 删除一个残留产物（如降级后不再产出的英文页/英文索引）；失败仅提示不中断。"""
    if os.path.exists(path):
        try:
            os.remove(path)
            print(f"  已删除{label}：{os.path.basename(path)}", file=sys.stderr)
        except OSError as e:
            print(f"  提示：删除{label}失败（忽略）：{e}", file=sys.stderr)


# ════════════════════════════════════════════════════════════════════════
# 渲染单日页面
# ════════════════════════════════════════════════════════════════════════
def render_item(it, lang):
    title = esc(pick(it, "title", lang))
    summary = safe_inline(pick(it, "summary", lang))  # 仅放行白名单行内标签，其余转义
    url = safe_url(it.get("url"))                      # 溯源链接，中英共用；非 http(s) 当作没有链接
    source = it.get("source", "")                      # 来源标签，不翻译
    tag = pick(it, "tag", lang)
    src_html = f'<span class="src {src_class(source)}"{dk(it, "source")}>{esc(source)}</span>' if source else ""
    tag_html = f'<span class="tagchip"{dk(it, "tag")}>{esc(tag)}</span>' if tag else ""
    more = (f'<a class="more" href="{esc(url)}" target="_blank" rel="noopener">{esc(UI[lang]["read_more"])}</a>'
            if url else "")
    return (
        '<div class="item">'
        f'<div class="ihead">{src_html}<span class="it"{dk(it, "title")}>{title}</span>{tag_html}</div>'
        f'<p{dk(it, "summary")}>{summary}</p>{more}'
        '</div>'
    )


def render_theme(t, lang):
    emo = esc(t.get("emoji", "•"))                     # emoji 中英共用
    title = esc(pick(t, "title", lang) or "专题")
    lead = pick(t, "lead", lang)
    items = "".join(render_item(it, lang) for it in t.get("items", []) if it.get("title"))
    lead_html = f'<p class="sec-lead"{dk(t, "lead")}>{esc(lead)}</p>' if lead else ""
    analysis = pick(t, "analysis", lang)
    analysis_html = f'<div class="analysis"><p{dk(t, "analysis")}>{safe_inline(analysis)}</p></div>' if analysis else ""
    return (
        '<section class="theme">'
        f'<h2 class="sec"{dk(t, "title")}><span class="emo"{dk(t, "emoji")}>{emo}</span>{title}</h2>'
        '<div class="sec-rule"></div>'
        f'{lead_html}{items}{analysis_html}'
        '</section>'
    )


def render_player(digest, lang):
    # 口播是中文单人音频，英文页不展示
    if is_en(lang):
        return ""
    pod = digest.get("podcast") or {}
    audio = pod.get("audio")
    if not audio:
        return ""
    # 页面在 site/digests/ 下，音频在 site/audio/ 下 → 相对路径 ../audio/
    audio_rel = f"../{AUDIO_SUBDIR}/{audio}"
    dur = pod.get("duration_hms", "")
    meta = UI[lang]["audio_meta"]
    dur_html = f'<span class="pd">{esc(meta)} · {esc(dur)}</span>' if dur else f'<span class="pd">{esc(meta)}</span>'
    return (
        '<div class="player" id="player">'
        '<span class="pico">🎧</span>'
        f'<span class="pmeta"><span class="pt">{esc(UI[lang]["audio_title"])}</span><br>{dur_html}</span>'
        f'<audio controls preload="none" src="{esc(audio_rel)}"></audio>'
        '</div>'
    )


YT_ID_RE = re.compile(r"^[A-Za-z0-9_-]{6,32}$")


def youtube_url(digest):
    """这期的 YouTube 链接：优先 digest.youtube.url（publish_youtube.py 上传成功回写），
    其次 data/video_<date>.json 的 video.youtube.url（同一步也回写了分镜表；digest 没回填时兜底）。只放行 http(s)。"""
    yt = digest.get("youtube") if isinstance(digest.get("youtube"), dict) else {}
    if yt.get("privacy") == "private":        # private 只有频道主能看，嵌进来是一块报错；unlisted / public 才展示
        return ""
    url = safe_url(yt.get("url"))
    if url:
        return url
    date_iso = digest.get("date") or ""
    if not re.match(r"^\d{4}-\d{2}-\d{2}$", date_iso) or digest.get("edition"):
        return ""
    try:
        with open(os.path.join(DATA_DIR, f"video_{date_iso}.json"), encoding="utf-8") as f:
            v = json.load(f)
        vy = (v.get("video") or {}).get("youtube") or {}
        return safe_url(vy.get("url")) or ""
    except (OSError, ValueError, AttributeError):
        return ""


def youtube_id(url):
    """从 youtu.be/<id> 或 youtube.com/watch?v=<id> 取视频 id；取不到返回空串（就只给文字链接，不嵌 iframe）。"""
    m = re.search(r"(?:youtu\.be/|[?&]v=|/embed/|/shorts/)([A-Za-z0-9_-]{6,32})", url or "")
    vid = m.group(1) if m else ""
    return vid if YT_ID_RE.match(vid) else ""


def render_youtube(digest, lang):
    """日播视频区块：youtube-nocookie 嵌入（响应式 16:9、懒加载）+ 一条「在 YouTube 看」文字链接。
    草稿页不渲染（视频只给已发布的期次出，草稿页上也不该引外站）；没有视频的期次返回空串。中英两版都出。"""
    if is_draft(digest):
        return ""
    url = youtube_url(digest)
    if not url:
        return ""
    ui = UI[lang]
    vid = youtube_id(url)
    frame = ""
    if vid:
        frame = (f'<div class="yframe"><iframe src="https://www.youtube-nocookie.com/embed/{vid}" '
                 f'title="{esc(ui["video_title"])}" loading="lazy" '
                 f'allow="accelerometer; autoplay; clipboard-write; encrypted-media; gyroscope; picture-in-picture; web-share" '
                 f'referrerpolicy="strict-origin-when-cross-origin" allowfullscreen></iframe></div>')
    return (
        '<div class="yt">'
        f'<div class="yhead"><span class="yt-title">▶ {esc(ui["video_title"])}</span>'
        f'<a class="yt-link" href="{esc(url)}" target="_blank" rel="noopener">{esc(ui["video_link"])}</a></div>'
        f'{frame}'
        '</div>'
    )


def render_transcript(digest, lang):
    # 口播文字稿是中文，英文页不展示
    if is_en(lang):
        return ""
    pod = digest.get("podcast") or {}
    script = pod.get("script", "")
    if not script:
        return ""
    return (
        '<details class="transcript">'
        f'<summary>{esc(UI[lang]["transcript_summary"])}</summary>'
        f'<div class="body">{esc(script)}</div>'
        '</details>'
    )


def render_keywords(digest, lang):
    kws = digest.get("keywords") or []
    if not kws:
        return ""
    cards = []
    for i, kw in enumerate(kws, 1):
        cards.append(
            '<div class="kw">'
            f'<div class="n">KEYWORD {i:02d}</div>'
            f'<div class="t"{dk(kw, "term")}>{esc(pick(kw, "term", lang))}</div>'
            f'<div class="d"{dk(kw, "desc")}>{esc(pick(kw, "desc", lang))}</div>'
            '</div>'
        )
    return (
        '<section class="theme">'
        f'<h2 class="sec"><span class="emo">🔑</span>{esc(UI[lang]["keywords_title"])}</h2>'
        '<div class="sec-rule"></div>'
        f'<div class="keyword-strip">{"".join(cards)}</div>'
        '</section>'
    )


def render_watchlist(digest, lang):
    wl = pick(digest, "watchlist", lang) or []
    if not wl:
        return ""
    marks = digest.get("_desk_watch") if isinstance(digest.get("_desk_watch"), list) else []

    def li(i, x):
        attr = f' data-desk="{esc(marks[i])}"' if i < len(marks) else ""
        return f"<li{attr}>{esc(x)}</li>"
    lis = "".join(li(i, x) for i, x in enumerate(wl))
    return f'<div class="watch"><b>{esc(UI[lang]["watch_title"])}</b><ul>{lis}</ul></div>'


def render_video_updates(digest, lang):
    """末尾的「📺 今日频道更新」：订阅频道当天发了什么，标题 + 原链接。

    数据由 generate_brief.py 从 YouTube feed 直接回填（不经过 LLM），所以这里只做转义排版。
    **视频标题不翻译**——那是 YouTube 上的原始标题，改写它等于伪造出处；英文页只本地化
    标题栏和「没取到字幕」那句标注。所以这里不走 pick()。
    没订阅频道、当天没更新、或旧 digest 没这个字段时返回空串，不留空壳区块。
    """
    vids = digest.get("video_updates") or []
    lis = []
    for v in vids:
        url, title = safe_url(v.get("url")), v.get("title", "")
        if not url or not title:
            continue                       # 铁律 B：没链接不展示（非 http(s) 的也算没链接）
        note = "" if v.get("has_transcript") else (
            f'<span class="no-sub">{esc(UI[lang]["videos_nosub"])}</span>')
        lis.append(f'<li><span class="ch">{esc(v.get("channel", ""))}</span>'
                   f'<a href="{esc(url)}" target="_blank" rel="noopener">{esc(title)}</a>{note}</li>')
    if not lis:
        return ""
    return (f'<div class="vids"><b>{esc(UI[lang]["videos_title"])} · {len(lis)}</b>'
            f'<ul>{"".join(lis)}</ul></div>')


def author_name():
    """作者署名（可选）：config/sources.json 的 author.name；没填就只显示「我的判断」。"""
    try:
        cfg = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "config", "sources.json")
        with open(cfg, encoding="utf-8") as f:
            return str((json.load(f).get("author") or {}).get("name") or "").strip()
    except (OSError, ValueError):
        return ""


def subscribe_url():
    """订阅页链接（托管表单：Buttondown / beehiiv / Substack / 表单页均可），来自环境变量 SUBSCRIBE_URL。

    只接受 http(s)：防止误填 javascript: 之类变成可点击的注入。没配 → 不显示邮件订阅按钮。
    """
    u = (os.environ.get("SUBSCRIBE_URL") or "").strip()
    return u if re.match(r"^https?://", u, re.I) else ""


def subscribe_form_action():
    """内嵌订阅表单提交到哪（邮件服务给的表单地址，如 Buttondown 的 embed-subscribe）。只接受 https。

    设了它，站内就有一个完整的订阅页 subscribe.html，各页的订阅按钮都指向它。
    """
    u = (os.environ.get("SUBSCRIBE_FORM_ACTION") or "").strip()
    return u if re.match(r"^https://", u, re.I) else ""


def subscribe_form_field():
    f = (os.environ.get("SUBSCRIBE_FORM_FIELD") or "").strip()
    return f if re.fullmatch(r"[A-Za-z][A-Za-z0-9_\-\[\]]{0,40}", f) else "email"


def x_profile_url():
    u = (os.environ.get("X_URL") or "").strip()
    return u if re.match(r"^https://(x|twitter)\.com/[A-Za-z0-9_]{1,30}/?$", u, re.I) else ""


def subscribe_filename(lang):
    return "subscribe.en.html" if is_en(lang) else "subscribe.html"


SUBSCRIBE_CSS = """
  .hero{padding:54px 0 8px;} .hero .kicker{font-family:'Spline Sans Mono',monospace;font-size:12px;letter-spacing:.32em;text-transform:uppercase;color:var(--gold);font-weight:700;}
  .hero h1{font-family:'Noto Serif SC',serif;font-weight:900;font-size:clamp(34px,6vw,54px);margin:10px 0 12px;letter-spacing:-.5px;line-height:1.2;}
  .hero p.lede{font-size:17px;color:#4a463f;max-width:56ch;margin:0;}
  ul.points{list-style:none;margin:26px 0 0;padding:0;max-width:60ch;} ul.points li{position:relative;padding:0 0 12px 26px;font-size:15.5px;color:#2b2722;}
  ul.points li:before{content:"";position:absolute;left:0;top:.75em;width:14px;height:4px;border-radius:4px;background:var(--gold);}
  form.signup{margin:26px 0 8px;display:flex;flex-wrap:wrap;gap:10px;max-width:520px;}
  form.signup input[type=email]{flex:1 1 240px;font:inherit;font-size:16px;padding:13px 16px;border:1.5px solid var(--rule);border-radius:10px;background:#fff;color:var(--ink);}
  form.signup input[type=email]:focus{outline:2px solid var(--accent);border-color:var(--accent);}
  form.signup button{font-family:'Spline Sans Mono',monospace;font-size:14px;font-weight:700;padding:13px 26px;border:0;border-radius:10px;background:var(--navy);color:#fff;cursor:pointer;}
  .fine{font-size:12.5px;color:var(--muted);max-width:60ch;margin:6px 0 0;} .soon{background:var(--paper-deep);border-radius:10px;padding:14px 18px;font-size:14.5px;color:#4a463f;max-width:60ch;margin:26px 0 0;}
  .alt{margin:22px 0 0;display:flex;flex-wrap:wrap;gap:10px;} .alt a{font-family:'Spline Sans Mono',monospace;font-size:13px;font-weight:700;text-decoration:none;padding:9px 16px;border-radius:8px;border:1.5px solid var(--navy);color:var(--navy);}
  h2.recent{font-family:'Spline Sans Mono',monospace;font-size:14px;letter-spacing:.2em;text-transform:uppercase;color:var(--muted);margin:44px 0 12px;border-top:1px solid var(--rule);padding-top:22px;}
"""


def render_subscribe_page(entries, lang="zh", other_exists=False, site_base=None):
    """站内订阅页：一句话说清订了能得到什么 + 邮箱表单（或托管页按钮）+ 最近几期 + RSS / X。

    表单直接提交到邮件服务的表单地址（SUBSCRIBE_FORM_ACTION），站点仍然零后端；确认订阅与退订由邮件服务处理。
    没配表单时退到 SUBSCRIBE_URL 的按钮；都没配就如实写「即将开放」，不摆一个提交不了的表单。
    """
    ui = UI[lang]
    en = is_en(lang)
    action, hosted, xurl = subscribe_form_action(), subscribe_url(), x_profile_url()
    if action:
        # 表单直接提交到邮件服务，结果页在新标签页里由它自己显示。邮件服务的接口禁止被 iframe 嵌入、也读不到响应，
        # 页面没法知道订阅成没成，所以不在本页自行宣布「成功」：只告诉读者以它的确认页和确认邮件为准。
        signup = (f'<form class="signup" action="{esc(action)}" method="post" target="_blank" rel="noopener">'
                  f'<input type="email" name="{esc(subscribe_form_field())}" required autocomplete="email" '
                  f'placeholder="{esc(ui["subpage_placeholder"])}" aria-label="{esc(ui["subpage_placeholder"])}">'
                  f'<button type="submit">{esc(ui["subpage_button"])}</button></form>'
                  f'<p class="fine">{esc(ui["subpage_after"])}</p>'
                  f'<p class="fine">{esc(ui["subpage_privacy"])}</p>')
    elif hosted:
        signup = (f'<div class="alt"><a href="{esc(hosted)}" rel="noopener" style="background:var(--navy);color:#fff;">{esc(ui["sub_email"])}</a></div>'
                  f'<p class="fine">{esc(ui["subpage_privacy"])}</p>')
    else:
        signup = f'<div class="soon">{esc(ui["subpage_soon"])}</div>'
    alt = []
    if site_base:
        alt.append(f'<a href="{esc(feed_href(lang))}">{esc(ui["sub_rss"])}</a>')
    if xurl:
        alt.append(f'<a href="{esc(xurl)}" rel="noopener">{esc(ui["subpage_follow"])}</a>')
    listed = [e for e in entries if (e.get("path_en") if en else e.get("path"))][:3]
    recent = "".join(
        f'<li><a href="{esc(e["path_en"] if en else e["path"])}"><span class="d">{esc(e["date"])}</span>'
        f'<span class="t">{esc((e.get("title_en") or e.get("title")) if en else e.get("title"))}</span></a></li>' for e in listed)
    points = "".join(f"<li>{esc(p)}</li>" for p in ui["subpage_points"])
    og = render_og_site(lang, site_base, subscribe_filename(lang), ui["subpage_title"], B.BLURB_EN if en else B.BLURB_ZH)
    other = (f'<a href="{subscribe_filename("zh" if en else "en")}">{esc(ui["lang_switch"])}</a> · ' if other_exists else "")
    return f"""<!DOCTYPE html>
<html lang="{ui['html_lang']}">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
{render_head_seo(lang, site_base, subscribe_filename(lang), alt_path=(subscribe_filename("zh" if en else "en") if other_exists else None), description=(B.BLURB_EN if en else B.BLURB_ZH))}<link rel="icon" type="image/png" href="favicon.png">
{og}<title>{esc(ui["subpage_title"])}</title>
<style>{INDEX_CSS}{SUBSCRIBE_CSS}</style>
</head>
<body>
<div class="topbar">{other}<a href="{index_filename(lang)}">{esc(ui["subpage_back"])}</a></div>
<div class="wrap">
  <section class="hero">
    <div class="kicker">{esc(B.BRAND_EN if en else B.BRAND_ZH)}</div>
    <h1>{esc(B.TAGLINE_EN if en else B.TAGLINE_ZH)}</h1>
    <p class="lede">{esc(B.BLURB_EN if en else B.BLURB_ZH)}</p>
    <ul class="points">{points}</ul>
    {signup}
    {('<div class="alt">' + "".join(alt) + '</div>') if alt else ''}
  </section>
  {('<h2 class="recent">' + esc(ui["subpage_recent"]) + '</h2><ul class="list">' + recent + '</ul>') if recent else ''}
  <footer>{esc(ui["index_footer"])} · <a href="{privacy_filename(lang)}">{esc(PRIVACY["en" if en else "zh"]["title"])}</a></footer>
</div>
{analytics_snippet(site_base)}</body>
</html>
"""


def privacy_filename(lang):
    return "privacy.en.html" if is_en(lang) else "privacy.html"


PRIVACY_UPDATED = "2026-10-19"
PRIVACY_X = "https://x.com/NeuronXlab"
# 隐私政策：Google OAuth 应用发布成「正式」要求品牌页填隐私政策链接；内容只写站点真实在用的服务，改了服务要同步改这里
PRIVACY = {
    "zh": {"title": "隐私政策", "updated": "更新日期",
           "intro": f"{B.FULL_ZH}是个人运营的 AI 新闻日报，包括本网站、邮件订阅和 YouTube 频道「{B.PRODUCT_ZH} / {B.BRAND_EN}」。这里说明我们收集哪些信息、怎么用。",
           "sections": [
               ("邮件订阅", "你订阅时只需要填写邮箱地址。邮箱由邮件服务商 Buttondown 保存，只用来给你发送日报，不出售、不转给任何第三方。"
                         "每封邮件底部都能一键退订，退订后不再给你发送。"),
               ("访问统计", "网站使用 Cloudflare Web Analytics 统计访问量。它不使用 Cookie，也不识别你的个人身份。"),
               ("网站托管", "网站由 Vercel 托管。和多数网站一样，服务器会记录常规的访问日志（例如 IP 地址、浏览器类型），只用于网站的安全和正常运行。"),
               ("网页里的视频", "日报网页里的 YouTube 视频通过 youtube-nocookie.com 嵌入，你点播放之前不会加载；点播放之后适用 Google 的隐私政策。"),
               ("Google / YouTube 授权", "我们的自动化程序通过 YouTube Data API，把我们自己制作的日报视频上传到我们自己的 YouTube 频道。"
                                       "它只申请上传视频的权限（youtube.upload），不读取、不保存任何观众或其他用户的 Google 账号数据。"
                                       "使用 YouTube 服务受 YouTube 服务条款（https://www.youtube.com/t/terms）和 Google 隐私政策（https://policies.google.com/privacy）约束。"),
               ("联系我们", f"对隐私有任何问题，可以在 X 上联系 @NeuronXlab（{PRIVACY_X}），或直接回复任意一封日报邮件。"),
           ]},
    "en": {"title": "Privacy Policy", "updated": "Last updated",
           "intro": f"{B.PRODUCT_EN} is an independently run AI news daily: this website, the email newsletter and the YouTube channel "
                    f"“{B.PRODUCT_ZH} / {B.BRAND_EN}”. This page explains what we collect and how we use it.",
           "sections": [
               ("Email newsletter", "To subscribe you only provide an email address. It is stored by our email provider, Buttondown, and used only to send "
                                    "you the daily. We never sell it or share it with anyone else. Every email has a one-click unsubscribe link; after "
                                    "you unsubscribe we stop sending to you."),
               ("Analytics", "The site uses Cloudflare Web Analytics to count visits. It sets no cookies and does not identify you."),
               ("Hosting", "The site is hosted on Vercel. Like most websites, the server keeps routine access logs (such as IP address and browser type), "
                           "used only for security and keeping the site running."),
               ("Embedded videos", "YouTube videos on issue pages are embedded via youtube-nocookie.com and do not load until you press play; "
                                   "after that, Google's privacy policy applies."),
               ("Google / YouTube authorization", "Our automation uses the YouTube Data API to upload the videos we produce to our own YouTube channel. "
                                                  "It requests only the upload scope (youtube.upload) and does not read or store Google account data of "
                                                  "viewers or any other users. Use of YouTube is subject to the YouTube Terms of Service "
                                                  "(https://www.youtube.com/t/terms) and the Google Privacy Policy (https://policies.google.com/privacy)."),
               ("Contact", f"For any privacy question, reach us on X at @NeuronXlab ({PRIVACY_X}) or simply reply to any newsletter email."),
           ]},
}


def render_privacy_page(lang="zh", site_base=None):
    """隐私政策页（privacy.html / privacy.en.html）：两种语言都出，Google OAuth 品牌页填的就是这个链接。"""
    ui, pv = UI[lang], PRIVACY["en" if is_en(lang) else "zh"]
    other = privacy_filename("zh" if is_en(lang) else "en")
    body = "".join(f"<h2>{esc(h)}</h2><p>{esc(t)}</p>" for h, t in pv["sections"])
    return f"""<!DOCTYPE html>
<html lang="{ui['html_lang']}">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
{render_head_seo(lang, site_base, privacy_filename(lang), alt_path=other, description=pv["intro"])}<link rel="icon" type="image/png" href="favicon.png">
<title>{esc(pv["title"])} · {esc(B.BRAND_EN)}</title>
<style>{INDEX_CSS}
  .policy{{max-width:66ch;padding:40px 0 10px;}} .policy h1{{font-family:'Noto Serif SC',serif;font-weight:900;font-size:clamp(28px,5vw,40px);margin:0 0 6px;}}
  .policy .upd{{font-size:13px;color:var(--muted);margin:0 0 18px;}} .policy h2{{font-size:17px;margin:26px 0 6px;}}
  .policy p{{font-size:15.5px;line-height:1.75;color:#2b2722;margin:0;overflow-wrap:anywhere;}}
</style>
</head>
<body>
<div class="topbar"><a href="{other}">{esc(ui["lang_switch"])}</a> · <a href="{index_filename(lang)}">{esc(ui["subpage_back"])}</a></div>
<div class="wrap">
  <section class="policy">
    <h1>{esc(pv["title"])}</h1>
    <p class="upd">{esc(pv["updated"])}：{PRIVACY_UPDATED}</p>
    <p>{esc(pv["intro"])}</p>
    {body}
  </section>
  <footer>{esc(ui["index_footer"])}</footer>
</div>
{analytics_snippet(site_base)}</body>
</html>
"""


def render_take(digest, lang):
    """「我的判断」卡片。只渲染已审核（approved:true）且该语言有文字的内容；否则整块省略。"""
    text = approved_take(digest, lang)
    if not text:
        return ""
    ui = UI[lang]
    name = author_name()
    label = ui["take_label"] + (f" · {name}" if name else "")
    return f'<div class="take"{dk(digest, "take")}><p class="tk">{esc(label)}</p><p class="tb">{esc(text)}</p></div>'


def render_subscribe(lang, site_base, rel_prefix=""):
    """订阅入口：有 SUBSCRIBE_URL 出邮件按钮；有 SITE_BASE_URL 出 RSS 链接；都没有则整块省略。"""
    ui = UI[lang]
    btns = []
    sub = subscribe_url()
    if subscribe_form_action():        # 站内订阅页（内嵌表单）优先：读者不用跳到第三方页面
        btns.append(f'<a class="btn primary" href="{esc(rel_prefix + subscribe_filename(lang))}">{esc(ui["sub_page"])}</a>')
    elif sub:
        btns.append(f'<a class="btn primary" href="{esc(sub)}" rel="noopener">{esc(ui["sub_email"])}</a>')
    if site_base:
        btns.append(f'<a class="btn ghost" href="{esc(rel_prefix + feed_href(lang))}">{esc(ui["sub_rss"])}</a>')
    if not btns:
        return ""
    return (f'<div class="subscribe"><div class="st"><b>{esc(ui["sub_title"])}</b><br>{esc(ui["sub_blurb"])}</div>'
            f'{"".join(btns)}</div>')


def render_topbar(slug, lang, has_other):
    """顶部导航：返回归档 + （另一语言存在时）语言切换。"""
    ui = UI[lang]
    back = f'<a href="../{index_filename(lang)}">{esc(ui["back"])}</a>'
    lang_html = ""
    if has_other:
        other = "en" if lang == "zh" else "zh"
        other_file = digest_filename(slug, other)
        lang_html = f'<span class="langswitch"><a href="{esc(other_file)}">{esc(ui["lang_switch"])}</a></span>'
    return f'<div class="topbar">{back}{lang_html}</div>'


def render_head_seo(lang, site_base, canonical_path, alt_path=None, description=""):
    """<head> 里的收录相关标签：description / canonical / hreflang / RSS。site_base 空则只出 description。"""
    ui = UI[lang]
    desc = plain(description)[:200] or ui["meta_desc_fallback"]
    out = [f'<meta name="description" content="{esc(desc)}">']
    if site_base:
        base = site_base.rstrip("/")
        # 中文首页的规范地址是根 "/"（而不是 /index.html），避免同一页两个地址
        out.append(f'<link rel="canonical" href="{esc(base + "/" + ("" if canonical_path == "index.html" else canonical_path))}">')
        if alt_path:
            zh_p, en_p = (canonical_path, alt_path) if lang == "zh" else (alt_path, canonical_path)
            out.append(f'<link rel="alternate" hreflang="zh" href="{esc(base + "/" + zh_p)}">')
            out.append(f'<link rel="alternate" hreflang="en" href="{esc(base + "/" + en_p)}">')
        out.append(f'<link rel="alternate" type="application/rss+xml" title="{esc(ui["page_title"])}" '
                   f'href="{esc(base + "/" + feed_href(lang))}">')
    return "\n".join(out) + "\n"


# 分享卡的保底图：日报页的分享图取当天封面（digest.wechat.cover_wide）；没有封面的页面（周刊、封面生成失败的日报）
# 退到这里。键是版次，值是 (站点根目录下的文件名, assets/brand/ 里的源文件)。源文件不存在就不写 og:image，不指向一个 404。
BRAND_ASSETS_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "assets", "brand")
SHARE_CARDS = {"": ("og_default.png", "og_default_1200x630.png"), "weekly": ("og_weekly.png", "og_weekly_1200x630.png")}


# 访问统计：Cloudflare Web Analytics（免费、不用 cookie，所以不需要同意弹窗）。
# 站点 token 由环境变量 CF_ANALYTICS_TOKEN 给（Cloudflare 后台 → Web Analytics 添加站点后拿到；工作流里读仓库变量）。
# 没设或格式不对就不出脚本——页面照常，只是不统计。token 本来就会写进公开的 HTML，所以放变量、不用放密钥。
def analytics_token():
    token = (os.environ.get("CF_ANALYTICS_TOKEN") or "").strip()
    return token if re.fullmatch(r"[0-9A-Za-z]{16,64}", token) else ""


def analytics_snippet(site_base):
    """只在正式建站（有 SITE_BASE_URL）时输出：编辑台预览、本机试跑用 site_base=None，不该把本地访问报给 Cloudflare。"""
    token = analytics_token()
    if not token or not site_base:
        return ""
    return ('<script defer src="https://static.cloudflareinsights.com/beacon.min.js" '
            f"data-cf-beacon='{{\"token\": \"{token}\"}}'></script>\n")


def share_card_name(edition):
    """该版次的保底分享卡在站点根目录下的文件名；源图不存在则返回 ''。"""
    name, src = SHARE_CARDS.get(edition) or SHARE_CARDS[""]
    return name if os.path.exists(os.path.join(BRAND_ASSETS_DIR, src)) else ""


def render_og_site(lang, site_base, path, title, description):
    """站点级页面（首页、订阅页）的社媒分享卡标签：og:type=website + 标题 / 描述 / 地址 + 保底分享卡。

    og:url 与 canonical 保持一致（中文首页的规范地址是根 "/"）。没有 SITE_BASE_URL 返回 ''（相对地址不能当分享图）；
    保底卡的源图不存在就不写 og:image，不指向一个 404。
    """
    if not site_base:
        return ""
    ui = UI[lang]
    base = site_base.rstrip("/")
    card = share_card_name("")
    img = f'<meta property="og:image" content="{esc(base + "/" + card)}">\n' if card else ""
    return (f'<meta property="og:type" content="website">\n'
            f'<meta property="og:site_name" content="{esc(ui["brand_kicker"])}">\n'
            f'<meta property="og:locale" content="{ui["og_locale"]}">\n'
            f'<meta property="og:title" content="{esc(title)}">\n'
            f'<meta property="og:description" content="{esc(plain(description)[:200])}">\n'
            f'<meta property="og:url" content="{esc(base + "/" + ("" if path == "index.html" else path))}">\n'
            f'{img}'
            f'<meta name="twitter:card" content="{"summary_large_image" if card else "summary"}">\n')


def render_jsonld(data):
    """<script type="application/ld+json">。json.dumps 之后把 "</" 转义，正文里出现 </script> 也不会提前闭合标签。"""
    body = json.dumps(data, ensure_ascii=False, separators=(",", ":")).replace("</", "<\\/")
    return f'<script type="application/ld+json">{body}</script>\n'


def render_page(digest, slug, lang="zh", site_base=None, has_other=False):
    ui = UI[lang]
    date_iso = digest.get("date") or ""
    if not re.match(r"^\d{4}-\d{2}-\d{2}$", date_iso):
        raise ValueError(f"digest 的 date 非法或缺失：{date_iso!r}（应为 YYYY-MM-DD）")
    edition = digest.get("edition", "")
    ed_label = (EDITION_LABEL_EN if is_en(lang) else EDITION_LABEL).get(edition, edition)
    wd = WEEKDAYS_EN[weekday_idx(date_iso)] if is_en(lang) else weekday_cn(date_iso)
    date_disp = date_display(date_iso, lang)

    headline = esc(pick(digest, "headline", lang) or ("Today in AI" if is_en(lang) else "今日 AI 要闻"))
    subhead = pick(digest, "subhead", lang)
    sub_html = f'<span class="sub"{dk(digest, "subhead")}>{esc(subhead)}</span>' if subhead else ""
    tldr = pick(digest, "tldr", lang)
    sources_note = esc(pick(digest, "sources_note", lang) or "follow-builders · 订阅简报")

    themes_html = "".join(render_theme(t, lang) for t in digest.get("themes", []) if t.get("title"))
    player_html = render_player(digest, lang)
    youtube_html = render_youtube(digest, lang)
    transcript_html = render_transcript(digest, lang)
    keywords_html = render_keywords(digest, lang)
    watch_html = render_watchlist(digest, lang)
    vids_html = render_video_updates(digest, lang)

    kicker = ui["brand_kicker"] + (f" · {ed_label}" if ed_label else "")
    title_attr = esc(re.sub("<[^>]+>", "", pick(digest, "headline", lang) or ui["page_title"]))

    # 英文页覆盖 --tldr-label（角标文案）
    weekly = edition == "weekly"
    wk = (lambda key: ui.get(key + "_weekly") or ui[key]) if weekly else (lambda key: ui[key])   # 周刊的专用文案，没有就用日报的
    css_override = ""
    if is_en(lang):
        css_override = f'\n<style>:root{{--tldr-label:"{ui["tldr_css_label"]}";}}</style>'
    elif weekly:
        css_override = f'\n<style>:root{{--tldr-label:"{wk("tldr_css_label")}";}}</style>'

    # 社媒分享卡（可选，部署后有 SITE_BASE_URL 才注入）
    og = ""
    if site_base:
        base = site_base.rstrip('/')
        permalink = f"{base}/{DIGESTS_SUBDIR}/{digest_filename(slug, lang)}"
        # og:image 用当天 NeuronX 封面（build_wechat 已回填 digest.wechat.cover_wide，且工作流里先于建站跑）
        cover_rel = (digest.get("wechat") or {}).get("cover_wide") or share_card_name(edition)
        img = (f'<meta property="og:image" content="{esc(base + "/" + cover_rel)}">\n'
               if cover_rel else "")
        og = (
            f'<meta property="og:type" content="article">\n'
            f'<meta property="og:site_name" content="{esc(ui["brand_kicker"])}">\n'
            f'<meta property="og:locale" content="{ui["og_locale"]}">\n'
            f'<meta property="og:title" content="{title_attr}">\n'
            f'<meta property="og:description" content="{esc(plain(tldr)[:180])}">\n'
            f'<meta property="og:url" content="{esc(permalink)}">\n'
            f'{img}'
            f'<meta name="twitter:card" content="{"summary_large_image" if cover_rel else "summary"}">\n'
        )

    # 结构化数据：Article。只在有绝对地址且非草稿时出（草稿页是 noindex，不必给搜索引擎讲故事）
    jsonld = ""
    if site_base and not is_draft(digest):
        base = site_base.rstrip("/")
        cover_rel = (digest.get("wechat") or {}).get("cover_wide") or share_card_name(edition)
        article = {
            "@context": "https://schema.org",
            "@type": "Article",
            "headline": re.sub("<[^>]+>", "", pick(digest, "headline", lang) or ui["page_title"]),
            "description": plain(tldr)[:200],
            "datePublished": date_iso,
            "dateModified": date_iso,
            "inLanguage": ui["html_lang"],
            "mainEntityOfPage": f"{base}/{DIGESTS_SUBDIR}/{digest_filename(slug, lang)}",
            "publisher": {"@type": "Organization", "name": B.BRAND_ZH, "url": base + "/"},
        }
        if cover_rel:
            article["image"] = [f"{base}/{cover_rel}"]
        author = author_name()
        if author:
            article["author"] = {"@type": "Person", "name": author}
        jsonld = render_jsonld(article)

    page_title = f'{ui["page_title"]} · {date_disp}' + (f' · {ed_label}' if ed_label else '')

    # 收录相关：不再 noindex（想被搜索引擎收录才能涨粉）。canonical/hreflang/RSS 需要绝对地址，有 SITE_BASE_URL 才出。
    seo = render_head_seo(
        lang, site_base,
        f"{DIGESTS_SUBDIR}/{digest_filename(slug, lang)}",
        alt_path=(f"{DIGESTS_SUBDIR}/{digest_filename(slug, 'en' if lang == 'zh' else 'zh')}" if has_other else None),
        description=plain(tldr))
    take_html = render_take(digest, lang)
    subscribe_html = render_subscribe(lang, site_base, rel_prefix="../")
    # 草稿：不让搜索引擎收录，页面顶部给作者一条醒目的预览提示；发布后重建即消失
    draft = is_draft(digest)
    robots = '<meta name="robots" content="noindex,nofollow">\n' if draft else ""
    draft_html = f'<div class="draft-banner">{esc(wk("draft_banner"))}</div>' if draft else ""

    return f"""<!DOCTYPE html>
<html lang="{ui['html_lang']}">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
{robots}{seo}<link rel="icon" type="image/png" href="../favicon.png">
{og}{jsonld}<title>{esc(page_title)}</title>
<style>{PAGE_CSS}</style>{css_override}
</head>
<body>
{render_topbar(slug, lang, has_other)}
<div class="wrap">
  <header class="mast">
    <div class="kicker">{esc(kicker)}</div>
    <h1 class="title"{dk(digest, "headline")}>{headline}{sub_html}</h1>
    <div class="mast-meta">
      <span><b>{esc(date_disp)}</b> {esc(wd)}</span>
      <span>{esc(ui["sources_prefix"])}{sources_note}</span>
    </div>
  </header>
  {draft_html}
  <div class="disclaimer">{wk("disclaimer")}</div>
  <div class="tldr"><h2>{esc(wk("tldr_h2"))}</h2><p{dk(digest, "tldr")}>{safe_inline(tldr)}</p></div>
  {take_html}
  {player_html}
  {youtube_html}
  {transcript_html}
  {themes_html}
  {keywords_html}
  {watch_html}
  {vids_html}
  {subscribe_html}
  <footer>{esc(ui["page_title"])} · {esc(date_disp)} · {esc(ui["footer_suffix"])}</footer>
</div>
{"" if draft else analytics_snippet(site_base)}</body>
</html>
"""


# ════════════════════════════════════════════════════════════════════════
# 归档清单 + 索引
# ════════════════════════════════════════════════════════════════════════
def manifest_path():
    """归档清单放在站点目录旁边（<SITE_DIR>.manifest.json），不在 site/ 里——site/ 整个会被部署，
    而清单里有草稿的标题和摘要，放进去等于审核前就公开了。"""
    return SITE_DIR + ".manifest.json"


def migrate_legacy_manifest():
    """旧版把清单写在 site/manifest.json（公开）。新位置还没有时把它搬过去；搬完或已有新文件时都删掉旧的，
    免得草稿信息继续随站点发出去。"""
    legacy = os.path.join(SITE_DIR, MANIFEST_NAME)
    if not os.path.exists(legacy):
        return
    new = manifest_path()
    if not os.path.exists(new):
        save_manifest(new, load_manifest(legacy))
        print(f"已把归档清单从 {MANIFEST_NAME} 迁到 {os.path.basename(new)}（不再随站点公开）")
    _remove_if_exists(legacy, label="旧位置的归档清单")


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
    """渲染单日页面（中文必出、有 _en 时英文也出），写入 site/digests/，返回 manifest 条目。"""
    date_iso = digest["date"]
    edition = digest.get("edition", "")
    slug = digest_path_for(date_iso, edition)
    site_base = os.environ.get("SITE_BASE_URL")
    en = has_english(digest)

    os.makedirs(os.path.join(SITE_DIR, DIGESTS_SUBDIR), exist_ok=True)

    # 中文页（路径不变）
    zh_page = render_page(digest, slug, "zh", site_base, has_other=en)
    zh_fname = digest_filename(slug, "zh")
    with open(os.path.join(SITE_DIR, DIGESTS_SUBDIR, zh_fname), "w", encoding="utf-8") as f:
        f.write(zh_page)

    # 英文页（仅当带 _en 内容）；本期无英文内容时，清掉上一次可能残留的英文页，避免孤儿文件
    en_fname = ""
    if en:
        en_page = render_page(digest, slug, "en", site_base, has_other=True)
        en_fname = digest_filename(slug, "en")
        with open(os.path.join(SITE_DIR, DIGESTS_SUBDIR, en_fname), "w", encoding="utf-8") as f:
            f.write(en_page)
    else:
        _remove_if_exists(os.path.join(SITE_DIR, DIGESTS_SUBDIR, digest_filename(slug, "en")),
                          label="旧英文页")

    pod = digest.get("podcast") or {}
    entry = {
        "date": date_iso,
        "edition": edition,
        "title": plain(digest.get("headline", "")),
        "summary": plain(digest.get("tldr", ""))[:200],
        "path": f"{DIGESTS_SUBDIR}/{zh_fname}",
        "audio": (f"{AUDIO_SUBDIR}/{pod['audio']}" if pod.get("audio") else ""),
        "youtube": ("" if is_draft(digest) else youtube_url(digest)),
        "themes": [t.get("title", "") for t in digest.get("themes", [])],
        "status": status_of(digest),       # 草稿不进索引 / RSS / sitemap（见 issue_status.py）
    }
    if en:
        entry["path_en"] = f"{DIGESTS_SUBDIR}/{en_fname}"
        entry["title_en"] = plain(digest.get("headline_en", ""))
        entry["summary_en"] = plain(digest.get("tldr_en", ""))[:200]
    return entry


def upsert(entries, entry):
    entries = [e for e in entries if e.get("path") != entry["path"]]
    entries.append(entry)
    entries.sort(key=lambda e: (e["date"], e.get("edition", "")), reverse=True)
    return entries


INDEX_CSS = """
  @import url('https://fonts.googleapis.com/css2?family=Noto+Serif+SC:wght@600;700;900&family=Noto+Sans+SC:wght@400;500;700&family=Spline+Sans+Mono:wght@500;700&display=swap');
  :root{--ink:#14110f;--paper:#f7f4ee;--paper-deep:#efe9df;--accent:#3b5bdb;--gold:#b8862f;--rule:#d8d0c2;--muted:#6f675c;--navy:#1c2b3a;}
  *{box-sizing:border-box;}
  body{margin:0;background:var(--paper);color:var(--ink);font-family:'Noto Sans SC',sans-serif;line-height:1.7;-webkit-font-smoothing:antialiased;}
  .wrap{max-width:1080px;margin:0 auto;padding:0 26px 90px;}
  .topbar{max-width:1080px;margin:0 auto;padding:16px 26px 0;font-family:'Spline Sans Mono',monospace;font-size:12.5px;text-align:right;}
  .topbar a{color:var(--accent);text-decoration:none;} .topbar a:hover{text-decoration:underline;}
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
  .subscribe{margin:22px 0 0;padding:16px 20px;background:var(--paper-deep);border-radius:12px;display:flex;flex-wrap:wrap;align-items:center;gap:12px 18px;}
  .subscribe .st{flex:1 1 240px;font-size:14px;color:#4a463f;} .subscribe .st b{font-family:'Noto Serif SC',serif;font-size:16px;color:var(--ink);}
  .subscribe a.btn{display:inline-block;font-family:'Spline Sans Mono',monospace;font-size:13px;font-weight:700;text-decoration:none;padding:9px 18px;border-radius:8px;}
  .subscribe a.primary{background:var(--navy);color:#fff;} .subscribe a.ghost{border:1.5px solid var(--navy);color:var(--navy);}
  footer{margin-top:54px;padding-top:18px;border-top:3px double var(--ink);font-size:12px;color:var(--muted);font-family:'Spline Sans Mono',monospace;line-height:1.7;}
"""


def render_index(entries, lang="zh", other_exists=False, site_base=None):
    """按月分组的历史索引。中文列全部；英文只列有英文版的期次。"""
    ui = UI[lang]
    if is_en(lang):
        listed = [e for e in entries if e.get("path_en")]
    else:
        listed = list(entries)

    groups = OrderedDict()
    for e in listed:  # 已倒序
        year, month, _ = e["date"].split("-")
        groups.setdefault(f"{year}-{month}", []).append(e)

    parts = []
    for ym, items in groups.items():
        year, month = ym.split("-")
        if is_en(lang):
            head = f"{MONTHS_EN[int(month) - 1]} {year}"
        else:
            head = f"{year} 年 {int(month)} 月"
        parts.append(f'<section class="month"><h2>{esc(head)}</h2><ul class="list">')
        for e in items:
            ed_map = EDITION_LABEL_EN if is_en(lang) else EDITION_LABEL
            ed = ed_map.get(e.get("edition", ""), "")
            edtag = (" · " + ed) if ed else ""
            au = f'<span class="au">{esc(ui["index_audio_chip"])}</span>' if e.get("audio") else ""
            au += f'<span class="au">{esc(ui["index_video_chip"])}</span>' if e.get("youtube") else ""
            wd = WEEKDAYS_EN_SHORT[weekday_idx(e["date"])] if is_en(lang) else weekday_cn(e["date"])
            if is_en(lang):
                href = e["path_en"]
                title = e.get("title_en", "") or e.get("title", "")
                summary = e.get("summary_en", "") or e.get("summary", "")
            else:
                href = e["path"]
                title = e.get("title", "")
                summary = e.get("summary", "")
            parts.append(
                '<li><a href="%s">'
                '<span class="d">%s %s%s</span>%s'
                '<span class="t">%s</span>'
                '<span class="s">%s</span>'
                "</a></li>" % (
                    esc(href),
                    e["date"][5:], esc(wd), esc(edtag), au,
                    esc(title), esc(summary),
                )
            )
        parts.append("</ul></section>")

    body = "\n".join(parts) if listed else (f'<p class="empty">{esc(ui["index_empty"])}</p>')

    lang_html = ""
    if other_exists:
        lang_html = f'<div class="topbar"><a href="{index_filename("en" if lang == "zh" else "zh")}">{esc(ui["lang_switch"])}</a></div>'

    meta = ui["index_meta"].format(
        count=len(listed),
        updated=(listed[0]["date"] if listed else "—"),
        issue_word=("issue" if len(listed) == 1 else "issues"),
    )

    # 首页被分享时的预览：标题是栏目名（不是「历史归档」），描述用一句话介绍，图是保底分享卡
    og = render_og_site(lang, site_base, index_filename(lang), ui["page_title"], B.BLURB_EN if is_en(lang) else B.BLURB_ZH)

    return f"""<!DOCTYPE html>
<html lang="{ui['html_lang']}">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
{render_head_seo(lang, site_base, index_filename(lang), alt_path=(index_filename("en" if lang == "zh" else "zh") if other_exists else None), description=ui["index_intro"])}{og}<link rel="icon" type="image/png" href="favicon.png">
<title>{esc(ui['index_title'])}</title>
<style>{INDEX_CSS}</style>
</head>
<body>
{lang_html}
<div class="wrap">
  <header class="mast">
    <div class="kicker">{esc(ui['brand_kicker'])}</div>
    <h1>{esc(ui['index_h1'])}</h1>
    <p class="intro">{esc(ui['index_intro'])}</p>
    <div class="meta">{esc(meta)}</div>
  </header>
  {render_subscribe(lang, site_base)}
  {body}
  <footer>{esc(ui['index_footer'])} · <a href="{privacy_filename(lang)}">{esc(PRIVACY["en" if is_en(lang) else "zh"]["title"])}</a></footer>
</div>
{analytics_snippet(site_base)}</body>
</html>
"""


# ════════════════════════════════════════════════════════════════════════
# RSS / sitemap / robots —— 让归档站能被订阅、被搜索引擎收录（都需要绝对地址，故仅在设了 SITE_BASE_URL 时生成）
# ════════════════════════════════════════════════════════════════════════
FEED_MAX_ITEMS = 30


def _xml_text(s):
    """XML 文本转义，并剔除 XML 1.0 不允许的控制字符（否则 RSS 阅读器整份 feed 解析失败）。"""
    s = re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f]", "", str(s or ""))
    return html.escape(s, quote=True)


def render_feed(entries, lang, site_base):
    """RSS 2.0。中文 feed 列全部期次；英文 feed 只列有英文版的期次。"""
    from email.utils import format_datetime
    base = site_base.rstrip("/")
    ui = UI[lang]
    listed = [e for e in entries if (e.get("path_en") if is_en(lang) else e.get("path"))][:FEED_MAX_ITEMS]
    items = []
    for e in listed:
        y, m, d = map(int, e["date"].split("-"))
        pub = format_datetime(datetime.datetime(y, m, d, 12, 0, tzinfo=datetime.timezone.utc))
        href = base + "/" + (e["path_en"] if is_en(lang) else e["path"])
        title = (e.get("title_en") or e.get("title") or "") if is_en(lang) else (e.get("title") or "")
        summ = (e.get("summary_en") or e.get("summary") or "") if is_en(lang) else (e.get("summary") or "")
        items.append(
            f"<item><title>{_xml_text(title)}</title><link>{_xml_text(href)}</link>"
            f'<guid isPermaLink="true">{_xml_text(href)}</guid><pubDate>{pub}</pubDate>'
            f"<description>{_xml_text(summ)}</description></item>")
    last = listed[0]["date"] if listed else None
    build = ""
    if last:
        y, m, d = map(int, last.split("-"))
        build = f"<lastBuildDate>{format_datetime(datetime.datetime(y, m, d, 12, 0, tzinfo=datetime.timezone.utc))}</lastBuildDate>"
    self_url = base + "/" + feed_href(lang)
    return (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<rss version="2.0" xmlns:atom="http://www.w3.org/2005/Atom"><channel>'
        f"<title>{_xml_text(ui['page_title'])}</title><link>{_xml_text(base + '/')}</link>"
        f"<description>{_xml_text(ui['meta_desc_fallback'])}</description>"
        f"<language>{ui['html_lang']}</language>{build}"
        f'<atom:link href="{_xml_text(self_url)}" rel="self" type="application/rss+xml"/>'
        + "".join(items) + "</channel></rss>\n")


def render_sitemap(entries, site_base, any_en):
    """<lastmod> 只给有真实日期的页面：期次页 = 当期日期，索引页 = 最新一期的日期；订阅页没有内容日期，不写（猜的 lastmod 会让爬虫不再信它）。"""
    base = site_base.rstrip("/")
    latest = max((e["date"] for e in entries), default=None)
    latest_en = max((e["date"] for e in entries if e.get("path_en")), default=None)
    urls = [(base + "/", latest)]
    if any_en:
        urls.append((base + "/" + index_filename("en"), latest_en))
    urls.append((base + "/" + subscribe_filename("zh"), None))
    if any_en:
        urls.append((base + "/" + subscribe_filename("en"), None))
    for e in entries:
        urls.append((base + "/" + e["path"], e["date"]))
        if e.get("path_en"):
            urls.append((base + "/" + e["path_en"], e["date"]))
    body = "".join(
        f"<url><loc>{_xml_text(u)}</loc>" + (f"<lastmod>{d}</lastmod>" if d else "") + "</url>"
        for u, d in urls)
    return ('<?xml version="1.0" encoding="UTF-8"?>\n'
            f'<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">{body}</urlset>\n')


def render_robots(site_base):
    """允许抓取全站。微信复制页是同一内容的重复版本，靠 vercel.json 给 /wechat/ 加的 X-Robots-Tag: noindex 挡住收录——
    不能再用 Disallow：日报页的 og:image 是 /wechat/<日期>/cover_wide.png，Disallow 会让 X / Facebook 的爬虫
    按 robots.txt 放弃抓这张图，分享卡就没有配图；而且被 Disallow 的页面，爬虫也读不到它的 noindex 头。"""
    return ("User-agent: *\nAllow: /\n"
            f"Sitemap: {site_base.rstrip('/')}/sitemap.xml\n")


def main():
    os.makedirs(SITE_DIR, exist_ok=True)
    # 站点 favicon：用 NeuronX icon（assets/）拷到 site/favicon.png，页面 <link rel=icon> 引用它
    import shutil
    assets = os.path.join(os.path.dirname(__file__), "..", "assets")
    icon_src = next((p for p in (os.path.join(assets, "brand", "icon_180.png"), os.path.join(assets, "neuronx_icon_180.png"))
                     if os.path.exists(p)), None)
    if icon_src:
        shutil.copyfile(icon_src, os.path.join(SITE_DIR, "favicon.png"))
    for site_name, src_name in SHARE_CARDS.values():           # 保底分享卡：默认卡（首页 / 订阅页 / 无封面的页面）+ 周刊卡
        og_src = os.path.join(assets, "brand", src_name)
        if os.path.exists(og_src):
            shutil.copyfile(og_src, os.path.join(SITE_DIR, site_name))
    migrate_legacy_manifest()
    mf_path = manifest_path()
    entries = load_manifest(mf_path)
    site_base = (os.environ.get("SITE_BASE_URL") or "").strip() or None
    if os.environ.get("CF_ANALYTICS_TOKEN", "").strip() and not analytics_token():
        print("提示：CF_ANALYTICS_TOKEN 格式不对（应是 32 位字母数字），本次建站不带访问统计。", file=sys.stderr)

    digest_path = sys.argv[1] if len(sys.argv) > 1 else os.environ.get("DIGEST_PATH", "")
    if digest_path and os.path.exists(digest_path):
        with open(digest_path, encoding="utf-8") as f:
            digest = json.load(f)
        entry = ingest(digest)
        entries = upsert(entries, entry)
        save_manifest(mf_path, entries)
        extra = " (+EN)" if entry.get("path_en") else ""
        print(f"已归档：{entry['date']} — {entry['title']}{extra}")
    elif digest_path:
        print(f"提示：未找到 {digest_path}，仅重建索引。", file=sys.stderr)
    else:
        print("提示：未提供 digest JSON，仅重建索引。", file=sys.stderr)

    # 草稿闸门：manifest 记全部期次，但索引 / RSS / sitemap 只列已发布的（草稿页仍在 digests/ 下供作者预览）
    n_draft = sum(1 for e in entries if not entry_is_published(e))
    entries = [e for e in entries if entry_is_published(e)]
    if n_draft:
        print(f"  {n_draft} 期仍是草稿：不进索引 / RSS / sitemap（发布后会出现）")

    # 中英两个索引：英文索引仅在存在英文版期次时才写出并互链
    any_en = any(e.get("path_en") for e in entries)
    with open(os.path.join(SITE_DIR, index_filename("zh")), "w", encoding="utf-8") as f:
        f.write(render_index(entries, "zh", other_exists=any_en, site_base=site_base))
    if any_en:
        with open(os.path.join(SITE_DIR, index_filename("en")), "w", encoding="utf-8") as f:
            f.write(render_index(entries, "en", other_exists=True, site_base=site_base))
    else:
        # 没有任何英文版期次：清掉可能残留的英文索引，避免它指向已删除的英文页
        _remove_if_exists(os.path.join(SITE_DIR, index_filename("en")), label="旧英文索引")

    # 订阅页：中文必出；有英文版期次时另出英文
    with open(os.path.join(SITE_DIR, subscribe_filename("zh")), "w", encoding="utf-8") as f:
        f.write(render_subscribe_page(entries, "zh", other_exists=any_en, site_base=site_base))
    if any_en:
        with open(os.path.join(SITE_DIR, subscribe_filename("en")), "w", encoding="utf-8") as f:
            f.write(render_subscribe_page(entries, "en", other_exists=True, site_base=site_base))
    else:
        _remove_if_exists(os.path.join(SITE_DIR, subscribe_filename("en")), label="旧英文订阅页")

    # 隐私政策：两种语言都出（Google OAuth 品牌页要填这个链接，审核看英文版）
    for lg in ("zh", "en"):
        with open(os.path.join(SITE_DIR, privacy_filename(lg)), "w", encoding="utf-8") as f:
            f.write(render_privacy_page(lg, site_base=site_base))

    # RSS + sitemap + robots：需要绝对地址，没设 SITE_BASE_URL 就跳过（并清掉残留，避免指向旧域名）
    if site_base:
        with open(os.path.join(SITE_DIR, feed_href("zh")), "w", encoding="utf-8") as f:
            f.write(render_feed(entries, "zh", site_base))
        if any_en:
            with open(os.path.join(SITE_DIR, feed_href("en")), "w", encoding="utf-8") as f:
                f.write(render_feed(entries, "en", site_base))
        else:
            _remove_if_exists(os.path.join(SITE_DIR, feed_href("en")), label="旧英文 RSS")
        with open(os.path.join(SITE_DIR, "sitemap.xml"), "w", encoding="utf-8") as f:
            f.write(render_sitemap(entries, site_base, any_en))
        with open(os.path.join(SITE_DIR, "robots.txt"), "w", encoding="utf-8") as f:
            f.write(render_robots(site_base))
        print(f"已生成 RSS / sitemap.xml / robots.txt（{site_base}）")
    else:
        print("提示：未设置 SITE_BASE_URL，跳过 RSS / sitemap / robots（它们需要绝对地址）。", file=sys.stderr)

    n_en = sum(1 for e in entries if e.get("path_en"))
    print(f"索引已重建：{len(entries)} 期（英文版 {n_en} 期）→ {os.path.join(SITE_DIR, 'index.html')}"
          + (f" + index.en.html" if any_en else ""))


if __name__ == "__main__":
    main()
