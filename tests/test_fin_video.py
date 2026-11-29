# -*- coding: utf-8 -*-
"""财经视频流水线（scripts/fin_*.py）：取数解析、时间轴、审美规范校验、素材拆镜头、质检判定、积木登记不漂移。

全程离线：行情 / 财报 / 素材检索都用手写的假响应；需要 ffmpeg 的用例没有 ffmpeg 就跳过。
"""
import os, sys, re, io, json, copy, shutil, tempfile

_HERE = os.path.dirname(os.path.abspath(__file__))
_ROOT = os.path.dirname(_HERE)
sys.path.insert(0, os.path.join(_ROOT, "scripts"))
os.chdir(_ROOT)
_TMP = tempfile.mkdtemp(prefix="fin_video_test_")
os.environ["FIN_OUTPUT_DIR"] = os.path.join(_TMP, "out")       # 工程目录指到临时目录，不碰 output/
os.environ.pop("TTS_PROVIDER", None)

import fin_data as D, fin_video as V, fin_footage as FT, fin_qc as Q

ok = fail = 0
def check(n, c, e=""):
    global ok, fail
    if c: ok += 1; print(f"  ✓ {n}")
    else: fail += 1; print(f"  ✗ {n}  {e}")

# ───────────────────────── 取数 ─────────────────────────
print("取数 · Yahoo 行情解析")
def yahoo(ts_vals):
    return json.dumps({"chart": {"result": [{"timestamp": [t for t, _ in ts_vals],
            "indicators": {"quote": [{"close": [v for _, v in ts_vals]}], "adjclose": [{"adjclose": [v for _, v in ts_vals]}]}}], "error": None}})
DAY = 86400
T0 = 1672704000                                               # 2023-01-03 00:00 UTC
rows = D.parse_yahoo(yahoo([(T0, 10.0), (T0 + DAY, None), (T0 + 2 * DAY, 12.0), (T0 + 2 * DAY + 60, 12.5)]))
check("空值丢掉、同一天留最后一条", rows == [("2023-01-03", 10.0), ("2023-01-05", 12.5)], rows)
env = D.fetch_prices("NVDA", "2023-01-01", "2023-01-10", "1d", fetch=lambda url, **k: yahoo([(T0, 10.0), (T0 + DAY, 11.0)]))
check("信封带来源 / 日期 / 核验级别", env["source"]["status"] == "ok" and env["source"]["asOf"] == "2023-01-04" and env["verification"] == "api"
      and "Yahoo" in env["source"]["name"] and len(env["points"]) == 2, env)
def boom(url, **k): raise RuntimeError("403 blocked")
env = D.fetch_prices("NVDA", "2023-01-01", "2023-01-10", "1d", fetch=boom)
check("取不到 → 未取得（不补数）", env["source"]["status"] == "未取得" and env["points"] == [] and "403" in env["reason"], env)
try:
    D.parse_yahoo(json.dumps({"chart": {"result": None}})); check("空 result 抛错", False)
except ValueError:
    check("空 result 抛错", True)

print("取数 · 周线 / 月线重采样（日期必须是真实交易日）")
daily = [("2026-09-28", 228.86), ("2026-09-30", 228.38), ("2026-10-02", 233.95), ("2026-10-05", 238.90), ("2026-10-06", 239.24), ("2026-10-09", 229.28)]
check("周线 = 每周最后一个交易日的收盘、日期是那一天", D.resample_last(daily, "1wk") == [("2026-10-02", 233.95), ("2026-10-09", 229.28)], D.resample_last(daily, "1wk"))
check("月线同理", D.resample_last(daily, "1mo") == [("2026-09-30", 228.38), ("2026-10-09", 229.28)])
check("日线原样", D.resample_last(daily, "1d") == daily)
seen = []
def spy(url, **k):
    seen.append(url); return yahoo([(T0, 10.0), (T0 + DAY, 11.0), (T0 + 7 * DAY, 12.0)])
