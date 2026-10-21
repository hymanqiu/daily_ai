# -*- coding: utf-8 -*-
"""新闻视频「原文划亮」· 挑句打分（evidence.py）、抓画面时写 evidence（capture_shots.py）、
合成时走 Remotion 与回退（build_news_video.py）。

全部离线：页面句子用手写的候选列表代替浏览器，Remotion / ffmpeg 用假执行器记录命令。
"""

import os, sys, json, copy, tempfile
_HERE = os.path.dirname(os.path.abspath(__file__))
_ROOT = os.path.dirname(_HERE)
sys.path.insert(0, os.path.join(_ROOT, "scripts"))
os.chdir(_ROOT)

import evidence as EV
import capture_shots as C
import build_news_video as V
import build_capcut_draft as CD
import fx_clips as FX

ok = fail = 0
def check(name, cond, extra=""):
    global ok, fail
    if cond: ok += 1; print(f"  ✓ {name}")
    else:    fail += 1; print(f"  ✗ {name}  {extra}")

SUMMARY = ("On October 7, 2026, Biohub joined the U.S. government, Google DeepMind, and others to expand its "
           "virtual biology initiative <span class='term'>from $500 million to $1.8 billion</span>. The partners will "
           "build open, multimodal biological datasets. NIH's contribution consists of data resources generated "
           "through more than $500 million in prior federal investment.")

def line(y, w=700, x=540, h=24):
    return {"x": x, "y": y, "width": w, "height": h}

CANDS = [
    {"text": "International, cross-sector collaboration commits nearly $2 billion to build foundational data for AI models.",
     "lines": [line(200), line(230)]},
    {"text": "Together, the organizations are investing $1.8 billion in funding, data, computation, and new measurement technology.",
     "lines": [line(400), line(430), line(460, 100)]},
    {"text": "NIH will coordinate the contribution of relevant datasets developed through more than $500 million in prior federal investment.",
     "lines": [line(600), line(630)]},
    {"text": "In addition, Google DeepMind, Isomorphic Labs, and Meta are collectively investing $300 million in the Virtual Biology Initiative.",
     "lines": [line(800), line(830)]},
    {"text": "Press contact.", "lines": [line(1000, 120)]},                                    # 太短
    {"text": "Biohub will build open biological datasets with DeepMind and NIH for virtual biology models and partners.",
     "lines": [line(3230)]},                                                                 # 超出截图
]

print("1. 数字抽取与中文单位换算")
check("千分位 / 小数 / 去掉年份和一位数", EV.numbers("$1,800 and 1.8 in 2026, 7 days, 52%") == {"1800", "1.8", "52"})
check("HTML 标签和实体不影响", EV.numbers("<span class='a1'>$500&nbsp;million</span>") == {"500"})
h = EV.hint_numbers("从5亿美元扩到18亿美元")
check("18亿 → 1.8（billion）/ 1800（million）", {"1.8", "1800", "18"} <= h, h)
check("5亿 → 500（million）", "500" in h, h)
check("3000万 → 30（million）", "30" in EV.hint_numbers("投入3000万美元"))
check("12.9万 → 129（thousand）/ 129000", {"129", "129000"} <= EV.hint_numbers("12.9万个漏洞"))
check("实词去掉停用词与 million/billion 这类泛词",
      EV.words("The partners will build open datasets worth a billion") == {"partners", "build", "open", "datasets", "worth"})

print("2. 挑句：门槛 + 必须对得上旁白 + 加权排序")
NAR = "三笔钱：18亿、5亿和3亿美元。"          # 旁白里的数字能对上 1.8 / 500 / 300 三句
r = EV.rank(CANDS, SUMMARY, 3240, narration=NAR)
texts = [x["text"] for x in r]
check("太短 / 超出截图的句子不入选", not any(t.startswith(("Press", "Biohub will")) for t in texts), texts)
check("相关的句子入选；只共有 3 个泛实词、没有共有数字的不入选",
      len(texts) == 3 and not any(t.startswith("International") for t in texts), texts)
check("旁白全中文、没有数字 → 不划亮（宁可滚动，不划一句和嘴上无关的话）",
      EV.rank(CANDS, SUMMARY, 3240, narration="还有更多细节值得看。", title="扩至18亿美元") == [])
