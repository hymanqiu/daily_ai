#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""日报积木版（scripts/daily_blocks.py）：切段、模型配画面的校验、兜底、拼出来的分镜表能过规范校验。不联网、不渲染。"""
import os, sys, json, shutil, tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "scripts"))
_TMP = tempfile.mkdtemp(prefix="daily_blocks_test_")
os.environ["FIN_OUTPUT_DIR"] = os.path.join(_TMP, "fin")
import daily_blocks as DB, fin_video as FV  # noqa: E402

ok = fail = 0
def check(n, c, e=""):
    global ok, fail
    if c:
        ok += 1; print(f"  ✓ {n}")
    else:
        fail += 1; print(f"  ✗ {n} {e}")

print("\n小工具")
check("数字带单位拆开，不换算", DB.parse_number("50亿美元") == {"value": 50, "decimals": 0, "suffix": " 亿美元"}
      and DB.parse_number("58.8")["decimals"] == 1 and DB.parse_number("没有数字") is None)
check("标题排两行，每行不超 12 字", DB.two_lines("智能体花钱做研究") == ["智能体花钱做研究"] and all(DB.flen(x) <= 12 for x in DB.two_lines("争议指向测试期间，安全防护是否到位"))
      and DB.two_lines("这是一行怎么排都排不进两行十二个字的非常非常长的标题") is None)

print("\n切段")
shot = {"id": 3, "start": 10.0, "dur": 9.0, "cues": [{"start": 10.0, "dur": 4.0, "text": "第一句，"}, {"start": 14.0, "dur": 2.6, "text": "第二句，"}, {"start": 16.6, "dur": 2.4, "text": "第三句。"}]}
parts = DB.parts_of(shot, 19.0)
check("9 秒的一镜拆成两段，都不短于下限", len(parts) == 2 and all(b - a >= DB.MIN_PART for a, b, _ in parts) and parts[0][0] == 10.0 and parts[-1][1] == 19.0, parts)
check("不到 6 秒不拆", len(DB.parts_of(dict(shot, cues=shot["cues"][:1]), 15.0)) == 1)
check("字幕时间换成相对场景起点", DB.scene_cues(shot["cues"][1:], 14.0, 19.0)[0] == {"t": 0.0, "d": 2.6, "text": "第二句，"})

print("\n模型配的画面逐项校验")
HAY = "Isomorphic获50亿美元C轮融资Isomorphic Labs 完成 50亿美元C轮融资。这家2021年从 DeepMind 分拆的公司，5月刚完成21亿美元B轮融资。"
v = DB.validate_scene
check("数字卡：原文里有 → 过", v({"block": "bigNumber", "number": "50亿美元", "label": "C轮融资额"}, HAY)[0]["props"]["value"] == 50)
check("数字卡：原文里没有的数 → 拦", v({"block": "bigNumber", "number": "60亿美元", "label": "C轮融资额"}, HAY)[0] is None)
check("数字卡：说明里夹了原文没有的名字 → 拦", v({"block": "bigNumber", "number": "50亿美元", "label": "Sequoia领投的金额"}, HAY)[0] is None)
r, why = v({"block": "barCompare", "title": "两轮融资", "items": [{"label": "B轮", "value": "21亿美元"}, {"label": "C轮", "value": "50亿美元"}]}, HAY)
check("对比：同单位、逐字 → 过，大的标金", r and r["block"] == "barCompare" and r["props"]["items"][1].get("tone") == "gold", why)
check("对比：编了一个数 → 拦", v({"block": "barCompare", "items": [{"label": "B轮", "value": "21亿美元"}, {"label": "C轮", "value": "55亿美元"}]}, HAY)[0] is None)
r, why = v({"block": "timeline", "title": "来路", "items": [{"date": "2021年", "label": "从 DeepMind 分拆"}, {"date": "5月", "label": "B轮融资"}]}, HAY)
check("时间线 → 过", r and r["block"] == "timeline", why)
check("关系图只有两个对象 → 拦", v({"block": "relationGraph", "title": "分拆", "nodes": ["Isomorphic", "DeepMind"],
                                  "edges": [{"from": "Isomorphic", "to": "DeepMind", "label": "分拆"}]}, HAY)[0] is None)
