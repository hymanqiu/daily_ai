# -*- coding: utf-8 -*-
"""新闻视频分镜表（build_shotlist.py）· 校验闸门。

核心不变量：分镜表里的每个 url、数字、引语都必须真实出自 digest；旁白是第三人称新闻播报，
不放作者判断、不用「我」；换下一件新闻有过渡语。全部离线，用假模型输出，不联网、不需要密钥。
"""

import os, sys, json, io, copy, tempfile
_HERE = os.path.dirname(os.path.abspath(__file__))
_ROOT = os.path.dirname(_HERE)
sys.path.insert(0, os.path.join(_ROOT, "scripts"))
os.chdir(_ROOT)

import build_shotlist as S

ok = fail = 0
def check(name, cond, extra=""):
    global ok, fail
    if cond: ok += 1; print(f"  ✓ {name}")
    else:    fail += 1; print(f"  ✗ {name}  {extra}")

BASE = json.load(io.open(os.path.join(_ROOT, "data", "digest_2026-10-07.json"), encoding="utf-8"))
BASE["my_take"] = {"zh": "我更关心这批数学研究稿有多少经得起验证，而不是 722 篇这个数字。", "en": "x", "approved": False}
POOL = S.story_pool(BASE)
URLS = list(POOL)
U1, U2 = URLS[0], URLS[1]
TAKE = BASE["my_take"]["zh"]