check("没有旁白 → 不划亮", EV.rank(CANDS, SUMMARY, 3240, title="扩至18亿美元") == [])
check("旁白里夹的英文词抽出来（小写、去停用词）",
      EV.narration_words("先看Nemotron 3.5 Super VL和Bolt，还有 the API") == {"nemotron", "super", "bolt", "api"})
r = EV.rank(CANDS, SUMMARY, 3240, narration="谷歌DeepMind、Isomorphic和Meta也加入了。")
check("旁白没数字但夹英文词 → 靠英文词对上（划 DeepMind 那句）",
      [x["text"][:11] for x in r] == ["In addition"], [x["text"][:20] for x in r])
r = EV.rank(CANDS, SUMMARY, 3240, narration="这一轮的数据由NIH统一协调。")
check("只对上英文词的句子才入选（NIH 那句，不连带别的）", [x["text"][:3] for x in r] == ["NIH"], [x["text"][:20] for x in r])
r = EV.rank(CANDS, SUMMARY, 3240, narration="谷歌DeepMind、Isomorphic和Meta合计投入3亿美元。")
check("旁白讲 3 亿 → 划 $300 million 那句", r and r[0]["text"].startswith("In addition"), [x["text"][:20] for x in r])
r = EV.rank(CANDS, SUMMARY, 3240, narration="Biohub把计划从5亿美元扩到18亿美元。", title="扩至18亿美元")
check("旁白讲 18 亿 → 划 $1.8 billion 那句", r and r[0]["text"].startswith("Together"))
check("没有英文摘要 → 一句都不挑", EV.rank(CANDS, "", 3240, narration=NAR) == [])
check("对得上旁白、但和摘要毫无关系的句子不入选",
      EV.rank([{"text": "Cookies help us deliver 300 services to you every single day of the week.", "lines": [line(300)]}],
              SUMMARY, 3240, narration=NAR) == [])
check("坐标缺失 / 非数字的候选被跳过",
      EV.rank([{"text": CANDS[1]["text"], "lines": [{"x": "a", "y": 1, "width": 2, "height": 3}]}], SUMMARY, 3240, narration=NAR) == [])
check("行数超过上限不入选",
      EV.rank([{"text": CANDS[1]["text"], "lines": [line(300 + 30 * i) for i in range(EV.MAX_LINES + 1)]}], SUMMARY, 3240,
              narration=NAR) == [])
check("横向超出截图的句子不入选",
      EV.rank([{"text": CANDS[1]["text"], "lines": [line(300, x=1500, w=600)]}], SUMMARY, 3240, narration=NAR) == [])

print("3. evidence 字段：留白、外接框、黑白底")
pick = EV.rank(CANDS, SUMMARY, 3240, narration="扩到18亿美元。", title="扩至18亿美元")[0]
ev = EV.to_evidence(pick)
check("带原句与分数", ev["quote"] == pick["text"] and ev["score"] == pick["score"])
check("行框左右留白 6、上下 2", ev["lines"][0] == {"x": 534, "y": 398, "width": 712, "height": 28}, ev["lines"][0])
check("rect = 所有行的外接框", ev["rect"] == {"x": 534, "y": 398, "width": 712, "height": 88}, ev["rect"])
check("默认白底", ev["theme"] == "light")
dark = [dict(c, dark=True) for c in CANDS]
check("文字是浅色的页面 → theme=dark", EV.to_evidence(EV.rank(dark, SUMMARY, 3240, narration=NAR)[0])["theme"] == "dark")

print("4. capture_all：网页截图镜头写 evidence，同一件事不重复划同一句")
TMP = tempfile.mkdtemp(prefix="daily_ai_ev_")
URL = "https://biohub.org/news/x/"
SL = {"date": "2026-10-08", "stories": [{"id": "s1", "url": URL, "title": "扩至18亿美元", "summary_en": SUMMARY}],
      "shots": [{"id": 1, "kind": "screenshot", "story": "s1", "narration": "从5亿美元扩到18亿美元。"},
                {"id": 2, "kind": "screenshot", "story": "s1", "narration": "其中三家合计投入3亿美元。"},
                {"id": 3, "kind": "screenshot", "story": "s1", "narration": "NIH也会协调此前超过5亿美元投入形成的数据。"},
                {"id": 4, "kind": "screenshot", "story": "s1", "narration": "这件事值得接着看。"}]}

