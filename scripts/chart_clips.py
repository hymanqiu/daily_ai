#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
一手 AI 日报 · 新闻视频的图表片段：Remotion 渲染 + 缓存（和「原文划亮」片段 fx_clips.py 是同一套路）
══════════════════════════════════════════════════════════════════════════
截图镜头带 chart 字段时（对比 / 时间线 / 关系，build_shotlist.validate_chart 校验过：每个数字、日期、名字都在日报原文里），
这一镜的**第一段画面**换成一段图表动画（video_fx/src/NewsChart.tsx），之后几段照旧是来源截图 / 配图。

  产物     画面目录里的 chart_NN.mp4（NN = 镜头号）：成片画幅、30fps、H.264、tv 色域、无音轨、不带淡入淡出（合成时再加），
           旁边 chart_NN.json = {key, frames, dur_sec}。key = 图表内容 + 段长 + 底图 + 组件源码的指纹，没变就复用。
  何时渲   配音之后（要知道这一段多长）：CI 在「原文划亮」那一步顺手渲（scripts/fx_clips.py 的 main 会调这里），片段随素材包走；
           合成时缺了 / 过期了且装有 Node 依赖就补渲，没有就跳过——这一镜照旧放截图，绝不因此失败。
  开关     VIDEO_CHARTS=0 整个关掉（已有片段也不用）；VIDEO_FX=0 同样不渲（没有 Remotion 就没有图表）。
  底图     这一镜的来源截图（模糊压暗）；截图不在就纯黑底。

用法：
  python scripts/chart_clips.py data/video_2026-11-18.json                 # 给这期补齐图表片段（已是最新的跳过）
  python scripts/chart_clips.py data/video_...json --shots-dir output/video/2026-11-18
