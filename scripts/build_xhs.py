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
import argparse

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE)
import brand as B  # noqa: E402
from digest_take import approved_take, draft_take, is_approved  # noqa: E402

TEMPLATE = os.path.join(ROOT, "templates", "card_xhs.html")
NEURON_PATH = os.path.join(ROOT, "assets", "neuron_accent.png")

TITLE_MAX = 20            # 小红书标题上限 20 字
BODY_MAX = 1000           # 正文上限 1000 字
MAX_THEME_CARDS = 5       # 封面 + 5 专题 + 判断 + 收尾 ≤ 8 张（平台上限 18，太长没人翻）
MAX_ITEMS_PER_CARD = 3
TAKE_LONG = 90            # 判断超过这么多字，卡片缩一档字号

BASE_TAGS = ["AI", "人工智能", "AI日报", "科技资讯", "AI工具"]
MAX_TAGS = 8

esc = html.escape
_TAGS_RE = re.compile(r"<[^>]+>")


def plain(text):
    """去掉行内标记（hl / hl-d / term 的 <span>）得纯文本。"""
    return re.sub(r"\s+", " ", _TAGS_RE.sub("", str(text or ""))).strip()


def date_disp(digest):
    raw = digest.get("date") or ""
    m = re.match(r"^\d{4}-(\d{2})-(\d{2})", raw)
    return f"{int(m.group(1))}月{int(m.group(2))}日" if m else raw


def slug_of(digest):
    return digest["date"] + (f"_{digest['edition']}" if digest.get("edition") else "")


def make_title(digest):
    """笔记标题：「M.D AI 日报｜<第一个专题名>」，超 20 字就去掉前缀，仍超就在标点处截断并告警。
    返回 (title, warning|'')。专题名由日报生成，作者应在发布前自己再润色一遍。"""
    themes = [t for t in digest.get("themes") or [] if plain(t.get("title"))]
    core = plain(themes[0]["title"]) if themes else plain(digest.get("headline"))
    m, d = (digest["date"].split("-") + ["", ""])[1:3]
    prefix = f"{int(m)}.{int(d)} AI日报｜" if m.isdigit() and d.isdigit() else "AI日报｜"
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


def hashtags(digest):
    tags = list(BASE_TAGS)
    for k in digest.get("keywords") or []:
        t = re.sub(r"[\s#]+", "", plain(k.get("term")))
        if 2 <= len(t) <= 10 and t not in tags:
            tags.append(t)
    return tags[:MAX_TAGS]


def build_body(digest):
    """正文：速读 + 每专题一行 + 已审核的判断 + 收尾。返回 (正文, [警告])。"""
    warns = []
    lines = [plain(digest.get("tldr"))]
    themes = [t for t in digest.get("themes") or [] if plain(t.get("title"))]
    if themes:
        lines.append("")
        for t in themes[:MAX_THEME_CARDS]:
            lead = plain(t.get("lead"))
            lines.append(f"{t.get('emoji', '•')} {plain(t['title'])}" + (f"：{lead}" if lead else ""))
    take = approved_take(digest, "zh")
    if take:
        lines += ["", f"💬 我的判断：{take}"]
    lines += ["", f"每天一手 AI 信息，不必每条都追。关注 {B.BRAND_ZH}，{B.TAGLINE_ZH}。",
              "内容为公开信息梳理，不构成投资或使用建议。"]
    body = "\n".join(lines)
    if len(body) > BODY_MAX:
        warns.append(f"正文 {len(body)} 字，超过小红书 {BODY_MAX} 字上限，发布前需要删一些")
    return body, warns


# ─────────────────────────────────────────────────────────
# 卡片
# ─────────────────────────────────────────────────────────
def _cls(text, n):
    return "long" if len(text) > n else ""


def cover_body(digest):
    title = plain(digest.get("headline"))
    return (f'<div class="date">{esc(date_disp(digest))}</div><div class="bar"></div>'
            f'<div class="title {_cls(title, 26)}">{esc(title)}</div>'
            f'<div class="hint">左滑看今天的 {min(len([t for t in digest.get("themes") or []]), MAX_THEME_CARDS)} 个专题 →</div>')


def theme_body(t):
    title = plain(t.get("title"))
    lead = plain(t.get("lead"))
    items = [it for it in t.get("items") or [] if plain(it.get("title"))]
    rows = "".join(
        f'<div class="item"><span class="tag">{esc(plain(it.get("tag")) or "消息")}</span>'
        f'<span class="it">{esc(plain(it["title"]))}</span></div>'
        for it in items[:MAX_ITEMS_PER_CARD])
    more = (f'<div class="more">…另有 {len(items) - MAX_ITEMS_PER_CARD} 条，见完整日报</div>'
            if len(items) > MAX_ITEMS_PER_CARD else "")
    return (f'<div class="emoji">{esc(t.get("emoji", ""))}</div>'
            f'<div class="title {_cls(title, 16)}">{esc(title)}</div>'
            + (f'<div class="lead">{esc(lead)}</div>' if lead else "")
            + f'<div class="items">{rows}</div>{more}')


def take_body(text):
    return (f'<div class="kick">我的判断</div><div class="quote {_cls(text, TAKE_LONG)}">{esc(text)}</div>'
            f'<div class="sign">— {esc(B.BRAND_ZH)}</div>')


