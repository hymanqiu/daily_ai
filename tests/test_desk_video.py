# -*- coding: utf-8 -*-
"""编辑台「视频」视图：状态读取、从 Actions 产物下载、补做触发、文件路径白名单。
全部离线：gh 用假执行器，线上分镜表用假 _blob。不联网、不需要密钥。
"""

import os, sys, io, json, copy, tempfile, subprocess
_HERE = os.path.dirname(os.path.abspath(__file__))
_ROOT = os.path.dirname(_HERE)
sys.path.insert(0, os.path.join(_ROOT, "scripts"))
os.chdir(_ROOT)

TMP = tempfile.mkdtemp(prefix="daily_ai_deskvideo_")
os.environ["DESK_REPO"] = TMP              # output/video 落在临时目录，不碰仓库
os.environ["DESK_DIR"] = os.path.join(TMP, ".desk")
import desk_issues as DI

ok = fail = 0
def check(name, cond, extra=""):
    global ok, fail
    if cond: ok += 1; print(f"  ✓ {name}")
    else:    fail += 1; print(f"  ✗ {name}  {extra}")

D = "2026-10-07"
VJSON = {"date": D, "take_approved": True, "narration_chars": 1476, "shots": [{"id": i} for i in range(18)],
         "video": {"file": f"output/video/{D}/{D}.mp4", "duration_sec": 387.1, "size_mb": 39.1, "rendered_at": "2026-10-08T15:00:00+00:00",
                   "youtube": {"url": "https://youtu.be/abc", "privacy": "unlisted"}}}
blobs = {}
DI._blob = lambda path: (("x", json.dumps(blobs[path], ensure_ascii=False)) if path in blobs else (None, None))
DI.repo_slug = lambda: "o/r"

print("1. 状态：没有分镜表 / 有分镜表 / 本机有成片")
st = DI.video_state(D)
check("没出过视频：exists=false、local=false、带 Actions 链接", not st["exists"] and not st["local"] and st["actions_url"].endswith("/actions/workflows/news-video.yml"))
blobs[f"data/video_{D}.json"] = VJSON
st = DI.video_state(D)
check("读到线上分镜表：时长 / 大小 / 镜数 / YouTube / 已批准", st["exists"] and st["rendered"] and st["duration_sec"] == 387.1 and st["shots"] == 18
      and st["youtube"] == "https://youtu.be/abc" and st["privacy"] == "unlisted" and st["take_approved"])
os.makedirs(DI.video_dir(D), exist_ok=True)
open(os.path.join(DI.video_dir(D), f"{D}.mp4"), "wb").write(b"\0" * 2048)
st = DI.video_state(D)
check("本机有成片 → local=true、路径在 output/video/<date>/", st["local"] and st["local_path"].endswith(f"output/video/{D}/{D}.mp4") and not st["local_srt"])
check("只认 mp4 / srt 且文件要在", DI.video_file_path(D, "mp4").endswith(f"{D}.mp4"))
for bad in (("2026-10-07", "exe"), ("2026-10-07", "srt"), ("../x", "mp4")):
    try:
        DI.video_file_path(*bad); check(f"拒绝 {bad}", False)
    except DI.DeskError:
        check(f"拒绝 {bad}", True)
os.remove(os.path.join(DI.video_dir(D), f"{D}.mp4"))

print("2. 下载：列运行 → 逐个试 gh run download → 找到就停")
calls = []
class R:
    def __init__(self, code=0, out=b"", err=b""): self.returncode, self.stdout, self.stderr = code, out, err
