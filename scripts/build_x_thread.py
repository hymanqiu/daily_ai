#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
AI内参日报 · X（Twitter）thread 草稿生成器 —— 手动发布版（中文为主，英文可选）
══════════════════════════════════════════════════════════════════════════
从同一份 digest JSON 渲染一条 thread，写到 data/x_thread_<slug>.md：每条推文一个代码块，
逐条标出加权字数，复制粘贴即可发。主力读者是中文读者，所以默认出**中文** thread（用 headline /
themes[].title / my_take.zh）；要英文版用 --lang en，两份都要用 --lang both（英文另存
data/x_thread_<slug>.en.md，取 headline_en / title_en / my_take.en）。
**不调用 X API、不自动发帖**——先手动发，看清内容与反应再决定要不要自动化。

thread 结构（最多 9 条，全部 ≤ 280 加权字符；中文一个字算 2，所以一条约 140 字）：
  1  钩子：标题 + 「今日 AI」                      ← 配图：附当天宽封面（路径见文件头）
  2  我的判断（仅当 my_take 已审核 approved:true；过长按句拆成多条；仅当「单句」就超长才硬截断并告警）
  3… 每个专题一条：emoji + 专题名 + 一句看点 + 条目标题（装得下的才放，不截断标题）
  末  收尾：完整日报链接（外链放最后一条，X 对正文外链有降权）+ 订阅入口

诚实边界：只用 digest 已有的内容，不新增事实；未审核的 my_take 草稿**不会**进 thread，
只会在文件顶部单列出来给你过目。英文版在没有英文内容（无 headline_en）时不生成。

字数按 X 的加权规则估算：拉丁字符 1、CJK/emoji 等 2、链接固定 23。个别边角字符可能与 X
实际计数有出入，所以每条留了几个字符的余量（SAFE_LIMIT）。

用法：
  SITE_BASE_URL=https://ai.example.com python scripts/build_x_thread.py data/digest_2026-10-01.json
  SUBSCRIBE_URL=https://…           # 可选：收尾推文里放订阅链接（否则放 RSS 链接）
  python scripts/build_x_thread.py data/digest_...json --lang both     # zh（默认）/ en / both；也可设 X_THREAD_LANG
  python scripts/build_x_thread.py data/digest_...json --out /path/to/thread.md   # 仅单语言时可用
