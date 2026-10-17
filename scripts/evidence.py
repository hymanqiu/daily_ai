#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
一手 AI 日报 · 新闻视频「原文划亮」：在来源网页截图里挑出该划亮的那句原文，并给出它在截图上的位置。
══════════════════════════════════════════════════════════════════════════
第二步（capture_shots.py）截网页整页图时，顺手用 SENTENCES_JS 把截图范围内的正文按句切开，
每句带逐行矩形（截图像素坐标）。这里纯 Python、确定性地打分挑句：

  门槛     ①与这件事的英文摘要（digest 条目的 summary_en）相比：共有 ≥1 个数字且 ≥1 个实词（≥3 个字母、非停用词），
           或者共有 ≥MIN_WORDS 个实词；②**和本镜旁白对得上**：句子里至少有 1 个旁白里的数字（中文单位换算后）或
           旁白里夹的英文词（Bolt、Nemotron、Anthropic…）——旁白全中文又没数字时宁可不划，免得划一句和嘴上讲的无关的话
           （10-15 实跑：这样去掉的 2 镜正是划偏的，6 镜准的全保留）；③句长 MIN_CHARS~MAX_CHARS、最多 MAX_LINES 行、
           整句落在截图内。达不到就不划亮，这一镜照旧滚动截图。
  排序     合格的句子按加权分排：共有项按「在本页句子里有多少句出现」加稀有度权重（满页都有的词几乎不算分，
           只有这句有的数字最值钱），摘要实词只占小头（WORD_WEIGHT）；再看「本镜旁白」「这件事标题」里的数字
           （中文 18亿 / 3000万 换算成 1.8 billion / 30 million 再比），对上的加 NARRATION_BONUS / TITLE_BONUS，
           旁白里的英文词对上的加 NARRATION_WORD_BONUS——划亮的正好是这一镜嘴上在讲的那句。
  分配     同一件事有多个截图镜头时，各镜按自己的旁白排序，已被前面镜头划过的句子跳过（不重复）。

产物写进分镜表的截图镜头：shot["evidence"] = {quote, rect, lines, score, theme}（坐标是 shot_NN.png 的像素；
theme = 原文所在页面是 light 白底还是 dark 黑底——按文字颜色判断，渲染时据此换划亮 / 淡化的配色）。
第四步（build_news_video.py）见到 evidence 就用 Remotion（video_fx/）渲染「推近 → 划亮 → 淡化」，否则照旧。

