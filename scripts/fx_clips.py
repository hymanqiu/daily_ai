#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
一手 AI 日报 · 新闻视频「原文划亮」片段：Remotion 渲染 + 缓存（全自动成片与 CapCut / 剪映草稿共用）
══════════════════════════════════════════════════════════════════════════
带 evidence 的网页截图镜头（第二步 capture_shots.py 挑出的原句 + 坐标），它的**第一段画面**换成一段视频：
整页 → 推近到原句 → 逐行划亮 → 其余淡化（video_fx/ 的 ScreenshotEvidence 组合）。

  产物     画面目录里的 fx_NN.mp4（NN = 镜头号）：成片画幅（scripts/video_frame.py，2560×1440）、30fps、H.264、tv 色域 yuv420p、无音轨、**不带淡入淡出**
           （全自动成片在拼接前自己加；草稿里由作者决定），帧数 = 这一段的整帧数 + 1（fx_dur），不短于这一段。
           旁边的 fx_NN.json = {key, frames, dur_sec}：key 是「截图内容 + 原句坐标 + 段长」的指纹，
           输入没变就直接复用，变了（重抓截图 / 改旁白导致时间轴变）才重渲。
  何时渲   第三步配音之后（要知道每段多长）：CI 出素材包时跑一次，片段随素材包下载；本机装草稿 / 合成时缺了或过期了，
           装了 Node 依赖就就地补渲，没有就跳过（草稿里照旧放截图、成片照旧下滚）——绝不因此失败。
  依赖     Node + `npm ci --prefix video_fx`；首次渲染 Remotion 会自动下载它自带的无头浏览器（下载不了时设 VIDEO_FX_BROWSER=<浏览器路径>，
           竖屏的钩子卡 / 数字卡 / 引语卡也走这里）。VIDEO_FX=0 整个关掉。

用法：
  python scripts/fx_clips.py data/video_2026-10-08.json                 # 给这期补齐所有划亮片段（已是最新的跳过）
  python scripts/fx_clips.py data/video_...json --shots-dir output/video/2026-10-08