check("要点：两条以上、不夹带新事实 → 过，画成列表", v({"block": "points", "title": "钱怎么用", "points": ["开发药物设计引擎", "拓展药物类型"]}, HAY)[0]["block"] == "points")
check("要点：只有一条 → 拦", v({"block": "points", "title": "x", "points": ["一条"]}, HAY)[0] is None)
check("关键词：超过 12 字 → 拦", v({"block": "keyword", "lines": ["这一行明显超过了十二个全宽字的上限"]}, HAY)[0] is None)
check("关键词：夹了原文没有的数 → 拦", v({"block": "keyword", "lines": ["融资 99 亿"]}, HAY)[0] is None)
check("未知类型 → 拦", v({"block": "pieChart"}, HAY)[0] is None)
check("背景描述：通用场景 → 过", DB.validate_bg("洁净的药物研究实验室，玻璃器皿", HAY) == "洁净的药物研究实验室，玻璃器皿")
check("背景描述：出现新闻里的名字 / 数字 / 太长 → 不用", DB.validate_bg("DeepMind 的办公室", HAY) is None and DB.validate_bg("2021 年的实验室", HAY) is None
      and DB.validate_bg("很" * 61, HAY) is None)

print("\n打回重写 + 兜底")
calls = []
def llm(prompt, label=""):
    calls.append((label, prompt))
    if len(calls) == 1:
        return json.dumps({"scenes": [{"id": "a", "block": "bigNumber", "number": "50亿美元", "label": "C轮融资额", "bg": "实验室"},
                                      {"id": "b", "block": "bigNumber", "number": "77亿美元", "label": "编的"}]})
    return "```json\n" + json.dumps({"scenes": [{"id": "b", "block": "keyword", "lines": ["还是编 88 亿"]}]}) + "\n```"
info = {"s1": {"title": "Isomorphic获50亿美元C轮融资", "summary": HAY, "hay": HAY}}
got = DB.plan_scenes([{"id": "a", "story": "s1", "text": "x"}, {"id": "b", "story": "s1", "text": "y"}], info, llm, log=lambda *a: None)
check("过了的留下（带背景），没过的只把那一段打回一次", set(got) == {"a"} and got["a"]["bg"] == "实验室" and len(calls) == 2
      and '"id": "b"' in calls[1][1] and '"id": "a"' not in calls[1][1].split("<parts>")[1].split("</parts>")[0], got)
check("打回时把原因告诉模型", "不在原文里" in calls[1][1])
def boom(prompt, label=""):
    raise RuntimeError("模型挂了")
check("模型挂了 → 空（全走兜底），不抛", DB.plan_scenes([{"id": "a", "story": "s1", "text": "x"}], info, boom, log=lambda *a: None) == {})

print("\n整条：分镜表 → 积木分镜表")
sl = {"date": "2026-11-17", "headline": "测试", "stories": [{"id": "s1", "title": "Isomorphic获50亿美元C轮融资", "url": "https://techcrunch.com/x", "source": "TechCrunch"}],
      "audio": {"duration_sec": 24.0},
      "shots": [
          {"id": 1, "kind": "hook", "start": 0.0, "dur": 4.0, "number": "50亿美元", "label": "C轮融资额", "narration": "开场。", "cues": [{"start": 0.0, "dur": 4.0, "text": "开场。"}]},
          {"id": 2, "kind": "chapter", "story": "s1", "start": 4.0, "dur": 3.0, "label": "药物研发融资", "narration": "先看融资。", "cues": [{"start": 4.0, "dur": 3.0, "text": "先看融资。"}]},
          {"id": 3, "kind": "screenshot", "story": "s1", "start": 7.0, "dur": 9.0, "narration": "这家公司2021年从 DeepMind 分拆，5月刚完成21亿美元B轮融资，现在又融了一轮。",
           "cues": [{"start": 7.0, "dur": 4.0, "text": "这家公司2021年从 DeepMind 分拆，"}, {"start": 11.0, "dur": 2.6, "text": "5月刚完成21亿美元B轮融资，"}, {"start": 13.6, "dur": 2.4, "text": "现在又融了一轮。"}]},
          {"id": 4, "kind": "outro", "start": 16.0, "dur": 8.0, "narration": "明天见。", "cues": [{"start": 16.0, "dur": 4.0, "text": "后续关注，"}, {"start": 20.0, "dur": 4.0, "text": "明天见。"}]}]}
