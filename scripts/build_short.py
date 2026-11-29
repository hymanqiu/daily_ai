#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
一手 AI 日报 · 竖屏精修版（data/video_<date>.json + 素材包 → output/video/<date>/short/）
══════════════════════════════════════════════════════════════════════════
国内三个平台（小红书 / 抖音 / 视频号）每天一条：选题分最高的那件（story_score.pick_story，2026-11-04 起；够分时
再加第 2 条，见 --extra——2026-11-11 起小红书也发第 2 条；
以前是头条、头条是融资新闻就顺延——可大公司的钱恰恰最有人看，该跳的只是小公司的常规融资，打分里已经扣分）。
和试水版 build_vertical_video.py（从整期横屏里切一段）不同，这条是单独做的：

  1. 短稿：一次模型调用（prompts/build-short.md），30～45 秒、约 120～220 字：第一句钩子 → 3～4 句讲清楚 → 影响（不加结尾提问）；
     每个阿拉伯数字都必须原样出自这件事的原始材料（日报条目 + 分镜旁白 + 原文划亮句），不合格把原因喂回去重写一次。
     同时出：钩子卡大字、三个平台的标题、封面字、发布文案正文、话题。
  2. 配音：逐句单独合成（默认和日播同一个声音 doubao2 · 刘飞 2.0），去首尾静音、略提速（SHORT_SPEED，默认 1.08），句间 0.1 秒。
     本机没有豆包密钥时退回 macOS 声音出样片（日志里说明）。
  3. 画面：原生竖屏，不再裁横屏——
       ┌────────────────┐  y ≈190      品牌小字 + 日期（小红书：AI晨读 · 每日晨读；抖音 / 视频号：NeuronX · 一手 AI 日报）
       │ 这件事的标题    │  y ≈250~     大标题，最多 2 行
       │┌──────────────┐│  y 520~1330  画面框 1080×810：原文划亮片段 / 截图里划亮那一段放大 / 配图，慢推；
       ││   钩子卡 /    ││              卡片镜（钩子 / 数字 / 引语 / 结尾）框里不放图，大字直接写在模糊底上
       ││   数字卡 …    ││
       │└──────────────┘│
       │        来源 · x │
       │  逐句大字幕      │  y ≈1400~    数字、英文名高亮
       └────────────────┘  y >1600     留空（平台按钮 / 文案区）
     第 1 帧就是钩子卡（小红书默认拿首帧当封面），结尾卡 = 关注引导，不提问（账号名只出现在画面上，旁白里不提）。
  4. 封面：3:4（1080×1440）一张，大数字 + 大字 + 小字，两个品牌各一张；只进 Actions 产物（2026-11-01 起手机发布包不发封面，上传时从视频里选）。
  5. 多家出处 + 作者观点（2026-11-16 起，视频号复盘：单篇改写 + 别人的图 + AI 配音在平台看来像「编译搬运」，
     官方条款里「整合引用内容」也不能声明原创——要有作者自己的判断）：
       · 原始材料里加上这件事各家出处的正文（主出处 + extra_urls，读得到的才加；付费墙的跳过），稿子按出处整合、标明谁说的；
       · 模型同时起草 2～3 个「我认为……」的观点候选（script.takes），不进旁白；先出的是没加观点的版本，手机发布包把候选和填表链接发给作者；
       · 作者在「竖屏加观点」工作流（short-take.yml）里选一个或自己写，--take 用同一份稿子在最后加一句观点（观点卡 + 同一个 AI 声音）重渲，
         观点也写进三个平台的发布文案。

输出（--brands 默认两个都出）：
  short/<date>_<sid>_short_xhs.mp4 / _neuronx.mp4      小红书用 xhs；抖音、视频号用 neuronx
  short/<date>_<sid>_cover_xhs.png / _neuronx.png
  short/short.json                                     稿子、三个平台的发布文案、时间轴、警告（--reuse 时复用稿子不再调模型）

用法：
  python scripts/build_short.py data/video_2026-10-29.json                 # 素材包在 output/video/<date>/
  python scripts/build_short.py data/video_2026-10-29.json --reuse         # 改了画面代码，只重渲（不调模型；配音有缓存）
  python scripts/build_short.py data/video_2026-10-29.json --story s2      # 指定这件事
  python scripts/build_short.py data/video_2026-10-29.json --record --take 2           # 用记下的稿子 + 第 2 个观点候选重渲
  python scripts/build_short.py data/video_2026-10-29.json --record --extra --take "我认为……"   # 第 2 条，自己写的观点
环境变量：OPENAI_API_KEY / OPENAI_MODEL（同分镜表）、SHORT_TTS_PROVIDER（默认 VIDEO 的 TTS_PROVIDER，再默认 doubao2）、
          SHORT_TTS_FALLBACK（首选引擎整条配不下来时依次试的备用引擎，默认 doubao,openai；空串 = 不要备用）、
         SHORT_SPEED（语速倍数，默认 1.08）、SUB_FONT（同横屏）、SHORT_FETCH_SOURCES=0（不抓各家出处的正文）、
         SHORT_REWRITE=1 / 重写（不复用记下的稿子；新闻视频「竖屏稿要不要重写」选「重写」时传进来）、
         SHORT_NOTE（作者的编辑要求：角度 / 要结合什么，只管写法、不算事实依据）、
         SHORT_EXTRA（作者补充的材料，换行或「 | 」分隔：链接会去抓正文，文字原样当作原始材料；只在重写稿子时用）、
         SHORT_TAKES_ONLY=1 / 只重新生成观点（旁白、标题、文案都用记下的稿子，只重写观点候选）、
         SHORT_FX_HOOK / SHORT_FX_CARDS（1 = 钩子卡 / 数字卡和引语卡用 Remotion 动画，见 video_fx/src/HookCard.tsx、ShortCard.tsx；
         本机默认 0，CI 默认 1；渲不出来自动回到 ffmpeg + ASS 版）、
         SHORT_VISUAL_QC=0（出片后不看画面；默认看一遍：黑屏 / 闪帧 / 连续 3 秒不动记进 short.json 的 visual_qc，
         并出逐秒截图检查表 short/qc/sheet_NN.jpg，见 scripts/visual_qc.py）。
