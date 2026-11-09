# -*- coding: utf-8 -*-
"""编辑台「视频」视图的竖屏区块：出竖屏（先下素材包 → 后台跑 build_vertical_video.build）、进度、文件白名单、发布文案。
全部离线：gh 与 ffmpeg 都用假执行器，线上分镜表用假 _blob。不联网、不需要 ffmpeg、不需要密钥。
"""

import os, sys, io, json, copy, tempfile, threading
_HERE = os.path.dirname(os.path.abspath(__file__))
_ROOT = os.path.dirname(_HERE)
sys.path.insert(0, os.path.join(_ROOT, "scripts"))
os.chdir(_ROOT)

TMP = tempfile.mkdtemp(prefix="daily_ai_deskvertical_")
os.environ["DESK_REPO"] = TMP              # output/video 落在临时目录，不碰仓库
os.environ["DESK_DIR"] = os.path.join(TMP, ".desk")
import desk_issues as DI
import build_vertical_video as VV
import build_xhs as BX

ok = fail = 0
def check(name, cond, extra=""):
    global ok, fail
    if cond: ok += 1; print(f"  ✓ {name}")
    else:    fail += 1; print(f"  ✗ {name}  {extra}")

D = "2026-10-18"
U1, U2 = "https://example.com/a", "https://example.org/b"
SL = {
    "date": D, "take_approved": True, "intro_image": "intro.png", "headline": "整期标题",
    "audio": {"file": "narration.mp3", "duration_sec": 40.0},
    "stories": [{"id": "s1", "url": U1, "title": "第一件事的标题", "why": "这件事有一手公告和具体数字"},
                {"id": "s2", "url": U2, "title": "HybridAgent融合潜空间推理与文本行动", "why": "论文见 example.org，附代码。"}],
    "shots": [
        {"id": 1, "kind": "hook", "image": "shot_01.png", "image_kind": "card", "image_h": 1080, "start": 0.0, "dur": 9.0,
         "cues": [{"text": "开场一句，", "start": 0.0, "dur": 4.0}]},
        {"id": 2, "kind": "chapter", "story": "s1", "image": "shot_02.png", "image_kind": "bg", "image_h": 1080,
         "start": 9.5, "dur": 5.0, "cues": [{"text": "首先看这件事。", "start": 9.5, "dur": 5.0}]},
        {"id": 3, "kind": "chapter", "story": "s2", "image": "shot_03.png", "image_kind": "bg", "image_h": 1080,
         "start": 15.0, "dur": 10.0, "cues": [{"text": "再来看论文。", "start": 15.0, "dur": 10.0}]},
        {"id": 4, "kind": "outro", "image": "shot_04.png", "image_kind": "card", "image_h": 1080,
         "start": 25.5, "dur": 4.5, "cues": [{"text": "明天见。", "start": 25.5, "dur": 4.5}]},
    ],
}
DIGEST = {"date": D, "headline": "整期标题",
          "themes": [{"title": "专题", "items": [
              {"url": U1, "title": "第一件事的标题",
               "summary": "某公司发布了<span class='term'>新模型</span>。它在三项评测里领先。第三句不该用到。"},
              {"url": U2, "title": "HybridAgent融合潜空间推理与文本行动",
               "summary": "研究团队提出 HybridAgent，让智能体在潜空间中推理。代码在 github.com/x/y 上。"}]}],
          "keywords": [{"term": "潜空间推理"}, {"term": "不相干的词"}]}

blobs = {}
DI._blob = lambda path: (("x", json.dumps(blobs[path], ensure_ascii=False)) if path in blobs else (None, None))
DI.repo_slug = lambda: "o/r"


class R:
    def __init__(self, code=0, out=b"", err=b""): self.returncode, self.stdout, self.stderr = code, out, err


gh_calls = []
def gh_runner(cmd, **kw):
    """假 gh：run list 回一次运行；run download 在 -D 目录里放一份素材包。"""
    gh_calls.append(cmd)
    if cmd[1:3] == ["run", "list"]:
        return R(0, json.dumps([{"databaseId": 7}]).encode())
    if cmd[1:3] == ["run", "download"]:
        dest = cmd[cmd.index("-D") + 1]
        for n in ("narration.mp3", "intro.png", "shot_01.png", "shot_02.png", "shot_03.png", "shot_04.png"):
            open(os.path.join(dest, n), "wb").write(b"x")
        return R(0)
    return R(1, b"", b"unexpected")


