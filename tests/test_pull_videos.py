# -*- coding: utf-8 -*-
"""本机自动拉成片（pull_videos.py）：已传 YouTube、本机没有 → 下载；本机有 / 没出片 → 跳过；
失败记次数，满 MAX_TRIES 不再白拉；--date 指定一期不受次数限制。全部离线，用假的状态 / 下载函数。"""

import os, sys, datetime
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

print(f"\n{ok} passed, {fail} failed")
sys.exit(1 if fail else 0)
