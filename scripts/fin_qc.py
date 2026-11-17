#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
财经视频 · 成片质检：逐秒截图 + 自动排查黑屏 / 闪帧 / 画面静止 / 时长对不上
══════════════════════════════════════════════════════════════════════════
渲染完、交给人看之前跑一遍。两层：

  机器查（写进 qc/report.json，有错误退出码 1）：
    · 成片时长和分镜表对不上（差 0.2 秒以上）、分辨率 / 帧率不对、该有人声却没有音轨
    · 黑屏：连续 0.3 秒以上几乎全黑（ffmpeg blackdetect）
    · 闪帧：某一帧的平均亮度比前后两帧都突然高 / 低一大截（闪白、闪黑、错帧），或整帧接近全白
    · 切镜空帧：切镜后的第一帧只有底色、内容十帧后才淡入（看起来像每次切镜闪一下黑）
    · 静止：同一个场景内连续 1.5 秒以上画面完全不动（积木都有缓慢推近，不该静止；ffmpeg freezedetect）——警告
  人 / AI 看（必须看，机器查不出文字重叠）：
    · qc/sheet_NN.jpg   逐秒截图拼成的检查表（每张 20 格，左上角是秒数）
    · qc/scene_<id>.jpg 每个场景的收尾画面（所有元素都入场之后；查文字重叠、出界、压字幕）

用法：
  python scripts/fin_qc.py data/finvideo/<slug>/storyboard.json                    # 查 output/finvideo/<slug>/<slug>.mp4
  python scripts/fin_qc.py data/finvideo/<slug>/storyboard.json --video path/to.mp4 --no-sheets
