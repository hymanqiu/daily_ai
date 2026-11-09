#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
一手 AI 日报 · 新闻视频竖屏试水版（data/video_<date>.json → output/video/<date>/vertical/）
══════════════════════════════════════════════════════════════════════════
给小红书 / 抖音试水用的快速版：不重写旁白、不重新配音，把横屏成片裁成 4:3 放大进 1080×1920 的竖屏里——

  ┌────────────────┐  y 0~200    留空（平台顶部状态栏 / 返回键）
  │ AI晨读 · 每日晨…│  y ≈210     账号名 + 合集小字 + 日期
  │ 这件事的标题    │  y ≈270~    大标题（换到哪件事就换哪件的标题；片头 / 开场 / 收尾用整期标题），最多 2 行
  │┌──────────────┐│  y 500~1310 横屏画面裁 4:3（1080×810，不带字幕的干净版）：素材镜居中裁、左右各裁掉 1/8；
  ││              ││             文字卡（片头 / 开场 / 章节 / 数字 / 引语 / 收尾，字都靠左排）靠左裁，只裁掉右边的配图
  ││              ││
  │└──────────────┘│
  │       来源 · x  │             截图 / 推文 / og 镜的来源角标
  │   逐句大字幕     │  y ≈1380~   最多 3 行，顶对齐往下长
  │                │  y >1560    尽量留空（平台底部的文案 / 按钮区，右侧按钮列也避开）
  └────────────────┘
  画面以外不是纯黑：同一画面放大铺满、模糊压暗做底（10-26 样片：1080×608 的横条只占屏幕 1/3，截图里的字手机上读不出）。
  章节卡（「02 / 04」+ 小标题）在竖屏里不要：单件是独立一条，「第 2 件 / 共 4 件」说不通，顶部大标题也已经写了是哪件事；
  章节镜改放这件事的第一张素材画面（vertical_shots）。

步骤：
  1. 干净横屏：build_news_video.build(burn=False) 用素材包重渲一遍不烧字幕的横屏（缓存在 vertical/clean.mp4，
     分镜表 / 素材没变就复用；横屏成片本身不动，分镜表也不回写）。
  2. 竖屏合成：黑底 + 横屏缩放居中 + ASS（标题 / 字幕 / 角标，中文按字数手动折行，libass 不会给中文断行）。
  --story s2 只出这一件事那几镜（从它的章节镜到最后一镜）。单件是独立的一条视频，开头的串场话（「接下来，」「另外，」
  「再来看 vLLM。」）从配音原轨的停顿处切掉、字幕同步删字；找不到可靠的停顿就保留（日志里有 ⚠️）。

依赖：素材包（编辑台「下载素材包」，或 gh run download -n news-pack-<date>）落在 output/video/<date>/；
     ffmpeg 要带 libass（macOS 用 /opt/homebrew/opt/ffmpeg-full/bin）。

用法：
  python scripts/build_vertical_video.py data/video_2026-10-18.json               # 整期 → <date>_vertical.mp4
  python scripts/build_vertical_video.py data/video_2026-10-18.json --story s1    # 单件 → <date>_s1_vertical.mp4
  python scripts/build_vertical_video.py data/video_...json --story all           # 每件事各出一条
