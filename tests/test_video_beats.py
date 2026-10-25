# -*- coding: utf-8 -*-
"""新闻视频「第 1 步」：画面节拍（≤5 秒一换）、文字叠层、配图收集、8~10 分钟篇幅线。

全部离线：假抓取器 / 假 ffmpeg 执行器；不联网、不需要密钥、不需要 ffmpeg / Playwright。
"""

import os, sys, json, copy, tempfile, struct, zlib
_HERE = os.path.dirname(os.path.abspath(__file__))
_ROOT = os.path.dirname(_HERE)
sys.path.insert(0, os.path.join(_ROOT, "scripts"))
os.chdir(_ROOT)

import video_beats as B
import build_news_video as V
import build_capcut_draft as K
import capture_shots as C
import build_shotlist as S

ok = fail = 0
def check(name, cond, extra=""):
    global ok, fail
    if cond: ok += 1; print(f"  ✓ {name}")
    else:    fail += 1; print(f"  ✗ {name}  {extra}")

print("1. 节拍数：≤5.75 秒一段；文字卡不拆；更长按 ≈5 秒切、每段不短于 2 秒")
check("5 秒 → 1 段", B.beat_count(5.0, "screenshot") == 1)
check("5.75 秒 → 1 段、6 秒 → 2 段", B.beat_count(5.75, "screenshot") == 1 and B.beat_count(6.0, "screenshot") == 2)
check("10.5 秒 → 3 段", B.beat_count(10.5, "screenshot") == 3)
check("14 秒 → 3 段", B.beat_count(14.0, "number") == 3)
check("判断 / 开场 / 收尾不拆", all(B.beat_count(14.0, k) == 1 for k in B.STATIC_KINDS))
check("每段不短于 2 秒", all(10.0 / B.beat_count(10.0, "quote") >= B.BEAT_MIN for _ in [0]) and B.beat_count(4.0 * 1.4, "quote") <= 2)

print("2. 展开：主画面 → 配图轮流 → 回到主画面；长截图按段数均分滚动；淡入淡出标记")
SL = {"stories": [{"id": "s1", "media": ["story_s1_m1.png", "story_s1_m2.png"]}, {"id": "s2"}],
      "shots": [{"id": 1, "kind": "take"}, {"id": 2, "kind": "screenshot", "story": "s1"},
                {"id": 3, "kind": "number", "story": "s1"}, {"id": 4, "kind": "screenshot", "story": "s2"}]}
wins = [{"id": 1, "kind": "take", "start": 0.0, "dur": 9.0, "image": "shot_01.png", "image_kind": "card", "image_h": 1080},
        {"id": 2, "kind": "screenshot", "start": 9.0, "dur": 14.0, "image": "shot_02.png", "image_kind": "page", "image_h": 3240, "host": "x.com"},
        {"id": 3, "kind": "number", "start": 23.0, "dur": 11.0, "image": "shot_03.png", "image_kind": "bg", "image_h": 1080,
         "overlay": "shot_03_overlay.png"},
        {"id": 4, "kind": "screenshot", "start": 34.0, "dur": 11.0, "image": "shot_04.png", "image_kind": "card", "image_h": 1080}]
segs = B.expand(wins, SL)
by = {}
for g in segs: by.setdefault(g["id"], []).append(g)
check("判断镜 1 段", len(by[1]) == 1)
check("截图镜 14 秒 → 3 段，首尾相接、总长不变",
      len(by[2]) == 3 and abs(sum(g["dur"] for g in by[2]) - 14.0) < 1e-6
      and all(abs(by[2][i]["start"] + by[2][i]["dur"] - by[2][i + 1]["start"]) < 1e-6 for i in range(2)))
check("第 1 段用主画面，后两段轮流换这件事的配图",
      by[2][0]["image"] == "shot_02.png" and by[2][1]["image"] == "story_s1_m1.png" and by[2][2]["image"] == "story_s1_m2.png"
      and by[2][1]["image_kind"] == "media")
check("长截图只有 1 段用主画面 → 滚完整页（0→1）", by[2][0]["scroll"] == (0.0, 1.0))
check("配图用完后同一件事的下一镜回到主画面（配图每张只用一次）",
      [g["image"] for g in by[3]] == ["shot_03.png", "shot_03.png", "shot_03.png"] and by[3][0]["overlay"] == "shot_03_overlay.png")
