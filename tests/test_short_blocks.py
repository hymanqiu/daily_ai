#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""竖屏积木版（scripts/short_blocks.py）：短稿 → 分镜、竖屏字数限制、兜底、渲染命令、接进 build_short / 手机发布包。不联网、不渲染。"""
import os, sys, io, json, shutil, tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "scripts"))
os.chdir(ROOT)
os.environ["DAILY_AI_USAGE"] = "0"
import short_blocks as SB, build_short as BS, daily_blocks as DB  # noqa: E402

ok = fail = 0
def check(n, c, e=""):
    global ok, fail
    if c:
        ok += 1; print(f"  ✓ {n}")
    else:
        fail += 1; print(f"  ✗ {n} {e}")

TMP = tempfile.mkdtemp(prefix="short_blocks_")
shots = os.path.join(TMP, "shots"); os.makedirs(shots)
for f in ("shot_03.png", "fx_05.mp4"):
    open(os.path.join(shots, f), "wb").write(b"x")
SCRIPT = {"hook": {"big": "OpenAI验证内核漏洞", "number": "948个"}, "lines": [
    {"text": "OpenAI称一次验证948个Linux内核提权漏洞。", "visual": "hook"},
    {"text": "这类漏洞能让普通本地用户，获取系统最高权限。", "visual": "page:3"},
    {"text": "自动化流程从发现漏洞，到复现、生成利用程序和候选补丁。", "visual": "fx:5"},
    {"text": "接口费，摘要写约121万美元。", "visual": "number", "number": "121万美元", "label": "摘要所列接口费"},
    {"text": "安全研究员仍需人工审查结果。", "visual": "quote", "quote": "漏洞筛选和验证仍是瓶颈"}]}
rs = BS.with_take(SCRIPT, "机器查得再快，节奏还是卡在人工审查。")
spans, total = BS.timeline(rs, [4.0, 4.0, 5.0, 4.0, 4.0, 4.0])
segs = BS.segments(rs, spans, total)
ASSETS = [{"id": "page:3", "kind": "page", "file": "shot_03.png", "host": "openai.com"}, {"id": "fx:5", "kind": "fx", "file": "fx_05.mp4", "host": "openai.com"}]
ran = []
def run(cmd, check=True):
    ran.append(cmd); open(cmd[-1], "wb").write(b"x")

print("\n竖屏放不放得下")
check("数字卡 → number，数字按原样拼回", SB.fit_vertical({"block": "bigNumber", "props": {"label": "接口费", "value": 121, "decimals": 0, "suffix": " 万美元"}})
      == ("number", {"number": "121万美元", "label": "接口费"}))
check("要点每条不超过 14 字才用", SB.fit_vertical({"block": "points", "props": {"title": "自动化流程", "points": ["发现并复现漏洞", "生成候选补丁"]}})[0] == "points"
      and SB.fit_vertical({"block": "points", "props": {"title": "自动化流程", "points": ["这一条明显超过了竖屏一行放得下的十四个字", "短的"]}}) is None)
check("关键词每行不超过 8 字", SB.fit_vertical({"block": "title", "props": {"lines": ["拿到最高权限"]}})[0] == "keyword"
      and SB.fit_vertical({"block": "title", "props": {"lines": ["普通本地用户拿到最高权限"]}}) is None)
check("图表类竖屏不用", SB.fit_vertical({"block": "relationGraph", "props": {}}) is None and SB.fit_vertical(None) is None)

print("\n短稿 → 分镜")
calls = []
def llm(prompt, label=""):
    calls.append(prompt)
    return json.dumps({"scenes": [{"id": "v01", "block": "keyword", "lines": ["拿到最高权限"]},
                                  {"id": "v02", "block": "points", "title": "自动化流程", "points": ["发现并复现漏洞", "生成候选补丁"], "bg": "机房"}]})