"""

import os
import sys
import json
import shutil
import hashlib
import argparse
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE)
import fx_clips as FX  # noqa: E402
from video_frame import W, H, FPS  # noqa: E402

COMP = "NewsChart"
SRC = os.path.join(FX.FX_DIR, "src", "NewsChart.tsx")
MIN_SEC = 2.0                       # 这一段短于它就不放图表（动画都走不完）


def enabled():
    return os.environ.get("VIDEO_CHARTS", "1") != "0" and os.environ.get("VIDEO_FX", "1") != "0"


def clip_name(shot_id):
    return f"chart_{int(shot_id):02d}.mp4"


def charts_of(sl):
    """{shot_id: chart}：只收截图镜头上结构完整的 chart。"""
    return {s["id"]: s["chart"] for s in sl.get("shots") or []
            if s.get("kind") == "screenshot" and isinstance(s.get("chart"), dict) and s["chart"].get("type")}


def plan(sl, segs):
    """要做成图表片段的画面段：带 chart 的截图镜头的第一段（够长才做）。返回 [(seg, chart)]。"""
    ch = charts_of(sl)
    return [(g, ch[g["id"]]) for g in segs if g["id"] in ch and g.get("beat") == 0 and float(g["dur"]) >= MIN_SEC]


def props_of(seg, chart, bg_name):
    p = {k: v for k, v in chart.items() if k in ("type", "title", "items", "highlight", "nodes", "edges")}
    p.update({"bg": bg_name, "durSec": FX.fx_dur(seg), "width": W, "height": H})
    return p


def clip_key(seg, chart, shots_dir):
    """指纹 = 图表内容 + 段长 + 底图内容 + 组件源码。任何一项变了都要重渲。"""
    h = hashlib.sha1()
    h.update(json.dumps(props_of(seg, chart, "bg"), sort_keys=True, ensure_ascii=False).encode("utf-8"))
    bg = os.path.join(shots_dir, os.path.basename(seg["image"])) if seg.get("image") else ""
    for p in (bg, SRC):
        if p and os.path.isfile(p):
            h.update(FX._sha1_file(p).encode())
    return h.hexdigest()


def cached(shots_dir, shot_id, key, min_frames=1):
    mp4 = os.path.join(shots_dir, clip_name(shot_id))
    try:
        with open(os.path.splitext(mp4)[0] + ".json", encoding="utf-8") as f:
            m = json.load(f)
    except (OSError, ValueError):
        return None
    if (not os.path.isfile(mp4) or os.path.getsize(mp4) == 0 or m.get("key") != key
            or not isinstance(m.get("frames"), int) or m["frames"] < min_frames):
        return None
    return {"file": clip_name(shot_id), "frames": m["frames"], "dur_sec": m["frames"] / FPS}


class ChartRenderer:
    """一期里的几个图表共用一个 Remotion 包：底图都复制进包的 public 目录，打一次包、每个图表 render 一次。
    组件按 1920×1080 排版、按 props 里的成片画幅等比放大；Remotion 出的是全色域，转成 tv 色域再拼（同 fx_clips）。"""

    def __init__(self, shots_dir, images, remotion=FX.run_remotion, ffmpeg=FX.run_ffmpeg):
        self.shots_dir, self.remotion, self.ffmpeg = shots_dir, remotion, ffmpeg
        self.images = sorted({os.path.basename(i) for i in images if i})
        self.tmp = tempfile.mkdtemp(prefix="daily_ai_chart_")
        self.pub, self.bundle = os.path.join(self.tmp, "public"), os.path.join(self.tmp, "bundle")
        self.bundled, self.broken = False, ""

    def render(self, seg, chart, out_path):
        if self.broken:
            raise RuntimeError(f"打包已失败：{self.broken}")
        if not self.bundled:
            try:
                os.makedirs(self.pub, exist_ok=True)
                for name in self.images:
                    src = os.path.join(self.shots_dir, name)
                    if os.path.exists(src):
                        shutil.copyfile(src, os.path.join(self.pub, name))
                self.remotion(["bundle", "src/index.tsx", "--public-dir", self.pub, "--out-dir", self.bundle])
            except Exception as e:
                self.broken = str(e)[:200] or e.__class__.__name__
                raise
            self.bundled = True
        base = f"chart_{int(seg['id']):02d}"
        bg = os.path.basename(seg["image"]) if seg.get("image") and os.path.exists(os.path.join(self.pub, os.path.basename(seg["image"]))) else None
        pf, raw = os.path.join(self.tmp, base + ".props.json"), os.path.join(self.tmp, base + ".raw.mp4")
        with open(pf, "w", encoding="utf-8") as f:
            json.dump(props_of(seg, chart, bg), f, ensure_ascii=False)
        self.remotion(["render", self.bundle, COMP, raw, f"--props={pf}", "--codec=h264",
                       "--pixel-format=yuv420p", "--crf=16", "--muted"])
        self.ffmpeg(["-i", raw, "-vf", f"scale=out_range=tv,fps={FPS},format=yuv420p", "-color_range", "tv",
                     "-c:v", "libx264", "-preset", "fast", "-crf", "18", "-r", str(FPS), "-pix_fmt", "yuv420p", "-an", out_path], self.tmp)

    def cleanup(self):
        shutil.rmtree(self.tmp, ignore_errors=True)


def ensure_clips(sl, segs, shots_dir, render=True, renderer=None, log=print):
    """把这期要用的图表片段准备好：最新的直接复用，缺的 / 过期的在 render=True 且环境具备时补渲。
    返回 {shot_id: {"file", "frames", "dur_sec"}}——只含可用的；失败的跳过（调用方照旧放截图）。"""
    ready, own = {}, renderer is None
    if not enabled():
        return ready
    pending = []
    for g, chart in plan(sl, segs):
        key = clip_key(g, chart, shots_dir)
        hit = cached(shots_dir, g["id"], key, min_frames=FX._frames_needed(g["dur"]))
        if hit:
            ready[g["id"]] = hit
        else:
            pending.append((g, chart, key))
    if pending and render and renderer is None:
        if FX.fx_available():
            renderer = ChartRenderer(shots_dir, [g.get("image") for g, _, _ in pending])
        else:
            log(f"  提示：{len(pending)} 镜的图表片段缺失或过期，本机没有 Node / video_fx 依赖（或 VIDEO_FX=0）→ 这几镜照旧放截图")
    if not (pending and render and renderer):
        return ready
    try:
        for g, chart, key in pending:
            out = os.path.join(shots_dir, clip_name(g["id"]))
            part = out + ".part.mp4"                  # 先写临时名，成功才换上：半截文件不会被当成缓存
            try:
                renderer.render(g, chart, part)
                os.replace(part, out)
                frames = FX.frames_for(FX.fx_dur(g))
                with open(os.path.splitext(out)[0] + ".json", "w", encoding="utf-8") as f:
                    json.dump({"key": key, "frames": frames, "dur_sec": round(frames / FPS, 3)}, f)
                ready[g["id"]] = {"file": clip_name(g["id"]), "frames": frames, "dur_sec": frames / FPS}
                log(f"  [{g['id']:02d}] 图表片段 ✓ {clip_name(g['id'])}（{chart['type']}，{frames / FPS:.1f}s）")
            except Exception as e:
                if os.path.exists(part):
                    os.remove(part)
                log(f"  [{g['id']:02d}] 图表片段渲染失败（{str(e)[-160:].strip()}）→ 照旧放截图")
    finally:
        if own and hasattr(renderer, "cleanup"):
            renderer.cleanup()
    return ready


def segments_of(sl, shots_dir):
    from build_news_video import shot_windows      # 延迟导入：build_news_video 也导入本模块
    from video_beats import expand
    wins, _ = shot_windows(sl)
    return expand(wins, sl, exists=lambda n: os.path.isfile(os.path.join(shots_dir, n)))


def main():
    ap = argparse.ArgumentParser(description="给新闻视频补齐图表片段（chart_NN.mp4）")
    ap.add_argument("shotlist_path")
    ap.add_argument("--shots-dir", help="画面目录（默认分镜表里的 shots_dir 或 output/video/<date>/）")
    args = ap.parse_args()
    from build_news_video import OUTPUT_BASE
    with open(args.shotlist_path, encoding="utf-8") as f:
        sl = json.load(f)
    slug = sl.get("date", "") + (f"_{sl['edition']}" if sl.get("edition") else "")
    shots_dir = os.path.abspath(args.shots_dir or (os.path.join(ROOT, sl["shots_dir"]) if sl.get("shots_dir") and not os.path.isabs(sl["shots_dir"])
                                                  else sl.get("shots_dir") or os.path.join(OUTPUT_BASE, "video", slug)))
    try:
        segs = segments_of(sl, shots_dir)
    except ValueError as e:
        print(f"跳过：{e}", file=sys.stderr)
        return
    want = len(plan(sl, segs))
    ready = ensure_clips(sl, segs, shots_dir)
    print(f"图表片段：{len(ready)}/{want} 镜可用 → {shots_dir}")


if __name__ == "__main__":
    main()
