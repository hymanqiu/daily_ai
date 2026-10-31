# -*- coding: utf-8 -*-
"""各平台数据自动填（auto_stats.py）：B站公开接口 / YouTube videos.list 解析、横竖屏加总、还没公开的跳过、
手填不覆盖、自动行可刷新、编辑台改过一次就变手填、按发布时间挑期次、写文件。全部离线：网络请求是假的。"""

import os, sys, json, tempfile, datetime
_HERE = os.path.dirname(os.path.abspath(__file__))
_ROOT = os.path.dirname(_HERE)
sys.path.insert(0, os.path.join(_ROOT, "scripts"))
os.chdir(_ROOT)

TMP = tempfile.mkdtemp(prefix="daily_ai_autostats_")
os.environ["DAILY_AI_DATA_DIR"] = TMP
import auto_stats as AS
import platform_stats as PS
check_default_off = AS.BILI_AUTO is False and "AUTO_STATS_BILIBILI" not in os.environ
AS.BILI_AUTO = True                                  # 下面测 B站这部分的解析和加总（线上默认关掉，见最后）
_real_collect, _real_followers = AS.collect, AS.followers     # 后面写文件那段会换成假的；第 9 段要用真的

ok = fail = 0
def check(name, cond, extra=""):
    global ok, fail
    if cond: ok += 1; print(f"  ✓ {name}")
    else:    fail += 1; print(f"  ✗ {name}  {extra}")

BILI = {"BV1H": {"code": 0, "data": {"owner": {"mid": 777}, "stat": {"view": 1000, "like": 50, "favorite": 20, "reply": 7, "coin": 3}}},
        "BV1S1": {"code": 0, "data": {"stat": {"view": 300, "like": 10, "favorite": 2, "reply": 1}}},
        "BV1S2": {"code": 62002, "message": "稿件不可见"},
        "BVRISK": {"code": -352, "message": "风控校验失败"}}
YT = {"items": [{"id": "yt1", "snippet": {"channelId": "UCme"}, "statistics": {"viewCount": "500", "likeCount": "40", "commentCount": "3"}},
                {"id": "sh1", "statistics": {"viewCount": "800", "likeCount": "60"}}]}
calls = []
FOLLOW = {"bili": 100, "yt": 1000}
def fake_get(url, headers=None, timeout=20):
    calls.append((url, headers))
    if "relation/stat" in url:
        return {"code": 0, "data": {"follower": FOLLOW["bili"]}}
    if "/channels?" in url:
        return {"items": [{"statistics": {"subscriberCount": str(FOLLOW["yt"])}}]}
    if "bilibili" in url:
        b = url.rsplit("=", 1)[1]
        if b == "BOOM":
            raise OSError("timeout")
        return BILI[b]
    return YT

SL = {"date": "2026-10-29", "video": {
    "youtube": {"id": "yt1"}, "shorts": {"s1": {"id": "sh1"}, "s2": {"id": "gone"}},
    "bilibili": {"bvid": "BV1H"}, "bilibili_shorts": {"s1": {"bvid": "BV1S1"}, "s2": {"bvid": "BV1S2"}}}}

print("1. 解析")
check("B站：播放 / 点赞 / 收藏 / 评论 + UP 主 id", AS.bili_stat("BV1H", get=fake_get) == {"views": 1000, "likes": 50, "saves": 20, "comments": 7, "mid": 777})
check("B站请求带浏览器 UA 和 Referer", calls[-1][1] == {"Referer": "https://www.bilibili.com/"})
check("B站：稿件不可见（还没公开）→ None", AS.bili_stat("BV1S2", get=fake_get) is None)
try:
    AS.bili_stat("BVRISK", get=fake_get); check("风控 -352 → 报错带原因", False)
except ValueError as e:
    check("风控 -352 → 报错带原因（不当成审核中）", "-352" in str(e) and "风控" in str(e), str(e))
logs_r = []
AS.collect({"video": {"bilibili": {"bvid": "BVRISK"}}}, get=fake_get, log=logs_r.append)
check("collect 里风控那条写进日志、带原因", any("-352" in l for l in logs_r), logs_r)
ys = AS.youtube_stats(["yt1", "sh1", "gone"], "KEY", get=fake_get)
check("YouTube：数字是字符串 → int；没有的字段为空；查不到的 id 不在结果里",
      ys == {"yt1": {"views": 500, "likes": 40, "comments": 3, "channel": "UCme"}, "sh1": {"views": 800, "likes": 60, "comments": None, "channel": None}}, ys)
check("YouTube 一次请求带上所有 id 和 key", "id=yt1,sh1,gone" in calls[-1][0] and "key=KEY" in calls[-1][0], calls[-1][0])
check("视频号：横屏在前，竖屏 / Shorts 跟着", AS.video_ids(SL) == {"bilibili": ["BV1H", "BV1S1", "BV1S2"], "youtube": ["yt1", "sh1", "gone"]})

