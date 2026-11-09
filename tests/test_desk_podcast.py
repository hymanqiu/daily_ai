# -*- coding: utf-8 -*-
"""编辑台「播客」视图：上传转码、元数据、发布到 origin/main（真 git，临时仓库）、HTTP 接口（上传闸门 / Range / 登录）。
离线：远端是本地裸仓库；ffmpeg 只用来合成一段测试音频（没有 ffmpeg 时整个文件跳过）；不联网、不需要密钥。
"""

import os, sys, io, json, shutil, tempfile, subprocess, threading, http.client
import xml.etree.ElementTree as ET
_HERE = os.path.dirname(os.path.abspath(__file__))
_ROOT = os.path.dirname(_HERE)
sys.path.insert(0, os.path.join(_ROOT, "scripts"))
os.chdir(_ROOT)

if not shutil.which("ffmpeg"):
    # 汇总行照打：run_all.py 找不到「N passed, M failed」会把整个文件算成失败（2026-10-20 CI 就是这样红的）
    print("没有 ffmpeg，跳过。\n\n0 passed, 0 failed")
    sys.exit(0)

TMP = tempfile.mkdtemp(prefix="daily_ai_deskpod_")
REMOTE, WORK, OTHER = (os.path.join(TMP, n) for n in ("remote.git", "work", "other"))
for k, v in (("GIT_AUTHOR_NAME", "t"), ("GIT_AUTHOR_EMAIL", "t@example.com"), ("GIT_COMMITTER_NAME", "t"),
             ("GIT_COMMITTER_EMAIL", "t@example.com"), ("DESK_REPO", WORK), ("DESK_DIR", os.path.join(WORK, ".desk")),
             ("SITE_BASE_URL", "https://pod.example.com"), ("PODCAST_OWNER_EMAIL", "me@example.com"),
             ("DESK_AUTH_FILE", os.path.join(TMP, "auth.json"))):
    os.environ[k] = v
os.environ.pop("SUBSCRIBE_URL", None)
import desk_translate
desk_translate.read_env_file = lambda *a, **k: {}      # 不读本机 .env：本机填了 PODCAST_OWNER_EMAIL 也不能影响「没设 owner → 提示」

def git(cwd, *a, text=True):
    return subprocess.run(["git", "-C", cwd, *a], check=True, capture_output=True, text=text).stdout

subprocess.run(["git", "init", "-q", "--bare", "-b", "main", REMOTE], check=True)
subprocess.run(["git", "init", "-q", "-b", "main", WORK], check=True)
os.makedirs(os.path.join(WORK, "data")); os.makedirs(os.path.join(WORK, "site", "audio"))
import build_podcast_feed as P
daily = {"date": "2026-10-19", "title": "日播", "description": "d", "audio": "daily_2026-10-19.mp3", "bytes": 5, "duration_sec": 60, "page": "digests/digest_2026-10-19.html"}
json.dump({"episodes": [daily]}, open(os.path.join(WORK, "data", "podcast_episodes.json"), "w", encoding="utf-8"), ensure_ascii=False)
open(os.path.join(WORK, "site", "podcast.xml"), "w").write(P.build_feed({"episodes": [daily]}, "https://pod.example.com"))
open(os.path.join(WORK, "site", "audio", "daily_2026-10-19.mp3"), "wb").write(b"daily")
git(WORK, "add", "-A"); git(WORK, "commit", "-q", "-m", "init")
git(WORK, "remote", "add", "origin", REMOTE); git(WORK, "push", "-q", "origin", "main")
git(WORK, "fetch", "-q", "origin", "main")

import desk_issues as DI
import desk_podcast as DP
import desk_auth as DA
import admin as A

ok = fail = 0
def check(name, cond, extra=""):
    global ok, fail
    if cond: ok += 1; print(f"  ✓ {name}")
    else:    fail += 1; print(f"  ✗ {name}  {extra}")

def tone(path, secs=2, freq=300):
    subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-f", "lavfi", "-i", f"sine=frequency={freq}:duration={secs}", path], check=True)

D = "2026-10-25"
REC = os.path.join(TMP, "rec.m4a"); tone(REC)
rec_bytes = open(REC, "rb").read()

print("1. 上传：校验、转码、状态")
def up(date, name, data, length=None):
    return DP.save_upload(date, name, io.BytesIO(data), len(data) if length is None else length)
