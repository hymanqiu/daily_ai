#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
成片画面质检（通用）：黑屏 / 闪帧 / 画面静止 / 切镜空帧 + 逐秒截图检查表
══════════════════════════════════════════════════════════════════════════
只看画面，不关心这条片子是哪条流水线出的：日报新闻视频（check_video.py）、竖屏精修版（build_short.py）、
财经视频（fin_qc.py）都调这里。配音、时长、内容这些各管各的，不在这里。

  黑屏       连续 0.3 秒以上几乎全黑（ffmpeg blackdetect）
  闪帧       某一帧的平均亮度比前后两帧都突然高 / 低一大截而前后两帧彼此接近（多出来的一帧），或整帧接近全白
  画面静止   连续 N 秒画面完全不动（ffmpeg freezedetect）
  切镜空帧   硬切之后的第一帧几乎没有内容像素、十帧之后内容才出来（看起来像每次切镜闪一下黑）。
             镜头之间本来就是淡入淡出的片子不查这一项（淡入的第一帧天然是黑的）
  检查表     每秒一帧、每 20 格拼一张 sheet_NN.jpg，格子左上角是秒数——机器查不出文字重叠 / 出界，这个给人（或 AI）看

analyze() 把前四项放在一遍解码里做完（先缩到 320 宽）：3 分钟的 1440p 成片在 2 核机器上约半分钟。
各个单项函数（black_segments 等）也留着，单独用或测试用。

用法：
  python scripts/visual_qc.py path/to/video.mp4                       # 打印发现的问题，检查表出在视频旁边的 qc/
  python scripts/visual_qc.py path/to/video.mp4 --no-sheets --freeze-sec 3 --empty-cuts 12.5,31.0
