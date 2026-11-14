# -*- coding: utf-8 -*-
"""各平台发布数据（platform_stats.py + 编辑台「数据」页）：数字 / 链接校验、一天的增删改、近 14 天汇总、
保存推到 origin/main（真 git，本地裸仓库；别人抢先推了也能存上；没变化不提交）、HTTP 接口（登录、跨站、坏数据）。
离线：不联网、不需要密钥。"""

import os, sys, json, tempfile, subprocess, threading, http.client, datetime
_HERE = os.path.dirname(os.path.abspath(__file__))
_ROOT = os.path.dirname(_HERE)
sys.path.insert(0, os.path.join(_ROOT, "scripts"))
os.chdir(_ROOT)

TMP = tempfile.mkdtemp(prefix="daily_ai_pstats_")
REMOTE, WORK, OTHER = (os.path.join(TMP, n) for n in ("remote.git", "work", "other"))
for k, v in (("GIT_AUTHOR_NAME", "t"), ("GIT_AUTHOR_EMAIL", "t@example.com"), ("GIT_COMMITTER_NAME", "t"),
             ("GIT_COMMITTER_EMAIL", "t@example.com"), ("DESK_REPO", WORK), ("DESK_DIR", os.path.join(WORK, ".desk")),
             ("DESK_AUTH_FILE", os.path.join(TMP, "auth.json"))):
    os.environ[k] = v

def git(cwd, *a):
    return subprocess.run(["git", "-C", cwd, *a], check=True, capture_output=True, text=True).stdout

subprocess.run(["git", "init", "-q", "--bare", "-b", "main", REMOTE], check=True)
subprocess.run(["git", "init", "-q", "-b", "main", WORK], check=True)
os.makedirs(os.path.join(WORK, "data"))
open(os.path.join(WORK, "data", "keep.txt"), "w").write("x")
git(WORK, "add", "-A"); git(WORK, "commit", "-q", "-m", "init")
git(WORK, "remote", "add", "origin", REMOTE); git(WORK, "push", "-q", "origin", "main")
git(WORK, "fetch", "-q", "origin", "main")

import desk_issues as DI
import platform_stats as PS
import desk_metrics as DM
import desk_auth as DA
import admin as A

ok = fail = 0
def check(name, cond, extra=""):
    global ok, fail
    if cond: ok += 1; print(f"  ✓ {name}")
    else:    fail += 1; print(f"  ✗ {name}  {extra}")
def raises(fn, needle):
    try:
        fn(); return False
    except DI.DeskError as e:
        return needle in str(e)
def remote_stats():
    out = subprocess.run(["git", "-C", REMOTE, "show", f"main:{PS.PATH}"], capture_output=True, text=True)
    return json.loads(out.stdout) if out.returncode == 0 else None

print("1. 一行的校验")
check("数字：空 → 不记；1,234 / 1.2万 / 3k / 千 都认", PS.clean_row("douyin", {"views": "1,234", "likes": "1.2万", "saves": "3k", "comments": "2千", "followers": ""})
      == {"views": 1234, "likes": 12000, "saves": 3000, "comments": 2000})
check("全空 → None（= 删掉这一行）", PS.clean_row("douyin", {"views": "", "links": []}) is None)
check("负数 / 乱写 / 布尔 → 人话错误", raises(lambda: PS.clean_row("douyin", {"views": "-3"}), "播放")
      and raises(lambda: PS.clean_row("douyin", {"likes": "很多"}), "点赞") and raises(lambda: PS.clean_row("douyin", {"posts": True}), "条数"))
check("不认识的平台 → 错误", raises(lambda: PS.clean_row("weibo", {"views": 1}), "不认识"))
check("链接：去重、只认 http(s)、字符串按空白拆", PS.clean_row("bilibili", {"links": "https://b23.tv/a https://b23.tv/a\nhttps://b23.tv/b"})
      == {"links": ["https://b23.tv/a", "https://b23.tv/b"]})
check("超长链接 → 错误（不截断成坏链接）", raises(lambda: PS.clean_row("bilibili", {"links": ["https://e.com/" + "a" * 600]}), "太长"))
check("javascript: 链接 → 错误", raises(lambda: PS.clean_row("bilibili", {"links": ["javascript:alert(1)"]}), "http"))
check("链接超 5 个 → 错误", raises(lambda: PS.clean_row("bilibili", {"links": [f"https://e.com/{i}" for i in range(6)]}), "最多"))