"""

import os
import re
import sys
import json
import argparse

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE)
from digest_take import approved_take, draft_take, is_approved  # noqa: E402

X_LIMIT = 280
SAFE_LIMIT = 275           # 留余量：我们的估算与 X 实际计数在边角字符上可能差几个
URL_WEIGHT = 23            # X 把任何链接都按 23 计
MAX_THEME_TWEETS = 5
HL_TAGS = re.compile(r"<[^>]+>")
URL_RE = re.compile(r"https?://\S+")

LANGS = ("zh", "en")
T = {
    "zh": {"today": "今日 AI：{n} 条消息，{m} 个专题 🧵", "take": "我的判断：", "label": "中文",
           "full": "完整日报，每条都附原文链接：", "sub": "每天收到：", "rss": "RSS：",
           "need_base": "<设置 SITE_BASE_URL 后这里会填上链接>"},
    "en": {"today": "Today in AI: {n} stories across {m} themes 🧵", "take": "My take: ", "label": "English",
           "full": "Full issue — every item links to its original source:", "sub": "Get it daily: ", "rss": "RSS: ",
           "need_base": "<set SITE_BASE_URL to fill the link>"},
}
# 断句：英文句末要跟空白才算；中文句号后直接断，但不在连续句末标点之间、也不在收尾引号/括号之前断
_CLOSERS = "”’」』）)"
SENT_SPLIT = re.compile(rf"(?<=[.!?])\s+|(?<=[。！？])(?![。！？{_CLOSERS}])|(?<=[。！？][{_CLOSERS}])(?![{_CLOSERS}])")
CJK_RE = re.compile(r"[\u2e80-\u9fff\uf900-\ufaff\uff00-\uffef]")

# twitter-text：这些码点区间权重 1，其余（CJK、emoji…）权重 2
_W1 = ((0, 4351), (8192, 8205), (8208, 8223), (8242, 8247))


def plain(text):
    return " ".join(HL_TAGS.sub("", str(text or "")).split())


def x_len(text):
    """估算 X 加权字符数（链接固定 23）。"""
    n, pos = 0, 0
    for m in URL_RE.finditer(text):
        n += _count(text[pos:m.start()]) + URL_WEIGHT
        pos = m.end()
    return n + _count(text[pos:])


def _count(s):
    return sum(1 if any(a <= ord(c) <= b for a, b in _W1) else 2 for c in s)


def truncate(text, limit=SAFE_LIMIT):
    """截断到加权长度 ≤ limit，末尾加 …（只用于我们自己写的钩子/看点，不用于作者的判断）。

    英文按词截；含中文的没有空格可依，按字截（按加权长度算，一个汉字占 2）。
    """
    text = text.strip()
    if x_len(text) <= limit:
        return text
    out = ""
    for piece in (text if CJK_RE.search(text) else re.findall(r"\S+\s*", text)):
        if x_len((out + piece).rstrip() + "…") > limit:
            break
        out += piece
    return (out or text[: max(1, (limit - 2) // 2)]).rstrip(" ,;:—-，、；：") + "…"


def first_sentence(text):
    return SENT_SPLIT.split(text.strip(), maxsplit=1)[0]


def split_by_sentence(text, limit, prefix=""):
    """把一段话按句子贪心装进若干条 ≤ limit 的推文；单句超长则硬截断并返回告警。"""
    sentences = [x for x in SENT_SPLIT.split(text.strip()) if x]
    tweets, warns, cur = [], [], prefix
    for s in sentences:
        # 只有英文句末的断点吃掉了空白，要补回一个空格；中文断点没吃掉任何字符，原样相接
        glue = " " if cur != prefix and cur[-1:] in (".", "!", "?") else ""
        cand = cur + glue + s
        if x_len(cand) <= limit:
            cur = cand
            continue
        if cur.strip() and cur != prefix:
            tweets.append(cur.strip())
            cur = ""
        if x_len(s) > limit:
            warns.append(f"一句话超过 {limit} 字被硬截断：{s[:40]}…")
            s = truncate(s, limit)
        cur = s
    if cur.strip():
        tweets.append(cur.strip())
    return tweets, warns


def theme_tweet(t, lang="zh"):
    """一个专题 → 一条推文：emoji + 专题名 + 一句看点 + 装得下的条目标题。"""
    en = lang == "en"
    title = plain((t.get("title_en") if en else "") or t.get("title"))
    head = f"{t.get('emoji', '•')} {title}"
    lead = plain(t.get("lead_en" if en else "lead"))
    if not lead:                       # 没有 lead 就取解读的第一句（去掉「🔍 Analysis:」/「🔍 深度解读：」前缀）
        lead = first_sentence(re.sub(r"^\W*(Analysis|深度解读)[:：]\s*", "",
                                     plain(t.get("analysis_en" if en else "analysis")), flags=re.I))
    text = head
    if lead:
        text = head + "\n\n" + truncate(lead, SAFE_LIMIT - x_len(head) - 2)
    for it in t.get("items", []):
        it_title = plain((it.get("title_en") if en else "") or it.get("title"))
        if not it_title:
            continue
        cand = f"{text}\n• {it_title}"
        if x_len(cand) <= SAFE_LIMIT:    # 装不下就整条跳过，不截断标题
            text = cand
    return text


def build_thread(digest, site_base="", subscribe_url="", lang="zh"):
    """返回 (tweets: list[str], warnings: list[str])。lang: 'zh'（默认）| 'en'。"""
    warns, en, tx = [], lang == "en", T[lang]
    slug = digest["date"] + (f"_{digest['edition']}" if digest.get("edition") else "")
    n_items = sum(len(t.get("items", [])) for t in digest.get("themes", []))
    n_themes = len([t for t in digest.get("themes", []) if t.get("items")])

    # 1 钩子
    headline = plain(digest.get("headline_en" if en else "headline"))
    tail = "\n\n" + tx["today"].format(n=n_items, m=n_themes)
    tweets = [truncate(headline, SAFE_LIMIT - x_len(tail)) + tail]

    # 2 我的判断（仅已审核；过长按句拆分；单句超长才硬截断并写进 warns）
    take = approved_take(digest, lang)
    if take:
        parts, w = split_by_sentence(take, SAFE_LIMIT, prefix=tx["take"])
        tweets.extend(parts)
        warns.extend(w)

    # 3… 专题
    themes = [t for t in digest.get("themes", []) if t.get("items")]
    if len(themes) > MAX_THEME_TWEETS:
        warns.append(f"共 {len(themes)} 个专题，thread 只放前 {MAX_THEME_TWEETS} 个（按重要性排序）。")
    for t in themes[:MAX_THEME_TWEETS]:
        if en and not (t.get("title_en") or "").strip():
            warns.append(f"专题「{t.get('title', '?')}」缺 title_en，已回退中文——发布前请改成英文。")
        tweets.append(theme_tweet(t, lang))

    # 末 收尾：外链放最后一条
    if site_base:
        link = f"{site_base.rstrip('/')}/digests/digest_{slug}{'.en' if en else ''}.html"
    else:
        link = tx["need_base"]
        warns.append("未设置 SITE_BASE_URL，收尾推文里的链接是占位符。")
    closing = f"{tx['full']}\n{link}"
    if subscribe_url:
        closing += f"\n\n{tx['sub']}{subscribe_url}"
    elif site_base:
        closing += f"\n\n{tx['rss']}{site_base.rstrip('/')}/feed{'.en' if en else ''}.xml"
    tweets.append(closing)

    for i, tw in enumerate(tweets, 1):
        if x_len(tw) > X_LIMIT:
            warns.append(f"第 {i} 条估算 {x_len(tw)} 字 > {X_LIMIT}，发布前请手动缩短。")
    return tweets, warns


def render_markdown(digest, tweets, warns, site_base, lang="zh"):
    slug = digest["date"] + (f"_{digest['edition']}" if digest.get("edition") else "")
    wx = digest.get("wechat") or {}
    cover_rel = wx.get("cover_wide") or ""
    cover = (f"{site_base.rstrip('/')}/{cover_rel}" if site_base and cover_rel
             else (f"site/{cover_rel}" if cover_rel else "（本期没有封面图）"))
    lines = [f"# X thread 草稿 · {slug}（{T[lang]['label']}）", "",
             "> **手动发布**：逐条复制下面的代码块；发完回复链自己串起来即可。本文件由 "
             "`scripts/build_x_thread.py` 生成，未调用 X API。", "",
             f"- **第 1 条配图**：{cover}",
             f"- **共 {len(tweets)} 条**；每条估算加权字数见各标题（上限 {X_LIMIT}）",
             "- 发之前通读一遍：这是 AI 改写的内容，每条以原文为准；外链只放在最后一条。"]
    if is_approved(digest) and approved_take(digest, lang):
        lines.append("- **我的判断**：✅ 已审核，已写入 thread。")
    elif is_approved(digest):
        lines.append(f"- **我的判断**：⚠️ 已设 approved:true，但 `{lang}` 为空或过长，**没有**进入 thread——请补上。")
    else:
        lines.append("- **我的判断**：⚠️ 未审核（approved ≠ true），**没有**进入 thread。")
    if warns:
        lines += ["", "## ⚠️ 需要你留意"] + [f"- {w}" for w in warns]

    zh, en = draft_take(digest, "zh"), draft_take(digest, "en")
    if (zh or en) and not is_approved(digest):
        lines += ["", "## 我的判断 · 草稿（AI 起草，**未审核**，不在下面的 thread 里）",
                  f"- 中文：{zh or '—'}", f"- English：{en or '—'}", "",
                  "审核：Actions →「审核『我的判断』（填表，手机可用）」→ Run workflow，文字留空 = 保留上面的草稿，"
                  "操作选「批准并发布」；本文件会连同网页、微信版一起更新。"
                  f"（也可以手改 `data/digest_{digest['date']}.json` 的 `my_take` 后触发「重新发布」工作流。）"]

    lines += ["", "## Thread"]
    for i, tw in enumerate(tweets, 1):
        lines += ["", f"### {i}/{len(tweets)} · {x_len(tw)}/{X_LIMIT}", "```text", tw, "```"]
    return "\n".join(lines) + "\n"


def main():
    ap = argparse.ArgumentParser(description="生成 X thread 草稿（手动发布；默认中文）")
    ap.add_argument("digest_path")
    env_lang = (os.environ.get("X_THREAD_LANG") or "").strip().lower()
    if env_lang and env_lang not in LANGS + ("both",):     # 仓库变量写错不该让 thread 整个没了
        print(f"X_THREAD_LANG={env_lang!r} 不认识（可用 zh / en / both）→ 按 zh 处理。", file=sys.stderr)
        env_lang = ""
    ap.add_argument("--lang", choices=LANGS + ("both",), default=env_lang or "zh",
                    help="zh（默认）/ en / both；也可用环境变量 X_THREAD_LANG")
    ap.add_argument("--out", help="输出路径（默认 data/x_thread_<slug>.md；英文版为 .en.md）。--lang both 时不可用")
    args = ap.parse_args()
    langs = LANGS if args.lang == "both" else (args.lang,)
    if args.out and len(langs) > 1:
        ap.error("--out 只能配合单一语言使用（--lang zh 或 --lang en）")

    with open(args.digest_path, encoding="utf-8") as f:
        digest = json.load(f)
    if not digest.get("date"):
        print("错误：digest 缺少 date", file=sys.stderr)
        return 1

    site_base = (os.environ.get("SITE_BASE_URL") or "").strip()
    sub = (os.environ.get("SUBSCRIBE_URL") or "").strip()
    sub = sub if re.match(r"^https?://", sub, re.I) else ""
    slug = digest["date"] + (f"_{digest['edition']}" if digest.get("edition") else "")

    for lang in langs:
        if lang == "en" and not (digest.get("headline_en") or "").strip():
            print("本期没有英文版（headline_en 为空）→ 不生成英文 X thread。", file=sys.stderr)
            continue
        tweets, warns = build_thread(digest, site_base, sub, lang)
        out = args.out or os.path.join(ROOT, "data", f"x_thread_{slug}{'.en' if lang == 'en' else ''}.md")
        os.makedirs(os.path.dirname(os.path.abspath(out)), exist_ok=True)
        with open(out, "w", encoding="utf-8") as f:
            f.write(render_markdown(digest, tweets, warns, site_base, lang))
        print(f"✓ X thread 草稿（{T[lang]['label']}）：{out} · {len(tweets)} 条"
              + (f" · ⚠️ {len(warns)} 条提示" if warns else ""))
        for w in warns:
            print(f"  ⚠️ {w}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
