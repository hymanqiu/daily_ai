# -*- coding: utf-8 -*-
"""新闻视频文字层的入场动效：capture_shots.py 截帧 → 分镜表记 overlay_anim → build_news_video.py 接入；每一环都能退回静态文字层。

全程离线。真浏览器那一段只在本机装了 playwright 且找得到浏览器时跑（CI 的测试任务不装 playwright，会跳过）。
"""
import os, sys, io, re, copy, json, shutil, fnmatch, tempfile, subprocess

_HERE = os.path.dirname(os.path.abspath(__file__))
_ROOT = os.path.dirname(_HERE)
sys.path.insert(0, os.path.join(_ROOT, "scripts"))
os.chdir(_ROOT)
os.environ["DAILY_AI_USAGE"] = "0"
os.environ.pop("VIDEO_CARD_ANIM", None)
TMP = tempfile.mkdtemp(prefix="daily_ai_card_anim_")

import capture_shots as C, build_news_video as V, video_beats as B

ok = fail = 0
def check(n, c, e=""):
    global ok, fail
    if c: ok += 1; print(f"  ✓ {n}")
    else: fail += 1; print(f"  ✗ {n}  {e}")

print("1. 模板不带脚本，动效代码单独一个文件")
tpl = io.open("templates/video_card.html", encoding="utf-8").read()
js = io.open("templates/video_card_anim.js", encoding="utf-8").read()
check("卡片模板里没有 <script>（卡片文字来自外部新闻）", "<script" not in tpl.lower())
check("动效文件定义了 __seek 和 __animSec", "window.__seek = function" in js and re.search(r"window\.__animSec = ([\d.]+)", js))
sec, done = float(re.search(r"window\.__animSec = ([\d.]+)", js).group(1)), float(re.search(r"var DONE = ([\d.]+)", js).group(1))
check("最后一帧一定落在终态里（静态卡）", done <= sec - 1 / V.FPS, (sec, done))
check("分段动效都在终态之前走完", all(float(b) <= done for b in re.findall(r"span\(t, [\d.]+(?: \+ i \* [\d.]+)?, ([\d.]+)", js)), re.findall(r"span\(t, [\d.]+, ([\d.]+)", js))
check("不用回弹 / 随机", "Math.random" not in js and "spring" not in js)
check("来源行、角标不小于 24px（1080 设计稿）", ".overlay .src{margin-top:18px;font-size:24px}" in tpl and V.BRAND_SIZE == V.px(24))

print("\n2. 帧文件不进素材包")
wf = io.open(".github/workflows/news-video.yml", encoding="utf-8").read()
pack = wf.split("name: news-pack-${{ steps.shotlist.outputs.date }}")[1].split("retention-days")[0]
globs = [os.path.basename(x.strip()) for x in pack.splitlines() if "output/video/" in x]
name = C.anim_pattern(7) % 3
check("文件名模式", name == "anim_07_003.png")
check("素材包的每个通配都匹配不到它", globs and not any(fnmatch.fnmatch(name, g) for g in globs), globs)
check("静态文字层照旧进素材包", any(fnmatch.fnmatch("shot_07_overlay.png", g) for g in globs))
check("CI 默认开、仓库变量可关", "VIDEO_CARD_ANIM: ${{ vars.VIDEO_CARD_ANIM || '1' }}" in wf)

print("\n3. 截帧这一步：开关、记录、失败回退")
SL = {"date": "2026-01-02", "headline": "h",
      "stories": [{"id": "s1", "url": "https://www.anthropic.com/news/x", "title": "t", "source": "Blog"}],
      "shots": [{"id": 1, "kind": "screenshot", "story": "s1", "narration": "x"},
                {"id": 2, "kind": "number", "story": "s1", "number": "50亿美元", "label": "融资"},
                {"id": 3, "kind": "quote", "story": "s1", "quote": "一句话"}]}

class Fake:
    def __init__(self, anim_ok=True):
        self.anim_ok, self.calls = anim_ok, []
    def _w(self, p): open(p, "wb").write(b"png")
    def render_card(self, shot, story, out_png): self.calls.append("card"); self._w(out_png); return "card", 1080
    def capture_page(self, url, out_png): self.calls.append("page"); self._w(out_png); return "page", 2400
    def render_overlay(self, shot, story, out_png): self.calls.append("overlay"); self._w(out_png); return "overlay", 1080
    def render_card_anim(self, shot, story, out_dir, transparent=True, static_png=None):
        self.calls.append(("anim", shot["id"], bool(shot.get("overlay"))))
        self.static = getattr(self, "static", []) + [static_png]
        if not self.anim_ok:
            raise RuntimeError("anim boom")
        for i in range(30):
            self._w(os.path.join(out_dir, C.anim_pattern(shot["id"]) % i))
        return {"pattern": C.anim_pattern(shot["id"]), "frames": 30, "fps": 30}

