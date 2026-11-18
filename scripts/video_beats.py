#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
一手 AI 日报 · 新闻视频「画面节拍」：把每镜（8~14 秒）切成 ≤5 秒一换的小段，合成脚本与草稿导出共用。
══════════════════════════════════════════════════════════════════════════
输入：shot_windows 给出的镜头窗口（含 image / image_kind / image_h / overlay）+ 分镜表里每件事的素材
      story["media"]（文章配图、推文媒体、其它出处的配图，以及推文 / 文章页里的视频片段，由 capture_shots.py 落盘）。
      media 里每一项要么是图片文件名（str），要么是视频 {"file": "story_s1_v1.mp4", "kind": "video", "dur_sec": 15.0}。
输出：扁平的画面段列表，每段 {id, kind, start, dur, image, image_kind, image_h, host, scroll, zoom, first, last,
      overlay, beat, beats}；视频段多一个 offset（从素材的第几秒截起）。

规则（不调模型、纯确定性）：
  · 窗口 ≤ 5.75 秒：一段。判断 / 开场 / 收尾卡本来就是静态文字卡，也只留一段，不拆。
  · 更长：按 ≈5 秒切，每段不短于 2 秒。
  · 第 1 段用本镜主画面；之后优先用这件事的视频片段（每段用 5 秒，依次从 0 / 5 / 10 秒截起，截完为止），
    再轮流换这件事的配图（同一件事的配图每张只用一次），都用完再回主画面；
    没有素材时回到主画面，但换一种运动（推近 / 拉远交替；长截图则接着往下滚），避免看起来没换。
  · 长截图的下滚按「用到主画面的段数」均分整页路程，每段滚自己那一截。
  · 淡入只在镜头第一段、淡出只在最后一段；镜内换画面是硬切。
  · 叠层（章节 / 数字 / 引语的文字）贯穿本镜所有段。
  · 同一张画面（按来源算：同一条推文截了两次、没有划亮句的同一网页截了两次、章节卡拿它做模糊底，都算同一张）跨镜头连续上屏不超过 SAME_MAX 秒，
    超了就换这件事的一张配图（没用过的优先，都用过就轮着再用）；这件事没有配图就只能照旧。
    （10-24：一条 OpenAI 推文截图从第 8 镜到第 13 镜连着用了约 50 秒。）
