#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
AI内参日报 · 播客视频版生成（单人讲述，NeuronX 黑白风，供 YouTube/B站）
══════════════════════════════════════════════════════════════════════════
吃下当天的 digest JSON（build_audio.py 已回填 podcast.audio + podcast.segments），产出：
  1. 字幕：output/<slug>.ass（烧录用）+ output/<slug>.srt（可单独传平台 CC）
  2. 背景：1920×1080 NeuronX 品牌图（纯黑 + 白字 + 神经网络 + 当期标题 + 单人主讲），Playwright 渲染
  3. 视频：output/<slug>.mp4 —— ffmpeg：背景(循环) + 音频波形动画(showwaves,白) + 烧录字幕 + 音频

与 daily-stock 的区别：**单人讲述**（非双主持人对话）——字幕单一样式、背景只有一位主讲。
视频【不进 site/】（体积大），作为 GitHub Actions 产物下载后手动传视频平台。
字幕时序：段边界用 segments 的实测时长（精确），段内部按句子字数比例细分（无逐词时间戳时最稳的近似）。

依赖：ffmpeg（CI 需另装 fonts-noto-cjk + fc-cache，字体名见 SUB_FONT）；Playwright（已装）。
用法：
  python scripts/build_podcast_video.py data/digest_2026-06-23.json
