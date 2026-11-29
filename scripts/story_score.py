#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
短视频选题打分（2026-11-04 起；YouTube Shorts、B站竖屏、国内精修版共用）
══════════════════════════════════════════════════════════════════════════
以前：YouTube Shorts 按日报顺序取前 4 件；国内精修版取头条、头条是融资新闻就顺延。
看了 10-26～11-03 的 35 条 Shorts 播放：爆的都是「大家认识的公司 + 钱 / 安全 / 冲突 + 具体数字」
（OpenAI 融资未达目标一半 1.2k、谷歌 AI 摘要致股价重挫 924、Claude Code 扩展遭植入后门 673、Anthropic 提交 S-1 511），
扑的是小公司融资、小众评测和学术基准（Cohere 估值 3、FrontierCode 2、DecoyCount 57、Axiom 41）。
所以「跳过融资」这条规则把最好的选题也跳过了——该跳的只是小公司的常规融资。

打分只看标题 + 专题名 + 一句话理由（分镜表 stories[*] 的 title / theme / why），纯规则、不调模型，同一份分镜表永远出同样的结果
（重跑不会换件）：
  + 3  大家认识的公司 / 产品（OpenAI、Anthropic、Claude、谷歌、微软、英伟达……）
  + 3  冲突 / 风险：没达标、重挫、裁员、后门、漏洞、攻破、窃取、起诉、禁令……
  + 2  大公司的钱：上市、S-1、盈利、亏损、股价、收入（只有带大公司名才加）
  + 1  标题里有具体数字
  + 1  普通人有感的大数字（仅 bonus 含 scale 时，即国内精修版）：周活 / 月活 / 亿用户 / 亿美元 / 万亿（只有带大公司名才加；2026-11-09 视频号：ChatGPT 周活 12 亿、Anthropic 年化收入 800 亿是最高的两条）
  + 3  与中国有关的大公司事件（仅 bonus 含 china）：对华、出口管制、实体清单、关税、中美……（带大公司名或人物才加；
       只认政策和贸易的词，不认 DeepSeek、Qwen 这些模型名）
  + 2  点名的人物（仅 bonus 含 person）：黄仁勋、奥尔特曼、马斯克、贝森特……
  + 2  主流媒体报道（仅 bonus 含 press）：出处里有彭博、路透、华尔街日报、金融时报、CNBC 等（带大公司名或人物才加）
       （这三项来自 2026-11-16 视频号 14 条的复盘，见 docs/private/平台数据分析-视频号.md（作者本机，不入库））
  + 2  能直接用上：本地运行、开源、免费、降价、打法 / 教程
  − 3  小公司的常规融资（融资 / 估值 / X 轮，但标题里没有大公司名）
  − 2  小众评测 / 学术：基准、评测、数据集、形式化、论文、arXiv（带大公司名只扣 1）

shorts_picks(sl, limit)：分数 ≥ MIN_SCORE 的按分数排、最多 limit 件；一件都不够分也至少发分最高的那 1 件（每天保底一条）。
pick_story(sl)：分最高的那件（国内精修版每天一条）。同分按日报原顺序。

跨天去重（2026-11-09 起）：近 DEDUPE_DAYS（10）天已经发过竖屏的事，今天又出现（换了说法也算：同一个产品名 / 型号 / 公司名 + 数字）→ 排到最后，
有别的可选就不选它；全是旧闻时才保底选分最高的。历史取自 data/video_<更早日期>.json 里真发过的那几件（video.shorts / short / short_extra）。

用法：
  python scripts/story_score.py data/video_2026-11-03.json     # 打印每件的分数和理由