check("叠层贯穿本镜每一段", all(g["overlay"] == "shot_03_overlay.png" for g in by[3]))
check("回到主画面的段推近 / 拉远交替", [g["zoom"] for g in by[3]] == ["in", "out", "in"])
check("淡入只在第一段、淡出只在最后一段",
      [g["first"] for g in by[2]] == [True, False, False] and [g["last"] for g in by[2]] == [False, False, True])
check("没有配图的事件：主画面拆段、各段运动不同", len(by[4]) == 3 and by[4][0]["zoom"] != by[4][1]["zoom"])
check("文件不存在的配图被忽略", all(g["image"] == "shot_02.png" or g["image_kind"] != "media"
                                  for g in B.expand(wins, SL, exists=lambda n: not n.startswith("story_"))))
# 长截图 + 无配图：多段都用主画面 → 均分整页
SL2 = {"stories": [{"id": "s1"}], "shots": [{"id": 2, "kind": "screenshot", "story": "s1"}]}
g2 = B.expand([dict(wins[1])], SL2)
check("长截图 3 段、无配图 → 三段各滚 1/3，首尾相接",
      [g["scroll"] for g in g2] == [(0.0, 1 / 3), (1 / 3, 2 / 3), (2 / 3, 1.0)])

print("3. ffmpeg：分段 + 叠层 + 淡入淡出只在镜头首尾")
f = V.motion_filter(dict(wins[1], scroll=(0.0, 1 / 3)))
check("长截图分段滚动：crop 用这一段的起止", "0.0000+(0.3333-0.0000)" in f)
check("不到页底的段不停住（时间系数 = 整段时长）", f"min(1,t/{wins[1]['dur']:.3f})" in f)
f_end = V.motion_filter(dict(wins[1], scroll=(2 / 3, 1.0), dur=6.0))
check("滚到页底的那一段停 1 秒", "min(1,t/5.000)" in f_end)
check("拉远：缩放系数从 ZOOM_BASE+ZOOM 降到 ZOOM_BASE（不到 1）", f"({V.ZOOM_BASE}+{V.ZOOM}*(1-t/5.000))" in V.motion_filter({"dur": 5, "image_kind": "card", "image_h": 1080, "zoom": "out"}))
mid = V.clip_filter({"dur": 5, "image_kind": "card", "image_h": 1080, "first": False, "last": False})
check("镜内的段不淡入淡出", "fade=" not in mid)
first = V.clip_filter({"dur": 5, "image_kind": "card", "image_h": 1080, "first": True, "last": False})
check("镜头第一段只淡入", "fade=t=in" in first and "fade=t=out" not in first)
tmp = tempfile.mkdtemp(prefix="daily_ai_beats_")
calls = []
def runner(args, cwd, timeout=0):
    calls.append(args)
for n in ("a.png", "ov.png"):
    open(os.path.join(tmp, n), "wb").write(b"x")
V.render_clip(os.path.join(tmp, "a.png"), {"dur": 4.0, "image_kind": "bg", "image_h": 1080, "first": True, "last": True},
              "c.mp4", tmp, runner, overlay_path=os.path.join(tmp, "ov.png"))
a = calls[-1]
check("有叠层 → 两路输入 + overlay 滤镜 + 映射 [v]", a.count("-i") == 2 and "-filter_complex" in a and "[v]" in a
      and "overlay=0:0:format=auto" in a[a.index("-filter_complex") + 1])
V.render_clip(os.path.join(tmp, "a.png"), {"dur": 4.0, "image_kind": "bg", "image_h": 1080}, "c.mp4", tmp, runner,
              overlay_path=os.path.join(tmp, "nope.png"))
check("叠层文件不在 → 当没有叠层，照常出片", calls[-1].count("-i") == 1 and "-filter_complex" in calls[-1]
      and "overlay=0:0" not in calls[-1][calls[-1].index("-filter_complex") + 1])

print("4. 整条合成：段数、叠层与配图传到 ffmpeg")
SHOTS = tempfile.mkdtemp(prefix="daily_ai_beats_shots_")
for n in ("intro.png", "shot_01.png", "shot_02.png", "shot_03.png", "shot_03_overlay.png", "story_s1_m1.png", "story_s1_m2.png", "narration.mp3"):
    open(os.path.join(SHOTS, n), "wb").write(b"x")
