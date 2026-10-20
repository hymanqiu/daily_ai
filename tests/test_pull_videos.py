# -*- coding: utf-8 -*-
"""本机自动拉成片（pull_videos.py）：已传 YouTube、本机没有 → 下载；本机有 / 没出片 → 跳过；
失败记次数，满 MAX_TRIES 不再白拉；--date 指定一期不受次数限制。素材包同理、次数和 mp4 分开记；
旧版扁平状态文件能读；--no-pack / DAILYAI_PULL_PACK=0 关掉素材包。全部离线，用假的状态 / 下载函数。"""

import os, sys, json, datetime, tempfile
_HERE = os.path.dirname(os.path.abspath(__file__))
_ROOT = os.path.dirname(_HERE)
sys.path.insert(0, os.path.join(_ROOT, "scripts"))
os.chdir(_ROOT)

import pull_videos as P
import desk_issues as DI

ok = fail = 0
def check(name, cond, extra=""):
    global ok, fail
    if cond: ok += 1; print(f"  ✓ {name}")
    else:    fail += 1; print(f"  ✗ {name}  {extra}")

STATES = {"2026-10-19": {"youtube": "https://youtu.be/a", "local": False},
          "2026-10-18": {"youtube": "https://youtu.be/b", "local": True},
          "2026-10-17": {"youtube": "", "local": False}}
got = []
def fake_state(d):
    return STATES[d]
def fake_download(d):
    got.append(d)
    return f"/x/{d}.mp4"
def broken_download(d):
    got.append(d)
    raise DI.DeskError("没有产物")

print("1. 该拉才拉")
st = {}
res = P.pull(list(STATES), video_state=fake_state, download_video=fake_download, state=st, log=lambda m: None)
check("已传 YouTube、本机没有 → 下载；本机有 → 跳过；没出片 → 跳过",
      res == {"2026-10-19": "ok", "2026-10-18": "local", "2026-10-17": "no-video"} and got == ["2026-10-19"], res)

print("2. 失败记次数，满了不再拉；--date 强制")
got.clear(); st = {}
for _ in range(P.MAX_TRIES):
    P.pull(["2026-10-19"], video_state=fake_state, download_video=broken_download, state=st, log=lambda m: None)
check("连续失败计数", st == {"2026-10-19": P.MAX_TRIES} and len(got) == P.MAX_TRIES, st)
res = P.pull(["2026-10-19"], video_state=fake_state, download_video=broken_download, state=st, log=lambda m: None)
check("满次数后不再白拉", res["2026-10-19"] == "gave-up" and len(got) == P.MAX_TRIES)
res = P.pull(["2026-10-19"], force=True, video_state=fake_state, download_video=fake_download, state=st, log=lambda m: None)
check("指定日期强制拉，成功后清掉计数", res["2026-10-19"] == "ok" and "2026-10-19" not in st)

print("3. 日期范围")
check("最近 3 天含今天、倒序", P.recent_dates(3, today=datetime.date(2026, 10, 19)) == ["2026-10-19", "2026-10-18", "2026-10-17"])

print("4. 素材包：本机有跳过、线上没有不拉、失败分开记次数")
PSTATES = {"2026-10-19": {"youtube": "https://youtu.be/a", "pack_remote": True},
           "2026-10-18": {"youtube": "https://youtu.be/b", "pack_remote": True},
           "2026-10-17": {"youtube": "", "pack_remote": False}}
LOCAL = {"2026-10-18"}
packs = []
def fake_pack(d):
    packs.append(d)
    LOCAL.add(d)
    return f"/x/{d}/narration.mp3"
def broken_pack(d):
    packs.append(d)
    raise DI.DeskError("产物过期")
kw = dict(video_state=PSTATES.__getitem__, pack_local_ok=lambda d: d in LOCAL, log=lambda m: None)
pst = {}
res = P.pull_packs(list(PSTATES), download_pack=fake_pack, state=pst, **kw)
check("没有 → 下载；本机有 → 跳过；没分镜时间轴 → 跳过",
      res == {"2026-10-19": "ok", "2026-10-18": "local", "2026-10-17": "no-pack"} and packs == ["2026-10-19"], res)
LOCAL.discard("2026-10-19"); packs.clear()
vst = {}; pst = {}
for _ in range(P.MAX_TRIES):
    P.pull_packs(["2026-10-19"], download_pack=broken_pack, state=pst, **kw)
check("素材包失败计数只记在素材包这边", pst == {"2026-10-19": P.MAX_TRIES} and vst == {} and len(packs) == P.MAX_TRIES, pst)
res = P.pull_packs(["2026-10-19"], download_pack=broken_pack, state=pst, **kw)
check("满次数后不再白拉（过期产物不会每小时重拉）", res["2026-10-19"] == "gave-up" and len(packs) == P.MAX_TRIES)
got.clear()
res = P.pull(["2026-10-19"], video_state=fake_state, download_video=fake_download, state=vst, log=lambda m: None)
check("素材包放弃了不影响 mp4", res["2026-10-19"] == "ok" and got == ["2026-10-19"])
res = P.pull_packs(["2026-10-19"], force=True, download_pack=fake_pack, state=pst, **kw)
check("指定日期强制拉素材包，成功后清掉计数", res["2026-10-19"] == "ok" and pst == {})

print("5. 状态文件：新旧格式")
tmp = tempfile.mkdtemp()
os.environ["DESK_DIR"] = tmp
with open(os.path.join(tmp, "video_pull.json"), "w", encoding="utf-8") as f:
    json.dump({"2026-10-18": 2}, f)
st = P.load_state()
check("旧版扁平文件 → 归到 video", st == {"video": {"2026-10-18": 2}, "pack": {}}, st)
st["pack"]["2026-10-19"] = 1
P.save_state(st)
check("存了再读一致", P.load_state() == {"video": {"2026-10-18": 2}, "pack": {"2026-10-19": 1}})
os.remove(os.path.join(tmp, "video_pull.json"))
check("没有文件 → 空", P.load_state() == {"video": {}, "pack": {}})

print("6. 素材包开关")
os.environ["DAILYAI_PULL_PACK"] = "1"
check("默认拉", P.packs_enabled() is True)
check("--no-pack 关掉", P.packs_enabled(no_pack=True) is False)
os.environ["DAILYAI_PULL_PACK"] = "0"
check("DAILYAI_PULL_PACK=0 关掉", P.packs_enabled() is False)
del os.environ["DAILYAI_PULL_PACK"]

import inspect
check("默认用 pack_fresh 判断本机素材包（CI 重跑过的旧包要重新拉）", "DI.pack_fresh" in inspect.getsource(P.pull_packs))

print(f"\n{ok} passed, {fail} failed")
sys.exit(1 if fail else 0)
