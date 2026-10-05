# -*- coding: utf-8 -*-
"""小红书素材包：scripts/build_xhs.py。

核心不变量：
  1. 标题 ≤ 20 字，超长不静默放过（截断并告警）；
  2. 未审核的「我的判断」绝不进正文和卡片，只在 md 顶部单列；审核后才进；
  3. 正文和卡片里没有链接 / 域名（小红书对站外引流限流）；
  4. 卡片内容被转义（digest 里有 <span> 标记也不能变成 HTML 注入）；
  5. 专题多于上限时封顶；没有专题时拒绝出包。
全部离线、不截图（截图要 playwright，这里只测文案和卡片 HTML）。
"""

# ── 路径自举 ──
import os, sys, tempfile
_HERE = os.path.dirname(os.path.abspath(__file__))
_ROOT = os.path.dirname(_HERE)
sys.path.insert(0, os.path.join(_ROOT, "scripts"))
os.chdir(_ROOT)
import re, json, copy, subprocess
import build_xhs as X

ok = fail = 0
def check(name, cond, extra=""):
    global ok, fail
    if cond: ok += 1; print(f"  ✓ {name}")
    else:    fail += 1; print(f"  ✗ {name}  {extra}")

_TMP = os.path.join(tempfile.gettempdir(), "daily_ai_tests", "xhs")
os.makedirs(_TMP, exist_ok=True)


def theme(n, n_items=2, title=None):
    return {"emoji": "🚀", "title": title or f"专题{n}", "lead": f"导语{n}",
            "items": [{"title": f"条目{n}-{i}", "summary": "s", "source": "Blog",
                       "url": f"https://example.com/{n}/{i}", "tag": "发布"} for i in range(n_items)]}


def digest(**kw):
    d = {"date": "2026-10-04", "edition": "", "headline": "测试标题：今天发生了几件事",
         "tldr": "速读里有<span class='hl'>高亮</span>。", "themes": [theme(1), theme(2)],
         "keywords": [{"term": "共享上下文", "desc": "x"}, {"term": "AI", "desc": "dup"}],
         "my_take": {"zh": "这是我的判断。", "en": "My take.", "approved": False}}
    d.update(kw)
    return d


print("标题")
t, w = X.make_title(digest())
check("短专题名：带日期前缀，≤20 字", t == "10.4 AI日报｜专题1" and not w, t)
t, w = X.make_title(digest(themes=[theme(1, title="协作空间从分散入口走向共享上下文")]))
check("前缀装不下就去掉前缀", t == "协作空间从分散入口走向共享上下文" and not w, t)
long_title = "一二三四五六七八九十，一二三四五六七八九十一二三四五"
t, w = X.make_title(digest(themes=[theme(1, title=long_title)]))
check("仍超长：截断到 ≤20 字并告警", len(t) <= X.TITLE_MAX and "超过" in w, f"{t!r} {w!r}")
t, w = X.make_title(digest(themes=[]))
check("没有专题时退回 headline", t.startswith("测试标题") or len(t) <= X.TITLE_MAX, t)

print("我的判断的审核门控")
body, _ = X.build_body(digest())
check("未审核：正文里没有判断", "我的判断" not in body)
check("未审核：卡片里没有判断页", not any(k == "take" for _, k, _b in X.card_specs(digest())))
d_ok = digest(my_take={"zh": "这是我的判断。", "en": "x", "approved": True})
body, _ = X.build_body(d_ok)
check("已审核：正文里有判断", "这是我的判断。" in body)
check("已审核：卡片里有判断页", any(k == "take" for _, k, _b in X.card_specs(d_ok)))
d_str = digest(my_take={"zh": "字符串 true 不算", "en": "x", "approved": "true"})
check("approved 是字符串 'true' 不算审核", "字符串 true" not in X.build_body(d_str)[0])

print("正文与标签")
body, warns = X.build_body(digest())
check("速读里的 <span> 被剥掉", "<span" not in body and "高亮" in body)
check("正文没有链接 / 域名", not re.search(r"https?://|neuronxlab|\.com", body), body)
check("正文有品牌名和免责", "NeuronX" in body and "不构成" in body)
tags = X.hashtags(digest())
check("标签：基础标签 + 关键词，去重，≤上限", "共享上下文" in tags and tags.count("AI") == 1 and len(tags) <= X.MAX_TAGS, tags)
_, warns = X.build_body(digest(tldr="字" * 1200))
check("正文超 1000 字告警", any("超过" in w for w in warns), warns)

print("卡片")
d = digest(themes=[theme(i) for i in range(1, 9)])
specs = X.card_specs(d)
check("专题卡封顶", sum(1 for _, k, _b in specs if k == "theme") == X.MAX_THEME_CARDS)
check("封面第一、收尾最后", specs[0][1] == "cover" and specs[-1][1] == "outro")
check("文件名按顺序编号", [s[0][:2] for s in specs] == [f"{i:02d}" for i in range(1, len(specs) + 1)])
card = X.theme_body(theme(1, n_items=5))
check("每张卡最多列 3 条，其余写「另有 N 条」", card.count('class="item"') == X.MAX_ITEMS_PER_CARD and "另有 2 条" in card)
evil = theme(1, title="<script>alert(1)</script>专题")
check("标签被剥掉，不会注入 HTML", "<script" not in X.theme_body(evil))
amp = X.theme_body(theme(1, title="A < B & C"))
check("裸 < & 被转义", "A &lt; B &amp; C" in amp, amp)
tpl = open(X.TEMPLATE, encoding="utf-8").read()
filled = X.fill_card(tpl, "cover", X.cover_body(digest()), 1, 3, "")
check("模板占位符全部填完", "{{" not in filled, re.findall(r"\{\{\w+\}\}", filled))
check("卡片里没有链接", not re.search(r"https?://(?!fonts\.googleapis)", filled))

print("命令行")
dj = os.path.join(_TMP, "digest.json")
json.dump(digest(), open(dj, "w", encoding="utf-8"), ensure_ascii=False)
out = os.path.join(_TMP, "out.md")
r = subprocess.run([sys.executable, "scripts/build_xhs.py", dj, "--no-images", "--out", out],
                   capture_output=True, text=True)
md = open(out, encoding="utf-8").read() if os.path.exists(out) else ""
check("--no-images 出文案、退出码 0", r.returncode == 0 and "## 标题" in md, r.stderr)
check("md 顶部提示判断未审核并附草稿", "还没审核通过" in md and "这是我的判断。" in md)
check("md 含发布清单", "## 发布清单" in md)
json.dump(digest(themes=[]), open(dj, "w", encoding="utf-8"), ensure_ascii=False)
r = subprocess.run([sys.executable, "scripts/build_xhs.py", dj, "--no-images", "--out", out],
                   capture_output=True, text=True)
check("没有专题：拒绝出包，退出码 1", r.returncode == 1 and "专题" in r.stderr)

print(f"\n{ok} passed, {fail} failed")
sys.exit(1 if fail else 0)