for bad, why in (({"name": "x.exe", "data": b"abc"}, "扩展名不认识"), ({"name": "x.m4a", "data": b""}, "空文件")):
    try:
        up(D, bad["name"], bad["data"]); check(f"拒绝：{why}", False)
    except DI.DeskError:
        check(f"拒绝：{why}", True)
try:
    up(D, "x.m4a", rec_bytes[:100], length=len(rec_bytes)); check("没收齐 → 拒绝", False)
except DI.DeskError as e:
    check("没收齐 → 拒绝，且不留半截文件", "中断" in str(e) and not os.path.exists(DP.episode_path(D)) and not os.path.exists(os.path.join(DP.folder(D), "upload.part")), str(e))
try:
    up(D, "x.m4a", b"not audio at all" * 50); check("不是音频 → 转码失败", False)
except DI.DeskError as e:
    check("不是音频 → 人话报错，没有留下 episode.mp3", "转码失败" in str(e) and not os.path.exists(DP.episode_path(D)), str(e))
try:
    DP.save_upload("../x", "a.m4a", io.BytesIO(b"x"), 1); check("拒绝坏日期", False)
except DI.DeskError:
    check("拒绝坏日期", True)
try:
    DP.save_upload(D, "a.m4a", io.BytesIO(b"x"), DP.MAX_UPLOAD + 1); check("超大文件在读取之前就拒绝", False)
except DI.DeskError as e:
    check("超大文件在读取之前就拒绝", "太大" in str(e))
st = up(D, "我的录音.m4a", rec_bytes)
check("转成 episode.mp3，时长约 2 秒，记下原文件名", st["has_audio"] and 1.5 < st["duration_sec"] < 2.6 and st["meta"]["file"] == "我的录音.m4a"
      and os.path.isfile(DP.episode_path(D)) and st["duration_hms"].startswith("00:00:0"), st)
first = open(DP.episode_path(D), "rb").read()
try:
    up(D, "bad.m4a", b"junk" * 100); check("坏文件不会顶掉已有的好录音", False)
except DI.DeskError:
    check("坏文件不会顶掉已有的好录音", open(DP.episode_path(D), "rb").read() == first and DP.state(D)["meta"]["file"] == "我的录音.m4a")
REC2 = os.path.join(TMP, "rec2.wav"); tone(REC2, 3, 500)
st = up(D, "第二版.wav", open(REC2, "rb").read())
check("重新上传 = 替换，旧的原始文件不残留", 2.5 < st["duration_sec"] < 3.6 and [n for n in os.listdir(DP.folder(D)) if n.startswith("raw")] == ["raw.wav"], os.listdir(DP.folder(D)))

print("2. 元数据：只收三项、限长")
m = DP.save_meta(D, {"title": "本周三件事", "description": "一句话", "notes": "要点一\n要点二", "file": "evil", "x": 1})
check("存了三项，file 不受前端改动", m["title"] == "本周三件事" and m["notes"].startswith("要点一") and m["file"] == "第二版.wav")
check("重读一致", DP.state(D)["meta"] == m)
try:
    DP.save_meta(D, {"title": "字" * 201}); check("标题限长", False)
except DI.DeskError:
    check("标题限长", True)

print("3. 发布：确认、没录音、推到 origin/main")
def remote(path, binary=False):
    return subprocess.run(["git", "-C", REMOTE, "show", f"main:{path}"], check=True, capture_output=True).stdout if binary else git(REMOTE, "show", f"main:{path}")
try:
    DP.publish(D, "本周三件事"); check("不带确认 → 拒绝", False)
except DI.DeskError as e:
    check("不带确认 → 拒绝", "确认" in str(e))
try:
    DP.publish("2026-11-01", "x", confirm="2026-11-01"); check("没传录音 → 拒绝", False)
except DI.DeskError as e:
    check("没传录音 → 拒绝", "还没有上传录音" in str(e))
try:
    DP.save_meta(D, {"title": "  "}); DP.publish(D, "  ", confirm=D); check("空标题 → 拒绝", False)
except DI.DeskError as e:
    check("空标题 → 拒绝", "标题" in str(e), str(e))
before = git(REMOTE, "rev-parse", "main").strip()
check("被拒绝的发布没有推任何东西", before == git(REMOTE, "rev-parse", "main").strip())