pub = os.path.join(TMP, "pub")
b = SB.build_board(rs, segs, spans, ASSETS, shots, pub, "OpenAI验证948个Linux内核提权漏洞", "NeuronX", "11.24", source="摘要", llm=llm, outro="关注", log=lambda *a: None, run=run)
kinds = [s["kind"] for s in b["scenes"]]
check("钩子 / 数字 / 引语 / 观点 / 结尾直接用短稿，其余用模型配的", kinds == ["hook", "keyword", "points", "number", "quote", "quote", "end"], kinds)
check("钩子带原文数字，观点标「我的看法」", b["scenes"][0]["props"] == {"big": "OpenAI验证内核漏洞", "number": "948个"} and b["scenes"][5]["props"]["who"] == "我的看法")
check("总时长对得上（逐帧）", abs(sum(s["dur"] for s in b["scenes"]) - total) < 0.05, (sum(s["dur"] for s in b["scenes"]), total))
check("每句都有字幕，时间在场景内", all(s.get("cues") for s in b["scenes"][:-1]) and all(c["t"] >= 0 and c["t"] < s["dur"] for s in b["scenes"] for c in s.get("cues") or []))
check("提示词里带了竖屏的限制，且不要背景描述", "竖屏" in calls[0] and "不要" in calls[0] and "`bg`" in calls[0])
check("挂着 AI 合成配音的标识", b["meta"]["tag"] == "AI 合成配音")

print("\n兜底：模型不可用 / 给的放不下 → 用这句原来的真实画面")
ran.clear()
b0 = SB.build_board(rs, segs, spans, ASSETS, shots, pub, "标题", "NeuronX", "11.24", llm=None, log=lambda *a: None, run=run)
s1, s2 = b0["scenes"][1], b0["scenes"][2]
check("截图句 → 画框里放截图（裁成一屏）", s1["kind"] == "footage" and s1["footage"]["src"].endswith("page_3.jpg") and s1["footage"]["credit"] == "openai.com", s1)
check("划亮句 → 放划亮片段，最后一帧多停", s2["kind"] == "footage" and s2["footage"]["src"].endswith("fx_5.mp4") and any("tpad=stop_mode=clone" in " ".join(c) for c in ran), s2)
b1 = SB.build_board(rs, segs, spans, [], shots, pub, "标题", "NeuronX", "11.24", llm=None, log=lambda *a: None, run=run)
check("连画面都没有 → 关键词卡，每行不超 8 字", b1["scenes"][1]["kind"] == "keyword" and all(DB.flen(x) <= SB.KEY_MAX for x in b1["scenes"][1]["props"]["lines"]), b1["scenes"][1])

import time as _time
SB.PLAN_TIMEOUT = 0.3
def slow(prompt, label=""):
    _time.sleep(1.5); return "{}"
t0 = _time.time()
bs = SB.build_board(rs, segs, spans, ASSETS, shots, pub, "标题", "NeuronX", "11.24", llm=slow, log=lambda *a: None, run=run)
check("模型迟迟不回 → 到点不等，用真实画面，不拖住正式版", _time.time() - t0 < 1.2 and bs["scenes"][1]["kind"] == "footage", _time.time() - t0)
src0 = io.open("scripts/build_short.py", encoding="utf-8").read()
check("积木版排在 short.json 落盘之后", src0.index("json.dump(meta, f, ensure_ascii=False, indent=2)") < src0.index("import short_blocks as SB"))

print("\n渲染命令")
cmds = []
SB.render(b, pub, "a.wav", os.path.join(TMP, "out.mp4"), total, remotion=lambda a, timeout=0: cmds.append(("r", a)), ffmpeg=lambda a, cwd: cmds.append(("f", a)))
check("Remotion 渲 FinShort，再配旁白", cmds[0][1][:4] == ["render", "src/fin/index.tsx", "FinShort", os.path.join(TMP, "blocks_silent.mp4")]
      and "a.wav" in cmds[1][1] and cmds[1][1][-1].endswith("out.mp4"))

print("\n接线")
src = io.open("scripts/build_short.py", encoding="utf-8").read()
check("build_short 里积木版包在 try 里：出不来不影响正式版", "import short_blocks as SB" in src and "积木版没出成（不影响正式版）" in src)
pp = io.open("scripts/send_phone_pack.py", encoding="utf-8").read()
check("手机发布包多发一条积木版，标明对比用", "_short_blocks.mp4" in pp and "对比用，不用发" in pp)
idx = io.open("video_fx/src/fin/index.tsx", encoding="utf-8").read()
check("FinShort 注册成 1080×1920 的合成", 'id="FinShort"' in idx and "width={VW}" in idx and "height={VH}" in idx)

shutil.rmtree(TMP, ignore_errors=True)
print(f"\n{ok} passed, {fail} failed")
sys.exit(1 if fail else 0)