print("2. 一期加总")
logs = []
rows = AS.collect(SL, yt_key="KEY", get=fake_get, log=logs.append)
check("B站：两条加起来（没公开那条跳过），条数 = 抓到的条数", rows["bilibili"] == {"posts": 2, "views": 1300, "likes": 60, "saves": 22, "comments": 8}, rows)
check("YouTube：两条加起来；评论只算拿得到的；没有收藏", rows["youtube"] == {"posts": 2, "views": 1300, "likes": 100, "comments": 3}, rows)
check("没公开的那条写进日志", any("BV1S2" in l for l in logs), logs)
rows = AS.collect(SL, yt_key="", get=fake_get, log=logs.append)
check("没配 YOUTUBE_API_KEY → 只填 B站、日志里说清楚", "youtube" not in rows and "bilibili" in rows and any("YOUTUBE_API_KEY" in l for l in logs))
rows = AS.collect({"video": {"bilibili": {"bvid": "BOOM"}}}, get=fake_get, log=logs.append)
check("接口出错 → 跳过、不抛异常", rows == {} and any("BOOM" in l for l in logs))
check("老期次没有 bvid → 什么都不填", AS.collect({"video": {"bilibili": {"submitted_at": "x"}}}, get=fake_get, log=lambda m: None) == {})

print("3. 写进 platform_stats：手填不覆盖")
T0 = datetime.datetime(2026, 10, 30, 21, 30, tzinfo=datetime.timezone.utc)
stats = {"entries": {"2026-10-29": {"bilibili": {"views": 5, "updated_at": "x"}}}}
ch = AS.merge(stats, "2026-10-29", {"bilibili": {"posts": 1, "views": 999}, "youtube": {"posts": 2, "views": 1300}}, now=T0)
day = stats["entries"]["2026-10-29"]
check("手填的 B站不动；YouTube 新写、带 source=auto", ch == ["youtube"] and day["bilibili"]["views"] == 5
      and day["youtube"] == {"posts": 2, "views": 1300, "source": "auto", "updated_at": T0.isoformat(timespec="seconds")}, day)
ch = AS.merge(stats, "2026-10-29", {"youtube": {"posts": 2, "views": 1500}}, now=T0)
check("自动行可以刷新", ch == ["youtube"] and day["youtube"]["views"] == 1500)
ch = AS.merge(stats, "2026-10-29", {"youtube": {"posts": 2, "views": 1500}}, now=T0.replace(hour=22))
check("数字没变 → 不改、不刷更新时间", ch == [] and day["youtube"]["updated_at"] == T0.isoformat(timespec="seconds"))
PS.apply_rows(stats, "2026-10-29", {"youtube": {"posts": 2, "views": 1500, "followers": 4}}, now=T0)
day = stats["entries"]["2026-10-29"]                     # apply_rows 换了一个新的 dict
check("编辑台改过一次（补了涨粉）→ 去掉 source，变成手填", "source" not in day["youtube"] and day["youtube"]["followers"] == 4, day["youtube"])
ch = AS.merge(stats, "2026-10-29", {"youtube": {"posts": 2, "views": 9999}}, now=T0)
check("变成手填之后自动不再覆盖", ch == [] and stats["entries"]["2026-10-29"]["youtube"]["views"] == 1500)
st2 = {"entries": {}}
AS.merge(st2, "2026-10-28", {}, now=T0)
check("什么都没抓到 → 不留空的一天", st2["entries"] == {})

print("3b. 涨粉：每晚一次粉丝总数快照，和约一天前那次相减")
found = {}
AS.collect(SL, yt_key="KEY", get=fake_get, log=lambda m: None, found=found)
check("从稿件里认出 B站 UP 主 id、YouTube 频道 id", found == {"bilibili": 777, "youtube": "UCme"}, found)
st = {"entries": {}}
T = T0.timestamp()
g = AS.followers(st, found, yt_key="KEY", get=fake_get, now=T, log=lambda m: None)
check("第一次：只记快照、不算涨粉", g == {} and st["follower_totals"]["bilibili"]["snaps"][-1][1] == 100
      and st["follower_totals"]["youtube"]["account"] == "UCme")