ff_calls = []
def ff_runner(args, cwd, timeout=0):
    """假 ffmpeg：记下参数，把输出文件写出来。"""
    ff_calls.append(args)
    out = args[-1]
    open(out if os.path.isabs(out) else os.path.join(cwd, out), "wb").write(b"mp4" * 100)


print("1. 还出不了：没有分镜表 / 没出素材包")
st = DI.vertical_state(D, DIGEST)
check("没有分镜表 → ready=false、有原因、没有行", not st["ready"] and "分镜表" in st["reason"] and st["stories"] == [])
blobs[f"data/video_{D}.json"] = dict(SL, audio=None)
check("没出素材包（无配音）→ 原因指向补做素材包", "素材包" in DI.vertical_state(D, DIGEST)["reason"])
try:
    DI.start_vertical(D, runner=gh_runner, ffmpeg_runner=ff_runner, wait=True); check("没素材包 → 不开工", False)
except DI.DeskError:
    check("没素材包 → 不开工", True)

print("2. 能出：每件事一行 + 发布文案")
blobs[f"data/video_{D}.json"] = SL
st = DI.vertical_state(D, DIGEST)
check("ready、每件事一行、本机还没有文件", st["ready"] and [s["id"] for s in st["stories"]] == ["s1", "s2"]
      and all(not s["file"] for s in st["stories"]) and not st["pack_local"] and st["job"] is None, st)
p1, p2 = (s["post"] for s in st["stories"])
check("标题 ≤20 字，默认用这件事的标题", p1["title"] == "第一件事的标题" and len(p2["title"]) <= BX.TITLE_MAX)
check("标题超长 → 截短不拆英文单词、给告警", p2["title"].startswith("HybridAgent") and any("20 字" in w for w in p2["warns"]), p2)
check("正文 = 摘要前两句（去标记），不用第三句；摘要够两句就不加 why（编辑备注腔）",
      p1["body"].startswith("某公司发布了新模型。它在三项评测里领先。\n\n") and "第三句" not in p1["body"]
      and "一手公告" not in p1["body"] and "<span" not in p1["body"], p1["body"])
_sl_lab = copy.deepcopy(SL); _sl_lab["shots"][2]["label"] = "潜空间推理新方案"
_pl = VV.post_texts(_sl_lab, DIGEST)[1]
check("标题超长且有章节小标题 → 用小标题，不硬截半句话", _pl["title"] == "潜空间推理新方案"
      and any("章节小标题" in w for w in _pl["warns"]), _pl)
_d1 = copy.deepcopy(DIGEST); _d1["themes"][0]["items"][0]["summary"] = "只有一句摘要。"
check("摘要不够两句 → 用 why 补", "只有一句摘要。这件事有一手公告和具体数字。" in VV.post_texts(SL, _d1)[0]["body"])
check("正文结尾是小红书那套订阅口号", p1["body"].endswith("一杯咖啡的时间，读懂今天的 AI。每天替你读完一手信源，关注 AI晨读 就行。"))
check("带域名的句子整句去掉、给告警", "github.com" not in p2["body"] and "example.org" not in p2["body"]
      and "潜空间中推理" in p2["body"] and any("链接" in w for w in p2["warns"]), p2)
for p in (p1, p2):
    check(f"{p['id']} 文案里没有链接 / 域名 / 微信", not VV._LINK_RE.search(p["title"] + p["body"]), p)
check("话题：这件事里出现的关键词在前，再接通用话题，不超过上限",
      p2["tags"][0] == "潜空间推理" and "不相干的词" not in p2["tags"] and "AI" in p2["tags"] and len(p2["tags"]) <= VV.POST_MAX_TAGS
      and "潜空间推理" not in p1["tags"], (p1["tags"], p2["tags"]))
check("没传 digest → 行照列、没有文案", all(s["post"] is None for s in DI.vertical_state(D)["stories"]))

print("3. 出竖屏：先下素材包 → 带上 ffmpeg-full 的 PATH → 每件事一条")
FAKE_BIN = os.path.join(TMP, "ffmpeg-full-bin"); os.makedirs(FAKE_BIN)
DI.FFMPEG_FULL_BIN = FAKE_BIN
old_path = os.environ.get("PATH", "")
blobs[f"data/digest_{D}.json"] = DIGEST         # 出完竖屏顺手更新分发包要读线上日报
job = DI.start_vertical(D, runner=gh_runner, ffmpeg_runner=ff_runner, wait=True)
check("跑完：state=done、2 条、进度 2/2", job["state"] == "done" and job["done"] == 2 and job["total"] == 2
      and job["files"] == [f"{D}_s1_vertical.mp4", f"{D}_s2_vertical.mp4"], job)