"""

import math
import os

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in __import__("sys").path:
    __import__("sys").path.insert(0, HERE)
from video_frame import H  # noqa: E402

BEAT_TARGET = 5.0          # 一个画面最长停留（秒）
BEAT_MIN = 2.0             # 切出来的段不短于这个
BEAT_SLACK = 1.15          # 窗口 ≤ 5×1.15 秒不拆
STATIC_KINDS = ("take", "hook", "outro")      # 文字卡：不拆
VIDEO_EXT = (".mp4", ".mov", ".webm", ".m4v")
SAME_MAX = 15.0            # 同一张画面连续上屏最长（秒），跨镜头累计


def beat_count(dur, kind=None):
    if kind in STATIC_KINDS or dur <= BEAT_TARGET * BEAT_SLACK:
        return 1
    n = math.ceil(dur / BEAT_TARGET)
    return max(1, min(n, int(dur // BEAT_MIN)))


def media_entry(m):
    """media 里的一项 → {file, kind, dur_sec} 或 None。str 是图片（文件名按扩展名也可能是视频）；dict 要有 file。"""
    if isinstance(m, str) and m:
        kind = "video" if m.lower().endswith(VIDEO_EXT) else "image"
        return {"file": m, "kind": kind, "dur_sec": 0.0}
    if isinstance(m, dict) and isinstance(m.get("file"), str) and m["file"]:
        kind = m.get("kind") or ("video" if m["file"].lower().endswith(VIDEO_EXT) else "image")
        try:
            dur = float(m.get("dur_sec") or 0)
        except (TypeError, ValueError):
            dur = 0.0
        return {"file": m["file"], "kind": kind, "dur_sec": dur}
    return None


def video_windows(dur_sec):
    """一段视频素材能截出几个 5 秒窗口的起点：15 秒 → [0, 5, 10]；不足 5 秒 / 不知道时长 → [0]。"""
    n = max(1, int(float(dur_sec or 0) // BEAT_TARGET)) if dur_sec else 1
    return [i * BEAT_TARGET for i in range(n)]


def _media_pool(sl, videos=True):
    """{story_id: {"videos": [{file, dur_sec}…], "images": [文件名…]}}。"""
    out = {}
    for s in sl.get("stories") or []:
        vids, imgs = [], []
        for m in s.get("media") or []:
            e = media_entry(m)
            if not e:
                continue
            (vids if e["kind"] == "video" else imgs).append(e)
        if not videos:
            vids = []
        if vids or imgs:
            out[s.get("id")] = {"videos": vids, "images": [e["file"] for e in imgs]}
    return out


def shot_story(sl):
    """{shot_id: story_id}。"""
    return {s.get("id"): s.get("story") for s in sl.get("shots") or []}


def expand(wins, sl, exists=None, videos=True):
    """窗口 → 画面段。exists(name)->bool 可选：素材文件不在就当没有（草稿 / 合成时按目录判断）。
    videos=False：不把视频片段排进节拍（CapCut 草稿只把它放进素材清单、不上时间线）。"""
    pool = _media_pool(sl, videos=videos)
    if exists:
        pool = {k: {"videos": [v for v in p["videos"] if exists(v["file"])], "images": [f for f in p["images"] if exists(f)]}
                for k, p in pool.items()}
    story_of = shot_story(sl)
    # 画面身份：推文 / og 截图记了来源（capture_shots 写的 source），同一来源的两张截图、拿它做底的叠层镜头都算同一张。
    # 网页长截图不按来源合并：同一篇原文的几镜各划亮一句、各滚一截，本来就是在换画面（10-24 Chroma 那几镜）
    # 但没有划亮句的网页截图就是同一页原样再截一次，也按来源算同一张（10-25 arXiv 摘要页两镜没东西可划亮，同一画面连着约 40 秒）
    src_of = {s.get("image"): s.get("source") for s in sl.get("shots") or []
              if s.get("image") and s.get("source")
              and (s.get("image_kind") in ("tweet", "og") or (s.get("image_kind") == "page" and not s.get("evidence")))}
    ident = lambda img: src_of.get(img) or img
    streak_id, streak_t = None, 0.0             # 当前这张画面已经连续上屏多久
    rot = {}                                    # story_id -> 配图都用过之后轮着再用的指针
    has_fx = {s.get("id") for s in sl.get("shots") or [] if s.get("evidence") or s.get("chart")}   # 这些镜头的第一段要做划亮 / 图表片段，不能换
    used = {}                                   # story_id -> 已经用掉几张配图（轮流）
    vused = {}                                  # story_id -> 已经截掉几个视频窗口
    segs = []
    for w in wins:
        n = beat_count(w["dur"], w.get("kind"))
        sid = story_of.get(w["id"])
        p = pool.get(sid) or {"videos": [], "images": []}
        vwins = [(v["file"], off) for v in p["videos"] for off in video_windows(v["dur_sec"])]
        media = p["images"]
        page = w.get("image_kind") == "page" and int(w.get("image_h") or 0) > H + 40
        beats = [{"main": True} for _ in range(n)]
        if n > 1:
            for i in range(1, n):
                kv = vused.get(sid, 0)
                if kv < len(vwins):              # 先用视频片段：每段一个 5 秒窗口，截完为止
                    beats[i] = {"main": False, "video": vwins[kv][0], "offset": vwins[kv][1]}
                    vused[sid] = kv + 1
                    continue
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
                   "overlay_anim": w.get("overlay_anim") if i == 0 else None,      # 文字层入场动效只在这一镜的第一段放
                   "first": i == 0, "last": i == n - 1, "scroll": None, "zoom": "in"}
            if (b["main"] and media and not (i == 0 and w["id"] in has_fx)
                    and ident(w.get("image")) == streak_id and streak_t + (en - st) > SAME_MAX + 0.01):
                k = used.get(sid, 0)
                if k < len(media):              # 这张已经上屏太久：换一张配图（先用没用过的）
                    pick = media[k]
                    used[sid] = k + 1
                else:
                    r = rot.get(sid, 0)
                    pick = media[r % len(media)]
                    rot[sid] = r + 1
                b = {"main": False, "image": pick, "bg": w.get("image_kind") == "bg"}
            if b["main"]:
                seg.update({"image": w.get("image"), "image_kind": w.get("image_kind"), "image_h": int(w.get("image_h") or H)})
                if page and n_main >= 1:
                    seg["scroll"] = (k_main / n_main, (k_main + 1) / n_main)
                else:
                    seg["zoom"] = "out" if k_main % 2 else "in"
                k_main += 1
            elif "video" in b:
                seg.update({"image": b["video"], "image_kind": "video", "image_h": H, "offset": b["offset"], "zoom": "in",
                            "fallback": w.get("image"), "fallback_kind": w.get("image_kind"), "fallback_h": int(w.get("image_h") or H)})
            elif b.get("bg"):                   # 叠层镜头换底图：仍是模糊底，文字层照旧压在上面
                seg.update({"image": b["image"], "image_kind": "bg", "image_h": H})
            else:
                seg.update({"image": b["image"], "image_kind": "media", "image_h": H,
                            "zoom": "out" if i % 2 else "in"})
            sid_ = ident(seg["image"])
            streak_t = streak_t + seg["dur"] if sid_ == streak_id else seg["dur"]
            streak_id = sid_
            segs.append(seg)
    return segs
