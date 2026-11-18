# -*- coding: utf-8 -*-
"""新闻视频的图表（截图镜头的 chart 字段）：校验（数字 / 日期 / 名字必须出自原文）、提示词开关、片段渲染与缓存、合成接入与回退。

全程离线、不起浏览器：模型、Remotion、ffmpeg 都用替身。
"""
import os, sys, io, re, json, copy, shutil, tempfile, importlib

_HERE = os.path.dirname(os.path.abspath(__file__))
_ROOT = os.path.dirname(_HERE)
sys.path.insert(0, os.path.join(_ROOT, "scripts"))
os.chdir(_ROOT)
os.environ["DAILY_AI_USAGE"] = "0"
for k in ("VIDEO_CHARTS", "VIDEO_FX"):
    os.environ.pop(k, None)
os.environ["VIDEO_CHARTS"] = "0"            # 先按「关着」导入，逐项测开关；默认值本身在下面单独查
TMP = tempfile.mkdtemp(prefix="daily_ai_charts_")

import build_shotlist as B, chart_clips as CH, build_news_video as V, video_beats as VB, fx_clips as FX
os.environ.pop("VIDEO_CHARTS")

ok = fail = 0
def check(n, c, e=""):
    global ok, fail
    if c: ok += 1; print(f"  ✓ {n}")
    else: fail += 1; print(f"  ✗ {n}  {e}")

HAY = ("Anthropic 完成 F 轮融资 50 亿美元，上一轮为 35 亿美元，Mistral 同期融资 20 亿美元，估值 1,200 亿美元。"
       "微软投资 OpenAI，英伟达向 OpenAI 供货。9月22日签署意向书，10月1日恢复训练，10月15日全面开放。得分 87.5%，上一版 80%。")
good_cmp = {"type": "compare", "title": "三笔融资", "highlight": "Anthropic",
            "items": [{"label": "Anthropic", "value": "50 亿美元"}, {"label": "上一轮", "value": "35亿美元"}, {"label": "Mistral", "value": "20 亿美元"}]}
good_tl = {"type": "timeline", "items": [{"date": "9月22日", "label": "签署意向书"}, {"date": "10月1日", "label": "恢复训练"}]}
good_g = {"type": "graph", "nodes": ["OpenAI", "微软", "英伟达"], "edges": [{"from": "微软", "to": "OpenAI", "label": "投资"}, {"from": "英伟达", "to": "OpenAI"}]}
def bad(chart, **over):
    c = copy.deepcopy(chart); c.update(over); return B.validate_chart(c, HAY)

print("1. 校验：画面上的每个数字、日期、名字都要在原文里")
c, why = B.validate_chart(good_cmp, HAY)
check("对比：通过，数值解析成数字，原样的写法留给画面", c and [i["num"] for i in c["items"]] == [50.0, 35.0, 20.0] and c["items"][1]["value"] == "35亿美元" and c["highlight"] == "Anthropic", (c, why))
check("……比对不看空白（原文「35 亿美元」，模型写「35亿美元」）", c is not None)
check("对比：数值不在原文里 → 不要", bad(good_cmp, items=[{"label": "Anthropic", "value": "55 亿美元"}, {"label": "Mistral", "value": "20 亿美元"}]) [0] is None)
r = bad(good_cmp, items=[{"label": "Anthropic", "value": "50 亿美元"}, {"label": "得分", "value": "80%"}])
check("对比：单位不一样（亿美元 和 %）→ 不要", r[0] is None and "单位不一致" in r[1], r)
r = bad(good_cmp, items=[{"label": "Anthropic", "value": "50 亿美元"}, {"label": "谷歌", "value": "35 亿美元"}])
check("对比：名称不在原文里 → 不要", r[0] is None and "谷歌" in r[1], r)
check("对比：只有一项 / 名称重复 → 不要", bad(good_cmp, items=good_cmp["items"][:1])[0] is None
      and bad(good_cmp, items=[good_cmp["items"][0], good_cmp["items"][0]])[0] is None)