"""

import os
import re
import sys
import json
import base64
import argparse
import datetime
import subprocess

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
SITE_DIR = os.path.abspath(os.environ.get("SITE_DIR", os.path.join(ROOT, "site")))
AUDIO_DIR = os.path.join(SITE_DIR, "audio")
OUTPUT_DIR = os.path.abspath(os.environ.get("VIDEO_OUTPUT_DIR") or os.path.join(ROOT, "output"))
ASSETS_DIR = os.path.join(ROOT, "assets")
WEEKDAYS = ["周一", "周二", "周三", "周四", "周五", "周六", "周日"]

W, H = 1920, 1080
WAVE_W, WAVE_H, WAVE_Y = 1200, 130, 720          # 波形条带（ffmpeg overlay 位置）
FPS = 30
_ENC_V = ["-c:v", "libx264", "-profile:v", "high", "-preset", "medium", "-crf", "18",
          "-pix_fmt", "yuv420p", "-r", str(FPS), "-g", str(FPS * 2)]
_ENC_A = ["-c:a", "aac", "-b:a", "192k", "-ar", "48000"]
SUB_FONT = os.environ.get("SUB_FONT") or "Noto Sans CJK SC"   # CI 装 fonts-noto-cjk 后的 family 名
SUB_FONTSIZE = int(os.environ.get("SUB_FONTSIZE") or 60)
SUB_MARGIN_V = int(os.environ.get("SUB_MARGIN_V") or 110)
MAX_CUE_CHARS = 24                                # 单条字幕触发切分的可见字数阈值

KICKER = os.environ.get("PODCAST_VIDEO_KICKER") or "NEURONX · 深度解读"
NARRATOR_NAME = os.environ.get("PODCAST_NARRATOR_NAME") or "AI内参"
NARRATOR_ROLE = os.environ.get("PODCAST_NARRATOR_ROLE") or "深度解读 · 单人讲述"
WAVE_COLOR = os.environ.get("PODCAST_WAVE_COLOR") or "0xf2f2f2"   # 黑底白线（ffmpeg 用 0xRRGGBB）


# ─────────────────────────────────────────────────────────
# 字幕：segments → cues（按句切分 + 按字数比例分配时长）→ .ass / .srt
# ─────────────────────────────────────────────────────────
def visible_len(s):
    """近似朗读时长权重：CJK 字记 1，ASCII 非空白非标点记 0.5，标点/空白记 0；下限 1。"""
    n = 0.0
    for ch in s:
        if ch.isspace():
            continue
        o = ord(ch)
        if o > 0x2E7F:
            n += 1.0
        elif ch.isalnum():
            n += 0.5
    return max(n, 1.0)


def _split_sentences(text, max_chars):
    """先按句末标点切；过长句按次级标点切；仍过长按字数硬切。"""
    primary = re.split(r"(?<=[。！？!?；;…])", text)
    out = []
    for seg in primary:
        seg = seg.strip()
        if not seg:
            continue
        if visible_len(seg) <= max_chars:
            out.append(seg)
            continue
        for sub in re.split(r"(?<=[，、,—])", seg):
            sub = sub.strip()
            if not sub:
                continue
            if visible_len(sub) <= max_chars:
                out.append(sub)
            else:
                step = max(int(max_chars), 8)
                out += [sub[i:i + step] for i in range(0, len(sub), step)]
    return [s for s in out if s.strip()]


def _allocate_cues(seg):
    """把一段按句切成多条字幕，时长在 [start, start+dur] 内按字数比例分配（累计取整防漂移）。"""
    text = (seg.get("text") or "").strip()
    sents = _split_sentences(text, MAX_CUE_CHARS) or [text]
    weights = [visible_len(s) for s in sents]
    C = sum(weights) or 1.0
    t0 = round(seg["start"] * 1000)
    dur = round(seg.get("dur", 0) * 1000)
    cues, prefix, prev = [], 0.0, t0
    for i, s in enumerate(sents):
        prefix += weights[i]
        boundary = t0 + (dur if i == len(sents) - 1 else round(dur * prefix / C))
        start, end = prev, max(boundary, prev + 1)
        cues.append({"start": start, "end": end, "text": s})
        prev = end
    return cues


def cues_from_segments(segments):
    out = []
    for seg in segments:
        if (seg.get("text") or "").strip():
            out.extend(_allocate_cues(seg))
    return out


def _ms_to_ass(ms):
    cs = (ms // 10) % 100; s = (ms // 1000) % 60; m = (ms // 60000) % 60; h = ms // 3600000
    return f"{h}:{m:02d}:{s:02d}.{cs:02d}"


def _ms_to_srt(ms):
    msec = ms % 1000; s = (ms // 1000) % 60; m = (ms // 60000) % 60; h = ms // 3600000
    return f"{h:02d}:{m:02d}:{s:02d},{msec:03d}"


def _esc_ass(s):
    return s.replace("{", "｛").replace("}", "｝").strip()


def _ass_header():
    # NeuronX 黑底主题：白字 + 黑色描边 + 半透明阴影，在纯黑舞台与白色波形上都清晰。ABGR &HAABBGGRR。
    return (
        "[Script Info]\n"
        "ScriptType: v4.00+\nWrapStyle: 2\nScaledBorderAndShadow: yes\n"
        f"PlayResX: {W}\nPlayResY: {H}\n\n"
        "[V4+ Styles]\n"
        "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, "
        "BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, "
        "BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding\n"
        f"Style: Narr,{SUB_FONT},{SUB_FONTSIZE},&H00FFFFFF,&H000000FF,&H00000000,&H64000000,"
        f"0,0,0,0,100,100,0,0,1,4,2,2,200,200,{SUB_MARGIN_V},1\n\n"
        "[Events]\n"
        "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text\n"
    )


def write_ass(cues, path):
    with open(path, "w", encoding="utf-8") as f:
        f.write(_ass_header())
        for c in cues:
            f.write(f"Dialogue: 0,{_ms_to_ass(c['start'])},{_ms_to_ass(c['end'])},Narr,"
                    f",0,0,0,,{_esc_ass(c['text'])}\n")


def write_srt(cues, path):
    with open(path, "w", encoding="utf-8") as f:
        for i, c in enumerate(cues, 1):
            f.write(f"{i}\n{_ms_to_srt(c['start'])} --> {_ms_to_srt(c['end'])}\n{c['text'].strip()}\n\n")


# ─────────────────────────────────────────────────────────
# 背景图：NeuronX 黑白品牌 + 单人主讲 + 当期标题（Playwright 渲染 PNG）
# ─────────────────────────────────────────────────────────
def _img_data_uri(path):
    if not (path and os.path.exists(path)):
        return ""
    ext = path.lower().rsplit(".", 1)[-1]
    mime = {"png": "image/png", "webp": "image/webp", "jpg": "image/jpeg", "jpeg": "image/jpeg"}.get(ext, "image/png")
    with open(path, "rb") as f:
        return f"data:{mime};base64," + base64.b64encode(f.read()).decode("ascii")


NEURON_SVG = """<svg class="net {cls}" viewBox="0 0 300 240" xmlns="http://www.w3.org/2000/svg">
  <g>
    <line x1="150" y1="110" x2="40" y2="40"/><line x1="150" y1="110" x2="118" y2="28"/>
    <line x1="150" y1="110" x2="252" y2="52"/><line x1="150" y1="110" x2="284" y2="138"/>
    <line x1="150" y1="110" x2="214" y2="212"/><line x1="150" y1="110" x2="96" y2="206"/>
    <line x1="150" y1="110" x2="22" y2="128"/><line x1="118" y1="28" x2="252" y2="52"/>
    <line x1="252" y1="52" x2="284" y2="138"/><line x1="214" y1="212" x2="96" y2="206"/>
    <line x1="40" y1="40" x2="22" y2="128"/>
  </g>
  <circle class="soma" cx="150" cy="110" r="8"/>
  <circle cx="40" cy="40" r="3.6"/><circle cx="118" cy="28" r="3"/><circle cx="252" cy="52" r="4"/>
  <circle cx="284" cy="138" r="3"/><circle cx="214" cy="212" r="3.6"/><circle cx="96" cy="206" r="2.6"/>
  <circle cx="22" cy="128" r="3"/>
