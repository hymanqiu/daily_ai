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
  + 2  能直接用上：本地运行、开源、免费、降价、打法 / 教程
  − 3  小公司的常规融资（融资 / 估值 / X 轮，但标题里没有大公司名）
  − 2  小众评测 / 学术：基准、评测、数据集、形式化、论文、arXiv（带大公司名只扣 1）

shorts_picks(sl, limit)：分数 ≥ MIN_SCORE 的按分数排、最多 limit 件；一件都不够分也至少发分最高的那 1 件（每天保底一条）。
pick_story(sl)：分最高的那件（国内精修版每天一条）。同分按日报原顺序。

用法：
  python scripts/story_score.py data/video_2026-11-03.json     # 打印每件的分数和理由
"""

import re
import sys
import json

MIN_SCORE = 3

BIG_RE = re.compile(
    r"OpenAI|ChatGPT|GPT|Codex|Sora|Anthropic|Claude|谷歌|Google|Gemini|DeepMind|YouTube|微软|Microsoft|Copilot|"
    r"Meta|Llama|英伟达|Nvidia|NVIDIA|苹果|Apple|iPhone|Mac(?![A-Za-z])|亚马逊|Amazon|AWS|特斯拉|Tesla|马斯克|xAI|Grok|"
    r"DeepSeek|字节|豆包|阿里|通义|Qwen|腾讯|华为|Cursor|Figma|甲骨文|Oracle|三星|Samsung", re.I)
TENSION_RE = re.compile(
    r"未达|不到一半|重挫|暴跌|大跌|下跌|裁员|后门|漏洞|攻破|窃取|泄露|泄漏|投毒|恶意|冒牌|诈骗|起诉|诉讼|罚款|禁令|封禁|"
    r"禁止|叫停|暂停|管制|曝光|反驳|越界|失控|翻车|下架|冲击|威胁|抢|取代|逼近|反超|打败|击败")
MONEY_RE = re.compile(r"上市|S-1|IPO|盈利|亏损|股价|市值|收入|营收|估值|融资|募资|收购|并购")
ROUND_RE = re.compile(r"融资|估值|[A-H]\+?轮|首关|募资|天使轮|种子轮")
NICHE_RE = re.compile(r"基准|评测|测评|数据集|形式化|论文|arXiv|benchmark|榜单|单群|证明", re.I)
USEFUL_RE = re.compile(r"本地|开源|免费|降价|半价|成本|教程|打法|技巧|上手|实测|技能|工作流")
NUM_RE = re.compile(r"\d")


def _text(story):
    return " ".join(str(story.get(k) or "") for k in ("title", "theme", "why"))


def score(story):
    """(分数, 理由列表)。主要看标题；专题名和理由只用来认大公司名（标题常写产品名，比如 Terra、S-1）。"""
    title = str(story.get("title") or "")
    text = _text(story)
    big = bool(BIG_RE.search(title)) or bool(BIG_RE.search(text))
    s, why = 0, []
    if big:
        s += 3; why.append("+3 大公司")
    if TENSION_RE.search(title):
        s += 3; why.append("+3 冲突/风险")
    if MONEY_RE.search(title):
        if big:
            s += 2; why.append("+2 大公司的钱")
        elif ROUND_RE.search(title):
            s -= 3; why.append("-3 小公司融资")
    if NUM_RE.search(title):
        s += 1; why.append("+1 有数字")
    if USEFUL_RE.search(title):
        s += 2; why.append("+2 能直接用")
    if NICHE_RE.search(title):
        d = 1 if big else 2
        s -= d; why.append(f"-{d} 小众评测/学术")
    return s, why


def _stories(sl):
    return [s for s in (sl or {}).get("stories") or [] if isinstance(s, dict) and s.get("id")]


def rank(sl):
    """按分数从高到低排的 story id；同分保持日报原顺序。"""
    st = _stories(sl)
    order = sorted(range(len(st)), key=lambda i: (-score(st[i])[0], i))
    return [st[i]["id"] for i in order]


def shorts_picks(sl, limit, min_score=MIN_SCORE):
    """今天要发的竖屏件（排好序）：够分的最多 limit 件；都不够分也保底发分最高的 1 件。limit ≤ 0 → 不发。"""
    if limit <= 0:
        return []
    st = {s["id"]: s for s in _stories(sl)}
    ids = rank(sl)
    good = [i for i in ids if score(st[i])[0] >= min_score][:limit]
    return good or ids[:1]


def pick_story(sl):
    ids = rank(sl)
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
            print(f"  {s['id']}  {sc:+d}  {s.get('title')}   [{' '.join(why)}]")
        print(f"  → Shorts：{shorts_picks(sl, 2)}　国内精修版：{pick_story(sl)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