env = D.fetch_prices("NVDA", "2023-01-01", "2023-01-20", "1wk", fetch=spy)
check("周线也是取日线后自己重采样（不用 Yahoo 的 1wk）", "interval=1d" in seen[0] and [p_["t"] for p_ in env["points"]] == ["2023-01-04", "2023-01-10"], (seen, env["points"]))

print("取数 · 赛跑图归一")
frames = D.build_race({"A": [("2023-01-10", 10.0), ("2023-01-31", 20.0), ("2023-02-28", 30.0)],
                       "B": [("2023-01-31", 50.0), ("2023-02-28", 25.0), ("2023-03-31", 99.0)]}, 100)
check("按月取最后一个值、起点归一、只留共同月份", frames == [{"t": "2023-01", "values": {"A": 100.0, "B": 100.0}},
                                              {"t": "2023-02", "values": {"A": 150.0, "B": 50.0}}], frames)
calls = []
def flaky(url, **k):
    calls.append(url)
    if "BBB" in url: raise RuntimeError("boom")
    return yahoo([(T0, 10.0), (T0 + 40 * DAY, 11.0)])
env = D.fetch_race(["AAA", "BBB"], "2023-01-01", "2023-03-01", 100, fetch=flaky)
check("少一家 → 整份未取得（不悄悄少画一条）", env["source"]["status"] == "未取得" and "BBB" in env["reason"] and env["frames"] == [], env)
check("赛跑图取的是日线", all("interval=1d" in u for u in calls), calls)

print("取数 · FRED / SEC")
check("FRED：'.' 当天无数据跳过", D.parse_fred_csv("observation_date,DGS10\n2026-01-02,4.1\n2026-01-03,.\n2026-01-05,4.2\n") == [("2026-01-02", 4.1), ("2026-01-05", 4.2)])
sec = json.dumps({"facts": {"us-gaap": {"Revenues": {"units": {"USD": [
    {"start": "2026-02-01", "end": "2026-04-26", "val": 1, "form": "10-Q", "filed": "2026-05-20", "fp": "Q1", "fy": 2027},
    {"start": "2026-02-01", "end": "2026-04-26", "val": 2, "form": "10-Q", "filed": "2026-08-20", "fp": "Q1", "fy": 2027},
    {"start": "2026-04-27", "end": "2026-07-26", "val": 3, "form": "8-K", "filed": "2026-08-26"}]}}}}})
r = D.parse_sec_concept(sec, "Revenues")
check("SEC：同一期取最新申报、只要 10-*", len(r) == 1 and r[0]["v"] == 2, r)
os.environ.pop("SEC_USER_AGENT", None)
check("SEC：没设联系方式 → 未取得", D.fetch_sec("1045810", "Revenues")["source"]["status"] == "未取得")

# ───────────────────────── 时间轴 ─────────────────────────
print("\n时间轴 · 估时长 / 切字幕")
check("数字按中文读法算拍数", [V._number_beats(n, False) for n in ("100", "802", "962", "7000")] == [2, 4, 5, 2])
check("年份逐位念", V._number_beats("2023", True) == 4)
e = V.estimate_sec("AI 的钱，是不是在几家公司之间**转圈**？")
check("估时长在合理范围", 2.5 < e < 4.0, e)
cues = V.split_cues("但从九月底的高点算起，**七周**时间，它跌掉了**三分之一**。", 5.0)
check("按标点切三句、保留 ** 标记、去掉句尾逗号句号", [c["text"] for c in cues] == ["但从九月底的高点算起", "**七周**时间", "它跌掉了**三分之一**"], cues)
check("字幕时间首尾相接、不超出配音", abs(cues[-1]["t"] + cues[-1]["d"] - 5.0) < 0.01 and all(abs(a["t"] + a["d"] - b["t"]) < 0.01 for a, b in zip(cues, cues[1:])))
check("太短的并到前一句", [c["text"] for c in V.split_cues("一个圈，闭合了。", 2.0)] == ["一个圈，闭合了"])

