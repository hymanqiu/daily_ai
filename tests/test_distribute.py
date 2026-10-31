# -*- coding: utf-8 -*-
"""分发包（build_distribute.py）：横屏 / 竖屏硬链接进 output/distribute/<date>/、各平台文案按上限截好、
没变化不改文件、旧文件清掉、缺什么写进 00_先看我.txt；pull_videos 拉完顺手更新。
全部离线：output/ 落在临时目录，线上日报 / 分镜表用假 _blob。"""

import os, sys, json, time, hashlib, tempfile, threading, subprocess, http.client
_HERE = os.path.dirname(os.path.abspath(__file__))
_ROOT = os.path.dirname(_HERE)
sys.path.insert(0, os.path.join(_ROOT, "scripts"))
os.chdir(_ROOT)

TMP = tempfile.mkdtemp(prefix="daily_ai_distribute_")
os.environ["DESK_REPO"] = TMP
os.environ["DESK_DIR"] = os.path.join(TMP, ".desk")
import desk_issues as DI
import build_distribute as BD
import build_vertical_video as VV
import pull_videos as P

ok = fail = 0
def check(name, cond, extra=""):
    global ok, fail
    if cond: ok += 1; print(f"  ✓ {name}")
    else:    fail += 1; print(f"  ✗ {name}  {extra}")

D = "2026-10-18"
U1, U2 = "https://example.com/a", "https://example.org/b"
LONG = "某实验室发布一个名字很长很长的多模态推理模型并同时开源了全部训练代码和数据集"
SL = {
    "date": D, "headline": "整期标题：两件事", "cover_title": "两件事",
    "audio": {"file": "narration.mp3", "duration_sec": 40.0},
    "stories": [{"id": "s1", "url": U1, "title": "第一件事的标题"},
                {"id": "s2", "url": U2, "title": LONG}],
    "shots": [
        {"id": 1, "kind": "hook", "start": 0.0, "dur": 9.0},
        {"id": 2, "kind": "chapter", "story": "s1", "label": "第一件事小标题", "start": 9.5, "dur": 5.0},
        {"id": 3, "kind": "chapter", "story": "s2", "label": "这个章节小标题特别特别长超过了十六个字", "start": 15.0, "dur": 10.0},
        {"id": 4, "kind": "outro", "start": 25.5, "dur": 4.5},
    ],
}
DIGEST = {"date": D, "headline": "整期标题：两件事",
          "tldr": "今天两件事。详情见 example.com 的公告。第二句导语。",
          "themes": [{"title": "专题", "items": [
              {"url": U1, "title": "第一件事的标题", "summary": "某公司发布了新模型。它在三项评测里领先。"},
              {"url": U2, "title": LONG, "summary": "研究团队开源了模型。代码在 github.com/x/y 上。"}]}],
          "keywords": []}

blobs = {f"data/digest_{D}.json": DIGEST, f"data/video_{D}.json": SL}
DI._blob = lambda path: (("x", json.dumps(blobs[path], ensure_ascii=False)) if path in blobs else (None, None))

vdir = DI.video_dir(D)
os.makedirs(os.path.join(vdir, "vertical"), exist_ok=True)
def put(path, data=b"x"):
    with open(path, "wb") as f:
        f.write(data)
put(os.path.join(vdir, f"{D}.mp4"), b"mp4" * 10)
put(os.path.join(vdir, f"{D}.srt"))
put(os.path.join(vdir, "intro.png"))
put(os.path.join(vdir, "vertical", f"{D}_s1_vertical.mp4"), b"v1" * 10)

out = BD.out_dir(D)
def read(name):
    with open(os.path.join(out, name), encoding="utf-8") as f:
        return f.read()

print("1. 第一次做：文件、硬链接、缺什么")
res = BD.build_online(D)
names = set(os.listdir(out))
want = {"00_先看我.txt", "B站.txt", "视频号.txt", "抖音.txt", "小红书.txt", "manifest.json",
        "横屏_整期.mp4", "横屏_字幕.srt", "横屏_封面.png", "竖屏_s1_第一件事的标题.mp4"}
check("文件齐全", names == want, names ^ want)
a, b = os.stat(os.path.join(vdir, f"{D}.mp4")), os.stat(os.path.join(out, "横屏_整期.mp4"))
check("横屏是硬链接（同一个 inode）", (a.st_dev, a.st_ino) == (b.st_dev, b.st_ino))
check("缺 s2 竖屏写进 missing 和 00_先看我", any("s2" in m for m in res["missing"]) and "s2" in read("00_先看我.txt"), res["missing"])
check("summary 一句话能看懂", "竖屏 1 条" in BD.summary(res) and "还缺" in BD.summary(res), BD.summary(res))

print("2. 各平台文案")
pl = json.loads(read("manifest.json"))["platforms"]
check("四个平台都有", set(pl) == {"bilibili", "channels", "douyin", "xiaohongshu"}, list(pl))
bili = pl["bilibili"][0]
check("B站：整期横屏、标题 ≤80、标签 ≤10 且不带空格", bili["video"] == "横屏_整期.mp4" and len(bili["title"]) <= 80
      and len(bili["tags"]) <= 10 and all(" " not in t and len(t) <= 20 for t in bili["tags"]), bili)