print("2. 一天的增删改")
T0 = __import__("datetime").datetime(2026, 10, 29, 12, tzinfo=__import__("datetime").timezone.utc)
st = PS.apply_rows({}, "2026-10-28", {"douyin": {"posts": 2, "views": 800}, "xiaohongshu": {"views": "", "likes": ""}}, now=T0)
check("只记非空的平台、带更新时间", st["entries"] == {"2026-10-28": {"douyin": {"posts": 2, "views": 800, "updated_at": "2026-10-29T12:00:00+00:00"}}}, st)
T1 = T0.replace(hour=13)
PS.apply_rows(st, "2026-10-28", {"douyin": {"posts": 2, "views": 800}}, now=T1)
check("没变的平台不刷更新时间", st["entries"]["2026-10-28"]["douyin"]["updated_at"] == "2026-10-29T12:00:00+00:00")
PS.apply_rows(st, "2026-10-28", {"bilibili": {"views": 50}}, now=T1)
check("没交的平台不动", set(st["entries"]["2026-10-28"]) == {"douyin", "bilibili"})
PS.apply_rows(st, "2026-10-28", {"douyin": {}, "bilibili": {"views": ""}}, now=T1)
check("全空 → 删掉；一天都空了这一天也删", "2026-10-28" not in st["entries"])
st2 = PS.apply_rows({}, "2026-10-28", {"douyin": {"views": 1}}, now=T0)
check("base 对得上（打开时没有这一行 → None）→ 存", PS.apply_rows(st2, "2026-10-28", {"xiaohongshu": {"views": 2}}, now=T1, base={"xiaohongshu": None})
      ["entries"]["2026-10-28"]["xiaohongshu"]["views"] == 2)
check("base 对不上（别处刚存了这一行）→ 拒绝、提示刷新",
      raises(lambda: PS.apply_rows(st2, "2026-10-28", {"douyin": {"views": 9}}, now=T1, base={"douyin": None}), "刷新")
      and st2["entries"]["2026-10-28"]["douyin"]["views"] == 1)
check("base 是这一行的 updated_at → 能改", PS.apply_rows(st2, "2026-10-28", {"douyin": {"views": 9}}, now=T1,
      base={"douyin": "2026-10-29T12:00:00+00:00"})["entries"]["2026-10-28"]["douyin"]["views"] == 9)
check("没东西可存 / 日期不对 → 错误", raises(lambda: PS.apply_rows({}, "2026-10-28", {}), "没有")
      and raises(lambda: PS.apply_rows({}, "../x", {"douyin": {"views": 1}}), "日期"))

print("3. 汇总（近 14 天）")
st = {"entries": {
    "2026-10-01": {"douyin": {"posts": 9, "views": 99999}},                       # 14 天以外
    "2026-10-20": {"douyin": {"posts": 2, "views": 1000, "likes": 30, "saves": 10, "comments": 10, "followers": 5}},
    "2026-10-27": {"douyin": {"views": 500, "followers": 1}, "bilibili": {"posts": 1, "followers": 2}},
    "2026-10-28": {"douyin": {"posts": 1, "likes": 3}}}}
sm = PS.summary(st, "2026-10-29")
dy = next(p for p in sm["platforms"] if p["platform"] == "douyin")
check("范围：今天往前 14 天", sm["since"] == "2026-10-16" and sm["until"] == "2026-10-29", sm)
check("抖音：3 天、4 条（没填条数按 1 条算）、播放 1500", dy["days"] == 3 and dy["posts"] == 4 and dy["views"] == 1500, dy)
check("每条播放 = 填了播放的天 / 那几天的条数（1500 / 3）", dy["views_per_post"] == 500, dy)
check("互动率只算播放和互动数都填了的天（50 / 1000：10-27 只填了播放，不算进分母）", dy["engagement_rate"] == 0.05, dy)
only_views = PS.summary({"entries": {"2026-10-28": {"x": {"views": 900}}}}, "2026-10-29")["platforms"][-1]
check("只填了播放、没填互动数 → 互动率空着（不是 0%）", only_views["engagement_rate"] is None and only_views["views"] == 900, only_views)
check("涨粉 6、每条涨粉按填了涨粉的天（6 / 3）", dy["followers"] == 6 and dy["followers_per_post"] == 2.0, dy)
bl = next(p for p in sm["platforms"] if p["platform"] == "bilibili")
check("B站：没填播放 → 播放 / 互动率为空，涨粉照算", bl["views"] is None and bl["engagement_rate"] is None and bl["followers"] == 2, bl)
xh = next(p for p in sm["platforms"] if p["platform"] == "xiaohongshu")
check("没数据的平台：0 天、全空", xh["days"] == 0 and xh["views"] is None and xh["followers"] is None, xh)