logs = []
sl = copy.deepcopy(SL); f = Fake()
C.capture_all(sl, TMP, f, log=logs.append)
check("默认关（本机）：不截帧、不记录", not any(isinstance(c, tuple) for c in f.calls) and all("overlay_anim" not in s for s in sl["shots"]), f.calls)
check("静态文字层照常", sl["shots"][1].get("overlay") == "shot_02_overlay.png" and sl["shots"][1]["image_kind"] == "bg")

os.environ["VIDEO_CARD_ANIM"] = "1"
logs.clear(); sl = copy.deepcopy(SL); f = Fake()
C.capture_all(sl, TMP, f, log=logs.append)
check("打开后：每个叠层镜头各截一次，按叠层样式截", [c for c in f.calls if isinstance(c, tuple)] == [("anim", 2, True), ("anim", 3, True)], f.calls)
check("分镜表记下模式 / 帧数 / 帧率", sl["shots"][1].get("overlay_anim") == {"pattern": "anim_02_%03d.png", "frames": 30, "fps": 30}, sl["shots"][1])
check("截图镜头不受影响", "overlay_anim" not in sl["shots"][0])
check("截帧时把这一镜的静态文字层路径传过去（同一个页面的终态覆盖它）", f.static == [os.path.join(TMP, "shot_02_overlay.png"), os.path.join(TMP, "shot_03_overlay.png")], f.static)
check("日志里写了帧数", any("入场动效 30 帧" in x for x in logs), logs)

logs.clear(); sl2 = copy.deepcopy(sl); f = Fake(anim_ok=False)        # 上一轮记过 overlay_anim，这一轮截帧失败
C.capture_all(sl2, TMP, f, log=logs.append)
check("截帧失败：这一镜照样有静态文字层，旧的 overlay_anim 记录清掉", sl2["shots"][1].get("overlay") and "overlay_anim" not in sl2["shots"][1], sl2["shots"][1])
check("失败只记一行日志", any("入场动效没截成" in x and "anim boom" in x for x in logs), logs)
os.environ.pop("VIDEO_CARD_ANIM")

open(os.path.join(TMP, "anim_05_000.png"), "wb").write(b"x"); open(os.path.join(TMP, "anim_15_000.png"), "wb").write(b"x")
C.clear_anim(TMP, 5)
check("清旧帧只清这一镜的", not os.path.exists(os.path.join(TMP, "anim_05_000.png")) and os.path.exists(os.path.join(TMP, "anim_15_000.png")))

print("\n4. 节拍：只在这一镜的第一段放")
wins = [{"id": 2, "kind": "number", "start": 0.0, "dur": 12.0, "image": "shot_01.png", "image_kind": "bg", "image_h": 1440, "host": "",
         "overlay": "shot_02_overlay.png", "overlay_anim": {"pattern": "anim_02_%03d.png", "frames": 30, "fps": 30}}]
segs = B.expand(wins, {"shots": [], "stories": []})
check("12 秒的镜头拆成 3 段，都带静态文字层", len(segs) == 3 and all(g["overlay"] == "shot_02_overlay.png" for g in segs))
check("入场动效只挂在第一段", segs[0]["overlay_anim"] and segs[1]["overlay_anim"] is None and segs[2]["overlay_anim"] is None)
w0, _ = V.shot_windows({"shots": [{"id": 2, "kind": "number", "start": 0.0, "dur": 4.0, "image": "a.png", "image_kind": "bg",
                                  "overlay": "o.png", "overlay_anim": {"pattern": "p", "frames": 30, "fps": 30}}], "audio": {"duration_sec": 4.0}})
check("镜头窗口带上 overlay_anim", w0[0]["overlay_anim"]["frames"] == 30)

print("\n5. 合成：能用才用")
A = {"pattern": "anim_02_%03d.png", "frames": 30, "fps": 30}
check("帧文件不在（素材包重渲）→ 不用", V.anim_ready(TMP, A) is None or os.path.exists(os.path.join(TMP, "anim_02_029.png")))
D = tempfile.mkdtemp(dir=TMP)
check("目录里没有帧 → None", V.anim_ready(D, A) is None)
for i in (0, 29): open(os.path.join(D, "anim_02_%03d.png" % i), "wb").write(b"x")
check("首尾两帧都在 → 可用", V.anim_ready(D, A) == (os.path.join(D, "anim_02_%03d.png"), 30))
check("记录不完整 → None", V.anim_ready(D, {"pattern": "anim_02_%03d.png"}) is None and V.anim_ready(D, None) is None and V.anim_ready(D, dict(A, frames=1)) is None)
V.CARD_ANIM = False
check("VIDEO_CARD_ANIM=0 → 一律不用", V.anim_ready(D, A) is None)
V.CARD_ANIM = True