check("B站：简介沿用 YouTube 那套（含合成声音声明）", "合成声音" in bili["description"])
ch = pl["channels"]
check("视频号：整期 + 每件事一条", [p["story"] for p in ch] == [None, "s1", "s2"], [p["story"] for p in ch])
check("视频号：封面标题不够 6 字 → 短标题留空并提示", ch[0]["short_title"] == "" and any("短标题" in w for w in ch[0]["warns"]),
      ch[0])
check("视频号：整期正文不带链接句", "example.com" not in ch[0]["description"] and "第二句导语" in ch[0]["description"], ch[0]["description"])
check("视频号：单件短标题优先用章节小标题", ch[1]["short_title"] == "第一件事小标题", ch[1]["short_title"])
check("视频号：章节小标题超 16 字 → 截完整标题", 6 <= len(ch[2]["short_title"]) <= 16 and LONG.startswith(ch[2]["short_title"]),
      ch[2]["short_title"])
check("视频号：单件描述第一行是完整标题", ch[2]["description"].startswith(LONG + "\n\n"))
dy = pl["douyin"]
check("抖音：单件、标题 ≤30、话题 ≤5", [p["story"] for p in dy] == ["s1", "s2"]
      and all(len(p["title"]) <= 30 and len(p["tags"]) <= 5 for p in dy), dy)
check("抖音：标题截了才提示，不带小红书 20 字的提示", any("30 字" in w for w in dy[1]["warns"])
      and not any("20 字" in w for w in dy[1]["warns"]), dy[1]["warns"])
check("抖音：没竖屏的件 video 为 None", dy[0]["video"] == "竖屏_s1_第一件事的标题.mp4" and dy[1]["video"] is None)
xhs = pl["xiaohongshu"]
want_x = VV.post_texts(SL, DIGEST)
check("小红书：就是编辑台竖屏区块那份文案", [(p["title"], p["description"]) for p in xhs] == [(p["title"], p["body"]) for p in want_x])
check("抖音 / 视频号正文结尾是 NeuronX、不写 AI晨读；小红书保留 AI晨读",
      all("NeuronX" in p["description"] and "AI晨读" not in p["description"] for k in ("douyin", "channels") for p in pl[k] if p["story"])
      and all("AI晨读" in p["description"] for p in pl["xiaohongshu"]), [p["description"][-40:] for p in pl["douyin"]])
check("正文里没有链接", all("github.com" not in p["description"] for k in ("douyin", "xiaohongshu") for p in pl[k]))
txt = read("抖音.txt")
check("txt：带上传入口、AI 声明、话题行", "creator.douyin.com" in txt and "AI 生成" in txt and "#AI" in txt, txt[:200])
check("txt：视频号用短标题、不单列标题", "【短标题】" in read("视频号.txt") and "【标题】" not in read("视频号.txt"))

print("3. 重跑：没变化不改文件；新竖屏补进来；旧文件清掉")
m0 = os.path.getmtime(os.path.join(out, "B站.txt"))
res2 = BD.build_online(D)
check("没变化 → changed 为空", res2["changed"] == [], res2["changed"])
check("文案文件没被重写", os.path.getmtime(os.path.join(out, "B站.txt")) == m0)
put(os.path.join(vdir, "vertical", f"{D}_s2_vertical.mp4"), b"v2" * 10)
put(os.path.join(out, "旧的.mp4"))
res3 = BD.build_online(D)
s2name = [n for n in os.listdir(out) if n.startswith("竖屏_s2_")]
check("新出的 s2 竖屏补进来、文件名截短且无空白", len(s2name) == 1 and len(s2name[0]) <= len("竖屏_s2_.mp4") + 24, s2name)
check("不在这期里的旧文件删掉", not os.path.exists(os.path.join(out, "旧的.mp4")) and "旧的.mp4" in res3["changed"])
check("s2 补齐后不再缺竖屏", not any("竖屏" in m for m in res3["missing"]), res3["missing"])
os.remove(os.path.join(vdir, f"{D}.mp4"))
put(os.path.join(vdir, f"{D}.mp4"), b"new" * 20)     # CI 重跑过、本机换了新成片
BD.build_online(D)
a, b = os.stat(os.path.join(vdir, f"{D}.mp4")), os.stat(os.path.join(out, "横屏_整期.mp4"))
check("源成片换了 → 重新链接到新文件", (a.st_dev, a.st_ino) == (b.st_dev, b.st_ino))

print("4. 没有分镜表 / 日期不合法")
for bad, why in (("2026-10-19", "没有分镜表"), ("../x", "日期")):
    try:
        BD.build_online(bad)
        check(f"{bad} → DeskError", False)
    except DI.DeskError as e:
        check(f"{bad} → DeskError（{why}）", True, str(e))