check("素材包不在本机 → 先用 gh 下载 news-pack-<date>", any(f"news-pack-{D}" in c for c in gh_calls) and DI.pack_local_ok(D))
check("PATH 最前面是带 libass 的 ffmpeg-full", os.environ["PATH"].split(os.pathsep)[0] == FAKE_BIN)
check("先重渲不烧字幕的横屏、再逐条合成竖屏（只出单件，不出整期）",
      os.path.isfile(os.path.join(DI.vertical_dir(D), "clean.mp4"))
      and [a[-1] for a in ff_calls[-2:]] == [f"{D}_s1_vertical.mp4", f"{D}_s2_vertical.mp4"]
      and not any(a[-1] == f"{D}_vertical.mp4" for a in ff_calls))
_dist = os.path.join(TMP, "output", "distribute", D)
check("出完竖屏顺手更新分发包：两条竖屏都链接进去",
      sorted(n for n in os.listdir(_dist) if n.startswith("竖屏_")) == ["竖屏_s1_第一件事的标题.mp4", "竖屏_s2_HybridAgent融合潜空间推理与文本行动.mp4"]
      if os.path.isdir(_dist) else False, os.listdir(_dist) if os.path.isdir(_dist) else "没有分发包目录")
check("日志与用时在快照里", job["log"] and job["log"][-1].startswith("竖屏 ✓") and isinstance(job["elapsed_sec"], int))
st = DI.vertical_state(D, DIGEST)
check("状态：两条都在本机、带大小", all(s["file"] and s["size_mb"] is not None for s in st["stories"]) and st["pack_local"])
n = len(gh_calls)
DI.start_vertical(D, runner=gh_runner, ffmpeg_runner=ff_runner, wait=True)
check("素材包已在本机 → 不再下载", len(gh_calls) == n)
check("PATH 不会重复加", os.environ["PATH"].split(os.pathsep).count(FAKE_BIN) == 1)
os.environ["PATH"] = old_path

print("4. 不挂请求、不并发、出错交给页面")
gate = threading.Event()
def slow_ff(args, cwd, timeout=0):
    gate.wait(5); ff_runner(args, cwd)
j = DI.start_vertical(D, runner=gh_runner, ffmpeg_runner=slow_ff)
check("不等跑完就返回 running 快照", j["state"] == "running" and j["done"] == 0)
try:
    DI.start_vertical(D, runner=gh_runner, ffmpeg_runner=ff_runner); check("还在跑 → 第二次点被拒", False)
except DI.DeskError as e:
    check("还在跑 → 第二次点被拒", "还在出" in str(e), str(e))
check("轮询状态里看得到 running", DI.vertical_state(D, DIGEST)["job"]["state"] == "running")
gate.set()
for _ in range(100):
    if DI.vertical_job(D)["state"] != "running":
        break
    threading.Event().wait(0.05)
check("放行后跑完", DI.vertical_job(D)["state"] == "done")
def bad_ff(args, cwd, timeout=0):
    raise RuntimeError("ffmpeg 退出码 1")
DI.start_vertical(D, runner=gh_runner, ffmpeg_runner=bad_ff, wait=True)
j = DI.vertical_job(D)
check("ffmpeg 出错 → state=error、带原因、记了结束时间", j["state"] == "error" and "退出码" in j["error"] and j["finished"], j)

print("5. 文件白名单")
check("认这期的单件竖屏", DI.vertical_file_path(D, f"{D}_s1_vertical.mp4").endswith(f"vertical/{D}_s1_vertical.mp4"))
for bad in (f"{D}_vertical.mp4", f"2026-10-17_s1_vertical.mp4", "../x.mp4", f"{D}_s1_vertical.mp4/../clean.mp4", "clean.mp4",
            f"{D}_s9_vertical.mp4"):
    try:
        DI.vertical_file_path(D, bad); check(f"拒绝 {bad}", False)
    except DI.DeskError:
        check(f"拒绝 {bad}", True)

