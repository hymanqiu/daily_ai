#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
一手 AI 日报 · 新闻视频第四步：ffmpeg 合成（data/video_<date>.json → output/video/<date>/<date>.mp4）
══════════════════════════════════════════════════════════════════════════
吃下前三步的产物（每镜画面 shot_NN.png、narration.mp3、每镜 start/dur 与逐句 cues），出成片：

  时间线   [片头卡 2.5s] → 镜 1 → 镜 2 → … → 镜 N（+ 片尾停 1.5s）；镜头窗口 = [start_i, start_{i+1})，
           音轨整体延后片头时长。
  画面节拍 每镜按 ≈5 秒切成多段（scripts/video_beats.py）：主画面 → 这件事的配图轮流 → 推近 / 拉远交替；长截图按段数均分整页滚动。
  叠层     章节 / 数字 / 引语 = 真实画面底图 + 透明文字层 shot_NN_overlay.png，每段都叠上。
  动效     长截图：缓慢下滚（滚到页底的那一段停 1 秒）；其它：缓慢推近或拉远 5%；每镜第一段淡入、最后一段淡出，镜内硬切。
  原文划亮 网页截图镜头带 evidence（第二步挑出的原句 + 坐标）时，这一镜的第一段换成 fx_clips.py 的划亮片段 fx_NN.mp4
           「推近到原句 → 逐行划亮 → 其余淡化」（素材包里有且最新就复用，缺了在装有 Node 依赖时补渲），
           裁到段长、加同样的首尾淡入淡出后进 concat；拿不到片段（没依赖 / VIDEO_FX=0 / 渲染失败）→ 回退原来的下滚。
  字幕     逐句 ASS 烧录（底部居中、黑边描边）+ 来源角标（网页截图镜右上角「来源 · host」）；另出 .srt 供平台 CC。
  编码     两遍：每镜先各自渲染成无声小片段（并行友好、单镜失败可重做），concat 后一次性烧字幕、合音轨。

审核门控：分镜表 take_approved 不是 true（作者判断还是草稿）→ 拒绝出片（--allow-draft 可强制，本机试片用）。
依赖：ffmpeg（需 libass 烧字幕；没有 libass 就不烧、只出 .srt）。macOS 用 /opt/homebrew/opt/ffmpeg-full/bin。

用法：
  python scripts/build_news_video.py data/video_2026-10-07.json
  python scripts/build_news_video.py data/video_...json --allow-draft --keep-clips
环境变量：VIDEO_OUTPUT_DIR（默认 output/）、SUB_FONT（默认 CI Noto Sans CJK SC / macOS PingFang SC）、
         VIDEO_CRF（默认 20）、VIDEO_PRESET（默认 medium）、VIDEO_INTRO_SEC（默认 2.5）、VIDEO_TAIL_SEC（默认 1.5）、
         VIDEO_FX（默认 1；设 0 关掉原文划亮，全部走 ffmpeg）。