</svg>"""

BG_TEMPLATE = """<!DOCTYPE html>
<html lang="zh-CN"><head><meta charset="UTF-8">
<link href="https://fonts.googleapis.com/css2?family=Noto+Sans+SC:wght@500;700;900&family=Spline+Sans+Mono:wght@500;700&display=swap" rel="stylesheet">
<style>
  :root{--ink:#ffffff;--muted:#8b8b90;}
  *{box-sizing:border-box;margin:0;padding:0}
  html,body{width:1920px;height:1080px;overflow:hidden}
  .stage{width:1920px;height:1080px;position:relative;overflow:hidden;
    background:radial-gradient(1500px 900px at 50% 28%, #16161b 0%, #08080a 55%, #000 100%);
    color:var(--ink);font-family:"Noto Sans SC",sans-serif;}
  .net{position:absolute;}
  .net.tr{top:-50px;right:-40px;width:780px;opacity:.16;transform:rotate(8deg);}
  .net.bl{bottom:-80px;left:-70px;width:560px;opacity:.10;transform:rotate(-12deg);}
  .net line{stroke:#fff;stroke-width:1.2;}
  .net circle{fill:#fff;}
  .net .soma{filter:drop-shadow(0 0 10px rgba(255,255,255,.6));}
  .logo{position:absolute;top:54px;left:70px;height:84px;display:flex;align-items:center;gap:18px;}
  .logo img{height:84px;width:auto;display:block;}
  .logo .wm{font-weight:900;font-size:42px;letter-spacing:-1px;color:#fff;}
  .kicker{position:absolute;top:72px;left:0;width:100%;text-align:center;
    font-family:"Spline Sans Mono",monospace;font-weight:700;letter-spacing:.42em;
    color:var(--muted);font-size:23px;text-transform:uppercase;}
  .title{position:absolute;top:188px;left:50%;transform:translateX(-50%);width:1500px;text-align:center;
    font-family:"Noto Sans SC",sans-serif;font-weight:900;font-size:80px;line-height:1.18;
    letter-spacing:-1px;color:#fff;text-shadow:0 4px 40px rgba(0,0,0,.6);
    display:-webkit-box;-webkit-line-clamp:2;-webkit-box-orient:vertical;overflow:hidden;}
  .date{position:absolute;top:392px;left:0;width:100%;text-align:center;color:var(--muted);
    font-size:25px;font-family:"Spline Sans Mono",monospace;letter-spacing:.06em;}
  .host{position:absolute;top:452px;left:50%;transform:translateX(-50%);
    display:flex;flex-direction:column;align-items:center;gap:16px;}
  .ring{width:176px;height:176px;border-radius:50%;padding:3px;
    background:linear-gradient(135deg,#6a6a72,#dedede);box-shadow:0 0 34px rgba(255,255,255,.12);}
  .ring img,.ring .ph{width:100%;height:100%;border-radius:50%;object-fit:cover;display:block;background:#0c0c0e;}
  .ring .ph{color:#cfcfd4;font-weight:900;font-size:76px;display:flex;align-items:center;justify-content:center;}
  .nm{font-size:32px;font-weight:700;color:#fff;}
  .ro{font-size:18px;color:var(--muted);font-family:"Spline Sans Mono",monospace;
    letter-spacing:.14em;text-transform:uppercase;}
  .foot{position:absolute;bottom:38px;left:0;width:100%;text-align:center;color:var(--muted);
    font-size:20px;font-family:"Spline Sans Mono",monospace;letter-spacing:.04em;}
  .foot b{color:#fff;font-weight:700;}
</style></head>
<body>
  <div class="stage">
    {{NET}}
    {{LOGO}}
    <div class="kicker">{{KICKER}}</div>
    <div class="title">{{TITLE}}</div>
    <div class="date">{{DATE}}</div>
    <div class="host">{{AVATAR}}<div class="nm">{{NAME}}</div><div class="ro">{{ROLE}}</div></div>
    <div class="foot">公开信息梳理 · 每条均附原始链接　·　<b>NeuronX · AI内参日报</b></div>
  </div>
</body></html>"""


def build_bg_html(ctx):
    import html as htmlmod
    e = htmlmod.escape
    logo = (f'<div class="logo"><img src="{ctx["logo"]}"><span class="wm">AI内参日报</span></div>'
            if ctx.get("logo") else '<div class="logo"><span class="wm">NeuronX · AI内参日报</span></div>')
    avatar = (f'<div class="ring"><img src="{ctx["avatar"]}"></div>' if ctx.get("avatar")
              else f'<div class="ring"><div class="ph">{e(NARRATOR_NAME[:1])}</div></div>')
    net = NEURON_SVG.format(cls="tr") + NEURON_SVG.format(cls="bl")
    return (BG_TEMPLATE
            .replace("{{NET}}", net)
            .replace("{{LOGO}}", logo)
            .replace("{{KICKER}}", e(KICKER))
            .replace("{{TITLE}}", e(ctx["title"]))
            .replace("{{DATE}}", e(ctx["date"]))
            .replace("{{AVATAR}}", avatar)
            .replace("{{NAME}}", e(NARRATOR_NAME))
            .replace("{{ROLE}}", e(NARRATOR_ROLE)))


def render_background(out_png, ctx):
    from playwright.sync_api import sync_playwright
    doc = build_bg_html(ctx)

    def _run(launch):
        with sync_playwright() as p:
            browser = launch(p)
            try:
                page = browser.new_page(viewport={"width": W, "height": H}, device_scale_factor=1)
                try:
                    page.set_content(doc, wait_until="networkidle", timeout=20000)
                    page.evaluate("() => document.fonts.ready")
                except Exception as e:
                    print(f"提示：背景等字体/网络超时，按现状截图（{e}）", file=sys.stderr)
                page.screenshot(path=out_png, clip={"x": 0, "y": 0, "width": W, "height": H})
            finally:
                browser.close()
    try:
        _run(lambda p: p.chromium.launch())
    except Exception:
        _run(lambda p: p.chromium.launch(channel="chrome"))


# ─────────────────────────────────────────────────────────
# ffmpeg：背景(循环) + 波形动画 + 烧录字幕 + 音频 → mp4
# ─────────────────────────────────────────────────────────
def _has_ass_filter():
    """探测 ffmpeg 是否带 libass（ass 烧录滤镜）。无 libass（如部分 macOS brew 包）时跳过烧录，
    仍出「背景+波形+音频」视频，字幕走单独的 .srt（可作为 CC 轨另传平台）。"""
    try:
        out = subprocess.run(["ffmpeg", "-hide_banner", "-filters"],
                             capture_output=True, text=True, timeout=20).stdout
        return bool(re.search(r"(?m)^\s*\S+\s+ass\s+\w+->\w+", out))
    except Exception:
        return False


def render_main(bg_name, audio_abs, ass_name, out_name, cwd):
    """背景 + 白色波形(淡入) + 烧录字幕(有 libass 时) + 音频。cwd 内用 basename，规避 ass= 滤镜路径转义坑。"""
    burn = _has_ass_filter()
    wave_bg = (
        f"[1:a]showwaves=s={WAVE_W}x{WAVE_H}:mode=cline:colors={WAVE_COLOR}:rate={FPS}:scale=lin:draw=full,"
        "tmix=frames=3:weights='1 1 1',fade=t=in:st=0:d=0.5:alpha=1,format=rgba[wave];"
        f"[0:v]scale={W}:{H},setsar=1,fps={FPS},format=rgba[bg];"
        f"[bg][wave]overlay=x=(W-w)/2:y={WAVE_Y}:shortest=1:format=auto[bgw];"
    )
    fc = wave_bg + (f"[bgw]ass={ass_name},format=yuv420p,setsar=1[v]" if burn
                    else "[bgw]format=yuv420p,setsar=1[v]")
    if not burn:
        print("提示：当前 ffmpeg 无 libass，视频不烧录字幕（.srt 已另出，可作为 CC 轨上传）。",
              file=sys.stderr)
    cmd = (["ffmpeg", "-y", "-loop", "1", "-framerate", str(FPS), "-i", bg_name, "-i", audio_abs,
            "-filter_complex", fc, "-map", "[v]", "-map", "1:a"]
           + _ENC_V + _ENC_A + ["-movflags", "+faststart", "-shortest", out_name])
    subprocess.run(cmd, cwd=cwd, check=True, capture_output=True, timeout=3600)


def _emit(ok, video_path=""):
    """始终把 video_ok 写进 GITHUB_OUTPUT（成功/跳过/失败都写），让工作流的 upload-artifact
    条件 steps.video.outputs.video_ok=='1' 永远有确定值，不依赖「未定义输出」。"""
    gh = os.environ.get("GITHUB_OUTPUT")
    if gh:
        with open(gh, "a", encoding="utf-8") as f:
            f.write(f"video_ok={'1' if ok else '0'}\n")
            if video_path:
                f.write(f"video_path={video_path}\n")


def main():
    ap = argparse.ArgumentParser(description="生成单人播客视频版（波形 + 字幕 + NeuronX 背景）")
    ap.add_argument("digest_path", help="data/digest_<date>.json")
    ap.add_argument("--keep-bg", action="store_true", help="保留临时背景 PNG（调试用）")
    args = ap.parse_args()

    if not os.path.exists(args.digest_path):
        print(f"错误：找不到 {args.digest_path}", file=sys.stderr)
        sys.exit(1)
    with open(args.digest_path, encoding="utf-8") as f:
        digest = json.load(f)

    date_iso = digest.get("date")
    if not date_iso:
        print("错误：digest 缺少 date", file=sys.stderr)
        sys.exit(1)
    edition = digest.get("edition", "")
    slug = date_iso + (f"_{edition}" if edition else "")
    pod = digest.get("podcast") or {}
    segments = pod.get("segments") or []
    audio_name = pod.get("audio") or ""
    audio_mp3 = os.path.join(AUDIO_DIR, audio_name) if audio_name else ""

    if not (audio_name and os.path.exists(audio_mp3) and segments):
        print("提示：本期没有音频或缺少 segments（需先跑 build_audio.py），跳过视频生成。", file=sys.stderr)
        _emit(False)
        sys.exit(0)

    os.makedirs(OUTPUT_DIR, exist_ok=True)
    ass_name, srt_name = f"{slug}.ass", f"{slug}.srt"
    bg_name, mp4_name = f"bg_{slug}.png", f"{slug}.mp4"

    # 1) 字幕
    cues = cues_from_segments(segments)
    write_ass(cues, os.path.join(OUTPUT_DIR, ass_name))
    write_srt(cues, os.path.join(OUTPUT_DIR, srt_name))
    print(f"字幕已生成：{ass_name} / {srt_name}（{len(cues)} 条）")

    # 2) 背景
    y, m, d = date_iso.split("-")
    wd = WEEKDAYS[datetime.date(int(y), int(m), int(d)).weekday()]
    ctx = {
        "title": re.sub("<[^>]+>", "", digest.get("headline", "AI 今日要闻")),
        "date": f"{int(y)}.{int(m):02d}.{int(d):02d} · {wd}",
        # 主讲头像：自定义 PODCAST_NARRATOR_AVATAR > assets/narrator.png > 回退 NeuronX icon
        "avatar": (_img_data_uri(os.environ.get("PODCAST_NARRATOR_AVATAR"))
                   or _img_data_uri(os.path.join(ASSETS_DIR, "narrator.png"))
                   or _img_data_uri(os.path.join(ASSETS_DIR, "neuronx_icon.png"))),
        "logo": _img_data_uri(os.path.join(ASSETS_DIR, "neuronx_icon.png")),
    }
    try:
        render_background(os.path.join(OUTPUT_DIR, bg_name), ctx)
        print(f"背景图已渲染：{bg_name}")
    except ImportError:
        print("警告：未安装 playwright，无法渲染背景，跳过视频。", file=sys.stderr)
        _emit(False)
        sys.exit(0)
    except Exception as e:
        print(f"警告：背景渲染失败（{e}），跳过视频。", file=sys.stderr)
        _emit(False)
        sys.exit(0)

    # 3) ffmpeg 合成
    try:
        render_main(bg_name, os.path.abspath(audio_mp3), ass_name, mp4_name, cwd=OUTPUT_DIR)
    except FileNotFoundError:
        print("警告：未找到 ffmpeg，跳过视频合成。", file=sys.stderr)
        _emit(False)
        sys.exit(0)
    except subprocess.CalledProcessError as e:
        err = (e.stderr or b"").decode("utf-8", "ignore")[-800:]
        print(f"警告：视频合成失败，跳过。\n{err}", file=sys.stderr)
        _emit(False)
        sys.exit(0)

    if not args.keep_bg:
        bgp = os.path.join(OUTPUT_DIR, bg_name)
        if os.path.exists(bgp):
            os.remove(bgp)

    mp4_path = os.path.join(OUTPUT_DIR, mp4_name)
    ok = os.path.exists(mp4_path)
    size_mb = os.path.getsize(mp4_path) / 1e6 if ok else 0
    print(f"视频已生成 ✓ {mp4_path}（{size_mb:.1f} MB）— 作为 Actions 产物下载后传视频平台。")
    _emit(ok, mp4_path if ok else "")


if __name__ == "__main__":
    main()
