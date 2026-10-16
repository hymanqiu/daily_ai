# -*- coding: utf-8 -*-
"""新闻视频分镜表（build_shotlist.py）· 校验闸门。

核心不变量：分镜表里的每个 url、数字、引语都必须真实出自 digest；作者判断逐字保留；
未审核的判断 take_approved=false。全部离线，用假模型输出，不联网、不需要密钥。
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
            {"kind": "take", "narration": "先说我的看法。" + TAKE},
            {"kind": "chapter", "story": "s1", "label": "数学研究稿公开", "narration": para(85)},
            {"kind": "screenshot", "story": "s1", "narration": "OpenAI 公开了 API 文档和 722 篇稿件。" + para(100)},
            {"kind": "number", "story": "s1", "number": "722", "label": "篇数学研究稿", "narration": para(110)},
            {"kind": "screenshot", "story": "s1", "narration": para(115)},
            {"kind": "chapter", "story": "s2", "label": "安全能力三档准入", "narration": para(95)},
            {"kind": "screenshot", "story": "s2", "narration": para(110)},
            {"kind": "quote", "story": "s2", "quote": POOL[U2]["summary"].split("。")[0][:50], "narration": para(115)},
            {"kind": "screenshot", "story": "s2", "narration": para(110)},
            {"kind": "number", "story": "s2", "number": "12.9", "label": "万个已验证漏洞", "narration": para(115)},
            {"kind": "screenshot", "story": "s2", "narration": para(110)},
            {"kind": "number", "story": "s1", "number": "372", "label": "组相关结果", "narration": para(115)},
            {"kind": "screenshot", "story": "s1", "narration": para(110)},
            {"kind": "outro", "narration": "接下来我会盯着形式化证明的进度。"},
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
check("第一镜是 take 且逐字含判断", sl["shots"][0]["kind"] == "take" and TAKE in sl["shots"][0]["narration"])
check("outro 补上固定结束语", sl["shots"][-1]["narration"].endswith(S.CLOSING))
check("朗读版把 API 拆成字母、字幕保留原文",
      "A P I" in sl["shots"][2]["tts_text"] and "API" in sl["shots"][2]["narration"])
check("朗读版不拆 GPU 这类常念缩写", S.tts_text("GPU 和 OpenAI") == "GPU 和 OpenAI")
check("未审核 → take_approved=false", sl["take_approved"] is False)
check("story 带上标题与来源", sl["stories"][0]["title"] == POOL[U1]["title"] and sl["stories"][0]["url"] == U1)
check("story 带上英文摘要（抓画面时挑原文划亮用），去掉 HTML 标签",
      bool(POOL[U1]["summary_en"]) and sl["stories"][0]["summary_en"] == POOL[U1]["summary_en"]
      and "<span" not in sl["stories"][0]["summary_en"])
check("英文摘要不进分镜表的模型提示（旁白只用中文 digest）", "summary_en" not in json.dumps(S.slim_digest(BASE)))
check("旁白总字数在区间内", S.TOTAL_MIN <= sl["narration_chars"] <= S.TOTAL_MAX, sl["narration_chars"])

print("2. 已审核判断 → take_approved=true")
d = copy.deepcopy(BASE); d["my_take"]["approved"] = True
check("approved:true 透传", S.validate(good_output(), d)["take_approved"] is True)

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
o = good_output(); o["shots"][0]["narration"] = "我觉得这批稿子数量不重要。" + para(40)
sl = S.validate(o, BASE)
check("take 镜头改写了判断 → 替换回原文", sl["shots"][0]["narration"] == TAKE)

print("4. 结构与篇幅问题整篇打回")
def rejected(mutate, name):
    o = good_output(); mutate(o)
    try:
        S.validate(o, BASE); check(name, False, "没有打回")
    except S.ShotlistError as e:
        check(name, True, str(e))
rejected(lambda o: o["shots"].pop(0), "有判断时第一镜不是 take")
rejected(lambda o: o["shots"].pop(-1), "缺 outro")
rejected(lambda o: o["shots"].__setitem__(3, {"kind": "screenshot", "story": "s1", "narration": "素材没有给出原因。" + para(40)}),
         "旁白带流程说明句")
rejected(lambda o: [o["shots"].__setitem__(i, dict(o["shots"][i], narration=para(300))) for i in (2,)], "单镜超过硬上限")
rejected(lambda o: [o["shots"].__setitem__(i, dict(o["shots"][i], narration=para(35))) for i in range(1, 13)], "总字数不足")
rejected(lambda o: o.__setitem__("stories", o["stories"][:1]), "只有一件事")
def no_shot(o):
    o["shots"] = [s for s in o["shots"] if not (s["kind"] == "screenshot" and s["story"] == "s2")]
rejected(no_shot, "某件事没有截图镜头")

print("5. 没有作者判断时用 hook 开场")
d = copy.deepcopy(BASE); d.pop("my_take")
o = good_output(); o["shots"][0] = {"kind": "hook", "narration": "OpenAI 一次公开了 722 篇由模型写出的数学研究稿。" + para(30)}
sl = S.validate(o, d)
check("hook 开场通过且 take 为空", sl["shots"][0]["kind"] == "hook" and sl["take"] == "")
o = good_output(); o["shots"][0] = {"kind": "take", "narration": "先说我的看法。" + para(40)}
check("没有判断却写 take → 改为 hook", S.validate(o, d)["shots"][0]["kind"] == "hook")

print("6. prompt 组装：带安全约束、判断、真实 url，不带 HTML")
p = S.build_prompt(BASE)
check("含安全约束与 take 标签", "安全约束" in p and f"<take>\n{TAKE}\n</take>" in p)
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

print("8. 结束语差几个字 → 整句替换，不重复念；「不构成威胁」不算免责句")
o = good_output(); o["shots"][-1]["narration"] = "我会继续盯着验证进度。以上就是今天的一手AI日报，明天见！"
n = S.validate(o, BASE)["shots"][-1]["narration"]
check("结束语只出现一次且为标准句", n.count("以上就是") == 1 and n.endswith(S.CLOSING) and n.startswith("我会继续盯着验证进度。"))
o = good_output(); o["shots"][2]["narration"] = "基金会说这些请求不构成威胁，但加剧了负载。" + para(70)
check("「不构成威胁」不被当成免责句打回", S.validate(o, BASE)["shots"][2]["narration"].startswith("基金会说"))

print("9. 复用已有分镜：编号沿用、改过的旁白保留、判断换成最新、内容指纹")
sl = S.validate(good_output(), BASE)
sl["shots"][2]["narration"] = "我改过的这一镜旁白。" + para(100)
sl["shots"][6]["narration"] = para(155); sl["shots"][8]["narration"] = para(155)   # 补足篇幅，下面删一镜后仍 ≥ 下限
del sl["shots"][4]                                    # 删掉第 5 镜
sl["edited"] = True
d = copy.deepcopy(BASE); d["my_take"]["zh"] = "这是作者改过并批准的判断。"; d["my_take"]["approved"] = True
r = S.revalidate(sl, d)
ids = [s["id"] for s in r["shots"]]
check("编号沿用、删掉的号空出来", ids[:6] == [1, 2, 3, 4, 6, 7], ids)
check("改过的旁白保留", r["shots"][2]["narration"].startswith("我改过的这一镜旁白。"))
check("判断那一镜换成最新批准的原文", r["shots"][0]["narration"] == "这是作者改过并批准的判断。" and r["take_approved"])
check("reused / edited 标记", r["reused"] and r["edited"])
check("内容指纹随判断 / 正文变化", S.source_hash(BASE) != S.source_hash(d) and S.source_hash(BASE) == S.source_hash(copy.deepcopy(BASE)))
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

print(f"\n{ok} passed, {fail} failed")
sys.exit(1 if fail else 0)