def outro_body():
    return (f'<div class="title">每天一手 AI 信息</div>'
            f'<div class="lead">{esc(B.TAGLINE_ZH)}。<br>关注 {esc(B.BRAND_ZH)}，不错过真正重要的几件事。</div>')


def card_specs(digest):
    """返回 [(文件名, kind, body_html)]，顺序即发布顺序。"""
    specs = [("01_cover.png", "cover", cover_body(digest))]
    themes = [t for t in digest.get("themes") or [] if plain(t.get("title"))][:MAX_THEME_CARDS]
    for i, t in enumerate(themes, 1):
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
               .replace("{{BRAND}}", esc(B.BRAND_ZH))
               .replace("{{SUB}}", esc(f"{B.PRODUCT_ZH} · {B.TAGLINE_ZH}"))
               .replace("{{PAGE}}", f"{page}/{total}")
               .replace("{{FOOT}}", esc("公开信息梳理 · 不构成建议"))
               .replace("{{BODY}}", body))


def render_images(digest, out_dir):
    """截图。优先 playwright 自带 chromium，没有就回退本机 Google Chrome。返回文件名列表。"""
    from playwright.sync_api import sync_playwright

    with open(TEMPLATE, encoding="utf-8") as f:
        tpl = f.read()
    specs = card_specs(digest)
    neuron = _neuron_uri()
    os.makedirs(out_dir, exist_ok=True)
    done = []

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
                    page.locator(".stage").screenshot(path=os.path.join(out_dir, fname))
                    done.append(fname)
                    page.close()
            finally:
                browser.close()

    try:
        _run(lambda p: p.chromium.launch())
    except Exception:
        done.clear()
        _run(lambda p: p.chromium.launch(channel="chrome"))
    return done


# ─────────────────────────────────────────────────────────
# Markdown 草稿
# ─────────────────────────────────────────────────────────
def render_markdown(digest, title, title_warn, body, body_warns, tags, images, img_dir):
    slug = slug_of(digest)
    out = [f"# 小红书草稿 · {slug}", ""]
    if not is_approved(digest):
        draft = draft_take(digest, "zh")
        out += ["> ⚠️ 本期「我的判断」**还没审核通过**，所以没有放进正文和卡片。"
                + (f"草稿如下，审核后重新生成即可：\n> {draft}" if draft else "（也没有草稿。）"), ""]
    warns = ([title_warn] if title_warn else []) + body_warns
    if warns:
        out += ["## ⚠️ 发布前处理", ""] + [f"- {w}" for w in warns] + [""]
    out += ["## 标题（≤20 字）", "", "```", title, "```", f"（{len(title)} 字）", "",
            "## 正文", "", "```", body, "```", f"（{len(body)} 字 / 上限 {BODY_MAX}）", "",
            "## 话题标签（发布时在正文末尾输入 # 逐个选）", "", "```", " ".join(f"#{t}" for t in tags), "```", ""]
    out += ["## 图片（按顺序上传，3:4）", ""]
    if images:
        out += [f"目录：`{img_dir}`", ""] + [f"{i}. {n}" for i, n in enumerate(images, 1)]
    else:
        out += ["（这次没有截图：加 `--no-images` 或没装 playwright。装好后重新跑一遍即可。）"]
    out += ["", "## 发布清单", "",
            "- [ ] 标题读一遍，改成自己的话",
            "- [ ] 图片按顺序传到手机（AirDrop），封面放第一张",
            "- [ ] 正文里没有链接 / 域名 / 微信号（站外引流会被限流）",
            "- [ ] 话题标签选 3~6 个",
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
    if not digest.get("date"):
        print("错误：digest 缺少 date", file=sys.stderr)
        return 1
    if not [t for t in digest.get("themes") or [] if plain(t.get("title"))]:
        print("错误：digest 没有专题（themes），出不了小红书素材", file=sys.stderr)
        return 1

    slug = slug_of(digest)
    title, title_warn = make_title(digest)
    body, body_warns = build_body(digest)
    tags = hashtags(digest)
    img_dir = args.out_dir or os.path.join(ROOT, "output", "xhs", slug)

    images = []
    if not args.no_images:
        try:
            images = render_images(digest, img_dir)
        except ImportError:
            print("警告：未安装 playwright，只出文案。安装：pip install playwright && "
                  "python -m playwright install chromium，或加 --no-images。", file=sys.stderr)
        except Exception as e:
            print(f"警告：截图失败，只出文案（{e}）", file=sys.stderr)

    out = args.out or os.path.join(ROOT, "data", f"xhs_{slug}.md")
    os.makedirs(os.path.dirname(os.path.abspath(out)), exist_ok=True)
    with open(out, "w", encoding="utf-8") as f:
        f.write(render_markdown(digest, title, title_warn, body, body_warns, tags, images,
                                os.path.relpath(img_dir, ROOT) if img_dir.startswith(ROOT) else img_dir))
    print(f"✓ 小红书文案：{out} · 标题 {len(title)} 字 · 正文 {len(body)} 字 · {len(images)} 张图")
    for w in ([title_warn] if title_warn else []) + body_warns:
        print(f"  ⚠️ {w}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