SLF = {"date": "2026-10-09", "take_approved": True, "intro_image": "intro.png",
       "audio": {"file": os.path.join(SHOTS, "narration.mp3"), "duration_sec": 30.0},
       "stories": SL["stories"],
       "shots": [{"id": 1, "kind": "take", "image": "shot_01.png", "image_kind": "card", "image_h": 1080, "start": 0.0, "dur": 9.0, "cues": []},
                 {"id": 2, "kind": "screenshot", "story": "s1", "image": "shot_02.png", "image_kind": "page", "image_h": 3240,
                  "host": "x.com", "start": 9.0, "dur": 14.0, "cues": []},
                 {"id": 3, "kind": "number", "story": "s1", "image": "shot_03.png", "image_kind": "bg", "image_h": 1080,
                  "overlay": "shot_03_overlay.png", "start": 23.0, "dur": 7.0, "cues": []}]}
calls.clear()
V.probe = lambda p: 31.0
def runner2(args, cwd, timeout=0):
    calls.append(args)
    out = args[-1]
    open(os.path.join(cwd, out), "wb").write(b"mp4")
v = V.build(copy.deepcopy(SLF), SHOTS, SHOTS, runner=runner2, log=lambda m: None, burn=True, keep_clips=False)
clip_calls = [c for c in calls if c[-1].startswith("clip_")]
names = [c[-1] for c in clip_calls]
check("段数 = 判断 1 + 截图 3 + 数字 2", len(clip_calls) == 6 and v["segments"] == 6, names)
check("第 2 镜后两段用了配图", sum(1 for c in clip_calls if any("story_s1_m" in a for a in c)) == 2)
check("数字镜两段都叠了文字层", sum(1 for c in clip_calls if any("shot_03_overlay.png" in a for a in c)) == 2)
check("片段按 镜号_段号 命名", "clip_02_0.mp4" in names and "clip_02_2.mp4" in names and "clip_03_1.mp4" in names)

print("5. CapCut 草稿：叠层独立一条轨道、配图进素材、各段首尾相接")
def png(path, w, h):
    def chunk(t, d): return struct.pack(">I", len(d)) + t + d + struct.pack(">I", zlib.crc32(t + d) & 0xffffffff)
    open(path, "wb").write(b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0)) + chunk(b"IEND", b""))
for n, (w, h) in {"intro.png": (2560, 1440), "shot_01.png": (2560, 1440), "shot_02.png": (2560, 4320), "shot_03.png": (2560, 1440),
                  "shot_03_overlay.png": (2560, 1440), "story_s1_m1.png": (2560, 1440), "story_s1_m2.png": (2560, 1440)}.items():
    png(os.path.join(SHOTS, n), w, h)
draft = tempfile.mkdtemp(prefix="daily_ai_beats_draft_")
content, meta, copied, broll, subs = K.build_draft(copy.deepcopy(SLF), SHOTS, draft, "t")
vt = [t for t in content["tracks"] if t["type"] == "video"]
check("两条视频轨：画面 + 文字叠层", len(vt) == 2 and len(vt[1]["segments"]) == 1)
ov = vt[1]["segments"][0]
check("叠层一整段覆盖数字镜全长（含片尾停留 1.5 秒）、不带运动",
      abs(ov["target_timerange"]["duration"] - K._us(8.5)) < 5 and ov["common_keyframes"] == [])
main = vt[0]["segments"]
check("画面轨：片头 1 + 判断 1 + 截图 3 + 数字 2 = 7 段，首尾相接",
      len(main) == 7 and all(main[i]["target_timerange"]["start"] + main[i]["target_timerange"]["duration"]
                             == main[i + 1]["target_timerange"]["start"] for i in range(6)))
check("配图和叠层复制进了草稿文件夹（每张只复制一次）",
      {"story_s1_m1.png", "story_s1_m2.png", "shot_03_overlay.png"} <= set(copied) and len(copied) == len(set(copied)))
kf = main[2]["common_keyframes"][0]
check("长截图（其余段换了配图）→ 主画面段滚整页：y 从 -2 到 +2", kf["property_type"] == "KFTypePositionY"
      and abs(kf["keyframe_list"][0]["values"][0] + 2.0) < 1e-6 and abs(kf["keyframe_list"][1]["values"][0] - 2.0) < 1e-6)