print("4. 保存推到 origin/main（真 git）")
# 保存后返回的 state 只带近 14 天（以今天为准）：日期写死成 10 月的话，过了两周这段就挂（11-11 起 KeyError）→ 用相对今天的日期
_td = datetime.date.today()
DAY1, DAY0, DAYX = ((_td - datetime.timedelta(days=k)).isoformat() for k in (1, 2, 3))
res = PS.save(DAY1, {"douyin": {"posts": "2", "views": "1.5k"}})
check("推上去了、文件内容对", (remote_stats() or {}).get("entries", {}).get(DAY1, {}).get("douyin", {}).get("views") == 1500, remote_stats())
check("返回最新 state + 人话", res["ok"] and "已保存" in res["message"] and res["entries"][DAY1]["douyin"]["posts"] == 2, res.get("message"))
check("工作区没被碰（不切分支、不写文件）", not os.path.exists(os.path.join(WORK, PS.PATH)) and git(WORK, "status", "--porcelain").strip() == "")
n_commits = git(REMOTE, "rev-list", "--count", "main").strip()
res = PS.save(DAY1, {"douyin": {"posts": 2, "views": 1500}})
check("没变化 → 不提交", git(REMOTE, "rev-list", "--count", "main").strip() == n_commits and "没有变化" in res["message"])
# 别人（日播 CI）在这之间推了一个提交
subprocess.run(["git", "clone", "-q", REMOTE, OTHER], check=True)
open(os.path.join(OTHER, "data", "other.txt"), "w").write("ci")
git(OTHER, "add", "-A"); git(OTHER, "commit", "-q", "-m", "ci"); git(OTHER, "push", "-q", "origin", "main")
PS.save(DAY0, {"bilibili": {"views": 30}})
files = git(REMOTE, "ls-tree", "-r", "--name-only", "main")
check("别人先推了：叠在最新的 main 上（别人的文件还在）、两天都在", "data/other.txt" in files
      and set(remote_stats()["entries"]) == {DAY0, DAY1}, files)
check("坏数据不推：负数 → 错误、远端没变", raises(lambda: PS.save(DAYX, {"douyin": {"views": "-1"}}), "播放")
      and DAYX not in remote_stats()["entries"])
subprocess.run(["git", "-C", OTHER, "pull", "-q", "origin", "main"], check=True)
open(os.path.join(OTHER, PS.PATH), "w").write("{坏")
git(OTHER, "add", "-A"); git(OTHER, "commit", "-q", "-m", "broken"); git(OTHER, "push", "-q", "origin", "main")
check("线上文件坏了 → 不覆盖、提示去修", raises(lambda: PS.save(DAYX, {"douyin": {"views": 1}}), "不是合法 JSON"))
st = PS.state(today=_td.isoformat())
check("state：文件坏了 → ok=False + 人话（数据页其他标签照常）", st["ok"] is False and "JSON" in st["error"])
git(OTHER, "revert", "--no-edit", "HEAD"); git(OTHER, "push", "-q", "origin", "main")
st = PS.state(today=_td.isoformat())
check("state：平台 / 字段 / 近 14 天的行 / 汇总", st["ok"] and [p["key"] for p in st["platforms"]] == PS.platform_keys()
      and set(st["entries"]) == {DAY0, DAY1} and st["summary"]["until"] == _td.isoformat(), st.get("entries"))