不调模型、不联网；原文一定是页面上原样存在的句子（从 DOM 里取，不是生成的）。
"""

import re
import math
import html as _html

WORD_WEIGHT = 0.4        # 摘要实词只做次要参考：同一件事的句子大多共享话题词，主要靠数字区分
NARRATION_BONUS = 15.0   # 句子里的数字和本镜旁白里的数字对上（按稀有度折算），每个最多加这么多
TITLE_BONUS = 6.0        # 和这件事标题里的数字对上：同样对得上旁白的几句里，优先划标题讲的那个事实
NARRATION_WORD_BONUS = 5.0   # 句子里的实词和本镜旁白里夹的英文词对上（按稀有度折算），每个最多加这么多
MIN_WORDS = 4            # 没有共有数字时，至少要共有这么多实词（有共有数字时 1 个实词就够）
MIN_CHARS, MAX_CHARS = 40, 280
MAX_LINES = 4
EDGE = 8                 # 句子离截图四边至少这么多像素（推近时不贴边）
IMAGE_W = 1920           # 截图宽的默认值（capture_shots.py 现在按成片画幅截，调 rank 时传 image_w）

STOP = set("""
the and for with that this from have has had are was were will would could should can may might not but
its it's into onto over under about after before than then them they their there these those which while
who whom whose what when where why how all any each more most other some such only own same very just also
been being both few many much our out per via upon your you we us his her him she he i a an of to in on at by
as or is be do does did so if no yes new now one two three said says say according today year years
million billion thousand trillion percent through across including within
""".split())

_TAG_RE = re.compile(r"<[^>]+>")
_NUM_RE = re.compile(r"\d+(?:[.,]\d+)*")
_WORD_RE = re.compile(r"[a-z][a-z\-']{2,}")


def _plain(s):
    return _html.unescape(_TAG_RE.sub("", str(s or ""))).lower()


def numbers(s):
    """文本里的数字（去掉千分位逗号；1,800 → 1800，1.8 → 1.8）。纯年份 / 一位数不算（太常见）。"""
    out = set()
    for m in _NUM_RE.findall(_plain(s)):
        n = m.replace(",", "")
        if len(n) == 1 or re.fullmatch(r"(19|20)\d\d", n):
            continue
        out.add(n)
    return out


def _fmt(v):
    """数值 → 与 numbers() 同形的字符串（1.80 → 1.8，500.0 → 500）。"""
    s = f"{v:.4f}".rstrip("0").rstrip(".")
    return s


_ZH_UNIT_RE = re.compile(r"(\d+(?:\.\d+)?)\s*(亿|万)")


def hint_numbers(s):
    """中文旁白 / 标题里的数字，连同按英文习惯换算的写法：
    18亿 → 18、1.8（billion）、1800（million）；3000万 → 3000、30（million）；12.9万 → 12.9、129（thousand）、129000。"""
    out = set(numbers(s))
    for m in _ZH_UNIT_RE.finditer(str(s or "")):
        v = float(m.group(1))
        base = v * (1e8 if m.group(2) == "亿" else 1e4)
        for unit in (1e9, 1e6, 1e3, 1):
            x = base / unit
            if 1 <= x < 1e6 and abs(x * 100 - round(x * 100)) < 1e-6:
                out.add(_fmt(x))
    return out


def words(s):
    return {w.strip("-'") for w in _WORD_RE.findall(_plain(s)) if w.strip("-'") not in STOP and len(w.strip("-'")) >= 3}


_LATIN_RE = re.compile(r"[A-Za-z][A-Za-z0-9\-]*")


def narration_words(s):
    """中文旁白里夹的英文词（产品名 / 公司名 / 术语），按 words() 同样规则归一（小写、去停用词、≥3 个字母）。"""
    return words(" ".join(_LATIN_RE.findall(str(s or ""))))


def anchored(sentence, narration_nums, narration_wds):
    """句子和本镜旁白对得上：至少共有 1 个数字（旁白数字已含中文单位换算）或 1 个英文词。"""
    return bool(numbers(sentence) & set(narration_nums) or words(sentence) & set(narration_wds))


def overlap(sentence, summary):
    """门槛用：(共有数字数, 共有实词数)。"""
    return len(numbers(sentence) & numbers(summary)), len(words(sentence) & words(summary))


def relevant(sentence, summary):
    n_num, n_word = overlap(sentence, summary)
    return (n_num >= 1 and n_word >= 1) or n_word >= MIN_WORDS


def weighted(sentence, summary, df, n, narration_nums=frozenset(), title_nums=frozenset(), narration_wds=frozenset()):
    """排序用的加权分。共有项按稀有度加权（idf = ln(1 + n/df)）：与摘要共有的数字 ×2、实词 ×WORD_WEIGHT；
    与本镜旁白 / 标题共有的数字另加 NARRATION_BONUS / TITLE_BONUS × (idf / 最大 idf)——整页只有这一句有的数字拿满分；
    与旁白里英文词共有的实词另加 NARRATION_WORD_BONUS × (idf / 最大 idf)。"""
    idf = lambda t: math.log(1 + n / max(1, df.get(t, 1)))
    top = math.log(1 + n)
    nums = numbers(sentence)
    sn, wn = nums & numbers(summary), words(sentence) & words(summary)
    return (sum(2 * idf(t) for t in sn) + WORD_WEIGHT * sum(idf(t) for t in wn)
            + NARRATION_BONUS * sum(idf(t) / top for t in nums & set(narration_nums))
            + TITLE_BONUS * sum(idf(t) / top for t in nums & set(title_nums))
            + NARRATION_WORD_BONUS * sum(idf(t) / top for t in words(sentence) & set(narration_wds)))


def _ok_shape(c, image_h, image_w=None):
    text = (c.get("text") or "").strip()
    lines = c.get("lines") or []
    if not (MIN_CHARS <= len(text) <= MAX_CHARS) or not (1 <= len(lines) <= MAX_LINES):
        return False
    for l in lines:
        if not all(isinstance(l.get(k), (int, float)) for k in ("x", "y", "width", "height")):
            return False
        if l["width"] <= 2 or l["height"] <= 2 or l["y"] < EDGE or l["y"] + l["height"] > image_h - EDGE:
            return False
        if l["x"] < EDGE or l["x"] + l["width"] > (image_w or IMAGE_W) - EDGE:     # 页面横向溢出：句子跑到截图外面
            return False
    return True


def rank(candidates, summary, image_h, narration="", title="", image_w=None):
    """候选句 → 按加权分从高到低的合格句子列表（同分时靠前的句子优先）。每项 {text, lines, score}。
    narration：本镜旁白（中文），句子必须和它对得上（数字或夹的英文词），并据此加分；没有旁白 → 一句都不挑。
    title：这件事的标题（中文），只用其中的数字给对上的句子加分。"""
    if not summary:
        return []
    texts = [re.sub(r"\s+", " ", c.get("text") or "").strip() for c in candidates or [] if isinstance(c, dict)]
    df = {}
    for t in set(texts):                       # 稀有度按整页（含不合格的句子）统计
        for term in numbers(t) | words(t):
            df[term] = df.get(term, 0) + 1
    n, nar_nums, title_nums = max(1, len(set(texts))), hint_numbers(narration), hint_numbers(title)
    nar_wds = narration_words(narration)
    if not (nar_nums or nar_wds):              # 旁白里既没数字也没英文词：没有对得上的依据，这一镜不划亮
        return []
    out, seen = [], set()
    for i, c in enumerate(candidates or []):
        if not isinstance(c, dict) or not _ok_shape(c, image_h, image_w):
            continue
        text = re.sub(r"\s+", " ", c["text"]).strip()
        if text in seen:
            continue
        seen.add(text)
        if not relevant(text, summary) or not anchored(text, nar_nums, nar_wds):
            continue
        w = round(weighted(text, summary, df, n, nar_nums, title_nums, nar_wds), 2)
        out.append((-w, i, {"text": text, "lines": c["lines"], "score": w, "dark": bool(c.get("dark"))}))
    out.sort(key=lambda t: (t[0], t[1]))
    return [t[2] for t in out]


def to_evidence(pick, pad_x=6, pad_y=2):
    """挑中的句子 → 分镜表里的 evidence 字段（行框四周留一点白，整句外接框 rect）。"""
    lines = [{"x": round(l["x"] - pad_x, 1), "y": round(l["y"] - pad_y, 1),
              "width": round(l["width"] + 2 * pad_x, 1), "height": round(l["height"] + 2 * pad_y, 1)}
             for l in pick["lines"]]
    x1 = min(l["x"] for l in lines); y1 = min(l["y"] for l in lines)
    x2 = max(l["x"] + l["width"] for l in lines); y2 = max(l["y"] + l["height"] for l in lines)
    return {"quote": pick["text"], "score": pick["score"], "lines": lines,
            "theme": "dark" if pick.get("dark") else "light",
            "rect": {"x": round(x1, 1), "y": round(y1, 1), "width": round(x2 - x1, 1), "height": round(y2 - y1, 1)}}


# 截图范围内的正文按句切开，每句给逐行矩形（文档坐标 = 从页顶截的整页图的像素坐标）。
# 只看叶子文本块（p / li / blockquote / 标题 / td / figcaption），跳过导航、页脚、隐藏元素。
SENTENCES_JS = r"""
(maxY) => {
  const BLOCKS = 'p, li, blockquote, h1, h2, h3, h4, td, figcaption, dd';
  const SKIP = 'nav, header, footer, aside, form, button, [role=navigation], [aria-hidden=true]';
  const out = [];
  const sx = window.scrollX, sy = window.scrollY;
  for (const el of document.querySelectorAll(BLOCKS)) {
    if (el.closest(SKIP) || el.querySelector(BLOCKS)) continue;
    const st = getComputedStyle(el);
    if (st.display === 'none' || st.visibility === 'hidden' || parseFloat(st.opacity) === 0) continue;
    const box = el.getBoundingClientRect();
    if (box.width < 50 || box.top + sy > maxY) continue;
    // 文字是浅色 → 深色页面（截图用 color_scheme=dark，不少站点会跟着变黑底）；划亮 / 淡化按这个换配色
    const rgb = (st.color.match(/[\d.]+/g) || [0, 0, 0]).map(Number);
    const dark = (0.2126 * rgb[0] + 0.7152 * rgb[1] + 0.0722 * rgb[2]) / 255 > 0.5;
    const walker = document.createTreeWalker(el, NodeFilter.SHOW_TEXT);
    const nodes = []; let text = '';
    while (walker.nextNode()) { nodes.push({n: walker.currentNode, start: text.length}); text += walker.currentNode.data; }
    if (text.trim().length < 20) continue;
    const locate = off => { for (let k = nodes.length - 1; k >= 0; k--) if (nodes[k].start <= off) return [nodes[k].n, off - nodes[k].start]; };
    // 句界：英文 . ! ? 后跟空白再跟大写 / 数字 / 引号（$1.8、3.5% 里的点不算）；中文 。！？ 直接算。
    // 缩写（U.S. / Inc. / Dr. / e.g. / 月份 Oct. 23）后面不断句。
    const cuts = [0];
    const bre = /[.!?]+["”’)\]]*(?=\s+["“‘(\[]?[A-Z0-9])|[。！？]+["”’)\]]*/g;
    let b;
    while ((b = bre.exec(text)) !== null) {
      const before = text.slice(Math.max(0, b.index - 6), b.index + 1);
      if (/(?:^|[\s(])(?:[A-Z]|[A-Z]\.[A-Z]|Mr|Ms|Mrs|Dr|St|Inc|Co|Corp|Ltd|vs|etc|e\.g|i\.e|No|Jan|Feb|Mar|Apr|Jun|Jul|Aug|Sep|Sept|Oct|Nov|Dec)\.$/.test(before)) continue;
      cuts.push(b.index + b[0].length);
    }
    cuts.push(text.length);
    for (let c = 0; c + 1 < cuts.length; c++) {
      const seg = text.slice(cuts[c], cuts[c + 1]);
      const lead = seg.length - seg.trimStart().length;
      const s = cuts[c] + lead, e = cuts[c] + seg.trimEnd().length;
      if (e - s < 20) continue;
      const [sn, so] = locate(s), [en, eo] = locate(e - 1);
      const r = document.createRange();
      try { r.setStart(sn, so); r.setEnd(en, Math.min(eo + 1, en.data.length)); } catch (err) { continue; }
      const raw = [...r.getClientRects()].filter(b => b.width > 2 && b.height > 2)
        .map(b => ({x: b.left + sx, y: b.top + sy, width: b.width, height: b.height}))
        .sort((a, b) => a.y - b.y || a.x - b.x);
      const lines = [];
      for (const b of raw) {            // 同一行被拆成多个框（加粗 / 链接）→ 合并
        const last = lines[lines.length - 1];
        if (last && Math.abs(last.y - b.y) < b.height / 2) {
          const x2 = Math.max(last.x + last.width, b.x + b.width), y2 = Math.max(last.y + last.height, b.y + b.height);
          last.x = Math.min(last.x, b.x); last.y = Math.min(last.y, b.y); last.width = x2 - last.x; last.height = y2 - last.y;
        } else lines.push({...b});
      }
      if (lines.length) out.push({text: text.slice(s, e), lines, dark});
    }
  }
  return out;
}
"""
