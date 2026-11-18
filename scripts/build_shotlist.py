#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
一手 AI 日报 · 新闻视频分镜表（digest → data/video_<date>.json）
══════════════════════════════════════════════════════════════════════════
视频流水线的第一步。把当天的 digest 交给模型，按 prompts/build-shotlist.md 写成一张分镜表：
15~20 个镜头，每个镜头有自己的旁白和画面类型（来源截图 / 数字卡 / 引语卡 / 章节卡），
讲 2~5 件事，旁白最多约 2900 字（10 分钟）；质量优先，不凑字数（2026-10-21 起）。第一镜是冷开场：只报头条，不预告其余几件。旁白是第三人称的新闻播报，不放作者判断（2026-10-19 起）。之后：
  capture_shots.py   按镜头抓来源截图 / 渲染卡片
  build_video_audio  按镜头配音，拿每镜时长与逐句时间轴
  build_news_video   ffmpeg 合成

本脚本做三件事：
  1. 组 prompt（digest 精简版 + 安全约束），调模型；
  2. **校验与修正**模型输出——这是「不编造」的最后一道闸：
       - 每件事的 url 必须是 digest 里真实存在的条目 url，否则丢掉；
       - number 卡的数字必须出现在该条的标题/摘要里，否则降级成截图镜头；
       - quote 卡的引语必须逐字出自该条摘要，否则降级成截图镜头；
       - 截图镜头上的图表（chart：对比 / 时间线 / 关系，2026-11-18 起）：每个数字、日期、名字都必须在该条的标题 / 摘要里逐字出现，
         对比的几个数还必须是同一个单位；有一处不合格就去掉 chart（镜头照旧是截图镜头）；全片最多 CHART_MAX 个；
         默认开，VIDEO_CHARTS=0 关；关着时提示词里不提图表、分镜里有也去掉；
       - 不用第一人称：旁白里出现「我」（「我们」除外）→ 整篇打回重写；复用作者改过的稿时只提示；
       - 旧分镜里的 take（作者判断卡）丢掉——视频不再放作者判断；
       - 章节镜头（换下一件新闻）开头没有过渡语 →按位置补「首先 / 接下来 / 最后」；
       - number 卡的 number 必须含阿拉伯数字；label 必须是名词短语（「参测模型整体比人类慢约」这种半句
         换成这件事章节卡的 label 兜底，没有才用条目标题）；
       - 大写缩写（AA、FT）全片首次出现前没给全称的，从 digest 文本里找到全称补成「全称（缩写）」，找不到提示；
       - outro 结尾固定两句：行动号召（CTA）+ 结束语（CLOSING），缺了补、多了删；
       - 同一个 2~4 字词全片出现超过 REPEAT_MAX 次只提示（「口径」「成绩单」这类框架词反复出现）；
       - 篇幅越界、结构不对（没有 hook 开场、没有 outro、某件事没有截图镜头）→ 整篇打回，重试一次。
  3. 给每个镜头生成朗读版 tts_text（缩写拆字母：API → A P I；英文名加引号：“OpenAI”，减少念英文时串成女声），字幕仍用原文。

--reuse（news-video.yml）：已有 data/video_<date>.json 就复用并重新校验（revalidate，不重写旁白）。
但分镜若是按旧内容写的（source_hash 与现在的日报不一致）而作者又没在编辑台改过（edited 不为 true），
就不复用、重新生成；作者改过的照旧复用，只提示「按旧内容写的」。

审核门控：视频里没有作者判断了，分镜表的 take_approved 恒为 true（下游合成 / 剪映草稿的判断门控对新分镜不再拦）；
出片只看这一期是否已发布（--require-published）。老分镜（带 take、take_approved=false）下游照旧拦。

用法：
  python scripts/build_shotlist.py data/digest_2026-10-07.json              # → data/video_2026-10-07.json
  python scripts/build_shotlist.py data/digest_...json --out /tmp/v.json
  python scripts/build_shotlist.py data/digest_...json --dry-run             # 只打印 prompt
  python scripts/build_shotlist.py data/digest_...json --from-json out.json  # 校验一份现成的模型输出，不调模型
环境变量：OPENAI_API_KEY、OPENAI_MODEL（默认 gpt-6.1-sol）、SHOTLIST_TIMEOUT（默认 300 秒）、
  SHOTLIST_CONCEPT_MAX（一期里「概念画面」镜头上限，默认 3；多出来的降成「保留」。日播全自动模式没人去生成
  AI 画面，「概念画面」等于就是截图，应设 0——在工作流里给这个环境变量即可，脚本本身不区分模式）。