"""

import os
import re
import datetime
import sys
import json
import glob

MIN_SCORE = 3

# 大家认识的公司 / 产品。英文名两边不能再贴着字母（2026-11-12）：之前按子串找，「Metaview」算成 Meta、「GPTZero」算成 GPT，
# 小公司融资反而拿到大公司的分。型号名也要认（Fable、Opus、Sonnet……）：11-10 头条「Fable 5.2降价，评测任务成本反升」
# 标题 / 专题 / 理由里都没写 Claude 或 Anthropic，只得 1 分、四件里最低，没出竖屏。
_BIG_EN = (r"OpenAI|ChatGPT|GPTs?|Codex|Sora|Anthropic|Claude|Fable|Mythos|Opus|Sonnet|Haiku|Google|Gemini|DeepMind|YouTube|"
           r"Microsoft|Copilot|Meta|Llama|Nvidia|Apple|iPhone|Mac|MacBook|Amazon|AWS|Tesla|xAI|Grok|DeepSeek|Qwen|Cursor|Figma|Oracle|Samsung")
_BIG_ZH = r"谷歌|微软|英伟达|苹果|亚马逊|特斯拉|马斯克|字节|豆包|阿里|通义|腾讯|华为|甲骨文|三星"
BIG_RE = re.compile(rf"(?<![A-Za-z])(?:{_BIG_EN})(?![A-Za-z])|{_BIG_ZH}", re.I)
TENSION_RE = re.compile(
    r"未达|不到一半|重挫|暴跌|大跌|下跌|裁员|后门|漏洞|攻破|窃取|泄露|泄漏|投毒|恶意|冒牌|诈骗|起诉|诉讼|罚款|禁令|封禁|"
    r"禁止|叫停|暂停|管制|曝光|反驳|越界|失控|翻车|下架|冲击|威胁|抢|取代|逼近|反超|打败|击败|"
    r"辞职|辞任|辞去|离任|卸任|下台|罢免|解雇|开除|被撤")   # 高管变动（2026-11-12：黄仁勋辞任英伟达 CEO 只得 3 分、没出竖屏）
MONEY_RE = re.compile(r"上市|S-1|IPO|盈利|亏损|股价|市值|收入|营收|估值|融资|募资|收购|并购")
ROUND_RE = re.compile(r"融资|估值|[A-H]\+?轮|首关|募资|天使轮|种子轮")
SCALE_RE = re.compile(r"周活|月活|日活|[亿万]用户|亿美元|万亿|\d+亿")
NICHE_RE = re.compile(r"基准|评测|测评|数据集|形式化|论文|arXiv|benchmark|榜单|单群|证明", re.I)
USEFUL_RE = re.compile(r"本地|开源|免费|降价|半价|成本|教程|打法|技巧|上手|实测|技能|工作流")
# 数字：阿拉伯数字，或带量词的中文数字（2026-11-16：「贝森特要求英伟达十天内解释对华销售」的「十天」以前不算数字）。
# 只认时间和量级（十天、三倍、四成、五千万），不认「三项」「五个」「六家」这类计数：回测里它们会把普通的产品更新也算成有数字。
NUM_RE = re.compile(r"\d|[两二三四五六七八九十百千]+[天日周月年倍成]|[一两二三四五六七八九十]+[百千万亿]")
# 与中国有关：只认政策 / 贸易 / 地缘的词。模型名和公司名（DeepSeek、Qwen、阿里）不算——那些多是给开发者看的模型新闻。
CHINA_RE = re.compile(r"对华|中美|中国|中方|在华|出口管制|出口限制|实体清单|制裁|关税|禁售|禁运|脱钩|国产替代|自主可控|商务部|北京方面")
# 大众认识的人物：有他们名字的事，不带公司名也算大公司的事。
PERSON_RE = re.compile(r"黄仁勋|奥尔特曼|阿尔特曼|马斯克|皮查伊|纳德拉|扎克伯格|阿莫迪|阿莫代伊|哈萨比斯|库克|贝索斯|苏莱曼|李飞飞|辛顿|"
                       r"杨立昆|苏茨克维|卡帕西|贝森特|卢特尼克|特朗普|任正非|马化腾|张一鸣|梁文锋|李彦宏|雷军|"
                       r"(?<![A-Za-z])(?:Altman|Musk|Jensen Huang|Karpathy|Sutskever|LeCun|Amodei|Hassabis|Zuckerberg)(?![A-Za-z])", re.I)
# 主流媒体（pipeline_v2.MEDIA_LABELS 里的标签）。科技媒体（TechCrunch、The Verge……）不算：它们也报产品发布，分不出「大众新闻」。
PRESS = frozenset(("Bloomberg", "Reuters", "WSJ", "FT", "NYT", "CNBC", "The Information", "Fortune", "Forbes", "Business Insider",
                   "Axios", "Semafor", "Washington Post", "BBC", "Nikkei", "The Economist", "The Guardian", "The Atlantic", "SCMP"))


def _text(story):
    return " ".join(str(story.get(k) or "") for k in ("title", "theme", "why"))


def press_sources(story):
    """这件事的出处里有哪些主流媒体（主来源 + 其它出处的标签）。"""
    labels = [story.get("source")] + [e.get("source") for e in story.get("extra_urls") or [] if isinstance(e, dict)]
    return sorted({str(x) for x in labels if x} & PRESS)


# 按平台才打开的加分项（2026-11-09 起）：各平台用户不同、数据分开分析，只有那个平台的数据支持过的规则才进来，其余平台排序不变。
#   scale：普通人有感的大数字 +1 —— 视频号 12 条的复盘（ChatGPT 周活 12 亿、Anthropic 年化收入 800 亿最高）；抖音 / YouTube 还没数据验证。
#   china / person / press：视频号 11-10～11-16 的 14 条里，破圈的两条（3.6 万、3,948 播放）都是「人物 + 大公司」，最高那条还带「对华」
#     和三家主流媒体出处；而它按旧规则只有 3 分，和「Gemini 接入钱包」同分，靠日报顺序才被选中。小红书 / 抖音跟着用同一个选题（作者 11-16 定：
#     先把视频号做起来）。YouTube Shorts、B站竖屏不开。
DOMESTIC_BONUS = ("scale", "china", "person", "press")    # build_short.py（小红书 / 抖音 / 视频号的精修版选题）传这个；YouTube Shorts、B站竖屏不传


def score(story, bonus=()):
    """(分数, 理由列表)。主要看标题；专题名和理由只用来认大公司名（标题常写产品名，比如 Terra、S-1）。
    bonus：要额外打开的、按平台才有的加分项（见 DOMESTIC_BONUS）；默认不开。"""
    title = str(story.get("title") or "")
    text = _text(story)
    big = bool(BIG_RE.search(title)) or bool(BIG_RE.search(text))
    person = bool(PERSON_RE.search(title))
    s, why = 0, []
    if big:
        s += 3; why.append("+3 大公司")
    if "person" in bonus and person:
        s += 2; why.append("+2 人物")
    if "china" in bonus and (big or person) and CHINA_RE.search(title):
        s += 3; why.append("+3 与中国有关")
    # 主流媒体也只给大公司 / 人物的事加：不然小公司的事只要是彭博报的、标题带个数字就够 3 分，第 2 条会越发越多（extra_story 的门槛是 MIN_SCORE）
    if "press" in bonus and (big or person) and press_sources(story):
        s += 2; why.append("+2 主流媒体")
    if TENSION_RE.search(title):
        s += 3; why.append("+3 冲突/风险")
    if MONEY_RE.search(title):
        if big:
            s += 2; why.append("+2 大公司的钱")
        elif ROUND_RE.search(title):
            s -= 3; why.append("-3 小公司融资")
    if NUM_RE.search(title):
        s += 1; why.append("+1 有数字")
    if "scale" in bonus and big and SCALE_RE.search(title):
        s += 1; why.append("+1 大数字")
    if USEFUL_RE.search(title):
        s += 2; why.append("+2 能直接用")
    if NICHE_RE.search(title):
        d = 1 if big else 2
        s -= d; why.append(f"-{d} 小众评测/学术")
    return s, why


DEDUPE_DAYS = 10
# 太常见、撑不起「同一件事」的英文词：只靠它们重合不算重复（Claude Code 的两件不同的事都带 Claude、Code）
GENERIC = frozenset(w.lower() for w in (
    "AI OpenAI ChatGPT GPT Codex Anthropic Claude Code Google Gemini DeepMind Microsoft Copilot Meta Llama Nvidia Apple Amazon AWS "
    "Tesla xAI Grok DeepSeek Cursor Figma Oracle Samsung Mac GitHub API Agent Model Pro Max New "
    "and the for with of in on to at is by".split()))
_EN_RE = re.compile(r"[A-Za-z][A-Za-z0-9.\-+]*|\d+(?:[.,]\d+)*")
_CN_RE = re.compile(r"[\u4e00-\u9fff]+")


def _sig(title):
    """标题的「身份特征」：(英文词 / 数字集合，中文二字组集合)。"""
    t = str(title or "")
    en = {w.lower() for w in _EN_RE.findall(t)} - GENERIC
    cn = set()
    for run in _CN_RE.findall(t):
        cn |= {run[i:i + 2] for i in range(len(run) - 1)}
    return en, cn


def similar(a, b):
    """两个标题是不是同一件事：重合 ≥2 个非通用英文词 / 数字（含至少 1 个英文词），或中文二字组重合度 ≥ 0.5（纯中文标题）。"""
    ea, ca = _sig(a)
    eb, cb = _sig(b)
    shared = ea & eb
    if len(shared) >= 2 and any(not re.fullmatch(r"[\d.,]+", w) for w in shared):
        return True
    if not (ea or eb) and ca and cb:
        return len(ca & cb) / len(ca | cb) >= 0.5
    return False


def recent_posted(sl, days=DEDUPE_DAYS, data_dir=None):
    """近 days 天、比这份分镜表更早的日期里，真发过竖屏的那几件的标题。sl 没有 date → 空（不去重）。"""
    date = str((sl or {}).get("date") or "")
    if not date:
        return []
    data_dir = data_dir or os.environ.get("DAILY_AI_DATA_DIR") or os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "data")
    try:
        today = datetime.date.fromisoformat(date)
    except ValueError:
        return []
    out = []
    for path in glob.glob(os.path.join(data_dir, "video_????-??-??.json")):
        try:
            age = (today - datetime.date.fromisoformat(os.path.basename(path)[6:16])).days
            if not 0 < age <= days:
                continue
            with open(path, encoding="utf-8") as f:
                prev = json.loads(f.read(), strict=False)
        except (OSError, ValueError):
            continue
        v = prev.get("video") or {}
        ids = set(v["shorts"]) if isinstance(v.get("shorts"), dict) else set()
        ids |= {v[k].get("story") for k in ("short", "short_extra") if isinstance(v.get(k), dict)}
        ids.discard(None)
        out += [str(x.get("title") or "") for x in prev.get("stories") or [] if isinstance(x, dict) and x.get("id") in ids]
    return [t for t in out if t]


def is_repeat(story, recent):
    return any(similar(story.get("title"), t) for t in recent)


def _stories(sl):
    return [s for s in (sl or {}).get("stories") or [] if isinstance(s, dict) and s.get("id")]


def rank(sl, recent=None, bonus=()):
    """按分数从高到低排的 story id；同分保持日报原顺序；近期发过的旧闻排到最后。
    recent：近期已发的标题列表；None → 按 sl["date"] 自动从 data/ 读；[] → 不去重。"""
    st = _stories(sl)
    recent = recent_posted(sl) if recent is None else recent
    rep = [bool(recent) and is_repeat(x, recent) for x in st]
    order = sorted(range(len(st)), key=lambda i: (rep[i], -score(st[i], bonus)[0], i))
    return [st[i]["id"] for i in order]


def shorts_picks(sl, limit, min_score=MIN_SCORE, bonus=()):
    """今天要发的竖屏件（排好序）：够分的最多 limit 件；都不够分也保底发分最高的 1 件。limit ≤ 0 → 不发。"""
    if limit <= 0:
        return []
    st = {s["id"]: s for s in _stories(sl)}
    recent = recent_posted(sl)
    ids = rank(sl, recent, bonus)
    fresh = [i for i in ids if not (recent and is_repeat(st[i], recent))]
    good = [i for i in fresh if score(st[i], bonus)[0] >= min_score][:limit]
    return good or (fresh or ids)[:1]


def pick_story(sl, bonus=()):
    ids = rank(sl, bonus=bonus)
    return ids[0] if ids else None


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    if not argv:
        print(__doc__)
        return 1
    for path in argv:
        with open(path, encoding="utf-8") as f:
            sl = json.loads(f.read(), strict=False)
        print(f"== {path}")
        for s in _stories(sl):
            sc, why = score(s)
            dom, dwhy = score(s, DOMESTIC_BONUS)
            extra = f"　国内 {dom:+d} [{' '.join(x for x in dwhy if x not in why)}]" if dom != sc else ""
            print(f"  {s['id']}  {sc:+d}  {s.get('title')}   [{' '.join(why)}]{extra}")
        print(f"  → Shorts：{shorts_picks(sl, 2)}　国内精修版：{pick_story(sl, DOMESTIC_BONUS)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
