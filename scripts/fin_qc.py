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
import sys
import argparse

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import fin_video as FV  # noqa: E402

# 检测本身是通用的（日报新闻视频、竖屏也用），在 visual_qc.py；这里只加财经分镜表特有的：时长 / 画幅 / 场景收尾图
from visual_qc import (  # noqa: E402,F401
    analyze, black_segments, content_series, find_empty_cuts, find_flashes, findings, freeze_segments, luma_series,
    make_sheets, make_stills, probe)


def make_scene_stills(video, qc_dir, sb, scale_w=1280):
    """每个场景收尾前 0.4 秒截一张：所有元素都已入场，最容易看出重叠 / 出界。"""
    t, shots = 0.0, []
    for s in sb["scenes"]:
        d = max(1, round(float(s["dur"]) * FV.FPS)) / FV.FPS
        shots.append((f"scene_{s['id']}", t + max(0.1, d - 0.4)))
        t += d
    return make_stills(video, qc_dir, shots, scale_w)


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
    hard, soft = findings(analyze(video), cuts, cuts[:-1])       # 场景之间都是硬切：每个切点都查空帧
    errors += hard
    warnings += soft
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