"""

import os
import re
import sys
import json
import argparse
import datetime
import usage_log  # 用量记账（token / 配音 / 邮件），见 usage_log.py

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE)
from brand import PRODUCT_ZH  # noqa: E402
from pipeline_v2 import GUARD, extract_json  # noqa: E402

PROMPTS = os.path.join(ROOT, "prompts")
DATA = os.environ.get("DAILY_AI_DATA_DIR") or os.path.join(ROOT, "data")
MODEL = os.environ.get("OPENAI_MODEL") or "gpt-6.1-sol"
TIMEOUT = float(os.environ.get("SHOTLIST_TIMEOUT") or "300")
MAX_TOKENS = int(os.environ.get("SHOTLIST_MAX_TOKENS") or "16000")

KINDS = ("hook", "chapter", "screenshot", "number", "quote", "outro")
STORY_KINDS = ("chapter", "screenshot", "number", "quote")
MIN_STORIES, MAX_STORIES = 2, 5
SHOT_MIN, SHOT_MAX = 15, 90           # 单镜旁白字数（中文字 + 单词）；90 字 ≈ 12 秒，画面该切了。下限 15：一句话一个事实就够（10-24 下限 30 逼出了每镜一句复述）
BROLL = ("官方演示", "概念画面", "保留")   # 每镜的画面建议（给剪辑用）
VISUAL_PROMPT_MAX = 60
# 一期里「概念画面」镜头上限（AI 画面只做点缀）。日播全自动模式应设 SHOTLIST_CONCEPT_MAX=0：没人去画，标了也只是截图
CONCEPT_MAX = int(os.environ.get("SHOTLIST_CONCEPT_MAX") or "3")
# 图表（截图镜头的可选 chart 字段；画法见 video_fx/src/NewsChart.tsx，渲染见 scripts/chart_clips.py）
# 默认开（2026-11-18 作者决定；VIDEO_CHARTS=0 关）。要知道的局限：校验只能保证数字出自原文，保证不了「这几个数该不该放在一起比」
# （同是亿美元，一个是收入一个是估值）；日播自动发布、没人逐期看片，所以头几期要看一眼成片里的图表。
CHARTS = os.environ.get("VIDEO_CHARTS", "1") != "0"
CHART_MAX = 2                          # 全片最多几个图表：多了就不是新闻播报了
CHART_TYPES = ("compare", "timeline", "graph")
CHART_TITLE_MAX, CHART_LABEL_MAX, CHART_NODE_MAX, CHART_EDGE_MAX, CHART_EVENT_MAX = 18, 10, 10, 10, 14
CHART_NUM_RE = re.compile(r"\d[\d,]*(?:\.\d+)?")
CHART_VALUE_RE = re.compile(r"^(\D*?)(\d[\d,]*(?:\.\d+)?)(\D*)$")
CHART_BLOCK_RE = re.compile(r"<!-- charts -->.*?<!-- /charts -->\n?", re.S)
# 全片旁白字数目标。豆包播客大模型实测约 4.7 字/秒（10-15 那期 3276 字 = 691 秒 = 11.5 分钟），所以 10 分钟 ≈ 2900 字。TOTAL_MIN 只是参考（编辑台不再显示），不够不提示——不凑字数；超过 TOTAL_MAX 提示
TOTAL_MIN, TOTAL_MAX = 2300, 2900
TOTAL_HARD_MIN, TOTAL_HARD_MAX = 600, 3500    # 越过这条线才整篇打回 / 推送被拒。下限只防空稿：质量优先，不凑字数，短一点没关系
                                              # （10-25 从 1000 降到 600：镜头数改成跟事实走、不再补复述句后，事实少的一天 3 件事可能只有 800 来字）
SHOT_HARD_MAX = 160                   # 超过这个数直接打回（TTS 一镜太长，画面就又变成静态图了）
QUOTE_MAX = 60
COVER_MAX = 20                        # 封面标题字数硬上限（提示词要求 14 字，模型常写到 17~19，超过 20 才丢掉回退 headline；大字会换行，装得下）
HOOK_SOFT_MAX, HOOK_HARD_MAX = 60, 110   # 开场导语一镜念完：约 30~55 字（7~10 秒）；超过 60 只提示，超过 110 打回
HOOK_LABEL_MAX = 16
# 开场不预告其余几件：「另外还有 4 件」「今天还有三件」「此外还有」「共 5 件事」「今天的 AI 圈」
# 只认「件 / 条」：「共 8 项基准」「此外还有一个更小的版本」是正常事实，不能删
HOOK_PREVIEW_RE = re.compile(r"(另外|此外|今天|今日|同期)还有\s*[\d一二三四五两]*\s*[件条]|共\s*[\d一二三四五两]+\s*[件条]|[\d一二三四五两]+\s*件(事|新闻|消息)|今天的\s*AI\s*圈")
LABEL_MAX = 14
CTA = "全文和订阅入口在简介里。"          # 收尾行动号召：北极星指标是邮件订阅，入口在视频简介
CLOSING = f"以上就是今天的{PRODUCT_ZH}，我们明天见。"
CTA_RE = re.compile(re.escape(CTA.rstrip("。")) + r"[。！!]?")
REPEAT_MAX = 5                        # 同一个 2~4 字词全片最多出现次数，超过只提示（比喻 / 框架词别反复用）
REPEAT_RATIO = 3                      # 旁白里的次数超过它在所选条目原文里次数的这么多倍才算「模型自己的框架词」（「收入」原文就有 13 次，不算）
# 数片段时跳过的纯虚词、单位和 AI 日报里绕不开的通名
REPEAT_STOP = {"这个", "这些", "那个", "那些", "我们", "你们", "他们", "它们", "可以", "不是", "就是", "也是", "还是", "但是",
               "因为", "所以", "如果", "这里", "那里", "一个", "一种", "一样", "什么", "没有", "已经", "现在", "这件", "这条",
               "这次", "这是", "自己", "不能", "不要", "还有", "以及", "或者", "而是", "而且", "其中", "之后", "之前", "今天",
               "明天", "这样", "那样", "怎么", "为什么", "多少", "以上", "接下来", "也就是", "不只", "不仅", "同时", "另外",
               "其实", "真正", "仍然", "只是", "还要", "需要", "应该", "可能", "能够", "是否", "一下", "一次", "一起", "一边",
               "美元", "亿美元", "万美元", "分钟", "小时", "模型", "公司", "美国", "中国"}
# 新闻旁白里绕不开的通名：报出来作者也无从下手（10-15 实跑报的是「业务 / 数字 / 产品 / 团队 / 投入」），不算框架词
REPEAT_STOP |= {"业务", "数字", "产品", "团队", "投入", "前面", "后面", "另一", "值得", "方面", "问题", "情况", "结果", "信息",
                "消息", "内容", "重点", "关键", "意义", "能力", "用户", "数据", "系统", "工具", "服务", "市场", "行业", "技术",
                "研究", "版本", "功能", "成本", "发布", "宣布", "表示", "认为", "来看", "来说", "一点", "一些", "部分", "整个",
                "全部", "所有", "每个", "各个", "其他", "更多", "很多", "不少", "最大", "最新", "第一", "第二", "第三"}
# 片段以这些字开头 / 结尾多半是跨词碎片（「的人」「要看」「在这」），不算一个词
REPEAT_EDGE = set("的了是在和与把被对就也都不要会能可这那个们你我它他其之所有没很更最及或者从到着过让给亿万千百十")
# 缩写到全称：这些家喻户晓，不用先给全称（朗读拆不拆字母另看 ACRONYM_KEEP）
ACRONYM_COMMON = {"AI", "API", "APP", "AGI", "AMD", "AR", "ARM", "AWS", "CDN", "CEO", "CFO", "CLI", "COO", "CPU", "CSS", "CTO",
                  "DNS", "EU", "FBI", "GDP", "GPT", "GPU", "GUI", "HBM", "HTML", "HTTP", "HTTPS", "IBM", "ID", "IDE", "IP",
                  "IPO", "JSON", "LLM", "ML", "MIT", "NASA", "NLP", "NPU", "OCR", "OK", "OS", "PC", "PDF", "RAM", "RL", "RLHF",
                  "SDK", "SQL", "SSD", "TPU", "TV", "UI", "UK", "URL", "US", "USB", "USD", "UX", "VPN", "VR", "NVIDIA", "ASCII",
                  "CUDA", "TSMC", "SEC", "FTC", "DOJ", "NIST", "ISO", "IEEE", "FDA", "GDPR", "DARPA", "SOTA", "RAG", "MCP", "YC", "VC",
                  "WSJ", "NYT", "BBC", "CNN", "CNBC", "NYSE"}
# 独立成词的缩写：前后都不是字母 / 数字 / 连字符（「AA-Robotics」「GB300」「GPT-6」里的不算）
ACRONYM_TOKEN_RE = re.compile(r"(?<![A-Za-z0-9\-])([A-Z]{2,6})(?![A-Za-z0-9\-])")
# 数字卡 label 必须是名词短语：结尾悬着等数字接上的半句（「比人类慢约」「运行率突破」）、没有主语的比较句（「比人类贵约 10 倍」）都不行；
# 「占比 / 性价比 / 对比」是名词、「比特 / 比亚迪」不是比较，放过
LABEL_TAIL_RE = re.compile(r"(约|(?<![占价对])比|慢|快|贵|多|少|达|到|为|是|有|了|的|和|与|及|或|超|超过|突破|达到|增至|降至|升至|增长|下降|提升|增加|减少|环比|同比)$")
LABEL_CMP_RE = re.compile(r"^(?:整体|总体|平均|大约|大概|约|仍然|仍|还|都|比)*比(?![特亚])")

TAG_RE = re.compile(r"<[^>]+>")
# 流程说明 / 免责句。「不构成」只拦「不构成投资建议」这类，别误伤「不构成威胁」这种正常表述。
PROCESS_RE = re.compile(r"素材(没有|未)|不能据此|仅据(简介|标题)|不构成(投资|建议|任何)|未取得字幕|据此推断")
ACRONYM_RE = re.compile(r"(?<![A-Za-z])([A-Z]{2,6})(?![a-z])")
# 这些照常念，不拆字母（拆了反而怪）
ACRONYM_KEEP = {"OK", "CEO", "CTO", "GPU", "CPU", "NASA", "ASCII"}
# 朗读版里的英文名：连着的英文词（中间只隔空格）算一个；前面紧挨着引号 / 书名号 / 字母数字的不算新名字的开头
NAME_RE = re.compile(r"(?<![“\"'‘「『《A-Za-z0-9])([A-Za-z][A-Za-z0-9.+\-']*(?:\s+[A-Za-z0-9][A-Za-z0-9.+\-']*)*)(?![”\"’」』》])")
# 第一人称：新闻播报不发表个人看法。「我们明天见」「自我」「敌我」不算
FIRST_PERSON_RE = re.compile(r"(?<![自敌])我(?!们)")
# 章节镜头开头的过渡语（换下一件新闻要说出来）；没有就按位置补
TRANSITION_RE = re.compile(r"^(首先|先看|先来看|第[一二三四五六七八九十\d]+[件条]|接下来|接着|下面|再来看|再看|然后|另外|此外|同时|与此同时|"
                           r"还有|转向|回到|说完|最后|最后一件|最后一条)")


# ─────────────────────────────────────────────────────────
# 文本工具
# ─────────────────────────────────────────────────────────
def plain(s):
    return " ".join(TAG_RE.sub("", str(s or "")).split())


def narration_len(s):
    """旁白长度：一个中文字记 1，一个英文单词 / 数字串记 1，标点和空白不计。"""
    s = s or ""
    cjk = len(re.findall(r"[㐀-鿿]", s))
    words = len(re.findall(r"[A-Za-z0-9][A-Za-z0-9.\-]*", s))
    return cjk + words


LABEL_TOKEN_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9.\-+]*|\s+|.")


def label_width(s):
    """卡片标题的显示宽度：中文字记 1，英文字母 / 数字记 0.5（字形约半个汉字宽），空格记 0.5。"""
    return sum(0.5 if c.isascii() else 1 for c in s or "")


def clip_label(s, limit):
    """按显示宽度把标题截到 limit 以内，且绝不切进英文单词中间。
    以前按字符数硬截 14 个：「Anthropic公布越界分析」→「Anthropic公布越界分」、「Chroma签约加入Replit」→「Chroma签约加入Repl」（10-24）。"""
    s = s or ""
    if label_width(s) <= limit:
        return s
    out, w = "", 0.0
    for tok in LABEL_TOKEN_RE.findall(s):
        tw = label_width(tok)
        if w + tw > limit:
            break
        out, w = out + tok, w + tw
    # 第一个词就超宽（一个很长的英文名）：整词保留，宁可略宽也不出半个词
    return (out or LABEL_TOKEN_RE.findall(s)[0]).strip()


def quote_names(s):
    """英文名加中文引号（OpenAI → “OpenAI”，连着的英文词算一个名字：“Shop the Look”）。
    豆包播客大模型念英文名时常有零点几秒串成女声；10-27 对比实验（14 句 × 3 遍）串音时长 14.8 秒 → 加引号 10.6 秒（约 −28%）：
    每遍都串的几句（Reddit Proto、Cursor、Git）基本好了，但也有原来不串的句子（OpenAI 介绍…）变成串，句数没少；剩下的靠重配兜底。
    拆成字母的缩写（A P I）、单个字母（A 类）不加；已经在引号 / 书名号里的不再加。"""
    def rep(m):
        name = m.group(1)
        core = name.rstrip(".-'")
        if not re.search(r"[A-Za-z]{2}", core):
            return name
        return f"“{core}”{name[len(core):]}"
    return NAME_RE.sub(rep, s or "")


def tts_text(s, quote=None):
    """朗读版：大写缩写拆成字母（API → A P I）、英文名加引号（quote_names；TTS_QUOTE_NAMES=0 关掉）。字幕仍用原文。"""
    def rep(m):
        a = m.group(1)
        return a if a in ACRONYM_KEEP else " ".join(a)
    out = ACRONYM_RE.sub(rep, s or "")
    if quote is None:
        quote = os.environ.get("TTS_QUOTE_NAMES", "1") != "0"
    return quote_names(out) if quote else out


def _norm(s):
    return re.sub(r"[\s　]+", "", plain(s)).replace("“", "\"").replace("”", "\"").replace("’", "'").replace("‘", "'")


# 复述句：同一件事里，后一句没带新数字 / 英文名，用词又基本是前面说过的（或是「这是 / 这项 / 这些……」开头的自评句）。
# 10-24 的「这是公司披露的恢复时间。」「云服务的关闭安排，与团队加入 Replit 的计划一并公布。」都是这种；只提示不打回
# （回测 10-19~10-24：每期 5~16 句，八成确是复述，剩下的是用中文讲了个新事实，作者一眼能分清）。
RESTATE_SENT_RE = re.compile(r"(?<=[。！？!?])")
RESTATE_FACT_RE = re.compile(r"[A-Za-z][A-Za-z0-9.\-+]*|\d[\d.,]*\s*(?:%|％|倍|月|日|年|亿|万|美元|欧元|次|个|项|天|小时|分钟)?")
RESTATE_META_RE = re.compile(r"^(这是|这也是|这些|这项|这一|这次|此举|这个|该|它们?|两者|这\s*\d+\s*[个项条件])")
RESTATE_COVER, RESTATE_META_COVER = 0.4, 0.1
# 限定 / 口径句不算复述，删了数字会误导人（「这个比例只针对这类轨迹，不是全部测试运行的攻击率」）
RESTATE_CAVEAT_RE = re.compile(r"只针对|仅针对|只限|只是|不是|不等于|并非|不能(?:视为|当成|算)|不包括|尚未|仍需|仍然需要|还没有")
# 术语解释句、报结果的句子也不算复述（10-25：「这项指标衡量模型第一次提交答案时的通过情况」「这项实验使模型的语言行为进一步偏离人类写作」）
# 「使」只认句首主语后面紧跟的（「这项实验使……」），句子后半截的「使调整过程包含……」多半还是复述
RESTATE_EXPLAIN_RE = re.compile(r"衡量|是指|指的是|相当于|好比|就像|像是|用来|导致|致使|^[^，；,;]{0,6}(?<![即促致])使(?![用得命])")


def _cjk_bigrams(t):
    out = set()
    for seg in re.sub(r"[^一-鿿]", " ", t or "").split():
        out |= {seg[i:i + 2] for i in range(len(seg) - 1)}
    return out


def _fact_tokens(t):
    out = set()
    for m in RESTATE_FACT_RE.findall(t or ""):
        m = m.strip().rstrip(".,")
        if not re.fullmatch(r"\d(\s*[个项件条])?", m):      # 「这 2 个项目」的 2 是数前文，不算新数字
            out.add(m.lower())
    return out


def restated_sentences(shots):
    """→ [(镜头序号 1 起, 句子)]：每镜第 2 句起，和同一件事前面的旁白比，没有新事实、用词大半重合的句子。"""
    hits, prior = [], {}
    for idx, s in enumerate(shots, 1):
        sid = s.get("story")
        if not sid:
            continue
        before = prior.get(sid, "")
        sents = [x.strip() for x in RESTATE_SENT_RE.split(s.get("narration") or "") if x.strip()]
        for i, x in enumerate(sents[1:], 1):
            ctx = before + "".join(sents[:i])
            if _fact_tokens(x) - _fact_tokens(ctx) or RESTATE_CAVEAT_RE.search(x) or RESTATE_EXPLAIN_RE.search(x):
                continue
            bg = _cjk_bigrams(x)
            cover = len(bg & _cjk_bigrams(ctx)) / max(len(bg), 1)
            if cover >= RESTATE_COVER or (RESTATE_META_RE.match(x) and cover >= RESTATE_META_COVER):
                hits.append((idx, x))
        prior[sid] = before + (s.get("narration") or "")
    return hits


def repeated_words(text, source="", limit=REPEAT_MAX, ratio=REPEAT_RATIO):
    """旁白里反复出现的中文词 → [(词, 次数)]。只数连续中文字的片段（2 字起），以虚词开头 / 结尾的碎片、纯虚词和单位不算；
    短片段被同样次数的长片段盖住时只报长的（「每兆瓦吞吐量」6 次时不再报「吞吐」「兆瓦」）。
    给了 source（所选条目的原文）就只报「旁白里比原文多得多」的词：原文本来就有的事实名词（「收入」「算力」）不算，
    「口径」「成绩单」「值得」这种模型自己带进来的框架词才报，并按倍数排序。软检查：调用方只写 warnings，不打回。"""
    counts = {}
    for run in re.findall(r"[㐀-鿿]+", text or ""):
        for n in range(2, 9):
            for i in range(len(run) - n + 1):
                g = run[i:i + n]
                if g[0] in REPEAT_EDGE or g[-1] in REPEAT_EDGE or g in REPEAT_STOP:
                    continue
                counts[g] = counts.get(g, 0) + 1
    hits = [(g, c) for g, c in counts.items() if c > limit and (not source or c > ratio * source.count(g))]
    hits.sort(key=lambda x: (-x[1], -len(x[0]), x[0]))
    out = []
    for g, c in hits:
        if any(g in h and c == hc for h, hc in out):
            continue
        out.append((g, c))
    if source:
        out.sort(key=lambda x: (-x[1] / (source.count(x[0]) + 1), -x[1], x[0]))
    return out


def digest_segments(digest, pool=None):
    """digest 里能找全称的文字，按段：每个条目一段（标题 / 摘要 / 英文摘要 / 解读），标题导语一段，每个关键词一段。"""
    pool = pool if pool is not None else story_pool(digest)
    segs = [" ".join(p for p in (plain(digest.get("headline")), plain(digest.get("tldr"))) if p)]
    for k in digest.get("keywords") or []:
        if isinstance(k, dict):
            segs.append(" ".join(p for p in (plain(k.get("term")), plain(k.get("term_en")), plain(k.get("desc")), plain(k.get("desc_en"))) if p))
    for info in pool.values():
        segs.append(" ".join(p for p in (info["title"], info["summary"], info["summary_en"], info["analysis"], info["source"]) if p))
    return [s for s in segs if s]


def digest_text(digest, pool=None):
    return " ".join(digest_segments(digest, pool))


_CONNECT = {"o": "of", "a": "and", "f": "for", "t": "the", "i": "in", "d": "de"}


def full_name_of(acr, hay):
    """在 hay 里找首字母拼成 acr 的词组（AA → Artificial Analysis、FT → Financial Times、DOE → Department of Energy）。
    每个字母对应一个大写开头的词，或（非首字母时）of / and 这类小写连词；不计入缩写的连词可以跳过。找不到返回 ''。"""
    if not acr or not hay:
        return ""
    sep = r"[\s\-]+(?:(?:of|and|for|the|in|on|to|de|du|von|der)[\s\-]+)?"
    parts = []
    for i, ch in enumerate(acr):
        word = re.escape(ch) + r"[a-z][A-Za-z]*"
        c = _CONNECT.get(ch.lower()) if 0 < i < len(acr) - 1 else None     # 连词只能顶中间的字母（「April and」不是 AA）
        parts.append(f"(?:{word}|{c})" if c else word)
    m = re.search(r"(?<![A-Za-z])" + sep.join(parts) + r"(?![A-Za-z])", hay)
    return " ".join(m.group(0).split()) if m else ""


def find_full_name(acr, segments):
    """在多段文本里找全称。首字母能拼上的词组可能不止一个（AA 也能拼上「Astra Agent」），
    所以优先取本身也提到这个缩写的那一段（「Artificial Analysis 推出 AA-Robotics」），其次取出现次数最多的写法。"""
    acr_re = re.compile(r"(?<![A-Za-z])" + re.escape(acr) + r"(?![a-z])")
    scores = {}
    for seg in segments:
        full = full_name_of(acr, seg)
        if full:
            scores[full] = scores.get(full, 0) + (10 if acr_re.search(seg) else 1)
    return max(scores, key=scores.get) if scores else ""


def _mentions(full, text):
    return re.sub(r"\s+", "", full).lower() in re.sub(r"\s+", "", text or "").lower()


def expand_acronyms(shots, segments, context=""):
    """缩写先全称：2~6 位大写缩写全片首次出现时，前文（context + 之前的镜头）没有全称 → 从 segments（digest 文本，
    其次旁白本身）里找全称，改成「全称（缩写）」；找不到只提示。返回 warnings。"""
    warnings, seen = [], set()
    narrations = [s["narration"] for s in shots]
    before = context or ""
    for pos, s in enumerate(shots, 1):
        nar = s["narration"]
        edits = []
        for m in ACRONYM_TOKEN_RE.finditer(nar):
            acr = m.group(1)
            if acr in seen or acr in ACRONYM_KEEP or acr in ACRONYM_COMMON:
                continue
            if re.search(r"[A-Z][a-z]+\s*$", nar[:m.start()]):      # 「Super VL」「Qwen VL」：产品名的一部分，不是缩写
                continue
            seen.add(acr)
            if re.search(r"[一-鿿]{2,}[（(]\s*$", nar[:m.start()]):     # 「静态随机存取存储器（SRAM）」「键值缓存（KV缓存）」：中文全称已给
                continue
            full = find_full_name(acr, segments) or find_full_name(acr, narrations)
            if not full:
                warnings.append(f"缩写 {acr}（第 {pos} 镜首次出现）全片没给全称，digest 里也找不到；TTS 会念成字母")
            elif not _mentions(full, before + nar[:m.start()]):
                edits.append((m.start(), m.end(), f"{full}（{acr}）"))
                warnings.append(f"缩写 {acr} 第 {pos} 镜首次出现时前文没有全称 → 改为「{full}（{acr}）」")
        for a, b, txt in reversed(edits):
            nar = nar[:a] + txt + nar[b:]
        s["narration"] = nar
        before += "\n" + nar
    return warnings


def label_problem(label):
    """数字卡 label 不是名词短语时返回原因，是就返回 ''。"""
    if not label:
        return "空"
    if LABEL_TAIL_RE.search(label):
        return "半句（结尾悬着等数字接上）"
    if LABEL_CMP_RE.match(label):
        return "没有主语的比较句"
    return ""


def fallback_label(chapter_label, title):
    """label 不合格时的兜底：先用这件事章节卡的 label（本来就是 6~14 字的名词短语），没有才用条目标题前 LABEL_MAX 字。
    不带数字：大数字已经单独占一行，label 里再出现另一个数字（「10亿美元 · Modal获7.5亿美元D轮」）只会让人看错。"""
    return clip_label(plain(chapter_label) or plain(title) or "", LABEL_MAX)


# ─────────────────────────────────────────────────────────
# 输入：digest 精简版 + prompt
# ─────────────────────────────────────────────────────────
def load_prompt(charts=None):
    """提示词全文。图表那一节夹在 <!-- charts --> 标记里：VIDEO_CHARTS=0 时整节拿掉，模型根本不知道有图表这回事。"""
    with open(os.path.join(PROMPTS, "build-shotlist.md"), encoding="utf-8") as f:
        text = f.read().replace("{{PRODUCT}}", PRODUCT_ZH)
    if not (CHARTS if charts is None else charts):
        text = CHART_BLOCK_RE.sub("", text)
    return text.replace("<!-- charts -->\n", "").replace("<!-- /charts -->\n", "")


def validate_chart(raw, hay):
    """截图镜头的 chart 字段 → (规范化后的 chart, "") 或 (None, 原因)。hay = 这条新闻的标题 + 摘要。
    原则和数字卡 / 引语卡一样：画面上出现的每个数字、日期、名字都必须在原文里逐字找得到；这里不改写、不换算、不补数。
      compare   items 2~5 个 {label, value}：value 含阿拉伯数字且逐字出自原文；label 出自原文；所有 value 的单位（数字前后的文字）
                必须一模一样（「50亿美元」和「3000万美元」不能放在一起比——换算是编辑的事，不是画图的事）；数值大于 0
      timeline  items 2~5 个 {date, label}：date 含数字且逐字出自原文；label 里的数字出自原文
      graph     nodes 2~5 个名字（都出自原文、不重复）；edges 1~6 条 {from, to, label}：两端都在 nodes 里；label 里的数字出自原文
    title 可选（里面的数字同样要出自原文）。"""
    if not isinstance(raw, dict):
        return None, "不是对象"
    typ = str(raw.get("type") or "").strip().lower()
    if typ not in CHART_TYPES:
        return None, f"未知类型 {typ!r}"
    nhay = _norm(hay)
    flat = nhay.replace(",", "")             # 比对时不看空白和千分位逗号（「50 亿美元」=「50亿美元」）；画面上用的还是模型写的原样

    def quoted(text):
        return _norm(text).replace(",", "") in flat

    def nums_ok(text):
        return all(n.replace(",", "") in flat for n in CHART_NUM_RE.findall(text))

    def named(text):
        return bool(text) and _norm(text) in nhay

    out = {"type": typ}
    title = clip_label(plain(raw.get("title")), CHART_TITLE_MAX)
    if title:
        if not nums_ok(title):
            return None, f"标题里的数字不在原文里：{title!r}"
        out["title"] = title
    if typ == "compare":
        items, unit = [], None
        for it in raw.get("items") or []:
            if not isinstance(it, dict):
                return None, "items 里有不是对象的"
            label, value = plain(it.get("label")), plain(it.get("value"))
            m = CHART_VALUE_RE.match(value)
            if not label or not m:
                return None, f"对比项要有 label 和带一个数字的 value：{label!r} / {value!r}"
            if not quoted(value):
                return None, f"数值 {value!r} 不在原文里"
            if not named(label):
                return None, f"名称 {label!r} 不在原文里"
            if label_width(label) > CHART_LABEL_MAX:
                return None, f"名称 {label!r} 超过 {CHART_LABEL_MAX} 字"
            u = (m.group(1).strip(), m.group(3).strip())
            if unit is not None and u != unit:
                return None, f"单位不一致，不能放在一起比：{value!r}"
            unit = u
            num = float(m.group(2).replace(",", ""))
            if num <= 0:
                return None, f"数值 {value!r} 不大于 0"
            items.append({"label": label, "value": value, "num": num})
        if not 2 <= len(items) <= 5 or len({i["label"] for i in items}) != len(items):
            return None, "对比要 2~5 项、名称不重复"
        out["items"] = items
        hi = plain(raw.get("highlight"))
        if hi in {i["label"] for i in items}:
            out["highlight"] = hi
    elif typ == "timeline":
        items = []
        for it in raw.get("items") or []:
            if not isinstance(it, dict):
                return None, "items 里有不是对象的"
            date, label = plain(it.get("date")), plain(it.get("label"))
            if not date or not label or not re.search(r"\d", date):
                return None, f"时间线每项要有带数字的 date 和 label：{date!r} / {label!r}"
            if not quoted(date):
                return None, f"日期 {date!r} 不在原文里"
            if not nums_ok(label):
                return None, f"事件里的数字不在原文里：{label!r}"
            if label_width(label) > CHART_EVENT_MAX or label_width(date) > CHART_LABEL_MAX:
                return None, f"时间线的文字太长：{date!r} / {label!r}"
            items.append({"date": date, "label": label})
        if not 2 <= len(items) <= 5:
            return None, "时间线要 2~5 项"
        out["items"] = items
    else:
        nodes = []
        for n in raw.get("nodes") or []:
            n = plain(n)
            if not named(n):
                return None, f"名字 {n!r} 不在原文里"
            if label_width(n) > CHART_NODE_MAX:
                return None, f"名字 {n!r} 超过 {CHART_NODE_MAX} 字"
            nodes.append(n)
        if not 2 <= len(nodes) <= 5 or len(set(nodes)) != len(nodes):
            return None, "关系图要 2~5 个不重复的名字"
        edges, seen = [], set()
        for e in raw.get("edges") or []:
            if not isinstance(e, dict):
                return None, "edges 里有不是对象的"
            a, b, label = plain(e.get("from")), plain(e.get("to")), plain(e.get("label"))
            if a not in nodes or b not in nodes or a == b or (a, b) in seen:
                return None, f"连线两端要是 nodes 里两个不同的名字、且不重复：{a!r} → {b!r}"
            if label and (not nums_ok(label) or label_width(label) > CHART_EDGE_MAX):
                return None, f"连线说明里的数字不在原文里或太长：{label!r}"
            seen.add((a, b))
            edges.append({"from": a, "to": b, **({"label": label} if label else {})})
        if not 1 <= len(edges) <= 6:
            return None, "关系图要 1~6 条连线"
        out["nodes"], out["edges"] = nodes, edges
    return out, ""


def story_pool(digest):
    """digest 里所有带 url 的条目 → {url: {title, summary, source, theme, analysis}}。校验与 prompt 共用。"""
    pool = {}
    for t in digest.get("themes") or []:
        for it in t.get("items") or []:
            url = (it.get("url") or "").strip()
            if not url.startswith(("http://", "https://")) or url in pool:
                continue
            extra = [{"url": (e.get("url") or "").strip(), "source": plain(e.get("source"))}
                     for e in (it.get("extra_urls") or []) if isinstance(e, dict)
                     and (e.get("url") or "").strip().startswith(("http://", "https://"))][:3]
            pool[url] = {"extra_urls": extra,
                         "title": plain(it.get("title")), "summary": plain(it.get("summary")),
                         "summary_en": plain(it.get("summary_en")),
                         "source": plain(it.get("source")), "tag": plain(it.get("tag")),
                         "theme": plain(t.get("title")), "analysis": plain(t.get("analysis"))}
    return pool


def slim_digest(digest):
    themes = []
    for t in digest.get("themes") or []:
        items = [{"title": plain(it.get("title")), "summary": plain(it.get("summary")),
                  "source": plain(it.get("source")), "url": (it.get("url") or "").strip()}
                 for it in (t.get("items") or []) if (it.get("url") or "").strip()]
        if items:
            themes.append({"title": plain(t.get("title")), "lead": plain(t.get("lead")),
                           "analysis": plain(t.get("analysis")), "items": items})
    return {"date": digest.get("date"), "headline": plain(digest.get("headline")),
            "tldr": plain(digest.get("tldr")), "themes": themes,
            "keywords": [plain(k.get("term")) for k in (digest.get("keywords") or []) if isinstance(k, dict)],
            "watchlist": [plain(w) for w in (digest.get("watchlist") or [])]}


def must_story(digest):
    """国内竖屏（视频号 / 抖音 / 小红书）选题分最高的那条日报条目 → (url, 标题)；不够分（< MIN_SCORE）→ None。
    2026-11-16 起：竖屏只能从这里选出的 3～5 件里挑，模型挑件时把竖屏打分最高的那条刷掉过（11-16 黄仁勋 / 特朗普两条被刷掉；
    回测 10-09～11-16 共 34 天里有 5 天当天打分最高的那条不在分镜里）。所以这条要求模型必选。近期发过竖屏的旧闻不算（story_score 的去重）。"""
    import story_score
    pool = story_pool(digest)
    items = [dict(p, id=f"p{i}", url=u) for i, (u, p) in enumerate(pool.items())]
    if not items:
        return None
    ranked = story_score.rank({"date": digest.get("date"), "stories": items}, bonus=story_score.DOMESTIC_BONUS)
    top = next(x for x in items if x["id"] == ranked[0])
    if story_score.is_repeat(top, story_score.recent_posted({"date": digest.get("date")})):
        return None
    if story_score.score(top, story_score.DOMESTIC_BONUS)[0] < story_score.MIN_SCORE:
        return None
    return top["url"], top["title"]


def build_prompt(digest, feedback="", must=None):
    fb = f"\n\n上一版输出被打回，原因：{feedback}\n请修正后重新输出完整 JSON。" if feedback else ""
    req = (f"\n<必选>\n这一件必须在 stories 里（排第几都行，按它的重要性排）：「{must[1]}」 {must[0]}\n</必选>" if must else "")
    return (f"{load_prompt()}\n\n{GUARD}========\n今天日期：{digest.get('date')}\n"
            f"<digest>\n{json.dumps(slim_digest(digest), ensure_ascii=False, indent=1)}\n</digest>{req}{fb}")


def transition_for(pos, total):
    """第 pos 件（0 起，共 total 件）新闻的过渡语。"""
    return "首先，" if pos == 0 else ("最后，" if pos == total - 1 else "接下来，")


# ─────────────────────────────────────────────────────────
# 校验与修正
# ─────────────────────────────────────────────────────────
class ShotlistError(ValueError):
    """整篇打回（结构或篇幅问题），调用方可带着错误信息重试一次。"""


def validate(obj, digest, strict=True):
    """模型输出 → 规范化分镜表。能修的修（记 warnings），修不了的抛 ShotlistError。
    strict=False（复用作者在编辑台改过的稿）：第一人称、开场不是导语只提示、不打回——那是作者自己定的稿。"""
    if not isinstance(obj, dict):
        raise ShotlistError("输出不是 JSON 对象")
    pool = story_pool(digest)
    warnings = []

    # 1) stories：url 必须真实存在；去重；数量 2~5
    stories, seen = {}, set()
    for s in obj.get("stories") or []:
        if not isinstance(s, dict):
            continue
        sid, url = str(s.get("id") or "").strip(), str(s.get("url") or "").strip()
        if not sid or url not in pool:
            warnings.append(f"story {sid or '?'} 的 url 不在 digest 里，丢弃：{url[:80]}")
            continue
        if url in seen:
            warnings.append(f"story {sid} 与前面重复，丢弃")
            continue
        seen.add(url)
        stories[sid] = {"id": sid, "url": url, "title": pool[url]["title"], "source": pool[url]["source"],
                        "theme": pool[url]["theme"], "why": plain(s.get("why"))}
        if pool[url].get("extra_urls"):
            stories[sid]["extra_urls"] = pool[url]["extra_urls"]       # 同一件事的其他出处：素材收集用，不进旁白
        if pool[url].get("summary_en"):
            stories[sid]["summary_en"] = pool[url]["summary_en"]       # 抓画面时在来源页上挑原文划亮用，不进旁白
    if len(stories) < MIN_STORIES:
        raise ShotlistError(f"有效的 stories 只有 {len(stories)} 件（url 必须原样取自 digest），至少要 {MIN_STORIES} 件")
    if len(stories) > MAX_STORIES:
        drop = list(stories)[MAX_STORIES:]
        for d in drop:
            stories.pop(d)
        warnings.append(f"stories 超过 {MAX_STORIES} 件，只保留前 {MAX_STORIES} 件")

    # 2) shots：逐个规范化
    shots = []
    for raw in obj.get("shots") or []:
        if not isinstance(raw, dict):
            continue
        kind = str(raw.get("kind") or "").strip().lower()
        nar = plain(raw.get("narration"))
        if kind == "take":
            warnings.append("视频不再放作者判断，丢掉 take 镜头")
            continue
        if kind not in KINDS:
            warnings.append(f"未知镜头类型 {kind!r}，丢弃")
            continue
        if not nar:
            warnings.append(f"{kind} 镜头没有旁白，丢弃")
            continue
        if PROCESS_RE.search(nar):
            raise ShotlistError(f"旁白出现流程说明/免责句：「{nar[:40]}…」")
        shot = {"kind": kind, "narration": nar}
        if isinstance(raw.get("id"), int):
            shot["id"] = raw["id"]
        # 画面建议（可选）：broll 三选一；概念画面再带一句提示词。不合法就丢掉这两个字段，不影响镜头本身
        broll = plain(raw.get("broll"))
        if broll in BROLL:
            shot["broll"] = broll
        vp = plain(raw.get("visual_prompt"))
        if vp and shot.get("broll") == "概念画面":
            shot["visual_prompt"] = vp[:VISUAL_PROMPT_MAX]
        if kind == "hook":
            # 开场卡的大数字（可选）：必须出自 digest 原文，且含阿拉伯数字，否则丢掉，开场卡回退成封面标题
            num, label = plain(raw.get("number")), clip_label(plain(raw.get("label")), HOOK_LABEL_MAX)
            if num:
                hay = digest_text(digest, pool).replace(",", "")
                if not re.search(r"\d", num) or num.replace(",", "") not in hay or not label:
                    warnings.append(f"hook 的大数字 {num!r} 不在 digest 原文里 / 没有数字 / 没有说明 → 去掉，开场卡改放封面标题")
                else:
                    shot["number"], shot["label"] = num, label
        if kind in STORY_KINDS:
            sid = str(raw.get("story") or "").strip()
            if sid not in stories:
                warnings.append(f"{kind} 镜头指向不存在的 story {sid!r}，丢弃")
                continue
            shot["story"] = sid
            info = pool[stories[sid]["url"]]
            if kind == "screenshot" and raw.get("chart"):
                # 图表是截图镜头上的可选项：不合格就去掉，这一镜照旧是截图镜头
                chart, why = validate_chart(raw["chart"], info["title"] + info["summary"]) if CHARTS else (None, "VIDEO_CHARTS=0")
                if chart:
                    shot["chart"] = chart
                else:
                    warnings.append(f"截图镜头的图表不合格（{why}）→ 去掉图表，照旧放截图")
            if kind == "chapter":
                label = plain(raw.get("label")) or info["title"]
                shot["label"] = clip_label(label, LABEL_MAX)
            elif kind == "number":
                num = plain(raw.get("number"))
                hay = info["title"] + info["summary"]
                if not num or num.replace(",", "") not in hay.replace(",", ""):
                    warnings.append(f"number 卡的数字 {num!r} 不在该条原文里 → 降级为截图")
                    shot["kind"] = "screenshot"
                elif not re.search(r"\d", num):
                    warnings.append(f"number 卡的 {num!r} 没有阿拉伯数字 → 降级为截图")
                    shot["kind"] = "screenshot"
                else:
                    shot["number"] = num
                    label = plain(raw.get("label"))[:40]
                    chap = next((s.get("label") for s in shots if s.get("kind") == "chapter" and s.get("story") == sid), "")
                    fb = fallback_label(chap, info["title"])
                    why = label_problem(label) if label != fb else ""
                    if why:
                        warnings.append(f"number 卡的 label {label!r} 不是名词短语（{why}）→ 改为「{fb}」")
                        label = fb
                    shot["label"] = label
            elif kind == "quote":
                q = plain(raw.get("quote")).strip("“”\"'「」 ")
                if not q or len(q) > QUOTE_MAX or _norm(q) not in _norm(info["summary"]):
                    warnings.append(f"quote 卡的引语不是摘要原句或过长 → 降级为截图：{q[:30]!r}")
                    shot["kind"] = "screenshot"
                else:
                    shot["quote"] = q
        shots.append(shot)

    if not shots:
        raise ShotlistError("没有任何有效镜头")

    # 3) 结构：开场、收尾、每件事至少一个截图、相邻镜头类型不同
    if shots[0]["kind"] != "hook":
        msg = f"第 1 镜必须是 hook（导语），现在是 {shots[0]['kind']}"
        if strict:
            raise ShotlistError(msg)
        warnings.append(msg)          # 老分镜去掉判断卡后第一镜是章节：作者改过的稿照样能用
    if shots[-1]["kind"] != "outro":
        raise ShotlistError("最后一镜必须是 outro")
    nar = shots[-1]["narration"]
    if nar.endswith(CLOSING):
        head = nar[:-len(CLOSING)]
    else:
        # 模型常把结束语写得差一两个字（「明天见！」「一手AI日报」）：从「以上就是」起整句换成标准结束语，
        # 而不是在后面再接一句，否则会念两遍。
        cut = nar.rfind("以上就是")
        head = nar[:cut] if cut > 0 else nar.rstrip("。！!") + "。"
        warnings.append("outro 没有以固定结束语收尾，已改成标准结束语")
    # 结束语前固定一句行动号召（CTA）：有且只有一次，位置就在结束语前
    n_cta = len(CTA_RE.findall(head))
    head = CTA_RE.sub("", head).strip()
    if head and not head.endswith(("。", "！", "？", "!", "?", "…")):
        head += "。"
    if n_cta == 0:
        warnings.append("outro 缺少行动号召句，已在结束语前补上")
    elif n_cta > 1:
        warnings.append("outro 的行动号召句重复，只保留一句")
    shots[-1]["narration"] = head + CTA + CLOSING
    used = {s["story"] for s in shots if s.get("story")}
    for sid in list(stories):
        if sid not in used:
            warnings.append(f"story {sid} 没有任何镜头，丢弃")
            stories.pop(sid)
    if len(stories) < MIN_STORIES:
        raise ShotlistError("有镜头的事件不足 2 件")
    # 开场不预告其余几件、不报件数（「另外还有 4 件」是 AI 腔）：含这类说法的句子整句删掉
    h = shots[0]
    if h["kind"] == "hook":
        sents = re.findall(r"[^。！？!?]+[。！？!?]?", h["narration"])
        keep = [x for x in sents if not HOOK_PREVIEW_RE.search(x)]
        if keep and len(keep) < len(sents):
            warnings.append("开场里预告其余几件 / 报件数的句子已删掉：" + "".join(x for x in sents if x not in keep).strip())
            h["narration"] = "".join(keep).strip()
        elif not keep:
            msg = "开场整段都是预告其余几件的话：第一镜要报头条本身（谁、做了什么、一个关键数字）"
            if strict:
                raise ShotlistError(msg)
            warnings.append(msg)          # 作者在编辑台改过的稿只提示，不替作者删光
    for sid in stories:
        if not any(s["kind"] == "screenshot" and s.get("story") == sid for s in shots):
            raise ShotlistError(f"story {sid} 没有 screenshot 镜头（每件事至少一个，否则没画面可抓）")
    # 换下一件新闻要说出来：章节镜头开头没有过渡语 → 按位置补（模型偶尔漏，补一个词比整篇打回划算）
    chapters = [s for s in shots if s["kind"] == "chapter"]
    for pos, s in enumerate(chapters):
        if not TRANSITION_RE.match(s["narration"]):
            s["narration"] = transition_for(pos, len(chapters)) + s["narration"]
            warnings.append(f"第 {pos + 1} 件新闻的章节旁白没有过渡语 → 补「{s['narration'][:3]}」")
    # 新闻播报不用第一人称（结束语「我们明天见」不算）
    fp = [i for i, s in enumerate(shots, 1) if FIRST_PERSON_RE.search(s["narration"].replace(CLOSING, ""))]
    if fp:
        msg = f"第 {'、'.join(map(str, fp))} 镜旁白用了第一人称「我」：新闻播报不发表个人看法，改成第三人称陈述"
        if strict:
            raise ShotlistError(msg)
        warnings.append(msg)
    # 相邻两镜画面类型相同只提示、不合并：作者在编辑台删掉中间一镜时会出现这种相邻，合并会把两段旁白拼成超长一镜
    for a, b in zip(shots, shots[1:]):
        if a["kind"] == b["kind"] and a["kind"] != "screenshot":
            warnings.append(f"第 {shots.index(b) + 1} 镜与前一镜画面类型相同（{b['kind']}）")

    # 3a) 图表全片最多 CHART_MAX 个：多出来的去掉（留前面的）
    charts = [s for s in shots if s.get("chart")]
    for s in charts[CHART_MAX:]:
        s.pop("chart")
    if len(charts) > CHART_MAX:
        warnings.append(f"图表超过 {CHART_MAX} 个，只留前 {CHART_MAX} 个")

    # 3b) 概念画面不超过 CONCEPT_MAX 镜：多出来的降成「保留」（日播全自动 SHOTLIST_CONCEPT_MAX=0 → 全部降级）
    n_concept, over = 0, []
    for pos, s in enumerate(shots, 1):
        if s.get("broll") == "概念画面":
            n_concept += 1
            if n_concept > CONCEPT_MAX:
                s["broll"] = "保留"
                s.pop("visual_prompt", None)
                over.append(str(pos))
    if over:
        warnings.append(f"概念画面超过 {CONCEPT_MAX} 镜，第 {'、'.join(over)} 镜改为保留"
                        + ("（没人去生成 AI 画面，标了也只是截图）" if CONCEPT_MAX == 0 else ""))

    # 3c) 缩写先全称：首次出现前没给全称的，从 digest 文本里找全称补上（改旁白，所以放在算篇幅之前）
    warnings += expand_acronyms(shots, digest_segments(digest, pool))

    # 3d) 软检查：同一个词反复出现（「口径」「成绩单」「拆账」这类框架词），只提示。
    #     和所选条目的原文比，原文本来就有的事实名词不算
    body = "\n".join(s["narration"] for s in shots).replace(CTA, "").replace(CLOSING, "")
    src_text = " ".join(pool[st["url"]]["title"] + pool[st["url"]]["summary"] + pool[st["url"]]["analysis"] + pool[st["url"]]["theme"]
                        for st in stories.values())
    rep_words = repeated_words(body, src_text)
    if rep_words:
        warnings.append("同一个词反复出现（上限 " + str(REPEAT_MAX) + " 次）："
                        + "、".join(f"「{w}」×{c}" for w, c in rep_words[:8])
                        + ("…" if len(rep_words) > 8 else "") + "；换个说法，或把纯评论的镜头删掉")

    # 4) 篇幅
    total = 0
    for s in shots:
        n = narration_len(s["narration"])
        total += n
        if n > SHOT_HARD_MAX:
            raise ShotlistError(f"{s['kind']} 镜头旁白 {n} 字，超过 {SHOT_HARD_MAX}：「{s['narration'][:30]}…」")
        if s["kind"] == "hook":
            if n > HOOK_HARD_MAX and strict:          # 作者在编辑台改过的稿（strict=False）只提示，和第一人称一样
                raise ShotlistError(f"hook 导语 {n} 字，超过 {HOOK_HARD_MAX}：开场一镜要在 10 秒内念完，只报头条")
            if n > HOOK_SOFT_MAX:
                warnings.append(f"hook 导语 {n} 字，建议 {HOOK_SOFT_MAX} 字以内（只报头条：谁做了什么 + 最硬的一个事实）")
            continue
        if n < SHOT_MIN or n > SHOT_MAX:
            warnings.append(f"{s['kind']} 镜头旁白 {n} 字，建议 {SHOT_MIN}~{SHOT_MAX}")
    if total < TOTAL_HARD_MIN or total > TOTAL_HARD_MAX:
        raise ShotlistError(f"旁白总量 {total} 字，不接受（{TOTAL_HARD_MIN} 以下像空稿，{TOTAL_HARD_MAX} 以上超过 12 分钟）")
    if total > TOTAL_MAX:       # 只管上限（超过 10 分钟）；不够 TOTAL_MIN 不提示——事实只有这么多就这么长，不凑
        warnings.append(f"旁白总量 {total} 字，超过 {TOTAL_MAX}（成片会超过 10 分钟）")
    for idx, sent in restated_sentences(shots):
        warnings.append(f"第 {idx} 镜疑似复述（没有新事实，删掉这句即可）：「{sent[:40]}」")

    # 5) 编号 + 朗读版。复用旧分镜（作者在编辑台改过）时沿用原编号：删掉一镜后其余编号不变，
    #    编辑台的改动按编号对位才不会串
    used_ids, next_id = set(), 1
    for s in shots:
        sid = s.get("id")
        if not (isinstance(sid, int) and sid > 0 and sid not in used_ids):
            while next_id in used_ids:
                next_id += 1
            sid = next_id
        used_ids.add(sid)
        next_id = max(next_id, sid + 1)
        s["id"] = sid
        s["tts_text"] = tts_text(s["narration"])

    cover = plain(obj.get("cover_title"))
    if len(cover) > COVER_MAX:
        warnings.append(f"cover_title {len(cover)} 字，超过 {COVER_MAX} → 不用，封面回退到 headline")
        cover = ""
    elif not cover:
        warnings.append("没有 cover_title，封面回退到 headline")
    return {
        "version": 1,
        "date": digest.get("date"),
        "edition": digest.get("edition", ""),
        "headline": plain(digest.get("headline")),
        "cover_title": cover,
        "take_approved": True,          # 视频里没有作者判断，没有要审核的东西；字段留着给下游的门控（老分镜仍是 false）
        "source_hash": source_hash(digest),
        "stories": list(stories.values()),
        "shots": shots,
        "narration_chars": total,
        "warnings": warnings,
    }


def source_hash(digest):
    """分镜依据的内容指纹（日报精简版）。编辑台用它判断「分镜是按旧内容写的」。"""
    import hashlib
    payload = json.dumps(slim_digest(digest), ensure_ascii=False, sort_keys=True)
    return hashlib.sha1(payload.encode("utf-8")).hexdigest()[:12]


def from_shotlist(sl):
    """已有分镜表 → 模型输出的形态（只留 kind / story / label / number / quote / narration / id），供重新校验。"""
    stories = [{"id": s.get("id"), "url": s.get("url"), "why": s.get("why", "")} for s in sl.get("stories") or []]
    shots = []
    for s in sl.get("shots") or []:
        d = {"kind": s.get("kind"), "narration": s.get("narration", "")}
        for k in ("id", "story", "label", "number", "quote", "broll", "visual_prompt", "chart"):
            if s.get(k):
                d[k] = s[k]
        shots.append(d)
    return {"stories": stories, "shots": shots, "cover_title": sl.get("cover_title", "")}


def revalidate(sl, digest):
    """复用已有分镜（作者可能改过旁白、删过镜头）：按现在的日报重新过一遍校验——url / 数字 / 引语重查、
    篇幅重算；编号沿用。作者写的第一人称只提示。不合格抛 ShotlistError。"""
    new = validate(from_shotlist(sl), digest, strict=False)
    new["reused"] = True
    new["edited"] = bool(sl.get("edited"))
    old_hash = sl.get("source_hash")
    if old_hash and old_hash != new["source_hash"]:
        new["warnings"].append("分镜是按旧内容写的：日报正文在分镜生成后改过，旁白可能对不上"
                               + ("（作者改过的稿，照旧复用）" if new["edited"] else ""))
    # 指纹保留「旁白当初依据的内容」：编辑台靠它判断分镜是不是按旧内容写的；重新校验不等于重新写
    new["source_hash"] = old_hash or new["source_hash"]
    # 传过 YouTube / Shorts 的记录留着（编辑台改旁白、CI --reuse 都走这里）：丢了重跑就会重复上传
    kept = {k: v for k, v in (sl.get("video") or {}).items() if k in UPLOAD_KEYS and v}
    if kept:
        new["video"] = kept
    if isinstance(sl.get("narration_fix"), dict):    # 配音前删过哪几句（fix_narration.py）：重跑时留着记录；
        # reviewed 只表示「这一次运行核过」：作者之后可能在编辑台又改了旁白，这次的修旁白步骤没跑成的话，成片质检要自己再核一遍
        new["narration_fix"] = dict(sl["narration_fix"], reviewed=False)
    return new


# 传过 / 投过的平台记录：分镜表重建、重新合成都要留着，丢了重跑就会重复上传（2026-11-12 起加上 B站：
# 之前只留 youtube / shorts，重跑 11-12 时 B站横屏和已投的 B站竖屏各被重投了一遍）
UPLOAD_KEYS = ("youtube", "shorts", "bilibili", "bilibili_shorts")


def carry_uploads(sl, path):
    """已有分镜表里记着这期传过 YouTube / Shorts（video.youtube / video.shorts）→ 带到新分镜表上。
    复用（revalidate）和重新生成都会丢掉旧的 video 块；不带上的话，重跑新闻视频会在 YouTube 上再传一遍重复的。"""
    try:
        with open(path, encoding="utf-8") as f:
            old = (json.load(f).get("video") or {})
    except (OSError, ValueError, AttributeError):
        return
    kept = {k: old[k] for k in UPLOAD_KEYS if old.get(k)}
    if kept:
        sl.setdefault("video", {}).update(kept)


def reuse_blocker(old, digest):
    """--reuse 时已有分镜能不能直接复用。按旧内容写的（指纹对不上）、而且作者没在编辑台手改过 → 返回原因，
    调用方该重新生成；作者改过的（edited）照旧复用，只在 revalidate 里提示。没有指纹的老文件也复用。"""
    old_hash = str(old.get("source_hash") or "")
    now = source_hash(digest)
    if old_hash and old_hash != now and not old.get("edited"):
        return f"是按旧内容写的（指纹 {old_hash} ≠ 现在 {now}），作者也没改过旁白"
    return ""


# ─────────────────────────────────────────────────────────
# 模型调用
# ─────────────────────────────────────────────────────────
def call_llm(prompt, label="shotlist"):
    from openai import OpenAI
    client = OpenAI(timeout=TIMEOUT, max_retries=1)
    resp = client.responses.create(model=MODEL, input=prompt, max_output_tokens=MAX_TOKENS)
    usage_log.llm(resp, label=label, model=MODEL)
    u = getattr(resp, "usage", None)
    if u:
        print(f"  [token] {label}: 输入 {u.input_tokens} + 输出 {u.output_tokens}", file=sys.stderr)
    return (resp.output_text or "").strip()


def generate(digest, llm=None, retries=1, must=False):
    """调模型 → 校验；打回时把原因喂回去再试 retries 次。返回分镜表 dict。
    must：国内竖屏打分最高的那条必选（False = 自己算 must_story；None = 不要求）。漏选了打回重写；最后一次还漏就只记警告，
    不为它让整张分镜表失败（横屏日播照出，竖屏从选上的几件里挑）。"""
    llm = llm or call_llm
    if must is False:
        must = must_story(digest)
    feedback = ""
    for attempt in range(retries + 1):
        raw = llm(build_prompt(digest, feedback, must), label="shotlist" if not attempt else f"shotlist-retry{attempt}")
        try:
            sl = validate(extract_json(raw), digest)
        except (ShotlistError, ValueError, json.JSONDecodeError) as e:
            feedback = str(e)
            print(f"  分镜表打回（第 {attempt + 1} 次）：{feedback}", file=sys.stderr)
            continue
        if must and must[0] not in {x["url"] for x in sl["stories"]}:
            why = f"<必选> 那一件「{must[1]}」没有选进 stories（竖屏要用它），请把它选进来"
            if attempt < retries:
                feedback = why
                print(f"  分镜表打回（第 {attempt + 1} 次）：{why}", file=sys.stderr)
                continue
            sl["warnings"].append(f"竖屏打分最高的「{must[1]}」两次都没选进分镜，竖屏只能从选上的几件里挑")
        return sl
    raise ShotlistError(f"分镜表 {retries + 1} 次都不合格：{feedback}")


def default_out(digest):
    slug = digest.get("date", "") + (f"_{digest['edition']}" if digest.get("edition") else "")
    return os.path.join(DATA, f"video_{slug}.json")


def _gh_output(**kv):
    gh = os.environ.get("GITHUB_OUTPUT")
    if gh:
        with open(gh, "a", encoding="utf-8") as f:
            for k, v in kv.items():
                f.write(f"{k}={v}\n")


def main():
    ap = argparse.ArgumentParser(description="把 digest 写成新闻视频分镜表")
    ap.add_argument("digest_path", nargs="?", help="data/digest_<date>.json；不给就按 --date 找（留空 = 最新一期）")
    ap.add_argument("--date", default="", help="YYYY-MM-DD；与 digest_path 二选一")
    ap.add_argument("--out", help="输出路径（默认 data/video_<date>.json）")
    ap.add_argument("--dry-run", action="store_true", help="只打印 prompt，不调模型")
    ap.add_argument("--from-json", help="不调模型，校验这份现成的模型输出")
    ap.add_argument("--require-published", action="store_true",
                    help="这一期不是已发布状态就干净跳过（exit 0、GITHUB_OUTPUT shotlist_ok=0）——CI 用")
    ap.add_argument("--reuse", action="store_true",
                    help="已有 data/video_<date>.json（每日出刊生成的草稿，作者可能在编辑台改过）就复用并重新校验，不调模型；不合格才重新生成")
    args = ap.parse_args()

    if args.digest_path:
        digest_path = args.digest_path
    else:
        from set_take import TakeError, resolve_digest
        try:
            digest_path = resolve_digest(DATA, args.date)
        except TakeError as e:
            print(f"错误：{e}", file=sys.stderr)
            _gh_output(shotlist_ok="0")
            sys.exit(1)
    with open(digest_path, encoding="utf-8") as f:
        digest = json.load(f)
    if args.require_published:
        from issue_status import STATUS_PUBLISHED, status_of
        if status_of(digest) != STATUS_PUBLISHED:
            print(f"跳过：{digest.get('date')} 这一期还是草稿，没发布不出视频。")
            _gh_output(shotlist_ok="0", date=str(digest.get("date") or ""))
            return
    if args.dry_run:
        print(build_prompt(digest))
        return
    out = args.out or default_out(digest)
    sl = None
    if args.from_json:
        with open(args.from_json, encoding="utf-8") as f:
            sl = validate(extract_json(f.read()), digest)
    elif args.reuse and os.path.exists(out):
        try:
            with open(out, encoding="utf-8") as f:
                old = json.load(f)
            why = reuse_blocker(old, digest)
            if why:
                print(f"  已有分镜表{why} → 不复用，重新生成", file=sys.stderr)
            else:
                sl = revalidate(old, digest)
                sl["generated_at"] = old.get("generated_at") or ""
                print(f"复用已有分镜表{'（作者改过）' if sl['edited'] else ''}，按现在的日报重新校验通过")
        except (ShotlistError, ValueError, OSError) as e:
            print(f"  已有分镜表不能复用（{str(e)[:120]}）→ 重新生成", file=sys.stderr)
            sl = None
    if sl is None:
        sl = generate(digest)
        sl["generated_at"] = datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds")
    carry_uploads(sl, out)
    os.makedirs(os.path.dirname(os.path.abspath(out)) or ".", exist_ok=True)
    with open(out, "w", encoding="utf-8") as f:
        json.dump(sl, f, ensure_ascii=False, indent=2)
    kinds = [s["kind"] for s in sl["shots"]]
    print(f"分镜表 ✓ {len(sl['stories'])} 件事 · {len(kinds)} 镜 · 旁白 {sl['narration_chars']} 字 → {out}")
    print("  镜头：" + " → ".join(kinds))
    for w in sl["warnings"]:
        print(f"  ⚠ {w}")
    _gh_output(shotlist_ok="1", video_json=out, date=str(digest.get("date") or ""))


if __name__ == "__main__":
    main()