check("对比：带千分位、带小数的数照样认", B.validate_chart({"type": "compare", "items": [{"label": "得分", "value": "87.5%"}, {"label": "上一版", "value": "80%"}]}, HAY)[0] is not None
      and B.validate_chart({"type": "compare", "items": [{"label": "估值", "value": "1,200 亿美元"}, {"label": "Anthropic", "value": "50 亿美元"}]}, HAY)[0]["items"][0]["num"] == 1200.0)
check("对比：value 里有两个数（「50 到 60 亿美元」）→ 不要", bad(good_cmp, items=[{"label": "Anthropic", "value": "50 亿美元到 35 亿美元"}, {"label": "Mistral", "value": "20 亿美元"}])[0] is None)
check("对比：highlight 不是其中一项 → 只是不记", B.validate_chart(dict(good_cmp, highlight="别的"), HAY)[0].get("highlight") is None)
check("标题里的数字也要出自原文", bad(good_cmp, title="融资 99 亿")[0] is None and bad(good_cmp, title="融资 50 亿")[0] is not None)
c, why = B.validate_chart(good_tl, HAY)
check("时间线：通过", c and c["items"][0] == {"date": "9月22日", "label": "签署意向书"}, why)
check("时间线：日期不在原文里 / 没有数字 → 不要", bad(good_tl, items=[{"date": "9月23日", "label": "x"}, {"date": "10月1日", "label": "y"}])[0] is None
      and bad(good_tl, items=[{"date": "上个月", "label": "x"}, {"date": "10月1日", "label": "y"}])[0] is None)
check("时间线：事件里编了数字 → 不要", bad(good_tl, items=[{"date": "9月22日", "label": "融资 77 亿"}, {"date": "10月1日", "label": "y"}])[0] is None)
c, why = B.validate_chart(good_g, HAY)
check("关系：通过，没有说明的连线也行", c and c["edges"][1] == {"from": "英伟达", "to": "OpenAI"}, why)
check("关系：名字不在原文里 → 不要", bad(good_g, nodes=["OpenAI", "谷歌"], edges=[{"from": "谷歌", "to": "OpenAI"}])[0] is None)
check("关系：连线指向不存在的名字 / 自己连自己 / 重复 → 不要", bad(good_g, edges=[{"from": "微软", "to": "甲骨文"}])[0] is None
      and bad(good_g, edges=[{"from": "微软", "to": "微软"}])[0] is None and bad(good_g, edges=[good_g["edges"][0], good_g["edges"][0]])[0] is None)
check("未知类型 / 不是对象 → 不要", B.validate_chart({"type": "pie"}, HAY)[0] is None and B.validate_chart("compare", HAY)[0] is None)

print("\n2. 分镜表：默认开、可以关；不合格的只去掉图表，镜头照旧")
import subprocess as _sp
_d = lambda env: _sp.run([sys.executable, "-c", "import sys; sys.path.insert(0, 'scripts'); import build_shotlist as B; print(B.CHARTS)"],
                         capture_output=True, text=True, env={**{k: v for k, v in os.environ.items() if k != "VIDEO_CHARTS"}, **env}).stdout.strip()  # noqa: E731
check("默认开（没设 VIDEO_CHARTS）；设 0 关", _d({}) == "True" and _d({"VIDEO_CHARTS": "0"}) == "False" and _d({"VIDEO_CHARTS": "1"}) == "True", (_d({}), _d({"VIDEO_CHARTS": "0"})))
check("这个测试文件里按关着起步", B.CHARTS is False)
p_off, p_on = B.load_prompt(charts=False), B.load_prompt(charts=True)
check("关着：提示词里完全不提图表", "图表" not in p_off and '"chart"' not in p_off and "<!--" not in p_off)
check("开着：有图表那一节和示例，标记本身不留", "图表（可选" in p_on and '"chart"' in p_on and "<!--" not in p_on and "逐字抄" in p_on)
_raw = io.open("prompts/build-shotlist.md", encoding="utf-8").read().replace("{{PRODUCT}}", B.PRODUCT_ZH)
_expect_off = re.sub(r"<!-- charts -->.*?<!-- /charts -->\n?", "", _raw, flags=re.S)
check("关着的提示词 = 原文去掉标记圈住的部分，别的一个字不动", p_off == _expect_off)
check("标记只圈住图表的内容：数字卡说明、结构、输出格式这些原有规则关着时都还在（2026-11-18 推 main 前查出过圈多了一段）",
      all(x in p_off for x in ("`label`（数字卡）在卡片上单独成行", "结构：`hook` → 每件事", "「参测模型整体比人类慢约」", '"kind": "number"', "## 七、输出")))