"""

import os
import re
import sys
import glob
import json
import shutil
import argparse
import tempfile
import subprocess

BLACK_SEC = 0.3
FREEZE_SEC = 1.5
FLASH_DELTA = 18.0          # 平均亮度（0-255）单帧突变阈值
WHITE_YAVG = 215.0          # 整帧平均亮度高过它 = 闪白
WHITE_FLASH_SEC = 0.15         # 全白持续不超过这么久才算闪白；更久的是白底画面
CONTENT_Y = 70              # 亮度（0-255）高过它算内容像素；生成的暗底最亮处约 35
EMPTY_SETTLE = 10           # 切镜后第几帧算「入场基本完成」
EMPTY_RATIO = 0.35          # 第一帧的内容像素不到那时的 35% = 切到了空画面
EMPTY_MIN_SETTLED = 0.002   # 十帧后内容像素至少占 0.2% 才判（本来就很空的画面不判）
SHEET_COLS, SHEET_ROWS = 5, 4
ANALYZE_W = 320
TIMEOUT = 900


def run(cmd, timeout=TIMEOUT):
    return subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)


def probe(video):
    r = run(["ffprobe", "-v", "error", "-show_entries", "format=duration:stream=codec_type,width,height,r_frame_rate",
             "-of", "json", video], timeout=60)
    j = json.loads(r.stdout or "{}")
    v = next((s for s in j.get("streams", []) if s.get("codec_type") == "video"), {})
    num, _, den = (v.get("r_frame_rate") or "0/1").partition("/")
    return {"duration": float((j.get("format") or {}).get("duration") or 0), "width": v.get("width"), "height": v.get("height"),
            "fps": float(num) / float(den or 1), "has_audio": any(s.get("codec_type") == "audio" for s in j.get("streams", []))}


# ─────────────────────────────────────────────────────────
# 解析 ffmpeg 输出
# ─────────────────────────────────────────────────────────
def _parse_black(stderr):
    return [(float(a), float(b)) for a, b in re.findall(r"black_start:([\d.]+) black_end:([\d.]+)", stderr or "")]


def _parse_freeze(stderr):
    starts = [float(x) for x in re.findall(r"freeze_start: ([\d.]+)", stderr or "")]
    ends = [float(x) for x in re.findall(r"freeze_end: ([\d.]+)", stderr or "")]
    return list(zip(starts, ends + [None] * (len(starts) - len(ends))))      # 片尾还在静止：没有结束点


def _parse_yavg(text):
    return [float(x) for x in re.findall(r"lavfi\.signalstats\.YAVG=([\d.]+)", text or "")]


def _black_filter():
    return f"blackdetect=d={BLACK_SEC}:pic_th=0.995:pix_th=0.06"


def _freeze_filter(freeze_sec):
    return f"freezedetect=n=-60dB:d={freeze_sec}"


def _content_filter():
    return f"format=gray,lutyuv=y='if(gt(val,{CONTENT_Y}),255,0)',signalstats"


# ─────────────────────────────────────────────────────────
# 单项（各解码一遍；测试和临时排查用）
# ─────────────────────────────────────────────────────────
def black_segments(video):
    r = run(["ffmpeg", "-hide_banner", "-nostats", "-i", video, "-vf", _black_filter(), "-an", "-f", "null", "-"])
    return _parse_black(r.stderr)


def freeze_segments(video, freeze_sec=FREEZE_SEC):
    r = run(["ffmpeg", "-hide_banner", "-nostats", "-i", video, "-vf", _freeze_filter(freeze_sec), "-an", "-f", "null", "-"])
    return _parse_freeze(r.stderr)


def luma_series(video):
    """每帧的平均亮度（缩到 320 宽再算，快）。"""
    r = run(["ffmpeg", "-hide_banner", "-nostats", "-i", video, "-vf",
             f"scale={ANALYZE_W}:-2,signalstats,metadata=print:key=lavfi.signalstats.YAVG:file=-", "-an", "-f", "null", "-"])
    return _parse_yavg(r.stdout)


def content_series(video):
    """每帧里「有内容」的像素占比：亮度高过 CONTENT_Y 的像素（暗底最亮处也到不了；文字、线条、实拍都高过它）。"""
    r = run(["ffmpeg", "-hide_banner", "-nostats", "-i", video, "-vf",
             f"scale={ANALYZE_W}:-2,{_content_filter()},metadata=print:key=lavfi.signalstats.YAVG:file=-", "-an", "-f", "null", "-"])
    return [x / 255.0 for x in _parse_yavg(r.stdout)]


def find_flashes(luma, cuts, fps):
    """单帧亮度突变：和前后两帧都差得远、而前后两帧彼此接近（= 这一帧是多出来的）。镜头切换点不算。"""
    cut_frames = {round(c * fps) + d for c in cuts for d in (-1, 0, 1)}
    # 全白只在「一闪而过」时才算闪帧：连着白很多帧的是白底网页截图这类正常画面（2026-11-18 样片里一张白底网页被报了两百多条）
    max_run, white, i = max(1, round(WHITE_FLASH_SEC * fps)), set(), 0
    while i < len(luma):
        j = i
        while j < len(luma) and luma[j] >= WHITE_YAVG:
            j += 1
        if 0 < j - i <= max_run:
            white.update(range(i, j))
        i = max(j, i + 1)
    out = []
    for i in range(1, len(luma) - 1):
        a, b, c = luma[i - 1], luma[i], luma[i + 1]
        if i in white:
            out.append((i, f"整帧接近全白（亮度 {b:.0f}）"))
        elif b >= WHITE_YAVG:
            continue
        elif i not in cut_frames and abs(b - a) > FLASH_DELTA and abs(b - c) > FLASH_DELTA and abs(a - c) < FLASH_DELTA / 2:
            out.append((i, f"单帧亮度突变（{a:.0f} → {b:.0f} → {c:.0f}）"))
    return out


def find_empty_cuts(content, cuts, fps):
    """切镜后的第一帧是空画面：几乎没有内容像素，而十帧之后内容才出来。
    硬切进空画面再淡入，看起来像每次切镜闪了一下黑；闪帧检测为了不误报镜头切换，恰好不看切点这几帧，所以单独查。
    用「内容像素占比」而不是平均亮度：稀疏的正常画面（只有标题和坐标轴）平均亮度也很低，但内容像素明明白白在那里。
    cuts 的最后一个是片尾，不查。"""
    out = []
    for c in cuts[:-1]:
        i = round(c * fps)
        if i + EMPTY_SETTLE >= len(content):
            continue
        first, settled = max(content[i:i + 2]), content[i + EMPTY_SETTLE]     # 切点可能有一帧取整误差，取前两帧里内容多的
        if settled >= EMPTY_MIN_SETTLED and first < EMPTY_RATIO * settled:
            out.append((i, f"切镜后第一帧是空画面（内容像素 {first:.2%}，{EMPTY_SETTLE} 帧后 {settled:.2%}）"))
    return out


# ─────────────────────────────────────────────────────────
# 一遍解码做完
# ─────────────────────────────────────────────────────────
def analyze(video, freeze_sec=FREEZE_SEC, with_content=True):
    """一遍解码：黑屏段、静止段、每帧平均亮度、每帧内容像素占比。返回 {info, black, freeze, luma, content}。"""
    info = probe(video)
    tmp = tempfile.mkdtemp(prefix="visual_qc_")
    try:
        luma_f, cont_f = os.path.join(tmp, "luma.txt"), os.path.join(tmp, "content.txt")
        main_chain = (f"{_black_filter()},{_freeze_filter(freeze_sec)},signalstats,"
                      f"metadata=print:key=lavfi.signalstats.YAVG:file={luma_f}")
        if with_content:
            fc = (f"[0:v]scale={ANALYZE_W}:-2,split[a][b];[a]{main_chain}[x];"
                  f"[b]{_content_filter()},metadata=print:key=lavfi.signalstats.YAVG:file={cont_f}[y]")
            maps = ["-map", "[x]", "-f", "null", "-", "-map", "[y]", "-f", "null", "-"]
        else:
            fc = f"[0:v]scale={ANALYZE_W}:-2,{main_chain}[x]"
            maps = ["-map", "[x]", "-f", "null", "-"]
        r = run(["ffmpeg", "-hide_banner", "-nostats", "-i", video, "-an", "-filter_complex", fc] + maps)
        if r.returncode != 0:
            raise RuntimeError((r.stderr or "")[-400:])
        read = lambda p: open(p, encoding="utf-8").read() if os.path.exists(p) else ""        # noqa: E731
        return {"info": info, "black": _parse_black(r.stderr), "freeze": _parse_freeze(r.stderr),
                "luma": _parse_yavg(read(luma_f)), "content": [x / 255.0 for x in _parse_yavg(read(cont_f))]}
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def findings(an, cuts=(), empty_cuts=None):
    """analyze() 的结果 → (硬问题, 提醒)，都是给人看的中文句子。
    cuts：镜头切换点（秒），闪帧检测避开它们；empty_cuts：要查「切镜空帧」的硬切点（秒）——淡入淡出的切点别传进来。"""
    fps = an["info"]["fps"] or 30.0
    hard, soft = [], []
    for a, b in an["black"]:
        hard.append(f"黑屏 {a:.2f}–{b:.2f} 秒")
    for i, why in find_flashes(an["luma"], list(cuts), fps):
        hard.append(f"闪帧 @ {i / fps:.2f} 秒：{why}")
    if empty_cuts:
        for i, why in find_empty_cuts(an["content"], list(empty_cuts) + [float("inf")], fps):
            hard.append(f"切镜空帧 @ {i / fps:.2f} 秒：{why}")
    for a, b in an["freeze"]:
        soft.append(f"画面静止 {a:.2f}–{(b if b is not None else an['info']['duration']):.2f} 秒")
    return hard, soft


# ─────────────────────────────────────────────────────────
# 给人看的截图
# ─────────────────────────────────────────────────────────
def make_sheets(video, qc_dir, duration=None):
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


def make_stills(video, qc_dir, shots, scale_w=1280):
    """shots = [(文件名不带扩展名, 秒)] → 各截一张。"""
    out = []
    for name, t in shots:
        p = os.path.join(qc_dir, f"{name}.jpg")
        run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-ss", f"{max(0.0, t):.3f}", "-i", video,
             "-frames:v", "1", "-vf", f"scale={scale_w}:-2", "-q:v", "2", p])
        out.append(p)
    return out


def main(argv=None):
    ap = argparse.ArgumentParser(description="成片画面质检：黑屏 / 闪帧 / 静止 / 切镜空帧 + 逐秒截图检查表")
    ap.add_argument("video")
    ap.add_argument("--no-sheets", action="store_true", help="不出检查表")
    ap.add_argument("--freeze-sec", type=float, default=FREEZE_SEC, help="连续几秒不动算静止")
    ap.add_argument("--empty-cuts", default="", help="要查切镜空帧的硬切点（秒，逗号分隔）")
    a = ap.parse_args(argv)
    if not shutil.which("ffmpeg"):
        print("没有 ffmpeg，跳过画面质检", file=sys.stderr)
        return 0
    cuts = [float(x) for x in a.empty_cuts.split(",") if x.strip()]
    hard, soft = findings(analyze(a.video, a.freeze_sec), cuts, cuts)
    for x in hard:
        print(f"  ✗ {x}")
    for x in soft:
        print(f"  ⚠ {x}")
    n = 0
    if not a.no_sheets:
        qc_dir = os.path.join(os.path.dirname(os.path.abspath(a.video)), "qc")
        os.makedirs(qc_dir, exist_ok=True)
        n = len(make_sheets(a.video, qc_dir))
    print(f"[visual_qc] {len(hard)} 个硬问题，{len(soft)} 处提醒" + (f"；检查表 {n} 张 → {qc_dir}" if n else ""))
    return 1 if hard else 0


if __name__ == "__main__":
    sys.exit(main())