def make_runner(have_in_run):
    def runner(cmd, **kw):
        calls.append(cmd)
        if cmd[1:3] == ["run", "list"]:
            return R(0, json.dumps([{"databaseId": 303, "conclusion": "success"}, {"databaseId": 202, "conclusion": "success"}, {"databaseId": 101}]).encode())
        if cmd[1:3] == ["run", "download"]:
            rid, dest = cmd[3], cmd[cmd.index("-D") + 1]
            if rid != have_in_run:
                return R(1, b"", b"no artifact matches")
            d = os.path.join(dest, D); os.makedirs(d, exist_ok=True)
            open(os.path.join(d, f"{D}.mp4"), "wb").write(b"\0" * 10); open(os.path.join(d, f"{D}.srt"), "w").write("1\n")
            return R(0)
        return R(1, b"", b"unexpected")
    return runner
p = DI.download_video(D, runner=make_runner("202"))
check("跳过没有这期产物的 303，在 202 找到", p.endswith(f"{D}.mp4") and os.path.isfile(p)
      and [c[3] for c in calls if c[1:3] == ["run", "download"]] == ["303", "202"])
check("列运行只看这个工作流与 main、带 -R", any("--workflow" in c and DI.VIDEO_WORKFLOW in c and "--branch" in c and "main" in c and "-R" in c and "o/r" in c for c in calls))
check("产物名 news-video-<date>", any(f"news-video-{D}" in c for c in calls if c[1:3] == ["run", "download"]))
check("状态随之变为本机已有，含字幕", DI.video_state(D)["local"] and DI.video_state(D)["local_srt"])
calls.clear()
try:
    DI.download_video(D, runner=make_runner("none")); check("都没有 → 人话报错", False)
except DI.DeskError as e:
    check("都没有 → 人话报错（说明只留 1 天、怎么补）", "1 天" in str(e) and "3 次" in str(e) and "重跑" in str(e), str(e))
decoy = os.path.join(DI.repo(), "output", "video", f"{D}_试听", f"{D}.mp4")
os.makedirs(os.path.dirname(decoy), exist_ok=True); open(decoy, "wb").write(b"decoy")
for f in (f"{D}.mp4", f"{D}.srt"):
    fp = os.path.join(DI.video_dir(D), f)
    if os.path.exists(fp): os.remove(fp)
def srt_only(cmd, **kw):
    if cmd[1:3] == ["run", "list"]:
        return R(0, json.dumps([{"databaseId": 1}]).encode())
    d = os.path.join(cmd[cmd.index("-D") + 1], D); os.makedirs(d, exist_ok=True)
    open(os.path.join(d, f"{D}.srt"), "w").write("1\n")       # 10-19 之前的日播产物：只有字幕
    return R(0)
try:
    DI.download_video(D, runner=srt_only); check("产物里没有 mp4 → 报错，不拿本机别的目录里同名文件充数", False)
except DI.DeskError:
    check("产物里没有 mp4 → 报错，不拿本机别的目录里同名文件充数", open(decoy, "rb").read() == b"decoy"
          and not os.path.exists(os.path.join(DI.video_dir(D), f"{D}.mp4")))
check("临时下载目录用完就删", not [x for x in os.listdir(os.path.join(DI.repo(), "output", "video")) if x.startswith(".dl_")])
import shutil as _shd; _shd.rmtree(os.path.dirname(decoy))
def flat_runner(cmd, **kw):
    if cmd[1:3] == ["run", "list"]:
        return R(0, json.dumps([{"databaseId": 1}]).encode())
    dest = cmd[cmd.index("-D") + 1]
    open(os.path.join(dest, f"{D}.mp4"), "wb").write(b"\0")     # 产物被打平了：直接落在下载目录
    return R(0)
for f in (f"{D}.mp4", f"{D}.srt"):
    fp = os.path.join(DI.video_dir(D), f)
    if os.path.exists(fp): os.remove(fp)
p = DI.download_video(D, runner=flat_runner)
check("产物层级不同时也能归位到 output/video/<date>/", p == os.path.join(DI.video_dir(D), f"{D}.mp4") and os.path.isfile(p))
try:
    DI.download_video(D, runner=lambda c, **k: R(1, b"", b"HTTP 401")); check("gh 列不出 → 报错", False)
