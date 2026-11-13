#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
删 B站重复稿（2026-11-13 起；手动工作流 delete-bilibili.yml 调用）
══════════════════════════════════════════════════════════════════
起因：11-12 重跑新闻视频时分镜表里的 B站记录丢了，横屏和一条竖屏被各重投一遍。

只删「重复稿」，防误删原稿：
  · 要删的 bvid 必须出现在自己账号的稿件列表里（创作中心接口，用 BILIBILI_COOKIES）；
  · 不能是任何一期分镜表 data/video_*.json 里记着的稿（video.bilibili / video.bilibili_shorts）——那些是原稿；
  · 标题必须和某条已记录的稿一样（说明它确实是重复投的）。
三条有一条不满足就不删、报出来。--dry-run 只检查不删。

用法：
  BILIBILI_COOKIES="$(cat cookies.json)" python scripts/delete_bilibili.py BV1HCWd69ExK BV162Wd6QE4U --dry-run
"""

import os
import sys
import json
import glob
import argparse
import urllib.request
import urllib.parse

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
UA = "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/130.0 Safari/537.36"
LIST_URL = "https://member.bilibili.com/x/web/archives"
DELETE_URL = "https://member.bilibili.com/x/web/archive/delete"


def parse_cookies(raw):
    """biliup 的 cookies.json（cookie_info.cookies[{name, value}]）或「k=v; k=v」字符串 → dict。"""
    raw = (raw or "").strip()
    if not raw:
        return {}
    try:
        data = json.loads(raw)
    except ValueError:
        return dict(p.strip().split("=", 1) for p in raw.split(";") if "=" in p)
    items = ((data.get("cookie_info") or {}).get("cookies") or data.get("cookies") or []) if isinstance(data, dict) else data
    return {c["name"]: c["value"] for c in items if isinstance(c, dict) and "name" in c}


def recorded(data_dir):
    """所有分镜表里记着的 B站稿：{bvid: title}。"""
    out = {}
    for p in glob.glob(os.path.join(data_dir, "video_*.json")):
        try:
            v = (json.load(open(p, encoding="utf-8")).get("video") or {})
        except (OSError, ValueError):
            continue
        recs = [v.get("bilibili") or {}] + list((v.get("bilibili_shorts") or {}).values())
        for r in recs:
            if isinstance(r, dict) and r.get("bvid"):
                out[r["bvid"]] = r.get("title") or ""
    return out


def check(targets, mine, rec):
    """→ (可删 [(bvid, aid, title)], 不删 [(bvid, 原因)])。mine = 账号稿件 {bvid: (aid, title)}。"""
    ok, bad = [], []
    titles = set(rec.values())
    for b in targets:
        if b in rec:
            bad.append((b, "分镜表里记着它，是原稿，不删"))
        elif b not in mine:
            bad.append((b, "账号稿件列表里找不到（已删 / 不是这个账号的）"))
        elif mine[b][1] not in titles:
            bad.append((b, f"标题「{mine[b][1]}」和已记录的稿都对不上，不像重复稿"))
        else:
            ok.append((b, mine[b][0], mine[b][1]))
    return ok, bad


def _req(url, cookies, data=None):
    hdr = {"User-Agent": UA, "Referer": "https://member.bilibili.com/platform/upload-manager/article",
           "Cookie": "; ".join(f"{k}={v}" for k, v in cookies.items())}
    body = urllib.parse.urlencode(data).encode() if data is not None else None
    with urllib.request.urlopen(urllib.request.Request(url, data=body, headers=hdr), timeout=30) as r:
        return json.loads(r.read().decode("utf-8"))


def my_archives(cookies, pages=3):
    out = {}
    for pn in range(1, pages + 1):
        q = urllib.parse.urlencode({"status": "is_pubing,pubed,not_pubed", "pn": pn, "ps": 20})
        j = _req(f"{LIST_URL}?{q}", cookies)
        if j.get("code") != 0:
            raise RuntimeError(f"拉稿件列表失败：code={j.get('code')} {j.get('message')}")
        arcs = (j.get("data") or {}).get("arc_audits") or []
        for a in arcs:
            arc = a.get("Archive") or a.get("archive") or {}
            if arc.get("bvid"):
                out[arc["bvid"]] = (arc.get("aid"), arc.get("title") or "")
        if len(arcs) < 20:
            break
    return out


def main(argv=None):
    ap = argparse.ArgumentParser(description="删 B站重复稿（只删分镜表里没记着、标题和已记录稿相同的）")
    ap.add_argument("bvids", nargs="+")
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args(argv)
    cookies = parse_cookies(os.environ.get("BILIBILI_COOKIES"))
    if not cookies.get("SESSDATA") or not cookies.get("bili_jct"):
        print("没有可用的 BILIBILI_COOKIES（缺 SESSDATA / bili_jct）。", file=sys.stderr)
        return 1
    mine = my_archives(cookies)
    ok, bad = check(args.bvids, mine, recorded(os.path.join(ROOT, "data")))
    for b, why in bad:
        print(f"✗ {b}：{why}")
    fail = bool(bad)
    for b, aid, title in ok:
        if args.dry_run:
            print(f"[dry-run] 会删 {b}（aid {aid}）：{title}")
            continue
        j = _req(DELETE_URL, cookies, {"aid": aid, "csrf": cookies["bili_jct"]})
        if j.get("code") == 0:
            print(f"✅ 已删 {b}：{title}")
        else:
            fail = True
            print(f"✗ 删 {b} 失败：code={j.get('code')} {j.get('message')}（可能要人机验证，去稿件管理手动删）")
    return 1 if fail else 0


if __name__ == "__main__":
    sys.exit(main())