FOLLOW.update(bili=108, yt=990)
g = AS.followers(st, {}, yt_key="KEY", get=fake_get, now=T + 24 * 3600, log=lambda m: None)
check("隔 24 小时：涨粉 = 差值（掉粉是负数）；没有当天期次也能用上次记下的账号 id", g == {"bilibili": 8, "youtube": -10}, g)
g = AS.followers(st, {}, yt_key="KEY", get=fake_get, now=T + 26 * 3600, log=lambda m: None)
check("6 小时内重跑：不记新快照、不算涨粉", g == {} and len(st["follower_totals"]["bilibili"]["snaps"]) == 2)
FOLLOW.update(bili=130)
g = AS.followers(st, {}, yt_key="KEY", get=fake_get, now=T + 24 * 3600 * 3, log=lambda m: None)
check("隔两天：记快照但不算（不是一天的涨粉）", g == {} and len(st["follower_totals"]["bilibili"]["snaps"]) == 3)
st2 = {"entries": {}}
AS.followers(st2, found, yt_key="", get=fake_get, now=T, log=lambda m: None)
check("没配 YouTube key → 不记 YouTube 快照", "youtube" not in st2["follower_totals"] and "bilibili" in st2["follower_totals"])
stx = {"entries": {"2026-10-29": {"bilibili": {"posts": 2, "views": 100, "followers": 8, "source": "auto", "updated_at": "x"}}}}
AS.merge(stx, "2026-10-29", {"bilibili": {"posts": 2, "views": 150}}, now=T0)
check("同一晚重跑（这次没算出涨粉）：刷新播放、保留第一次算好的涨粉", stx["entries"]["2026-10-29"]["bilibili"]["views"] == 150
      and stx["entries"]["2026-10-29"]["bilibili"]["followers"] == 8, stx)
check("掉粉写得进去（涨粉允许负数）", PS.clean_row("bilibili", {"followers": -3}) == {"followers": -3})

print("4. 挑期次（发布 20～48 小时）")
now = T0.timestamp()
for d, h in (("2026-10-26", 100), ("2026-10-28", 53), ("2026-10-29", 29), ("2026-10-30", 5)):
    json.dump({"date": d, "video": {"rendered_at": (T0 - datetime.timedelta(hours=h)).isoformat()}},
              open(os.path.join(TMP, f"video_{d}.json"), "w"))
check("只挑发布约 29 小时的那一期（太新 / 太旧都不挑）", AS.pick_dates(TMP, now=now) == ["2026-10-29"], AS.pick_dates(TMP, now=now))

print("5. main：写文件、手填文件坏了不覆盖")
json.dump(SL, open(os.path.join(TMP, "video_2026-10-29.json"), "w"))
AS.collect = lambda sl, yt_key=None, get=None, log=print, found=None: {"bilibili": {"posts": 1, "views": 42}}
AS.followers = lambda stats, found, yt_key=None, get=None, now=None, log=print: {"bilibili": 5}
AS.main(["--date", "2026-10-29"])
saved = json.load(open(AS.STATS_PATH))
check("写进 data/platform_stats.json（格式和编辑台一样：indent=1 + 换行）", saved["entries"]["2026-10-29"]["bilibili"]["views"] == 42
      and open(AS.STATS_PATH).read() == json.dumps(saved, ensure_ascii=False, indent=1) + "\n")
_pick = AS.pick_dates
AS.pick_dates = lambda data_dir, now=None: ["2026-10-29"]
os.remove(AS.STATS_PATH); AS.main([])
check("按时间挑出来的那一期：涨粉记给它", json.load(open(AS.STATS_PATH))["entries"]["2026-10-29"]["bilibili"]["followers"] == 5)
os.remove(AS.STATS_PATH); AS.main(["--date", "2026-10-29"])
check("--date 手动补填：今天的涨粉不记给它", "followers" not in json.load(open(AS.STATS_PATH))["entries"]["2026-10-29"]["bilibili"])
AS.pick_dates = _pick
AS.main(["--date", "2026-10-29", "--dry-run"])
check("dry-run 不写", json.load(open(AS.STATS_PATH)) == saved)
open(AS.STATS_PATH, "w").write("{坏")
AS.main(["--date", "2026-10-29"])
check("文件坏了 → 不覆盖", open(AS.STATS_PATH).read() == "{坏")

print("9. B站默认关掉（不带登录一律 412，改手填）")
check("没设 AUTO_STATS_BILIBILI → 默认不请求 B站", check_default_off)
AS.BILI_AUTO = False
calls = []
rows = _real_collect(SL, yt_key="KEY", get=lambda u, h=None: calls.append(u) or fake_get(u, h), log=lambda m: None)
check("关掉时：B站一个请求都不发、没有 B站那一行；YouTube 照常", not any("bilibili" in str(u) for u in calls) and "bilibili" not in rows and "youtube" in rows, (calls, rows))
calls.clear()
_real_followers({"follower_totals": {"bilibili": {"account": 777, "snaps": []}}}, {"bilibili": 777}, yt_key="", get=lambda u, h=None: calls.append(u) or fake_get(u, h), log=lambda m: None)
check("关掉时：也不查 B站粉丝数", not calls, calls)
wf = open(os.path.join(_ROOT, ".github", "workflows", "metrics.yml"), encoding="utf-8").read()
check("metrics.yml 没有打开 B站自动填", "AUTO_STATS_BILIBILI" not in wf)

print(f"\n{ok} passed, {fail} failed")
sys.exit(1 if fail else 0)