except DI.DeskError as e:
    check("gh 列不出 → 报错", "HTTP 401" in str(e))
def missing(cmd, **kw): raise FileNotFoundError
try:
    DI.download_video(D, runner=missing); check("没装 gh → 人话", False)
except DI.DeskError as e:
    check("没装 gh → 人话", "gh" in str(e))

print("3. 补做：触发 news-video.yml，参数经列表传、带日期")
calls.clear()
okk, msg = DI.trigger_video(D, runner=lambda c, **k: (calls.append(c), R())[1])
c = calls[0]
check("gh workflow run news-video.yml --ref main -f date=…", okk and c[:6] == ["gh", "workflow", "run", DI.VIDEO_WORKFLOW, "--ref", "main"] and f"date={D}" in c and "-F" not in c)
check("失败时返回原因", DI.trigger_video(D, runner=lambda c, **k: R(1, b"", b"HTTP 403")) == (False, "触发失败：HTTP 403"))

print("4. 页面与后台接线")
page = io.open("scripts/desk_page.py", encoding="utf-8").read()
check("有「视频」视图按钮与面板、setView 接上", 'id="view_video"' in page and 'id="vidv"' in page and "$('vidv').hidden = v !== 'video'" in page)
check("载入期次时拿到 video 状态并渲染", "VIDEO = j.video || null" in page and "function renderVideo" in page)
check("下载素材包 / 装进软件 / 补做 / 打开文件夹都有", all(f"data-vact=\"{a}\"" in page for a in ("pack", "install", "make", "reveal")) and all(r in page for r in ("/api/video/pack", "/api/video/install", "/api/video/make")) and 'data-app="capcut"' in page and 'data-app="jianying"' in page)
check("补做要确认框，说明不上传 YouTube", "confirm(`给 ${DATE} 这一期（重新）出素材包？" in page and "不会上传 YouTube" in page)
admin = io.open("scripts/admin.py", encoding="utf-8").read()
check("成片那块有「在访达里显示」：本机有 mp4 时 open -R 选中文件", 'data-vact="reveal-mp4"' in page and "kind: 'mp4'" in page
      and '["open", "-R", target]' in admin and 'payload.get("kind") == "mp4"' in admin)
check("后台路由齐全且 make 要 confirm", all(r in admin for r in ('"/api/video"', '"/api/video/file"', '"/api/video/download"', '"/api/video/pack"', '"/api/video/install"', '"/api/video/make"', '"/api/video/reveal"'))
      and 'payload.get("confirm") != date' in admin.split('"/api/video/make"')[1][:400])
check("/api/issue 带 video 状态和分镜板", '"video": dict(desk_issues.video_state(date)' in admin and "board=desk_issues.video_board(date" in admin)