_blocks = re.findall(r"<!-- charts -->(.*?)<!-- /charts -->", _raw, flags=re.S)
check("每个被圈住的块都在讲图表", len(_blocks) == 2 and all("chart" in b_ for b_ in _blocks) and not any("数字卡）在卡片上" in b_ or "结构：" in b_ for b_ in _blocks), [b_[:40] for b_ in _blocks])
check("开着时只多不少：关着的每一行开着时都在", all(l in p_on for l in p_off.splitlines() if l.strip()))
check("两版只差图表那一节", p_on.replace("\n", "").startswith(p_off.replace("\n", "")[:200]) and len(p_on) - len(p_off) > 800)

url = "https://www.anthropic.com/news/x"
digest = {"date": "2026-01-05", "headline": "h", "tldr": "t", "themes": [{"title": "T", "items": [
    {"title": "Anthropic 完成 F 轮融资", "url": url, "summary": HAY, "source": "Blog"},
    {"title": "第二件事", "url": url + "2", "summary": "OpenAI 发布了新模型，得分 87.5%。" * 3, "source": "Blog"}]}]}
def obj(charts):
    shots = [{"kind": "hook", "narration": "Anthropic 完成 F 轮融资，规模 50 亿美元。上一轮是 35 亿美元。"},
             {"kind": "chapter", "story": "s1", "label": "Anthropic 融资", "narration": "首先来看 Anthropic 的新一轮融资。"}]
    for i, c in enumerate(charts):
        shots.append({"kind": "screenshot", "story": "s1", "narration": f"第 {i} 个事实：Anthropic 这一轮融资 50 亿美元，高于上一轮。" + "细节继续展开。" * 6, **({"chart": c} if c else {})})
        shots.append({"kind": "number", "story": "s1", "number": "50 亿美元", "label": "F 轮融资规模", "narration": "这一轮的规模是 50 亿美元。" + "补充说明这笔钱的用途。" * 5})
    shots.append({"kind": "chapter", "story": "s2", "label": "OpenAI 新模型", "narration": "最后来看 OpenAI 的新模型。"})
    for i in range(4):                               # 垫够篇幅（全片至少 600 字、单镜不超过 160 字）
        shots.append({"kind": "screenshot", "story": "s2", "narration": f"OpenAI 发布了新模型，这是第 {i} 段说明。" + "它在多个测试里领先。" * 10})
        shots.append({"kind": "number", "story": "s2", "number": "87.5%", "label": "新模型测试得分", "narration": "新模型的得分是 87.5%。" + "这个成绩高于上一版。" * 4})
    shots.append({"kind": "outro", "narration": "接下来关注后续披露。" + B.CTA + B.CLOSING})
    return {"cover_title": "Anthropic 融资 50 亿美元", "stories": [{"id": "s1", "url": url}, {"id": "s2", "url": url + "2"}], "shots": shots}
def run(charts, on=True):
    B.CHARTS = on
    try:
        return B.validate(obj(charts), digest)
    finally:
        B.CHARTS = False
try:
    sl = run([good_cmp, None])
except B.ShotlistError as e:
    sl = None; print("   校验打回：", e)