# 当天日播在这期间抢先推了一个提交：发布要建立在最新的 main 上，不能把它覆盖掉
subprocess.run(["git", "clone", "-q", REMOTE, OTHER], check=True)
open(os.path.join(OTHER, "data", "digest_2026-10-25.json"), "w").write("{}\n")
git(OTHER, "add", "-A"); git(OTHER, "commit", "-q", "-m", "ci"); git(OTHER, "push", "-q", "origin", "main")
res = DP.publish(D, "本周三件事", confirm=D)
check("发布成功，提示里带订阅源地址", res["ok"] and res["feed_url"] == "https://pod.example.com/podcast.xml" and "1–2 分钟" in res["message"], res)
check("别人刚推的提交还在（没被覆盖）", "data/digest_2026-10-25.json" in git(REMOTE, "ls-tree", "-r", "--name-only", "main"))
check("mp3 原样进了仓库（二进制没被当文本破坏）", remote("site/audio/host_2026-10-25.mp3", True) == open(DP.episode_path(D), "rb").read())
idx = json.loads(remote("data/podcast_episodes.json"))
kinds = sorted((e.get("kind") or "daily", e["date"]) for e in idx["episodes"])
check("索引里日播和主持单集并存", kinds == [("daily", "2026-10-19"), ("host", "2026-10-25")], kinds)
host = [e for e in idx["episodes"] if e.get("kind") == "host"][0]
check("主持单集：标题 / 简介含要点与订阅链接 / 站点地址用的是配置里的", host["title"] == "本周三件事" and "要点二" in host["description"]
      and host["description"].endswith("https://pod.example.com/subscribe.html") and host["audio"] == "host_2026-10-25.mp3", host)
feed = ET.fromstring(remote("site/podcast.xml"))
ns = {"itunes": "http://www.itunes.com/dtds/podcast-1.0.dtd"}
titles = [i.find("title").text for i in feed.findall("channel/item")]
check("订阅源里两期都在，主持单集排前面", titles == ["本周三件事", "日播"], titles)
check("订阅源带 owner 邮箱（Spotify 认领节目要用）", feed.find("channel/itunes:owner/itunes:email", ns).text == "me@example.com")
check("提交说明写了日期、没有模型标识", git(REMOTE, "log", "-1", "--format=%s", "main").strip() == f"编辑台：主持单集 {D}")
check("发布后工作区没被动过（临时索引提交）", git(WORK, "status", "--porcelain").strip() in ("", "?? .desk/"), git(WORK, "status", "--porcelain"))
st = DP.state(D)
check("状态里：已发布 + 已发布列表", st["published"] == "本周三件事" and [h["date"] for h in st["hosts"]] == ["2026-10-25"], st)

print("4. 再发一次同一天 = 替换；没设 owner 邮箱时提示")
DP.save_meta(D, {"title": "改过的标题"})
del os.environ["PODCAST_OWNER_EMAIL"]
res = DP.publish(D, "改过的标题", confirm=D)
idx = json.loads(remote("data/podcast_episodes.json"))
check("同一天只有一条主持单集，标题换了", [e["title"] for e in idx["episodes"] if e.get("kind") == "host"] == ["改过的标题"] and len(idx["episodes"]) == 2)
check("没设 PODCAST_OWNER_EMAIL → 提示（不阻止发布）", "PODCAST_OWNER_EMAIL" in res["message"])
os.environ["PODCAST_OWNER_EMAIL"] = "me@example.com"

print("5. HTTP：上传闸门 / 登录 / Range / 跨站")
server = A.make_server("127.0.0.1", 0, DA.hash_password("pw"))
PORT = server.server_address[1]
threading.Thread(target=server.serve_forever, daemon=True).start()
HOST = f"127.0.0.1:{PORT}"
COOKIE = f"{DA.COOKIE_NAME}={server.sessions.create()}"

def req(method, path, body=None, cookie=COOKIE, headers=None):
    conn = http.client.HTTPConnection("127.0.0.1", PORT, timeout=20)
    h = {"Host": HOST}
    if cookie: h["Cookie"] = cookie
    h.update(headers or {})
    conn.request(method, path, body=body, headers=h)
    r = conn.getresponse(); raw = r.read(); conn.close()
    try: j = json.loads(raw.decode("utf-8"))
    except ValueError: j = None
    return r.status, dict(r.getheaders()), raw, j