SB_PATH = "data/finvideo/ai-money-loop/storyboard.json"
sample = V.load(SB_PATH)
sb = copy.deepcopy(sample)
voiced = V.build_timeline(sb, voice="off", log=lambda *a: None)
check("没配音引擎：只出字幕不出人声", voiced is False and "narration" not in sb["audio"])
check("每个场景都有时长和字幕", all(s["dur"] >= V.MIN_SCENE and s["cues"] for s in sb["scenes"]))

if shutil.which("ffmpeg"):
    import subprocess
    def fake_synth(text, out):
        subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-f", "lavfi", "-i", "sine=f=220:d=3.2", out], check=True)
        return 3.2
    sb2 = copy.deepcopy(sample); sb2["scenes"] = sb2["scenes"][:3]; sb2["meta"]["slug"] = "t_voice"
    V.build_timeline(sb2, voice="on", synth=fake_synth)
    nar = os.path.join(V.work_dir(sb2), "narration.mp3")
    check("有人声：场景时长 = 配音 + 气口", all(abs(s["dur"] - (3.2 + V.GAP)) < 0.01 for s in sb2["scenes"]), [s["dur"] for s in sb2["scenes"]])
    check("人声总长和画面总长对齐", abs(V.ffprobe_dur(nar) - V.total_sec(sb2)) < 0.15, (V.ffprobe_dur(nar), V.total_sec(sb2)))
else:
    print("  - 没有 ffmpeg，跳过人声拼接")

# ───────────────────────── 规范校验 ─────────────────────────
print("\n规范校验 · 样片")
full = V.resolve_data(sample, SB_PATH)
errors, warnings = V.lint(full)
check("样片 0 错误", errors == [], errors)
check("数据引用换成了真数据", len(full["scenes"][3]["props"]["points"]) > 100 and isinstance(sample["scenes"][3]["props"]["points"], dict))
check("没写来源的图表用数据文件的来源", full["scenes"][3]["source"]["name"].startswith("Yahoo") and full["scenes"][3]["source"]["verification"] == "api")
check("没有实拍 → 警告占比不足", any("实拍画面占比" in w for w in warnings))
check("只到搜索摘要的来源 → 警告", sum("search-excerpt" in w for w in warnings) >= 4)

print("规范校验 · 硬性标准逐条")
def lint_with(mut):
    s = copy.deepcopy(full); mut(s); return V.lint(s)
def has(errs, word): return any(word in e for e in errs)
def m(s): s["scenes"][1]["props"]["color"] = "#00FF00"
check("写颜色 → 拦", has(lint_with(m)[0], "不许写颜色"))
def m(s): s["scenes"][2]["props"]["shake"] = True
check("震屏字段 → 拦", has(lint_with(m)[0], "禁用特效"))
def m(s): s["scenes"][5]["dur"] = 7.2
check("普通画面超 6.5 秒 → 拦", has(lint_with(m)[0], "不切换"))
def m(s): s["scenes"][2]["dur"] = 8.5
check("赛跑图自带画面变化，8.5 秒放行", not has(lint_with(m)[0], "s03"))
def m(s): s["scenes"][2]["dur"] = 9.5
check("自带变化的也不能超 9 秒", has(lint_with(m)[0], "s03"))
def m(s): s["scenes"][0]["dur"] = 1.2
check("短于 2 秒 → 拦", has(lint_with(m)[0], "短于"))
def m(s): s["scenes"][5]["source"] = None
check("图表没来源 → 拦", has(lint_with(m)[0], "必须带数据来源"))
def m(s): s["scenes"][5]["source"]["asOf"] = ""
check("来源没日期 → 拦", has(lint_with(m)[0], "来源没有日期"))
def m(s): s["scenes"][5]["source"] = {"name": "某数据", "status": "未取得"}
e_, w_ = lint_with(m)
check("未取得：不拦、列警告", not has(e_, "s06") and any("未取得" in w for w in w_))
def m(s):
    s["scenes"][1]["footage"] = {"shotId": "a_001"}; s["scenes"][3]["footage"] = {"shotId": "a_001"}
