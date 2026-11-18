#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
日报新闻视频 · 积木版（试验线）：分镜表 → 财经积木库的分镜表（storyboard）→ Remotion 逐场景画
══════════════════════════════════════════════════════════════════════════
现在的日报成片是「网页截图 + 文字卡」用 ffmpeg 推拉平移（build_news_video.py）。这条试验线换一种画法：
每个画面都是代码逐帧画的场景（数字滚动、关系线画出来、柱子长出来、时间线推进），网页截图和视频片段垫在下面当实拍，
4～6 秒切一次。积木、配色、规范校验、渲染全部复用财经视频那条线（video_fx/src/fin/、scripts/fin_video.py）。

不动线上：输入是已经跑完配音的日报分镜表（data/video_<date>.json，带每一镜的 start / dur / cues）和素材目录
（shot_NN.png、story_<id>_mK.*、narration.mp3），只读不写；产物都在 output/finvideo/daily-<date>/。
内容一个字不新写：画面上的字全部来自分镜表里已经过了校验的字段（数字卡的数字、引语、图表、章节标题），旁白和字幕原样沿用。

每一镜怎么画：
  hook        有数字 → bigNumber；没有 → title
  chapter     title（眉标是第几条 + 来源）
  number      bigNumber（数字从 0 滚到位）
  quote       quote
  screenshot  带 chart 字段 → relationGraph / timeline / barCompare；有网页截图 → footage（截图垫底 + 一行标题）；都没有 → title
  outro       outro（今天几条的标题）+ 结尾 title
一镜超过 6 秒就按字幕断句拆成几个场景：第一个场景用上面的积木，后面的场景换这条新闻的另一个画面
（视频片段 > 配图 > 网页截图往下翻一屏），同一个画面全片只用一次；实在没有画面可换，才并回前一个场景。

现状（2026-11-18，拿 11-17 那期试）：能出分镜表，但过不了规范校验——日报一镜 7～12 秒只讲一件事，按字幕拆开之后
后半段没有新的画面内容可画（那期 26 个场景里 11 个是 title、15 个超过 6.5 秒）。结论：光靠转换不够，要让写分镜的模型
直接按「一句话一个画面」写积木场景（下一步）；这个脚本留下的时间轴、素材池、图表映射到时候照用。

用法：
  python scripts/daily_blocks.py data/video_2026-11-17.json --shots-dir output/video/2026-11-17            # 只出分镜表 + 规范校验
  python scripts/daily_blocks.py data/video_2026-11-17.json --shots-dir output/video/2026-11-17 --render   # 再渲染成片
  其它：--slug 改产物目录名；--scale 1.3334 出 2560×1440。