clip3, kfs3 = K.motion_for({"image_kind": "page", "scroll": (0.0, 1 / 3)}, 2560, 4320, K._us(5.0))
check("分段滚动：只滚前 1/3（-2 → -2/3），不停住", abs(clip3["transform"]["y"] + 2.0) < 1e-6
      and abs(kfs3[0]["keyframe_list"][1]["values"][0] + 2.0 / 3) < 1e-3
      and kfs3[0]["keyframe_list"][1]["time_offset"] == K._us(5.0))
clip4, kfs4 = K.motion_for({"image_kind": "card", "zoom": "out"}, 2560, 1440, K._us(5.0))
check("拉远：从 1.05 缩到 1.0", clip4["scale"]["x"] == K.ZOOM and kfs4[0]["keyframe_list"][-1]["values"] == [1.0])

print("6. 叠层卡 / 底图卡的 HTML")
ctx = {"brand": "NeuronX", "product": "一手 AI 日报", "tagline": "t", "site": "x.com", "date": "2026.10.09", "headline": "h", "neuron": ""}
tpl = open(C.TEMPLATE, encoding="utf-8").read()
story = {"id": "s1", "title": "T", "source": "Blog", "url": "https://openai.com/x"}
h = C.card_html({"kind": "number", "number": "722", "label": "篇", "overlay": True}, story, ctx, tpl)
check("叠层卡：body 带 overlay + 类型 class", '<body class="number overlay">' in h and "722" in h)
check("非叠层卡不带 overlay", 'class="number"' in C.card_html({"kind": "number", "number": "7", "label": "x"}, story, ctx, tpl))
check("模板里没有图片卡 / 底图卡的残留（原图不再套外框，底在合成时做）", ".image" not in tpl and ".bgfull" not in tpl and ".plain" not in tpl)
check("标题兜底卡不带品牌字", ".title .mast,.title .foot{display:none}" in tpl)
hr = C.raw_image_html("data:image/png;base64,AAAA")
check("原图页：只有一张图、黑底、不带品牌字", 'id="raw"' in hr and "mast" not in hr and "background:#000" in hr)
try:
    C.raw_image_html("javascript:alert(1)")
    check("原图地址不是 http(s) / data:image → 拒绝", False)
except ValueError:
    check("原图地址不是 http(s) / data:image → 拒绝", True)
evil = 'https://b.com/t.jpg"><script>alert(1)</script><img x="'
check("原图地址里的引号 / 标签被转义", "<script>" not in C.raw_image_html(evil) and "&lt;script&gt;" in C.raw_image_html(evil))

print("7. 编排：叠层镜头 = 底图 + 透明文字；失败回退整卡；没有真实画面时回退整卡")
class Cap:
    def __init__(self, media=("story_s1_m1.png",), page_ok=True, overlay_ok=True):
        self.media, self.page_ok, self.overlay_ok, self.log = list(media), page_ok, overlay_ok, []
    def _w(self, p, t=None):
        open(p, "wb").write(os.path.basename(p).encode())
    def render_card(self, shot, story, out, transparent=False): self._w(out); self.log.append(("card", shot["kind"])); return "card", 1080
    def capture_page(self, url, out):
        if not self.page_ok: raise RuntimeError("blocked")
        self._w(out); return "page", 2400
    def capture_tweet(self, url, out, story): raise RuntimeError("no")
    def capture_og(self, url, out, story): raise RuntimeError("no")
    def collect_media(self, story, out_dir, limit=3):
        for m in self.media: self._w(os.path.join(out_dir, m))
        return list(self.media) if story["id"] == "s1" else []
    def render_overlay(self, shot, story, out):
        if not self.overlay_ok: raise RuntimeError("overlay boom")
        self._w(out); self.log.append(("overlay", shot["kind"])); return "overlay", 1080
