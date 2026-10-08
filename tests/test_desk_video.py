# -*- coding: utf-8 -*-
"""编辑台「视频」视图：状态读取、从 Actions 产物下载、补做触发、文件路径白名单。
全部离线：gh 用假执行器，线上分镜表用假 _blob。不联网、不需要密钥。
"""

import os, sys, io, json, tempfile, subprocess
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
    check("都没有 → 人话报错", "30 天" in str(e) and "3 次" in str(e), str(e))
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
check("下载 / 补做 / 打开文件夹三个动作都有", all(f"data-vact=\"{a}\"" in page for a in ("download", "make", "reveal")) and "/api/video/download" in page and "/api/video/make" in page)
check("补做要确认框", "confirm(`给 ${DATE} 这一期（重新）出视频？" in page)
admin = io.open("scripts/admin.py", encoding="utf-8").read()
check("后台路由齐全且 make 要 confirm", all(r in admin for r in ('"/api/video"', '"/api/video/file"', '"/api/video/download"', '"/api/video/make"', '"/api/video/reveal"'))
      and 'payload.get("confirm") != date' in admin.split('"/api/video/make"')[1][:400])
check("/api/issue 带 video 状态", '"video": desk_issues.video_state(date)' in admin)

print(f"\n{ok} passed, {fail} failed")
sys.exit(1 if fail else 0)