"""

import os
import re
import sys
import json
import shutil
import platform
import argparse
import datetime
import subprocess

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE)
from video_beats import expand  # noqa: E402
import fx_clips as FX  # noqa: E402

OUTPUT_BASE = os.path.abspath(os.environ.get("VIDEO_OUTPUT_DIR") or os.path.join(ROOT, "output"))
W, H, FPS = 1920, 1080, 30
INTRO_SEC = float(os.environ.get("VIDEO_INTRO_SEC") or 2.5)
TAIL_SEC = float(os.environ.get("VIDEO_TAIL_SEC") or 1.5)
FADE = 0.25
ZOOM = 0.05                                   # 卡片推近幅度
# 最终编码（全片一遍）：10-17 第一次 CI 实跑，medium / CRF 20 加上中间片段 fast 编码，合成一步就跑了 34 分钟。
CRF = os.environ.get("VIDEO_CRF") or "23"
PRESET = os.environ.get("VIDEO_PRESET") or "fast"
# 中间小片段最后还要整片重编码一次，只求快：ultrafast + 低 CRF（画质留给最终那一遍）；按 CPU 数并行渲染
CLIP_PRESET = os.environ.get("VIDEO_CLIP_PRESET") or "ultrafast"
CLIP_CRF = os.environ.get("VIDEO_CLIP_CRF") or "18"
JOBS = max(1, int(os.environ.get("VIDEO_JOBS") or (os.cpu_count() or 2)))
SUB_FONT = os.environ.get("SUB_FONT") or ("PingFang SC" if platform.system() == "Darwin" else "Noto Sans CJK SC")
SUB_SIZE = int(os.environ.get("SUB_FONTSIZE") or 58)
BADGE_SIZE = 30
MIN_SHOT = 0.8                                # 镜头窗口下限，防止 0 长度片段


# ─────────────────────────────────────────────────────────
# 时间线
# ─────────────────────────────────────────────────────────
def shot_windows(sl):
    """每镜在成片里的窗口（含片头偏移）。返回 [{id, start, dur, image, image_kind, image_h, host}]，
    以及片头时长（没有片头图 → 0）。窗口 = 本镜 start 到下一镜 start；最后一镜到音频结束 + 片尾停留。"""
    shots = [s for s in sl.get("shots", []) if s.get("start") is not None]
    if not shots:
        raise ValueError("分镜表没有时间轴（先跑 build_video_audio.py）")
    intro = INTRO_SEC if sl.get("intro_image") else 0.0
    audio_end = float((sl.get("audio") or {}).get("duration_sec") or (shots[-1]["start"] + shots[-1]["dur"]))
    wins = []
    for i, s in enumerate(shots):
        nxt = shots[i + 1]["start"] if i + 1 < len(shots) else audio_end + TAIL_SEC
        dur = max(nxt - s["start"], MIN_SHOT)
        wins.append({"id": s["id"], "kind": s.get("kind"), "start": round(intro + s["start"], 3), "dur": round(dur, 3),
                     "image": s.get("image"), "image_kind": s.get("image_kind"), "image_h": int(s.get("image_h") or H),
                     "host": s.get("host") or "", "overlay": s.get("overlay")})
    return wins, intro


def motion_filter(win):
    """按画面类型给动效的 ffmpeg 滤镜串（输入是 -loop 1 的静态图）。win 可带 scroll=(f0,f1)（长截图这一段滚整页路程的哪一截）
    和 zoom='in'/'out'（静态图推近 / 拉远）；没有这两个键时按旧规则：长截图整页下滚，其它推近。"""
    d = win["dur"]
    scroll = win.get("scroll")
    if scroll is None and "scroll" not in win and win["image_kind"] == "page" and win["image_h"] > H + 40:
        scroll = (0.0, 1.0)
    if scroll is not None and win["image_kind"] == "page" and win["image_h"] > H + 40:
        f0, f1 = scroll
        # 只有滚到页底的那一段才停 1 秒；中间段连续滚，下一段接着从这里开始
        hold = 1.0 if (f1 >= 0.999 and d > 3) else 0.0
        travel = max(d - hold, 0.5)
        return (f"scale={W}:-2,crop={W}:{H}:0:'(ih-oh)*({f0:.4f}+({f1:.4f}-{f0:.4f})*min(1,t/{travel:.3f}))'")
    # 卡片 / 推文 / og / 配图：居中缓慢推近（或拉远）ZOOM（scale 按帧求值，亚像素缩放，不抖）
    k = (f"(1+{ZOOM}*t/{d:.3f})" if win.get("zoom", "in") != "out" else f"(1+{ZOOM}*(1-t/{d:.3f}))")
    return (f"scale={W}:{H}:force_original_aspect_ratio=increase,crop={W}:{H},"
            f"scale=w='trunc(iw*{k}/2)*2':h=-2:eval=frame,crop={W}:{H}")


def clip_filter(win):
    """一段画面的滤镜串。淡入只在镜头第一段、淡出只在最后一段（镜内换画面是硬切）。"""
    d = win["dur"]
    parts = [motion_filter(win)]
    if win.get("first", True):
        parts.append(f"fade=t=in:st=0:d={FADE}")
    if win.get("last", True):
        parts.append(f"fade=t=out:st={max(d - FADE, 0):.3f}:d={FADE}")
    parts += [f"fps={FPS}", "format=yuv420p"]
    return ",".join(parts)


# ─────────────────────────────────────────────────────────
# 字幕
# ─────────────────────────────────────────────────────────
def _ass_time(sec):
    sec = max(sec, 0)
    h = int(sec // 3600); m = int(sec % 3600 // 60); s = sec % 60
    return f"{h}:{m:02d}:{s:05.2f}"


def _srt_time(sec):
    ms = int(round(max(sec, 0) * 1000))
    return f"{ms // 3600000:02d}:{ms % 3600000 // 60000:02d}:{ms % 60000 // 1000:02d},{ms % 1000:03d}"


def _esc_ass(s):
    return re.sub(r"[{}]", "", str(s or "")).replace("\\", "").replace("\n", " ").strip()


def ass_header():
    return (
        "[Script Info]\nScriptType: v4.00+\nPlayResX: 1920\nPlayResY: 1080\nWrapStyle: 0\nScaledBorderAndShadow: yes\n\n"
        "[V4+ Styles]\nFormat: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, "
        "Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, "
        "Alignment, MarginL, MarginR, MarginV, Encoding\n"
        # BorderStyle=3：每行字幕带半透明黑底框（BackColour 的 &H80 = 50% 透明），压在网页截图上也看得清；Outline=10 当内边距
        f"Style: Sub,{SUB_FONT},{SUB_SIZE},&H00FFFFFF,&H00FFFFFF,&H80000000,&H80000000,1,0,0,0,100,100,1,0,3,10,0,2,120,120,88,1\n"
        f"Style: Badge,{SUB_FONT},{BADGE_SIZE},&H00DDDDDD,&H00FFFFFF,&HA0000000,&H90000000,1,0,0,0,100,100,1,0,1,2,0,9,96,96,64,1\n\n"
        "[Events]\nFormat: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text\n"
    )


def build_subtitles(sl, wins, intro):
    """逐句字幕 + 截图镜的来源角标。返回 (ass_text, srt_text)。时间都含片头偏移。"""
    lines, srt, n = [], [], 0
    for s in sl.get("shots", []):
        for c in s.get("cues") or []:
            st, en = intro + c["start"], intro + c["start"] + c["dur"]
            text = _esc_ass(c["text"])
            if not text:
                continue
            lines.append(f"Dialogue: 0,{_ass_time(st)},{_ass_time(en)},Sub,,0,0,0,,{text}")
            n += 1
            srt.append(f"{n}\n{_srt_time(st)} --> {_srt_time(en)}\n{text}\n")
    for w in wins:
        if w["image_kind"] == "page" and w["host"]:       # 推文 / og 图片卡自带「来源」行，再叠一个会和日期撞
            lines.append(f"Dialogue: 1,{_ass_time(w['start'])},{_ass_time(w['start'] + w['dur'])},Badge,,0,0,0,,"
                         f"来源 · {_esc_ass(w['host'])}")
    return ass_header() + "\n".join(lines) + "\n", "\n".join(srt)


# ─────────────────────────────────────────────────────────
# ffmpeg
# ─────────────────────────────────────────────────────────
# 解码器对坏帧的逐包报错：同一句会刷上百行，把真正的错误挤出截取窗口（10-17 那次只看见这些，没看见致命原因）
NOISE_RE = re.compile(r"Header missing|Error submitting packet to decoder|Invalid data found when processing input|"
                      r"invalid new backstep|big_values too big|overread|Error while decoding stream")


def ffmpeg_error_text(stderr, limit=4000):
    """ffmpeg 报错去噪：重复的解码坏帧行折叠成一行计数，其余原样保留，取末尾 limit 字。"""
    keep, noise = [], 0
    for ln in (stderr or "").splitlines():
        if NOISE_RE.search(ln):
            noise += 1
        elif ln.strip():
            keep.append(ln)
    head = [f"（另有 {noise} 行解码坏帧警告已折叠）"] if noise else []
    return "\n".join(head + keep)[-limit:] or "（ffmpeg 没有输出报错）"


class FfmpegError(RuntimeError):
    def __init__(self, returncode, stderr, cmd):
        self.returncode, self.cmd = returncode, cmd
        sig = f"（被信号 {-returncode} 终止，可能是内存不足或被 kill）" if returncode < 0 else ""
        super().__init__(f"ffmpeg 退出码 {returncode}{sig}\n{ffmpeg_error_text(stderr)}")


def run_ffmpeg(args, cwd, timeout=3600):
    cmd = ["ffmpeg", "-hide_banner", "-loglevel", "error", "-y"] + args
    try:
        r = subprocess.run(cmd, cwd=cwd, capture_output=True, text=True, timeout=timeout)
    except subprocess.TimeoutExpired as e:
        raise FfmpegError(-9, f"超时 {timeout} 秒\n" + (e.stderr or "" if isinstance(e.stderr, str) else ""), cmd)
    if r.returncode != 0:
        raise FfmpegError(r.returncode, r.stderr, cmd)


def has_libass():
    try:
        out = subprocess.run(["ffmpeg", "-hide_banner", "-filters"], capture_output=True, text=True, timeout=20).stdout
        return bool(re.search(r"(?m)^\s*\S+\s+ass\s+", out))
    except Exception:
        return False


def render_clip(image_path, win, out_name, cwd, runner=run_ffmpeg, overlay_path=None):
    """一段画面 → 无声小片段。没有画面文件就用黑场；overlay_path（透明 PNG，章节 / 数字 / 引语的文字层）叠在上面。"""
    d = win["dur"]
    if image_path and os.path.exists(image_path):
        src = ["-loop", "1", "-framerate", str(FPS), "-t", f"{d:.3f}", "-i", image_path]
        if overlay_path and os.path.exists(overlay_path):
            src += ["-loop", "1", "-framerate", str(FPS), "-t", f"{d:.3f}", "-i", overlay_path]
            # clip_filter 的第一段是运动滤镜（含逗号）：整串当作背景链，叠层之后再做淡入淡出 / 帧率
            base = motion_filter(win)
            post = clip_filter(dict(win))[len(base) + 1:]
            fc = f"[0:v]{base}[b];[1:v]format=rgba[o];[b][o]overlay=0:0:format=auto,{post}[v]"
            runner(src + ["-filter_complex", fc, "-map", "[v]", "-c:v", "libx264", "-preset", CLIP_PRESET, "-crf", CLIP_CRF,
                          "-r", str(FPS), "-pix_fmt", "yuv420p", "-an", out_name], cwd)
            return
        vf = clip_filter(win)
    else:
        src = ["-f", "lavfi", "-t", f"{d:.3f}", "-i", f"color=c=black:s={W}x{H}:r={FPS}"]
        vf = f"fps={FPS},format=yuv420p"
    runner(src + ["-vf", vf, "-c:v", "libx264", "-preset", CLIP_PRESET, "-crf", CLIP_CRF, "-r", str(FPS),
                  "-pix_fmt", "yuv420p", "-an", out_name], cwd)


def render_fx_clip(clip_path, win, out_name, cwd, runner=run_ffmpeg):
    """原文划亮片段（fx_clips.py 出的 fx_NN.mp4，不带淡入淡出）→ 本段小片段：裁到段长，按与 render_clip 相同的规则
    在镜头首段淡入、末段淡出，编码参数与其它片段一致（concat 要求）。"""
    d = win["dur"]
    vf = [f"fps={FPS}"]
    if win.get("first", True):
        vf.append(f"fade=t=in:st=0:d={FADE}")
    if win.get("last", True):
        vf.append(f"fade=t=out:st={max(d - FADE, 0):.3f}:d={FADE}")
    vf.append("format=yuv420p")
    runner(["-i", clip_path, "-t", f"{d:.3f}", "-vf", ",".join(vf), "-c:v", "libx264", "-preset", CLIP_PRESET, "-crf", CLIP_CRF,
            "-r", str(FPS), "-pix_fmt", "yuv420p", "-an", out_name], cwd)


def render_intro(image_path, out_name, cwd, runner=run_ffmpeg):
    win = {"dur": INTRO_SEC, "image_kind": "card", "image_h": H}
    render_clip(image_path, win, out_name, cwd, runner)


def assemble(clip_names, audio_path, intro, ass_name, out_name, cwd, burn=True, runner=run_ffmpeg, total=None):
    """concat 所有片段 → 烧字幕 → 合音轨（延后片头时长，补静音到片尾）。
    total = 成片总时长（片头 + 各段之和）：音频用 apad=whole_dur 补到正好这么长、输出用 -t 截断。
    不能用「apad 无限补静音 + -shortest」：CI 的 ffmpeg 6.1.1 在滤镜图里不认这个截断，空转后报
    「Error while filtering: No space left on device」（退出码 228）——10-16 两次实跑都死在这里，Docker 里 10 秒的小样也能复现。"""
    listf = os.path.join(cwd, "clips.txt")
    with open(listf, "w", encoding="utf-8") as f:
        for c in clip_names:
            f.write(f"file '{c}'\n")
    vchain = f"[0:v]ass={ass_name},format=yuv420p[v]" if burn else "[0:v]format=yuv420p[v]"
    delay_ms = int(round(intro * 1000))
    achain = f"[1:a]adelay={delay_ms}:all=1,apad" + (f"=whole_dur={total:.3f}" if total else "") + "[a]"
    stop = ["-t", f"{total:.3f}"] if total else ["-shortest"]
    args = ["-f", "concat", "-safe", "0", "-i", "clips.txt", "-i", audio_path,
            "-filter_complex", f"{vchain};{achain}", "-map", "[v]", "-map", "[a]",
            "-c:v", "libx264", "-preset", PRESET, "-crf", CRF, "-pix_fmt", "yuv420p", "-r", str(FPS),
            "-c:a", "aac", "-b:a", "160k", "-ar", "48000"] + stop + ["-movflags", "+faststart", out_name]
    runner(args, cwd)


def probe(path):
    try:
        out = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration",
                              "-of", "default=noprint_wrappers=1:nokey=1", path],
                             capture_output=True, text=True, check=True, timeout=60)
        return round(float(out.stdout.strip()), 2)
    except Exception:
        return None


def _emit(ok, video_path=""):
    gh = os.environ.get("GITHUB_OUTPUT")
    if gh:
        with open(gh, "a", encoding="utf-8") as f:
            f.write(f"video_ok={'1' if ok else '0'}\n")
            if video_path:
                f.write(f"video_path={video_path}\n")


def build(sl, shots_dir, out_dir, allow_draft=False, keep_clips=False, log=print, runner=run_ffmpeg, burn=None, fx=None):
    """主流程。返回 video 元数据并写进 sl['video']。
    fx：原文划亮片段的渲染器（fx_clips.FxRenderer 或测试替身）；None = 需要补渲时环境具备就自动建一个。"""
    if not sl.get("take_approved") and not allow_draft:
        raise PermissionError("作者判断还没审核通过（take_approved 不是 true）→ 不出片。本机试片可加 --allow-draft。")
    audio = sl.get("audio") or {}
    audio_path = os.path.join(ROOT, audio["file"]) if audio.get("file") and not os.path.isabs(audio["file"]) else audio.get("file")
    if not audio_path or not os.path.exists(audio_path):
        alt = os.path.join(shots_dir, "narration.mp3")
        if os.path.exists(alt):
            audio_path = alt
        else:
            raise FileNotFoundError("找不到配音文件（先跑 build_video_audio.py）")
    if sl.get("intro_image") and not os.path.exists(os.path.join(shots_dir, sl["intro_image"])):
        log("提示：片头图不在，不加片头")
        sl["intro_image"] = None                     # 别渲染 2.5 秒黑场当片头
    wins, intro = shot_windows(sl)
    slug = sl.get("date", "") + (f"_{sl['edition']}" if sl.get("edition") else "")
    work = os.path.join(out_dir, "clips")
    os.makedirs(work, exist_ok=True)
    burn = has_libass() if burn is None else burn
    if not burn:
        log("提示：ffmpeg 无 libass，不烧字幕（.srt 已另出）")

    names = []
    if intro:
        render_intro(os.path.join(shots_dir, sl["intro_image"]), "intro.mp4", work, runner)
        names.append("intro.mp4")
        log(f"  [片头] {INTRO_SEC:.1f}s")
    missing = fx_done = 0
    segs = expand(wins, sl, exists=lambda n: os.path.exists(os.path.join(shots_dir, n)))
    # 原文划亮片段（fx_NN.mp4）：素材包里已有且最新就复用，缺了 / 过期了在环境具备时补渲；拿不到的镜头照旧下滚
    fx_ready = FX.ensure_clips(sl, segs, shots_dir, renderer=fx, log=log)
    def one(g):
        """渲染一段，返回 (片段名, 是否用了划亮片段, 日志行, 划亮失败提示)。各段互不依赖，可以并行。"""
        img = os.path.join(shots_dir, g["image"]) if g.get("image") else ""
        ov = os.path.join(shots_dir, g["overlay"]) if g.get("overlay") else None
        name = f"clip_{g['id']:02d}_{g['beat']}.mp4"
        tag, warn = "", ""
        clip = fx_ready.get(g["id"]) if g["beat"] == 0 else None
        if clip:
            try:
                render_fx_clip(os.path.join(shots_dir, clip["file"]), g, name, work, runner)
                tag = " +原文划亮"
            except Exception as e:
                warn = f"  [{g['id']:02d}] 原文划亮片段接入失败（{str(e)[-160:].strip()}）→ 照旧下滚"
        if not tag:
            render_clip(img, g, name, work, runner, overlay_path=ov)
        line = (f"  [{g['id']:02d}.{g['beat'] + 1}/{g['beats']}] {g['kind']:<10} {g['image_kind'] or '黑场':<6} {g['dur']:5.1f}s"
                + (" +叠层" if ov and os.path.exists(ov) else "") + tag)
        return name, bool(tag), line, warn

    for g in segs:
        img = os.path.join(shots_dir, g["image"]) if g.get("image") else ""
        if not (img and os.path.exists(img)):
            missing += 1
    # 真 ffmpeg 才并行（测试注入的假执行器按顺序跑，断言稳定）；片段名按 segs 顺序，concat 顺序不受并行影响
    jobs = JOBS if runner is run_ffmpeg else 1
    if jobs > 1:
        from concurrent.futures import ThreadPoolExecutor
        log(f"  并行渲染 {len(segs)} 段 · {jobs} 路 · 片段 {CLIP_PRESET}/CRF {CLIP_CRF} · 成片 {PRESET}/CRF {CRF}")
        with ThreadPoolExecutor(max_workers=jobs) as pool:
            results = list(pool.map(one, segs))
    else:
        results = [one(g) for g in segs]
    for name, used_fx, line, warn in results:
        if warn:
            log(warn)
        fx_done += used_fx
        names.append(name)
        log(line)

    ass_text, srt_text = build_subtitles(sl, wins, intro)
    ass_name, srt_name, mp4_name = f"{slug}.ass", f"{slug}.srt", f"{slug}.mp4"
    with open(os.path.join(work, ass_name), "w", encoding="utf-8") as f:
        f.write(ass_text)
    with open(os.path.join(out_dir, srt_name), "w", encoding="utf-8") as f:
        f.write(srt_text)
    total = round((INTRO_SEC if intro else 0.0) + sum(float(g["dur"]) for g in segs), 3)
    assemble(names, os.path.abspath(audio_path), intro, ass_name, os.path.join(out_dir, mp4_name), work, burn, runner, total=total)
    shutil.copy(os.path.join(work, ass_name), os.path.join(out_dir, ass_name))
    if not keep_clips:
        shutil.rmtree(work, ignore_errors=True)

    mp4 = os.path.join(out_dir, mp4_name)
    try:
        rel = os.path.relpath(mp4, ROOT)
    except ValueError:
        rel = mp4
    sl["video"] = {"file": rel, "srt": os.path.basename(srt_name), "duration_sec": probe(mp4),
                   "size_mb": round(os.path.getsize(mp4) / 1e6, 1) if os.path.exists(mp4) else None,
                   "shots": len(wins), "segments": len(segs), "missing_images": missing, "evidence_clips": fx_done,
                   "intro_sec": intro, "subtitles_burned": burn,
                   "rendered_at": datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds")}
    return sl["video"]


def main():
    ap = argparse.ArgumentParser(description="把分镜表合成为新闻视频")
    ap.add_argument("shotlist_path")
    ap.add_argument("--shots-dir", help="画面与配音所在目录（默认 output/video/<date>/）")
    ap.add_argument("--out-dir", help="成片输出目录（默认同 shots-dir）")
    ap.add_argument("--allow-draft", action="store_true", help="判断未审核也出片（本机试片用）")
    ap.add_argument("--keep-clips", action="store_true", help="保留每镜的中间片段")
    args = ap.parse_args()

    with open(args.shotlist_path, encoding="utf-8") as f:
        sl = json.load(f)
    slug = sl.get("date", "") + (f"_{sl['edition']}" if sl.get("edition") else "")
    shots_dir = os.path.abspath(args.shots_dir or (os.path.join(ROOT, sl["shots_dir"]) if sl.get("shots_dir") and not os.path.isabs(sl["shots_dir"])
                                                  else sl.get("shots_dir") or os.path.join(OUTPUT_BASE, "video", slug)))
    out_dir = os.path.abspath(args.out_dir or shots_dir)
    if not shutil.which("ffmpeg"):
        print("提示：未找到 ffmpeg，跳过合成。", file=sys.stderr)
        _emit(False)
        sys.exit(0)
    try:
        v = build(sl, shots_dir, out_dir, allow_draft=args.allow_draft, keep_clips=args.keep_clips)
    except PermissionError as e:
        print(f"跳过：{e}", file=sys.stderr)
        _emit(False)
        sys.exit(0)
    except Exception as e:
        print(f"错误：合成失败：{type(e).__name__}\n{e}", file=sys.stderr)
        _emit(False)
        sys.exit(3)
    with open(args.shotlist_path, "w", encoding="utf-8") as f:
        json.dump(sl, f, ensure_ascii=False, indent=2)
    _emit(True, os.path.join(out_dir, os.path.basename(v["file"])))
    print(f"成片 ✓ {v['file']} · {v['duration_sec']}s · {v['size_mb']} MB · {v['shots']} 镜"
          + (f" · {v['missing_images']} 镜黑场" if v["missing_images"] else "")
          + (f" · {v['evidence_clips']} 镜原文划亮" if v["evidence_clips"] else "")
          + ("" if v["subtitles_burned"] else " · 未烧字幕"))


if __name__ == "__main__":
    main()