print("4b. 推演出来的边界情况")
put(os.path.join(out, ".DS_Store"))
res = BD.build_online(D)
check("访达的 .DS_Store 不删、不算改动", os.path.exists(os.path.join(out, ".DS_Store")) and res["changed"] == [], res["changed"])
stale = os.path.join(out, ".横屏_整期.mp4.1.2.tmp"); put(stale); os.utime(stale, (time.time() - 3600,) * 2)
fresh = os.path.join(out, ".B站.txt.3.4.tmp"); put(fresh)
BD.build_online(D)
check("挂掉留下的旧临时文件清掉；刚建的（可能别人正在用）不动", not os.path.exists(stale) and os.path.exists(fresh))
if os.path.exists(fresh): os.remove(fresh)
src = os.path.join(vdir, f"{D}.mp4")
h0 = hashlib.md5(open(src, "rb").read()).hexdigest()
errs = []
def go():
    try: BD.build_online(D)
    except Exception as e: errs.append(repr(e))
for _ in range(10):
    for n in os.listdir(out):
        os.remove(os.path.join(out, n))
    ts = [threading.Thread(target=go) for _ in range(4)]
    [t.start() for t in ts]; [t.join() for t in ts]
check("4 个线程同时做同一期：不报错", errs == [], errs[:2])
code = ("import sys,json;sys.path.insert(0,'scripts');import build_distribute as B;"
        f"B.build({D!r},json.loads(sys.argv[1]),json.loads(sys.argv[2]))")
for n in os.listdir(out):
    os.remove(os.path.join(out, n))
ps = [subprocess.Popen([sys.executable, "-c", code, json.dumps(SL), json.dumps(DIGEST)], stderr=subprocess.PIPE) for _ in range(3)]
rcs = [p.wait() for p in ps]
check("3 个进程同时做同一期（编辑台 + 每小时拉片）：都成功", rcs == [0, 0, 0], [p.stderr.read()[-300:] for p in ps])
check("并发之后源成片完好、没有残留临时文件", hashlib.md5(open(src, "rb").read()).hexdigest() == h0
      and not [n for n in os.listdir(out) if n.endswith(".tmp")])
sl_noid = json.loads(json.dumps(SL)); sl_noid["stories"].append({"url": "https://e.com/x", "title": "没 id 的件"})
try:
    r = BD.build(D, sl_noid, DIGEST)
    check("分镜里有件没 id：跳过、不崩", not any("None" in m for m in r["missing"])
          and all(p["story"] for k in ("douyin", "xiaohongshu") for p in r["posts"][k]), r["missing"])
except Exception as e:
    check("分镜里有件没 id：跳过、不崩", False, repr(e))
p = BD.posts(dict(SL, headline="很长" * 45), DIGEST, {"vertical": {}})["bilibili"][0]
check("B站标题超 80 字：截短并提示", len(p["title"]) <= 80 and any("80 字" in w for w in p["warns"]), p["warns"])
BD.build_online(D)                                  # 恢复成正常的一份，给后面的 HTTP 测试用

print("5. pull_videos 拉完顺手更新分发包")
calls = []
def fake_build(d):
    calls.append(d)
    if d == "2026-10-16":
        raise DI.DeskError("坏了")
    return {"changed": ["B站.txt"] if d == "2026-10-18" else [], "path": "/x"}
r = P.refresh_distribute(["2026-10-18", "2026-10-17", "2026-10-16", "2026-10-15"], log=lambda m: None, build=fake_build,
                         has_media=lambda d: d != "2026-10-15")
check("有变化 ok、没变化 same、出错不往外抛、本机没片 skip",
      r == {"2026-10-18": "ok", "2026-10-17": "same", "2026-10-16": "failed: 坏了", "2026-10-15": "skip"}, r)
check("本机没片的不调 build", "2026-10-15" not in calls, calls)

print("6. 编辑台 HTTP：POST /api/video/distribute")
import admin as A
import desk_auth as DA
server = A.make_server("127.0.0.1", 0, DA.hash_password("pw"))
PORT = server.server_address[1]
threading.Thread(target=server.serve_forever, daemon=True).start()
COOKIE = f"{DA.COOKIE_NAME}={server.sessions.create()}"
def post(path, body, cookie=COOKIE):
    conn = http.client.HTTPConnection("127.0.0.1", PORT, timeout=20)
    h = {"Host": f"127.0.0.1:{PORT}", "Content-Type": "application/json"}
    if cookie: h["Cookie"] = cookie
    conn.request("POST", path, body=json.dumps(body), headers=h)
    r = conn.getresponse(); raw = r.read(); conn.close()
    return r.status, json.loads(raw.decode("utf-8"))
st, j = post("/api/video/distribute", {"date": D}, cookie=None)
check("未登录 → 401", st == 401, st)
st, j = post("/api/video/distribute", {"date": D})
check("登录后 → 200、带路径和人话摘要", st == 200 and j["ok"] and j["path"] == out and "分发包" in j["message"], (st, j))
st, j = post("/api/video/distribute", {"date": "2026-10-19"})
check("这期不存在 → 400 + 人话错误", st == 400 and not j.get("ok") and "2026-10-19" in (j.get("error") or ""), (st, j))
server.shutdown()

print(f"\n{ok} passed, {fail} failed")
sys.exit(1 if fail else 0)
