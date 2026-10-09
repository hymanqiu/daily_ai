#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
一手 AI 日报 · 新闻视频「画面节拍」：把每镜（8~14 秒）切成 ≤5 秒一换的小段，合成脚本与草稿导出共用。
══════════════════════════════════════════════════════════════════════════
输入：shot_windows 给出的镜头窗口（含 image / image_kind / image_h / overlay）+ 分镜表里每件事的素材
      story["media"]（文章配图、推文媒体、其它出处的配图，由 capture_shots.py 落盘）。
输出：扁平的画面段列表，每段 {id, kind, start, dur, image, image_kind, image_h, host, scroll, zoom, first, last,
      overlay, beat, beats}。

规则（不调模型、纯确定性）：
  · 窗口 ≤ 5.75 秒：一段。判断 / 开场 / 收尾卡本来就是静态文字卡，也只留一段，不拆。
  · 更长：按 ≈5 秒切，每段不短于 2 秒。
  · 第 1 段用本镜主画面；之后优先轮流换这件事的配图（同一件事的配图每张只用一次，用完再重复用主画面）；
    没有配图时回到主画面，但换一种运动（推近 / 拉远交替；长截图则接着往下滚），避免看起来没换。
  · 长截图的下滚按「用到主画面的段数」均分整页路程，每段滚自己那一截。
  · 淡入只在镜头第一段、淡出只在最后一段；镜内换画面是硬切。
  · 叠层（章节 / 数字 / 引语的文字）贯穿本镜所有段。
"""

import math

BEAT_TARGET = 5.0          # 一个画面最长停留（秒）
BEAT_MIN = 2.0             # 切出来的段不短于这个
BEAT_SLACK = 1.15          # 窗口 ≤ 5×1.15 秒不拆
STATIC_KINDS = ("take", "hook", "outro")      # 文字卡：不拆


def beat_count(dur, kind=None):
    if kind in STATIC_KINDS or dur <= BEAT_TARGET * BEAT_SLACK:
        return 1
    n = math.ceil(dur / BEAT_TARGET)
    return max(1, min(n, int(dur // BEAT_MIN)))


def _media_pool(sl):
    """{story_id: [文件名…]}（只要 str 且非空）。"""
    out = {}
    for s in sl.get("stories") or []:
        files = [m for m in (s.get("media") or []) if isinstance(m, str) and m]
        if files:
            out[s.get("id")] = files
    return out


def shot_story(sl):
    """{shot_id: story_id}。"""
    return {s.get("id"): s.get("story") for s in sl.get("shots") or []}


def expand(wins, sl, exists=None):
    """窗口 → 画面段。exists(name)->bool 可选：配图文件不在就当没有（草稿 / 合成时按目录判断）。"""
    pool = _media_pool(sl)
    if exists:
        pool = {k: [f for f in v if exists(f)] for k, v in pool.items()}
    story_of = shot_story(sl)
    used = {}                                   # story_id -> 已经用掉几张配图（轮流）
    segs = []
    for w in wins:
        n = beat_count(w["dur"], w.get("kind"))
        sid = story_of.get(w["id"])
        media = pool.get(sid, [])
        page = w.get("image_kind") == "page" and int(w.get("image_h") or 0) > 1080 + 40
        beats = []
        for i in range(n):
            beats.append({"main": True})
        if n > 1 and media:
            for i in range(1, n):
                k = used.get(sid, 0)
                if k < len(media):               # 配图每张只用一次；用完就回主画面
                    beats[i] = {"main": False, "image": media[k]}
                    used[sid] = k + 1
        n_main = sum(1 for b in beats if b["main"])
        k_main = 0
        step = w["dur"] / n
        for i, b in enumerate(beats):
            st = round(w["start"] + i * step, 3)
            en = round(w["start"] + (i + 1) * step, 3) if i < n - 1 else round(w["start"] + w["dur"], 3)
            seg = {"id": w["id"], "kind": w.get("kind"), "start": st, "dur": round(en - st, 3),
                   "host": w.get("host") or "", "overlay": w.get("overlay"), "beat": i, "beats": n,
                   "first": i == 0, "last": i == n - 1, "scroll": None, "zoom": "in"}
            if b["main"]:
                seg.update({"image": w.get("image"), "image_kind": w.get("image_kind"), "image_h": int(w.get("image_h") or 1080)})
                if page and n_main >= 1:
                    seg["scroll"] = (k_main / n_main, (k_main + 1) / n_main)
                else:
                    seg["zoom"] = "out" if k_main % 2 else "in"
                k_main += 1
            else:
                seg.update({"image": b["image"], "image_kind": "media", "image_h": 1080,
                            "zoom": "out" if i % 2 else "in"})
            segs.append(seg)
    return segs