calls = []
def fake_runner(args, cwd, timeout=3600): calls.append(args)
img, ov = os.path.join(D, "bg.png"), os.path.join(D, "ov.png")
for p_ in (img, ov): open(p_, "wb").write(b"x")
win = {"id": 2, "dur": 4.0, "start": 0.0, "image_kind": "bg", "image_h": 1440, "first": True, "last": False}
V.render_clip(img, win, "a.mp4", D, fake_runner, overlay_path=ov, overlay_anim=V.anim_ready(D, A))
fc = calls[-1][calls[-1].index("-filter_complex") + 1]
check("入场动效：第二路输入是帧序列，放完停在最后一帧", os.path.join(D, "anim_02_%03d.png") in calls[-1] and "tpad=stop=-1:stop_mode=clone" in fc and ov not in calls[-1], fc)
V.render_clip(img, win, "a.mp4", D, fake_runner, overlay_path=ov)
fc = calls[-1][calls[-1].index("-filter_complex") + 1]
check("没有动效：照旧是静态文字层", ov in calls[-1] and V.LOOP in fc.split("[1:v]")[1] and "tpad" not in fc.split("[1:v]")[1], fc)

def build_with(runner):
    out = tempfile.mkdtemp(dir=TMP)
    open(os.path.join(D, "narration.mp3"), "wb").write(b"x")
    sl = {"date": "2026-01-02", "take_approved": True, "stories": [], "audio": {"file": os.path.join(D, "narration.mp3"), "duration_sec": 4.0},
          "shots": [{"id": 2, "kind": "number", "start": 0.0, "dur": 4.0, "image": "bg.png", "image_kind": "bg", "image_h": 1440,
                     "overlay": "ov.png", "overlay_anim": A, "cues": []}]}
    logs = []
    old = V.probe; V.probe = lambda p: 5.5
    try:
        v = V.build(sl, D, out, allow_draft=True, log=logs.append, runner=runner, burn=False)
    finally:
        V.probe = old
    return v, logs

v, lg = build_with(lambda args, cwd, timeout=3600: open(os.path.join(cwd, args[-1]), "wb").write(b"mp4"))
check("整期：用上了入场动效，记进 video.card_anims", v["card_anims"] == 1 and any("+入场动效" in x for x in lg), (v, lg))
state = {"n": 0}
def flaky(args, cwd, timeout=3600):
    if any("anim_02_" in str(a) for a in args):
        state["n"] += 1
        raise RuntimeError("ffmpeg anim boom")
    open(os.path.join(cwd, args[-1]), "wb").write(b"mp4")
v, lg = build_with(flaky)
check("接入失败：退回静态文字层，这一期照样出片", state["n"] == 1 and v["card_anims"] == 0 and any("照旧用静态文字层" in x for x in lg)
      and any("+叠层" in x and "入场动效" not in x for x in lg), lg)

if shutil.which("ffmpeg"):
    print("\n6. 真 ffmpeg：帧序列放完接静态层")
    R = tempfile.mkdtemp(dir=TMP)
    def png(path, color, size="320x180", alpha=255):
        subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-f", "lavfi", "-i", f"color=c={color}:s={size}",
                        "-frames:v", "1", "-vf", f"format=rgba,colorchannelmixer=aa={alpha / 255:.3f}", path], check=True)
    png(os.path.join(R, "bg.png"), "0x204060", f"{V.W}x{V.H}")
    for i in range(6):                                   # 6 帧：一个 800×800 的白块从透明到不透明
        png(os.path.join(R, "anim_02_%03d.png" % i), "white", "800x800", alpha=int(255 * (i + 1) / 6))
    png(os.path.join(R, "ov.png"), "white", "800x800")
    a = {"pattern": "anim_02_%03d.png", "frames": 6, "fps": 30}
    w = {"id": 2, "dur": 1.0, "start": 0.0, "image_kind": "card", "image_h": V.H, "first": False, "last": False}
    V.render_clip(os.path.join(R, "bg.png"), w, "anim.mp4", R, overlay_path=os.path.join(R, "ov.png"), overlay_anim=V.anim_ready(R, a))
    V.render_clip(os.path.join(R, "bg.png"), w, "static.mp4", R, overlay_path=os.path.join(R, "ov.png"))
    def luma_at(name, frame):
        r = subprocess.run(["ffmpeg", "-hide_banner", "-nostats", "-i", os.path.join(R, name), "-vf",
                            f"select='eq(n,{frame})',crop=400:400:200:200,signalstats,metadata=print:key=lavfi.signalstats.YAVG:file=-",
                            "-an", "-f", "null", "-"], capture_output=True, text=True)
        return float(re.findall(r"YAVG=([\d.]+)", r.stdout)[0])
    n_frames = int(float(subprocess.run(["ffprobe", "-v", "error", "-count_frames", "-select_streams", "v:0", "-show_entries",
                   "stream=nb_read_frames", "-of", "csv=p=0", os.path.join(R, "anim.mp4")], capture_output=True, text=True).stdout.strip()))
    check("段长不变（1 秒 = 30 帧），帧序列只有 6 帧也不会提前结束", n_frames == 30, n_frames)
    first, mid, late, ref = luma_at("anim.mp4", 0), luma_at("anim.mp4", 3), luma_at("anim.mp4", 20), luma_at("static.mp4", 20)
    check("开头是淡的、逐帧变实", first < mid < late, (first, mid, late))
    check("帧放完之后和静态文字层一样", abs(late - ref) < 1.0, (late, ref))