"""

import os
import re
import sys
import json
import shutil
import argparse
import subprocess

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import fin_video as FV  # noqa: E402

FPS = FV.FPS
SPLIT_AT = 6.0            # 一镜超过这么久就拆场景
MIN_PART = 2.4            # 拆出来的场景不短于这么久
TAIL_SEC = 0.6            # 配音结束后多留的画面
PAGE_KINDS = ("page", "tweet", "og")
NUM_RE = re.compile(r"^(\D*?)(\d[\d,]*(?:\.\d+)?)(.*)$", re.S)
VIDEO_EXT = (".mp4", ".webm", ".mov")


def flen(s):
    return FV.full_width_len(s)


def two_lines(text, limit=12):
    """标题排成 1～2 行、每行不超过 limit 个全宽字；排不下返回 None（调用方换短的）。优先在标点处断。"""
    text = (text or "").strip()
    if not text:
        return None
    if flen(text) <= limit:
        return [text]
    cuts = [i + 1 for i, ch in enumerate(text[:-1]) if ch in "，、：；, "] or []
    for i in sorted(cuts + list(range(1, len(text))), key=lambda i: (i not in cuts, abs(flen(text[:i]) - flen(text) / 2))):
        a, b = text[:i].rstrip("，、：；, "), text[i:].strip()
        if a and b and flen(a) <= limit and flen(b) <= limit and not (a[-1].isascii() and a[-1].isalnum() and b[0].isascii() and b[0].isalnum()):
            return [a, b]
    return None


def clip(text, limit):
    """按全宽字数截断（不加省略号：截断的地方都是标题，宁可短）。"""
    out = ""
    for ch in (text or "").strip():
        if flen(out + ch) > limit:
            break
        out += ch
    return out.rstrip("，、：；,.。 ")


def parse_number(text):
    """「50亿美元」→ {"prefix": "", "value": 50, "suffix": " 亿美元", "decimals": 0}；没有数字返回 None。数字本身不换算。"""
    m = NUM_RE.match((text or "").strip())
    if not m:
        return None
    pre, num, post = m.group(1).strip(), m.group(2).replace(",", ""), m.group(3).strip()
    out = {"value": float(num) if "." in num else int(num), "decimals": len(num.split(".")[1]) if "." in num else 0}
    if pre:
        out["prefix"] = pre
    if post:
        out["suffix"] = post if post[0] in "%％" else " " + post
    return out


def host_of(url):
    m = re.match(r"https?://(?:www\.)?([^/]+)", url or "")
    return m.group(1) if m else ""


def source_of(story, date, verified=False):
    if not story:
        return None
    return {"name": story.get("source_name") or host_of(story.get("url")) or story.get("source") or "来源", "asOf": date,
            "url": story.get("url") or "", "status": "ok", "verification": "primary-page" if verified else "search-excerpt"}


# ─────────────────────────────────────────────────────────
# 时间：一镜 → 一个或几个场景
# ─────────────────────────────────────────────────────────
def parts_of(shot, end):
    """按字幕断句把一镜拆成几段 [(start, end, cues)]。不到 SPLIT_AT 不拆；拆出来的每段不短于 MIN_PART。"""
    cues = [c for c in shot.get("cues") or [] if c.get("dur")]
    start = float(shot["start"])
    if end - start <= SPLIT_AT or len(cues) < 2:
        return [(start, end, cues)]
    n = max(2, round((end - start) / 4.8))
    while n > 1:
        target, groups, cur = (end - start) / n, [], []
        for c in cues:
            if cur and len(groups) < n - 1 and (c["start"] + c["dur"] / 2 - (start if not groups else groups[-1][-1]["start"] + groups[-1][-1]["dur"])) > target:
                groups.append(cur)
                cur = []
            cur.append(c)
        groups.append(cur)
        bounds = [start] + [g[0]["start"] for g in groups[1:]] + [end]
        if all(b - a >= MIN_PART for a, b in zip(bounds, bounds[1:])):
            return [(bounds[i], bounds[i + 1], g) for i, g in enumerate(groups)]
        n -= 1
    return [(start, end, cues)]


def scene_cues(cues, t0, t1):
    out = []
    for c in cues:
        t = max(0.0, c["start"] - t0)
        d = min(c["dur"], (t1 - t0) - t - 0.02)
        if d > 0.2:
            out.append({"t": round(t, 3), "d": round(d, 3), "text": c["text"]})
    return out


# ─────────────────────────────────────────────────────────
# 画面素材：每条新闻一个池子，同一个画面只用一次
# ─────────────────────────────────────────────────────────
class Visuals:
    """这条新闻能垫在下面的真实画面：视频片段、配图、网页截图（长图按屏往下翻）。take() 每次给一个没用过的。"""

    def __init__(self, sl, shots_dir, wd, run=subprocess.run):
        self.shots_dir, self.wd, self.run = shots_dir, wd, run
        self.pool, self.made = {}, 0
        os.makedirs(os.path.join(wd, "media"), exist_ok=True)
        for st in sl.get("stories") or []:
            items = []
            for m in st.get("media") or []:
                f = m.get("file") if isinstance(m, dict) else m
                if f and os.path.exists(os.path.join(shots_dir, f)):
                    items.append({"file": f, "video": f.lower().endswith(VIDEO_EXT)})
            items.sort(key=lambda x: not x["video"])           # 视频片段排前面
            self.pool[st["id"]] = {"media": items, "pages": [], "credit": host_of(st.get("linked_url") or st.get("url"))}
        for s in sl.get("shots") or []:
            if s.get("kind") == "screenshot" and s.get("image_kind") in PAGE_KINDS and s.get("story") in self.pool \
                    and os.path.exists(os.path.join(shots_dir, s.get("image") or "")):
                screens = max(1, min(4, int((s.get("image_h") or 1440) // 1440)))
                for k in range(screens):
                    self.pool[s["story"]]["pages"].append({"file": s["image"], "screen": k, "shot": s["id"], "host": s.get("host") or ""})

    def page_for(self, shot):
        """这一镜自己的网页截图（第一屏）；用过就从池子里拿掉。"""
        p = self.pool.get(shot.get("story"))
        for it in (p or {}).get("pages", []):
            if it["shot"] == shot["id"] and it["screen"] == 0:
                p["pages"].remove(it)
                return self._crop(it)
        return None

    def take(self, story_id):
        p = self.pool.get(story_id)
        if not p:
            return None
        if p["media"]:
            it = p["media"].pop(0)
            dst = os.path.join("media", it["file"])
            shutil.copyfile(os.path.join(self.shots_dir, it["file"]), os.path.join(self.wd, dst))
            return {"src": dst, "credit": p["credit"]}
        rest = [it for it in p["pages"] if it["screen"] > 0] or p["pages"]
        if rest:
            it = rest[0]
            p["pages"].remove(it)
            return self._crop(it)
        return None

    def _crop(self, it):
        """长截图裁出第 k 屏（16:9），存成独立文件。"""
        self.made += 1
        dst = os.path.join("media", f"page_{it['shot']:02d}_{it['screen']}.jpg")
        self.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-i", os.path.join(self.shots_dir, it["file"]),
                  "-vf", f"crop=iw:min(ih\\,iw*9/16):0:min(ih-min(ih\\,iw*9/16)\\,{it['screen']}*iw*9/16*0.8),scale=1920:-2",
                  "-frames:v", "1", "-q:v", "3", os.path.join(self.wd, dst)], check=True)
        return {"src": dst, "credit": it.get("host") or ""}


# ─────────────────────────────────────────────────────────
# 一镜 → 积木
# ─────────────────────────────────────────────────────────
def chart_block(chart):
    """日报分镜表的 chart 字段（已过 build_shotlist.validate_chart）→ (积木名, props)。"""
    typ, title = chart.get("type"), clip(chart.get("title") or "", 26)
    if typ == "compare":
        items, unit = [], ""
        for it in chart.get("items") or []:
            n = parse_number(it.get("value"))
            if not n:
                return None
            unit = (n.get("prefix", "") + n.get("suffix", "")).strip()
            items.append({"label": clip(it["label"], 8), "value": n["value"], "_dec": n["decimals"]})
        if len(items) < 2:
            return None
        dec = max(i.pop("_dec") for i in items)
        max(items, key=lambda i: i["value"])["tone"] = "gold"
        return "barCompare", {"title": title or (f"单位：{unit}" if unit else "对比"), "items": items, "decimals": dec, **({"suffix": " " + unit} if unit else {})}
    if typ == "timeline":
        items = [{"date": clip(it["date"], 10), "label": clip(it["label"], 22)} for it in chart.get("items") or []]
        return ("timeline", {"title": title or "时间线", "items": items}) if len(items) >= 2 else None
    if typ == "graph":
        names = list(chart.get("nodes") or [])
        ids = {n: f"n{i}" for i, n in enumerate(names)}
        hub = max(names, key=lambda n: sum(n in (e.get("from"), e.get("to")) for e in chart.get("edges") or [])) if names else None
        nodes = [{"id": ids[n], "label": clip(n, 9), **({"role": "core"} if n == hub else {})} for n in names]
        edges = [{"from": ids[e["from"]], "to": ids[e["to"]], **({"label": clip(e["label"], 12)} if e.get("label") else {})}
                 for e in chart.get("edges") or [] if e.get("from") in ids and e.get("to") in ids]
        return ("relationGraph", {"title": title or "关系", "nodes": nodes, "edges": edges}) if nodes and edges else None
    return None


def main_block(shot, story, n_story, sl, vis):
    """这一镜的主积木 → {"block", "props", "footage"?, "needs_source"?}。"""
    kind, date = shot.get("kind"), sl.get("date") or ""
    label = shot.get("label") or ""
    title = (story or {}).get("title") or sl.get("headline") or ""
    if kind in ("hook", "number") and parse_number(shot.get("number")):
        n = parse_number(shot["number"])
        return {"block": "bigNumber", "props": {"label": clip(label or title, 26), **n}, "needs_source": True}
    if kind == "hook":
        return {"block": "title", "props": {"eyebrow": f"一手 AI 日报 · {date}", "lines": two_lines(clip(sl.get("cover_title") or title, 24)) or [clip(title, 12)]}}
    if kind == "chapter":
        lines = two_lines(label) or two_lines(clip(title, 24)) or [clip(label or title, 12)]
        return {"block": "title", "props": {"eyebrow": clip(f"{n_story:02d} · {(story or {}).get('source') or ''}".rstrip(" ·"), 16), "lines": lines,
                                            "sub": clip(title, 34) if title and title != "".join(lines) else None}}
    if kind == "quote" and shot.get("quote"):
        q = shot["quote"].strip()
        lines = two_lines(q, 30)
        who = shot.get("who") or (story or {}).get("source_name") or host_of((story or {}).get("url")) or (story or {}).get("source") or "来源"
        return {"block": "quote", "props": {"text": "\n".join(lines) if lines else clip(q, 30), "who": who, "role": "据报道转述" if not shot.get("who") else None},
                "needs_source": True}
    if kind == "screenshot":
        cb = chart_block(shot["chart"]) if isinstance(shot.get("chart"), dict) else None
        if cb:
            return {"block": cb[0], "props": cb[1], "needs_source": True}
        page = vis.page_for(shot)
        if page:
            return {"block": "footage", "props": {"headline": clip(title, 22), "sub": clip(f"来源 · {page.get('credit') or ''}".rstrip(" ·"), 34)}, "footage": page}
    if kind == "outro":
        pts = [clip(st.get("title") or "", 26) for st in (sl.get("stories") or [])[:3]]
        return {"block": "outro", "props": {"title": "今天这几件事", "points": [p for p in pts if p], "cta": f"一手 AI 日报 · {date}"}}
    return {"block": "title", "props": {"eyebrow": clip((story or {}).get("source") or "", 16), "lines": two_lines(clip(title, 24)) or [clip(title, 12)]}}


def build(sl, shots_dir, slug=None, run=subprocess.run):
    """日报分镜表 → 财经积木分镜表。素材（配音、裁好的截图、视频片段）复制到 output/finvideo/<slug>/。"""
    date = sl.get("date") or ""
    sb = {"meta": {"title": sl.get("headline") or f"一手 AI 日报 {date}", "slug": slug or f"daily-{date}", "date": date, "brand": "NeuronX · 一手 AI 日报"},
          "audio": {}, "scenes": []}
    wd = FV.work_dir(sb)
    vis = Visuals(sl, shots_dir, wd, run)
    stories = {st["id"]: st for st in sl.get("stories") or []}
    order = {sid: i + 1 for i, sid in enumerate(stories)}
    verified = {s.get("story") for s in sl.get("shots") or [] if s.get("evidence")}
    shots = [s for s in sl.get("shots") or [] if s.get("start") is not None]
    audio_end = float((sl.get("audio") or {}).get("duration_sec") or (shots[-1]["start"] + shots[-1]["dur"])) if shots else 0.0
    frame = lambda t: int(round(t * FPS))
    for i, shot in enumerate(shots):
        end = float(shots[i + 1]["start"]) if i + 1 < len(shots) else audio_end + TAIL_SEC
        story = stories.get(shot.get("story")) or (stories.get(next(iter(stories))) if shot.get("kind") == "hook" and stories else None)
        parts = parts_of(shot, end)
        main = main_block(shot, story, order.get(shot.get("story"), 0), sl, vis)
        scenes = []
        for k, (t0, t1, cues) in enumerate(parts):
            sc = {"id": f"s{shot['id']:02d}" + ("" if k == 0 else "abcdef"[k - 1]), "_t0": t0, "_t1": t1, "_cues": cues}
            if k == 0:
                sc.update(block=main["block"], props={a: b for a, b in main["props"].items() if b not in (None, "")})
                if main.get("footage"):
                    sc["footage"] = main["footage"]
                if main.get("needs_source") or FV.BLOCKS[main["block"]]["source"]:
                    sc["source"] = source_of(story, date, shot.get("story") in verified)
            elif shot.get("kind") == "outro" and k == len(parts) - 1:
                sc.update(block="title", props={"eyebrow": f"一手 AI 日报 · {date}", "lines": ["我们", "**明天见**"]})
            else:
                f = vis.take(shot.get("story"))
                if not f:                       # 没有画面可换：并回前一个场景
                    scenes[-1]["_t1"] = t1
                    scenes[-1]["_cues"] = scenes[-1]["_cues"] + cues
                    continue
                title = (story or {}).get("title") or ""
                sc.update(block="footage", footage=f, props={"headline": clip(shot.get("label") or title, 22),
                                                             **({"sub": f"来源 · {f['credit']}"} if f.get("credit") else {})})
            scenes.append(sc)
        for sc in scenes:
            t0, t1, cues = sc.pop("_t0"), sc.pop("_t1"), sc.pop("_cues")
            sc["dur"] = round((frame(t1) - frame(t0)) / FPS, 4)
            sc["narration"] = "".join(c["text"] for c in cues)
            sc["cues"] = scene_cues(cues, t0, t1)
            if order.get(shot.get("story")) and sc["block"] != "title":
                sc["kicker"] = clip(f"{order[shot['story']]:02d} · {(story or {}).get('source') or ''}".rstrip(" ·"), 16)
            sb["scenes"].append(sc)
    audio = (sl.get("audio") or {}).get("file")
    for cand in (audio, os.path.join(shots_dir, os.path.basename(audio or "narration.mp3"))):
        if cand and os.path.exists(cand):
            shutil.copyfile(cand, os.path.join(wd, "narration.mp3"))
            sb["audio"]["narration"] = "narration.mp3"
            break
    return sb


def main(argv=None):
    ap = argparse.ArgumentParser(description="日报新闻视频 · 积木版（试验线）")
    ap.add_argument("shotlist")
    ap.add_argument("--shots-dir", help="素材目录（默认 output/video/<date>/）")
    ap.add_argument("--slug", help="产物目录名（默认 daily-<date>）")
    ap.add_argument("--render", action="store_true", help="规范校验没有错误就渲染成片")
    ap.add_argument("--scale", type=float, default=1.0, help="1 = 1920×1080；1.3334 ≈ 2560×1440")
    a = ap.parse_args(argv)
    sl = FV.load(a.shotlist)
    shots_dir = a.shots_dir or os.path.join(FV.ROOT, "output", "video", sl.get("date") or "")
    sb = build(sl, shots_dir, a.slug)
    path = os.path.join(FV.work_dir(sb), "storyboard.json")
    FV.save(path, sb)
    errors, warnings = FV.lint(sb)
    FV.report(errors, warnings)
    kinds = {}
    for s in sb["scenes"]:
        kinds[s["block"]] = kinds.get(s["block"], 0) + 1
    print(f"[daily_blocks] {len(sb['scenes'])} 个场景 · {FV.total_sec(sb):.1f} 秒 · " + "、".join(f"{k} {v}" for k, v in sorted(kinds.items(), key=lambda x: -x[1])) + f" → {path}")
    if errors:
        return 1
    if a.render:
        out = FV.render(sb, path, scale=a.scale)
        print(f"[daily_blocks] 成片：{out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