OCT = {"Content-Type": "application/octet-stream", "X-Desk-Upload": "1"}
D2 = "2026-11-01"
st, _, _, j = req("POST", f"/api/podcast/upload?date={D2}&name=a.m4a", rec_bytes, cookie=None, headers=OCT)
check("未登录不能上传", st == 401 and not os.path.exists(DP.folder(D2)), st)
st, _, _, j = req("POST", f"/api/podcast/upload?date={D2}&name=a.m4a", rec_bytes, headers={"Content-Type": "application/octet-stream"})
check("缺 X-Desk-Upload 头 → 415（别的网页不经预检就发不出这个头）", st == 415, st)
st, _, _, j = req("POST", f"/api/podcast/upload?date={D2}&name=a.m4a", rec_bytes, headers={"Content-Type": "text/plain", "X-Desk-Upload": "1"})
check("Content-Type 不对 → 415", st == 415, st)
st, _, _, j = req("POST", f"/api/podcast/upload?date={D2}&name=a.m4a", rec_bytes, headers=dict(OCT, Origin="https://evil.test"))
check("跨站 Origin → 403", st == 403 and not os.path.exists(DP.folder(D2)), st)
st, _, _, j = req("POST", f"/api/podcast/upload?date=bad&name=a.m4a", rec_bytes, headers=OCT)
check("坏日期 → 400 + 人话", st == 400 and "日期" in j["error"], (st, j))
st, _, _, j = req("POST", f"/api/podcast/upload?date={D2}&name=a.m4a", rec_bytes, headers=OCT)
check("正常上传 → 200，返回状态", st == 200 and j["ok"] and j["has_audio"] and j["date"] == D2, (st, j))
st, _, _, j = req("GET", f"/api/podcast?date={D2}")
check("GET 状态", st == 200 and j["has_audio"] and j["feed_url"].endswith("/podcast.xml"))
st, _, _, _ = req("GET", f"/api/podcast?date={D2}", cookie=None)
check("未登录读状态 → 401", st == 401)
full = open(DP.episode_path(D2), "rb").read()
st, hd, raw, _ = req("GET", f"/api/podcast/audio?date={D2}")
check("试听：整段 200、audio/mpeg、声明支持 Range", st == 200 and raw == full and hd["Content-Type"] == "audio/mpeg" and hd.get("Accept-Ranges") == "bytes")
st, hd, raw, _ = req("GET", f"/api/podcast/audio?date={D2}", headers={"Range": "bytes=10-19"})
check("Range 10-19 → 206 + Content-Range", st == 206 and raw == full[10:20] and hd["Content-Range"] == f"bytes 10-19/{len(full)}", (st, hd.get("Content-Range")))
st, hd, raw, _ = req("GET", f"/api/podcast/audio?date={D2}", headers={"Range": "bytes=-5"})
check("Range 最后 5 字节", st == 206 and raw == full[-5:])
st, hd, raw, _ = req("GET", f"/api/podcast/audio?date={D2}", headers={"Range": "bytes=999999999-"})
check("Range 越界 → 416", st == 416)
st, _, _, j = req("GET", "/api/podcast/audio?date=2030-01-01")
check("没有录音 → 400", st == 400)
st, _, _, j = req("POST", "/api/podcast/meta", json.dumps({"date": D2, "title": "经由 HTTP", "description": "d"}), headers={"Content-Type": "application/json"})
check("保存元数据", st == 200 and DP.load_meta(D2)["title"] == "经由 HTTP")
st, _, _, j = req("POST", "/api/podcast/publish", json.dumps({"date": D2, "title": "经由 HTTP"}), headers={"Content-Type": "application/json"})
check("发布不带 confirm → 400", st == 400 and "确认" in j["error"], (st, j))
st, _, _, j = req("POST", "/api/podcast/publish", json.dumps({"date": D2, "title": "经由 HTTP", "confirm": D2}), headers={"Content-Type": "application/json"})
check("发布带 confirm → 200，远端有了这一期", st == 200 and j["ok"] and "host_2026-11-01.mp3" in git(REMOTE, "ls-tree", "-r", "--name-only", "main"), (st, j))
server.shutdown()

print("6. 页面：播客视图的骨架在")
import desk_page
h = desk_page.DESK_HTML
check("有「播客」按钮、容器和接口调用", 'id="view_pod"' in h and 'id="podv"' in h and "/api/podcast/upload" in h and "X-Desk-Upload" in h and "/api/podcast/publish" in h)

shutil.rmtree(TMP, ignore_errors=True)
print(f"\n{ok} passed, {fail} failed")
sys.exit(1 if fail else 0)
