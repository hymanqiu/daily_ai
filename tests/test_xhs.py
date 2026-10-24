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
import brand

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
check("没有专题时退回 headline", t == "测试标题：今天发生了几件事" and not w, t)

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
check("正文有免责", "不构成" in body)
check("正文结尾引导订阅合集（慢步者口号 + 合集名）", body.splitlines()[-2] == "AI 跑得很快，我们慢慢看清。点合集「慢读AI」，每天一期。", body.splitlines()[-2:])
check("正文里不再有旧口号", "打破焦虑" not in body and "每天更新，不错过" not in body and "关注我即可" not in body)
check("合集名是小红书自己的「慢读AI」，和品牌栏目名脱钩", X.COLLECTION_ZH == "慢读AI" and brand.PRODUCT_ZH == "一手 AI 日报")
outro = X.card_specs(digest())[-1][2]
check("最后一页：大字「AI 跑得很快，我们慢慢看清」+ 小字「每天替你读完一手信源，关注 AI慢步者 就行」",
      ">AI 跑得很快，我们慢慢看清<" in outro and ">每天替你读完一手信源，关注 AI慢步者 就行<" in outro and "NeuronX" not in outro and "打破焦虑" not in outro and "关注我即可" not in outro, outro)
_tpl = open(X.TEMPLATE, encoding="utf-8").read()
check("最后一页没有底部小字（整条底栏隐藏）", '<div class="foot"></div>' in X.fill_card(_tpl, "outro", outro, 3, 3, "")
      and ".foot:empty{display:none}" in _tpl.replace(" ", ""))
_head = next(l for l in X.fill_card(_tpl, "theme", "x", 2, 3, "").splitlines() if 'class="brand"' in l and "<div" in l)
check("页眉：账号名 AI慢步者 + 「慢读AI · 信息要一手，节奏可以慢一点」，不再有 NeuronX / 品牌总口号",
      ">AI慢步者<" in _head and ">慢读AI · 信息要一手，节奏可以慢一点<" in _head and "NeuronX" not in _head and "打破焦虑" not in _head)
check("其他页仍有底部小字", "公开信息梳理" in X.fill_card(_tpl, "theme", "x", 2, 3, "") and "公开信息梳理" in X.fill_card(_tpl, "cover", "x", 1, 3, ""))
_k0 = X.content_key(digest())
_old_sub = X.HEADER_SUB_ZH
X.HEADER_SUB_ZH = "改过的页眉"
check("只改页眉也会让图片指纹变（不会复用带旧页眉的图）", X.content_key(digest()) != _k0)
X.HEADER_SUB_ZH = _old_sub
check("页眉改回来，指纹也回来", X.content_key(digest()) == _k0)
check("发布清单提醒加进合集", "加进合集「慢读AI」" in X.render_markdown(digest(), "标题", [], "正文", [], [], ""))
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

print("标题备选")
dc = digest(headline="OpenAI 推出常驻智能体 Dot，ChatGPT 产品入口面临精简呼声",
            themes=[theme(1, title="常驻智能体与产品入口"), theme(2, title="实时视频交互的盲测"), theme(3, title="一个特别特别特别特别特别特别长的专题名超过二十个字")])
cands = X.title_candidates(dc)
check("第一条永远是默认标题", cands[0]["text"] == X.make_title(dc)[0] and cands[0]["from"] == "默认")
check("每条都 ≤20 字，len 字段准确", all(c["len"] == len(c["text"]) <= X.TITLE_MAX for c in cands), cands)
check("没有重复", len({c["text"] for c in cands}) == len(cands))
check("大标题的前半句、后半句都在", {"OpenAI 推出常驻智能体 Dot", "ChatGPT 产品入口面临精简呼声"} <= {c["text"] for c in cands}, [c["text"] for c in cands])
check("装不下的专题名不列（不截断、不告警）", not any("特别特别" in c["text"] for c in cands))
check("装得下前缀的带日期前缀，装不下的去掉", any(c["text"] == "10.4 AI日报｜实时视频交互的盲测" for c in cands)
      and "OpenAI 推出常驻智能体 Dot" in [c["text"] for c in cands])