if sl:
    with_chart = [s for s in sl["shots"] if s.get("chart")]
    check("合格的图表留在截图镜头上（kind 不变）", len(with_chart) == 1 and with_chart[0]["kind"] == "screenshot" and with_chart[0]["chart"]["type"] == "compare")
    sl2 = run([dict(good_cmp, items=[{"label": "Anthropic", "value": "999 亿美元"}, {"label": "Mistral", "value": "20 亿美元"}])])
    check("不合格：图表去掉、镜头还在、记一条提示", not any(s.get("chart") for s in sl2["shots"]) and len(sl2["shots"]) == len(run([None])["shots"])
          and any("图表不合格" in w and "999" in w for w in sl2["warnings"]), sl2["warnings"])
    sl3 = run([good_cmp, good_tl, good_g])
    check(f"全片最多 {B.CHART_MAX} 个，多的去掉并提示", sum(1 for s in sl3["shots"] if s.get("chart")) == B.CHART_MAX and any("图表超过" in w for w in sl3["warnings"]))
    sl4 = run([good_cmp], on=False)
    check("开关关着：模型给了也去掉", not any(s.get("chart") for s in sl4["shots"]) and any("VIDEO_CHARTS=0" in w for w in sl4["warnings"]))
    back = B.from_shotlist(sl)
    check("复用分镜（编辑台改稿后重新校验）时图表跟着走", any(s.get("chart") for s in back["shots"]))
else:
    check("样例分镜通过整体校验", False)

print("\n3. 片段：只在截图镜头第一段、够长才做；指纹；缓存")
def mk_sl(dur=8.0, chart=None):
    c, _ = B.validate_chart(chart or good_cmp, HAY)
    return {"date": "2026-01-05", "stories": [{"id": "s1", "media": []}], "audio": {"duration_sec": dur + 4},
            "shots": [{"id": 2, "kind": "screenshot", "story": "s1", "start": 0.0, "dur": dur, "image": "shot_02.png", "image_kind": "page", "image_h": 3000, "host": "a.com", "chart": c, "cues": []},
                      {"id": 3, "kind": "screenshot", "story": "s1", "start": dur, "dur": 4.0, "image": "shot_02.png", "image_kind": "page", "image_h": 3000, "host": "a.com", "cues": []}]}
D = tempfile.mkdtemp(dir=TMP)
open(os.path.join(D, "shot_02.png"), "wb").write(b"img")
sl = mk_sl()
wins, _ = V.shot_windows(sl)
segs = V.snap_to_frames(VB.expand(wins, sl))
pl = CH.plan(sl, segs)
check("8 秒的镜头拆两段，只有第一段做图表", [(g["id"], g["beat"]) for g, _ in pl] == [(2, 0)] and len([g for g in segs if g["id"] == 2]) == 2, [(g["id"], g["beat"]) for g in segs])
short = mk_sl(dur=1.5); w2, _ = V.shot_windows(short)
check("不到 2 秒的段不做（动画走不完）", CH.plan(short, V.snap_to_frames(VB.expand(w2, short))) == [])
check("没有 chart 的截图镜头不做；非截图镜头带了 chart 也不认", 3 not in CH.charts_of(sl) and CH.charts_of({"shots": [{"id": 1, "kind": "number", "chart": {"type": "compare"}}]}) == {})
g0, c0 = pl[0]
pr = CH.props_of(g0, c0, "shot_02.png")
check("props：图表内容 + 底图 + 段长 + 成片画幅", pr["type"] == "compare" and pr["bg"] == "shot_02.png" and pr["width"] == V.W and pr["height"] == V.H and pr["durSec"] == FX.fx_dur(g0), pr)
k = CH.clip_key(g0, c0, D)
check("指纹稳定；图表内容、段长、底图变了都要重渲", k == CH.clip_key(g0, copy.deepcopy(c0), D)
      and len({k, CH.clip_key(g0, dict(c0, title="别的"), D), CH.clip_key(dict(g0, dur=g0["dur"] + 1), c0, D)}) == 3)
open(os.path.join(D, "shot_02.png"), "wb").write(b"img2")
check("……底图内容变了也要重渲", k != CH.clip_key(g0, c0, D))