def llm2(prompt, label=""):
    return json.dumps({"scenes": [{"id": "s03", "block": "timeline", "title": "来路", "items": [{"date": "2021年", "label": "从 DeepMind 分拆"}, {"date": "5月", "label": "B轮融资"}]},
                                  {"id": "s03a", "block": "bigNumber", "number": "21亿美元", "label": "5月的B轮融资", "bg": "药物研究实验室"}]})
sb = DB.build(sl, os.path.join(_TMP, "shots"), slug="t_daily", llm=llm2, log=lambda *a: None)
blocks = [s["block"] for s in sb["scenes"]]
check("开场数字 / 章节固定，其余用模型配的", blocks == ["bigNumber", "title", "timeline", "bigNumber", "outro", "title"], blocks)
check("总时长对得上配音（逐帧对齐）", abs(FV.total_sec(sb) - (24.0 + DB.TAIL_SEC)) < 0.05, FV.total_sec(sb))
check("背景描述变成 footage.gen", sb["scenes"][3].get("footage") == {"gen": {"subject": "药物研究实验室"}})
errors, warnings = FV.lint(sb)
check("拼出来的分镜表过规范校验", not errors, errors)
sb0 = DB.build(sl, os.path.join(_TMP, "shots"), slug="t_daily", llm=None, log=lambda *a: None)
check("不调模型 → 兜底成标题卡，照样过校验", [s["block"] for s in sb0["scenes"]][2:4] == ["title", "title"] and not FV.lint(sb0)[0], FV.lint(sb0)[0])
os.makedirs(os.path.join(_TMP, "shots"), exist_ok=True)
open(os.path.join(_TMP, "shots", "fx_03.mp4"), "wb").write(b"x")
ran = []
sb1 = DB.build(sl, os.path.join(_TMP, "shots"), slug="t_daily", llm=llm2, log=lambda *a: None, run=lambda cmd, check=True: ran.append(cmd))
s3 = sb1["scenes"][2]
check("这一镜有原文划亮 → 第一段直接用它，不压标题", s3["block"] == "footage" and s3["footage"]["src"] == os.path.join("media", "fx_03.mp4")
      and s3["props"].get("quiet") is True and any("tpad=stop_mode=clone" in " ".join(c) for c in ran), s3)
check("……照样过规范校验", not FV.lint(sb1)[0], FV.lint(sb1)[0])
os.remove(os.path.join(_TMP, "shots", "fx_03.mp4"))
e2, w2 = DB.soften_long_scenes(["s10a：这个画面 6.9 秒，超过 6.5 秒不切换（把旁白拆成两个场景）", "s11：这个画面 9.4 秒，超过 6.5 秒不切换（把旁白拆成两个场景）",
                                "s12：bigNumber 缺必填字段 value"], ["旧警告"])
check("切不动的长句（≤ 9 秒）降成警告，更长的和别的错误照拦", len(e2) == 2 and "9.4" in e2[0] and "缺必填字段" in e2[1]
      and w2[0] == "旧警告" and "6.9 秒" in w2[1] and "照出" in w2[1], (e2, w2))
src = open(os.path.join(ROOT, "prompts", "build-blocks.md"), encoding="utf-8").read()
check("提示词列的画面类型和代码一致", all(f"`{b}`" in src for b in DB.PLAN_BLOCKS) and all(k in src for k in ("{{STORIES}}", "{{PARTS}}", "{{FEEDBACK}}")))

shutil.rmtree(_TMP, ignore_errors=True)
print(f"\n{ok} passed, {fail} failed")
sys.exit(1 if fail else 0)