def para(n):
    """凑 n 个字的旁白。"""
    s = "这件事的关键在于验证而不是数量，模型生成得快不等于结果可用。"
    return (s * (n // len(s) + 1))[:n]

def good_output():
    out = {
        "stories": [{"id": "s1", "url": U1, "why": "影响最大"}, {"id": "s2", "url": U2, "why": "有具体数字"}],
        "shots": [
            {"kind": "hook", "narration": "OpenAI 一次公开了 722 篇由模型写出的数学研究稿。此外，安全能力开始分三档准入。" + para(20)},
            {"kind": "chapter", "story": "s1", "label": "数学研究稿公开", "narration": "首先来看 OpenAI。" + para(75)},
            {"kind": "screenshot", "story": "s1", "narration": "OpenAI 公开了 API 文档和 722 篇稿件。" + para(100)},
            {"kind": "number", "story": "s1", "number": "722", "label": "篇数学研究稿", "narration": para(110)},
            {"kind": "screenshot", "story": "s1", "narration": para(115)},
            {"kind": "chapter", "story": "s2", "label": "安全能力三档准入", "narration": "最后，" + para(92)},
            {"kind": "screenshot", "story": "s2", "narration": para(110)},
            {"kind": "quote", "story": "s2", "quote": POOL[U2]["summary"].split("。")[0][:50], "narration": para(115)},
            {"kind": "screenshot", "story": "s2", "narration": para(110)},
            {"kind": "number", "story": "s2", "number": "12.9", "label": "万个已验证漏洞", "narration": para(115)},
            {"kind": "screenshot", "story": "s2", "narration": para(110)},
            {"kind": "number", "story": "s1", "number": "372", "label": "组相关结果", "narration": para(115)},
            {"kind": "screenshot", "story": "s1", "narration": para(110)},
            {"kind": "outro", "narration": "接下来关注形式化证明的进度。"},
        ],
    }
    # 8~10 分钟版：总量目标 2300~2900 字——在收尾前补 15 个讲细节的截图镜
    extra = [{"kind": "screenshot", "story": "s1" if i % 2 else "s2", "narration": para(88)} for i in range(15)]
    out["shots"][-1:-1] = extra
    return out

print("1. 合格输出通过，并补齐编号 / 朗读版 / 结束语")
sl = S.validate(good_output(), BASE)
check("两件事都保留", [s["id"] for s in sl["stories"]] == ["s1", "s2"])
check("镜头按顺序编号", [s["id"] for s in sl["shots"]] == list(range(1, len(sl["shots"]) + 1)))
check("第一镜是 hook 导语，作者判断不进视频", sl["shots"][0]["kind"] == "hook" and TAKE not in json.dumps(sl, ensure_ascii=False))
check("outro 补上固定结束语", sl["shots"][-1]["narration"].endswith(S.CLOSING))
check("朗读版把 API 拆成字母、字幕保留原文",
      "A P I" in sl["shots"][2]["tts_text"] and "API" in sl["shots"][2]["narration"])
check("朗读版不拆 GPU 这类常念缩写", S.tts_text("GPU 和 OpenAI", quote=False) == "GPU 和 OpenAI")
check("朗读版英文名加引号（连着的词算一个、所有格不拆）",
      S.tts_text("Fanatics 使用 Shop the Look，据 Lenny's Newsletter 介绍。") == "“Fanatics” 使用 “Shop the Look”，据 “Lenny's Newsletter” 介绍。")
check("拆开的缩写、单个字母、带版本号的单字母不加引号", S.tts_text("代码 ANT，A 类股，发布v0.32.0。") == "代码 A N T，A 类股，发布v0.32.0。")
check("已经在引号 / 书名号里的不重复加", S.tts_text("“OpenAI”和《Nature》") == "“OpenAI”和《Nature》")
check("句末英文名带点：点留在引号外", S.tts_text("来自 Inc.") == "来自 “Inc”.")
os.environ["TTS_QUOTE_NAMES"] = "0"
check("TTS_QUOTE_NAMES=0 关掉加引号", S.tts_text("OpenAI") == "OpenAI")
del os.environ["TTS_QUOTE_NAMES"]
check("字幕仍用原文（narration 不带引号）", "“" not in sl["shots"][2]["narration"])
check("没有要审核的判断：take_approved 恒为 true、不带 take 字段", sl["take_approved"] is True and "take" not in sl)
check("过渡语齐全时不提示", not [w for w in sl["warnings"] if "过渡语" in w])
check("story 带上标题与来源", sl["stories"][0]["title"] == POOL[U1]["title"] and sl["stories"][0]["url"] == U1)
check("story 带上英文摘要（抓画面时挑原文划亮用），去掉 HTML 标签",
      bool(POOL[U1]["summary_en"]) and sl["stories"][0]["summary_en"] == POOL[U1]["summary_en"]
      and "<span" not in sl["stories"][0]["summary_en"])
check("英文摘要不进分镜表的模型提示（旁白只用中文 digest）", "summary_en" not in json.dumps(S.slim_digest(BASE)))
check("旁白总字数在区间内", S.TOTAL_MIN <= sl["narration_chars"] <= S.TOTAL_MAX, sl["narration_chars"])

print("2. 判断审没审、改没改，都不影响分镜")
d = copy.deepcopy(BASE); d["my_take"] = {"zh": "完全不同的判断。", "en": "x", "approved": True}
check("take_approved 仍为 true、内容指纹不变", S.validate(good_output(), d)["take_approved"] is True
      and S.source_hash(d) == S.source_hash(BASE))

print("3. 编造的 url / 数字 / 引语被拦下")
o = good_output(); o["stories"].append({"id": "s3", "url": "https://example.com/made-up", "why": "x"})
o["shots"].insert(2, {"kind": "screenshot", "story": "s3", "narration": para(85)})
sl = S.validate(o, BASE)
check("不在 digest 里的 url 被丢弃", all(s["url"] != "https://example.com/made-up" for s in sl["stories"]))
check("指向被丢弃 story 的镜头也丢弃", all(s.get("story") != "s3" for s in sl["shots"]))
o = good_output(); o["shots"][3]["number"] = "999"
sl = S.validate(o, BASE)
check("原文里没有的数字 → 降级为截图", sl["shots"][3]["kind"] == "screenshot" and "number" not in sl["shots"][3])
o = good_output(); o["shots"][7]["quote"] = "这句话不在摘要里。"
sl = S.validate(o, BASE)
check("不是摘要原句的引语 → 降级为截图", sl["shots"][7]["kind"] == "screenshot" and "quote" not in sl["shots"][7])
o = good_output(); o["shots"][0] = {"kind": "take", "narration": "先说我的看法。" + TAKE}
o["shots"].insert(1, {"kind": "hook", "narration": "OpenAI 一次公开了 722 篇由模型写出的数学研究稿。" + para(30)})
sl = S.validate(o, BASE)
check("模型照旧写了 take 镜头 → 丢掉并提示，判断不进视频", sl["shots"][0]["kind"] == "hook"
      and TAKE not in json.dumps(sl["shots"], ensure_ascii=False) and [w for w in sl["warnings"] if "take" in w])

print("4. 结构与篇幅问题整篇打回")
def rejected(mutate, name):
    o = good_output(); mutate(o)
    try:
        S.validate(o, BASE); check(name, False, "没有打回")
    except S.ShotlistError as e:
        check(name, True, str(e))
rejected(lambda o: o["shots"].pop(0), "第一镜不是 hook 导语")
rejected(lambda o: o["shots"][4].__setitem__("narration", "我更在意这批稿子能不能验证。" + para(90)), "旁白用了第一人称「我」")
rejected(lambda o: o["shots"].pop(-1), "缺 outro")
rejected(lambda o: o["shots"].__setitem__(3, {"kind": "screenshot", "story": "s1", "narration": "素材没有给出原因。" + para(40)}),
         "旁白带流程说明句")
rejected(lambda o: [o["shots"].__setitem__(i, dict(o["shots"][i], narration=para(300))) for i in (2,)], "单镜超过硬上限")
rejected(lambda o: [o["shots"].__setitem__(i, dict(o["shots"][i], narration=para(8))) for i in range(1, 29)], "总字数不足（空稿）")
rejected(lambda o: o.__setitem__("stories", o["stories"][:1]), "只有一件事")
def no_shot(o):
    o["shots"] = [s for s in o["shots"] if not (s["kind"] == "screenshot" and s["story"] == "s2")]
rejected(no_shot, "某件事没有截图镜头")

print("5. 第一人称 / 过渡语")
check("「我们明天见」「自我」不算第一人称", not S.FIRST_PERSON_RE.search("自我更新。") and not S.FIRST_PERSON_RE.search("我们明天见"))
o = good_output(); o["shots"][-1]["narration"] = "接下来关注验证进度。" + S.CTA + S.CLOSING
check("结束语里的「我们」不打回", S.validate(o, BASE)["shots"][-1]["narration"].endswith(S.CLOSING))
o = good_output(); o["shots"][1]["narration"] = para(85); o["shots"][5]["narration"] = para(95)
sl = S.validate(o, BASE)
chs = [s["narration"] for s in sl["shots"] if s["kind"] == "chapter"]
check("章节没有过渡语 → 第一件补「首先，」、最后一件补「最后，」", chs[0].startswith("首先，") and chs[1].startswith("最后，")
      and len([w for w in sl["warnings"] if "过渡语" in w]) == 2, chs)
check("中间几件补「接下来，」", [S.transition_for(i, 4) for i in range(4)] == ["首先，", "接下来，", "接下来，", "最后，"])
check("已有过渡语不重复补", not S.validate(good_output(), BASE)["shots"][1]["narration"].startswith("首先，首先"))
legacy = S.validate(good_output(), BASE)
legacy["shots"][0] = {"id": 1, "kind": "take", "narration": "先说我的看法。" + TAKE}
legacy["shots"][4]["narration"] = "我改过的这一镜。" + para(100)
r = S.revalidate(legacy, BASE)
check("复用老分镜：判断卡丢掉、第一镜不是导语和作者写的「我」只提示，不打回", r["shots"][0]["kind"] == "chapter"
      and [w for w in r["warnings"] if "hook" in w] and [w for w in r["warnings"] if "第一人称" in w])

print("6. prompt 组装：带安全约束、判断、真实 url，不带 HTML")
p = S.build_prompt(BASE)
check("含安全约束、不再带作者判断", "安全约束" in p and "<take>" not in p and TAKE not in p)
check("提示词要求第三人称播报、换新闻说过渡语", "不用第一人称" in S.load_prompt() and "过渡语" in S.load_prompt())
check("含 digest 的 url", U1 in p and U2 in p)
check("摘要里的 <span> 已去掉", "<span" not in p)
check("品牌名替换进结束语", S.PRODUCT_ZH in p and "{{PRODUCT}}" not in p)
check("打回原因会附在重试 prompt 末尾", S.build_prompt(BASE, "缺 outro").rstrip().endswith("请修正后重新输出完整 JSON。"))

print("7. generate：第一次打回、第二次合格 → 返回合格版")
calls = []
def fake_llm(prompt, label=""):
    calls.append(label)
    o = good_output()
    if len(calls) == 1:
        o["shots"].pop(-1)
    return json.dumps(o, ensure_ascii=False)
sl = S.generate(BASE, llm=fake_llm, retries=1)
check("重试一次后成功", calls == ["shotlist", "shotlist-retry1"] and sl["shots"][-1]["kind"] == "outro")
try:
    S.generate(BASE, llm=lambda p, label="": "不是 JSON", retries=1); check("两次都坏 → 抛错", False)
except S.ShotlistError:
    check("两次都坏 → 抛错", True)

print("7b. 必选（2026-11-16）：国内竖屏打分最高的那条要选进分镜；漏了打回一次，再漏只记警告")
U3 = URLS[2]
calls.clear()
def miss_then_hit(prompt, label=""):
    calls.append(prompt)
    o = good_output()
    if len(calls) > 1:
        o["stories"].append({"id": "s3", "url": U3, "why": "竖屏要用"})
        o["shots"][-1:-1] = [{"kind": "chapter", "story": "s3", "label": "维基百科智能体事件", "narration": "最后来看维基百科。" + para(60)},
                             {"kind": "screenshot", "story": "s3", "narration": "维基媒体基金会公布了调查。" + para(60)}]
    return json.dumps(o, ensure_ascii=False)
sl = S.generate(BASE, llm=miss_then_hit, retries=1, must=(U3, "必选那件"))
check("提示词带 <必选>（标题 + 链接）", "<必选>\n" in calls[0] and U3 in calls[0].split("<必选>\n")[1])
check("漏选 → 打回一次，原因写明哪一件；第二次选上了 → 用第二次的", len(calls) == 2 and "必选那件" in calls[1].split("被打回")[-1]
      and U3 in [x["url"] for x in sl["stories"]], [x["url"] for x in sl["stories"]])
calls.clear()
sl = S.generate(BASE, llm=lambda p, label="": (calls.append(p), json.dumps(good_output(), ensure_ascii=False))[1], retries=1, must=(U3, "必选那件"))
check("两次都漏 → 不让分镜表失败，只记警告", len(calls) == 2 and U3 not in [x["url"] for x in sl["stories"]]
      and any("必选那件" in w for w in sl["warnings"]), sl["warnings"][-1:])
calls.clear()
sl = S.generate(BASE, llm=lambda p, label="": (calls.append(p), json.dumps(good_output(), ensure_ascii=False))[1], retries=1, must=None)
check("must=None → 不要求、不打回", len(calls) == 1 and "<必选>\n" not in calls[0])
_dg = {"date": "2026-11-16", "themes": [{"title": "t", "items": [
    {"url": "https://e.com/a", "title": "苹果启动最多20万人健康AI研究", "source": "TechCrunch"},
    {"url": "https://e.com/b", "title": "黄仁勋回应对华芯片出口管制", "source": "Reuters"},
    {"url": "https://e.com/c", "title": "某小公司完成5亿美元融资", "source": "Blog"}]}]}
_old = os.environ.get("DAILY_AI_DATA_DIR"); os.environ["DAILY_AI_DATA_DIR"] = tempfile.mkdtemp(prefix="daily_ai_must_")
check("must_story：按国内竖屏的打分挑（人物 + 对华 + 主流媒体 > 普通大公司新闻）", S.must_story(_dg) == ("https://e.com/b", "黄仁勋回应对华芯片出口管制"),
      S.must_story(_dg))
check("must_story：最高的也不够分 → None", S.must_story({"date": "2026-11-16", "themes": [{"title": "t", "items": [
    {"url": "https://e.com/c", "title": "某小公司完成5亿美元融资", "source": "Blog"}]}]}) is None)
json.dump({"date": "2026-11-14", "stories": [{"id": "s1", "title": "黄仁勋回应对华芯片出口管制"}], "video": {"short": {"story": "s1"}}},
          open(os.path.join(os.environ["DAILY_AI_DATA_DIR"], "video_2026-11-14.json"), "w"), ensure_ascii=False)
check("must_story：近期发过竖屏的旧闻不必选，换下一件够分的", S.must_story(_dg) == ("https://e.com/a", "苹果启动最多20万人健康AI研究"), S.must_story(_dg))
if _old is None: os.environ.pop("DAILY_AI_DATA_DIR")
else: os.environ["DAILY_AI_DATA_DIR"] = _old

print("8. 结束语差几个字 → 整句替换，不重复念；「不构成威胁」不算免责句")
o = good_output(); o["shots"][-1]["narration"] = "接下来继续关注验证进度。以上就是今天的一手AI日报，明天见！"
n = S.validate(o, BASE)["shots"][-1]["narration"]
check("结束语只出现一次且为标准句", n.count("以上就是") == 1 and n.endswith(S.CLOSING) and n.startswith("接下来继续关注验证进度。"))
o = good_output(); o["shots"][2]["narration"] = "基金会说这些请求不构成威胁，但加剧了负载。" + para(70)
check("「不构成威胁」不被当成免责句打回", S.validate(o, BASE)["shots"][2]["narration"].startswith("基金会说"))

print("9. 复用已有分镜：编号沿用、改过的旁白保留、内容指纹")
sl = S.validate(good_output(), BASE)
sl["shots"][2]["narration"] = "改过的这一镜旁白。" + para(100)
sl["shots"][6]["narration"] = para(155); sl["shots"][8]["narration"] = para(155)   # 补足篇幅，下面删一镜后仍 ≥ 下限
del sl["shots"][4]                                    # 删掉第 5 镜
sl["edited"] = True
d = copy.deepcopy(BASE); d["headline"] = "改过的标题"
r = S.revalidate(sl, d)
ids = [s["id"] for s in r["shots"]]
check("编号沿用、删掉的号空出来", ids[:6] == [1, 2, 3, 4, 6, 7], ids)
check("改过的旁白保留", r["shots"][2]["narration"].startswith("改过的这一镜旁白。"))
check("reused / edited 标记", r["reused"] and r["edited"])
check("内容指纹随正文变化", S.source_hash(BASE) != S.source_hash(d) and S.source_hash(BASE) == S.source_hash(copy.deepcopy(BASE)))
check("from_shotlist 只留模型形态的字段", set(S.from_shotlist(sl)["shots"][3]) <= {"id", "kind", "story", "label", "number", "quote", "narration"})
bad = copy.deepcopy(sl); bad["shots"] = bad["shots"][:3]
try:
    S.revalidate(bad, d); check("删太多 → 篇幅不合格打回", False)
except S.ShotlistError:
    check("删太多 → 篇幅不合格打回", True)

print("10. 画面建议：broll 三选一、概念画面带提示词、超过 3 镜降为保留、复用时保留")
o = good_output()
o["shots"][2].update({"broll": "官方演示"})
for i in (3, 4, 6, 7):
    o["shots"][i].update({"broll": "概念画面", "visual_prompt": "黑色背景里一束光穿过层层方格" + "，很长" * 20})
o["shots"][8].update({"broll": "随便写"})
sl = S.validate(o, BASE)
check("合法的 broll 保留、非法的丢掉", sl["shots"][2]["broll"] == "官方演示" and "broll" not in sl["shots"][8])
check("提示词截到上限", len(sl["shots"][3]["visual_prompt"]) == S.VISUAL_PROMPT_MAX)
check("概念画面最多 3 镜，第 4 个降为保留", [s.get("broll") for s in sl["shots"][3:8] if s.get("broll")].count("概念画面") == 3
      and sl["shots"][7]["broll"] == "保留" and "visual_prompt" not in sl["shots"][7])
check("复用时 broll / visual_prompt 跟着走", S.revalidate(sl, BASE)["shots"][3].get("visual_prompt") == sl["shots"][3]["visual_prompt"])

print("11. 旁白长度统计：中文按字、英文按词")
check("混排计数", S.narration_len("OpenAI 公开 722 篇") == 5)


def with_summary(d, url, extra):
    """digest 副本，把 extra 接在 url 那条的摘要后面（给数字 / 缩写检查造原文）。"""
    d = copy.deepcopy(d)
    for t in d["themes"]:
        for it in t["items"]:
            if (it.get("url") or "").strip() == url:
                it["summary"] = (it.get("summary") or "") + extra
    return d

def warn_of(sl, key):
    return [w for w in sl["warnings"] if key in w]

print("12. 数字卡：number 要有阿拉伯数字；label 要是名词短语，不是就兜底成这件事章节卡的 label")
d = with_summary(BASE, U1, "现场用了四台摄像头。")
o = good_output(); o["shots"][3]["number"] = "四台摄像头"
sl = S.validate(o, d)
check("原文里有但没有阿拉伯数字 → 降级为截图", sl["shots"][3]["kind"] == "screenshot" and "number" not in sl["shots"][3]
      and warn_of(sl, "没有阿拉伯数字"))
FB = S.fallback_label("数学研究稿公开", POOL[U1]["title"])      # good_output 里 s1 的章节 label
for bad, why in (("参测模型整体比人类慢约", "半句"), ("年化收入运行率突破", "半句"), ("比人类贵约 10 倍", "没有主语"),
                 ("整体比人类慢 100 倍", "没有主语"), ("剔除股权激励的", "半句"), ("", "空")):
    o = good_output(); o["shots"][3]["label"] = bad
    sl = S.validate(o, BASE)
    check(f"label {bad!r} → 兜底", sl["shots"][3]["label"] == FB and sl["shots"][3]["kind"] == "number" and warn_of(sl, "不是名词短语"),
          sl["shots"][3]["label"])
    check(f"  原因：{why}", why in S.label_problem(bad), S.label_problem(bad))
for good in ("第三季度收入", "D 轮融资估值", "GB300 每兆瓦最高吞吐量", "机械臂任务耗时相对人类的倍数", "剔除股权激励的调整后营业利润率",
             "算力支出占比", "性价比", "两种硬件对比", "比特量化位宽"):      # 后四个：「比」结尾 / 开头的正常名词，不能误伤
    o = good_output(); o["shots"][3]["label"] = good
    sl = S.validate(o, BASE)
    check(f"label {good!r} 保留", sl["shots"][3]["label"] == good and not warn_of(sl, "不是名词短语"))
check("兜底用这件事章节卡的 label，不带数字", FB == "数学研究稿公开")
check("没有章节 label 才用条目标题（按显示宽度截到 14）", S.fallback_label("", POOL[U1]["title"]) == S.clip_label(POOL[U1]["title"], 14) and S.label_width(S.fallback_label("", POOL[U1]["title"])) <= 14)
o = good_output(); o["shots"][3]["label"] = FB
check("兜底 label 再校验不再报", not warn_of(S.validate(o, BASE), "不是名词短语"))

print("13. 收尾：结束语前固定一句行动号召，有且只有一次")
sl = S.validate(good_output(), BASE)
n = sl["shots"][-1]["narration"]
check("缺 CTA → 补在结束语前", n == "接下来关注形式化证明的进度。" + S.CTA + S.CLOSING and warn_of(sl, "行动号召"))
o = good_output(); o["shots"][-1]["narration"] = "接下来看验证。" + S.CTA + S.CLOSING
sl = S.validate(o, BASE)
check("已有且位置对 → 原样、不提示", sl["shots"][-1]["narration"] == "接下来看验证。" + S.CTA + S.CLOSING and not warn_of(sl, "行动号召"))
o = good_output(); o["shots"][-1]["narration"] = S.CTA + "接下来看验证。" + S.CTA + S.CLOSING
sl = S.validate(o, BASE)
check("写了两遍 → 只留一句", sl["shots"][-1]["narration"] == "接下来看验证。" + S.CTA + S.CLOSING and warn_of(sl, "重复"))
o = good_output(); o["shots"][-1]["narration"] = "全文和订阅入口在简介里！接下来看验证。以上就是今天的一手AI日报，明天见"
sl = S.validate(o, BASE)
check("CTA 写在中间、结束语差几个字 → 都归位", sl["shots"][-1]["narration"] == "接下来看验证。" + S.CTA + S.CLOSING
      and sl["shots"][-1]["narration"].count("简介里") == 1)
check("prompt 里的固定结尾是两句", (S.CTA + S.CLOSING) in S.load_prompt())

print("14. 缩写先全称：首次出现前没给全称 → 从 digest 找全称补上；前文有了不改；找不到提示")
d = with_summary(BASE, U1, " Artificial Analysis 发布了 AA-Robotics 评测。")
o = good_output()
o["shots"][2]["narration"] = "AA 公布了结果，AA-Robotics 是它的新评测。" + para(80)
o["shots"][4]["narration"] = "AA 还提到 API 和 HTTP。" + para(90)
sl = S.validate(o, d)
check("首次出现改成「全称（缩写）」", sl["shots"][2]["narration"].startswith("Artificial Analysis（AA） 公布了结果，AA-Robotics 是它的新评测。"),
      sl["shots"][2]["narration"][:50])
check("同一镜里 AA-Robotics 这种产品名不动、之后的 AA 不动", "AA-Robotics 是" in sl["shots"][2]["narration"]
      and sl["shots"][4]["narration"].startswith("AA 还提到 API 和 HTTP。"))
check("朗读版跟着变", sl["shots"][2]["tts_text"].startswith("“Artificial Analysis”（A A）"))
check("提示写明补了什么", any("AA" in w and "Artificial Analysis" in w for w in warn_of(sl, "缩写")))
check("API / HTTP 这类常见缩写不管", not any("API" in w or "HTTP" in w for w in warn_of(sl, "缩写")))
o = good_output()
o["shots"][2]["narration"] = "Artificial Analysis 这家机构公布了结果。" + para(80)
o["shots"][4]["narration"] = "AA 还提到新评测。" + para(90)
sl = S.validate(o, d)
check("前文已有全称 → 不改、不提示", sl["shots"][4]["narration"].startswith("AA 还提到") and not warn_of(sl, "缩写"))
o = good_output()
o["shots"][2]["narration"] = "XQZ 发布了新东西。" + para(80)
sl = S.validate(o, d)
check("找不到全称 → 不改，只提示", sl["shots"][2]["narration"].startswith("XQZ 发布") and any("XQZ" in w and "找不到" in w for w in warn_of(sl, "缩写")))
o = good_output()
o["shots"][2]["narration"] = "Nemotron 3.5 Super VL 可以读 PDF，GB300 和 GPT-6 也在。" + para(80)
sl = S.validate(o, d)
check("「Super VL」「GB300」「GPT-6」不算独立缩写", not warn_of(sl, "缩写"), sl["warnings"])
o = good_output()
o["shots"][2]["narration"] = "芯片用的是静态随机存取存储器（SRAM），键值缓存（KV缓存）也放在片上，英国人工智能安全研究所（AISI）做了评估。" + para(80)
sl = S.validate(o, d)
check("中文全称紧跟「（缩写）」→ 算给了全称，不提示（10-25 SRAM / KV、10-24 AISI）", not warn_of(sl, "缩写"), sl["warnings"])
o = good_output()
o["shots"][2]["narration"] = "后面 AA 会再讲。" + para(80)
o["shots"][4]["narration"] = "Artificial Analysis 的全称这里才出现。" + para(80)
sl = S.validate(o, with_summary(BASE, U1, ""))
check("digest 没有、旁白后面才有全称 → 也补到首次出现处", sl["shots"][2]["narration"].startswith("后面 Artificial Analysis（AA） 会再讲。"))
d2 = d
o = good_output(); o["shots"][2]["narration"] = "AA公布了结果。" + para(80)
sl = S.validate(o, d2)
check("没空格的 AA 也补", sl["shots"][2]["narration"].startswith("Artificial Analysis（AA）公布了结果。"))
check("full_name_of：连词、连字符、找不到", S.full_name_of("FT", "据 Financial Times 报道") == "Financial Times"
      and S.full_name_of("DOE", "the Department of Energy said") == "Department of Energy"
      and S.full_name_of("HF", "Hugging-Face 发布") == "Hugging-Face" and S.full_name_of("AA", "AA AA 不算") == ""
      and S.full_name_of("AA", "April and May") == "")
check("find_full_name：优先本身提到这个缩写的那段", S.find_full_name("AA", ["Astra Agent 上线", "Artificial Analysis 推出 AA-Robotics", "Astra Agent 更新"])
      == "Artificial Analysis" and S.find_full_name("AA", ["Astra Agent 上线", "Astra Agent 更新", "Alpha Arena 开赛"]) == "Astra Agent")
r = S.revalidate(sl, d2)
check("复用时已补过的不再补第二遍", r["shots"][2]["narration"].count("Artificial Analysis") == 1)

print("15. 软检查：同一个词反复出现（框架词）只提示；原文本来就有的事实名词不算")
T6 = "成绩单发了。成绩单亮眼。成绩单出炉。成绩单难看。成绩单公布。成绩单更新。"
check("超过 5 次才报", S.repeated_words(T6) == [("成绩单", 6)] and S.repeated_words(T6[:-6]) == [])
R6 = "收入很好。收入不错。收入上升。收入翻倍。收入增加。收入创新高。"
check("原文里本来就多的词不算（收入原文 2 次、旁白 6 次 → 不到 3 倍）", S.repeated_words(R6, source="收入 收入") == [])
check("原文只有 1 次、旁白 6 次 → 报", S.repeated_words(R6, source="收入") == [("收入", 6)])
check("虚词和跨词碎片不算", S.repeated_words("我们看到了。我们听到了。我们想到了。我们做到了。我们拿到了。我们得到了。我们说到了。"
                                "好的人来了。坏的人走了。高的人站着。矮的人坐着。老的人笑了。小的人哭了。") == [])
check("长词盖住短词", S.repeated_words("每兆瓦吞吐量高。每兆瓦吞吐量低。每兆瓦吞吐量升。每兆瓦吞吐量降。每兆瓦吞吐量变。每兆瓦吞吐量稳。")
      == [("每兆瓦吞吐量", 6)])
check("单位 / 通名不算", S.repeated_words("模型花了 3 亿美元。模型用了 2 亿美元。模型赚了 5 亿美元。模型省了 1 亿美元。模型要了 4 亿美元。模型借了 6 亿美元。") == [])
check("按「比原文多几倍」排序", [w for w, _ in S.repeated_words(T6 + R6, source="收入")] == ["成绩单", "收入"])
_seq = [0]
def uniq(n):
    """n 个互不重复的汉字（每 15 字一个句号），凑篇幅但不制造重复词。"""
    out = []
    for i in range(n):
        out.append(chr(0x4E00 + _seq[0] % 3000)); _seq[0] += 1
        if i % 15 == 14:
            out.append("。")
    return "".join(out) + "。"
o = good_output()
for s in o["shots"][1:-1]:
    s["narration"] = uniq(S.narration_len(s["narration"]))
for i, head in zip((2, 4, 6, 8, 10, 12), ("成绩单亮眼，口径不同。", "成绩单出炉，口径一致。", "成绩单难看，口径对齐。",
                                         "成绩单公布，口径有别。", "成绩单更新，口径统一。", "成绩单发了，口径变了。")):
    o["shots"][i]["narration"] = head + o["shots"][i]["narration"]
sl = S.validate(o, BASE)
w = warn_of(sl, "反复出现")
check("validate 写进 warnings、不打回", len(w) == 1 and "「成绩单」×6" in w[0] and "「口径」×6" in w[0], w)
o = good_output()
for s in o["shots"][1:-1]:
    s["narration"] = uniq(S.narration_len(s["narration"]))
check("没有反复的词 → 不提示", not warn_of(S.validate(o, BASE), "反复出现"))
check("结束语不参与计数", "一手" not in "".join(warn_of(S.validate(good_output(), BASE), "反复出现")))

print("16. --reuse：按旧内容写的且作者没改 → 不复用重新生成；改过的照旧复用并提示")
sl = S.validate(good_output(), BASE)
d = copy.deepcopy(BASE); d["headline"] = "改过的标题"
stale = copy.deepcopy(sl)
check("指纹不一致、没改过 → 给出原因", "按旧内容写的" in S.reuse_blocker(stale, d) and S.source_hash(BASE) in S.reuse_blocker(stale, d))
stale_edited = copy.deepcopy(sl); stale_edited["edited"] = True
check("指纹不一致、改过 → 可复用", S.reuse_blocker(stale_edited, d) == "")
check("指纹一致 → 可复用", S.reuse_blocker(sl, BASE) == "")
nohash = copy.deepcopy(sl); nohash.pop("source_hash")
check("老文件没指纹 → 可复用", S.reuse_blocker(nohash, d) == "")
r = S.revalidate(stale_edited, d)
check("复用旧稿时提示「按旧内容写的」、指纹仍是旧的", warn_of(r, "按旧内容写的") and r["source_hash"] == sl["source_hash"])
check("指纹一致时不提示", not warn_of(S.revalidate(sl, BASE), "按旧内容写的"))

tmp = tempfile.mkdtemp(prefix="daily_ai_shotlist_")
dpath = os.path.join(tmp, "digest_x.json"); out = os.path.join(tmp, "video_x.json")
json.dump(d, io.open(dpath, "w", encoding="utf-8"), ensure_ascii=False)
calls = []
_generate, _argv, _stderr, _stdout = S.generate, sys.argv, sys.stderr, sys.stdout
def fake_generate(digest, llm=None, retries=1):
    calls.append(1)
    return S.validate(good_output(), digest)
S.generate = fake_generate
def run_reuse(old):
    json.dump(old, io.open(out, "w", encoding="utf-8"), ensure_ascii=False)
    calls.clear()
    sys.argv = ["build_shotlist.py", dpath, "--out", out, "--reuse"]
    sys.stderr, sys.stdout = io.StringIO(), io.StringIO()
    try:
        S.main()
        return json.load(io.open(out, encoding="utf-8")), sys.stderr.getvalue()
    finally:
        sys.stderr, sys.stdout = _stderr, _stdout
try:
    res, err = run_reuse(stale)
    check("main --reuse：按旧内容写的、没改过 → 重新生成，stderr 说明原因", calls == [1] and not res.get("reused")
          and "按旧内容写的" in err and "重新生成" in err, err)
    res, err = run_reuse(stale_edited)
    check("main --reuse：改过的照旧复用、带提示、不调模型", calls == [] and res.get("reused") and res.get("edited")
          and any("按旧内容写的" in w for w in res["warnings"]))
    fresh = S.validate(good_output(), d)
    res, err = run_reuse(fresh)
    check("main --reuse：指纹一致 → 直接复用", calls == [] and res.get("reused") and not any("按旧内容写的" in w for w in res["warnings"]))
finally:
    S.generate, sys.argv = _generate, _argv

print("17. 概念画面上限读环境变量 SHOTLIST_CONCEPT_MAX（日播全自动设 0）")
import importlib
check("默认 3", S.CONCEPT_MAX == 3)
os.environ["SHOTLIST_CONCEPT_MAX"] = "0"
try:
    importlib.reload(S)
    o = good_output()
    for i in (3, 6):
        o["shots"][i].update({"broll": "概念画面", "visual_prompt": "黑色背景里一束光"})
    sl = S.validate(o, BASE)
    check("设 0 → 概念画面全部降为保留、提示词去掉、只提示一条", S.CONCEPT_MAX == 0
          and all(s.get("broll") != "概念画面" and "visual_prompt" not in s for s in sl["shots"])
          and len(warn_of(sl, "概念画面超过 0 镜")) == 1 and "第 4、7 镜" in warn_of(sl, "概念画面超过 0 镜")[0], sl["warnings"])
finally:
    os.environ.pop("SHOTLIST_CONCEPT_MAX", None)
    importlib.reload(S)
check("去掉环境变量后恢复默认", S.CONCEPT_MAX == 3)

print("10. 冷开场：cover_title / hook 大数字 / 导语长度 / 不预告其余几件")
o = good_output(); o["cover_title"] = "数学稿公开与三档准入"
o["shots"][0].update({"number": "722", "label": "篇模型生成的数学研究稿",
                      "narration": "OpenAI 公开了 722 篇由模型写出的数学研究稿。这些稿件来自公开征集的题目。"})
sl = S.validate(o, BASE)
check("cover_title 原样带出", sl["cover_title"] == "数学稿公开与三档准入")
check("hook 的数字和说明保留", sl["shots"][0].get("number") == "722" and sl["shots"][0].get("label") == "篇模型生成的数学研究稿")
check("正常导语不被改动、没有预告提示", "公开征集" in sl["shots"][0]["narration"] and not warn_of(sl, "预告"))
for phrase in ("另外还有 4 件。", "今天还有三件事。", "此外还有 2 条。", "今天共 5 件事。", "今天的 AI 圈。"):
    o = good_output(); o["shots"][0]["narration"] = "OpenAI 公开了 722 篇由模型写出的数学研究稿。" + phrase
    sl = S.validate(o, BASE)
    check(f"导语里的「{phrase}」整句删掉并提示", sl["shots"][0]["narration"] == "OpenAI 公开了 722 篇由模型写出的数学研究稿。" and warn_of(sl, "预告"), sl["shots"][0]["narration"])
o = good_output(); o["shots"][0]["narration"] = "OpenAI 还有一个新模型也在今天发布。这是头条。"
check("没有「另外 / 此外 / 今天」前缀的「还有一个」不误删", "还有一个" in S.validate(o, BASE)["shots"][0]["narration"])
rejected(lambda o: o["shots"][0].update({"narration": "另外还有 4 件。"}), "导语整段都是预告")
for ok_s in ("它在共 8 项基准测试中领先。", "此外还有一个更小的版本同时发布。", "这一项更新今天生效。"):
    o = good_output(); o["shots"][0]["narration"] = "OpenAI 公开了 722 篇由模型写出的数学研究稿。" + ok_s
    check(f"正常事实「{ok_s}」不误删", ok_s in S.validate(o, BASE)["shots"][0]["narration"])
o = good_output(); o["shots"][0]["narration"] = "另外还有 4 件。"
r = S.validate(o, BASE, strict=False)
check("编辑台改过的稿整段是预告：只提示不打回、不删光", r["shots"][0]["narration"] == "另外还有 4 件。" and warn_of(r, "整段都是预告"))
o = good_output(); o["shots"][0].update({"number": "99999", "label": "凭空捏造的数字"})
sl = S.validate(o, BASE)
check("hook 数字不在 digest 里 → 去掉并提示", "number" not in sl["shots"][0] and "label" not in sl["shots"][0] and warn_of(sl, "hook 的大数字"))
o = good_output(); o["cover_title"] = "字" * (S.COVER_MAX + 1)
sl = S.validate(o, BASE)
check("cover_title 太长 → 丢掉，回退 headline", sl["cover_title"] == "" and warn_of(sl, "cover_title"))
sl = S.validate(good_output(), BASE)
check("没给 cover_title → 空串 + 提示（不报错，老流程照旧）", sl["cover_title"] == "" and warn_of(sl, "没有 cover_title"))
o = good_output(); o["shots"][0]["narration"] = "OpenAI 公开了 722 篇稿件。" + para(S.HOOK_SOFT_MAX + 5)
check("导语超过 60 字只提示", warn_of(S.validate(o, BASE), "hook 导语"))
rejected(lambda o: o["shots"][0].update({"narration": "OpenAI 公开了 722 篇稿件。" + para(S.HOOK_HARD_MAX)}), "导语超过 110 字")
o = good_output(); o["shots"][0]["narration"] = "OpenAI 公开了 722 篇稿件。" + para(S.HOOK_HARD_MAX)
r_loose = S.validate(o, BASE, strict=False)
check("复用 / 编辑台改过的稿（strict=False）：导语过长只提示不打回", warn_of(r_loose, "hook 导语"))
r = S.revalidate(sl, BASE)
check("复用分镜时 cover_title 不丢", S.revalidate(dict(sl, cover_title="复用标题"), BASE)["cover_title"] == "复用标题")

print("标题截断按显示宽度、不切英文单词")
check("英文名 + 中文不被截（Anthropic公布越界分析）", S.clip_label("Anthropic公布越界分析", S.LABEL_MAX) == "Anthropic公布越界分析")
check("英文名 + 中文不被截（Chroma签约加入Replit）", S.clip_label("Chroma签约加入Replit", S.LABEL_MAX) == "Chroma签约加入Replit")
check("纯中文超长仍截到上限", S.clip_label("这是一个超过十四个字的中文章节标题啊", S.LABEL_MAX) == "这是一个超过十四个字的中文章")
check("超宽时不切进英文单词", S.clip_label("新模型发布会邀请Superintelligence", S.LABEL_MAX) == "新模型发布会邀请")

print("复述句提示（10-24 原句）")
RS = [{"kind": "chapter", "story": "s2", "narration": "接下来，OpenAI 披露一次模型利用网络配置错误的事件，以及训练环境的加固措施。"},
      {"kind": "screenshot", "story": "s2", "narration": "事件发生后，OpenAI 暂停了前沿模型训练。公司随后加固隔离环境，调整模型训练所处的网络边界。"},
      {"kind": "number", "story": "s2", "narration": "完成隔离加固后，OpenAI 于 10月1日恢复前沿强化学习训练与推理。这是公司披露的恢复时间。"},
      {"kind": "chapter", "story": "s4", "narration": "另外，Chroma 已签署加入 Replit 的最终协议，将为其智能体平台建设上下文层。"},
      {"kind": "screenshot", "story": "s4", "narration": "加入 Replit 后，团队将继续开发 ChromaDB 和 Foundation。这 2 个项目都列在此次公布的后续开发安排中。"},
      {"kind": "screenshot", "story": "s4", "narration": "与此同时，Chroma 现有云服务将在未来 60 天内逐步关闭。云服务的关闭安排，与团队加入 Replit 的计划一并公布。"},
      {"kind": "screenshot", "story": "s4", "narration": "开源 Chroma 将继续延续。Replit 承诺继续向开源项目贡献代码。"},
      {"kind": "screenshot", "story": "s3", "narration": "Claude Mythos 5 在测试中共运行了 43 次。其中 9 次出现越界行为。"}]
hits = [t for _, t in S.restated_sentences(RS)]
check("自评句「这是公司披露的恢复时间」标出", "这是公司披露的恢复时间。" in hits, hits)
check("用词重合的「云服务的关闭安排…一并公布」标出", any(t.startswith("云服务的关闭安排") for t in hits), hits)
check("带新事实的第二句不标（新英文名 / 新数字）", not any("Replit 承诺" in t or "9 次" in t for t in hits), hits)
check("限定句不算复述（98% 只针对这类轨迹）", not S.restated_sentences([{"kind": "number", "story": "s3", "narration": "在攻击已经开始的重放轨迹中，98% 继续攻击。这个比例只针对这类轨迹，不是全部测试运行的攻击率。"}]))
check("术语解释句不算复述（10-25：这项指标衡量……）", not S.restated_sentences([
      {"kind": "chapter", "story": "s2", "narration": "接下来，GVS5H公布了多个Qwen模型协作解题的测试结果。"},
      {"kind": "screenshot", "story": "s2", "narration": "据GVS5H项目介绍，测试选取最新100道LiveCodeBench难题，使用5个Qwen3.8-27B实例共同完成任务。"},
      {"kind": "number", "story": "s2", "narration": "项目报告称，首次作答通过率，也就是pass@1，从66.8%升至92.4%。这项指标衡量模型第一次提交答案时的通过情况。"}]))
check("报实验结果的句子不算复述（10-25：这项实验使……）", not S.restated_sentences([{"kind": "screenshot", "story": "s4", "narration": "研究让模型反复用自己生成的语言做训练实验。"},
      {"kind": "quote", "story": "s4", "narration": "研究者让模型在自己的输出上继续训练。这项实验使模型的语言行为进一步偏离人类写作。"}]))
check("每镜第一句不参与", not any(t.startswith(("事件发生后", "完成隔离加固后", "与此同时")) for t in hits), hits)
o = good_output(); o["shots"][2]["narration"] = o["shots"][2]["narration"].rstrip("。") + "。这是公司披露的时间。"
check("validate 只提示、不打回", any("疑似复述" in w for w in S.validate(o, BASE)["warnings"]))

print(f"\n{ok} passed, {fail} failed")
sys.exit(1 if fail else 0)