class FakeR:
    def __init__(self, boom=False): self.calls, self.boom = [], boom
    def render(self, seg, chart, out):
        self.calls.append((seg["id"], chart["type"]))
        if self.boom: open(out, "wb").write(b"half"); raise RuntimeError("remotion 挂了")
        open(out, "wb").write(b"mp4")
logs = []
r = FakeR(); ready = CH.ensure_clips(sl, segs, D, renderer=r, log=logs.append)
check("缺片段 → 渲一次，落 chart_02.mp4 + .json", r.calls == [(2, "compare")] and ready[2]["file"] == "chart_02.mp4" and os.path.exists(os.path.join(D, "chart_02.json")), (r.calls, ready))
r2 = FakeR(); ready2 = CH.ensure_clips(sl, segs, D, renderer=r2, log=logs.append)
check("再跑一次：直接复用，不渲", r2.calls == [] and 2 in ready2)
sl_b = mk_sl(chart=good_tl); r3 = FakeR(boom=True); logs.clear()
ready3 = CH.ensure_clips(sl_b, segs, D, renderer=r3, log=logs.append)
check("渲染失败：不留半截文件、不算可用、记一行日志", ready3 == {} and not os.path.exists(os.path.join(D, "chart_02.mp4.part.mp4")) and any("照旧放截图" in x for x in logs), (ready3, logs))
os.environ["VIDEO_CHARTS"] = "0"
check("VIDEO_CHARTS=0：已有片段也不用", CH.ensure_clips(sl, segs, D, renderer=FakeR()) == {})
os.environ.pop("VIDEO_CHARTS"); os.environ["VIDEO_FX"] = "0"
check("VIDEO_FX=0：同样不用", CH.ensure_clips(sl, segs, D, renderer=FakeR()) == {})
os.environ.pop("VIDEO_FX")
_orig = FX.fx_available; FX.fx_available = lambda: False; logs.clear()
os.remove(os.path.join(D, "chart_02.mp4"))
check("没装 Node 依赖：跳过并提示，不抛", CH.ensure_clips(sl, segs, D, log=logs.append) == {} and any("照旧放截图" in x for x in logs))
FX.fx_available = _orig

rem, ffm = [], []
cr = CH.ChartRenderer(D, ["shot_02.png"], remotion=lambda a: (rem.append(a), open(a[3], "w").close() if a[0] == "render" else None)[0],
                      ffmpeg=lambda a, cwd: (ffm.append(a), open(a[-1], "w").close())[0])
cr.render(g0, c0, os.path.join(TMP, "o1.mp4")); cr.render(g0, c0, os.path.join(TMP, "o2.mp4"))
check("渲染器：打一次包、每个图表 render 一次，渲的是 NewsChart", [a[0] for a in rem] == ["bundle", "render", "render"] and rem[1][2] == "NewsChart")
check("不用 --scale（4/3 倍的高度不是整数，编码会拒绝）：画幅走 props", not any("--scale" in x for a in rem for x in a)
      and json.load(open(rem[1][4].split("=", 1)[1], encoding="utf-8"))["width"] == V.W)
check("底图复制进包里；转成 tv 色域", os.path.exists(os.path.join(cr.pub, "shot_02.png")) and "scale=out_range=tv" in " ".join(ffm[0]))
cr.cleanup()

print("\n4. 合成：图表放第一段，之后回到截图；接不上就照旧")
def build(chart_file=True, boom=False):
    out = tempfile.mkdtemp(dir=TMP)
    open(os.path.join(D, "narration.mp3"), "wb").write(b"x")
    s = mk_sl(); s["take_approved"] = True; s["audio"]["file"] = os.path.join(D, "narration.mp3")
    class R:
        def render(self, seg, chart, o):
            if not chart_file: raise RuntimeError("no remotion")
            open(o, "wb").write(b"mp4")
    for f in ("chart_02.mp4", "chart_02.json"):
        if os.path.exists(os.path.join(D, f)): os.remove(os.path.join(D, f))
    lg, cmds = [], []
    def runner(args, cwd, timeout=3600):
        cmds.append(args)
        if boom and any("chart_02.mp4" in str(a) for a in args): raise RuntimeError("ffmpeg chart boom")
        open(os.path.join(cwd, args[-1]), "wb").write(b"mp4")
    old = V.probe; V.probe = lambda p: 12.0
    try:
        v = V.build(s, D, out, allow_draft=True, log=lg.append, runner=runner, burn=False, charts=R())
    finally:
        V.probe = old
    return v, lg, cmds