print("5b. 素材包新旧：CI 重跑过（换旁白 / 重抓画面）而本机还是旧包 → 重新下载")
mark = os.path.join(DI.video_dir(D), DI.PACK_MARK)
check("下载素材包时记下线上分镜表的版本", os.path.isfile(mark) and DI.pack_fresh(D))
blobs[f"data/video_{D}.json"] = dict(SL, captured_at="2026-10-19T12:00:00+00:00",
                                     audio=dict(SL["audio"], synthesized_at="2026-10-19T12:17:32+00:00"))
check("线上分镜表换了一版 → 本机包算旧的", not DI.pack_fresh(D))
n = len(gh_calls)
DI.start_vertical(D, runner=gh_runner, ffmpeg_runner=ff_runner, wait=True)
check("出竖屏时发现旧包 → 先重新下载、记号更新", len(gh_calls) > n and DI.pack_fresh(D) and DI.vertical_job(D)["state"] == "done")
os.remove(mark)
check("没有记号（老版本下的包）且量不出配音时长 → 不拦", DI.pack_fresh(D))
check("本机没有包 → 不新鲜", not DI.pack_fresh("2026-10-01"))
blobs[f"data/video_{D}.json"] = SL

print("5c. 视频文件支持 Range（Safari / iPhone 的 <video> 要 206）")
import admin as ADM
VID = os.path.join(TMP, "range.mp4"); open(VID, "wb").write(bytes(range(100)))
def ranged(rng):
    h = ADM.Handler.__new__(ADM.Handler)
    h.headers = {"Range": rng} if rng else {}
    sent = []
    h._send = lambda code, body, ct="", headers=(): sent.append((code, body, dict(headers)))
    h._send_file(VID, "video/mp4")
    return sent[0]
c, b, hd = ranged(None)
check("没有 Range → 200 整个文件、声明 Accept-Ranges", c == 200 and len(b) == 100 and hd.get("Accept-Ranges") == "bytes")
c, b, hd = ranged("bytes=0-1")
check("bytes=0-1 → 206、两个字节、Content-Range", c == 206 and b == bytes([0, 1]) and hd["Content-Range"] == "bytes 0-1/100")
c, b, hd = ranged("bytes=90-")
check("bytes=90- → 到文件尾", c == 206 and len(b) == 10 and hd["Content-Range"] == "bytes 90-99/100")
c, b, hd = ranged("bytes=-5")
check("bytes=-5 → 最后 5 个字节", c == 206 and b == bytes(range(95, 100)))
c, b, hd = ranged("bytes=50-500")
check("结尾超出 → 截到文件尾", c == 206 and len(b) == 50)
c, b, hd = ranged("bytes=200-")
check("起点超出 → 416", c == 416 and hd["Content-Range"] == "bytes */100")

print("6. 页面与后台接线")
admin = io.open("scripts/admin.py", encoding="utf-8").read()
page = io.open("scripts/desk_page.py", encoding="utf-8").read()
check("后台：GET 进度 / 文件，POST 开工；reveal 认 kind=vertical",
      admin.count('"/api/video/vertical"') == 2 and '"/api/video/vertical/file"' in admin
      and "desk_issues.start_vertical(date)" in admin and 'payload.get("kind") == "vertical"' in admin
      and "desk_issues.vertical_file_path(date, payload.get(\"name\"))" in admin)
check("/api/issue 与 /api/video 都带 vertical 状态", admin.count("vertical=desk_issues.vertical_state(date, digest)") == 2)
check("页面：竖屏区块、出竖屏按钮、轮询进度、在访达里显示", "竖屏（小红书 / 抖音）" in page and 'data-vact="vertical"' in page
      and "pollVertical" in page and "/api/video/vertical?date=" in page and 'data-vact="reveal-vertical"' in page
      and "kind: 'vertical'" in page)
check("页面：每段文案一键复制（标题 / 正文 / 正文 + 话题 / 话题）",
      all(f'data-part="{x}"' in page for x in ("title", "body", "all", "tags")) and "data-vpcopy" in page)
check("页面：提示勾 AI 合成内容声明、优先发单件版", "AI 合成内容" in page and "优先发单件版" in page and "订阅入口" in page)
guide = io.open("部署指南.md", encoding="utf-8").read()
sec = guide.split("### 5.2")[1].split("\n### ")[0]
check("部署指南 5.2 写了编辑台的用法", "编辑台" in sec and "出竖屏" in sec)

print(f"\n{ok} passed, {fail} failed")
sys.exit(1 if fail else 0)