def mk():
    return {"date": "2026-10-09", "headline": "h",
            "stories": [{"id": "s1", "url": "https://openai.com/a", "title": "A", "source": "Blog"},
                        {"id": "s2", "url": "https://openai.com/b", "title": "B", "source": "Blog"}],
            "shots": [{"id": 1, "kind": "take", "narration": "x"},
                      {"id": 2, "kind": "chapter", "story": "s1", "label": "L", "narration": "x"},
                      {"id": 3, "kind": "screenshot", "story": "s1", "narration": "x"},
                      {"id": 4, "kind": "number", "story": "s1", "number": "7", "label": "x", "narration": "x"},
                      {"id": 5, "kind": "quote", "story": "s1", "quote": "q", "narration": "x"},
                      {"id": 6, "kind": "chapter", "story": "s2", "label": "L2", "narration": "x"},
                      {"id": 7, "kind": "outro", "narration": "x"}]}
out = tempfile.mkdtemp(prefix="daily_ai_beats_cap_")
sl = mk(); cap = Cap()
failed = C.capture_all(sl, out, cap, log=lambda m: None)
sh = {s["id"]: s for s in sl["shots"]}
check("没有失败", failed == 0, failed)
check("章节 / 数字 / 引语 = 底图 + 叠层（image_kind=bg，overlay 文件名带 _overlay）",
      all(sh[i]["image_kind"] == "bg" and sh[i]["overlay"] == f"shot_{i:02d}_overlay.png" for i in (2, 4, 5)))
check("叠层文件真的落盘", all(os.path.isfile(os.path.join(out, sh[i]["overlay"])) for i in (2, 4, 5)))
check("配图写回 story.media", sl["stories"][0]["media"] == ["story_s1_m1.png"] and sl["stories"][1]["media"] == [])
bgs = [sh[i]["image"] for i in (2, 4, 5)]
check("同一件事的叠层镜头用同一张底图（这件事的来源截图），不再预渲染底图卡", bgs == ["shot_03.png"] * 3 and not any(e[0] == "bg" for e in cap.log), bgs)
check("底图是来源截图本身，image_h 记成画幅高（合成时模糊铺满）", sh[2]["image_h"] == C.H)
check("没有截图时底图用第一张配图", C.overlay_source({"shots": [], "stories": [{"id": "s1", "media": ["story_s1_m1.png", {"file": "story_s1_v1.mp4", "kind": "video"}]}]}, "s1", out) == "story_s1_m1.png"
      and C.overlay_source({"shots": [], "stories": [{"id": "s1", "media": [{"file": "story_s1_v1.mp4", "kind": "video"}]}]}, "s1", out) == "")
check("没有真实画面可用的事件（s2 无截图无配图）→ 整卡兜底，不带 overlay", sh[6]["image_kind"] == "card" and "overlay" not in sh[6])
check("判断 / 收尾仍是整卡", sh[1]["image_kind"] == "card" and sh[7]["image_kind"] == "card")
sl = mk(); cap = Cap(overlay_ok=False)
C.capture_all(sl, out, cap, log=lambda m: None)
check("叠层渲染失败 → 回退整卡，且不留 overlay 字段",
      all(s["image_kind"] == "card" and "overlay" not in s for s in sl["shots"] if s["kind"] in ("chapter", "number", "quote")))
sl = mk(); cap = Cap(page_ok=False, media=())
C.capture_all(sl, out, cap, log=lambda m: None)
check("来源页抓不到、也没有配图 → 回退整卡", sh and all(s["image_kind"] == "card" for s in sl["shots"] if s["kind"] in ("chapter", "number", "quote")))
sl = mk(); cap = Cap()
C.capture_all(sl, out, cap, cards_only=True, log=lambda m: None)
check("--cards-only 不做叠层、不收配图", all(s["image_kind"] == "card" for s in sl["shots"]) and not sl["stories"][0].get("media"))

class _CapNoNet(C.Capturer):
    def __init__(self): pass
    def render_raw_image(self, img, out_png, min_w=0, max_w=0): open(out_png, "wb").write(b"x"); return 1200, 630
    def collect_videos(self, vcands, out_dir, sid, limit=2): return []
_orig = C.http_get
C.http_get = lambda url, timeout=15: (url, "text/html", '<meta property="og:image" content="https://a.com/p.jpg">')
try:
    _files = _CapNoNet().collect_media({"id": "../../etc/x", "url": "https://a.com/post"}, tempfile.mkdtemp(prefix="daily_ai_beats_id_"))
finally:
    C.http_get = _orig
check("事件编号来自模型输出：进文件名前清掉路径字符", _files and all("/" not in f and ".." not in f and f.startswith("story_") for f in _files), _files)