依赖：ffmpeg 要带 libass（macOS 用 /opt/homebrew/opt/ffmpeg-full/bin）。
"""

import os
import re
import sys
import json
import glob
import shutil
import hashlib
import argparse
import datetime
import subprocess

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE)
import build_news_video as V  # noqa: E402
import build_shotlist as SL  # noqa: E402
import build_vertical_video as VV  # noqa: E402
import build_xhs as BX  # noqa: E402
import story_score  # noqa: E402
import fx_clips as FX  # noqa: E402
from brand import BRAND_ZH, PRODUCT_ZH, SHORT_OUTRO_ZH  # noqa: E402
from pipeline_v2 import GUARD, extract_json  # noqa: E402

PROMPT = os.path.join(ROOT, "prompts", "build-short.md")
VW, VH = 1080, 1920
BOX_Y, BOX_W, BOX_H = 520, 1080, 810
BOX_MID = BOX_Y + BOX_H // 2
CW, CH = 1080, 1440                                  # 封面 3:4
FPS = 30
SIDE = 64
GLYPH = VV.GLYPH
ACCENT = "&H004AD5FF&"                               # #FFD54A（ASS 是 BGR）
WHITE = "&H00FFFFFF&"
SPEED = float(os.environ.get("SHORT_SPEED") or 1.08)
GAP = 0.10                                           # 句间停顿
LEAD = 0.5                                           # 开口前留 0.5 秒：钩子卡先进场（0.13 秒就开口太冲，2026-10-31 作者说开头突兀）
TAIL = 2.0                                           # 最后一句念完后结尾卡（只有关注引导，不再提问）停留的时间
CRF = os.environ.get("SHORT_CRF") or "20"
# 平台界面占掉的地方：抖音 / 视频号右侧一列按钮（点赞 / 评论 / 分享）大约 x>930、y 900~1600；底部 y>1600 是文案区。
# 字幕和大字都放在左边 64 ~ 右边留 150 的范围里，字幕底边不超过 ~1560
SAFE_R = 150
SUB_Y = 1370
SUB_W = VW - SIDE - SAFE_R
SUB_X = SIDE + SUB_W // 2
VISUAL_QC = os.environ.get("SHORT_VISUAL_QC", "1") != "0"      # 出片后看一遍画面（黑屏 / 闪帧 / 静止 + 检查表），只记录不拦
VISUAL_FREEZE_SEC = 3.0
LOUDNORM = "loudnorm=I=-14:TP=-1.5:LRA=11"            # 平台常见的响度（之前样片 -18 LUFS，手机外放偏小）
# 钩子卡改用 Remotion（video_fx/src/HookCard.tsx）：第 1 帧就是完整的钩子卡（真实数字 + 整句大字），数字回弹落定、强调色横线扫开、光晕亮起。
# （2026-11-10 的第一版是数字从 0 数上去、大字逐字升起；11-18 改掉：第 1 帧不能是空的，也不能停在数到一半的数上。）
# 2026-11-10 起。本机默认关，SHORT_FX_HOOK=1 打开；CI（news-video.yml shorts job）默认开，仓库变量 SHORT_FX_HOOK=0 关。渲不出来（没装 Node 依赖 / 渲染报错）就回到 ffmpeg + ASS 版，不会因此失败
FX_HOOK = os.environ.get("SHORT_FX_HOOK", "0") == "1"
HOOK_SRC = os.path.join(FX.FX_DIR, "src", "HookCard.tsx")
# 数字卡 / 引语卡也改用 Remotion（video_fx/src/ShortCard.tsx，2026-11-18 起）：数字从 0 数上去、横线扫开、说明逐行升起；
# 引语左边一道竖线往下长、引语逐行升起。版式和 ASS 版对齐（折行用同一个 VV.wrap，在这边算好传过去）。
# 开关和回退同钩子卡：本机默认关，SHORT_FX_CARDS=1 打开；CI 默认开，仓库变量 SHORT_FX_CARDS=0 关；渲不出来回到 ffmpeg + ASS 版
FX_CARDS = os.environ.get("SHORT_FX_CARDS", "0") == "1"
CARD_SRC = os.path.join(FX.FX_DIR, "src", "ShortCard.tsx")
FX_CARD_KINDS = ("number", "quote")
AI_TAG = "AI 合成配音"                                 # 显式标识：画面右上角一直挂着（发布时平台的 AI 声明照样要勾）
LATIN_OK = {"ai", "app", "api", "ceo", "cto", "gpu", "cpu", "pc", "it", "ok", "token", "tokens"}   # Token 直接写（作者 11-17 定）

# 品牌：顶部小字、结尾卡的关注引导、封面角标。只有小红书用 AI晨读 人设，抖音 / 视频号用 NeuronX（2026-10-30 作者定）
BRANDS = {
    "xhs": {"top": f"{BX.ACCOUNT_ZH} · {BX.COLLECTION_ZH}", "cta": f"关注 {BX.ACCOUNT_ZH} · 每天一条",
            "foot": BX.COLLECTION_ZH},
    "neuronx": {"top": f"{BRAND_ZH} · {PRODUCT_ZH}", "cta": f"关注 {BRAND_ZH} · 每天一条", "foot": PRODUCT_ZH},
}
NEURONX_OUTRO = SHORT_OUTRO_ZH

# 抖音专用文案（2026-11-09 抖音数据复盘，见 docs/private/平台数据分析-抖音.md（作者本机，不入库））：视频号 / 小红书不用这两项，各平台用户群不同，分别调。
# 1) 结尾关注引导：原来是功能描述（「替你读完英文一手信源」），14 条 11 月视频只涨了 3 个粉；改成观众能得到的结果。
DOUYIN_OUTRO = f"每天 60 秒，看完 AI 圈最重要的一件事，关注 {BRAND_ZH}。"
# 2) 互动提问：原来是封闭的「你会……吗？评论区说说」，11 月累计只有 3 条评论；抖音改成站队（评论 1 / 评论 2），好回答，也更容易带评论。
DOUYIN_ASK_RULES = (       # (关键词, 提问)：按内容挑一句对得上的
    (re.compile(r"漏洞|后门|泄露|泄漏|攻破|投毒|恶意|冒牌|窃取|诈骗|钓鱼|木马"), "你会检查自己的项目 / 电脑吗？会评论 1，不会评论 2。"),
    (re.compile(r"融资|估值|上市|S-1|IPO|股价|收入|营收|盈利|亏损|收购"), "这个价格你怎么看？合理评论 1，太高评论 2。"),
    (re.compile(r"开源|发布|上线|推出|新版|本地|免费|降价|工具|技能|模型"), "你会第一时间试吗？会评论 1，不会评论 2。"),
    (re.compile(r"禁令|禁止|监管|起诉|暂停|限制|政策"), "你支持这个做法吗？支持评论 1，反对评论 2。"),
)
DOUYIN_ASK_DEFAULT = "这件事和你有关吗？有关评论 1，无关评论 2。"


def douyin_ask(text):
    t = str(text or "")
    for pat, q in DOUYIN_ASK_RULES:
        if pat.search(t):
            return q
    return DOUYIN_ASK_DEFAULT

LINES_MIN, LINES_MAX = 3, 7
TOTAL_MIN, TOTAL_MAX = 90, 260                       # 硬界限（提示词里要的是 120～220）
LINE_MAX = 40
HOOK_BIG_MAX, COVER_BIG_MAX, COVER_SUB_MAX = 14, 10, 16
NUMBER_MAX, LABEL_MAX, QUOTE_MAX = 8, 12, 30
XHS_TITLE_MAX, DOUYIN_TITLE_MAX, CH_MIN, CH_MAX = 20, 30, 6, 16
BODY_MAX = 160
# 观点候选（2026-11-16 起）：第一人称、一句话，作者挑一个加在旁白最后。
TAKES_MAX = 3
TAKE_LEN_MIN, TAKE_LEN_MAX = 10, 36                  # 按 narration_len 算；作者自己写的放宽到 CUSTOM_TAKE_MAX
CUSTOM_TAKE_MAX = 60
# AI 腔（2026-11-17 作者：观点「太 AI 化，像硬塞进去的」——11-16 的候选全是「我认为，最该分清的是……」「需要把……分开看」）：
# 套话开头、说教、两边都不得罪的空话。命中就去掉，第一次生成时合格的不到 2 个会打回重写一次。
TAKE_CLICHE_RE = re.compile(r"^(我认为|在我看来|我更关心|我更在意|我的看法是|我觉得)|分清|分开看|区分开|值得(关注|思考|细看|留意)|更值得|最该|"
                            r"不容忽视|意味着|需要(注意|留意|关注|警惕)|要(注意|留意)|对于.{1,12}(而言|来说)|不能(简单地?)?(把|只看|等同)|关键(不是|在于)")
TAKE_BANNED_RE = re.compile(r"重磅|炸裂|王炸|颠覆|吊打|细思极恐|震惊|值得关注|意义重大")
# 观点只谈公司、产品、行业和普通人，不评价政府、官员和政策立场（没有新闻资质的自媒体碰时政的风险最大）；也不给投资建议
TAKE_POLITICS_RE = re.compile(r"政府|白宫|国会|议员|部长|总统|特朗普|拜登|贝森特|卢特尼克|鲁比奥|中方|美方|北京方面|华盛顿|当局|官方立场|执政")
TAKE_ADVICE_RE = re.compile(r"买入|卖出|抄底|做空|押注|加仓|减仓|值得投资|建议(大家|你)|股价(会|将)")
SOURCES_MAX, SOURCE_CHARS = 3, 2500                  # 各家出处的正文：最多几家、每家多少字
BANNED_RE = re.compile(r"我认为|我觉得|我们认为|重磅|炸裂|王炸|颠覆|吊打|值得关注|意义重大|细思极恐|震惊")
ACCOUNT_RE = re.compile(r"AI\s*晨读|晨读|NeuronX|一手\s*AI\s*日报", re.I)
NUM_RE = re.compile(r"\d+(?:[.,]\d+)*")


class ShortError(ValueError):
    pass


# ─────────────────────────────────────────────────────────
# 选题与原始材料
# ─────────────────────────────────────────────────────────
def pick_story(sl):
    """选题分最高的那件（story_score；同分按日报顺序）。"""
    sid = story_score.pick_story(sl, story_score.DOMESTIC_BONUS)
    if not sid:
        raise ShortError("分镜表里没有 stories")
    return sid


def extra_story(sl):
    """第 2 条（2026-11-04 起抖音 / 视频号；2026-11-11 起小红书也发，图文停了）：选题分第二高、而且也够分（≥ story_score.MIN_SCORE）的那件；
    没有就 None（这天只发 1 条，不硬凑）。"""
    picks = story_score.shorts_picks(sl, 2, bonus=story_score.DOMESTIC_BONUS)
    return picks[1] if len(picks) > 1 else None


def story_shots(sl, sid):
    return [s for s in sl.get("shots") or [] if s.get("story") == sid]


def source_text(sl, digest, sid, extra=""):
    """这件事的全部原始材料（给模型看，也是数字核对的依据）：日报条目标题 / 摘要 / 英文摘要 / 所在专题解读 + 分镜里这件事的旁白、
    数字卡、引语、原文划亮句；它是头条时再加开场镜。extra：各家出处的正文（other_sources），接在最后。"""
    st = next(s for s in sl["stories"] if s["id"] == sid)
    info = SL.story_pool(digest).get(st.get("url"), {})
    parts = [st.get("title"), st.get("why"), st.get("summary_en"), st.get("source"),
             info.get("title"), info.get("summary"), info.get("summary_en"), info.get("analysis")]
    shots = story_shots(sl, sid)
    first = (sl.get("stories") or [{}])[0].get("id") == sid
    if first:
        shots = [s for s in sl.get("shots") or [] if s.get("kind") == "hook"] + shots
    for s in shots:
        parts += [s.get("narration"), s.get("number"), s.get("label"), s.get("quote"), (s.get("evidence") or {}).get("quote")]
    seen, out = set(), []
    for p in parts:
        p = SL.plain(p)
        if p and p not in seen:
            seen.add(p)
            out.append(p)
    if extra:
        out.append(extra)
    return "\n".join(out)


def other_sources(st, fetch=None, max_sources=SOURCES_MAX, max_chars=SOURCE_CHARS, log=print):
    """这件事各家出处的正文（主出处 + extra_urls），给短稿做多源整合：「【出处 · CNBC】正文……」一家一段。
    读不到正文的（付费墙、推文、视频、抓取失败）跳过——只有标题的报道已经在日报摘要里了。任何失败都不抛。"""
    if fetch is None:
        import fetch_article
        fetch = fetch_article.fetch_text
    cands = [(st.get("url"), st.get("source"))] + [(e.get("url"), e.get("source")) for e in st.get("extra_urls") or []
                                                   if isinstance(e, dict)]
    out, seen = [], set()
    for url, name in cands:
        if not url or url in seen or len(out) >= max_sources:
            continue
        seen.add(url)
        try:
            rec = fetch(url, max_chars=max_chars) or {}
        except Exception as e:  # noqa: BLE001
            log(f"  出处没抓到（{name or url}）：{str(e)[:120]}")
            continue
        text = SL.plain(rec.get("text") or "")
        if rec.get("kind") != "article" or len(text) < 200:
            continue
        out.append(f"【出处 · {SL.plain(name) or rec.get('final_url') or url}】{text[:max_chars]}")
    return "\n".join(out)


def _norm_num_src(text):
    return re.sub(r"\s+", "", text or "").replace(",", "").replace("，", "")


def _unit_values(text):
    """带单位的数字 → 数值集合（2.4T、1M、$90.4B、7.5 亿、100 万……；没带单位的不算）。和 fact_check 同一套单位表。"""
    import fact_check as FC
    out = set()
    for m in FC._ANY_NUM.finditer(FC.plain(text or "")):
        n, zh, en = m.groups()
        if not (zh or en):
            continue
        try:
            out.add(float(n.replace(",", "").rstrip(".")) * (FC.ZH_UNIT[zh] if zh else FC.EN_UNIT[en.lower()]))
        except (ValueError, KeyError):
            continue
    return out


UNIT_AFTER_RE = re.compile(r"\s*(?:(万亿|千万|百万|万|亿|千)|(thousand|million|billion|trillion|bn|mn|tn|k|m|b|t)\b)", re.I)


def bad_numbers(text, source):
    """text 里不在原始材料里的阿拉伯数字（按完整数字比，不让 5 混进 5000；千分位逗号不计）。
    2026-11-17 起允许标准的单位换算（作者定）：「100万」对得上材料里的「1M」、「2.4万亿」对得上「2.4T」。
    带单位的数字按换算后的数值比（必须完全相等；「1亿」对不上「1M」，四舍五入、约数照旧不行）；不带单位的照旧按字面比。"""
    import fact_check as FC
    src = _norm_num_src(source)
    src_vals = None
    out = []
    t = text or ""
    for m in NUM_RE.finditer(t):
        raw = m.group(0)
        n = raw.replace(",", "")
        u = UNIT_AFTER_RE.match(t, m.end())
        if u:
            try:
                v = float(n) * (FC.ZH_UNIT[u.group(1)] if u.group(1) else FC.EN_UNIT[u.group(2).lower()])
            except (ValueError, KeyError):
                v = None
            if v is not None:
                src_vals = _unit_values(source) if src_vals is None else src_vals
                if any(abs(v - x) <= 1e-9 * max(abs(x), 1) for x in src_vals):
                    continue
                out.append(raw)
                continue
        if not re.search(r"(?<![\d.])" + re.escape(n) + r"(?![\d])", src):
            out.append(raw)
    return out


def asset_list(sl, shots_dir, sid):
    """这件事能用的画面：原文划亮片段（fx:<镜号>）、截图（page:<镜号>，有划亮句就放大那一段）、配图（media:<n>）。"""
    out, seen = [], set()
    for s in story_shots(sl, sid):
        if s.get("kind") not in ("screenshot", "tweet") or not s.get("image") or s.get("image_kind") == "bg":
            continue
        n = s.get("id")
        ev = s.get("evidence") or {}
        fx = f"fx_{int(n):02d}.mp4" if isinstance(n, int) else ""
        if fx and os.path.exists(os.path.join(shots_dir, fx)):
            out.append({"id": f"fx:{n}", "kind": "fx", "file": fx, "host": s.get("host") or "",
                        "desc": "原文划亮动画：" + SL.plain(ev.get("quote") or s.get("narration"))[:140]})
        img = s["image"]
        if img in seen or not os.path.exists(os.path.join(shots_dir, img)):
            continue
        # YouTube 页面截图不进精修版：无头浏览器里播放器是黑的，CI 上还常是人机验证（11-01「请登录确认你不是聊天机器人」）；用配图（视频封面）
        if (s.get("host") or "").removeprefix("www.").removeprefix("m.") in ("youtube.com", "youtu.be") and not ev.get("rect"):
            continue
        seen.add(img)
        out.append({"id": f"page:{n}", "kind": "page", "file": img, "host": s.get("host") or "",
                    "rect": ev.get("rect"), "lines": ev.get("lines") or [], "image_w": ev.get("image_w"),
                    "desc": ("来源网页截图，放大划亮句：" + SL.plain(ev.get("quote"))[:140]) if ev.get("rect")
                    else "来源网页截图：" + SL.plain(s.get("narration"))[:80]})
    # 配图只用第一张：capture_shots 先收主来源的图、再收其它出处页面的 og:image，第二张起常常是转载方自己的广告图
    # （10-30：讲「Cursor 已下架」时配了安全公司 Phorion 的产品图）；文件名里看不出哪张来自哪里，宁可少用
    for p in sorted(glob.glob(os.path.join(shots_dir, f"story_{sid}_m*.png")), key=lambda x: int(re.search(r"_m(\d+)\.png$", x).group(1)))[:1]:
        m = re.search(r"_m(\d+)\.png$", p)
        out.append({"id": f"media:{m.group(1)}", "kind": "media", "file": os.path.basename(p), "host": "",
                    "desc": "这件事主来源的配图（封面图 / 正文图）"})
    return out


# ─────────────────────────────────────────────────────────
# 短稿：提示词 → 校验
# ─────────────────────────────────────────────────────────
def build_prompt(source, assets, feedback="", note=""):
    with open(PROMPT, encoding="utf-8") as f:
        rules = f.read()
    lst = "\n".join(f"- {a['id']}：{a['desc']}" for a in assets) or "（没有素材，只能用 hook / number / quote 卡）"
    nt = f"\n\n<作者的编辑要求>\n{note}\n</作者的编辑要求>" if note else ""
    fb = f"\n\n<上次被打回的原因>\n{feedback}\n</上次被打回的原因>\n请改正后重新输出完整 JSON。" if feedback else ""
    return f"{GUARD}{rules}\n\n<原始材料>\n{source}\n</原始材料>\n\n<素材清单>\n{lst}\n</素材清单>{nt}{fb}"


def author_material(spec, fetch=None, log=print):
    """作者补充的材料（SHORT_EXTRA）：换行或「 | 」分隔；http(s) 链接去抓正文（读不到就跳过并说明），其它原样当作材料。"""
    if fetch is None:
        import fetch_article
        fetch = fetch_article.fetch_text
    out = []
    for part in re.split(r"\n|\s\|\s", spec or ""):
        part = part.strip()
        if not part:
            continue
        if re.match(r"https?://\S+$", part):
            try:
                rec = fetch(part, max_chars=SOURCE_CHARS) or {}
            except Exception as e:  # noqa: BLE001
                rec = {"kind": "error", "reason": str(e)[:120]}
            text = SL.plain(rec.get("text") or "")
            if rec.get("kind") == "article" and len(text) >= 200:
                out.append(f"【作者补充的出处 · {rec.get('title') or part}】{text[:SOURCE_CHARS]}")
            else:
                log(f"  ⚠️ 作者补充的链接没读到正文，跳过：{part}（{rec.get('reason') or rec.get('kind')}）")
        else:
            out.append(f"【作者补充】{SL.plain(part)}")
    return "\n".join(out)


def _s(v):
    return SL.plain(v if isinstance(v, str) else "")


def subject_problem(hook_line, title):
    """钩子句有没有点出主角：标题里有英文名就至少带一个，没有就至少和标题共用一个两字词；也不能以数字 / 「最多」开头。"""
    if re.match(r"^(最多|超过|高达|近|约|已有)?\s*\d", hook_line):
        return "第一句不要以数字或「最多 / 超过」开头，先说主角（谁 / 什么东西出了什么事）"
    names = [w for w in re.findall(r"[A-Za-z][A-Za-z0-9.\-]+", title or "") if w.lower() not in LATIN_OK]
    if names:
        if not any(n.lower() in hook_line.lower() for n in names):
            return f"第一句没点出主角：要带上标题里的名字（{' / '.join(names)}）"
    elif title and not (SL._cjk_bigrams(title) & SL._cjk_bigrams(hook_line)):
        return f"第一句没点出主角：要说到标题「{title}」里的那件事"
    return ""


HOOK_OPENER_RE = re.compile(r"^\s*(据报道|据悉|近日|今日|今天|刚刚|最新消息|大家好|各位|你知道吗|你听说|来看看|一起来|让我们|快来)")
HOOK_FACT_RE = re.compile(r"\d|" + story_score.TENSION_RE.pattern + "|" + story_score.USEFUL_RE.pattern
                          + r"|发布|上线|开源|推出|宣布|披露|完成|提交|超过|突破|首次|发现|攻破|曝|测试|不能|无法|支持|计划|拟|获|收购|上市|限制|关闭|终止|修复|证明|提速"
                          # 2026-11-25 补：11-21「Cursor 考虑逐步停用中国开放模型」没有数字，这些动作词又不在名单里，两稿都被打回、当天没出精修版
                          r"|停用|弃用|禁用|封禁|暂停|下架|撤回|叫停|考虑|起诉|裁员|辞职|离职|复职|涨价|降价|融资|投资|签约|合作|接入|采用")
HOOK_LINE_MIN, HOOK_LINE_MAX, HOOK_BIG_MIN = 12, 36, 4


def hook_problem(hook_line, hook_big=""):
    """前 3 秒的钩子（第一句 + 钩子卡大字）合不合格：账号 8 秒的人均观看时长（2026-11 后台数据）说明多数人在开头就划走了。
    不合格 → 打回重写：套话开场 / 设问吊胃口 / 太长太短 / 没有具体事实（数字、结果、动作）/ 钩子卡大字太空。"""
    t = (hook_line or "").strip()
    m = HOOK_OPENER_RE.match(t)
    if m:
        return f"第一句不要用「{m.group(1)}」这类套话开场，直接说主角出了什么事"
    if re.search(r"[？?]|吗[。！!]?$", t):
        return "第一句不要设问，直接给结论 / 事实"
    n = SL.narration_len(t)
    if n < HOOK_LINE_MIN or n > HOOK_LINE_MAX:
        return f"第一句 {n} 字，要 {HOOK_LINE_MIN}～{HOOK_LINE_MAX} 字（短到装不下事实、长到前 3 秒念不完都不行）"
    if not HOOK_FACT_RE.search(t):
        return f"第一句没有具体的事实：要带数字，或明确的结果 / 动作（发布、攻破、泄露、开源……）。你写的是「{t}」"
    if SL.label_width(hook_big or "") < HOOK_BIG_MIN:
        return f"hook.big 太短（至少 {HOOK_BIG_MIN} 字），要能单独看懂这件事"
    return ""


def take_problem(text, source, custom=False):
    """一个观点合不合格 → 原因或 ""。custom：作者自己写的，只查长度、账号名、链接（观点和数字由作者负责）。"""
    t = (text or "").strip()
    n = SL.narration_len(t)
    hi = CUSTOM_TAKE_MAX if custom else TAKE_LEN_MAX
    if n < (6 if custom else TAKE_LEN_MIN) or n > hi:
        return f"{n} 字，要 {6 if custom else TAKE_LEN_MIN}～{hi} 字"
    for pat, what in ((ACCOUNT_RE, "账号名"), (VV._LINK_RE, "链接 / 域名")):
        if pat.search(t):
            return f"出现了{what}"
    if custom:
        return ""
    m = TAKE_CLICHE_RE.search(t)
    if m:
        return f"AI 腔「{m.group(0)}」：要像人说话、直接给判断，不要套话 / 说教"
    if re.search(r"[？?]", t):
        return "不要提问"
    for pat, what in ((TAKE_BANNED_RE, "情绪词"), (TAKE_POLITICS_RE, "政府 / 官员 / 政策立场"), (TAKE_ADVICE_RE, "投资建议")):
        m = pat.search(t)
        if m:
            return f"出现了{what}「{m.group(0)}」"
    nums = bad_numbers(t, source)
    if nums:
        return "数字不在原始材料里：" + "、".join(nums)
    return ""


def clean_takes(raw, source):
    """模型给的观点候选 → (合格的, 警告)。不合格的去掉；整份稿子要不要因此打回由 validate(strict_takes) 决定。"""
    out, warns = [], []
    for x in raw if isinstance(raw, list) else []:
        t = _s(x if isinstance(x, str) else (x or {}).get("text") if isinstance(x, dict) else "")
        if not t or t in out:
            continue
        why = take_problem(t, source)
        if why:
            warns.append(f"观点候选去掉一个（{why}）：{t}")
        else:
            out.append(t)
    if len(out) < 2:
        warns.append(f"观点候选只剩 {len(out)} 个合格，作者可以在表里自己写")
    return out[:TAKES_MAX], warns


def with_take(script, take):
    """在旁白最后加一句观点（观点卡）。不改原稿。"""
    if not take:
        return script
    return dict(script, lines=list(script["lines"]) + [{"text": take, "visual": "take"}])


def validate(obj, source, assets, title="", strict_takes=False):
    """→ (script, warnings)。事实 / 规则问题抛 ShortError（会喂回模型重写）；格式小问题就地修、记警告。"""
    if not isinstance(obj, dict):
        raise ShortError("输出不是 JSON 对象")
    warns, errs = [], []
    raw = [x for x in obj.get("lines") or [] if isinstance(x, dict) and _s(x.get("text"))]
    if not LINES_MIN <= len(raw) <= LINES_MAX:
        raise ShortError(f"lines 要 {LINES_MIN}～{LINES_MAX} 句，现在 {len(raw)} 句")
    hook = obj.get("hook") if isinstance(obj.get("hook"), dict) else {}
    hook = {"big": _s(hook.get("big")), "number": _s(hook.get("number"))}
    if not hook["big"]:
        raise ShortError("缺 hook.big（钩子卡大字）")
    if SL.label_width(hook["big"]) > HOOK_BIG_MAX + 2:
        errs.append(f"hook.big 超过 {HOOK_BIG_MAX} 字：{hook['big']}")
    ids = {a["id"] for a in assets}
    used, lines, n_number, n_quote = {}, [], 0, 0
    for i, x in enumerate(raw):
        text = _s(x.get("text"))
        vis = _s(x.get("visual"))
        ln = {"text": text, "visual": vis}
        if SL.narration_len(text) > LINE_MAX:
            errs.append(f"第 {i + 1} 句太长（{SL.narration_len(text)} 字，上限 {LINE_MAX}）：{text}")
        if i == 0:
            if vis != "hook":
                warns.append("第一句的画面不是 hook，已改成钩子卡")
            ln["visual"] = "hook"
        elif vis == "hook":
            ln["visual"] = ""
        elif vis == "number":
            num, label = _s(x.get("number")), _s(x.get("label"))
            if n_number >= 2 or not num or not re.search(r"\d", num) or len(num) > NUMBER_MAX or bad_numbers(num, source) \
                    or not label or re.search(r"\d", label):
                warns.append(f"第 {i + 1} 句的数字卡不合格（{num!r} / {label!r}），改用素材画面")
                ln["visual"] = ""
            else:
                ln.update(number=num, label=SL.clip_label(label, LABEL_MAX))
                n_number += 1
        elif vis == "quote":
            q = _s(x.get("quote"))
            if n_quote >= 1 or not q:
                ln["visual"] = ""
            else:
                ln["quote"] = q[:QUOTE_MAX + 6]
                n_quote += 1
        elif vis in ids:
            used[vis] = used.get(vis, 0) + 1
            if used[vis] > 2:
                ln["visual"] = ""
        else:
            if vis:
                warns.append(f"第 {i + 1} 句的画面 {vis!r} 不在素材清单里，自动换一个")
            ln["visual"] = ""
        lines.append(ln)
    titles = obj.get("titles") if isinstance(obj.get("titles"), dict) else {}
    titles = {k: _s(titles.get(k)) for k in ("xhs", "douyin", "channels")}
    cover = obj.get("cover") if isinstance(obj.get("cover"), dict) else {}
    cover = {"big": _s(cover.get("big")), "sub": _s(cover.get("sub")), "number": _s(cover.get("number"))}
    body = _s(obj.get("body"))
    tags = [re.sub(r"[\s#]+", "", _s(t)) for t in obj.get("tags") or [] if isinstance(t, str)]
    tags = [t for t in tags if 2 <= len(t) <= 10][:5]

    for k, lim in (("xhs", XHS_TITLE_MAX), ("douyin", DOUYIN_TITLE_MAX), ("channels", CH_MAX)):
        if len(titles[k]) > lim:
            errs.append(f"{k} 标题 {len(titles[k])} 字，上限 {lim} 字：{titles[k]}")
    spoken = "".join(ln["text"] for ln in lines)
    total = SL.narration_len(spoken)
    if not TOTAL_MIN <= total <= TOTAL_MAX:
        errs.append(f"整条旁白 {total} 字，要在 {TOTAL_MIN}～{TOTAL_MAX} 之间（目标 120～220）")
    every = [spoken, hook["big"], hook["number"], cover["big"], cover["sub"], cover["number"], body] + list(titles.values()) \
        + [ln.get("label", "") + ln.get("quote", "") for ln in lines]
    blob = "\n".join(every)
    nums = sorted(set(bad_numbers(blob, source)))
    if nums:
        errs.append("这些数字在原始材料里找不到（必须出自材料；只能做数值完全相等的单位换算，不能四舍五入或取约数）：" + "、".join(nums))
    alien = sorted({w for w in re.findall(r"[A-Za-z]+", blob) if w.lower() not in LATIN_OK
                    and w.lower() not in source.lower()})
    if alien:
        errs.append("这些英文名在原始材料里找不到（不要自己补产品名 / 版本名）：" + "、".join(alien))
    for pat, what in ((BANNED_RE, "判断 / 情绪词"), (ACCOUNT_RE, "账号名 / 栏目名"), (VV._LINK_RE, "链接 / 域名 / 微信")):
        hit = sorted(set(m.group(0) for m in pat.finditer(blob)))
        if hit:
            errs.append(f"出现了{what}：" + "、".join(hit))
    sp = subject_problem(lines[0]["text"], title)
    if sp:
        errs.append(sp)
    hp = hook_problem(lines[0]["text"], hook["big"])
    if hp:
        errs.append(hp)
    if errs:
        raise ShortError("；".join(errs))
    for key in ("number",):
        for d, name in ((hook, "hook.number"), (cover, "cover.number")):
            if d[key] and (len(d[key]) > NUMBER_MAX or not re.search(r"\d", d[key])):
                warns.append(f"{name} {d[key]!r} 不像一个短数字，去掉")
                d[key] = ""
    if SL.label_width(cover["big"]) > COVER_BIG_MAX:
        warns.append(f"封面大字超过 {COVER_BIG_MAX} 字，已截短")
        cover["big"] = SL.clip_label(cover["big"], COVER_BIG_MAX)
    if not cover["big"]:
        cover["big"] = SL.clip_label(hook["big"], COVER_BIG_MAX)
    if SL.label_width(cover["sub"]) > COVER_SUB_MAX:
        warns.append(f"封面小字超过 {COVER_SUB_MAX} 字，已截短")
        cover["sub"] = SL.clip_label(cover["sub"], COVER_SUB_MAX)
    for k, lim in (("xhs", XHS_TITLE_MAX), ("douyin", DOUYIN_TITLE_MAX), ("channels", CH_MAX)):
        if not titles[k]:
            titles[k] = VV.cut_title(hook["big"], lim)
            warns.append(f"缺 {k} 标题，先用钩子大字")
    if len(titles["channels"]) < CH_MIN:
        warns.append(f"视频号短标题不足 {CH_MIN} 字，发布时补一下")
    if len(body) > BODY_MAX:
        body = "".join(VV._sentences(body)[:3])[:BODY_MAX]
    assign_visuals(lines, assets)
    takes, tw = clean_takes(obj.get("takes"), source)
    if strict_takes and len(takes) < 2:                 # 第一次生成：观点候选不够两个像样的，带着原因重写一次（最后一次就不拦了）
        raise ShortError("观点候选不合格：" + "；".join(w for w in tw if "去掉" in w)[:600])
    return {"hook": hook, "lines": lines, "titles": titles, "cover": cover,
            "body": body, "tags": tags, "takes": takes}, warns + tw


def assign_visuals(lines, assets):
    """没指定画面的句子按顺序补：先用还没用过的素材（划亮片段 → 截图 → 配图），用完了轮流复用；一个素材都没有就用纯文字底。
    相邻两句尽量不用同一个。"""
    order = sorted(assets, key=lambda a: ("fx", "page", "media").index(a["kind"]))
    count = {a["id"]: 0 for a in order}
    for ln in lines:
        if ln["visual"] in count:
            count[ln["visual"]] += 1
    prev = None
    for ln in lines:
        if not ln["visual"]:
            cands = sorted((a for a in order if a["id"] != prev), key=lambda a: count[a["id"]]) or order
            if cands:
                ln["visual"] = cands[0]["id"]
                count[ln["visual"]] += 1
            else:
                ln["visual"] = "plain"
        prev = ln["visual"]


def reassign_stale(lines, assets):
    """复用的稿子里指向已经不用的素材（page:/fx:/media: 不在这次的素材表里，比如后来排除了的 YouTube 截图）→ 清空重新分配。"""
    ids = {a["id"] for a in assets}
    stale = False
    for ln in lines:
        if re.match(r"(page|fx|media):", ln.get("visual") or "") and ln["visual"] not in ids:
            ln["visual"] = ""
            stale = True
    if stale:
        assign_visuals(lines, assets)


def call_llm(prompt, label="short"):
    return SL.call_llm(prompt, label=label)


def generate(source, assets, llm=None, retries=1, title="", note=""):
    llm = llm or call_llm
    feedback = ""
    for attempt in range(retries + 1):
        raw = llm(build_prompt(source, assets, feedback, note), label="short" if not attempt else f"short-retry{attempt}")
        try:
            return validate(extract_json(raw), source, assets, title=title, strict_takes=attempt < retries)
        except (ShortError, ValueError, json.JSONDecodeError) as e:
            feedback = str(e)
            print(f"  短稿打回（第 {attempt + 1} 次）：{feedback}", file=sys.stderr)
    raise ShortError(f"短稿 {retries + 1} 次都不合格：{feedback}")


# ─────────────────────────────────────────────────────────
# 发布文案（三个平台各一份；小红书 AI晨读 人设，抖音 / 视频号 NeuronX）
# ─────────────────────────────────────────────────────────
def posts(script, take=None):
    """take：作者选好的观点，写在正文后面（三个平台都写）。"""
    body, tags = script["body"], script["tags"]
    if take:
        body = f"{body}\n\n我的看法：{take}"
    t = script["titles"]
    xhs_tags = list(dict.fromkeys(tags + BX.BASE_TAGS))[:BX.MAX_TAGS]
    short_tags = list(dict.fromkeys(tags + ["AI", "人工智能"]))[:5]
    ask = BX.engage_line(f"{t['xhs']} {body}")                    # 文案里的互动提问（旁白里不提问）
    dy_ask = douyin_ask(t["douyin"] + " " + body)                 # 抖音专用：站队式提问
    return {
        "xhs": {"title": t["xhs"], "body": f"{body}\n\n{ask}\n\n{BX.OUTRO_LINE_ZH}", "tags": xhs_tags},
        "douyin": {"title": t["douyin"], "body": f"{body}\n\n{dy_ask}\n\n{DOUYIN_OUTRO}", "tags": short_tags},
        "channels": {"title": t["channels"], "body": f"{body}\n\n{ask}\n\n{NEURONX_OUTRO}", "tags": short_tags},
    }


# ─────────────────────────────────────────────────────────
# 配音
# ─────────────────────────────────────────────────────────
def tts_provider(want=None, log=print):
    import tts
    p = (want or os.environ.get("SHORT_TTS_PROVIDER") or os.environ.get("TTS_PROVIDER") or "doubao2").lower()
    if p == "doubao2" and not tts._v3_credentials():
        log("⚠️ 没有豆包语音合成 2.0 的密钥（VOLC_TTS2_* 等）：用 macOS 声音出样片，CI 里会是刘飞 2.0")
        return "macos"
    return p


def voice_with_fallback(lines, work, provider, synth=None, runner=subprocess.run, log=print):
    """voice_lines + 备用引擎：首选引擎（豆包 2.0）整条配不下来——额度用完、服务出错——就整条换备用引擎重配，
    不让当天没有精修版（2026-11-23、24 两天就是 2.0 额度用完，横屏自己退回了播客模型，竖屏没有退路直接没出）。
    一条片子只用一个声音：换了就全部句子重配，不混着用。备用顺序：SHORT_TTS_FALLBACK（默认 doubao,openai），设成空串不要备用。
    返回 (每句的 (wav, 秒数), 实际用的引擎, 提醒或 "")。"""
    try:
        return voice_lines(lines, work, provider, synth=synth, runner=runner, log=log), provider, ""
    except Exception as e:
        first = f"{type(e).__name__}: {str(e)[:160]}"
        chain = [x.strip().lower() for x in os.environ.get("SHORT_TTS_FALLBACK", "doubao,openai").split(",") if x.strip()]
        for fb in [x for x in chain if x != provider]:
            log(f"⚠️ {provider} 配音失败（{first}）→ 整条改用备用引擎 {fb}")
            try:
                out = voice_lines(lines, work, fb, synth=synth, runner=runner, log=log, own_voice=True)
                return out, fb, f"配音引擎 {provider} 失败（{first}），这条用了备用引擎 {fb}，声音和平时不一样"
            except Exception as e2:
                log(f"⚠️ 备用引擎 {fb} 也失败（{type(e2).__name__}: {str(e2)[:120]}）")
        raise


def voice_lines(lines, work, provider, synth=None, runner=subprocess.run, log=print, own_voice=False):
    """逐句合成 → 去首尾静音、提速 → wav；按 (文字, 引擎, 声音, 语速) 缓存。返回每句的 (wav 路径, 秒数)。
    own_voice：用这个引擎自己的默认声音，不看 TTS_VOICE（那是首选引擎的声音编号，备用引擎不认）。"""
    import tts
    synth = synth or tts.synthesize
    voice = (None if own_voice else os.environ.get("TTS_VOICE")) or tts._DEFAULT_VOICE.get(provider)
    os.makedirs(work, exist_ok=True)
    out = []
    for text in lines:
        say = SL.tts_text(text)
        key = hashlib.sha1(json.dumps([say, provider, voice, SPEED]).encode()).hexdigest()[:16]
        wav = os.path.join(work, f"{key}.wav")
        if not os.path.exists(wav):
            mp3 = os.path.join(work, f"{key}.mp3")
            synth(say, mp3, voice=voice, provider=provider)
            af = tts._TRIM_AF + (f",atempo={SPEED:.3f}" if abs(SPEED - 1) > 1e-3 else "")
            runner(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-i", mp3, "-af", af,
                    "-ar", "48000", "-ac", "1", wav], check=True, capture_output=True)
            os.remove(mp3)
        out.append((wav, V.probe(wav) or tts._estimate_duration(text) / SPEED))
    return out


def snap(t):
    """对齐到帧（1/FPS 秒）：各段画面单独渲染再拼接，段长不是整帧的话误差会一段段累积，后面的画面会比旁白晚。"""
    return round(round(t * FPS) / FPS, 4)


def timeline(script, durs):
    """每句的起止（秒，开口时刻对齐到帧）。第一句在 LEAD 秒开口（钩子卡先进场）。"""
    t, out = LEAD, []
    for d in durs:
        out.append((snap(t), round(d, 3)))
        t += d + GAP
    return out, snap(t - GAP + TAIL)


def mix_audio(wavs, spans, total, out_path, runner=subprocess.run):
    """把各句按时间轴摆好（adelay）混成一条，尾部补静音到 total。"""
    args = ["ffmpeg", "-hide_banner", "-loglevel", "error", "-y"]
    for w in wavs:
        args += ["-i", w]
    fl = "".join(f"[{i}]adelay={int(st * 1000)}:all=1[a{i}];" for i, (st, _) in enumerate(spans))
    fl += "".join(f"[a{i}]" for i in range(len(wavs))) + f"amix=inputs={len(wavs)}:normalize=0,{LOUDNORM},apad,atrim=0:{total:.3f}[out]"
    runner(args + ["-filter_complex", fl, "-map", "[out]", "-ar", "48000", "-ac", "2", out_path], check=True, capture_output=True)


# ─────────────────────────────────────────────────────────
# 字幕 / 大字（ASS）
# ─────────────────────────────────────────────────────────
HILITE_RE = re.compile(r"\d+(?:[.,]\d+)*\s*(?:%|％|倍|亿|万|美元|欧元|元|名|个|天|周|小时|分钟|秒)?|[A-Za-z][A-Za-z0-9.\-+]*(?:\s[A-Z0-9][A-Za-z0-9.\-+]*)*")


def hilite(text):
    """数字和英文名换成强调色（已转义过的文字）。"""
    return HILITE_RE.sub(lambda m: f"{{\\c{ACCENT}}}{m.group(0)}{{\\c{WHITE}}}", text)


def chunks(text, limit=15):
    """一句旁白切成几段字幕：在逗号 / 分号 / 冒号处断，每段不超过 limit 字左右。"""
    parts = [p for p in re.split(r"(?<=[，、；：,;:])", text) if p.strip()]
    out, cur = [], ""
    for p in parts:
        if cur and SL.narration_len(cur + p) > limit:
            out.append(cur)
            cur = p
        else:
            cur += p
    if cur:
        out.append(cur)
    return out


def ass_header(w=VW, h=VH):
    f = V.SUB_FONT
    st = lambda name, size, color, align, bold=1, outline=0, ml=SIDE, mr=SIDE, mv=0, border=1: (  # noqa: E731
        f"Style: {name},{f},{size},{color},&H00FFFFFF,&H00000000,&H64000000,{bold},0,0,0,100,100,0,0,{border},{outline},0,"
        f"{align},{ml},{mr},{mv},1\n")
    return (f"[Script Info]\nScriptType: v4.00+\nPlayResX: {w}\nPlayResY: {h}\nWrapStyle: 2\nScaledBorderAndShadow: yes\n\n"
            "[V4+ Styles]\nFormat: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, "
            "Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, "
            "Alignment, MarginL, MarginR, MarginV, Encoding\n"
            + st("Top", 34, "&H00AAAAAA", 7)
            + st("Title", 76, "&H00FFFFFF", 7)
            + st("Sub", 70, "&H00FFFFFF", 8, outline=4)
            + st("Badge", 30, "&H00BBBBBB", 9, bold=0)
            + st("Big", 100, "&H00FFFFFF", 5, outline=0)
            + st("Num", 220, ACCENT.rstrip("&"), 5)
            + st("Label", 60, "&H00DDDDDD", 5)
            + st("Quote", 76, "&H00FFFFFF", 4)
            + st("Mark", 200, ACCENT.rstrip("&"), 7)
            + st("Cta", 54, ACCENT.rstrip("&"), 5)
            + st("Foot", 40, "&H00AAAAAA", 5, bold=0)
            + "\n[Events]\nFormat: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text\n")


def _wrap(text, size, lines, width=VW - 2 * SIDE):
    return r"\N".join(V._esc_ass(x) for x in VV.wrap(text, width / (size * GLYPH), lines))


def build_ass(script, spans, total, title, brand, date, assets, fx_hook=False, fx_segs=()):
    """整条竖屏的 ASS。spans[i] 对应 lines[i]。fx_hook：钩子卡的字已经画在 Remotion 片段里，这里不再叠。
    fx_segs：这些画面段（segments() 里的下标）的数字卡 / 引语卡同样已经画在 Remotion 片段里，不再叠。"""
    ev = []
    t = lambda x: V._ass_time(x)  # noqa: E731

    def add(layer, st, en, style, text, pos=None):
        if en - st > 0.04 and text:
            p = f"{{\\pos({pos[0]},{pos[1]})}}" if pos else ""
            ev.append(f"Dialogue: {layer},{t(st)},{t(en)},{style},,0,0,0,,{p}{text}")

    lines = script["lines"]
    q_st = snap(spans[-1][0] + spans[-1][1] + GAP)      # 最后一句念完，结尾卡进场
    add(0, 0, total, "Top", V._esc_ass(f"{BRANDS[brand]['top']}  {date}"), (SIDE, 190))
    add(0, 0, total, "Badge", AI_TAG, (VW - SIDE, 194))
    add(0, 0, q_st - GAP / 2, "Title", _wrap(title, 76, 2, VW - 2 * SIDE - 40), (SIDE, 250))
    host = {a["id"]: a.get("host") for a in assets}
    segs = segments(script, spans, total)
    for si, sg in enumerate(segs):
        st, en, ln = sg["start"], sg["end"], sg["line"]
        vis = sg["visual"]
        ms = int((en - st) * 1000)
        drift = rf"{{\t(0,{ms},\fscx106\fscy106)}}"   # 卡片停几秒不动容易被划走：整段慢慢放大 6%
        if vis == "hook" and fx_hook:
            pass
        elif vis in FX_CARD_KINDS and si in fx_segs:
            pass
        elif vis == "hook":
            h = script["hook"]
            # 这是整条片子的第 1 帧（可能被当封面，前 2 秒也最容易被划走）：第 1 帧数字和大字就都在，不从透明开始（2026-11-18 起）。
            # 数字略大、0.26 秒落回原大小，然后整段慢放大；大字直接在、跟着慢放大；旁白 LEAD 秒才开口
            pop = rf"{{\fscx108\fscy108\t(0,260,\fscx100\fscy100)\t(260,{max(ms, 400)},\fscx106\fscy106)}}"
            rise = drift
            if h["number"]:
                add(1, st, en, "Num", pop + V._esc_ass(h["number"]), (VW // 2, BOX_MID - 150))
                add(1, st, en, "Big", rise + r"{\fs88}" + _wrap(h["big"], 88, 2), (VW // 2, BOX_MID + 120))
            else:
                add(1, st, en, "Big", pop + r"{\fs110}" + _wrap(h["big"], 110, 3), (VW // 2, BOX_MID))
        elif vis == "number":
            pop = rf"{{\fscx70\fscy70\t(0,180,\fscx112\fscy112)\t(180,320,\fscx100\fscy100)\t(320,{max(ms, 400)},\fscx105\fscy105)}}"
            add(1, st, en, "Num", pop + V._esc_ass(ln["number"]), (VW // 2, BOX_MID - 70))
            add(1, st, en, "Label", r"{\fad(200,0)}" + _wrap(ln["label"], 60, 2), (VW // 2, BOX_MID + 130))
        elif vis == "quote":
            add(1, st, en, "Mark", "“", (SIDE - 10, BOX_Y + 10))
            add(1, st, en, "Quote", r"{\fad(200,0)}" + _wrap(ln["quote"], 76, 5, VW - 2 * SIDE - 40), (SIDE + 20, BOX_MID + 30))
        elif vis == "take":
            add(1, st, en, "Cta", r"{\fad(200,0)}我的看法", (VW // 2, BOX_Y + 90))
            add(1, st, en, "Quote", r"{\fad(200,0)}" + _wrap(ln["text"], 76, 5, VW - 2 * SIDE - 40), (SIDE + 20, BOX_MID + 40))
        elif vis == "end":
            add(1, st, en, "Big", r"{\fs86\fad(200,0)}" + _wrap(BRANDS[brand]["cta"], 86, 3), (VW // 2, BOX_MID - 60))
            add(1, st, en, "Foot", V._esc_ass(f"{BRANDS[brand]['foot']} · {date}"), (VW // 2, BOX_Y + BOX_H + 40))
        elif host.get(vis):
            add(1, st, en, "Badge", r"{\bord2}来源 · " + V._esc_ass(host[vis]), (VW - SIDE, BOX_Y + BOX_H - 44))
    for (st, d), ln in zip(spans, lines):
        if ln.get("visual") == "take":                # 观点卡上已经是整句大字，底下不再重复一遍字幕
            continue
        parts = chunks(ln["text"])
        n = sum(SL.narration_len(p) or 1 for p in parts)
        cur = st
        for p in parts:
            dd = d * (SL.narration_len(p) or 1) / n
            add(2, cur, cur + dd + (GAP if p is parts[-1] else 0), "Sub",
                r"\N".join(hilite(V._esc_ass(x).rstrip("，、；：")) for x in VV.wrap(p, SUB_W / (70 * GLYPH), 2)),
                (SUB_X, SUB_Y))
            cur += dd
    return ass_header() + "\n".join(ev) + "\n"


# ─────────────────────────────────────────────────────────
# 画面
# ─────────────────────────────────────────────────────────
def segments(script, spans, total):
    """画面段：每句一段（相邻同画面合并），最后加一段结尾卡，一直到 total。"""
    out = []
    for i, (ln, (st, d)) in enumerate(zip(script["lines"], spans)):
        en = spans[i + 1][0] if i + 1 < len(spans) else snap(spans[-1][0] + spans[-1][1] + GAP)
        if out and out[-1]["visual"] == ln["visual"] and ln["visual"] not in ("number", "quote", "hook", "take"):
            out[-1]["end"] = snap(en)
            continue
        out.append({"start": 0.0 if i == 0 else snap(st), "end": snap(en), "visual": ln["visual"], "line": ln})
    out.append({"start": snap(spans[-1][0] + spans[-1][1] + GAP), "end": snap(total), "visual": "end", "line": {}})
    return out


def page_crop(a, iw, ih):
    """截图里划亮那一段的 4:3 裁切框（x, y, w, h）；没有划亮句就取页面上部。"""
    r = a.get("rect")
    if r:
        w = min(iw, max(1200, int(r["width"] * 1.3)))
        h = min(ih, w * 3 // 4)
        w = h * 4 // 3
        cx, cy = r["x"] + r["width"] / 2, r["y"] + r["height"] / 2
        x = int(min(max(cx - w / 2, 0), iw - w))
        y = int(min(max(cy - h / 2, 0), ih - h))
    else:                                              # 正文栏一般在页面中间：取中间一半宽、从页面 6% 处往下（跳过导航栏），手机上才读得出
        w = min(iw, max(1200, iw // 2))
        h = min(ih, w * 3 // 4)
        w = h * 4 // 3
        x, y = (iw - w) // 2, min(int(ih * 0.06), ih - h)
    return x, y, w, h


def _dims(path):
    out = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=width,height",
                          "-of", "csv=p=0", path], capture_output=True, text=True, timeout=30).stdout.strip()
    w, h = out.split(",")[:2]
    return int(w), int(h)


def _bg_chain(src, dark):
    """[src] → 铺满 1080×1920 的模糊压暗底 [bg]。在 1/4 尺寸上模糊再放大（快）。"""
    return (f"[{src}]scale={VW // 4}:{VH // 4}:force_original_aspect_ratio=increase,crop={VW // 4}:{VH // 4},"
            f"gblur=sigma=14,eq=saturation=0.35,lutyuv=y=16+(val-16)*{dark},scale={VW}:{VH}:flags=bicubic,setsar=1[bg];")


def render_segment(sg, assets, shots_dir, bg_file, out, dims=_dims, runner=V.run_ffmpeg):
    """一段画面（无声、无字）→ out。卡片段只有模糊底；素材段 = 模糊底 + 画面框里的素材（截图 / 配图慢推，划亮片段原速播完定格）。"""
    d = max(sg["end"] - sg["start"], 0.2)
    frames = int(round(d * FPS))
    a = next((x for x in assets if x["id"] == sg["visual"]), None)
    enc = ["-c:v", "libx264", "-preset", V.PRESET, "-crf", CRF, "-r", str(FPS), "-pix_fmt", "yuv420p", "-an",
           "-t", f"{d:.3f}", out]
    if a is None:                                      # 卡片 / 结尾 / 没素材
        if bg_file:
            args = ["-loop", "1", "-t", f"{d:.3f}", "-i", bg_file,
                    "-filter_complex", _bg_chain("0", 0.22).rstrip(";").replace("[bg]", "[v]"), "-map", "[v]"]
        else:
            args = ["-f", "lavfi", "-t", f"{d:.3f}", "-i", f"color=c=0x101418:s={VW}x{VH}:r={FPS}", "-map", "0:v"]
        runner(args + enc, shots_dir)
        return
    path = os.path.join(shots_dir, a["file"])
    zoom = (f"zoompan=z='1+0.05*on/{max(frames, 1)}':x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':d={frames}:"
            f"s={BOX_W}x{BOX_H}:fps={FPS}")
    if a["kind"] == "fx":
        iw, ih = dims(path)
        cw = min(iw, ih * 4 // 3)
        box = (f"[0]crop={cw}:{ih}:{(iw - cw) // 2}:0,scale={BOX_W}:{BOX_H}:flags=lanczos,fps={FPS},"
               f"tpad=stop_mode=clone:stop_duration={d:.3f},trim=duration={d:.3f},setpts=PTS-STARTPTS,setsar=1[box];")
        inp = ["-i", path]
        pre = box + "[box]split[box1][bsrc];"
        fl = pre + _bg_chain("bsrc", 0.35) + f"[bg][box1]overlay=0:{BOX_Y}[v]"
    elif a["kind"] == "page":
        iw, ih = dims(path)
        x, y, w, h = page_crop(a, iw, ih)
        k = 2160 / w
        boxes = "".join(
            f",drawbox=x={int((ln['x'] - x) * k)}:y={int((ln['y'] - y) * k)}:w={int(ln['width'] * k)}:h={int(ln['height'] * k)}:"
            f"color=0xFFD54A@0.32:t=fill"
            for ln in a.get("lines") or [] if y <= ln["y"] <= y + h)
        fl = (f"[0]crop={w}:{h}:{x}:{y},scale=2160:1620:flags=lanczos{boxes},{zoom},setsar=1,split[box1][bsrc];"
              + _bg_chain("bsrc", 0.35) + f"[bg][box1]overlay=0:{BOX_Y}[v]")
        inp = ["-loop", "1", "-framerate", str(FPS), "-t", f"{d:.3f}", "-i", path]
    else:                                              # 配图：完整放进框里（不裁），框里空出来的地方用它自己的模糊版
        fl = ("[0]split[m1][m2];"
              "[m1]scale=2160:1620:force_original_aspect_ratio=increase,crop=2160:1620,gblur=sigma=30,lutyuv=y=16+(val-16)*0.5[mb];"
              "[m2]scale=2160:1620:force_original_aspect_ratio=decrease[mf];"
              f"[mb][mf]overlay=(W-w)/2:(H-h)/2,{zoom},setsar=1,split[box1][bsrc];"
              + _bg_chain("bsrc", 0.35) + f"[bg][box1]overlay=0:{BOX_Y}[v]")
        inp = ["-loop", "1", "-framerate", str(FPS), "-t", f"{d:.3f}", "-i", path]
    runner(inp + ["-filter_complex", fl, "-map", "[v]"] + enc, shots_dir)


def hook_fx_key(script, d, bg):
    with open(HOOK_SRC, "rb") as f:
        src = hashlib.sha1(f.read()).hexdigest()
    bgh = FX._sha1_file(bg) if bg and os.path.exists(bg) else ""
    return hashlib.sha1(json.dumps([script["hook"], round(d, 3), bgh, src, V.SUB_FONT]).encode()).hexdigest()[:12]


def render_hook_fx(script, d, bg, out, remotion=FX.run_remotion, ffmpeg=V.run_ffmpeg):
    """钩子卡这一段（模糊底 + 钩子大字，无声）用 Remotion 渲 → out。Remotion 出的是全色域，转成 tv 色域再拼（同 fx_clips）。"""
    import tempfile
    tmp = tempfile.mkdtemp(prefix="daily_ai_hook_")
    try:
        pub = os.path.join(tmp, "public")
        os.makedirs(pub)
        name = None
        if bg and os.path.exists(bg):
            name = "bg" + os.path.splitext(bg)[1]
            shutil.copyfile(bg, os.path.join(pub, name))
        props = os.path.join(tmp, "props.json")
        with open(props, "w", encoding="utf-8") as f:
            json.dump({"bg": name, "number": script["hook"]["number"], "big": script["hook"]["big"],
                       "durSec": round(d, 3), "font": f"{V.SUB_FONT}, sans-serif"}, f, ensure_ascii=False)
        raw = os.path.join(tmp, "raw.mp4")
        remotion(["render", "src/index.tsx", "HookCard", raw, f"--props={props}", f"--public-dir={pub}",
                  "--codec=h264", "--pixel-format=yuv420p", "--crf=16", "--muted"])
        ffmpeg(["-i", raw, "-vf", f"scale=out_range=tv,fps={FPS},format=yuv420p", "-color_range", "tv",
                "-c:v", "libx264", "-preset", V.PRESET, "-crf", CRF, "-r", str(FPS), "-pix_fmt", "yuv420p", "-an",
                "-t", f"{d:.3f}", out], tmp)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def card_fx_props(sg):
    """数字卡 / 引语卡这一段 → ShortCard 的 props。折行在这里算（和 build_ass 里 ASS 版用的是同一个 VV.wrap、同样的宽度），两版断行一致。"""
    ln = sg["line"]
    if sg["visual"] == "number":
        return {"kind": "number", "number": ln["number"], "labelLines": VV.wrap(ln["label"], (VW - 2 * SIDE) / (60 * GLYPH), 2)}
    return {"kind": "quote", "quoteLines": VV.wrap(ln["quote"], (VW - 2 * SIDE - 40) / (76 * GLYPH), 5)}


def card_fx_key(props, d, bg):
    h = hashlib.sha1()
    for p in (CARD_SRC, HOOK_SRC):                      # ShortCard 复用 HookCard 的模糊底和常量：两份源码都算进指纹
        with open(p, "rb") as f:
            h.update(f.read())
    bgh = FX._sha1_file(bg) if bg and os.path.exists(bg) else ""
    return hashlib.sha1(json.dumps([props, round(d, 3), bgh, h.hexdigest(), V.SUB_FONT], ensure_ascii=False, sort_keys=True).encode()).hexdigest()[:12]


class CardFx:
    """一条竖屏里的几张数字卡 / 引语卡共用一个 Remotion 包（底图都是同一张）：打一次包、每张卡 render 一次。
    Remotion 出的是全色域，转成 tv 色域再拼（同 fx_clips / render_hook_fx）。"""

    def __init__(self, bg, remotion=FX.run_remotion, ffmpeg=V.run_ffmpeg):
        import tempfile
        self.remotion, self.ffmpeg = remotion, ffmpeg
        self.tmp = tempfile.mkdtemp(prefix="daily_ai_cardfx_")
        self.pub, self.bundle = os.path.join(self.tmp, "public"), os.path.join(self.tmp, "bundle")
        os.makedirs(self.pub)
        self.bg_name = None
        if bg and os.path.exists(bg):
            self.bg_name = "bg" + os.path.splitext(bg)[1]
            shutil.copyfile(bg, os.path.join(self.pub, self.bg_name))
        self.bundled, self.n = False, 0

    def render(self, props, d, out):
        if not self.bundled:
            self.remotion(["bundle", "src/index.tsx", "--public-dir", self.pub, "--out-dir", self.bundle])
            self.bundled = True
        self.n += 1
        pf, raw = os.path.join(self.tmp, f"props_{self.n}.json"), os.path.join(self.tmp, f"raw_{self.n}.mp4")
        with open(pf, "w", encoding="utf-8") as f:
            json.dump(dict(props, bg=self.bg_name, durSec=round(d, 3), font=f"{V.SUB_FONT}, sans-serif"), f, ensure_ascii=False)
        self.remotion(["render", self.bundle, "ShortCard", raw, f"--props={pf}", "--codec=h264", "--pixel-format=yuv420p", "--crf=16", "--muted"])
        self.ffmpeg(["-i", raw, "-vf", f"scale=out_range=tv,fps={FPS},format=yuv420p", "-color_range", "tv",
                     "-c:v", "libx264", "-preset", V.PRESET, "-crf", CRF, "-r", str(FPS), "-pix_fmt", "yuv420p", "-an",
                     "-t", f"{d:.3f}", out], self.tmp)

    def cleanup(self):
        shutil.rmtree(self.tmp, ignore_errors=True)


def render_card_fx(props, d, bg, out, state):
    """一张数字卡 / 引语卡（模糊底 + 卡片文字，无声）用 Remotion 渲 → out。state：同一条竖屏里复用的 {"fx": CardFx}。"""
    if state.get("fx") is None:
        state["fx"] = CardFx(bg)
    part = out + ".part.mp4"                            # 先写临时名，成功才换上：半截文件不会被当成缓存
    try:
        state["fx"].render(props, d, part)
        os.replace(part, out)
    finally:
        if os.path.exists(part):
            os.remove(part)


def card_bg(assets, shots_dir):
    """卡片段的模糊底用哪张图：第一张配图 → 第一张截图；都没有就纯色。"""
    for kind in ("media", "page"):
        a = next((x for x in assets if x["kind"] == kind), None)
        if a:
            return os.path.join(shots_dir, a["file"])
    return None


def render_video(script, spans, total, assets, shots_dir, work, out_mp4, audio, title, brand, date, runner=V.run_ffmpeg,
                 dims=_dims, fx_hook=None, log=print, fx_cards=None):
    """各段画面 → 拼接 → 烧 ASS + 配音。段落画面两个品牌共用（缓存在 work/seg_*.mp4），只有 ASS 不同。
    fx_hook / fx_cards：钩子卡、数字卡 / 引语卡走不走 Remotion（None = 按环境变量）；哪一段渲不出来，那一段回到 ffmpeg 底 + ASS 字。"""
    os.makedirs(work, exist_ok=True)
    bg = card_bg(assets, shots_dir)
    segs = segments(script, spans, total)
    names = []
    fx_hook = FX_HOOK if fx_hook is None else fx_hook
    fx_cards = FX_CARDS if fx_cards is None else fx_cards
    hook_done = False
    card_state, cards_done = {}, set()
    for i, sg in enumerate(segs):
        if sg["visual"] in FX_CARD_KINDS and fx_cards and FX.fx_available():
            d = max(sg["end"] - sg["start"], 0.2)
            try:
                props = card_fx_props(sg)
                name = os.path.join(work, f"seg_{i:02d}_cardfx_{card_fx_key(props, d, bg)}.mp4")
                if not os.path.exists(name):
                    render_card_fx(props, d, bg, name, card_state)
                names.append(name)
                cards_done.add(i)
                continue
            except Exception as e:  # noqa: BLE001
                log(f"  ⚠️ {'数字卡' if sg['visual'] == 'number' else '引语卡'} Remotion 没渲出来，回到 ASS 版：{str(e)[:160]}")
        if sg["visual"] == "hook" and fx_hook and FX.fx_available():
            d = max(sg["end"] - sg["start"], 0.2)
            try:
                name = os.path.join(work, f"seg_{i:02d}_hookfx_{hook_fx_key(script, d, bg)}.mp4")
                if not os.path.exists(name):
                    render_hook_fx(script, d, bg, name)
                names.append(name)
                hook_done = True
                continue
            except Exception as e:  # noqa: BLE001
                log(f"  ⚠️ 钩子卡 Remotion 没渲出来，回到 ASS 版：{str(e)[:160]}")
        key = hashlib.sha1(json.dumps([sg["visual"], round(sg["end"] - sg["start"], 3), bg, "v5"]).encode()).hexdigest()[:12]
        name = os.path.join(work, f"seg_{i:02d}_{key}.mp4")
        if not os.path.exists(name):
            render_segment(sg, assets, shots_dir, bg, name, dims=dims, runner=runner)
        names.append(name)
    lst = os.path.join(work, "concat.txt")
    with open(lst, "w", encoding="utf-8") as f:
        f.write("".join(f"file '{n}'\n" for n in names))
    ass = os.path.join(work, f"{brand}.ass")
    with open(ass, "w", encoding="utf-8") as f:
        f.write(build_ass(script, spans, total, title, brand, date, assets, fx_hook=hook_done, fx_segs=cards_done))
    if card_state.get("fx") is not None:
        card_state["fx"].cleanup()
    fade = f"fade=t=out:st={max(total - 0.4, 0):.3f}:d=0.4"
    runner(["-f", "concat", "-safe", "0", "-i", lst, "-i", audio,
            "-filter_complex", f"[0:v]ass={os.path.basename(ass)},{fade},format=yuv420p[v]",
            "-map", "[v]", "-map", "1:a", "-c:v", "libx264", "-preset", V.PRESET, "-crf", CRF, "-r", str(FPS),
            "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "160k", "-ar", "48000", "-t", f"{total:.3f}",
            "-movflags", "+faststart", out_mp4], work)


def render_cover(script, assets, shots_dir, work, out_png, brand, date, runner=V.run_ffmpeg):
    """3:4 封面：模糊压暗的配图做底 + 品牌小字 + 大数字 + 大字 + 小字。"""
    c = script["cover"]
    bg = card_bg(assets, shots_dir)
    ev = []

    def add(style, text, x, y, extra=""):
        if text:
            ev.append(f"Dialogue: 1,0:00:00.00,0:00:05.00,{style},,0,0,0,,{{\\pos({x},{y}){extra}}}{text}")

    add("Top", V._esc_ass(f"{BRANDS[brand]['top']}  {date}"), SIDE, 90)
    y = 560
    if c["number"]:
        add("Num", V._esc_ass(c["number"]), CW // 2, 470, r"\fs260")
        y = 820
    add("Big", _wrap(c["big"], 120, 2, CW - 2 * SIDE), CW // 2, y, r"\fs120")
    add("Label", _wrap(c["sub"], 56, 2, CW - 2 * SIDE), CW // 2, y + 240, r"\fs56")
    add("Cta", V._esc_ass(BRANDS[brand]["cta"]), CW // 2, CH - 120, r"\fs44")
    ass = os.path.join(work, f"cover_{brand}.ass")
    with open(ass, "w", encoding="utf-8") as f:
        f.write(ass_header(CW, CH) + "\n".join(ev) + "\n")
    if bg:
        inp = ["-i", bg]
        fl = (f"[0]scale={CW // 4}:{CH // 4}:force_original_aspect_ratio=increase,crop={CW // 4}:{CH // 4},gblur=sigma=10,"
              f"eq=saturation=0.35,lutyuv=y=16+(val-16)*0.25,scale={CW}:{CH}:flags=bicubic,ass={os.path.basename(ass)}[v]")
    else:
        inp = ["-f", "lavfi", "-i", f"color=c=0x101418:s={CW}x{CH}"]
        fl = f"[0]ass={os.path.basename(ass)}[v]"
    runner(inp + ["-filter_complex", fl, "-map", "[v]", "-frames:v", "1", out_png], work)


# ─────────────────────────────────────────────────────────
# 总流程
# ─────────────────────────────────────────────────────────
def load_digest(sl, shotlist_path):
    d = sl.get("date", "")
    for p in (os.path.join(os.path.dirname(os.path.abspath(shotlist_path)), f"digest_{d}.json"),
              os.path.join(SL.DATA, f"digest_{d}.json")):
        if os.path.exists(p):
            with open(p, encoding="utf-8") as f:
                return json.load(f)
    return {"date": d}


def takes_only():
    """SHORT_TAKES_ONLY：只重新生成观点候选，旁白 / 标题 / 文案都用记下的稿子（short-redo.yml「重出什么」选「只重新生成观点」）。"""
    return (os.environ.get("SHORT_TAKES_ONLY") or "").strip() in ("1", "只重新生成观点")


def gather_material(st, fetch=None, log=print):
    """写稿 / 写观点用的额外材料：各家出处的正文（SHORT_FETCH_SOURCES=0 不抓）+ 作者补充的材料（SHORT_EXTRA）。"""
    extra = "" if os.environ.get("SHORT_FETCH_SOURCES") == "0" else other_sources(st, fetch=fetch, log=log)
    if extra:
        log(f"  多源整合：{extra.count('【出处 · ')} 家出处读到了正文")
    mine = author_material(os.environ.get("SHORT_EXTRA") or "", fetch=fetch, log=log)
    if mine:
        log(f"  作者补充的材料：{mine.count('【作者补充')} 段")
    return "\n".join(x for x in (extra, mine) if x)


def takes_prompt(source, script, feedback="", note=""):
    """只写观点候选的提示词：build-short.md 里「观点候选」那一节 + 原始材料 + 已经定稿的旁白。"""
    with open(PROMPT, encoding="utf-8") as f:
        rules = f.read()
    sec = rules[rules.index("## 观点候选"):]
    sec = sec[:sec.index("\n## ", 4)] if "\n## " in sec[4:] else sec
    spoken = "\n".join(f"- {ln['text']}" for ln in script.get("lines") or [])
    nt = f"\n\n<作者的编辑要求>\n{note}\n</作者的编辑要求>" if note else ""
    fb = f"\n\n<上次被打回的原因>\n{feedback}\n</上次被打回的原因>" if feedback else ""
    return (f"{GUARD}你是一个中文 AI 科技短视频的编导。下面这条视频的旁白已经定稿，只需要为它起草观点候选。\n\n{sec}\n"
            f"只输出 JSON：{{\"takes\": [\"……\", \"……\", \"……\"]}}，不要输出任何别的文字。\n\n"
            f"<原始材料>\n{source}\n</原始材料>\n\n<已定稿的旁白>\n{spoken}\n</已定稿的旁白>{nt}{fb}")


def generate_takes(source, script, llm=None, retries=1, note=""):
    """只重新生成观点候选 → (候选, 警告)。合格的不到 2 个就带着原因重写一次；最后一次有几个用几个（作者也可以自己写）。"""
    llm = llm or call_llm
    feedback, takes, warns = "", [], []
    for attempt in range(retries + 1):
        raw = llm(takes_prompt(source, script, feedback, note), label="short-takes" if not attempt else f"short-takes-retry{attempt}")
        try:
            obj = extract_json(raw)
        except (ValueError, json.JSONDecodeError) as e:
            feedback = f"输出不是 JSON：{e}"
            continue
        takes, warns = clean_takes((obj or {}).get("takes") if isinstance(obj, dict) else None, source)
        if len(takes) >= 2:
            break
        feedback = "观点候选不合格：" + "；".join(w for w in warns if "去掉" in w)[:600]
        print(f"  观点候选打回（第 {attempt + 1} 次）：{feedback}", file=sys.stderr)
    return takes, warns


def build(sl, digest, shots_dir, out_dir, sid=None, reuse=False, brands=("xhs", "neuronx"), provider=None,
          llm=None, synth=None, log=print, prior=None, take=None, fetch=None):
    """出精修版。返回 short.json 的内容（含输出文件路径）。
    prior：分镜表里记下的上一次（video.short）——同一件事、原始材料没变就复用那份稿子（CI 重跑不再调模型、稿子也不变）。
    take：作者选好的观点——一定复用 prior 的稿子（不重写），旁白最后加这一句重渲。
    fetch：抓出处正文的函数（测试替换）；SHORT_FETCH_SOURCES=0 不抓。"""
    sid = sid or pick_story(sl)
    st = next((s for s in sl.get("stories") or [] if s.get("id") == sid), None)
    if not st:
        raise ShortError(f"分镜表里没有 {sid}")
    os.makedirs(out_dir, exist_ok=True)
    meta_path = os.path.join(out_dir, "short.json")
    base = source_text(sl, digest, sid)
    assets = asset_list(sl, shots_dir, sid)
    src_hash = hashlib.sha1(base.encode()).hexdigest()[:12]   # 只算日报 / 分镜里的材料：网页正文每次抓都可能有出入，不能让重跑换稿子
    old = {}
    if os.path.exists(meta_path):
        with open(meta_path, encoding="utf-8") as f:
            old = json.load(f)
    prior = prior or {}
    if take:
        if prior.get("story") != sid or not prior.get("script"):
            raise ShortError("加观点要用记下的稿子（分镜表里的 video.short / short_extra），但没找到这件事的稿子")
        script, warns = prior["script"], prior.get("warnings", [])
        log(f"加观点重渲（{sid}）：{take}")
    elif takes_only():
        if prior.get("story") != sid or not prior.get("script"):
            raise ShortError("只重新生成观点要用记下的稿子（分镜表里的 video.short / short_extra），但没找到这件事的稿子")
        log(f"只重新生成观点（{sid}）：旁白、标题、文案都用记下的稿子")
        src = source_text(sl, digest, sid, gather_material(st, fetch, log))
        new, tw = generate_takes(src, prior["script"], llm=llm, note=SL.plain(os.environ.get("SHORT_NOTE") or ""))
        script, warns = dict(prior["script"], takes=new), list(prior.get("warnings") or []) + tw
    elif os.environ.get("SHORT_REWRITE") in ("1", "重写"):
        log(f"重写短稿（SHORT_REWRITE=1，不复用记下的稿子）：{sid} {st.get('title')}")
        script, warns = None, []
    elif reuse and old.get("story") == sid and old.get("script"):
        script, warns = old["script"], old.get("warnings", [])
        log(f"复用短稿（{sid}）")
    elif prior.get("story") == sid and prior.get("source_hash") == src_hash and prior.get("script"):
        script, warns = prior["script"], prior.get("warnings", [])
        log(f"复用分镜表里记下的短稿（{sid}，原始材料没变）")
    else:
        script, warns = None, []
    if script is None:
        log(f"写短稿：{sid} {st.get('title')}")
        extra = gather_material(st, fetch, log)
        note = SL.plain(os.environ.get("SHORT_NOTE") or "")
        if note:
            log(f"  作者的编辑要求：{note}")
        script, warns = generate(source_text(sl, digest, sid, extra), assets, llm=llm, title=st.get("title") or "", note=note)
    reassign_stale(script["lines"], assets)
    rs = with_take(script, take)                      # 要渲的稿子：有观点就多一句
    provider = tts_provider(provider, log=log)
    texts = [ln["text"] for ln in rs["lines"]]
    voiced, provider, voice_warn = voice_with_fallback(texts, os.path.join(out_dir, "tts"), provider, synth=synth, log=log)
    if voice_warn:
        warns = list(warns) + [voice_warn]
    spans, total = timeline(rs, [d for _, d in voiced])
    audio = os.path.join(out_dir, "narration_short.wav")
    mix_audio([w for w, _ in voiced], spans, total, audio)
    date = (sl.get("date") or "").replace("-", ".")[5:]
    slug = sl.get("date", "") + (f"_{sl['edition']}" if sl.get("edition") else "")
    title = st.get("title") or script["hook"]["big"]
    files = {}
    for b in brands:
        mp4 = os.path.join(out_dir, f"{slug}_{sid}_short_{b}.mp4")
        png = os.path.join(out_dir, f"{slug}_{sid}_cover_{b}.png")
        render_video(rs, spans, total, assets, shots_dir, os.path.join(out_dir, "work"), mp4, audio, title, b, date)
        render_cover(script, assets, shots_dir, os.path.join(out_dir, "work"), png, b, date)
        files[b] = {"video": os.path.relpath(mp4, out_dir), "cover": os.path.relpath(png, out_dir)}
        log(f"精修版 ✓ {b}: {os.path.relpath(mp4, ROOT) if mp4.startswith(ROOT) else mp4} · {V.probe(mp4)}s")
    first_mp4 = os.path.join(out_dir, files[brands[0]]["video"]) if brands else ""
    visual = visual_qc_short(first_mp4, log=log) if VISUAL_QC and first_mp4 and os.path.exists(first_mp4) and shutil.which("ffmpeg") else None
    meta = {"date": sl.get("date"), "story": sid, "title": title, "source_hash": src_hash, "script": script,
            "warnings": warns, "posts": posts(script, take), "take": take or "", "duration_sec": total, "tts_provider": provider,
            "spans": spans, "files": files, **({"visual_qc": visual} if visual else {}),
            "generated_at": datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds")}
    with open(meta_path, "w", encoding="utf-8") as f:
        json.dump(meta, f, ensure_ascii=False, indent=2)
    for w in warns:
        log(f"  ⚠️ {w}")
    # 正式版的文件和 short.json 都已落盘，下面这一步再慢、再出错也丢不了正式版
    # 积木版（试验线，对比用）：同一条稿子和配音，画面全部由代码画。出不来只记日志，正式版不受影响。
    # 有总时限（short_blocks.PLAN_TIMEOUT + RENDER_TIMEOUT）：工作流里这一步限时 20 分钟，不能让它把正式版拖到超时。
    blocks_mp4 = ""
    try:
        import short_blocks as SB
        if SB.ENABLED and FX.fx_available() and brands:
            out_b = os.path.join(out_dir, f"{slug}_{sid}_short_blocks.mp4")
            planner = llm or (call_llm if os.environ.get("OPENAI_API_KEY") else None)
            SB.make(rs, segments(rs, spans, total), spans, total, assets, shots_dir, os.path.join(out_dir, "work"), out_b, audio, title,
                    BRAND_ZH, date, source=source_text(sl, digest, sid), llm=planner, outro=DOUYIN_OUTRO, log=log)
            blocks_mp4 = os.path.relpath(out_b, out_dir)
            log(f"积木版 ✓ {blocks_mp4} · {V.probe(out_b)}s")
    except Exception as e:  # noqa: BLE001
        log(f"  ⚠️ 积木版没出成（不影响正式版）：{type(e).__name__}: {str(e)[:300]}")
    if blocks_mp4:
        meta["blocks_video"] = blocks_mp4
        with open(meta_path, "w", encoding="utf-8") as f:
            json.dump(meta, f, ensure_ascii=False, indent=2)
    return meta


def visual_qc_short(mp4, log=print, qc=None):
    """看一遍竖屏成片的画面（scripts/visual_qc.py）：黑屏、闪帧、连续 3 秒完全不动，并出逐秒截图检查表 qc/sheet_NN.jpg。
    只记录、不拦：结果写进 short.json 的 visual_qc 和日志（两个品牌的画面只差品牌字，看第一条就够）。
    检查不了（没有 ffmpeg / 解码失败）就记一句说明，不影响出片。SHORT_VISUAL_QC=0 关掉。qc：测试替身。"""
    out = {"video": os.path.basename(mp4), "hard": [], "notes": [], "sheets": 0}
    try:
        if qc is None:
            import visual_qc as qc
        hard, soft = qc.findings(qc.analyze(mp4, freeze_sec=VISUAL_FREEZE_SEC, with_content=False))
        out["hard"], out["notes"] = hard[:8], soft[:8]
        qc_dir = os.path.join(os.path.dirname(os.path.abspath(mp4)), "qc")
        os.makedirs(qc_dir, exist_ok=True)
        out["sheets"] = len(qc.make_sheets(mp4, qc_dir))
    except Exception as e:  # noqa: BLE001
        out["notes"].append(f"画面质检没跑完（{type(e).__name__}: {str(e)[-120:].strip()}）")
    for x in out["hard"]:
        log(f"  ⚠️ 画面：{x}")
    for x in out["notes"]:
        log(f"  👁 画面（只记录）：{x}")
    if out["sheets"]:
        log(f"  🖼 逐秒截图检查表 {out['sheets']} 张 → {os.path.join(os.path.dirname(mp4), 'qc')}")
    return out


RECORD_KEYS = ("story", "title", "source_hash", "script", "warnings", "posts", "take", "duration_sec", "tts_provider", "generated_at")


def resolve_take(prior, arg):
    """--take 的值 → 观点原文。数字 = 记下的第几个候选；其它 = 作者自己写的。不合格抛 ShortError。"""
    arg = (arg or "").strip()
    if not arg:
        raise ShortError("--take 是空的")
    if re.fullmatch(r"\d", arg):
        takes = ((prior or {}).get("script") or {}).get("takes") or []
        n = int(arg)
        if not 1 <= n <= len(takes):
            raise ShortError(f"没有第 {n} 个观点候选（这条只有 {len(takes)} 个），请自己写一句")
        return takes[n - 1]
    text = SL.plain(arg)
    why = take_problem(text, "", custom=True)
    if why:
        raise ShortError(f"自己写的观点不合格：{why}")
    return text
EXTRA_DIR, EXTRA_KEY = "short_extra", "short_extra"   # 第 2 条（两个品牌都出，2026-11-11 起）：素材包 short_extra/、分镜表 video.short_extra


def polished(sl, shots_dir, sid):
    """这件事有没有已经出好的精修版 NeuronX 竖屏（short/ 或 short_extra/）：{"video": 路径, "title": 精修版的抖音标题} 或 None。
    YouTube Shorts / B站竖屏用它（2026-11-05 起）：精修版首帧就是钩子卡、短稿 30～45 秒，比从整期横屏里切的那条抓人。"""
    for sub_dir in ("short", EXTRA_DIR):
        d = os.path.join(shots_dir, sub_dir)
        try:
            with open(os.path.join(d, "short.json"), encoding="utf-8") as f:
                meta = json.load(f)
        except (OSError, ValueError):
            continue
        if meta.get("story") != sid or meta.get("date") != sl.get("date"):
            continue
        mp4 = os.path.join(d, ((meta.get("files") or {}).get("neuronx") or {}).get("video") or "-")
        if os.path.isfile(mp4):
            return {"video": mp4, "title": (((meta.get("posts") or {}).get("douyin") or {}).get("title") or "").strip()}
    return None


def record(sl, meta, key="short"):
    """写进分镜表的 video.short（第 2 条写 video.short_extra；随 Shorts 记录一起提交回仓库）：稿子、三个平台的文案、警告。视频文件不进仓库。"""
    sl.setdefault("video", {})[key] = {k: meta.get(k) for k in RECORD_KEYS}
    return sl


def _gh_output(**kv):
    gh = os.environ.get("GITHUB_OUTPUT")
    if gh:
        with open(gh, "a", encoding="utf-8") as f:
            for k, v in kv.items():
                f.write(f"{k}={v}\n")


def main():
    ap = argparse.ArgumentParser(description="新闻视频 → 竖屏精修版（国内三平台每天一条）")
    ap.add_argument("shotlist_path")
    ap.add_argument("--story", help="指定这件事（s1…）；不填 = 选题分最高的那件（story_score）")
    ap.add_argument("--shots-dir", help="素材包目录（默认 output/video/<date>/）")
    ap.add_argument("--reuse", action="store_true", help="复用 short.json 里的稿子，不调模型")
    ap.add_argument("--brands", default="xhs,neuronx", help="xhs（小红书）/ neuronx（抖音、视频号），逗号分隔")
    ap.add_argument("--tts-provider", help="配音引擎（默认 SHORT_TTS_PROVIDER → TTS_PROVIDER → doubao2）")
    ap.add_argument("--extra", action="store_true",
                    help="出第 2 条（选题分第二高且够分的那件，小红书 AI晨读 版 + 抖音 / 视频号 NeuronX 版，写进 short_extra/ 和 video.short_extra）；"
                         "没有够分的第 2 件就什么都不做")
    ap.add_argument("--record", action="store_true",
                    help="CI 用：结果写回分镜表 video.short；GITHUB_OUTPUT 给 short_ok=1/0；出错不退非零（手机发布包会改发试水版）")
    ap.add_argument("--take", help="加观点重渲（short-take.yml）：1 / 2 / 3 = 记下的第几个观点候选，其它文字 = 作者自己写的；"
                                   "用分镜表里记下的同一份稿子（不调模型），配合 --extra 改第 2 条；GITHUB_OUTPUT 给 take_ok=1/0")
    args = ap.parse_args()
    with open(args.shotlist_path, encoding="utf-8") as f:
        sl = json.load(f)
    slug = sl.get("date", "") + (f"_{sl['edition']}" if sl.get("edition") else "")
    shots_dir = os.path.abspath(args.shots_dir or os.path.join(V.OUTPUT_BASE, "video", slug))
    if not os.path.isdir(shots_dir):
        sys.exit(f"错误：没有素材包目录 {shots_dir}")
    if not V.has_libass():
        sys.exit("错误：ffmpeg 没有 libass，烧不了字幕（macOS：PATH 里放 /opt/homebrew/opt/ffmpeg-full/bin）")
    brands = [b.strip() for b in args.brands.split(",") if b.strip() in BRANDS]
    sid, sub_dir, key, ok_key = args.story, "short", "short", "short_ok"
    take = None
    if args.take is not None:
        key = EXTRA_KEY if args.extra else "short"
        prior = (sl.get("video") or {}).get(key) or {}
        try:
            take = resolve_take(prior, args.take)
        except ShortError as e:
            print(f"错误：{e}", file=sys.stderr)
            _gh_output(take_ok="0")
            raise SystemExit(1)
        sid = prior.get("story")
        sub_dir = EXTRA_DIR if args.extra else "short"
        try:
            meta = build(sl, load_digest(sl, args.shotlist_path), shots_dir, os.path.join(shots_dir, sub_dir), sid=sid,
                         brands=brands, provider=args.tts_provider, prior=prior, take=take)
        except Exception as e:  # noqa: BLE001
            print(f"错误：加观点没渲成：{type(e).__name__}: {str(e)[:500]}", file=sys.stderr)
            _gh_output(take_ok="0")
            raise SystemExit(1)
        if args.record:
            with open(args.shotlist_path, encoding="utf-8") as f:
                cur = json.load(f)
            with open(args.shotlist_path, "w", encoding="utf-8") as f:
                json.dump(record(cur, meta, key), f, ensure_ascii=False, indent=2)
        _gh_output(take_ok="1")
        return
    if args.extra:
        sid = args.story or extra_story(sl)
        sub_dir, key, ok_key = EXTRA_DIR, EXTRA_KEY, "short_extra_ok"
        if not sid:
            print("第 2 条：没有够分的第 2 件，这天各平台只发 1 条。")
            _gh_output(short_extra_ok="none")
            return
    try:
        meta = build(sl, load_digest(sl, args.shotlist_path), shots_dir, os.path.join(shots_dir, sub_dir), sid=sid,
                     reuse=args.reuse, brands=brands, provider=args.tts_provider,
                     prior=(sl.get("video") or {}).get(key) if args.record else None)
    except Exception as e:  # noqa: BLE001
        if not args.record:
            raise SystemExit(f"错误：{e}") if isinstance(e, ShortError) else e
        what = "第 2 条精修版没出成（这天各平台只发 1 条）" if args.extra else "精修版没出成（手机发布包会改发试水版）"
        print(f"警告：{what}：{type(e).__name__}: {str(e)[:500]}", file=sys.stderr)
        _gh_output(**{ok_key: "0"})
        return
    if args.record:
        with open(args.shotlist_path, encoding="utf-8") as f:     # 重读：别覆盖这之前其它步骤写进去的记录
            cur = json.load(f)
        with open(args.shotlist_path, "w", encoding="utf-8") as f:
            json.dump(record(cur, meta, key), f, ensure_ascii=False, indent=2)
        _gh_output(**{ok_key: "1", ("short_extra_story" if args.extra else "short_story"): meta["story"]})


if __name__ == "__main__":
    main()