print("5. 数据页接口：没有监控快照也能用各平台")
j = DM.load(fetch=False)
check("没有 metrics 分支 → ok=False，但 platform 照样给", j["ok"] is False and j["platform"]["ok"], j.get("error"))
# 别人往 main 推了新数据；远端没有 metrics 分支 → 合并 fetch 失败，也要单独把 main 取下来
subprocess.run(["git", "-C", OTHER, "pull", "-q", "origin", "main"], check=True)
# 日期跟着今天走（以前写死 2026-10-20，11-04 起掉出「近 14 天」，这条就红了）
RECENT = (datetime.date.today() - datetime.timedelta(days=1)).isoformat()
d = json.load(open(os.path.join(OTHER, PS.PATH))); d["entries"][RECENT] = {"x": {"views": 5}}
open(os.path.join(OTHER, PS.PATH), "w").write(json.dumps(d, ensure_ascii=False))
git(OTHER, "commit", "-qam", "x"); git(OTHER, "push", "-q", "origin", "main")
j = DM.load(fetch=True)
check("远端没有 metrics 分支：照样取到 main 上的最新各平台数据", RECENT in j["platform"]["entries"] and "metrics 分支" in j["warning"],
      (list(j["platform"].get("entries", {})), j.get("warning")))

print("6. HTTP：POST /api/metrics/platform")
# 接口返回的汇总是「今天往前 14 天」，所以这一节的日期要跟着今天走。之前写死 2026-10-29，
# 11-12 起它掉出窗口，「返回新汇总」这条从那天起在 CI 里一直红（不是哪次提交弄坏的）。
D6 = (datetime.date.today() - datetime.timedelta(days=7)).isoformat()      # 前面几节用了近 3 天，这里挑一个没用过的
server = A.make_server("127.0.0.1", 0, DA.hash_password("pw"))
PORT = server.server_address[1]
threading.Thread(target=server.serve_forever, daemon=True).start()
COOKIE = f"{DA.COOKIE_NAME}={server.sessions.create()}"
def post(body, cookie=COOKIE, origin=None):
    conn = http.client.HTTPConnection("127.0.0.1", PORT, timeout=60)
    h = {"Host": f"127.0.0.1:{PORT}", "Content-Type": "application/json"}
    if cookie: h["Cookie"] = cookie
    if origin: h["Origin"] = origin
    conn.request("POST", "/api/metrics/platform", body=json.dumps(body), headers=h)
    r = conn.getresponse(); raw = r.read(); conn.close()
    return r.status, json.loads(raw.decode("utf-8"))
st_, j = post({"date": D6, "rows": {"xiaohongshu": {"views": 10}}}, cookie=None)
check("未登录 → 401、没存", st_ == 401 and D6 not in remote_stats()["entries"], st_)
st_, j = post({"date": D6, "rows": {"xiaohongshu": {"views": 10}}}, origin="https://evil.test")
check("跨站 → 403", st_ == 403, st_)
st_, j = post({"date": D6, "rows": {"xiaohongshu": {"views": "abc"}}})
check("坏数据 → 400 + 人话", st_ == 400 and "播放" in j["error"], (st_, j))
st_, j = post({"date": D6, "rows": {"xiaohongshu": {"views": "1.2万", "followers": 3, "links": ["https://xhslink.com/a"]}}})
check("正常 → 200、推上去、返回新汇总", st_ == 200 and j["ok"] and remote_stats()["entries"][D6]["xiaohongshu"]["views"] == 12000
      and next(p for p in j["summary"]["platforms"] if p["platform"] == "xiaohongshu")["followers"] == 3, (st_, j.get("error")))
# 两台设备：手机先存了 10-29 的抖音；电脑页面打开得早（没看到抖音），只改了小红书 → 只交小红书，抖音不受影响
st_, j = post({"date": D6, "rows": {"douyin": {"views": 77}}, "base": {"douyin": None}})
st_, j = post({"date": D6, "rows": {"xiaohongshu": {"views": 11}},
               "base": {"xiaohongshu": remote_stats()["entries"][D6]["xiaohongshu"]["updated_at"]}})
day = remote_stats()["entries"][D6]
check("两台设备各改各的平台：都在", st_ == 200 and day["douyin"]["views"] == 77 and day["xiaohongshu"]["views"] == 11, (st_, day))
st_, j = post({"date": D6, "rows": {"douyin": {"views": 1}}, "base": {"douyin": None}})
check("同一个平台别处刚改过 → 400 + 提示刷新、没覆盖", st_ == 400 and "刷新" in j["error"] and remote_stats()["entries"][D6]["douyin"]["views"] == 77, (st_, j))
server.shutdown()

print(f"\n{ok} passed, {fail} failed")
sys.exit(1 if fail else 0)