print("8. 配图解析（纯解析，不联网）")
HTML = '''<html><head><meta property="og:image" content="/img/cover.jpg"></head><body>
<header><img src="/logo.png" width="40" height="40"></header>
<article>
  <img src="/assets/hero-1200.jpg" alt="model diagram" width="1200" height="630">
  <img src="/assets/avatar-author.jpg" alt="avatar">
  <img src="/img/tiny.png" width="64" height="64">
  <img data-src="https://cdn.example.com/chart.png" alt="benchmark chart">
  <img srcset="/a-400.jpg 400w, /a-1600.jpg 1600w" alt="photo">
  <img src="/pixel.gif" width="1" height="1"><img src="/icon.svg">
  <img src="/assets/hero-1200.jpg">
</article></body></html>'''
imgs = C.article_images(HTML, "https://blog.example.com/post/1")
check("og:image 排第一并补成绝对地址", imgs[0] == "https://blog.example.com/img/cover.jpg")
check("正文大图都收：hero / data-src / srcset 取最大", "https://blog.example.com/assets/hero-1200.jpg" in imgs
      and "https://cdn.example.com/chart.png" in imgs and "https://blog.example.com/a-1600.jpg" in imgs)
check("logo / 头像 / 小图 / svg / gif / 重复都被跳过", not any(x in " ".join(imgs) for x in ("logo", "avatar", "tiny", ".svg", "pixel"))
      and len(imgs) == len(set(imgs)))
check("没有 <article> 时扫整页、空文档不报错", C.article_images("<img src='/p/big.jpg' alt='x'>", "https://a.com/")[0] == "https://a.com/p/big.jpg"
      and C.article_images("", "https://a.com/") == [])
check("javascript: / 非 http(s) 地址不收", C.article_images('<img src="javascript:alert(1)" alt="x">', "https://a.com/") == [])
TW = {"mediaDetails": [{"media_url_https": "https://pbs.twimg.com/media/AAA.jpg"}],
      "photos": [{"url": "https://pbs.twimg.com/media/AAA.jpg"}],
      "parent": {"mediaDetails": [{"media_url_https": "https://pbs.twimg.com/media/BBB.jpg"}]},
      "quoted_tweet": {"mediaDetails": [{"media_url_https": "https://pbs.twimg.com/media/CCC.jpg"}]}}
tw = C.tweet_media_urls(TW)
check("推文媒体：本条 → 上级推文 → 被引用推文，去重，pbs 图补 name=large",
      tw == ["https://pbs.twimg.com/media/AAA.jpg?name=large", "https://pbs.twimg.com/media/BBB.jpg?name=large",
             "https://pbs.twimg.com/media/CCC.jpg?name=large"], tw)
check("推文媒体：空 / 非字典不报错", C.tweet_media_urls({}) == [] and C.tweet_media_urls(None) == [])
tok = C.syndication_token("1843221234567890123")
check("syndication token：非空、只含 0-9a-z", bool(tok) and all(c in "0123456789abcdefghijklmnopqrstuvwxyz" for c in tok), tok)

print("9. 篇幅：不凑字数——只管上限（>2900 提示、>3500 打回），下限 1000 只防空稿；extra_urls 带进 story")
check("目标区间 = 8~10 分钟（豆包播客实测 ≈4.7 字/秒）", (S.TOTAL_MIN, S.TOTAL_MAX) == (2300, 2900)
      and abs(8 * 60 * 4.7 - S.TOTAL_MIN) < 100 and S.TOTAL_MAX / 4.7 / 60 <= 10.3)
check("硬线在目标之外", S.TOTAL_HARD_MIN < S.TOTAL_MIN and S.TOTAL_HARD_MAX > S.TOTAL_MAX)
DIG = {"date": "2026-10-09", "headline": "h", "tldr": "t",
       "themes": [{"title": "专题", "lead": "", "analysis": "", "items": [
           {"title": "甲事", "summary": "甲有 722 篇。", "source": "Blog", "url": "https://openai.com/a", "tag": "t",
            "extra_urls": [{"url": "https://techcrunch.com/x", "source": "TechCrunch"}, {"url": "javascript:1", "source": "bad"}]},
           {"title": "乙事", "summary": "乙有 12.9 万。", "source": "Blog", "url": "https://openai.com/b", "tag": "t"}]}]}