class Fake:
    def __init__(self, sentences=CANDS):
        self.sentences, self.calls = sentences, []
    def render_card(self, shot, story, out_png):
        open(out_png, "wb").write(b"png"); return "card", 1080
    def capture_page(self, url, out_png, want_sentences=False):
        self.calls.append(want_sentences)
        open(out_png, "wb").write(b"png")
        return ("page", 3240, self.sentences) if want_sentences else ("page", 3240)
    def capture_tweet(self, url, out_png, story): raise RuntimeError("no")
    def capture_og(self, url, out_png, story): raise RuntimeError("no")

sl = copy.deepcopy(SL); f = Fake()
C.capture_all(sl, TMP, f, log=lambda m: None)
q = [s.get("evidence", {}).get("quote", "") for s in sl["shots"]]
check("有英文摘要 → 截图时要句子", f.calls == [True] * 4)
check("第 1 镜（讲 18 亿）划 $1.8 billion", q[0].startswith("Together"), q[0][:30])
check("第 2 镜（讲 3 亿）划 $300 million", q[1].startswith("In addition"), q[1][:30])
check("第 3 镜（讲 NIH 5 亿）划 NIH 那句，不和前两镜重复", q[2].startswith("NIH") and q[2] not in q[:2], q[2][:30])
check("第 4 镜旁白对不上任何句子 → 不划亮", "evidence" not in sl["shots"][3])
check("evidence 坐标就是截图像素", sl["shots"][0]["evidence"]["lines"][0]["y"] == 398)

sl2 = copy.deepcopy(sl); sl2["shots"][1].pop("evidence")
C.capture_all(sl2, TMP, Fake(), only={2}, log=lambda m: None)
check("--only 重抓：不会选中别的镜头已经划过的句子",
      sl2["shots"][1]["evidence"]["quote"] not in (q[0], q[2]), sl2["shots"][1]["evidence"]["quote"][:30])

sl3 = copy.deepcopy(SL); sl3["stories"][0].pop("summary_en"); f3 = Fake()
C.capture_all(sl3, TMP, f3, log=lambda m: None)
check("没有英文摘要 → 照旧只截图、不写 evidence",
      f3.calls == [False] * 4 and not any("evidence" in s for s in sl3["shots"]))

class OldFake(Fake):                       # 旧签名的抓取器（不认 want_sentences）也不出错
    def capture_page(self, url, out_png):
        open(out_png, "wb").write(b"png"); return "page", 3240
sl4 = copy.deepcopy(SL); sl4["stories"][0].pop("summary_en")
C.capture_all(sl4, TMP, OldFake(), log=lambda m: None)
check("旧签名抓取器照常回填 page", all(s.get("image_kind") == "page" for s in sl4["shots"]))

sl5 = copy.deepcopy(sl); f5 = Fake(sentences=[])
C.capture_all(sl5, TMP, f5, log=lambda m: None)
check("重抓时挑不到句子 → 旧的 evidence 被清掉（坐标对不上新截图）", not any("evidence" in s for s in sl5["shots"]))

print("5. fx_clips：选段、props、指纹与缓存")
for n in ("shot_01.png", "shot_02.png", "intro.png"):
    open(os.path.join(TMP, n), "wb").write(b"png-" + n.encode())
open(os.path.join(TMP, "narration.mp3"), "wb").write(b"mp3")
EVD = EV.to_evidence(EV.rank(CANDS, SUMMARY, 3240, narration="扩到18亿美元。")[0])
VSL = {"date": "2026-10-08", "take_approved": True, "audio": {"file": os.path.join(TMP, "narration.mp3"), "duration_sec": 20.0},
       "shots": [{"id": 1, "kind": "screenshot", "story": "s1", "image": "shot_01.png", "image_kind": "page", "image_h": 3240,
                  "host": "biohub.org", "start": 0.0, "dur": 12.0, "evidence": EVD, "cues": []},
                 {"id": 2, "kind": "screenshot", "story": "s1", "image": "shot_02.png", "image_kind": "page", "image_h": 3240,
                  "host": "biohub.org", "start": 12.0, "dur": 8.0, "cues": []}]}

def segs_of(sl, d=TMP):
    wins, _ = V.shot_windows(sl)
    return V.expand(wins, sl, exists=lambda n: os.path.isfile(os.path.join(d, n)))

