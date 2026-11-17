#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
财经视频 · 真实画面素材库：检索 → 下载 → 拆成独立镜头 → 登记出处；同一个镜头全片只用一次
══════════════════════════════════════════════════════════════════════════
成片一半以上的画面应该是真实的新闻 / 发布会 / 工厂实拍，图表也垫在实拍上。这个脚本管素材：

  search   在 Wikimedia Commons 搜视频（授权清楚、可商用的居多），列出标题 / 时长 / 授权 / 作者，不下载
  add      把一段素材收进库：本地文件、直链，或交给 yt-dlp 的网页地址（发布会 / 新闻频道；--cookies 传登录态）。
           必须写明出处（--source-url）和授权（--license）；--credit 是画面右下角的署名
  split    用 ffmpeg 场景检测把素材拆成独立镜头（每个 2.5～8 秒），统一转成 1920×1080 / 30fps / 无音轨，
           存到 footage/shots/，并在 footage/library.json 里登记
  list     列出镜头和占用情况；--storyboard 给分镜表时，标出哪些镜头已经被哪个场景用了

素材库：output/finvideo/<slug>/footage/library.json
  {"sources": [{"id", "file", "source_url", "license", "credit", "title"}],
   "shots":   [{"id": "<素材id>_003", "file": "footage/shots/<素材id>_003.mp4", "dur": 5.2, "source": "<素材id>",
                "source_url", "license", "credit", "thumb"}]}
分镜表里这样引用：  "footage": {"shotId": "<素材id>_003"}
同一个 shotId 出现两次，scripts/fin_video.py lint 直接报错（手册：同一个镜头全片只用一次）。

版权提醒：别人的新闻 / 发布会画面有版权。优先用授权清楚的来源（Wikimedia Commons、政府机构公有领域视频、
公司新闻室提供给媒体的 B-roll、Pexels 这类免版税素材）；其它来源由你判断能不能用，并把出处如实写进 --source-url。

用法：
  python scripts/fin_footage.py search "semiconductor factory" --slug <slug> --limit 12
  python scripts/fin_footage.py add <文件 / 直链 / 网页地址> --slug <slug> --id tsmc_fab --source-url <出处> --license "CC BY-SA 4.0" --credit "作者 / Wikimedia Commons"
  python scripts/fin_footage.py split tsmc_fab --slug <slug>
  python scripts/fin_footage.py list --slug <slug> --storyboard data/finvideo/<slug>/storyboard.json
  add 还可以带 --title（素材标题，备忘用）和 --cookies（yt-dlp 的登录态文件）。