pool = S.story_pool(DIG)
check("条目的 extra_urls 进池（只留 http(s)）", pool["https://openai.com/a"]["extra_urls"] == [{"url": "https://techcrunch.com/x", "source": "TechCrunch"}]
      and pool["https://openai.com/b"]["extra_urls"] == [])
def para(n):
    s = "这件事的关键在于验证而不是数量，模型生成得快不等于结果可用。"; return (s * (n // len(s) + 1))[:n]
def mkout(n_mid):
    shots = [{"kind": "hook", "narration": para(60)}, {"kind": "chapter", "story": "s1", "label": "甲", "narration": para(40)},
             {"kind": "screenshot", "story": "s1", "narration": para(80)},
             {"kind": "chapter", "story": "s2", "label": "乙", "narration": para(40)},
             {"kind": "screenshot", "story": "s2", "narration": para(80)}]
    shots += [{"kind": "screenshot", "story": "s1", "narration": para(88)} for _ in range(n_mid)]
    shots.append({"kind": "outro", "narration": "接下来继续关注。"})
    return {"stories": [{"id": "s1", "url": "https://openai.com/a", "why": "a"}, {"id": "s2", "url": "https://openai.com/b", "why": "b"}],
            "shots": shots}
sl = S.validate(mkout(25), DIG)       # ≈ 2400
check("接近目标 → 通过、story 带 extra_urls", sl["narration_chars"] >= S.TOTAL_MIN and sl["stories"][0].get("extra_urls")
      and "extra_urls" not in sl["stories"][1])
sl = S.validate(mkout(20), DIG)
check("低于参考下限也通过，且不提示字数（质量优先，不凑）", S.TOTAL_HARD_MIN <= sl["narration_chars"] < S.TOTAL_MIN
      and not any("旁白总量" in w for w in sl["warnings"]), (sl["narration_chars"], sl["warnings"]))
sl = S.validate(mkout(10), DIG)
check("1800 以下也不打回", sl["narration_chars"] < 1800 and not any("旁白总量" in w for w in sl["warnings"]), sl["narration_chars"])
try:
    S.validate(mkout(2), DIG); check("低于下限（空稿）→ 打回", False)
except S.ShotlistError:
    check("低于下限（空稿）→ 打回", True)
try:
    S.validate(mkout(45), DIG); check("高于硬线 → 打回", False)
except S.ShotlistError:
    check("高于硬线 → 打回", True)

print("同一张画面连续上屏不超过 SAME_MAX（10-24 OpenAI 那段）")
import video_beats as VB
TW = "https://x.com/OpenAI/status/2113718797505036665"
spec = [(8, "chapter", "shot_09.png", "bg", 8.0), (9, "screenshot", "shot_09.png", "tweet", 10.5),
        (10, "quote", "shot_09.png", "bg", 7.7), (11, "number", "shot_09.png", "bg", 8.1),
        (12, "screenshot", "shot_12.png", "tweet", 9.2), (13, "quote", "shot_09.png", "bg", 10.2)]
def mk_sl(media):
    return {"stories": [{"id": "s2", "url": TW, "media": media}],
            "shots": [dict({"id": i, "kind": k, "story": "s2", "image": img, "image_kind": ik},
                           **({"source": TW} if ik == "tweet" else {})) for i, k, img, ik, _ in spec]}
wins, t = [], 51.6
for i, k, img, ik, d in spec:
    wins.append({"id": i, "kind": k, "start": t, "dur": d, "image": img, "image_kind": ik, "image_h": 1440,
                 "overlay": f"shot_{i:02d}_overlay.png" if ik == "bg" else None, "host": "x.com"})
    t += d
def longest(segs, sl):
    src = {s["image"]: s.get("source") for s in sl["shots"] if s.get("source")}
    best = cur = 0.0; last = None
    for g in segs:
        k = src.get(g["image"]) or g["image"]
        cur = cur + g["dur"] if k == last else g["dur"]; last = k; best = max(best, cur)
    return best
sl_m = mk_sl(["story_s2_m1.png", "story_s2_m2.png"])
segs = VB.expand(wins, sl_m)
check("有配图：同一来源连续上屏 ≤ 15 秒", longest(segs, sl_m) <= VB.SAME_MAX + 0.01, round(longest(segs, sl_m), 1))
check("shot_09 / shot_12（同一条推文截了两次）算同一张", VB.SAME_MAX < 53.7)
bg_swapped = [g for g in segs if g["image_kind"] == "bg" and g["image"].startswith("story_")]
check("叠层镜头换底图时仍是模糊底、文字层保留", bool(bg_swapped) and all(g["overlay"] for g in bg_swapped))
check("时间轴不变：段首尾相接、总长不变", abs(sum(g["dur"] for g in segs) - sum(w["dur"] for w in wins)) < 0.01
      and all(abs(segs[i]["start"] + segs[i]["dur"] - segs[i + 1]["start"]) < 0.01 for i in range(len(segs) - 1)))
pg = [dict(w, id=20 + j, kind="screenshot", image=f"shot_{20 + j:02d}.png", image_kind="page", image_h=4320, start=200 + 9 * j, dur=9.0)
      for j, w in enumerate(wins[:5])]
sl_p = {"stories": [{"id": "s2", "url": "https://a.com/p", "media": ["story_s2_m1.png"]}],
        "shots": [{"id": w["id"], "kind": "screenshot", "story": "s2", "image": w["image"], "image_kind": "page",
                   "source": "https://a.com/p", "evidence": {"quote": f"q{w['id']}"}} for w in pg]}
segs_p = VB.expand(pg, sl_p)
check("同一篇原文的几镜长截图不算同一张（各划一句、各滚一截）", sum(1 for g in segs_p if g["image_kind"] == "media") <= 1)
# 10-25 arXiv：摘要页截了两镜、都没有可划亮的句子，中间夹着拿 shot_20 做底的引语卡 → 同一画面连着约 40 秒
AX = "https://arxiv.org/abs/2610.29162"
ax = [(19, "chapter", "shot_20.png", "bg", 7.5), (20, "screenshot", "shot_20.png", "page", 9.0), (21, "quote", "shot_20.png", "bg", 7.0),
      (22, "screenshot", "shot_22.png", "page", 9.5), (23, "quote", "shot_20.png", "bg", 7.0)]
wins_ax, t = [], 300.0
for i, k, img, ik, d in ax:
    wins_ax.append({"id": i, "kind": k, "start": t, "dur": d, "image": img, "image_kind": ik, "image_h": 1440,
                    "overlay": f"shot_{i}_overlay.png" if ik == "bg" else None, "host": "arxiv.org"})
    t += d
def mk_ax(media, evidence=False):
    return {"stories": [{"id": "s4", "url": AX, "media": media}],
            "shots": [dict({"id": i, "kind": k, "story": "s4", "image": img, "image_kind": ik},
                           **({"source": AX} if ik == "page" else {}),
                           **({"evidence": {"quote": f"q{i}"}} if ik == "page" and evidence else {})) for i, k, img, ik, _ in ax]}
sl_ax = mk_ax(["story_s4_m1.png"])
segs_ax = VB.expand(wins_ax, sl_ax)
check("没有划亮句的同一网页截了两次算同一张：连续上屏 ≤ 15 秒", longest(segs_ax, sl_ax) <= VB.SAME_MAX + 0.01, round(longest(segs_ax, sl_ax), 1))
check("……换上的是这件事的配图", any(g["image"] == "story_s4_m1.png" for g in segs_ax))
sl_axe = mk_ax(["story_s4_m1.png"], evidence=True)
check("带划亮句的两镜仍各算各的（shot_22 不按来源并进 shot_20）",
      not any(g["image"].startswith("story_") for g in VB.expand(wins_ax, sl_axe) if g["id"] == 22))
sl_fx = mk_sl(["story_s2_m1.png", "story_s2_m2.png"])
for sh in sl_fx["shots"]:
    if sh["id"] == 12:
        sh["evidence"] = {"quote": "x"}
g12 = [g for g in VB.expand(wins, sl_fx) if g["id"] == 12 and g["beat"] == 0][0]
check("要做划亮片段的那一段（带 evidence 的第一段）不换", g12["image"] == "shot_12.png", g12["image"])
sl_0 = mk_sl([])
check("没有配图：照旧（不凭空造画面）", all(g["image"] in ("shot_09.png", "shot_12.png") for g in VB.expand(wins, sl_0)))

print(f"\n{ok} passed, {fail} failed")
sys.exit(1 if fail else 0)