"""

import os
import sys
import json
import math
import shutil
import hashlib
import argparse
import tempfile
import subprocess

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
FX_DIR = os.path.join(ROOT, "video_fx")       # Remotion 动效工程
FX_COMP = "ScreenshotEvidence"
sys.path.insert(0, HERE)
from video_frame import W, H, FPS  # noqa: E402     # 片段按成片画幅渲染（2560×1440）；旧的 1080p 片段合成时 lanczos 放大


def clip_name(shot_id):
    return f"fx_{int(shot_id):02d}.mp4"


def frames_for(dur_sec):
    """与 video_fx/src/ScreenshotEvidence.tsx 的 framesFor 一致：向上取整，片段不短于这一段。"""
    return max(1, math.ceil(float(dur_sec) * FPS - 1e-6))


# ─────────────────────────────────────────────────────────
# 执行器（测试可替换）
# ─────────────────────────────────────────────────────────
def run_remotion(args, timeout=900):
    # VIDEO_FX_BROWSER：渲染时用这个浏览器，不让 Remotion 去下载它自带的无头浏览器（下载不了的网络环境 / 想复用已装的 Chromium）
    browser = os.environ.get("VIDEO_FX_BROWSER")
    if browser and args and args[0] in ("render", "still"):
        args = list(args) + [f"--browser-executable={browser}"]
    r = subprocess.run(["npx", "--no-install", "remotion"] + args + ["--log=error"], cwd=FX_DIR,
                       capture_output=True, text=True, timeout=timeout)
    if r.returncode != 0:
        raise RuntimeError(((r.stderr or "") + (r.stdout or ""))[-600:])


def run_ffmpeg(args, cwd, timeout=900):
    r = subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y"] + args, cwd=cwd,
                       capture_output=True, text=True, timeout=timeout)
    if r.returncode != 0:
        raise RuntimeError((r.stderr or "")[-600:])


def fx_available():
    return (os.environ.get("VIDEO_FX", "1") != "0" and bool(shutil.which("npx")) and bool(shutil.which("ffmpeg"))
            and os.path.isdir(os.path.join(FX_DIR, "node_modules", "remotion")))


# ─────────────────────────────────────────────────────────
# 选段 / props / 指纹
# ─────────────────────────────────────────────────────────
def evidence_of(sl):
    """{shot_id: evidence}：只收结构完整的（原句 + 外接框 + 至少一行坐标）。"""
    out = {}
    for s in sl.get("shots") or []:
        ev = s.get("evidence")
        if (s.get("kind") == "screenshot" and isinstance(ev, dict) and ev.get("quote")
                and isinstance(ev.get("rect"), dict) and ev.get("lines")):
            out[s["id"]] = ev
    return out


def plan(sl, segs):
    """要做成划亮片段的画面段：带 evidence 的截图镜头的**第一段**，且画面就是那张网页截图（坐标是按它量的）。
    返回 [(seg, evidence)]。"""
    evid = evidence_of(sl)
    return [(g, evid[g["id"]]) for g in segs
            if g["id"] in evid and g.get("beat") == 0 and g.get("image_kind") == "page" and g.get("image")]


def fx_dur(seg):
    """片段时长：按这一段在成片里的**绝对起止帧**算（与 build_news_video.snap_to_frames 同一取整），再多垫一帧。
    这样调用方传原始时间轴（CI 的 fx_clips.py、剪映草稿）还是整帧对齐过的（build_news_video.build，竖屏的干净横屏）
    算出来都一样——指纹对得上、CI 渲的片段本机直接复用；多一帧保证片段不短于任何一种时间轴下的这一段。"""
    start, dur = float(seg.get("start") or 0), float(seg["dur"])
    n = max(int(round((start + dur) * FPS)) - int(round(start * FPS)), 1)
    return round((n + 1) / FPS, 3)


def fx_props(seg, ev, dur_sec=None):
    """一段画面 → ScreenshotEvidence 的 props。不带淡入淡出（成片拼接时再加）；来源角标交给字幕 / 草稿，不重复画。
    dur_sec：只给旧指纹用（见 legacy_key）；平时按 fx_dur。"""
    return {"evidence": {"image": os.path.basename(seg["image"]), "width": int(ev.get("image_w") or W), "height": int(seg.get("image_h") or H),
                         "url": f"https://{seg.get('host') or ''}", "quote": ev["quote"],
                         "rect": ev["rect"], "lines": ev["lines"],
                         "theme": "dark" if ev.get("theme") == "dark" else "light"},
            "width": W, "height": H,
            "durSec": fx_dur(seg) if dur_sec is None else dur_sec, "fadeIn": False, "fadeOut": False, "showSource": False}


def _sha1_file(path):
    h = hashlib.sha1()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def clip_key(seg, ev, shots_dir, _props=None):
    """指纹 = 截图内容 + props（原句坐标 / 段长 / 黑白底）+ 组件源码。任何一项变了都要重渲。"""
    h = hashlib.sha1()
    h.update(_sha1_file(os.path.join(shots_dir, os.path.basename(seg["image"]))).encode())
    h.update(json.dumps(_props or fx_props(seg, ev), sort_keys=True, ensure_ascii=False).encode("utf-8"))
    src = os.path.join(FX_DIR, "src", "ScreenshotEvidence.tsx")
    if os.path.isfile(src):
        h.update(_sha1_file(src).encode())
    return h.hexdigest()


def _frames_needed(dur_sec):
    """这一段至少要几帧。容差比 frames_for 宽：整帧对齐过的段长只留 6 位小数（149 帧 = 4.966667 秒，×30 = 149.00001）。"""
    return max(1, math.ceil(float(dur_sec) * FPS - 1e-3))


def legacy_key(seg, ev, shots_dir):
    """2026-10-22 之前的指纹：durSec 直接取调用方给的段长（CI 是原始时间轴，build 是整帧对齐过的），两边永远对不上。
    snap_to_frames 留下的 dur_src 就是原始段长 → 本机还能认出素材包里 CI 按旧算法渲的片段。素材包只留 1 天（2026-10-26 起），过几天可删。"""
    dur = seg.get("dur_src", seg["dur"])
    return clip_key(seg, ev, shots_dir, _props=fx_props(seg, ev, dur_sec=round(float(dur), 3)))


def cached(shots_dir, shot_id, key, min_frames=1):
    """fx_NN.mp4 在、且 fx_NN.json 的 key 对得上、帧数够长 → 返回 {file, frames, dur_sec}；否则 None。
    key 可以是一组（新旧指纹都认）。"""
    keys = key if isinstance(key, (list, tuple, set)) else (key,)
    mp4 = os.path.join(shots_dir, clip_name(shot_id))
    meta = os.path.splitext(mp4)[0] + ".json"
    try:
        with open(meta, encoding="utf-8") as f:
            m = json.load(f)
    except (OSError, ValueError):
        return None
    if (not os.path.isfile(mp4) or os.path.getsize(mp4) == 0 or m.get("key") not in keys
            or not isinstance(m.get("frames"), int) or m["frames"] < min_frames):
        return None
    return {"file": clip_name(shot_id), "frames": m["frames"], "dur_sec": m["frames"] / FPS}


# ─────────────────────────────────────────────────────────
# 渲染
# ─────────────────────────────────────────────────────────
class FxRenderer:
    """一次只打一个包、每段 render 一次，再用 ffmpeg 统一成 tv 色域 yuv420p（Remotion 出的是全色域 yuvj420p，
    直接拼进去这一段会发灰 / 偏亮）。打包时 --public-dir 整个复制进包：只放要用的那几张截图到临时目录，
    不拿整个画面目录（里面有配音、配图、clips/，几百 MB）。"""

    def __init__(self, shots_dir, images, remotion=run_remotion, ffmpeg=run_ffmpeg):
        self.shots_dir, self.remotion, self.ffmpeg = shots_dir, remotion, ffmpeg
        self.images = sorted({os.path.basename(i) for i in images if i})
        self.tmp = tempfile.mkdtemp(prefix="daily_ai_fx_")
        self.public_dir, self.bundle_dir = os.path.join(self.tmp, "public"), os.path.join(self.tmp, "bundle")
        self.bundled = False
        self.broken = ""

    def render(self, seg, ev, out_path):
        if self.broken:                       # 打包失败过：后面的镜头别再每次重试打包
            raise RuntimeError(f"打包已失败：{self.broken}")
        if not self.bundled:
            try:
                os.makedirs(self.public_dir, exist_ok=True)
                for name in self.images:
                    src = os.path.join(self.shots_dir, name)
                    if os.path.exists(src):
                        shutil.copyfile(src, os.path.join(self.public_dir, name))
                self.remotion(["bundle", "src/index.tsx", "--public-dir", self.public_dir, "--out-dir", self.bundle_dir])
            except Exception as e:
                self.broken = str(e)[:200] or e.__class__.__name__
                raise
            self.bundled = True
        base = f"seg_{int(seg['id']):02d}"
        props = os.path.join(self.tmp, f"{base}.props.json")
        raw = os.path.join(self.tmp, f"{base}.raw.mp4")
        with open(props, "w", encoding="utf-8") as f:
            json.dump(fx_props(seg, ev), f, ensure_ascii=False)
        self.remotion(["render", self.bundle_dir, FX_COMP, raw, f"--props={props}", "--codec=h264",
                       "--pixel-format=yuv420p", "--crf=16", "--muted"])
        self.ffmpeg(["-i", raw, "-vf", f"scale=out_range=tv,fps={FPS},format=yuv420p", "-color_range", "tv",
                     "-c:v", "libx264", "-preset", "fast", "-crf", "18", "-r", str(FPS), "-pix_fmt", "yuv420p", "-an",
                     out_path], self.tmp)

    def cleanup(self):
        shutil.rmtree(self.tmp, ignore_errors=True)


def ensure_clips(sl, segs, shots_dir, render=True, renderer=None, log=print):
    """把这期要用的划亮片段准备好：最新的直接复用，缺的 / 过期的在 render=True 且环境具备时补渲。
    返回 {shot_id: {"file": "fx_NN.mp4", "frames": 帧数, "dur_sec": 片段时长}}——只含可用的；失败的跳过（调用方照旧用截图）。
    renderer：FxRenderer 或测试替身；None = 需要时自动建一个。"""
    todo = plan(sl, segs)
    ready, own = {}, renderer is None
    if not todo or os.environ.get("VIDEO_FX", "1") == "0":     # VIDEO_FX=0：整个关掉，已有片段也不用
        return ready
    pending = []
    for g, ev in todo:
        try:
            key = clip_key(g, ev, shots_dir)
        except OSError:
            log(f"  [{g['id']:02d}] 原文划亮：截图文件不在，跳过")
            continue
        hit = cached(shots_dir, g["id"], (key, legacy_key(g, ev, shots_dir)), min_frames=_frames_needed(g["dur"]))
        if hit:
            ready[g["id"]] = hit
        else:
            pending.append((g, ev, key))
    if pending and render and renderer is None:
        if fx_available():
            renderer = FxRenderer(shots_dir, [g["image"] for g, _, _ in pending])
        else:
            log(f"  提示：{len(pending)} 镜的原文划亮片段缺失或过期，本机没有 Node / video_fx 依赖（或 VIDEO_FX=0）→ 这几镜照旧用截图")
    if not (pending and render and renderer):
        return ready
    try:
        for g, ev, key in pending:
            out = os.path.join(shots_dir, clip_name(g["id"]))
            part = out + ".part.mp4"                  # 先写临时名，成功才换上：半截文件不会被当成缓存
            try:
                renderer.render(g, ev, part)
                os.replace(part, out)
                frames = frames_for(fx_dur(g))
                with open(os.path.splitext(out)[0] + ".json", "w", encoding="utf-8") as f:
                    json.dump({"key": key, "frames": frames, "dur_sec": round(frames / FPS, 3)}, f)
                ready[g["id"]] = {"file": clip_name(g["id"]), "frames": frames, "dur_sec": frames / FPS}
                log(f"  [{g['id']:02d}] 原文划亮片段 ✓ {clip_name(g['id'])}（{frames / FPS:.1f}s）")
            except Exception as e:
                if os.path.exists(part):
                    os.remove(part)
                log(f"  [{g['id']:02d}] 原文划亮片段渲染失败（{str(e)[-160:].strip()}）→ 照旧用截图")
    finally:
        if own and hasattr(renderer, "cleanup"):
            renderer.cleanup()
    return ready


def main():
    ap = argparse.ArgumentParser(description="给新闻视频补齐「原文划亮」片段（fx_NN.mp4）")
    ap.add_argument("shotlist_path")
    ap.add_argument("--shots-dir", help="画面目录（默认分镜表里的 shots_dir 或 output/video/<date>/）")
    args = ap.parse_args()
    from build_news_video import shot_windows, OUTPUT_BASE      # 延迟导入：build_news_video 也导入本模块
    from video_beats import expand
    with open(args.shotlist_path, encoding="utf-8") as f:
        sl = json.load(f)
    slug = sl.get("date", "") + (f"_{sl['edition']}" if sl.get("edition") else "")
    shots_dir = os.path.abspath(args.shots_dir or (os.path.join(ROOT, sl["shots_dir"]) if sl.get("shots_dir") and not os.path.isabs(sl["shots_dir"])
                                                  else sl.get("shots_dir") or os.path.join(OUTPUT_BASE, "video", slug)))
    try:
        wins, _ = shot_windows(sl)
    except ValueError as e:
        print(f"跳过：{e}", file=sys.stderr)
        return
    segs = expand(wins, sl, exists=lambda n: os.path.isfile(os.path.join(shots_dir, n)))
    want = len(plan(sl, segs))
    ready = ensure_clips(sl, segs, shots_dir)
    print(f"原文划亮片段：{len(ready)}/{want} 镜可用 → {shots_dir}")
    import chart_clips as CH                    # 图表片段也在这一步渲（同样要等配音定了段长），一起进素材包
    cwant = len(CH.plan(sl, segs))
    if cwant:
        print(f"图表片段：{len(CH.ensure_clips(sl, segs, shots_dir))}/{cwant} 镜可用")


if __name__ == "__main__":
    sys.path.insert(0, HERE)
    main()
