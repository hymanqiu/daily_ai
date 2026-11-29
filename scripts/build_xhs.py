#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
一手 AI 日报 · 小红书素材包（手动发布版）
══════════════════════════════════════════════════════════════════════════
从同一份 digest JSON 渲染一篇小红书图文笔记的素材：
  data/xhs_<slug>.md         标题（≤20 字）、正文、话题标签、发布清单；复制粘贴即可发
  output/xhs/<slug>/*.png    3:4 竖版图文卡（1080×1440）：封面 → 每个专题一张 → 我的判断 → 收尾
                             （output/ 被 git 忽略；图在本机生成，用 AirDrop / 数据线传到手机发）
**不调用任何小红书接口、不自动发帖**：小红书没有面向个人的官方发帖接口，第三方自动化脚本有封号风险，
所以只出素材，由作者在 App 里手动发。

诚实边界：只用 digest 已有的内容，不新增事实；未审核的 my_take 不进正文也不进卡片，只在 md 顶部单列给作者过目。
不放域名 / 链接：小红书对站外引流限流，卡片和正文里只留品牌名（订阅入口放在账号简介里）。

用法：
  python scripts/build_xhs.py data/digest_2026-10-04.json
  python scripts/build_xhs.py data/digest_...json --no-images      # 只出文案，不截图（没装 playwright 时）
  python scripts/build_xhs.py data/digest_...json --out-dir /path  # 图片目录（默认 output/xhs/<slug>）
依赖截图：playwright（本机 pip install playwright && python -m playwright install chromium），或本机 Google Chrome。
"""

import os
import re
import sys
import json
import html
import base64
import hashlib
import argparse

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE)
from digest_take import approved_take, draft_take  # noqa: E402
from issue_status import is_draft  # noqa: E402

TEMPLATE = os.path.join(ROOT, "templates", "card_xhs.html")
NEURON_PATH = os.path.join(ROOT, "assets", "neuron_accent.png")

TITLE_MAX = 20            # 小红书标题上限 20 字
BODY_MAX = 1000           # 正文上限 1000 字
MAX_THEME_CARDS = 5       # 封面 + 5 专题 + 判断 + 收尾 ≤ 8 张（平台上限 18，太长没人翻）
MAX_ITEMS_PER_CARD = 3
TAKE_LONG = 90            # 判断超过这么多字，卡片缩一档字号
TAKE_XLONG = 150          # 再缩一档

# 小红书账号人设「AI晨读」（2026-10-25 起，原「AI慢步者」；docs/private/小红书账号包装.md（作者本机，不入库））：账号名、合集名、口号只在小红书这边用，
# 和 brand.py 的栏目名「一手 AI 日报」（邮件 / 网站 / YouTube）脱钩
ACCOUNT_ZH = "AI晨读"
COLLECTION_ZH = "每日晨读"                                # 日报合集：正文结尾引导读者点它
# 订阅引导的口号（最后一页大字 / 小字，正文结尾、竖屏视频文案也用）；品牌总口号仍在 brand.py
OUTRO_TITLE_ZH = "一杯咖啡的时间，读懂今天的 AI"
OUTRO_PITCH_ZH = "每天替你读完一手信源"
OUTRO_CTA_ZH = f"关注 {ACCOUNT_ZH} 就行"
OUTRO_SUB_ZH = f"{OUTRO_PITCH_ZH}，{OUTRO_CTA_ZH}"      # 最后一页的小字
OUTRO_LINE_ZH = f"{OUTRO_TITLE_ZH}。{OUTRO_SUB_ZH}。"     # 一句话版（竖屏视频文案结尾）
# 发布文案（不是旁白）结尾的互动提问：评论是平台排序里权重最高的互动，账号数据平均每条只有 0.2 条评论（2026-11）。
# 视频旁白里不提问（作者 2026-11-09 定）；这句只在贴到平台的文案里。按 key 稳定轮换，同一条每次生成一样；不含链接 / 域名。
ENGAGE_RULES_ZH = (        # (关键词, 提问)：按这件事的内容挑一句对得上的，别让「泄露密码」配「你站哪一边」
    # 2026-11-09 视频号数据（12 条共 6 条评论）：抽象的价值判断没人答，能一个词回答的具体问题才有评论 → 都改成二选一 / 说一个
    (re.compile(r"漏洞|后门|泄露|泄漏|攻破|投毒|恶意|冒牌|窃取|诈骗|钓鱼|木马"), "你会定期检查自己项目 / 电脑的安全吗？会 / 不会，评论区回一个。"),
    (re.compile(r"融资|估值|上市|S-1|IPO|股价|收入|营收|盈利|亏损|收购"), "你觉得这个价格合理还是偏高？评论区选一个。"),
    (re.compile(r"开源|发布|上线|推出|新版|本地|免费|降价|工具|技能|模型"), "你会第一时间试试吗？会 / 不会，评论区回一个。"),
    (re.compile(r"禁令|禁止|监管|起诉|暂停|限制|政策"), "支持还是反对？评论区选一个。"),
)
ENGAGE_DEFAULT_ZH = ("你平时最常用哪个 AI 工具？评论区说一个。", "这件事对你的工作有影响吗？有 / 没有，评论区回一个。", "你还想看哪条新闻的解读？评论区留言。")


def engage_line(text):
    """text = 这条的标题 + 正文。按内容挑一句提问；都对不上就按文字稳定轮换（同一条每次一样）。"""
    t = str(text or "")
    for pat, q in ENGAGE_RULES_ZH:
        if pat.search(t):
            return q
    return ENGAGE_DEFAULT_ZH[sum(ord(c) for c in t) % len(ENGAGE_DEFAULT_ZH)]


# 每张卡的页眉：大字账号名 + 小字「合集 · 人设口号」（不再用 brand.py 的 NeuronX / 一手 AI 日报 / 品牌总口号）
HEADER_SUB_ZH = f"{COLLECTION_ZH} · 一手信息，早上五分钟读完"

BASE_TAGS = ["AI", "人工智能", "AI日报", "科技资讯", "AI工具"]
MAX_TAGS = 8

esc = html.escape
_TAGS_RE = re.compile(r"<[^>]+>")


def plain(text):
    """去掉行内标记（hl / hl-d / term 的 <span>）得纯文本。"""
    return re.sub(r"\s+", " ", _TAGS_RE.sub("", str(text or ""))).strip()


def dicts(seq):
    """只留字典项：digest 的列表字段里混进别的类型时跳过，不让整个素材包崩。"""
    return [x for x in (seq or []) if isinstance(x, dict)]


def good_themes(digest):
    """有标题的专题（封面计数、正文、卡片都用它，保证三处一致）。"""
    return [t for t in dicts(digest.get("themes")) if plain(t.get("title"))]


def date_disp(digest):
    raw = digest.get("date") or ""
    m = re.match(r"^\d{4}-(\d{2})-(\d{2})", raw)
    return f"{int(m.group(1))}月{int(m.group(2))}日" if m else raw


def slug_of(digest):
    return digest["date"] + (f"_{digest['edition']}" if digest.get("edition") else "")


def _title_prefix(digest):
    m, d = (digest["date"].split("-") + ["", ""])[1:3]
    return f"{int(m)}.{int(d)} AI日报｜" if m.isdigit() and d.isdigit() else "AI日报｜"


def make_title(digest):
    """笔记标题：「M.D AI 日报｜<第一个专题名>」，超 20 字就去掉前缀，仍超就在标点处截断并告警。
    返回 (title, warning|'')。专题名由日报生成，作者应在发布前自己再润色一遍。"""
    themes = good_themes(digest)
    core = plain(themes[0]["title"]) if themes else plain(digest.get("headline"))
    prefix = _title_prefix(digest)
    for cand in (prefix + core, core):
        if len(cand) <= TITLE_MAX:
            return cand, ""
    cut = core[:TITLE_MAX]
    for p in "，、：；,":
        i = cut.rfind(p)
        if i >= 8:
            cut = cut[:i]
            break
    return cut, f"标题超过 {TITLE_MAX} 字，已截成「{cut}」，请自己改一句"


TITLE_CANDIDATES_MAX = 6
# 只按中文的句内标点拆：顿号「、」分的是并列名称（Claude、ChatGPT、Gemini），英文逗号 / 冒号可能在数字里（1,000），拆开都是碎片
_CLAUSE_SPLIT = re.compile(r"[，。；：！？]")


def title_candidates(digest):
    """标题备选：只从日报已有的文字里取（大标题的分句、各专题名），不新增任何说法。
    每条按「带日期前缀 → 去掉前缀」的顺序挑第一个 ≤20 字的；装不下的不列。第一条永远是默认标题。
    返回 [{"text", "len", "from"}]。"""
    default, _warn = make_title(digest)
    prefix = _title_prefix(digest)
    out, seen = [{"text": default, "len": len(default), "from": "默认"}], {default}

    def add(core, label):
        core = (core or "").strip()
        if len(core) < 4:
            return
        for cand in (prefix + core, core):
            if len(cand) <= TITLE_MAX:
                break
        else:
            return
        if cand not in seen and core not in {c["text"] for c in out} and len(out) < TITLE_CANDIDATES_MAX:
            seen.add(cand)
            out.append({"text": cand, "len": len(cand), "from": label})

    clauses = [c.strip() for c in _CLAUSE_SPLIT.split(plain(digest.get("headline")))]
    clauses = [c for c in clauses if c]
    if len(clauses) > 1:               # 大标题通常是「谁做了什么，另一件事」：前半句往往最像钩子
        add(clauses[0], "大标题前半句")
        add(clauses[1], "大标题后半句")
    for i, t in enumerate(good_themes(digest)[:MAX_THEME_CARDS], 1):
        add(plain(t.get("title")), f"专题 {i}")
    return out


def hashtags(digest):
    tags = list(BASE_TAGS)
    for k in dicts(digest.get("keywords")):
        t = re.sub(r"[\s#]+", "", plain(k.get("term")))
        if 2 <= len(t) <= 10 and t not in tags:
            tags.append(t)
    return tags[:MAX_TAGS]


def build_body(digest):
    """正文：速读 + 每专题一行 + 已审核的判断 + 收尾。返回 (正文, [警告])。"""
    warns = []
    lines = [plain(digest.get("tldr"))] if plain(digest.get("tldr")) else []
    themes = good_themes(digest)
    if themes:
        lines.append("")
        for t in themes[:MAX_THEME_CARDS]:
            lead = plain(t.get("lead"))
            lines.append(f"{plain(t.get('emoji')) or '•'} {plain(t['title'])}" + (f"：{lead}" if lead else ""))
    take = approved_take(digest, "zh")
    if take:
        lines += ["", f"💬 我的判断：{take}"]
    lines += ["", f"{OUTRO_TITLE_ZH}。点合集「{COLLECTION_ZH}」，每天一期。",
              "内容为公开信息梳理，不构成投资或使用建议。"]
    body = "\n".join(lines).lstrip("\n")
    # 话题标签是发布时接在正文末尾的，也占字数
    total = len(body) + len(" ".join(f"#{t}" for t in hashtags(digest))) + 1
    if total > BODY_MAX:
        warns.append(f"正文 {len(body)} 字 + 话题标签，合计 {total} 字，超过小红书 {BODY_MAX} 字上限，发布前需要删一些")
    return body, warns


# ─────────────────────────────────────────────────────────
# 卡片
# ─────────────────────────────────────────────────────────
def _cls(text, n):
    return "long" if len(text) > n else ""


def cover_body(digest):
    title = plain(digest.get("headline"))
    n_themes = min(len(good_themes(digest)), MAX_THEME_CARDS)
    return (f'<div class="date">{esc(date_disp(digest))}</div><div class="bar"></div>'
            f'<div class="title {_cls(title, 26)}">{esc(title)}</div>'
            f'<div class="hint">左滑看今天的 {n_themes} 个专题 →</div>')


def theme_body(t):
    title = plain(t.get("title"))
    lead = plain(t.get("lead"))
    items = [it for it in dicts(t.get("items")) if plain(it.get("title"))]
    rows = "".join(
        f'<div class="item"><span class="tag">{esc(plain(it.get("tag")) or "消息")}</span>'
        f'<span class="it">{esc(plain(it["title"]))}</span></div>'
        for it in items[:MAX_ITEMS_PER_CARD])
    more = (f'<div class="more">…另有 {len(items) - MAX_ITEMS_PER_CARD} 条，见完整日报</div>'
            if len(items) > MAX_ITEMS_PER_CARD else "")
    return (f'<div class="emoji">{esc(plain(t.get("emoji")))}</div>'
            f'<div class="title {_cls(title, 16)}">{esc(title)}</div>'
            + (f'<div class="lead">{esc(lead)}</div>' if lead else "")
            + f'<div class="items">{rows}</div>{more}')


def _take_cls(text):
    return "xlong" if len(text) > TAKE_XLONG else ("long" if len(text) > TAKE_LONG else "")


def take_body(text):
    return (f'<div class="kick">我的判断</div><div class="quote {_take_cls(text)}">{esc(text)}</div>'
            f'<div class="sign">— {esc(ACCOUNT_ZH)}</div>')


def outro_body():
    return (f'<div class="title">{esc(OUTRO_TITLE_ZH)}</div>'
            f'<div class="lead">{esc(OUTRO_SUB_ZH)}</div>')


def card_specs(digest):
    """返回 [(文件名, kind, body_html)]，顺序即发布顺序。"""
    specs = [("01_cover.png", "cover", cover_body(digest))]
    for i, t in enumerate(good_themes(digest)[:MAX_THEME_CARDS], 1):
        specs.append((f"{len(specs) + 1:02d}_theme{i}.png", "theme", theme_body(t)))
    take = approved_take(digest, "zh")
    if take:
        specs.append((f"{len(specs) + 1:02d}_take.png", "take", take_body(take)))
    specs.append((f"{len(specs) + 1:02d}_outro.png", "outro", outro_body()))
    return specs


def _neuron_uri():
    if not os.path.exists(NEURON_PATH):
        return ""
    with open(NEURON_PATH, "rb") as f:
        return "data:image/png;base64," + base64.b64encode(f.read()).decode("ascii")


def fill_card(tpl, kind, body, page, total, neuron_uri):
    return (tpl.replace("{{KIND}}", kind)
               .replace("{{NEURON}}", neuron_uri)
               .replace("{{BRAND}}", esc(ACCOUNT_ZH))
               .replace("{{SUB}}", esc(HEADER_SUB_ZH))
               .replace("{{PAGE}}", f"{page}/{total}")
               .replace("{{FOOT}}", "" if kind == "outro" else esc("公开信息梳理 · 不构成建议"))
               .replace("{{BODY}}", body))


def content_key(digest):
    """这一期的卡片内容指纹：按最终截图用的整页 HTML 算（模板、神经元图、页眉 / 页脚、每张卡的内容都在里面），
    变了就要重新出图，没变就复用上次的图。"""
    h = hashlib.sha1()
    with open(TEMPLATE, encoding="utf-8") as f:
        tpl = f.read()
    neuron = _neuron_uri()
    specs = card_specs(digest)
    for i, (fname, kind, body) in enumerate(specs, 1):
        h.update(f"\0{fname}\0".encode("utf-8"))
        h.update(fill_card(tpl, kind, body, i, len(specs), neuron).encode("utf-8"))
    return h.hexdigest()[:12]


def build_pack(digest):
    """一期的小红书文字素材（命令行和编辑台共用）：标题 / 正文 / 话题 / 告警 / 卡片清单 / 内容指纹。"""
    if not good_themes(digest):      # 没有专题就没有可发的内容（命令行同样拒绝）
        return {"title": "", "titles": [], "body": "", "tags": [], "warns": ["这一期没有专题（themes），出不了小红书素材"],
                "draft": is_draft(digest), "take_ok": False, "draft_take": "", "cards": [], "key": "",
                "title_max": TITLE_MAX, "body_max": BODY_MAX}
    title, title_warn = make_title(digest)
    body, body_warns = build_body(digest)
    return {"title": title, "titles": title_candidates(digest), "body": body, "tags": hashtags(digest),
            "warns": ([title_warn] if title_warn else []) + body_warns,
            "draft": is_draft(digest), "take_ok": bool(approved_take(digest, "zh")),
            "draft_take": draft_take(digest, "zh"),
            "cards": [{"name": n, "kind": k} for n, k, _b in card_specs(digest)],
            "key": content_key(digest), "title_max": TITLE_MAX, "body_max": BODY_MAX}


# 卡片文字是否被行数截断 / 超出版面：返回有问题的元素类名。判断「我的判断」这种不能被截断的话尤其有用。
_OVERFLOW_JS = """() => {
  const bad = [];
  for (const el of document.querySelectorAll('.title,.lead,.it,.quote')) {
    if (el.scrollHeight > el.clientHeight + 1) bad.push(el.className.split(' ')[0]);
  }
  const box = document.querySelector('.body').getBoundingClientRect();
  for (const el of document.querySelector('.body').children) {
    const r = el.getBoundingClientRect();
    if (r.bottom > box.bottom + 1 || r.top < box.top - 1) { bad.push('body'); break; }
  }
  return bad;
}"""
_OVERFLOW_NAME = {"title": "标题", "lead": "导语", "it": "条目标题", "quote": "判断", "body": "整体内容"}

_CARD_FILE = re.compile(r"^\d{2}_(cover|theme\d+|take|outro)\.png$")


def _clear_old_cards(out_dir):
    """重跑前清掉上次的卡片：判断审核前后张数不同，编号会错位，旧图留着会被误传。只删我们自己命名的图。"""
    if os.path.isdir(out_dir):
        for n in os.listdir(out_dir):
            if _CARD_FILE.match(n):
                os.remove(os.path.join(out_dir, n))


def render_images(digest, out_dir):
    """截图。优先 playwright 自带 chromium，没有就回退本机 Google Chrome。
    返回 (文件名列表, 警告列表)；警告里是「某张卡的文字被截断 / 溢出」。"""
    from playwright.sync_api import sync_playwright

    with open(TEMPLATE, encoding="utf-8") as f:
        tpl = f.read()
    specs = card_specs(digest)
    neuron = _neuron_uri()
    os.makedirs(out_dir, exist_ok=True)
    _clear_old_cards(out_dir)
    done, warns = [], []

    def _run(launch):
        with sync_playwright() as p:
            browser = launch(p)
            try:
                for i, (fname, kind, body) in enumerate(specs, 1):
                    page = browser.new_page(viewport={"width": 1080, "height": 1440}, device_scale_factor=1)
                    try:
                        page.set_content(fill_card(tpl, kind, body, i, len(specs), neuron),
                                         wait_until="load", timeout=20000)
                        # 字体只是「等好看」：离线 / 被墙时 4 秒后照常截图（有系统字体兜底）
                        page.evaluate("() => Promise.race([document.fonts.ready, new Promise(r => setTimeout(r, 4000))])")
                    except Exception as e:
                        print(f"提示：{fname} 等字体超时，按现状截图（{e}）", file=sys.stderr)
                    bad = sorted(set(page.evaluate(_OVERFLOW_JS)))
                    if bad:
                        warns.append(f"{fname}：{'、'.join(_OVERFLOW_NAME.get(b, b) for b in bad)}被截断或超出版面，"
                                     "请缩短对应文字后重新生成")
                    page.locator(".stage").screenshot(path=os.path.join(out_dir, fname))
                    done.append(fname)
                    page.close()
            finally:
                browser.close()

    try:
        _run(lambda p: p.chromium.launch())
    except Exception:
        done.clear()
        warns.clear()
        _run(lambda p: p.chromium.launch(channel="chrome"))   # 回退本机 Chrome
    return done, warns


# ─────────────────────────────────────────────────────────
# Markdown 草稿
# ─────────────────────────────────────────────────────────
def render_markdown(digest, title, warns, body, tags, images, img_dir, titles=()):
    slug = slug_of(digest)
    out = [f"# 小红书草稿 · {slug}", ""]
    if is_draft(digest):
        out += ["> ⚠️ 本期还是**草稿**（没发布）。内容还没过你的眼，先在编辑台审核、发布，再发小红书。", ""]
    if not approved_take(digest, "zh"):
        draft = draft_take(digest, "zh")
        out += ["> ⚠️ 本期「我的判断」**没有审核通过（或为空 / 过长）**，所以没有放进正文和卡片。"
                + (f"草稿如下，审核后重新生成即可：\n> {draft}" if draft else "（也没有草稿。）"), ""]
    if warns:
        out += ["## ⚠️ 发布前处理", ""] + [f"- {w}" for w in warns] + [""]
    out += ["## 标题（≤20 字）", "", "```", title, "```", f"（{len(title)} 字）", ""]
    alts = [t for t in titles if t["text"] != title]
    if alts:      # 只来自日报已有的文字，不新增说法；更像钩子的往往是大标题的前半句
        out += ["标题备选：", ""] + [f"- `{t['text']}`（{t['len']} 字 · {t['from']}）" for t in alts] + [""]
    out += [
            "## 正文", "", "```", body, "```", f"（{len(body)} 字 / 上限 {BODY_MAX}，话题标签另占字数）", "",
            "## 话题标签（发布时在正文末尾输入 # 逐个选）", "", "```", " ".join(f"#{t}" for t in tags), "```", ""]
    out += ["## 图片（按顺序上传，3:4）", ""]
    if images:
        out += [f"目录：`{img_dir}`", ""] + [f"{i}. {n}" for i, n in enumerate(images, 1)]
    else:
        out += ["（这次没有截图：用了 `--no-images`、没装 playwright 或截图失败。处理后重新跑一遍即可。）"]
    out += ["", "## 发布清单", "",
            "- [ ] 标题读一遍，改成自己的话",
            "- [ ] 图片按顺序传到手机（AirDrop），封面放第一张",
            "- [ ] 正文里没有链接 / 域名 / 微信号（站外引流会被限流）",
            "- [ ] 话题标签选 3~6 个",
            f"- [ ] 加进合集「{COLLECTION_ZH}」",
            "- [ ] 发布后 24 小时回来看：点赞、收藏、涨粉，记到 `docs/进度与计划.md` 的小红书一节", ""]
    return "\n".join(out)


def main():
    ap = argparse.ArgumentParser(description="生成小红书图文素材包（手动发布）")
    ap.add_argument("digest_path")
    ap.add_argument("--no-images", action="store_true", help="只出文案，不截图")
    ap.add_argument("--out", help="文案路径（默认 data/xhs_<slug>.md）")
    ap.add_argument("--out-dir", help="图片目录（默认 output/xhs/<slug>）")
    args = ap.parse_args()

    with open(args.digest_path, encoding="utf-8") as f:
        digest = json.load(f)
    if not isinstance(digest, dict) or not digest.get("date"):
        print("错误：digest 缺少 date", file=sys.stderr)
        return 1
    if not good_themes(digest):
        print("错误：digest 没有专题（themes），出不了小红书素材", file=sys.stderr)
        return 1

    slug = slug_of(digest)
    pack = build_pack(digest)
    title, body, tags, warns = pack["title"], pack["body"], pack["tags"], list(pack["warns"])
    img_dir = args.out_dir or os.path.join(ROOT, "output", "xhs", slug)

    images = []
    if not args.no_images:
        try:
            images, render_warns = render_images(digest, img_dir)
            warns += render_warns
        except ImportError:
            print("警告：未安装 playwright，只出文案。安装：pip install playwright && "
                  "python -m playwright install chromium，或加 --no-images。", file=sys.stderr)
        except Exception as e:
            print(f"警告：截图失败，只出文案（{e}）", file=sys.stderr)

    out = args.out or os.path.join(ROOT, "data", f"xhs_{slug}.md")
    os.makedirs(os.path.dirname(os.path.abspath(out)), exist_ok=True)
    with open(out, "w", encoding="utf-8") as f:
        f.write(render_markdown(digest, title, warns, body, tags, images,
                                os.path.relpath(img_dir, ROOT) if img_dir.startswith(ROOT) else img_dir,
                                titles=pack["titles"]))
    print(f"✓ 小红书文案：{out} · 标题 {len(title)} 字 · 正文 {len(body)} 字 · {len(images)} 张图")
    if is_draft(digest):
        print("  ⚠️ 本期还是草稿（没发布），先审核发布再发小红书", file=sys.stderr)
    for w in warns:
        print(f"  ⚠️ {w}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