SEGS = segs_of(VSL)
check("evidence_of 只收结构完整的", list(FX.evidence_of(VSL)) == [1])
bad = copy.deepcopy(VSL); bad["shots"][0]["evidence"] = {"quote": "x", "rect": {}, "lines": []}
check("缺行坐标的 evidence 不算", FX.evidence_of(bad) == {})
pl = FX.plan(VSL, SEGS)
check("只挑带 evidence 的截图镜头第一段", [(g["id"], g["beat"]) for g, _ in pl] == [(1, 0)], [(g["id"], g["beat"]) for g, _ in pl])
check("帧数向上取整、不短于段长", FX.frames_for(5.0) == 150 and FX.frames_for(5.01) == 151 and FX.frames_for(0.001) == 1)
seg = dict(pl[0][0])
p = FX.fx_props(seg, dict(EVD, theme="dark"))
check("props：图、尺寸、坐标、时长、主题、画幅", p["evidence"]["image"] == "shot_01.png" and p["evidence"]["width"] == FX.W
      and (p["width"], p["height"]) == (FX.W, FX.H) and FX.fx_props(seg, dict(EVD, image_w=1920))["evidence"]["width"] == 1920
      and p["evidence"]["height"] == 3240 and p["evidence"]["lines"] == EVD["lines"] and p["durSec"] == FX.fx_dur(seg)
      and p["evidence"]["theme"] == "dark")
check("片段不带淡入淡出、不画来源角标", p["fadeIn"] is False and p["fadeOut"] is False and p["showSource"] is False)
check("主题只认 dark，其余一律 light", FX.fx_props(seg, dict(EVD, theme="weird"))["evidence"]["theme"] == "light")
k1 = FX.clip_key(seg, EVD, TMP)
check("指纹随段长变化", FX.clip_key(dict(seg, dur=seg["dur"] + 1), EVD, TMP) != k1)
check("指纹随原句坐标变化", FX.clip_key(seg, dict(EVD, rect=dict(EVD["rect"], x=1)), TMP) != k1)
open(os.path.join(TMP, "shot_01.png"), "ab").write(b"x")
check("指纹随截图内容变化（重抓过）", FX.clip_key(seg, EVD, TMP) != k1)

class FakeRenderer:
    def __init__(self, boom=False):
        self.boom, self.rendered, self.cleaned = boom, [], False
    def render(self, seg, ev, out_path):
        if self.boom:
            open(out_path, "wb").write(b"half")              # 写了一半就失败
            raise RuntimeError("remotion boom")
        self.rendered.append((seg["id"], seg["beat"], os.path.basename(out_path)))
        open(out_path, "wb").write(b"mp4")
    def cleanup(self):
        self.cleaned = True

D5 = tempfile.mkdtemp(prefix="daily_ai_fx5_")
for n in ("shot_01.png", "shot_02.png"):
    open(os.path.join(D5, n), "wb").write(b"png")
r1 = FakeRenderer()
ready = FX.ensure_clips(VSL, segs_of(VSL, D5), D5, renderer=r1, log=lambda m: None)
check("缺片段 → 渲染第 1 镜第一段", r1.rendered and r1.rendered[0][:2] == (1, 0) and list(ready) == [1], r1.rendered)
check("产物 fx_01.mp4 + fx_01.json（key / 帧数）", os.path.isfile(os.path.join(D5, "fx_01.mp4"))
      and json.load(open(os.path.join(D5, "fx_01.json")))["frames"] == ready[1]["frames"] == FX.frames_for(FX.fx_dur(SEGS[0])))
check("不留半截临时文件", not any(n.endswith(".part.mp4") for n in os.listdir(D5)))
check("注入的渲染器不由 ensure_clips 清理（调用方的）", r1.cleaned is False)
r2 = FakeRenderer()
ready2 = FX.ensure_clips(VSL, segs_of(VSL, D5), D5, renderer=r2, log=lambda m: None)
check("输入没变 → 直接复用、不重渲", r2.rendered == [] and ready2 == ready)
sl_t = copy.deepcopy(VSL); sl_t["shots"][1]["start"] = 13.0          # 第 1 镜窗口变长 → 段长变 → 过期
r3 = FakeRenderer()
FX.ensure_clips(sl_t, segs_of(sl_t, D5), D5, renderer=r3, log=lambda m: None)
check("时间轴变了 → 重渲", len(r3.rendered) == 1)
check("render=False → 过期的不补渲、也不拿来用",
      FX.ensure_clips(VSL, segs_of(VSL, D5), D5, render=False, renderer=FakeRenderer(), log=lambda m: None) == {})