check("同一个镜头用两次 → 拦", has(lint_with(m)[0], "只用一次"))
# ── AI 生成的示意画面（scripts/gen_visual.py）──
import gen_visual as GV
check("署名两边一致", GV.CREDIT == V.GEN_CREDIT and GV.SUBJECT_MAX == V.GEN_SUBJECT_MAX)
pr = GV.build_prompt("数据中心的  服务器机柜，俯拍")
check("提示词 = 风格 + 主体 + 禁项（不许有字 / 标志 / 人脸 / 图表）", pr.startswith(GV.STYLE) and "数据中心的 服务器机柜，俯拍" in pr
      and all(k in pr for k in ("No text", "no logos", "no recognizable people", "no charts")))
check("视频提示词要求慢推、不闪不抖", "no shake, no flashes" in GV.build_prompt("x", "video") and "no shake" not in pr)
for bad in ("", "写" * 121):
    try:
        GV.build_prompt(bad); _raised = False
    except ValueError:
        _raised = True
    check(f"主体为空 / 太长 → 抛（{len(bad)} 字）", _raised)
def m(s): s["scenes"][1]["footage"] = {"gen": {"subject": "数据中心的服务器机柜"}}
e_, w_ = lint_with(m)
check("footage.gen 合规 → 不拦", not has(e_, "s02"), e_)
def m(s): s["scenes"][1]["footage"] = {"gen": {"subject": ""}}
check("gen 没写主体 → 拦", has(lint_with(m)[0], "要写 subject"))
def m(s): s["scenes"][1]["footage"] = {"gen": {"subject": "写" * 121}}
check("gen 主体太长 → 拦", has(lint_with(m)[0], "只写画面主体"))
def m(s): s["scenes"][1]["footage"] = {"gen": {"subject": "机房", "kind": "gif"}}
check("gen.kind 写错 → 拦", has(lint_with(m)[0], "只能是 image 或 video"))
def m(s): s["scenes"][1]["footage"] = {"src": "footage/gen/x.png", "ai": True, "credit": "某图库"}
check("AI 画面没署名 → 拦", has(lint_with(m)[0], "必须署"))
def m(s):
    q = next(x for x in s["scenes"] if x["block"] == "quote"); q["footage"] = {"gen": {"subject": "演讲台"}}
check("引语下面垫 AI 画面 → 拦", has(lint_with(m)[0], "引语下面不垫"))
def m(s):
    s["scenes"][1]["footage"] = {"gen": {"subject": "机房"}}; s["scenes"][3]["footage"] = {"gen": {"subject": " 机房 "}}
check("同一段描述用两次 → 拦", has(lint_with(m)[0], "只用一次"))
def m(s):
    for i, x in enumerate(s["scenes"]):
        if x["block"] not in ("quote", "footage"):
            x["footage"] = {"gen": {"subject": f"画面 {i}"}}
e_, w_ = lint_with(m)
check("AI 画面太多 → 警告，且不算实拍", any("AI 生成的画面占" in w for w in w_) and any("实拍画面占比 0%" in w for w in w_), w_)

_gen_dir = os.path.join(V.OUT_BASE, "t_gen")
shutil.rmtree(_gen_dir, ignore_errors=True)
import base64 as _b64
_calls = []
def _fake(url, body=None, raw=False, timeout=180):
    _calls.append((url, body))
    return {"data": [{"b64_json": _b64.b64encode(b"\x89PNG" + b"0" * 4096).decode()}]}