v, lg, cmds = build()
check("用上了：video.chart_clips = 1，第一段标「+图表」，第二段是普通截图", v["chart_clips"] == 1 and any("[02.1/2]" in x and "+图表" in x for x in lg)
      and any("[02.2/2]" in x and "图表" not in x for x in lg), lg)
check("图表片段走和划亮片段同一条接入（缩放到成片画幅、裁到段长）", any(any("chart_02.mp4" in str(a) for a in c) and any(f"scale={V.W}:{V.H}" in str(a) for a in c) for c in cmds))
v, lg, _ = build(chart_file=False)
check("片段没渲出来：照旧放截图，这一期照样出片", v["chart_clips"] == 0 and v["segments"] == 3 and any("照旧放截图" in x for x in lg), lg)
v, lg, _ = build(boom=True)
check("片段接入失败：退回截图并提示", v["chart_clips"] == 0 and any("图表片段接入失败" in x for x in lg), lg)
s_ev = mk_sl(dur=14.0); s_ev["stories"][0]["media"] = ["story_s1_m1.png"]
w3, _ = V.shot_windows(s_ev)
sg = VB.expand(w3, s_ev, exists=lambda n: True)
check("带图表的镜头第一段不会被换成配图（图表要放在这儿）", sg[0]["image"] == "shot_02.png" and sg[0]["beat"] == 0)

print("\n5. 哨兵")
wf = io.open(".github/workflows/news-video.yml", encoding="utf-8").read()
check("CI 默认开、仓库变量 VIDEO_CHARTS=0 关", "VIDEO_CHARTS: ${{ vars.VIDEO_CHARTS || '1' }}" in wf)
pack = wf.split("name: news-pack-${{ steps.shotlist.outputs.date }}")[1].split("retention-days")[0]
check("图表片段随素材包走（本机重渲不丢图表）", "chart_*.mp4" in pack and "chart_*.json" in pack)
tsx = io.open("video_fx/src/NewsChart.tsx", encoding="utf-8").read()
idx = io.open("video_fx/src/index.tsx", encoding="utf-8").read()
check("组件登记在日报的 Remotion 入口里，画幅走 props", 'id="NewsChart"' in idx and "props.width || CHART_W" in idx)
check("组件只有黑白灰、不用随机数、不从财经积木库引东西", "Math.random" not in tsx and "./fin" not in tsx
      and set(re.findall(r"#[0-9A-Fa-f]{3,6}\b", tsx)) <= {"#FFFFFF", "#E6E6E6", "#8C8C8C", "#6F6F6F", "#000", "#111"}, set(re.findall(r"#[0-9A-Fa-f]{3,6}\b", tsx)))
check("图表里的字不小于 24px", all(int(n) >= 24 for n in re.findall(r"fontSize: (\d+)", tsx)), re.findall(r"fontSize: (\d+)", tsx))
for name in ("chart_clips", "build_shotlist"):
    src = io.open(f"scripts/{name}.py", encoding="utf-8").read()
    check(f"{name}.py 的文档写了 VIDEO_CHARTS", "VIDEO_CHARTS" in src.split('"""')[1])
doc = io.open("scripts/chart_clips.py", encoding="utf-8").read().split('"""')[1]
check("chart_clips.py 的参数都写在用法里", all(f in doc for f in re.findall(r'add_argument\("(--[a-z-]+)"', io.open("scripts/chart_clips.py", encoding="utf-8").read())))

shutil.rmtree(TMP, ignore_errors=True)
print(f"\n{ok} passed, {fail} failed")
sys.exit(1 if fail else 0)