_all_text = X.plain(dc["headline"]) + "".join(X.plain(t["title"]) for t in dc["themes"])
check("每条的正文都来自日报已有的文字（不新增说法）", all(c["text"].replace(X._title_prefix(dc), "") in _all_text for c in cands), cands)
check("备选数量封顶", len(X.title_candidates(digest(themes=[theme(i, title=f"专题名字{i}号") for i in range(1, 9)]))) <= X.TITLE_CANDIDATES_MAX)
one = X.title_candidates(digest(headline="没有逗号的一整句大标题"))
check("大标题只有一句时不重复列出", len([c for c in one if c["from"].startswith("大标题")]) == 0)
check("太短的分句（<4 字）不列", not any(c["text"] in ("是", "ab") for c in X.title_candidates(digest(headline="是，ab，这是一个正常的分句"))))
_list = [c["text"] for c in X.title_candidates(digest(headline="ChatGPT、Claude、Gemini 同日更新，三家争夺产品入口", themes=[theme(1, title="专题甲乙丙丁")]))]
check("顿号分的并列名称不拆成碎片标题", not any(x.endswith(("ChatGPT", "Claude", "Gemini")) for x in _list), _list)
_num = [c["text"] for c in X.title_candidates(digest(headline="月活突破 1,000 万，创历史新高", themes=[theme(1, title="专题甲乙丙丁")]))]
check("数字里的英文逗号不拆开", any("月活突破 1,000 万" in x for x in _num)
      and not any(x.split("｜")[-1] in ("月活突破 1", "000 万") for x in _num), _num)
check("没有专题时备选为空，不抛异常", X.build_pack(digest(themes=[]))["titles"] == [])
check("build_pack 带上备选", X.build_pack(dc)["titles"] == cands)
_dt = cands[0]["text"]
md_alt = X.render_markdown(dc, _dt, [], "正文", ["AI"], [], "d", titles=cands)
check("md 里有「标题备选」，且不重复默认那条", "标题备选：" in md_alt and f"- `{_dt}`" not in md_alt and "大标题前半句" in md_alt, md_alt)
check("没有备选时 md 不出这一节", "标题备选" not in X.render_markdown(dc, "默认标题", [], "正文", ["AI"], [], "d", titles=[{"text": "默认标题", "len": 4, "from": "默认"}]))

print("健壮性")
bad = digest(themes=[theme(1), {"emoji": None, "title": "无表情专题", "lead": None, "items": [None, "x", {"title": "条目"}]},
                     {"emoji": "x", "title": "", "items": []}, "不是字典"],
             keywords=["字符串", None, {"term": "好词"}])
check("emoji 为 None 不崩", "无表情专题" in X.theme_body(bad["themes"][1]))
check("正文里 emoji 为 None 不崩", "无表情专题" in X.build_body(bad)[0])
check("keywords 混入非字典不崩", "好词" in X.hashtags(bad))
check("空标题专题 / 非字典专题被跳过", [t["title"] for t in X.good_themes(bad)] == ["专题1", "无表情专题"])
check("封面计数与卡片数一致", "2 个专题" in X.cover_body(bad)
      and sum(1 for _, k, _b in X.card_specs(bad) if k == "theme") == 2)
check("条目里的非字典项被跳过", X.theme_body(bad["themes"][1]).count('class="item"') == 1)
check("模板头部注释里没有占位符（不会被替换出两份）",
      "{{" not in re.search(r"<!--.*?-->", tpl, re.S).group(0))
two = X.fill_card(tpl, "cover", "<i>BODYMARK</i>", 1, 1, "data:NEURONMARK")
check("正文和神经元图各只出现一次", two.count("BODYMARK") == 1 and two.count("NEURONMARK") == 1)
check("判断字数分档", X._take_cls("短" * 50) == "" and X._take_cls("长" * 100) == "long" and X._take_cls("长" * 200) == "xlong")
_, warns = X.build_body(digest(tldr="字" * 990))
check("正文长度检查把话题标签算进去", any("合计" in w for w in warns), warns)
check("草稿期次有提示", "草稿" in X.render_markdown(digest(status="draft"), "t", [], "b", ["AI"], [], "d"))
check("已发布期次没有草稿提示", "本期还是**草稿**" not in X.render_markdown(digest(status="published"), "t", [], "b", ["AI"], [], "d"))
check("没有 status 字段按已发布处理", "本期还是**草稿**" not in X.render_markdown(digest(), "t", [], "b", ["AI"], [], "d"))
check("批准了但判断为空：仍提示没放进去", "没有审核通过" in X.render_markdown(
    digest(my_take={"zh": "", "approved": True}), "t", [], "b", ["AI"], [], "d"))