D6 = tempfile.mkdtemp(prefix="daily_ai_fx6_")
open(os.path.join(D6, "shot_01.png"), "wb").write(b"png")
check("渲染失败 → 跳过、不留半截文件",
      FX.ensure_clips(VSL, segs_of(VSL, D6), D6, renderer=FakeRenderer(boom=True), log=lambda m: None) == {}
      and not any(n.startswith("fx_") for n in os.listdir(D6)), os.listdir(D6))
os.environ["VIDEO_FX"] = "0"
off = FX.ensure_clips(VSL, segs_of(VSL, D5), D5, renderer=FakeRenderer(), log=lambda m: None)
avail = FX.fx_available()
os.environ.pop("VIDEO_FX")
check("VIDEO_FX=0 → 整个关掉（已有片段也不用）", off == {} and avail is False)
# 回归（2026-10-21）：CI 的 fx_clips.py 按原始时间轴算指纹，build（竖屏的干净横屏 / 日播合成）按整帧对齐过的算
# → 素材包里 9 镜全被判过期，本机竖屏全回退成截图、CI 合成时又重渲一遍。
D7 = tempfile.mkdtemp(prefix="daily_ai_fx7_")
for n in ("shot_01.png", "shot_02.png"):
    open(os.path.join(D7, n), "wb").write(b"png")
sl_o = copy.deepcopy(VSL); sl_o["shots"][1]["start"] = 12.137; sl_o["shots"][0]["dur"] = 12.137   # 段长不是整帧
raw = segs_of(sl_o, D7); snapped = V.snap_to_frames(raw)
check("测试前提：两种时间轴段长确实不同", raw[0]["dur"] != snapped[0]["dur"], (raw[0]["dur"], snapped[0]["dur"]))
check("原始 / 整帧对齐的时间轴 → 同一个指纹", FX.clip_key(raw[0], EVD, D7) == FX.clip_key(snapped[0], EVD, D7))
check("片段帧数不短于任何一种时间轴下的这一段",
      FX.frames_for(FX.fx_dur(raw[0])) >= max(FX.frames_for(raw[0]["dur"]), FX.frames_for(snapped[0]["dur"])))
rc = FakeRenderer()
FX.ensure_clips(sl_o, raw, D7, renderer=rc, log=lambda m: None)                    # CI：fx_clips.py 用原始时间轴
rb = FakeRenderer()
hit = FX.ensure_clips(sl_o, snapped, D7, renderer=rb, log=lambda m: None)          # 本机 build：整帧对齐
check("CI 渲的片段 → build 直接复用、不重渲", len(rc.rendered) == 1 and rb.rendered == [] and list(hit) == [1], rb.rendered)
# 旧素材包（指纹按原始段长算的）：build 靠 snap_to_frames 留下的 dur_src 还认得
k_old = FX.legacy_key(raw[0], EVD, D7)
json.dump({"key": k_old, "frames": FX.frames_for(raw[0]["dur"]), "dur_sec": 0}, open(os.path.join(D7, "fx_01.json"), "w"))
rl = FakeRenderer()
check("旧算法指纹的片段（CI 已上传的素材包）→ build 也复用",
      list(FX.ensure_clips(sl_o, snapped, D7, renderer=rl, log=lambda m: None)) == [1] and rl.rendered == [])
check("旧片段比这一段短 → 不复用（拼进去会短帧）",
      FX.cached(D7, 1, k_old, min_frames=FX.frames_for(raw[0]["dur"]) + 1) is None)
check("整帧段长的浮点误差不算短（4.966667 秒 = 149 帧）", FX._frames_needed(round(149 / 30, 6)) == 149)

check("没有 evidence → 什么都不做", FX.ensure_clips({"shots": []}, [], D5, renderer=FakeRenderer()) == {})

print("6. FxRenderer 命令")
rcalls, fcalls, public_seen = [], [], []
def fake_remotion(args, timeout=0):
    rcalls.append(args)
    if args[0] == "bundle":
        public_seen.append(sorted(os.listdir(args[args.index("--public-dir") + 1])))
def fake_ffmpeg(args, cwd, timeout=0):
    fcalls.append(args)
    open(args[-1] if os.path.isabs(args[-1]) else os.path.join(cwd, args[-1]), "wb").write(b"mp4")