os.environ["OPENAI_API_KEY"] = "test"
r1 = GV.generate("机房", os.path.join(_gen_dir, "g"), log=lambda *a: None, request=_fake)
r2 = GV.generate("机房", os.path.join(_gen_dir, "g"), log=lambda *a: None, request=_fake)
check("生成一次、第二次走缓存", r1 and not r1["cached"] and r2["cached"] and r1["file"] == r2["file"] and len(_calls) == 1, _calls)
check("请求体：模型 / 尺寸 / 提示词", _calls[0][0].endswith("/images/generations") and _calls[0][1]["size"] == GV.IMAGE_SIZE and _calls[0][1]["prompt"] == GV.build_prompt("机房"))
check("旁边记了提示词", json.load(open(os.path.splitext(r1["file"])[0] + ".json", encoding="utf-8"))["subject"] == "机房")
r3 = GV.generate("机房", os.path.join(_gen_dir, "g"), kind="video", log=lambda *a: None, request=_fake)
check("视频默认关 → 退成图片（还是那张缓存）", r3["kind"] == "image" and r3["cached"])
def _boom(url, body=None, raw=False, timeout=180):
    raise RuntimeError("接口挂了")
check("接口报错 → 返回 None、不留半截文件", GV.generate("另一个画面", os.path.join(_gen_dir, "g"), log=lambda *a: None, request=_boom) is None
      and len(os.listdir(os.path.join(_gen_dir, "g"))) == 2)
del os.environ["OPENAI_API_KEY"]
check("没有密钥 → 只用缓存", GV.generate("机房", os.path.join(_gen_dir, "g"), log=lambda *a: None, request=_boom)["cached"]
      and GV.generate("没生成过的", os.path.join(_gen_dir, "g"), log=lambda *a: None, request=_boom) is None)
sbg = {"meta": {"slug": "t_gen"}, "scenes": [{"id": "s1", "block": "bigNumber", "footage": {"gen": {"subject": "机房"}}},
                                             {"id": "s2", "block": "bigNumber", "footage": {"gen": {"subject": "生成不出来的"}}}]}
V.resolve_footage(sbg, gen=lambda subj, d, kind, log=None: {"file": os.path.join(V.OUT_BASE, "t_gen", "footage", "gen", "a.png")} if subj == "机房" else None,
                  log=lambda *a: None)
f1 = sbg["scenes"][0]["footage"]
check("分镜里的 gen 解析成文件 + 署名 + ai 标记", f1["src"] == os.path.join("footage", "gen", "a.png") and f1["credit"] == GV.CREDIT and f1["ai"] is True, f1)
check("生成不出来 → 这个场景不垫画面", sbg["scenes"][1]["footage"] is None)
shutil.rmtree(_gen_dir, ignore_errors=True)

_cmds = []
class _R:
    returncode = 0
_sbr = {"meta": {"slug": "t_render"}, "audio": {}, "scenes": [{"id": "s1", "block": "title", "dur": 3, "props": {"lines": ["x"]}}]}
V.render(_sbr, os.path.join(V.OUT_BASE, "t_render", "storyboard.json"), run=lambda cmd, cwd=None: (_cmds.append(cmd), _R())[1])
check("渲染用满全部核、码率可调", "--concurrency=100%" in _cmds[0] and any(c.startswith("--crf=") for c in _cmds[0]), _cmds[0])
import threading as _th
_seen = []
def _gen(subj, d, kind, log=None):
    # 稍等一下再返回：瞬间返回的话第一个线程可能把六张全做完，「并行」这一项就时好时坏（11-29 CI 上红过）
    import time as _t; _t.sleep(0.05)
    _seen.append(_th.current_thread().name); return {"file": os.path.join(V.OUT_BASE, "t_gen2", "footage", "gen", subj + ".png")}
_sbp = {"meta": {"slug": "t_gen2"}, "scenes": [{"id": f"s{i}", "block": "bigNumber", "footage": {"gen": {"subject": f"画面{i}"}}} for i in range(6)]}
V.resolve_footage(_sbp, gen=_gen, log=lambda *a: None)
check("AI 画面并行生成，每个场景拿到自己的那张", len(set(_seen)) > 1 and all(s["footage"]["src"].endswith(f"画面{i}.png") for i, s in enumerate(_sbp["scenes"])), _seen)
shutil.rmtree(os.path.join(V.OUT_BASE, "t_render"), ignore_errors=True); shutil.rmtree(os.path.join(V.OUT_BASE, "t_gen2"), ignore_errors=True)