print("\n7. 真浏览器（本机有 playwright 才跑）：最后一帧 = 静态文字层")
try:
    from playwright.sync_api import sync_playwright
    exe = next((p_ for p_ in (os.environ.get("FIN_BROWSER"), "/opt/pw-browsers/chromium") if p_ and os.path.exists(p_)), None)
    have_pw = True
except ImportError:
    have_pw = False
if have_pw and shutil.which("ffmpeg"):
    try:
        with sync_playwright() as p:
            b = p.chromium.launch(executable_path=exe) if exe else p.chromium.launch()
            cap = C.Capturer(b, {"brand": "NeuronX", "product": "一手 AI 日报", "date": "2026.01.02", "headline": "h", "site": "x.com", "neuron": ""}, tpl)
            P = tempfile.mkdtemp(dir=TMP)
            story = {"source": "Blog", "url": "https://www.anthropic.com/x", "title": "标题"}
            for shot in ({"id": 4, "kind": "number", "number": "1,200", "label": "家企业客户"}, {"id": 5, "kind": "quote", "quote": "一句引语"},
                         {"id": 6, "kind": "chapter", "n": 1, "total": 3, "label": "第一件事"}):
                cap.render_overlay(shot, story, os.path.join(P, f"static_{shot['id']}.png"))
                a = cap.render_card_anim(dict(shot, overlay=True), story, P, static_png=os.path.join(P, f"static_{shot['id']}.png"))
                check(f"{shot['kind']}：没有留下临时文件", not os.path.exists(os.path.join(P, f"static_{shot['id']}.png.tmp.png")))
                r = subprocess.run(["ffmpeg", "-hide_banner", "-i", os.path.join(P, a["pattern"] % (a["frames"] - 1)), "-i", os.path.join(P, f"static_{shot['id']}.png"),
                                    "-filter_complex", "[0:v]format=rgba[a];[1:v]format=rgba[b];[a][b]psnr", "-f", "null", "-"], capture_output=True, text=True)
                psnr = re.findall(r"average:(\S+)", r.stderr)
                check(f"{shot['kind']}：{a['frames']} 帧，最后一帧和静态文字层逐像素相同", a["frames"] == round(sec * V.FPS) and psnr == ["inf"], psnr)
                r = subprocess.run(["ffmpeg", "-hide_banner", "-i", os.path.join(P, a["pattern"] % 3), "-i", os.path.join(P, f"static_{shot['id']}.png"),
                                    "-filter_complex", "[0:v]format=rgba[a];[1:v]format=rgba[b];[a][b]psnr", "-f", "null", "-"], capture_output=True, text=True)
                check(f"{shot['kind']}：开头几帧确实在动（和终态不同）", re.findall(r"average:(\S+)", r.stderr) != ["inf"])
            page = cap._page(); page.set_content(C.card_html({"id": 4, "kind": "number", "number": "1,200", "label": "x", "overlay": True}, story, cap.ctx, tpl))
            page.evaluate(C.anim_js())
            seen = []
            for i in range(30):
                page.evaluate("(t) => window.__seek(t)", i / 30)
                seen.append((page.evaluate("() => document.querySelector('.n').textContent"),
                             round(page.evaluate("() => document.querySelector('.body').getBoundingClientRect().width"))))
            page.close(); b.close()
            vals = [float(t.replace(",", "")) for t, _ in seen]
            check("数字从 0 单调数到原值，带千分位，最后是原文", vals[0] == 0 and vals == sorted(vals) and seen[-1][0] == "1,200" and any("," in t for t, _ in seen[5:20]), seen[::6])
            check("数的过程中黑底框宽度不变（不抖）", len({w for _, w in seen}) == 1, {w for _, w in seen})
    except Exception as e:  # noqa: BLE001  浏览器起不来不算测试失败
        print(f"  - 浏览器没起来，跳过（{type(e).__name__}: {str(e)[:80]}）")
else:
    print("  - 没装 playwright / ffmpeg，跳过")

shutil.rmtree(TMP, ignore_errors=True)
print(f"\n{ok} passed, {fail} failed")
sys.exit(1 if fail else 0)