fr = FX.FxRenderer(TMP, ["shot_01.png", "shot_01.png", None], remotion=fake_remotion, ffmpeg=fake_ffmpeg)
out1 = os.path.join(tempfile.mkdtemp(), "fx_01.mp4")
fr.render(dict(seg, beat=0), EVD, out1)
fr.render(dict(seg, id=2, beat=0), EVD, out1)
check("一次只打一个包", [a[0] for a in rcalls] == ["bundle", "render", "render"], [a[0] for a in rcalls])
check("打包的 public 只放要用的截图（不拷整个画面目录）", public_seen == [["shot_01.png"]], public_seen)
check("包和 public 都不在画面目录里面", not os.path.abspath(fr.tmp).startswith(os.path.abspath(TMP) + os.sep))
props_file = [a for a in rcalls[1] if a.startswith("--props=")][0].split("=", 1)[1]
check("props 文件内容就是 fx_props", json.load(open(props_file)) == FX.fx_props(dict(seg, beat=0), EVD))
norm = fcalls[0]
check("Remotion 出片后统一成 tv 色域 yuv420p、30fps、无音轨，写到指定路径",
      "scale=out_range=tv" in norm[norm.index("-vf") + 1] and "-an" in norm and norm[-1] == out1 and "-t" not in norm, norm)
fr.cleanup()
check("cleanup 删掉临时目录", not os.path.exists(fr.tmp))
rcalls = []
def boom_bundle(args, timeout=0):
    rcalls.append(args)
    if args[0] == "bundle":
        raise RuntimeError("bundle boom")
fr = FX.FxRenderer(TMP, ["shot_01.png"], remotion=boom_bundle, ffmpeg=fake_ffmpeg)
for i in range(2):
    try:
        fr.render(dict(seg, beat=0), EVD, out1); check("打包失败要抛错", False)
    except RuntimeError:
        pass
check("打包失败一次后，不再每镜重试打包", [a[0] for a in rcalls] == ["bundle"], rcalls)
fr.cleanup()

print("7. 全自动成片：用划亮片段替换第一段，失败回退下滚")
calls = []
def fake_runner(args, cwd, timeout=0):
    calls.append(args)
    open(os.path.join(cwd, args[-1]) if not os.path.isabs(args[-1]) else args[-1], "wb").write(b"mp4")
D7 = tempfile.mkdtemp(prefix="daily_ai_fx7_")
for n in ("shot_01.png", "shot_02.png", "narration.mp3"):
    open(os.path.join(D7, n), "wb").write(b"x")
sl7 = copy.deepcopy(VSL); sl7["audio"]["file"] = os.path.join(D7, "narration.mp3")
r7 = FakeRenderer()
v = V.build(copy.deepcopy(sl7), D7, tempfile.mkdtemp(), runner=fake_runner, log=lambda m: None, burn=False, fx=r7)
fxcmd = [a for a in calls if a[-1] == "clip_01_0.mp4"]
check("第 1 镜第一段用 fx_01.mp4 作输入", len(fxcmd) == 1 and fxcmd[0][fxcmd[0].index("-i") + 1].endswith("fx_01.mp4"), fxcmd)
vf = fxcmd[0][fxcmd[0].index("-vf") + 1] if fxcmd else ""
check("裁到段长 + 首段淡入（镜内不是末段 → 不淡出）", fxcmd and "-t" in fxcmd[0] and "fade=t=in" in vf and "fade=t=out" not in vf, vf)
others = [a[-1] for a in calls if a[-1].startswith("clip_") and a[-1] != "clip_01_0.mp4"]
check("其余段照旧 ffmpeg 渲染", "clip_01_1.mp4" in others and "clip_02_0.mp4" in others, others)
check("记录划亮镜头数", v["evidence_clips"] == 1)
calls = []
v = V.build(copy.deepcopy(sl7), D7, tempfile.mkdtemp(), runner=fake_runner, log=lambda m: None, burn=False, fx=FakeRenderer())
check("第二次合成复用已有片段（不重渲）", v["evidence_clips"] == 1)
calls = []
D8 = tempfile.mkdtemp(prefix="daily_ai_fx8_")
for n in ("shot_01.png", "shot_02.png", "narration.mp3"):
    open(os.path.join(D8, n), "wb").write(b"x")