print("真实渲染（没装 playwright / 浏览器时跳过）")
try:
    from playwright.sync_api import sync_playwright
    with sync_playwright() as _p:
        try: _b = _p.chromium.launch()
        except Exception: _b = _p.chromium.launch(channel="chrome")
        _b.close()
    _can_render = True
except Exception as e:
    _can_render = False
    print(f"  - 跳过：{type(e).__name__}")
if _can_render:
    import shutil
    rd = os.path.join(_TMP, "render")
    shutil.rmtree(rd, ignore_errors=True)
    d = digest(my_take={"zh": "这是我的判断。", "en": "x", "approved": True})
    files, w = X.render_images(d, rd)
    check("正常期次：出齐卡片、零告警", len(files) == len(X.card_specs(d)) and not w, w)
    check("图片确实落盘", all(os.path.getsize(os.path.join(rd, f)) > 5000 for f in files))
    # 取消批准后重跑：判断页的旧图必须被清掉，不留错位的编号
    d["my_take"]["approved"] = False
    open(os.path.join(rd, "notes.txt"), "w").write("keep")
    files2, _w = X.render_images(d, rd)
    check("重跑清掉旧卡片，只剩这次的", sorted(n for n in os.listdir(rd) if n.endswith(".png")) == sorted(files2))
    check("不删无关文件", os.path.exists(os.path.join(rd, "notes.txt")))
    d["my_take"] = {"zh": "很长的判断。" * 100, "en": "x", "approved": True}   # 600 字
    _f, w = X.render_images(d, rd)
    check("超长判断：大声告警而不是悄悄截断", any("take" in x and "超出" in x for x in w), w)
    long_item = digest(themes=[theme(1)])
    long_item["themes"][0]["items"][0]["title"] = "A very long product announcement title " * 6
    _f, w = X.render_images(long_item, rd)
    check("超长条目标题：告警", any("条目标题" in x for x in w), w)

    # 孤字：末行只剩 1~2 个字（10-05 的封面标题曾经末行只有一个「遇」）
    _LAST_LINE_JS = """() => { const el = document.querySelector('.title'); const t = el.firstChild;
      const r = document.createRange(); let top = null, cnt = 0;
      for (let i = 0; i < t.length; i++) { r.setStart(t, i); r.setEnd(t, i + 1); const rc = r.getClientRects()[0];
        if (!rc) continue; if (top === null || Math.abs(rc.top - top) > 5) { top = rc.top; cnt = 0; } cnt++; }
      return cnt; }"""
    from playwright.sync_api import sync_playwright as _sp
    with _sp() as _p:
        try: _br = _p.chromium.launch()
        except Exception: _br = _p.chromium.launch(channel="chrome")
        _pg = _br.new_page(viewport={"width": 1080, "height": 1440})
        for _h in ("白宫设超级智能工作组，120 天内研究 AI 风险与机遇", "OpenAI 的 Tibo 预告 Codex 连续 28 天更新，未来的发布节奏"):
            _pg.set_content(X.fill_card(tpl, "cover", X.cover_body(digest(headline=_h)), 1, 3, ""), wait_until="load")
            check(f"封面标题末行不是孤字：{_h[:8]}…", _pg.evaluate(_LAST_LINE_JS) > 2)
        _br.close()
check("模板对短文本启用 text-wrap: balance", "text-wrap:balance" in tpl.replace(" ", ""))

print("命令行")
dj = os.path.join(_TMP, "digest.json")
json.dump(digest(), open(dj, "w", encoding="utf-8"), ensure_ascii=False)
out = os.path.join(_TMP, "out.md")
r = subprocess.run([sys.executable, "scripts/build_xhs.py", dj, "--no-images", "--out", out],
                   capture_output=True, text=True)
md = open(out, encoding="utf-8").read() if os.path.exists(out) else ""
check("--no-images 出文案、退出码 0", r.returncode == 0 and "## 标题" in md, r.stderr)
check("md 顶部提示判断未审核并附草稿", "没有审核通过" in md and "这是我的判断。" in md)
check("md 含发布清单", "## 发布清单" in md)
json.dump(digest(themes=[]), open(dj, "w", encoding="utf-8"), ensure_ascii=False)
r = subprocess.run([sys.executable, "scripts/build_xhs.py", dj, "--no-images", "--out", out],
                   capture_output=True, text=True)
check("没有专题：拒绝出包，退出码 1", r.returncode == 1 and "专题" in r.stderr)

print(f"\n{ok} passed, {fail} failed")
sys.exit(1 if fail else 0)