def m(s): s["scenes"][0]["block"] = "sparkle"
check("未知积木 → 拦", has(lint_with(m)[0], "未知积木"))
def m(s): s["scenes"][0]["props"]["lines"] = ["这是一行明显超过十二个字的开场标题啊"]
check("标题超字数 → 拦", has(lint_with(m)[0], "太长"))
def m(s): s["scenes"][0]["cues"][0]["text"] = "字" * 40
check("字幕超出版心 → 拦", has(lint_with(m)[0], "字幕超出版心"))
def m(s): s["scenes"].insert(1, {"id": "sx", "block": "footage", "dur": 4, "props": {"headline": "现场"}})
check("footage 积木没指定镜头 → 拦", has(lint_with(m)[0], "必须指定实拍镜头"))
def m(s):
    for x in s["scenes"]: x["block"], x["props"], x["source"] = "title", {"lines": ["同一块"]}, None
check("积木种类太少 → 警告", any("种积木" in w for w in lint_with(m)[1]))

# ───────────────────────── 素材库 ─────────────────────────
print("\n素材库")
plan = FT.plan_shots([3.0, 4.0, 24.0], 30.0)
check("短镜头丢掉、长镜头均分、切点两侧让开", [round(d, 2) for _, d in plan] == [2.84, 6.61, 6.61, 6.61, 5.84] and plan[0][0] == 0.08, plan)
check("每个镜头都在 2.5–8 秒", all(FT.MIN_SHOT <= d <= FT.MAX_SHOT for _, d in plan))
hits = FT.parse_commons({"query": {"pages": {"1": {"title": "File:Fab.webm", "imageinfo": [{"url": "u", "descriptionurl": "p", "width": 1920, "height": 1080,
    "duration": 42, "extmetadata": {"LicenseShortName": {"value": "CC BY-SA 4.0"}, "Artist": {"value": "<a href='x'>Someone</a>"}}}]}}}})
check("Commons 结果带授权和作者（去掉 HTML）", hits[0]["license"] == "CC BY-SA 4.0" and hits[0]["artist"] == "Someone", hits)
check("占用情况按 shotId 统计", FT.usage({}, {"scenes": [{"id": "s1", "footage": {"shotId": "a_001"}}, {"id": "s2"}]}) == {"a_001": ["s1"]})
if shutil.which("ffmpeg"):
    import subprocess
    raw = os.path.join(_TMP, "three_shots.mp4")
    subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-f", "lavfi", "-i", "color=c=red:s=320x180:d=3.5:r=30",
                    "-f", "lavfi", "-i", "testsrc=s=320x180:d=3.5:r=30", "-f", "lavfi", "-i", "color=c=blue:s=320x180:d=1.0:r=30",
                    "-filter_complex", "[0][1][2]concat=n=3:v=1:a=0", "-pix_fmt", "yuv420p", raw], check=True)
    FT.add_source("t_footage", raw, "demo", "https://example.org/x", "CC0", "测试素材")
    shots = FT.split_source("t_footage", "demo")
    check("拆出两个镜头（1 秒的那段丢掉）", len(shots) == 2 and all(s["id"].startswith("demo_") and s["license"] == "CC0" for s in shots), shots)
    check("镜头文件落地", all(os.path.exists(os.path.join(V.OUT_BASE, "t_footage", s["file"])) for s in shots))
    sb3 = {"meta": {"slug": "t_footage"}, "scenes": [{"id": "s1", "footage": {"shotId": shots[0]["id"]}}]}
    V.resolve_footage(sb3)
    check("分镜里的 shotId 解析成文件和署名", sb3["scenes"][0]["footage"]["src"] == shots[0]["file"] and sb3["scenes"][0]["footage"]["credit"] == "测试素材")
else:
    print("  - 没有 ffmpeg，跳过拆镜头")