sl8 = copy.deepcopy(VSL); sl8["audio"]["file"] = os.path.join(D8, "narration.mp3")
v = V.build(sl8, D8, tempfile.mkdtemp(), runner=fake_runner, log=lambda m: None, burn=False, fx=FakeRenderer(boom=True))
check("片段渲染失败 → 回退 ffmpeg 下滚，成片照出", v["evidence_clips"] == 0
      and any(a[-1] == "clip_01_0.mp4" and "-framerate" in a and V.LOOP in a[a.index("-filter_complex") + 1] for a in calls))

print("8. CapCut 草稿：第一段放划亮视频素材")
out_root = tempfile.mkdtemp(prefix="daily_ai_cd_")
res = CD.export_draft(copy.deepcopy(sl7), D7, out_root, render_fx=False)
content = json.load(open(os.path.join(res["draft_dir"], "draft_info.json")))
vids = [m for m in content["materials"]["videos"] if m["type"] == "video"]
check("有 1 个视频素材 fx_01.mp4（复用第 7 节渲好的）", res["fx_clips"] == 1 and len(vids) == 1
      and os.path.basename(vids[0]["path"]) == "fx_01.mp4", [m["type"] for m in content["materials"]["videos"]])
check("片段文件复制进草稿文件夹", os.path.isfile(os.path.join(res["draft_dir"], "fx_01.mp4")))
meta7 = json.load(open(os.path.join(D7, "fx_01.json")))
check("视频素材：真实时长、画幅尺寸、无音轨", vids[0]["duration"] == round(meta7["frames"] / 30 * 1_000_000)
      and (vids[0]["width"], vids[0]["height"]) == (CD.W, CD.H) and vids[0]["has_audio"] is False)
track = content["tracks"][0]["segments"]
first = next(sg for sg in track if sg["material_id"] == vids[0]["id"])
seg0 = segs_of(sl7, D7)[0]
check("放在第 1 镜第一段的位置，片段时长 = 素材取用时长、不超过素材",
      first["target_timerange"]["start"] == CD._us(seg0["start"])
      and first["target_timerange"]["duration"] == first["source_timerange"]["duration"] <= vids[0]["duration"])
check("视频片段不加关键帧、原样铺满", first["common_keyframes"] == [] and first["clip"]["scale"] == {"x": 1.0, "y": 1.0})
photos_for_1 = [sg for sg in track if sg["material_id"] != vids[0]["id"]]
check("其余段仍是图片（第 1 镜第二段 + 第 2 镜）", len(photos_for_1) == len(segs_of(sl7, D7)) - 1)
broll = open(res["broll"], encoding="utf-8").read()
check("B-roll 清单注明原文划亮片段与原句", "原文划亮片段 fx_01.mp4" in broll and EVD["quote"][:20] in broll)
inst = tempfile.mkdtemp(prefix="daily_ai_inst_")
res2 = CD.export_draft(copy.deepcopy(sl7), D7, out_root, install_dir=inst, render_fx=False)
c2 = json.load(open(os.path.join(res2["installed"], "draft_info.json")))
v2 = [m for m in c2["materials"]["videos"] if m["type"] == "video"]
check("装进软件目录后，视频素材路径改指向安装后的草稿文件夹",
      v2 and v2[0]["path"] == os.path.join(res2["installed"], "fx_01.mp4") and os.path.isfile(v2[0]["path"]))
D9 = tempfile.mkdtemp(prefix="daily_ai_fx9_")
for n in ("shot_01.png", "shot_02.png", "narration.mp3"):
    open(os.path.join(D9, n), "wb").write(b"x")
res3 = CD.export_draft(copy.deepcopy(sl7), D9, tempfile.mkdtemp(), render_fx=False)
c3 = json.load(open(os.path.join(res3["draft_dir"], "draft_info.json")))
check("没有片段且不补渲 → 照旧全是图片", res3["fx_clips"] == 0 and all(m["type"] == "photo" for m in c3["materials"]["videos"]))
r9 = FakeRenderer()
res4 = CD.export_draft(copy.deepcopy(sl7), D9, tempfile.mkdtemp(), fx_renderer=r9)
check("缺片段且允许补渲 → 当场渲染并放进草稿", len(r9.rendered) == 1 and res4["fx_clips"] == 1)

print(f"\n{ok} passed, {fail} failed")
sys.exit(1 if fail else 0)