"""

import os
import re
import sys
import json
import glob
import shutil
import argparse
import subprocess

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import fin_video as FV  # noqa: E402

BLACK_SEC = 0.3
FREEZE_SEC = 1.5
FLASH_DELTA = 18.0          # 平均亮度（0-255）单帧突变阈值
WHITE_YAVG = 215.0          # 整帧平均亮度高过它 = 闪白
CONTENT_Y = 70              # 亮度（0-255）高过它算内容像素；生成底色最亮处约 35
EMPTY_SETTLE = 10           # 切镜后第几帧算「入场基本完成」
EMPTY_RATIO = 0.35          # 第一帧的内容像素不到那时的 35% = 切到了空画面
EMPTY_MIN_SETTLED = 0.002   # 十帧后内容像素至少占 0.2% 才判（本来就很空的画面不判）
SHEET_COLS, SHEET_ROWS = 5, 4


def run(cmd):
    return subprocess.run(cmd, capture_output=True, text=True)


def probe(video):
    r = run(["ffprobe", "-v", "error", "-show_entries", "format=duration:stream=codec_type,width,height,r_frame_rate",
             "-of", "json", video])
    j = json.loads(r.stdout or "{}")
    v = next((s for s in j.get("streams", []) if s.get("codec_type") == "video"), {})
    num, _, den = (v.get("r_frame_rate") or "0/1").partition("/")
    return {"duration": float((j.get("format") or {}).get("duration") or 0), "width": v.get("width"), "height": v.get("height"),
            "fps": float(num) / float(den or 1), "has_audio": any(s.get("codec_type") == "audio" for s in j.get("streams", []))}


def black_segments(video):
    r = run(["ffmpeg", "-hide_banner", "-nostats", "-i", video, "-vf", f"blackdetect=d={BLACK_SEC}:pic_th=0.995:pix_th=0.06", "-an", "-f", "null", "-"])
    return [(float(a), float(b)) for a, b in re.findall(r"black_start:([\d.]+) black_end:([\d.]+)", r.stderr)]


def freeze_segments(video):
    r = run(["ffmpeg", "-hide_banner", "-nostats", "-i", video, "-vf", f"freezedetect=n=-60dB:d={FREEZE_SEC}", "-an", "-f", "null", "-"])
    starts = [float(x) for x in re.findall(r"freeze_start: ([\d.]+)", r.stderr)]
    ends = [float(x) for x in re.findall(r"freeze_end: ([\d.]+)", r.stderr)]
    return list(zip(starts, ends + [None] * (len(starts) - len(ends))))


def luma_series(video):
    """每帧的平均亮度（缩到 320 宽再算，快）。"""
    r = run(["ffmpeg", "-hide_banner", "-nostats", "-i", video, "-vf",
             "scale=320:-2,signalstats,metadata=print:key=lavfi.signalstats.YAVG:file=-", "-an", "-f", "null", "-"])
    return [float(x) for x in re.findall(r"lavfi\.signalstats\.YAVG=([\d.]+)", r.stdout)]


def find_flashes(luma, cuts, fps):
    """单帧亮度突变：和前后两帧都差得远、而前后两帧彼此接近（= 这一帧是多出来的）。镜头切换点不算。"""
    cut_frames = {round(c * fps) + d for c in cuts for d in (-1, 0, 1)}
    out = []
    for i in range(1, len(luma) - 1):
        a, b, c = luma[i - 1], luma[i], luma[i + 1]
        if b >= WHITE_YAVG:
            out.append((i, f"整帧接近全白（亮度 {b:.0f}）"))
        elif i not in cut_frames and abs(b - a) > FLASH_DELTA and abs(b - c) > FLASH_DELTA and abs(a - c) < FLASH_DELTA / 2:
            out.append((i, f"单帧亮度突变（{a:.0f} → {b:.0f} → {c:.0f}）"))
    return out


def content_series(video):
    """每帧里「有内容」的像素占比：亮度高过 CONTENT_Y 的像素（底色最亮处也到不了；文字、线条、实拍都高过它）。"""
    r = run(["ffmpeg", "-hide_banner", "-nostats", "-i", video, "-vf",
             f"scale=320:-2,format=gray,lutyuv=y='if(gt(val,{CONTENT_Y}),255,0)',signalstats,metadata=print:key=lavfi.signalstats.YAVG:file=-",
             "-an", "-f", "null", "-"])
    return [float(x) / 255.0 for x in re.findall(r"lavfi\.signalstats\.YAVG=([\d.]+)", r.stdout)]


def find_empty_cuts(content, cuts, fps):
    """切镜后的第一帧是空画面：几乎没有内容像素，而十帧之后内容才出来。
    硬切进空画面再淡入，看起来像每次切镜闪了一下黑；闪帧检测为了不误报镜头切换，恰好不看切点这几帧，所以单独查。
    用「内容像素占比」而不是平均亮度：稀疏的正常画面（只有标题和坐标轴）平均亮度也很低，但内容像素明明白白在那里。"""
    out = []
    for c in cuts[:-1]:
        i = round(c * fps)
        if i + EMPTY_SETTLE >= len(content):
            continue
        first, settled = max(content[i:i + 2]), content[i + EMPTY_SETTLE]     # 切点可能有一帧取整误差，取前两帧里内容多的
        if settled >= EMPTY_MIN_SETTLED and first < EMPTY_RATIO * settled:
            out.append((i, f"切镜后第一帧是空画面（内容像素 {first:.2%}，{EMPTY_SETTLE} 帧后 {settled:.2%}）"))
    return out


def make_sheets(video, qc_dir, duration):
    """每秒一帧（取每秒的中点），每 20 帧拼一张检查表，格子左上角标秒数。"""
    frames = os.path.join(qc_dir, "frames")
    shutil.rmtree(frames, ignore_errors=True)
    os.makedirs(frames)
    for f in glob.glob(os.path.join(qc_dir, "sheet_*.jpg")):
        os.remove(f)
    run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-ss", "0.5", "-i", video,
         "-vf", "fps=1,scale=640:-2,drawtext=text='%{eif\\:t+0.5\\:d}s':x=10:y=8:fontsize=26:fontcolor=white:box=1:boxcolor=black@0.7:boxborderw=6",
         "-q:v", "3", os.path.join(frames, "f_%04d.jpg")])
    n = len(glob.glob(os.path.join(frames, "f_*.jpg")))
    per = SHEET_COLS * SHEET_ROWS
    sheets = []
    for k in range(0, n, per):
        out = os.path.join(qc_dir, f"sheet_{k // per + 1:02d}.jpg")
        run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-start_number", str(k + 1), "-i", os.path.join(frames, "f_%04d.jpg"),
             "-frames:v", "1", "-vf", f"tile={SHEET_COLS}x{SHEET_ROWS}:padding=6:color=0x202020", "-q:v", "3", out])
        sheets.append(out)
    shutil.rmtree(frames, ignore_errors=True)
    return sheets


def make_scene_stills(video, qc_dir, sb, scale_w=1280):
    """每个场景收尾前 0.4 秒截一张：所有元素都已入场，最容易看出重叠 / 出界。"""
    t, out = 0.0, []
    for s in sb["scenes"]:
        d = max(1, round(float(s["dur"]) * FV.FPS)) / FV.FPS
        p = os.path.join(qc_dir, f"scene_{s['id']}.jpg")
        run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-ss", f"{t + max(0.1, d - 0.4):.3f}", "-i", video,
             "-frames:v", "1", "-vf", f"scale={scale_w}:-2", "-q:v", "2", p])
        out.append(p)
        t += d
    return out


def check(sb, video, sheets=True):
    errors, warnings = [], []
    if not os.path.exists(video):
        return {"errors": [f"没有成片：{video}"], "warnings": [], "video": video}
    info = probe(video)
    want = FV.total_sec(sb)
    if abs(info["duration"] - want) > 0.2:
        errors.append(f"成片 {info['duration']:.2f} 秒，分镜表 {want:.2f} 秒，对不上")
    if abs(info["fps"] - FV.FPS) > 0.01:
        errors.append(f"帧率 {info['fps']:.2f}，应为 {FV.FPS}")
    if info["width"] and info["height"] and abs(info["width"] / info["height"] - 16 / 9) > 0.01:
        errors.append(f"画幅 {info['width']}×{info['height']} 不是 16:9")
    if (sb.get("audio") or {}).get("narration") and not info["has_audio"]:
        errors.append("分镜表有人声，成片没有音轨")
    cuts, t = [], 0.0
    for s in sb["scenes"]:
        t += max(1, round(float(s["dur"]) * FV.FPS)) / FV.FPS
        cuts.append(t)
    for a, b in black_segments(video):
        errors.append(f"黑屏 {a:.2f}–{b:.2f} 秒")
    luma = luma_series(video)
    for i, why in find_flashes(luma, cuts, info["fps"] or FV.FPS):
        errors.append(f"闪帧 @ {i / (info['fps'] or FV.FPS):.2f} 秒：{why}")
    for i, why in find_empty_cuts(content_series(video), cuts, info["fps"] or FV.FPS):
        errors.append(f"切镜空帧 @ {i / (info['fps'] or FV.FPS):.2f} 秒：{why}")
    for a, b in freeze_segments(video):
        warnings.append(f"画面静止 {a:.2f}–{(b if b is not None else info['duration']):.2f} 秒")
    qc_dir = os.path.join(os.path.dirname(os.path.abspath(video)), "qc")
    os.makedirs(qc_dir, exist_ok=True)
    rep = {"video": video, "info": info, "errors": errors, "warnings": warnings}
    if sheets:
        rep["sheets"] = make_sheets(video, qc_dir, info["duration"])
        rep["scene_stills"] = make_scene_stills(video, qc_dir, sb)
    FV.save(os.path.join(qc_dir, "report.json"), rep)
    return rep


def main(argv=None):
    ap = argparse.ArgumentParser(description="财经视频成片质检")
    ap.add_argument("storyboard")
    ap.add_argument("--video")
    ap.add_argument("--no-sheets", action="store_true")
    a = ap.parse_args(argv)
    sb = FV.load(a.storyboard)
    video = a.video or os.path.join(FV.work_dir(sb), sb["meta"]["slug"] + ".mp4")
    rep = check(sb, video, sheets=not a.no_sheets)
    for w in rep["warnings"]:
        print(f"  ⚠ {w}")
    for e in rep["errors"]:
        print(f"  ✗ {e}")
    print(f"[fin_qc] {len(rep['errors'])} 个错误，{len(rep['warnings'])} 个警告"
          + (f"；检查表 {len(rep.get('sheets') or [])} 张、场景收尾图 {len(rep.get('scene_stills') or [])} 张 → {os.path.dirname(rep['sheets'][0])}"
             if rep.get("sheets") else ""))
    print("[fin_qc] 机器查不出文字重叠：逐张打开检查表和场景收尾图看一遍，再交片。")
    return 1 if rep["errors"] else 0


if __name__ == "__main__":
    sys.exit(main())