# ───────────────────────── 质检判定 ─────────────────────────
print("\n质检 · 闪帧判定")
base = [40.0] * 30
spike = base[:]; spike[10] = 90.0
check("单帧亮度突变 → 闪帧", [i for i, _ in Q.find_flashes(spike, [], 30)] == [10])
check("镜头切换点不算闪帧", Q.find_flashes(spike, [10 / 30], 30) == [])
step = [40.0] * 15 + [90.0] * 15
check("亮度台阶（正常切镜）不算", Q.find_flashes(step, [], 30) == [])
empty = [0.05] * 30 + [0.0, 0.002, 0.006, 0.012, 0.02, 0.028, 0.034, 0.038, 0.04, 0.04, 0.04] + [0.04] * 20
check("切镜后第一帧几乎没有内容像素、十帧后才出来 → 切镜空帧", [i for i, _ in Q.find_empty_cuts(empty, [1.0, 2.0], 30)] == [30], Q.find_empty_cuts(empty, [1.0, 2.0], 30))
onaction = [0.05] * 30 + [0.022, 0.028, 0.032, 0.036, 0.038, 0.04, 0.04, 0.04, 0.04, 0.04, 0.04] + [0.04] * 20
check("切在动作上（第一帧已有大半内容）不报", Q.find_empty_cuts(onaction, [1.0, 2.0], 30) == [])
sparse = [0.05] * 30 + [0.0004] * 31
check("本来就很空的画面不判", Q.find_empty_cuts(sparse, [1.0, 2.0], 30) == [])
white = base[:]; white[5] = 230.0
check("整帧接近全白 → 闪白", any("全白" in why for _, why in Q.find_flashes(white, [5 / 30], 30)))

if shutil.which("ffmpeg"):
    print("质检 · 故意做坏的片子：黑屏 / 闪白 / 静止都要报")
    import subprocess
    bad = os.path.join(_TMP, "bad.mp4")
    subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
                    "-f", "lavfi", "-i", "testsrc2=s=320x180:r=30:d=2", "-f", "lavfi", "-i", "color=c=black:s=320x180:r=30:d=0.6",
                    "-f", "lavfi", "-i", "testsrc2=s=320x180:r=30:d=1", "-f", "lavfi", "-i", "color=c=white:s=320x180:r=30:d=0.034",
                    "-f", "lavfi", "-i", "testsrc2=s=320x180:r=30:d=1", "-f", "lavfi", "-i", "color=c=0x202020:s=320x180:r=30:d=3",
                    "-filter_complex", "[0][1][2][3][4][5]concat=n=6:v=1:a=0", "-pix_fmt", "yuv420p", bad], check=True)
    blacks = Q.black_segments(bad)
    check("黑屏段被报出（2.0–2.6 秒）", len(blacks) == 1 and abs(blacks[0][0] - 2.0) < 0.1 and abs(blacks[0][1] - 2.6) < 0.1, blacks)
    flashes = Q.find_flashes(Q.luma_series(bad), [], 30)
    check("闪白帧被报出（约 3.6 秒）", any(abs(i / 30 - 3.6) < 0.1 and "全白" in why for i, why in flashes), flashes[:4])
    freezes = Q.freeze_segments(bad)
    check("尾部静止被报出（片尾没有结束点也不出错）", len(freezes) == 1 and abs(freezes[0][0] - 4.67) < 0.2, freezes)
    rep = Q.check({"meta": {"slug": "t_bad"}, "scenes": [{"id": "s1", "dur": 7.67}]}, bad, sheets=False)
    check("整体判定：有错误", len(rep["errors"]) >= 2 and any("黑屏" in e for e in rep["errors"]) and any("静止" in w for w in rep["warnings"]), rep)
else:
    print("  - 没有 ffmpeg，跳过坏片子自检")