print("5. 分镜稿：线上分镜 + 本机改动 → 合并、校验、推送文件")
import build_shotlist as BS
DIG = json.load(io.open("data/digest_2026-10-07.json", encoding="utf-8"))
DIG["my_take"] = {"zh": "我更关心验证。", "en": "x", "approved": True}
pool = list(BS.story_pool(DIG)); U1, U2 = pool[0], pool[1]
def para(n):
    s = "这件事的关键在于验证而不是数量，模型生成得快不等于结果可用。"; return (s * (n // len(s) + 1))[:n]
model_out = {"stories": [{"id": "s1", "url": U1, "why": "a"}, {"id": "s2", "url": U2, "why": "b"}],
             "shots": [{"kind": "hook", "narration": "OpenAI 一次公开了 722 篇数学研究稿。"}]
             + [{"kind": "chapter", "story": "s1", "label": "第一件事", "narration": para(100)},
                {"kind": "screenshot", "story": "s1", "narration": para(130)},
                {"kind": "number", "story": "s1", "number": "722", "label": "篇", "narration": para(130)},
                {"kind": "screenshot", "story": "s1", "narration": para(130)},
                {"kind": "chapter", "story": "s2", "label": "第二件事", "narration": para(100)},
                {"kind": "screenshot", "story": "s2", "narration": para(120)},
                {"kind": "screenshot", "story": "s2", "narration": para(120)},
                {"kind": "number", "story": "s2", "number": "12.9", "label": "万", "narration": para(120)},
                {"kind": "screenshot", "story": "s2", "narration": para(120)},
                {"kind": "screenshot", "story": "s1", "narration": para(115)},
                {"kind": "number", "story": "s1", "number": "372", "label": "组", "narration": para(110)},
                {"kind": "screenshot", "story": "s1", "narration": para(110)},
                {"kind": "outro", "narration": "明天见。"}]}
model_out["shots"][-1:-1] = [{"kind": "screenshot", "story": "s1" if i % 2 else "s2", "narration": para(88)} for i in range(18)]
BASE_SL = BS.validate(model_out, DIG)
blobs[f"data/video_{D}.json"] = BASE_SL
DI.clear_video_draft(D)
b = DI.video_board(D, DIG)
check("有线上分镜 → 列出每镜、没改动、不旧", b["exists"] and len(b["shots"]) == len(BASE_SL["shots"]) and b["changes"] == 0 and not b["stale"] and not b["errors"])
check("没分镜板画面时 image 为空", all(not s["image"] for s in b["shots"]))
check("分镜板每镜都带 broll / visual_prompt 字段", all("broll" in s and "visual_prompt" in s for s in b["shots"]))
_vp = dict(BASE_SL)
_vp["shots"] = [dict(x) for x in BASE_SL["shots"]]
_vp["shots"][2].update({"broll": "概念画面", "visual_prompt": "数据中心走廊，冷色灯光，缓慢推镜"})
blobs[f"data/video_{D}.json"] = _vp
_b2 = DI.video_board(D, DIG)
check("线上分镜里的画面提示词原样给到分镜板", _b2["shots"][2]["broll"] == "概念画面" and "数据中心" in _b2["shots"][2]["visual_prompt"])
blobs[f"data/video_{D}.json"] = BASE_SL
_page = open(os.path.join(os.path.dirname(DI.__file__), "desk_page.py"), encoding="utf-8").read()
check("编辑台页面：每镜有复制提示词按钮、顶部有复制全部，且「保留」不显示", _page.count("data-vcopy") >= 3 and "s.broll !== '保留'" in _page)
DI.update_video_draft(D, {"3": "改成这一句旁白。" + para(110), "2": BASE_SL["shots"][1]["narration"]}, [5])
d = DI.load_video_draft(D)
check("与线上相同的旁白不算改动；删镜记下来", list(d["set"]) == ["3"] and d["remove"] == [5])
sl, errors, warns, changes = DI.video_merged(D, DIG)
check("合并后：第 3 镜换文字、第 5 镜没了、编号沿用、改动数 2", sl["shots"][2]["narration"].startswith("改成这一句旁白。")
      and 5 not in [s["id"] for s in sl["shots"]] and sl["shots"][4]["id"] == 6 and changes == 2 and not errors)
b = DI.video_board(D, DIG)
check("分镜板：删掉的也列出并标 removed、改过的标 changed", any(s["id"] == 5 and s["removed"] for s in b["shots"]) and any(s["id"] == 3 and s["changed"] for s in b["shots"]) and b["removed"] == [5])
files = DI.video_files_for_push(D, DIG)
check("推送文件：data/video_<date>.json，内容是校验过的合并稿", list(files) == [f"data/video_{D}.json"] and json.loads(files[f"data/video_{D}.json"])["edited"] is True)
d2 = copy.deepcopy(DIG); d2["headline"] = "改了标题"
check("日报改了 → 分镜标 stale", DI.video_board(D, d2)["stale"])
try:
    DI.update_video_draft(D, {"4": "x" * 500}); check("单镜超长拒绝", False)
except DI.DeskError:
    check("单镜超长拒绝", True)
DI.update_video_draft(D, None, list(range(2, len(BASE_SL["shots"]))))      # 只留开场和收尾：远低于 TOTAL_HARD_MIN
b = DI.video_board(D, DIG)
check("删太多 → errors 非空、推送被拒", b["errors"] and (lambda: (DI.video_files_for_push(D, DIG), False))() if False else b["errors"])
try:
    DI.video_files_for_push(D, DIG); check("不合格的分镜稿不进推送", False)
except DI.DeskError as e:
    check("不合格的分镜稿不进推送", "分镜稿不合格" in str(e))
DI.clear_video_draft(D)
check("丢弃后没有改动", DI.video_board(D, DIG)["changes"] == 0)

print("6. 重新生成（假模型）与分镜板画面（假抓取器）")
fake_llm = lambda prompt, label="": json.dumps(model_out, ensure_ascii=False)
sl = DI.regenerate_video(D, DIG, llm=fake_llm)
d = DI.load_video_draft(D)
check("重新生成存成 full 草稿、改动数 1", d["full"] and DI.video_board(D, DIG)["changes"] == 1 and sl["shots"][0]["kind"] == "hook")
class FakeCap:
    def render_card(self, shot, story, out_png): open(out_png, "wb").write(b"png"); return "card", 1080
    def capture_page(self, url, out_png): open(out_png, "wb").write(b"png"); return "page", 2000
    def capture_tweet(self, url, out_png, story): raise RuntimeError("no")
    def capture_og(self, url, out_png, story): raise RuntimeError("no")
ids = DI.render_board(D, DIG, capturer=FakeCap())
b = DI.video_board(D, DIG)
check("分镜板画面落盘并在板上可见", len(ids) == len(sl["shots"]) and all(s["image"] for s in b["shots"]) and b["board_images"])
check("画面文件只认 shot_NN.png / intro.png", DI.board_image_path(D, "shot_01.png").endswith("shot_01.png"))
try:
    DI.board_image_path(D, "../x.png"); check("画面名穿越被拒", False)
except DI.DeskError:
    check("画面名穿越被拒", True)
DI.clear_video_draft(D)

print("7. 素材包：下载 / 本机检查 / 装进剪辑软件（不覆盖）")
import build_capcut_draft as CD
PD = "2026-10-09"
def pack_runner(cmd, **kw):
    if cmd[1:3] == ["run", "list"]:
        return R(0, json.dumps([{"databaseId": 7}]).encode())
    rid, name, dest = cmd[3], cmd[cmd.index("-n") + 1], cmd[cmd.index("-D") + 1]
    d = os.path.join(dest, PD); os.makedirs(d, exist_ok=True)
    for f in ("shot_01.png", "shot_02.png", "intro.png", "narration.mp3"):
        open(os.path.join(d, f), "wb").write(b"x")
    calls.append(name); return R(0)
calls.clear()
p = DI.download_pack(PD, runner=pack_runner)
check("下载素材包用产物名 news-pack-<date>、marker 是 narration.mp3", calls == [f"news-pack-{PD}"] and p.endswith("narration.mp3") and DI.pack_local_ok(PD))
check("没下载时 pack_local_ok 为假", not DI.pack_local_ok("2026-01-01"))
import struct as _st, zlib as _zl
def _png(path, w, h):
    def ch(t, d): return _st.pack(">I", len(d)) + t + d + _st.pack(">I", _zl.crc32(t + d) & 0xffffffff)
    open(path, "wb").write(b"\x89PNG\r\n\x1a\n" + ch(b"IHDR", _st.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0)) + ch(b"IEND", b""))
for f in ("shot_01.png", "shot_02.png", "intro.png"):
    _png(os.path.join(DI.video_dir(PD), f), 1920, 1080)
open(os.path.join(DI.video_dir(PD), "narration.mp3"), "wb").write(b"\xff\xfb" * 50)
slp = {"date": PD, "headline": "标题", "take_approved": True, "intro_image": "intro.png", "audio": {"duration_sec": 10.0},
       "stories": [], "shots": [{"id": 1, "kind": "take", "image": "shot_01.png", "image_kind": "card", "image_h": 1080, "start": 0.0, "dur": 5.0, "cues": [{"text": "一句。", "start": 0.0, "dur": 5.0}]},
                                  {"id": 2, "kind": "outro", "image": "shot_02.png", "image_kind": "card", "image_h": 1080, "start": 5.5, "dur": 4.5, "cues": []}]}
blobs[f"data/video_{PD}.json"] = slp
fake_app = tempfile.mkdtemp(prefix="daily_ai_fakeapp_")
CD.app_dirs = lambda: {"capcut": fake_app, "jianying": ""}
res = DI.install_draft(PD, "capcut")
check("装进 CapCut：草稿文件夹在软件目录、含新旧两个主文件、素材路径指向那里", os.path.isdir(res["installed"]) and os.path.dirname(res["installed"]) == fake_app
      and all(os.path.isfile(os.path.join(res["installed"], f)) for f in ("draft_info.json", "draft_content.json", "draft_meta_info.json", "narration.mp3"))
      and json.load(open(os.path.join(res["installed"], "draft_info.json")))["materials"]["audios"][0]["path"].startswith(res["installed"]))
open(os.path.join(res["installed"], "我改过的.txt"), "w").write("keep")
res2 = DI.install_draft(PD, "capcut")
check("再装一次不覆盖已有草稿：新草稿加后缀，你改过的文件还在", res2["installed"] != res["installed"] and res2["installed"].endswith("_2")
      and os.path.isfile(os.path.join(res["installed"], "我改过的.txt")))
check("草稿名与文件夹名对得上", json.load(open(os.path.join(res2["installed"], "draft_meta_info.json")))["draft_name"] == res2["installed_name"])
slp["take_approved"] = False
check("判断没批准：能装但带警告", any("判断" in w for w in DI.install_draft(PD, "capcut")["warnings"]))
for bad, why in ((("capcut", {"capcut": "", "jianying": ""}), "没找到"), (("jianying", {"capcut": fake_app, "jianying": ""}), "没找到")):
    CD.app_dirs = lambda d=bad[1]: d
    try:
        DI.install_draft(PD, bad[0]); check(f"没装软件 → {why}", False)
    except DI.DeskError as e:
        check(f"没装 {bad[0]} → 人话报错", why in str(e))
CD.app_dirs = lambda: {"capcut": fake_app, "jianying": ""}
try:
    DI.install_draft(PD, "evil"); check("app 白名单", False)
except DI.DeskError:
    check("app 白名单", True)
blobs[f"data/video_{PD}.json"] = dict(slp, audio=None)
try:
    DI.install_draft(PD, "capcut"); check("没配音没时间轴 → 提示先出素材包", False)
except DI.DeskError as e:
    check("没配音没时间轴 → 提示先出素材包", "素材包" in str(e))
blobs[f"data/video_{PD}.json"] = slp
shutil_rm = __import__("shutil").rmtree; shutil_rm(DI.video_dir(PD))
try:
    DI.install_draft(PD, "capcut"); check("素材包没下载 → 提示先下载", False)
except DI.DeskError as e:
    check("素材包没下载 → 提示先下载", "下载素材包" in str(e))
st = DI.video_state(PD)
check("状态带素材包 / 软件信息", st["pack_remote"] is True and st["pack_local"] is False and st["apps"].get("capcut") is True)
ok_run = DI.trigger_video(PD, runner=lambda c, **k: (calls.append(c), R())[1])
check("补做传的是素材包模式", any(isinstance(a, str) and a == f"mode={DI.PACK_MODE}" for a in calls[-1]))

print(f"\n{ok} passed, {fail} failed")
sys.exit(1 if fail else 0)