"""

import os
import re
import sys
import json
import shutil
import argparse
import subprocess
import urllib.parse
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import fin_video as FV  # noqa: E402

UA = "Mozilla/5.0 (X11; Linux x86_64) finvideo/0.1"
MIN_SHOT, MAX_SHOT = 2.5, 8.0
SCENE_TH = 0.3
W, H, FPS = 1920, 1080, 30
MEDIA_EXT = (".mp4", ".mov", ".webm", ".mkv", ".m4v", ".ogv")


def lib_dir(slug):
    d = os.path.join(FV.OUT_BASE, slug, "footage")
    os.makedirs(os.path.join(d, "raw"), exist_ok=True)
    os.makedirs(os.path.join(d, "shots"), exist_ok=True)
    return d


def load_lib(slug):
    p = os.path.join(lib_dir(slug), "library.json")
    return FV.load(p) if os.path.exists(p) else {"sources": [], "shots": []}


def save_lib(slug, lib):
    FV.save(os.path.join(lib_dir(slug), "library.json"), lib)


# ─────────────────────────────────────────────────────────
# search：Wikimedia Commons
# ─────────────────────────────────────────────────────────
def commons_search(query, limit=12):
    q = urllib.parse.urlencode({
        "action": "query", "format": "json", "generator": "search", "gsrsearch": f"filetype:video {query}", "gsrnamespace": 6,
        "gsrlimit": limit, "prop": "imageinfo", "iiprop": "url|size|extmetadata|mediatype",
        "iiextmetadatafilter": "LicenseShortName|Artist|ImageDescription"})
    req = urllib.request.Request("https://commons.wikimedia.org/w/api.php?" + q, headers={"User-Agent": UA})
    with urllib.request.urlopen(req, timeout=30) as r:
        return parse_commons(json.loads(r.read().decode("utf-8")))


def parse_commons(j):
    out = []
    for page in ((j.get("query") or {}).get("pages") or {}).values():
        info = (page.get("imageinfo") or [{}])[0]
        meta = info.get("extmetadata") or {}
        strip = lambda s: re.sub(r"<[^>]+>", "", s or "").strip()        # noqa: E731
        out.append({"title": page.get("title", ""), "url": info.get("url"), "page": info.get("descriptionurl"),
                    "width": info.get("width"), "height": info.get("height"), "duration": info.get("duration"),
                    "license": strip((meta.get("LicenseShortName") or {}).get("value")),
                    "artist": strip((meta.get("Artist") or {}).get("value"))[:80]})
    return sorted(out, key=lambda x: -(x.get("height") or 0))


# ─────────────────────────────────────────────────────────
# add：收一段素材
# ─────────────────────────────────────────────────────────
def fetch_media(src, dest_base, cookies=None, run=subprocess.run):
    """本地文件 → 复制；直链（地址以视频扩展名结尾）→ 下载；其它网页地址 → yt-dlp。返回落地的文件路径。"""
    if os.path.exists(src):
        dest = dest_base + os.path.splitext(src)[1].lower()
        shutil.copyfile(src, dest)
        return dest
    path = urllib.parse.urlparse(src).path.lower()
    if path.endswith(MEDIA_EXT):
        dest = dest_base + os.path.splitext(path)[1]
        req = urllib.request.Request(src, headers={"User-Agent": UA})
        with urllib.request.urlopen(req, timeout=120) as r, open(dest, "wb") as f:
            shutil.copyfileobj(r, f)
        return dest
    if not shutil.which("yt-dlp"):
        raise SystemExit("这个地址要用 yt-dlp 下载，但没装（pip install yt-dlp）")
    cmd = ["yt-dlp", "--no-warnings", "-f", "bv*[height<=1080][ext=mp4]/bv*[height<=1080]/b", "-o", dest_base + ".%(ext)s", src]
    if cookies:
        cmd[1:1] = ["--cookies", cookies]
    r = run(cmd, capture_output=True, text=True)
    if r.returncode != 0:
        raise SystemExit("yt-dlp 下载失败：" + (r.stderr or r.stdout or "")[-400:])
    hits = [p for p in (dest_base + e for e in MEDIA_EXT) if os.path.exists(p)]
    if not hits:
        raise SystemExit("yt-dlp 没有产出视频文件")
    return hits[0]


def add_source(slug, src, id_, source_url, license_, credit, title="", cookies=None):
    if not re.fullmatch(r"[a-z0-9_]+", id_):
        raise SystemExit("--id 只用小写字母、数字、下划线")
    lib = load_lib(slug)
    if any(s["id"] == id_ for s in lib["sources"]):
        raise SystemExit(f"素材 {id_} 已经在库里了")
    d = lib_dir(slug)
    path = fetch_media(src, os.path.join(d, "raw", id_), cookies)
    lib["sources"].append({"id": id_, "file": os.path.relpath(path, os.path.dirname(d)), "source_url": source_url, "license": license_,
                           "credit": credit, "title": title, "duration": round(FV.ffprobe_dur(path), 2)})
    save_lib(slug, lib)
    return path


# ─────────────────────────────────────────────────────────
# split：拆成独立镜头
# ─────────────────────────────────────────────────────────
def detect_cuts(path, run=subprocess.run):
    """ffmpeg 场景检测 → 切点（秒）。"""
    r = run(["ffmpeg", "-hide_banner", "-nostats", "-i", path, "-vf", f"select='gt(scene,{SCENE_TH})',showinfo", "-an", "-f", "null", "-"],
            capture_output=True, text=True)
    return sorted(float(x) for x in re.findall(r"pts_time:([\d.]+)", r.stderr))


def plan_shots(cuts, duration):
    """切点 → [(起点, 时长)]：短于 MIN_SHOT 的镜头丢掉，长于 MAX_SHOT 的均分成几段（每段仍是独立镜头号）。"""
    edges = [0.0] + [c for c in cuts if 0.0 < c < duration] + [duration]
    shots = []
    for a, b in zip(edges, edges[1:]):
        a, b = a + 0.08, b - 0.08                     # 切点两边各让 0.08 秒，避开转场帧
        length = b - a
        if length < MIN_SHOT:
            continue
        n = max(1, int(-(-length // MAX_SHOT)))       # 向上取整
        piece = length / n
        if piece < MIN_SHOT:
            n, piece = 1, min(length, MAX_SHOT)
        shots += [(round(a + i * piece, 3), round(piece, 3)) for i in range(n)]
    return shots


def split_source(slug, id_, run=subprocess.run):
    lib = load_lib(slug)
    src = next((s for s in lib["sources"] if s["id"] == id_), None)
    if not src:
        raise SystemExit(f"素材库里没有 {id_}（先 add）")
    d = lib_dir(slug)
    path = os.path.join(os.path.dirname(d), src["file"])
    plan = plan_shots(detect_cuts(path, run), FV.ffprobe_dur(path))
    lib["shots"] = [s for s in lib["shots"] if s.get("source") != id_]
    vf = f"scale={W}:{H}:force_original_aspect_ratio=increase,crop={W}:{H},fps={FPS},format=yuv420p"
    for i, (start, dur) in enumerate(plan, 1):
        sid = f"{id_}_{i:03d}"
        out = os.path.join(d, "shots", sid + ".mp4")
        thumb = os.path.join(d, "shots", sid + ".jpg")
        run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-ss", f"{start}", "-i", path, "-t", f"{dur}", "-an",
             "-vf", vf, "-c:v", "libx264", "-preset", "fast", "-crf", "18", out], check=True)
        run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-ss", f"{dur / 2}", "-i", out, "-frames:v", "1", "-vf", "scale=480:-2", thumb])
        lib["shots"].append({"id": sid, "file": os.path.relpath(out, os.path.dirname(d)), "dur": dur, "source": id_,
                             "source_url": src["source_url"], "license": src["license"], "credit": src["credit"],
                             "thumb": os.path.relpath(thumb, os.path.dirname(d))})
    save_lib(slug, lib)
    return [s for s in lib["shots"] if s["source"] == id_]


def usage(lib, sb=None):
    """{shotId: 用它的场景 id}"""
    used = {}
    for s in (sb or {}).get("scenes") or []:
        sid = (s.get("footage") or {}).get("shotId")
        if sid:
            used.setdefault(sid, []).append(s["id"])
    return used


def main(argv=None):
    ap = argparse.ArgumentParser(description="财经视频真实画面素材库")
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("search"); p.add_argument("query"); p.add_argument("--slug"); p.add_argument("--limit", type=int, default=12)
    p = sub.add_parser("add"); p.add_argument("src"); p.add_argument("--slug", required=True); p.add_argument("--id", required=True)
    p.add_argument("--source-url", required=True); p.add_argument("--license", required=True); p.add_argument("--credit", required=True)
    p.add_argument("--title", default=""); p.add_argument("--cookies")
    p = sub.add_parser("split"); p.add_argument("id"); p.add_argument("--slug", required=True)
    p = sub.add_parser("list"); p.add_argument("--slug", required=True); p.add_argument("--storyboard")
    a = ap.parse_args(argv)
    if a.cmd == "search":
        for x in commons_search(a.query, a.limit):
            print(f"{x['title']}\n    {x.get('width')}×{x.get('height')} · {x.get('duration') or '?'} 秒 · {x['license'] or '授权未注明'} · {x['artist']}\n    {x['url']}\n    {x['page']}")
    elif a.cmd == "add":
        path = add_source(a.slug, a.src, a.id, a.source_url, a.license, a.credit, a.title, a.cookies)
        print(f"[fin_footage] 已收进素材库：{path}（下一步：split {a.id}）")
    elif a.cmd == "split":
        shots = split_source(a.slug, a.id)
        print(f"[fin_footage] {a.id} 拆出 {len(shots)} 个镜头：" + "、".join(f"{s['id']}({s['dur']:.1f}s)" for s in shots))
    else:
        lib = load_lib(a.slug)
        used = usage(lib, FV.load(a.storyboard) if a.storyboard else None)
        for s in lib["shots"]:
            mark = "已用于 " + ",".join(used[s["id"]]) if s["id"] in used else "未使用"
            print(f"{s['id']}  {s['dur']:.1f}s  {mark}  · {s['credit']} · {s['license']}")
        print(f"[fin_footage] 共 {len(lib['shots'])} 个镜头，已用 {sum(1 for s in lib['shots'] if s['id'] in used)} 个")
    return 0


if __name__ == "__main__":
    sys.exit(main())