# ───────────────────────── 不漂移 ─────────────────────────
print("\n哨兵 · 积木登记四处一致、颜色只在 theme.ts")
fx = "video_fx/src/fin/"
types = io.open(fx + "types.ts", encoding="utf-8").read()
names_ts = set(re.findall(r"'(\w+)'", types[types.index("export type BlockName"):types.index("export type Scene")]))
reg = io.open(fx + "FinVideo.tsx", encoding="utf-8").read()
names_reg = set(re.findall(r"^  (\w+): \{component:", reg, re.M))
doc = io.open(".claude/skills/finance-video/reference/blocks.md", encoding="utf-8").read()
check("types.ts = FinVideo.tsx = fin_video.py", names_ts == names_reg == set(V.BLOCKS), (names_ts ^ set(V.BLOCKS), names_reg ^ set(V.BLOCKS)))
check("积木目录每块都有一节", all(f"**{n}**" in doc for n in V.BLOCKS), [n for n in V.BLOCKS if f"**{n}**" not in doc])
check("样片用到的积木都登记过", {s["block"] for s in sample["scenes"]} <= set(V.BLOCKS))
bad = []
for f in sorted(os.listdir(fx + "blocks")):
    src = io.open(fx + "blocks/" + f, encoding="utf-8").read()
    src = re.sub(r"url\(#[\w${}-]+\)|id=[\"{`][^\"}`]*[\"}`]", "", src)
    bad += [f"{f}: {m_}" for m_ in re.findall(r"#[0-9a-fA-F]{3,8}\b|rgba?\(\d", src)]
check("积木里没有写死的颜色", bad == [], bad)
theme = io.open(fx + "theme.ts", encoding="utf-8").read()
min_font = int(re.search(r"MIN_FONT = (\d+)", theme).group(1))
small = []
for root, _, files in os.walk(fx):
    for f in files:
        if f.endswith(".tsx"):
            src = io.open(os.path.join(root, f), encoding="utf-8").read()
            small += [f"{f}: {n}" for n in re.findall(r"fontSize[:=] *\{?(\d+)\b", src) if int(n) < min_font]
check(f"积木里没有小于 {min_font}px 的字", min_font == 24 and small == [], small)
globe = io.open(fx + "blocks/globe.tsx", encoding="utf-8").read()
check("地球积木默认不画国界（国内平台的地图合规）", "borders = false" in globe and "{borders ? <path d={path(BORDERS)" in globe)
check("样片没有打开国界 / 地区高亮", all("borders" not in s_["props"] and "country" not in s_["props"] for s_ in sample["scenes"]))
check("场景内容提前起跑（硬切不落在空画面上；2026-11-25 起至少 10 帧）", re.search(r"PRE_ROLL = (\d+)", reg) and int(re.search(r"PRE_ROLL = (\d+)", reg).group(1)) >= 10 and "from={-PRE_ROLL}" in reg)
_charts = io.open(fx + "blocks/charts.tsx", encoding="utf-8").read()
_text = io.open(fx + "blocks/text.tsx", encoding="utf-8").read()
check("柱状图、要点列表的第一项从第 0 帧起，标题两行间隔不超过 4 帧", "at = i * STAGGER * 1.5" in _charts and "const at = i * step;" in _text and "at={1 + i * 4}" in _text)
check("手册里的禁用特效都在校验名单里", {"shake", "flash", "glitch"} <= V.FORBIDDEN_KEYS)
check("节奏常量和手册一致（6.5 / 9 / 2 秒）", (V.MAX_SCENE, V.MAX_SCENE_BEAT, V.MIN_SCENE) == (6.5, 9.0, 2.0)
      and all(x in io.open(".claude/skills/finance-video/reference/aesthetic.md", encoding="utf-8").read() for x in ("6.5 秒", "9 秒", "2 秒")))
for script in ("fin_data", "fin_video", "fin_footage", "fin_qc"):
    src = io.open(f"scripts/{script}.py", encoding="utf-8").read()
    docstr = src.split('"""')[1]
    flags = set(re.findall(r'add_argument\("(--[a-z-]+)"', src))
    check(f"{script}.py 的参数都写在用法里", all(f in docstr for f in flags), [f for f in flags if f not in docstr])

shutil.rmtree(_TMP, ignore_errors=True)
print(f"\n{ok} passed, {fail} failed")
sys.exit(1 if fail else 0)