"""

import os
import re
import sys
import copy
import json
import hashlib
import argparse
import shutil
import subprocess

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE)
import build_news_video as V  # noqa: E402
from build_xhs import ACCOUNT_ZH, COLLECTION_ZH  # noqa: E402  竖屏发小红书 / 抖音，用账号人设而不是 NeuronX
from brand import BRAND_ZH, PRODUCT_ZH  # noqa: E402

# 顶部那行写谁、文件名后缀：xhs = 小红书 / 抖音（账号人设），neuronx = YouTube Shorts（和横屏日播同一个频道，用 NeuronX）
BRANDS = {
    "xhs": (f"{ACCOUNT_ZH} · {COLLECTION_ZH}", "_vertical"),
    "neuronx": (f"{BRAND_ZH} · {PRODUCT_ZH}", "_shorts"),
}

VW, VH = 1080, 1920
VID_Y = 500                                   # 横屏画面顶边
VID_H = VW * 3 // 4                           # 810：横屏居中裁 4:3 再缩到 1080 宽
CROP_W = V.H * 4 // 3                         # 裁 4:3 时在横屏原画幅里留下的宽度
FILL_BLUR, FILL_DARK = 18, 0.2                # 铺底：模糊半径（在 1/4 尺寸上）、亮度系数（白底网页也要压到白字看得清）
LEFT_KINDS = ("card", "bg")                   # 文字卡：靠左裁
TITLE_Y, TITLE_SIZE, TITLE_LINES = 270, 84, 2
TOP_SIZE = 34
SUB_Y, SUB_SIZE, SUB_LINES = 1380, 72, 3
LAYOUT = "4x3-fill-nochapter"                 # 改了干净横屏的取景 / 章节镜处理就换一个值，让 clean.mp4 缓存失效
BADGE_SIZE = 30
SIDE = 64                                     # 左右边距（右侧再让出平台按钮列）
GLYPH = 0.72                                  # 中文字实际占宽 / 字号（PingFang、思源黑体实测约 0.72）
CRF = os.environ.get("VERTICAL_CRF") or "20"

PUNCT_HEAD = set("，。、；：！？）》」』”’,.;:!?)%")    # 不能出现在行首的标点


# ─────────────────────────────────────────────────────────
# 折行
# ─────────────────────────────────────────────────────────
def _tokens(text):
    """中文逐字、英文 / 数字整词（不拆单词），每个 token 带显示宽度（中文 1、半角 0.5）。"""
    out = []
    for m in re.finditer(r"[A-Za-z0-9][A-Za-z0-9.\-_+/']*|\s+|.", text):
        t = m.group(0)
        if t.isspace():
            out.append((" ", 0.3))
        else:
            out.append((t, sum(1.0 if ord(ch) > 0x2E7F else 0.5 for ch in t)))
    return out


def wrap(text, per_line, max_lines):
    """按显示宽度折成均衡的几行（不是贪心填满第一行），标点不落行首；超出 max_lines 就在最后一行截断加省略号。"""
    text = re.sub(r"\s+", " ", str(text or "")).strip()
    toks = _tokens(text)
    total = sum(w for _, w in toks)
    if total <= per_line:
        return [text]
    n = min(int(-(-total // per_line)), max_lines)
    target = total / n
    lines, cur, cw = [], [], 0.0
    for t, w in toks:
        if cur and cw + w > target + 0.5 and len(lines) < n - 1 and t not in PUNCT_HEAD:
            lines.append("".join(cur).strip())
            cur, cw = [], 0.0
        cur.append(t)
        cw += w
        if t in "，；：、" and cw >= target - 3 and len(lines) < n - 1:      # 目标宽度附近有逗号就在逗号后断，不拆词
            lines.append("".join(cur).strip())
            cur, cw = [], 0.0
    lines.append("".join(cur).strip())
    if sum(w for t, w in _tokens(lines[-1])) > per_line + 0.5:       # 最后一行装不下（超过 max_lines）→ 截断
        keep, acc = [], 0.0
        for t, w in _tokens(lines[-1]):
            if acc + w > per_line - 1:
                break
            keep.append(t)
            acc += w
        lines[-1] = "".join(keep).rstrip("，、；： ") + "…"
    return [ln for ln in lines if ln]


# ─────────────────────────────────────────────────────────
# 字幕 / 标题
# ─────────────────────────────────────────────────────────
def ass_header():
    font = V.SUB_FONT
    return (
        f"[Script Info]\nScriptType: v4.00+\nPlayResX: {VW}\nPlayResY: {VH}\nWrapStyle: 2\nScaledBorderAndShadow: yes\n\n"
        "[V4+ Styles]\nFormat: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, "
        "Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, "
        "Alignment, MarginL, MarginR, MarginV, Encoding\n"
        # 全部顶对齐（7 左上 / 8 中上 / 9 右上），MarginV = 顶边 y，多行往下长
        f"Style: Top,{font},{TOP_SIZE},&H00AAAAAA,&H00FFFFFF,&H00000000,&H00000000,1,0,0,0,100,100,1,0,1,0,0,7,{SIDE},{SIDE},210,1\n"
        f"Style: Title,{font},{TITLE_SIZE},&H00FFFFFF,&H00FFFFFF,&H00000000,&H00000000,1,0,0,0,100,100,0,0,1,0,0,7,"
        f"{SIDE},{SIDE + 40},{TITLE_Y},1\n"
        f"Style: Sub,{font},{SUB_SIZE},&H00FFFFFF,&H00FFFFFF,&H00000000,&H64000000,1,0,0,0,100,100,0,0,1,3,0,8,"
        f"{SIDE},{SIDE + 40},{SUB_Y},1\n"
        f"Style: Badge,{font},{BADGE_SIZE},&H00BBBBBB,&H00FFFFFF,&H00000000,&H00000000,0,0,0,0,100,100,1,0,1,0,0,9,"
        f"{SIDE},{SIDE + 40},{VID_Y + VID_H + 14},1\n\n"
        "[Events]\nFormat: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text\n"
    )


def title_spans(sl, wins, intro):
    """每个时间段顶部显示的标题：片头 / 开场 / 收尾 = 整期标题，各件事的镜头 = 这件事的标题；相邻同标题合并。"""
    titles = {s["id"]: s.get("title") or "" for s in sl.get("stories") or []}
    head = sl.get("headline") or ""
    spans = [[0.0, intro, head]] if intro else []
    for w, s in zip(wins, [s for s in sl["shots"] if s.get("start") is not None]):
        t = titles.get(s.get("story")) or (sl.get("cover_title") if s.get("kind") == "hook" else "") or head
        st, en = w["start"], w["start"] + w["dur"]
        if spans and spans[-1][2] == t and abs(spans[-1][1] - st) < 1e-3:
            spans[-1][1] = en
        else:
            spans.append([st, en, t])
    return spans


def build_ass(sl, wins, intro, t0=0.0, t1=None, brand="xhs"):
    """竖屏 ASS：顶部品牌 + 标题、横屏画面下方的来源角标与逐句大字幕。只保留 [t0, t1) 内的事件，时间减去 t0。"""
    t1 = float("inf") if t1 is None else t1
    ev = []

    def add(layer, st, en, style, text):
        st, en = max(st, t0), min(en, t1)
        if en - st > 0.05 and text:
            ev.append(f"Dialogue: {layer},{V._ass_time(st - t0)},{V._ass_time(en - t0)},{style},,0,0,0,,{text}")

    date = (sl.get("date") or "").replace("-", ".")[5:]
    end = max(w["start"] + w["dur"] for w in wins)
    add(0, 0.0, end, "Top", V._esc_ass(f"{BRANDS[brand][0]}  {date}"))
    per_title = (VW - 2 * SIDE - 40) / (TITLE_SIZE * GLYPH)
    for st, en, t in title_spans(sl, wins, intro):
        add(0, st, en, "Title", r"\N".join(V._esc_ass(x) for x in wrap(t, per_title, TITLE_LINES)))
    for w in wins:
        if w["host"] and w["image_kind"] in ("page", "tweet", "og"):
            add(1, w["start"], w["start"] + w["dur"], "Badge", "来源 · " + V._esc_ass(w["host"]))
    per_sub = (VW - 2 * SIDE - 40) / (SUB_SIZE * GLYPH)
    for s in sl.get("shots", []):
        for c in s.get("cues") or []:
            text = V._esc_ass(c["text"]).rstrip("，、；")
            st = intro + c["start"]
            add(2, st, st + c["dur"], "Sub", r"\N".join(wrap(text, per_sub, SUB_LINES)))
    return ass_header() + "\n".join(ev) + "\n"


def story_range(sl, wins, sid):
    """这件事在成片里的时间段：它第一镜的起点 → 最后一镜的终点。"""
    ws = [w for w, s in zip(wins, [s for s in sl["shots"] if s.get("start") is not None]) if s.get("story") == sid]
    if not ws:
        raise ValueError(f"分镜表里没有 {sid} 的镜头")
    return ws[0]["start"], ws[-1]["start"] + ws[-1]["dur"]


# 单件竖屏是独立的一条视频：开头的「接下来，」「另外，」「再来看 vLLM。」这类串场话要去掉。
# 旁白不重配，只能从音频上切：逗号型在转折词后的停顿处下刀、字幕同步删字；「看 X。」型整句拿掉（顶部大标题已经写了是哪件事）。
# 停顿用 silencedetect 在配音原轨（narration.mp3，成片音轨混了背景音乐、停顿被垫上了）里找；找不到可靠的停顿就不切，宁可留着也不切掉半个字。
_TRANSITIONS = ["首先看", "最后看", "再来看", "与此同时", "接下来", "紧接着", "首先", "其次", "接着", "然后", "另外", "此外",
                "同时", "还有", "再看", "来看", "先看", "最后"]
TRANSITION_RE = re.compile("^(" + "|".join(sorted(_TRANSITIONS, key=len, reverse=True)) + ")")     # 长的先试：「最后看」不被「最后」截走
_SENT_END = "。！？!?"


def first_sentence(shot):
    """镜头的第一句：从头连续的 cue，直到某个 cue 以句末标点结尾。返回 cue 列表。"""
    out = []
    for c in shot.get("cues") or []:
        out.append(c)
        if c["text"].rstrip()[-1:] in _SENT_END:
            break
    return out


def find_pauses(audio, t0, t1, runner=subprocess.run):
    """[t0, t1] 里的停顿（-35 dB 以下、≥ 0.08 秒），返回 [(start, end)]（绝对时间）。没有 ffmpeg / 失败 → []。"""
    if not shutil.which("ffmpeg"):
        return []
    t0 = max(t0, 0.0)
    try:
        r = runner(["ffmpeg", "-hide_banner", "-nostats", "-ss", f"{t0:.3f}", "-t", f"{t1 - t0:.3f}", "-i", audio,
                    "-af", "silencedetect=n=-35dB:d=0.08", "-f", "null", "-"], capture_output=True, text=True, timeout=60)
    except Exception:
        return []
    out = []
    for e, d in re.findall(r"silence_end: ([\d.]+) \| silence_duration: ([\d.]+)", r.stderr or ""):
        e, d = float(e) + t0, float(d)
        out.append((e - d, e))
    return out


def plan_trim(shot, pauses_of):
    """算出这件事开头要切掉多少：返回 (切点 cut（旁白时间）, 新的 cue 列表, 说明)；不切返回 None。
    pauses_of(t0, t1) → 这段里的停顿。"""
    sent = first_sentence(shot)
    if not sent:
        return None
    text = "".join(c["text"] for c in sent)
    m = TRANSITION_RE.match(text)
    if not m:
        return None
    s0, s1 = sent[0]["start"], sent[-1]["start"] + sent[-1]["dur"]
    rest = text[m.end():]
    cues = shot["cues"]
    ps = pauses_of(s0 - 0.4, s1 + 0.8)
    onset = s0
    if ps and ps[0][0] <= s0 - 0.35:                 # 窗口开头那段静音的结尾 = 真正开口的时刻（cue 时间是估的，常差零点几秒）
        onset = ps[0][1]
        ps = ps[1:]
    lead = re.match(r"^[^，,。！？!?]{1,12}[，,]", rest) if m.group(0).endswith("看") else None
    if rest[:1] in "，," or lead:                     # 「接下来，DeepSeek…」「再来看生物研究，Claude…」：在逗号的停顿处切
        n = len(text)
        drop = m.end() + (len(lead.group(0)) if lead else 1)
        want = onset + drop / n * (s1 - onset)
        cands = [p for p in ps if p[0] >= onset + 0.2 and abs((p[0] + p[1]) / 2 - want) <= 0.45]
        if not cands:
            return None
        p = min(cands, key=lambda p: abs((p[0] + p[1]) / 2 - want))
        cut = p[1] - 0.04
        new, left = [], drop
        for c in cues:
            c = dict(c)
            if left > 0:
                k = min(left, len(c["text"]))
                c["text"], left = c["text"][k:], left - k
                if not c["text"].strip():
                    continue
                c["dur"] = max(c["start"] + c["dur"] - cut, 0.3)
                c["start"] = cut
            new.append(c)
        return cut, new, f"去掉「{text[:drop]}」"
    if re.match(r"^[^，,。！？!?]{1,24}[。！？!?]$", rest):    # 「再来看vLLM。」：整句拿掉
        cands = [p for p in ps if p[1] - p[0] >= 0.15 and abs(p[0] - s1) <= 0.5]
        if not cands:
            return None
        p = min(cands, key=lambda p: abs(p[0] - s1))
        cut = p[1] - 0.04
        new = [dict(c) for c in cues[len(sent):]]
        if new and new[0]["start"] < cut:
            new[0]["dur"] = max(new[0]["start"] + new[0]["dur"] - cut, 0.3)
            new[0]["start"] = cut
        return cut, new, f"去掉整句「{text}」"
    return None


# ─────────────────────────────────────────────────────────
# 渲染
# ─────────────────────────────────────────────────────────
def vertical_shots(sl):
    """竖屏用的分镜表副本：章节镜去掉章节卡，改放这件事第一张非章节镜的素材（截图 / 推文 / 配图 / 卡片）。
    这件事没有别的镜头就保持原样。只影响干净横屏的画面，时间轴、字幕不变。"""
    sl = copy.deepcopy(sl)
    shots = sl.get("shots") or []
    for s in shots:
        if s.get("kind") != "chapter" or not s.get("story"):
            continue
        src = next((x for x in shots if x.get("story") == s["story"] and x.get("kind") != "chapter"
                    and x.get("image") and x.get("image_kind") != "bg"), None)
        if src:
            s.update(image=src["image"], image_kind=src.get("image_kind"), image_h=src.get("image_h"),
                     host=src.get("host") or s.get("host"), overlay=None)
    return sl


def clean_key(sl, shots_dir):
    """干净横屏的缓存指纹：取景版本 + 分镜表（去掉回写的 video 字段）+ 素材文件的大小 / 修改时间。"""
    h = hashlib.sha1(json.dumps({k: v for k, v in sl.items() if k != "video"}, sort_keys=True, ensure_ascii=False).encode())
    h.update(LAYOUT.encode())
    for n in sorted(os.listdir(shots_dir)):
        p = os.path.join(shots_dir, n)
        if os.path.isfile(p):
            st = os.stat(p)
            h.update(f"{n}:{st.st_size}:{int(st.st_mtime)}".encode())
    return h.hexdigest()[:16]


def ensure_clean(sl, shots_dir, out_dir, log=print, runner=V.run_ffmpeg):
    """不烧字幕的横屏（缓存）。返回 mp4 路径。"""
    work = os.path.join(out_dir, "clean")
    mp4, meta = os.path.join(out_dir, "clean.mp4"), os.path.join(out_dir, "clean.json")
    key = clean_key(sl, shots_dir)
    if os.path.exists(mp4) and os.path.exists(meta):
        with open(meta, encoding="utf-8") as f:
            if json.load(f).get("key") == key:
                log("干净横屏：复用缓存")
                return mp4
    log("干净横屏：重渲（不烧字幕）…")
    os.makedirs(work, exist_ok=True)
    v = V.build(vertical_shots(sl), shots_dir, work, allow_draft=True, log=log, runner=runner, burn=False)
    os.replace(os.path.join(work, os.path.basename(v["file"])), mp4)
    with open(meta, "w", encoding="utf-8") as f:      # 渲完再算一次指纹：渲染中补渲的划亮片段会改素材目录
        json.dump({"key": clean_key(sl, shots_dir), "duration_sec": v["duration_sec"]}, f)
    return mp4


def left_spans(sl, wins, intro):
    """该靠左裁的时间段（成片时间）：片头 + 文字卡镜头（按 vertical_shots 换过章节镜之后的画面算）。相邻的合并。"""
    vs = vertical_shots(sl)
    spans = [[0.0, intro]] if intro else []
    for w, s in zip(wins, [s for s in vs["shots"] if s.get("start") is not None]):
        if s.get("image_kind") in LEFT_KINDS or s.get("overlay"):
            st, en = w["start"], w["start"] + w["dur"]
            if spans and abs(spans[-1][1] - st) < 1e-3:
                spans[-1][1] = en
            else:
                spans.append([st, en])
    return spans


def crop_x(spans, t0=0.0, t1=None):
    """crop 的 x 表达式：spans 内（换算成从 t0 起的时间）取 0（靠左），其余居中。"""
    t1 = float("inf") if t1 is None else t1
    parts = [f"between(t\\,{max(a, t0) - t0:.3f}\\,{min(b, t1) - t0:.3f})" for a, b in spans if min(b, t1) > max(a, t0)]
    mid = (V.W - CROP_W) // 2
    return f"if({'+'.join(parts)}\\,0\\,{mid})" if parts else str(mid)


def compose(clean_mp4, ass_name, out_name, cwd, t0=0.0, dur=None, runner=V.run_ffmpeg, cx=None):
    """竖屏：同一画面放大铺满、模糊压暗做底 + 横屏居中裁 4:3 缩到 1080 宽放在 VID_Y + 烧 ASS；音轨跟着截。"""
    seek = ["-ss", f"{t0:.3f}"] + (["-t", f"{dur:.3f}"] if dur else []) if (t0 or dur) else []
    # 铺底在 1/4 尺寸上裁 / 模糊再放大（全尺寸 gblur 太慢）；横屏 16:9 → 竖屏 9:16 要裁掉中间以外的部分
    qw, qh = VW // 4, VH // 4
    vf = (f"[0:v]split[a][b];"
          f"[a]scale=-2:{qh},crop={qw}:{qh},gblur=sigma={FILL_BLUR},lutyuv=y=16+(val-16)*{FILL_DARK},"
          f"scale={VW}:{VH}:flags=bicubic,setsar=1[bg];"
          f"[b]crop={CROP_W}:{V.H}:x={cx or (V.W - CROP_W) // 2}:y=0,scale={VW}:{VID_H}:flags=lanczos,setsar=1[fg];"
          f"[bg][fg]overlay=0:{VID_Y},ass={ass_name},format=yuv420p[v]")
    fade = []
    if t0 or dur:                                  # 单件截出来的：首尾 0.3 秒淡入淡出，不硬切进旁白
        d = dur or 0
        fade = ["-af", f"afade=t=in:d=0.3" + (f",afade=t=out:st={max(d - 0.4, 0):.3f}:d=0.4" if d else "")]
        vf = vf.replace("format=yuv420p[v]", f"fade=t=in:d=0.3" + (f",fade=t=out:st={max(d - 0.4, 0):.3f}:d=0.4" if d else "")
                        + ",format=yuv420p[v]")
    # 输出端也截到应有长度：黑底 color 源是无限长的，overlay 的 shortest 在输入端 -ss/-t 截取时不生效，
    # 10-18 实测每条单件结尾多出 7 秒多纯黑无声（视频 114.7s、音频 107.3s）
    total = dur or V.probe(os.path.join(cwd, clean_mp4))
    stop = ["-t", f"{total:.3f}"] if total else ["-shortest"]
    args = seek + ["-i", clean_mp4, "-filter_complex", vf, "-map", "[v]", "-map", "0:a?",
                   "-c:v", "libx264", "-preset", V.PRESET, "-crf", CRF, "-r", str(V.FPS), "-pix_fmt", "yuv420p",
                   "-c:a", "aac", "-b:a", "160k", "-ar", "48000"] + fade + stop + ["-movflags", "+faststart", out_name]
    runner(args, cwd)


def narration_path(sl, shots_dir):
    """配音原轨：素材包里的 narration.mp3（干净横屏就是用它渲的）→ 分镜表 audio.file；都没有返回 None（不切串场话）。"""
    f = (sl.get("audio") or {}).get("file")
    for p in [os.path.join(shots_dir, "narration.mp3")] + ([f if os.path.isabs(f) else os.path.join(ROOT, f)] if f else []):
        if os.path.exists(p):
            return p
    return None


def build(sl, shots_dir, out_dir, stories=(None,), log=print, runner=V.run_ffmpeg, trim=True, brand="xhs"):
    """出竖屏。stories：None = 整期，其余是 story id；brand 见 BRANDS（两种品牌共用 clean.mp4 缓存）。返回输出的 mp4 路径列表。"""
    suffix = BRANDS[brand][1]
    os.makedirs(out_dir, exist_ok=True)
    clean = ensure_clean(sl, shots_dir, out_dir, log=log, runner=runner)
    s2 = copy.deepcopy(sl)
    if s2.get("intro_image") and not os.path.exists(os.path.join(shots_dir, s2["intro_image"])):
        s2["intro_image"] = None                       # 与 build_news_video 一致：片头图不在就没有片头
    wins, intro = V.shot_windows(s2)
    slug = sl.get("date", "") + (f"_{sl['edition']}" if sl.get("edition") else "")
    narr = narration_path(sl, shots_dir)
    lefts = left_spans(s2, wins, intro)
    outs = []
    for sid in stories:
        if sid:
            t0, t1 = story_range(s2, wins, sid)
            name = f"{slug}_{sid}{suffix}"
            first = next(s for s in s2["shots"] if s.get("story") == sid and s.get("start") is not None)
            plan = plan_trim(first, lambda a, b: find_pauses(narr, a, b)) if narr and trim else None
            if plan:
                cut, first["cues"], what = plan
                t0 = max(t0, intro + cut)
                log(f"  {sid}：{what}")
            elif narr and trim and TRANSITION_RE.match("".join(c["text"] for c in first_sentence(first))):
                log(f"  ⚠️ {sid}：开头有串场话，但没找到可靠的停顿，保留原样")
        else:
            t0, t1, name = 0.0, None, f"{slug}{suffix}"
        ass = f"{name}.ass"
        with open(os.path.join(out_dir, ass), "w", encoding="utf-8") as f:
            f.write(build_ass(s2, wins, intro, t0, t1, brand=brand))
        compose(clean, ass, f"{name}.mp4", out_dir, t0=t0, dur=(t1 - t0) if t1 else None, runner=runner,
                cx=crop_x(lefts, t0, t1))
        mp4 = os.path.join(out_dir, f"{name}.mp4")
        log(f"竖屏 ✓ {os.path.relpath(mp4, ROOT)} · {V.probe(mp4)}s")
        outs.append(mp4)
    return outs


# ─────────────────────────────────────────────────────────
# 发布文案（编辑台「竖屏」区块：每件事一份，手动贴到小红书 / 抖音）
# ─────────────────────────────────────────────────────────
POST_TAGS = ["AI", "人工智能", "AI日报", "科技资讯"]
POST_MAX_TAGS = 6
POST_BODY_CHARS = 160                         # 正文（不含结尾口号）大约多长：竖屏短视频的文案只要两三句
# 站外引流（链接 / 域名 / 微信号）会被限流：含这些的句子整句不用
_LINK_RE = re.compile(r"https?://|www\.|[A-Za-z0-9-]+\.(?:com|ai|io|org|net|dev|cn|co|app|me|so|xyz|gg|tv)\b|微信|公众号",
                      re.I)
_SENT_RE = re.compile(r"[^。！？!?]+[。！？!?]?")


def _sentences(text):
    return [s.strip() for s in _SENT_RE.findall(text or "") if s.strip()]


def cut_title(title, limit):
    """标题截到 limit 字以内：英文 / 数字整词，不拆半个单词；截完离开头 8 字以后有逗号 / 冒号就在那里断。没超 → 原样。"""
    if len(title) <= limit:
        return title
    cut = ""
    for t, _ in _tokens(title):
        if len(cut) + len(t) > limit:
            break
        cut += t
    cut = cut.strip()
    for p in "，、：；,":
        i = cut.rfind(p)
        if i >= 8:
            cut = cut[:i]
            break
    return cut


def post_texts(sl, digest):
    """每件事一份发布文案：标题（≤20 字，用这件事的标题）、正文（日报里这条的摘要前两句；不够两句才补分镜里的「为什么值得看」，
    只用已有文字）、话题标签；正文结尾用小红书那套订阅口号。不放链接 / 域名 / 微信号。
    返回 [{"id", "title", "body", "tags", "warns"}]。"""
    import build_xhs as BX
    items = {it.get("url"): it for t in BX.dicts(digest.get("themes")) for it in BX.dicts(t.get("items"))}
    terms = [re.sub(r"[\s#]+", "", BX.plain(k.get("term"))) for k in BX.dicts(digest.get("keywords"))]
    outro = BX.OUTRO_LINE_ZH
    chapter_labels = {x.get("story"): BX.plain(x.get("label")) for x in BX.dicts(sl.get("shots"))
                      if x.get("kind") == "chapter" and x.get("story") and x.get("label")}
    out = []
    for s in BX.dicts(sl.get("stories")):
        it = items.get(s.get("url")) or {}
        warns = []
        title = BX.plain(it.get("title") or s.get("title"))
        if len(title) > BX.TITLE_MAX:
            # 硬截会截出半句话（「Block语音模型Dessa可在Mac本」），封面点击率明显偏低：
            # 优先用分镜里这件事的章节小标题（编辑写好的完整短句）
            label = chapter_labels.get(s.get("id"), "")
            if label and 4 <= len(label) <= BX.TITLE_MAX and not _LINK_RE.search(label):
                warns.append(f"标题超过 {BX.TITLE_MAX} 字，已改用章节小标题「{label}」，请自己确认")
                title = label
            else:
                cut = cut_title(title, BX.TITLE_MAX)
                warns.append(f"标题超过 {BX.TITLE_MAX} 字，已截成「{cut}」（可能是半句话），请自己改一句")
                title = cut
        sents = _sentences(BX.plain(it.get("summary")))[:2]
        why = BX.plain(s.get("why"))
        # why 是编辑写给自己看的「为什么值得看」（「融资金额、投后估值和资金用途明确……」），读起来像内部备注：摘要不够两句才拿来补
        if why and why not in sents and len(sents) < 2:
            sents.append(why if why[-1] in "。！？!?" else why + "。")
        clean = [x for x in sents if not _LINK_RE.search(x)]
        if len(clean) < len(sents):
            warns.append("有句子带链接 / 域名，已去掉")
        kept = []
        for x in clean:                                    # 按顺序取，总长不超过 POST_BODY_CHARS（至少留一句）
            if not kept or sum(map(len, kept)) + len(x) <= POST_BODY_CHARS:
                kept.append(x)
        if not kept:
            warns.append("这件事在日报里没有可用的摘要，正文请自己写两句")
        if _LINK_RE.search(title):
            warns.append("标题里有链接 / 域名，发布前改掉")
        body = "".join(kept) + ("\n\n" if kept else "") + BX.engage_line(title + "".join(kept)) + "\n\n" + outro
        text = title + body
        tags = [t for t in terms if 2 <= len(t) <= 10 and t in text]
        tags = list(dict.fromkeys(tags + POST_TAGS))[:POST_MAX_TAGS]
        out.append({"id": s.get("id"), "title": title, "body": body, "tags": tags, "warns": warns})
    return out


def main():
    ap = argparse.ArgumentParser(description="新闻视频 → 竖屏试水版（小红书 / 抖音）")
    ap.add_argument("shotlist_path")
    ap.add_argument("--story", help="只出某件事（s1…）；all = 每件事各一条；不填 = 整期")
    ap.add_argument("--shots-dir", help="素材包目录（默认 output/video/<date>/）")
    ap.add_argument("--brand", choices=sorted(BRANDS), default="xhs", help="顶部品牌：xhs（小红书 / 抖音，默认）/ neuronx（YouTube Shorts）")
    args = ap.parse_args()
    with open(args.shotlist_path, encoding="utf-8") as f:
        sl = json.load(f)
    slug = sl.get("date", "") + (f"_{sl['edition']}" if sl.get("edition") else "")
    shots_dir = os.path.abspath(args.shots_dir or os.path.join(V.OUTPUT_BASE, "video", slug))
    if not os.path.exists(os.path.join(shots_dir, "narration.mp3")):
        sys.exit(f"错误：{shots_dir} 里没有素材包（先在编辑台「下载素材包」，或 gh run download -n news-pack-{slug}）")
    if not V.has_libass():
        sys.exit("错误：ffmpeg 没有 libass，烧不了字幕（macOS：PATH 里放 /opt/homebrew/opt/ffmpeg-full/bin）")
    if args.story == "all":
        stories = [s["id"] for s in sl.get("stories") or []]
    else:
        stories = [args.story or None]
    build(sl, shots_dir, os.path.join(shots_dir, "vertical"), stories=stories, brand=args.brand)


if __name__ == "__main__":
    main()
