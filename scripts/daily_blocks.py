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

画面内容从哪来：
  · 已经过了上游校验的直接用：开场 / 数字卡的数字、引语、图表（chart 字段）、章节标题、片尾
  · 其余每一段（截图镜头、以及一镜拆开后的后半段）交给模型配画面（prompts/build-blocks.md）：旁白和时间一个字不动，
    模型只选画面类型并填字。逐项校验——数字、日期、英文名必须在这条新闻的标题 / 摘要 / 旁白里逐字出现；没过的打回一次，
    还不过就用兜底（这条新闻的真实画面 → 标题卡）。模型挂了、没密钥也一样走兜底，照样出片。
  · 模型可以给画面加一个背景描述（bg）→ AI 生成的示意画面（gen_visual.py）；描述里不许有新闻里的名字和数字，全片最多三分之一。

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
MIN_PART = 2.05
MAX_PART = 6.3            # 拆出来的场景最好不超过这么久（规范校验的上限是 6.5）           # 拆出来的场景不短于这么久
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
    # 在字幕的断句处切：每段不短于 MIN_PART，在此前提下让最长的一段尽量短；段数取「最长段不超过 MAX_PART」的最少段数
    from itertools import combinations
    marks = [c["start"] for c in cues[1:]]
    best = None
    for n in range(2, min(len(cues), 6) + 1):
        for comb in combinations(marks, n - 1):
            bounds = [start, *comb, end]
            lens = [b - a for a, b in zip(bounds, bounds[1:])]
            if min(lens) < MIN_PART:
                continue
            key = (max(lens) > MAX_PART, max(lens) if max(lens) > MAX_PART else n, max(lens))
            if best is None or key < best[0]:
                best = (key, bounds)
    if not best:
        return [(start, end, cues)]
    bounds = best[1]
    return [(a, b, [c for c in cues if a <= c["start"] < b or (k == 0 and c["start"] < a)]) for k, (a, b) in enumerate(zip(bounds, bounds[1:]))]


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
        self.pool, self.made, self.used_fx = {}, 0, set()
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
        """这一镜自己的原始网页：有「原文划亮」片段（fx_NN.mp4：整页推近到原文、逐行划亮，fx_clips.py 出的）就用它，
        没有就用网页截图的第一屏；用过就从池子里拿掉。"""
        p = self.pool.get(shot.get("story"))
        fx = os.path.join(self.shots_dir, f"fx_{int(shot['id']):02d}.mp4")
        if p and os.path.exists(fx) and fx not in self.used_fx:
            self.used_fx.add(fx)
            p["pages"] = [it for it in p["pages"] if not (it["shot"] == shot["id"] and it["screen"] == 0)]
            dst = os.path.join("media", f"fx_{int(shot['id']):02d}.mp4")
            try:        # 统一成 1080p，并把最后一帧多停几秒：划亮片段只有一镜的头一段那么长，场景比它长时停在划亮完成的画面上
                self.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-i", fx, "-an",
                          "-vf", "scale=1920:1080,tpad=stop_mode=clone:stop_duration=4", "-c:v", "libx264", "-crf", "18", "-pix_fmt", "yuv420p",
                          os.path.join(self.wd, dst)], check=True)
                return {"src": dst, "credit": shot.get("host") or p["credit"], "dim": 0.92}
            except (subprocess.CalledProcessError, OSError):
                pass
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


# ─────────────────────────────────────────────────────────
# 让模型给每一段旁白配画面（旁白和时间不动），再逐项校验
# ─────────────────────────────────────────────────────────
PROMPT = os.path.join(FV.ROOT, "prompts", "build-blocks.md")
PLAN_BLOCKS = ("bigNumber", "barCompare", "timeline", "relationGraph", "points", "keyword", "page")
TOKEN_RE = re.compile(r"[A-Za-z][A-Za-z0-9.\-+]*|\d[\d,]*(?:\.\d+)?")
BG_MAX = 60
BG_SHARE = 0.34            # 最多这么多时长垫 AI 画面（fin_video 的警告线是 0.4）


def _norm(s):
    return re.sub(r"[\s　,，]+", "", str(s or ""))


def facts_ok(text, hay):
    """文字里的数字、英文名都要在原文里逐字出现（中文措辞允许是旁白的短语）。"""
    nhay = _norm(hay).lower()
    return all(_norm(t).lower() in nhay for t in TOKEN_RE.findall(str(text or "")))


def validate_scene(raw, hay):
    """模型写的一个画面 → ({"block", "props"}, "") 或 (None, 原因)。hay = 这条新闻的标题 + 摘要 + 旁白。"""
    import build_shotlist as BS
    if not isinstance(raw, dict) or raw.get("block") not in PLAN_BLOCKS:
        return None, f"未知画面类型 {raw.get('block') if isinstance(raw, dict) else raw!r}"
    b = raw["block"]
    if b == "bigNumber":
        num, label = str(raw.get("number") or "").strip(), clip(str(raw.get("label") or ""), 26)
        n = parse_number(num)
        if not n or _norm(num) not in _norm(hay):
            return None, f"数字 {num!r} 不在原文里"
        if not label or not facts_ok(label, hay):
            return None, f"说明 {label!r} 里有原文没有的数字 / 名字"
        return {"block": "bigNumber", "props": {"label": label, **n}}, ""
    if b in ("barCompare", "timeline", "relationGraph"):
        chart = dict(raw, type={"barCompare": "compare", "timeline": "timeline", "relationGraph": "graph"}[b])
        ok, why = BS.validate_chart(chart, hay)
        if ok and b == "relationGraph" and len(ok.get("nodes") or []) < 3:
            return None, "关系图至少要三个对象（两个对象一条线撑不起一个画面，改用 points 或 keyword）"
        cb = chart_block(ok) if ok else None
        return ({"block": cb[0], "props": cb[1]}, "") if cb else (None, why or "图表填得不完整")
    if b == "points":
        title, pts = clip(str(raw.get("title") or ""), 16), [clip(str(x), 22) for x in raw.get("points") or [] if str(x).strip()][:3]
        if not title or len(pts) < 2 or not all(facts_ok(x, hay) for x in [title] + pts):
            return None, "要点不足两条，或里面有原文没有的数字 / 名字"
        return {"block": "points", "props": {"title": title, "points": pts}}, ""
    if b == "keyword":
        lines = [str(x).strip() for x in raw.get("lines") or [] if str(x).strip()][:2]
        if not lines or any(flen(x) > 12 for x in lines) or not all(facts_ok(x, hay) for x in lines):
            return None, "关键词要 1～2 行、每行不超过 12 字，且不含原文没有的数字 / 名字"
        return {"block": "title", "props": {"lines": lines}}, ""
    headline = clip(str(raw.get("headline") or ""), 22)
    if not headline or not facts_ok(headline, hay):
        return None, "page 的标题为空，或里面有原文没有的数字 / 名字"
    return {"block": "page", "props": {"headline": headline}}, ""


def validate_bg(subject, hay):
    """背景画面的描述：不长、不含这条新闻里的任何专有名词（英文名）和数字。合规返回清理后的描述，否则 None。"""
    subject = " ".join(str(subject or "").split())
    if not subject or len(subject) > BG_MAX or re.search(r"\d", subject):
        return None
    names = {t.lower() for t in TOKEN_RE.findall(hay) if t[0].isalpha() and len(t) >= 3}
    if any(t.lower() in names for t in TOKEN_RE.findall(subject)):
        return None
    return subject


def plan_scenes(open_parts, stories_info, llm, retries=1, log=print, note=""):
    """open_parts: [{"id", "story", "text", "prev"}]；stories_info: {sid: {"title", "summary", "hay"}}。
    返回 {id: {"block", "props", "bg"?}}——只含过了校验的；没过的不在里面（调用方用兜底画面）。"""
    if not open_parts or not llm:
        return {}
    with open(PROMPT, encoding="utf-8") as f:
        tpl = f.read()
    stories = json.dumps([{"id": k, "title": v["title"], "summary": v["summary"], "real_visuals": v.get("visuals", 0)}
                          for k, v in stories_info.items()], ensure_ascii=False, indent=1)
    out, todo, feedback = {}, list(open_parts), note          # note：调用方的附加要求（竖屏版用它收紧字数、限定画面类型）
    for attempt in range(retries + 1):
        prompt = (tpl.replace("{{STORIES}}", stories).replace("{{PARTS}}", json.dumps(todo, ensure_ascii=False, indent=1))
                  .replace("{{FEEDBACK}}", feedback))
        try:
            raw = llm(prompt, label="blocks" if not attempt else f"blocks-retry{attempt}")
            m = re.search(r"\{.*\}", raw, re.S)
            scenes = (json.loads(m.group(0)) if m else {}).get("scenes") or []
        except Exception as e:  # noqa: BLE001  模型挂了：全部走兜底，不让整条片子失败
            log(f"  [积木] 模型没给出画面（{str(e)[:120]}）")
            break
        by_id, bad = {x.get("id"): x for x in scenes if isinstance(x, dict)}, []
        for part in todo:
            raw_sc = by_id.get(part["id"])
            hay = stories_info.get(part["story"], {}).get("hay", "") + part["text"]
            sc, why = validate_scene(raw_sc, hay) if raw_sc else (None, "漏了这一段")
            if not sc:
                bad.append((part, why))
                continue
            bg = validate_bg(raw_sc.get("bg"), hay) if sc["block"] != "page" else None
            out[part["id"]] = dict(sc, **({"bg": bg} if bg else {}))
        if not bad:
            break
        for part, why in bad:
            log(f"  [积木] {part['id']} 打回（第 {attempt + 1} 次）：{why}")
        todo = [p for p, _ in bad]
        feedback = (note + "\n\n" if note else "") + "## 上一次这几段没过校验，请重写（其它段不用再给）\n\n" + "\n".join(f"- {p['id']}：{why}" for p, why in bad)
    return out


def build(sl, shots_dir, slug=None, run=subprocess.run, llm=None, digest=None, log=print):
    """日报分镜表 → 财经积木分镜表。素材（配音、裁好的截图、视频片段）复制到 output/finvideo/<slug>/。
    llm 给了就让模型为「没有现成画面内容」的段落配画面（plan_scenes）；不给就全用兜底（标题 / 网页截图）。
    digest 用来取每条新闻的摘要（校验的原文）；不给就只拿标题和旁白当原文。"""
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
    pool = {}
    if digest:
        import build_shotlist as BS
        pool = BS.story_pool(digest)
    info = {}
    for sid, st in stories.items():
        p = pool.get(st.get("url")) or {}
        summary = re.sub(r"<[^>]+>", "", p.get("summary") or "")
        narr = "".join(s.get("narration") or "" for s in shots if s.get("story") == sid)
        vp = vis.pool.get(sid) or {}
        info[sid] = {"title": st.get("title") or "", "summary": summary, "hay": (st.get("title") or "") + summary + narr,
                     "visuals": len(vp.get("media") or []) + len(vp.get("pages") or [])}

    # 第一遍：切段，定下哪些段的画面已经有了（数字卡、引语、图表、章节、开场、片尾），哪些交给模型
    plan = []
    for i, shot in enumerate(shots):
        end = float(shots[i + 1]["start"]) if i + 1 < len(shots) else audio_end + TAIL_SEC
        story = stories.get(shot.get("story")) or (stories.get(next(iter(stories))) if shot.get("kind") == "hook" and stories else None)
        for k, (t0, t1, cues) in enumerate(parts_of(shot, end)):
            fixed = None
            if k == 0 and (shot.get("kind") in ("hook", "chapter", "number", "quote", "outro") or isinstance(shot.get("chart"), dict)):
                fixed = main_block(shot, story, order.get(shot.get("story"), 0), sl, vis)
            elif k == 0 and shot.get("kind") == "screenshot" and os.path.exists(os.path.join(shots_dir, f"fx_{int(shot['id']):02d}.mp4")):
                f = vis.page_for(shot)          # 这一镜有「原文划亮」：它是最硬的真实画面，第一段直接用，不交给模型
                if f:
                    fixed = {"block": "footage", "footage": f,
                             "props": {"headline": clip((story or {}).get("title") or "", 22), "quiet": True}}
            plan.append({"id": f"s{shot['id']:02d}" + ("" if k == 0 else "abcdef"[k - 1]), "shot": shot, "story": story, "k": k,
                         "t0": t0, "t1": t1, "cues": cues, "fixed": fixed, "last": i + 1 == len(shots) and t1 == end})
    open_parts = []
    for n, p in enumerate(plan):
        sid = p["shot"].get("story") or (p["story"] or {}).get("id")          # 开场镜头没写 story：算头条的
        if p["fixed"] or p["shot"].get("kind") == "outro" or not sid:
            continue
        prev = plan[n - 1]["fixed"]["block"] if n and plan[n - 1]["fixed"] else None
        open_parts.append({"id": p["id"], "story": sid, "text": "".join(c["text"] for c in p["cues"]) or p["shot"].get("narration") or "",
                           **({"prev": prev} if prev else {})})
    chosen = plan_scenes(open_parts, info, llm, log=log) if llm else {}

    # 第二遍：拼场景。模型给的过了校验就用；没有就兜底：这条新闻的真实画面 → 关键词卡
    total = sum(frame(p["t1"]) - frame(p["t0"]) for p in plan) / FPS
    bg_sec, bg_seen = 0.0, set()
    for p in plan:
        shot, story, sid = p["shot"], p["story"], p["shot"].get("story") or (p["story"] or {}).get("id")
        title = (story or {}).get("title") or ""
        sc = {"id": p["id"]}
        pick = p["fixed"] or chosen.get(p["id"])
        if shot.get("kind") == "outro" and p["k"] > 0:
            pick = {"block": "title", "props": {"eyebrow": f"一手 AI 日报 · {date}", "lines": ["我们", "**明天见**"]}} if p["last"] else \
                   {"block": "title", "props": {"eyebrow": "后续关注", "lines": two_lines(clip(sl.get("cover_title") or sl.get("headline") or "", 24)) or ["明天继续"]}}
        if pick and pick["block"] == "page":
            f = vis.page_for(shot) or vis.take(sid)
            pick = {"block": "footage", "props": {"headline": pick["props"]["headline"], **({"sub": f"来源 · {f['credit']}"} if f and f.get("credit") else {})},
                    "footage": f} if f else {"block": "title", "props": {"lines": two_lines(pick["props"]["headline"]) or [clip(pick["props"]["headline"], 12)]}, "bg": None}
        if not pick:
            f = vis.page_for(shot) if p["k"] == 0 else vis.take(sid)
            head = clip(shot.get("label") or title, 22)
            pick = {"block": "footage", "props": {"headline": head, **({"sub": f"来源 · {f['credit']}"} if f.get("credit") else {})}, "footage": f} if f else \
                   {"block": "title", "props": {"lines": two_lines(clip(title, 24)) or [clip(title, 12)]}}
        sc.update(block=pick["block"], props={a: b for a, b in pick["props"].items() if b not in (None, "")})
        dur = (frame(p["t1"]) - frame(p["t0"])) / FPS
        if pick.get("footage"):
            sc["footage"] = pick["footage"]
        elif pick.get("bg") and pick["block"] != "quote" and pick["bg"] not in bg_seen and (bg_sec + dur) / max(total, 1) <= BG_SHARE:
            sc["footage"] = {"gen": {"subject": pick["bg"]}}
            bg_seen.add(pick["bg"])
            bg_sec += dur
        if pick.get("needs_source") or FV.BLOCKS[sc["block"]]["source"]:
            sc["source"] = source_of(story, date, sid in verified)
        if sc["block"] == "title" and order.get(sid) and not sc["props"].get("eyebrow"):
            sc["props"]["eyebrow"] = clip(f"{order[sid]:02d} · {(story or {}).get('source') or ''}".rstrip(" ·"), 16)
        sc["dur"] = round(dur, 4)
        sc["narration"] = "".join(c["text"] for c in p["cues"])
        sc["cues"] = scene_cues(p["cues"], p["t0"], p["t1"])
        if order.get(sid) and sc["block"] != "title":
            sc["kicker"] = clip(f"{order[sid]:02d} · {(story or {}).get('source') or ''}".rstrip(" ·"), 16)
        sb["scenes"].append(sc)
    audio = (sl.get("audio") or {}).get("file")
    for cand in (audio, os.path.join(shots_dir, os.path.basename(audio or "narration.mp3"))):
        if cand and os.path.exists(cand):
            shutil.copyfile(cand, os.path.join(wd, "narration.mp3"))
            sb["audio"]["narration"] = "narration.mp3"
            break
    return sb


LONG_RE = re.compile(r"这个画面 ([\d.]+) 秒，超过")
SOFT_MAX = 9.0             # 切不动的长句最多容忍到这么久（再长才拦）


def soften_long_scenes(errors, warnings):
    """「这个画面超过 6.5 秒」在日报积木版里降成警告（不超过 SOFT_MAX 秒的）。
    旁白和配音是现成的，只能在字幕断句处切；一整句没有断点、或切开后有一段太短时就切不动。为了多停零点几秒让整期不出片不值得
    （2026-11-25 用 11-24 的素材第一次在线上跑，三个 6.9 秒的场景把整条拦下了）。财经视频自己写稿，标准不变。"""
    keep, soft = [], []
    for e in errors:
        m = LONG_RE.search(e)
        (soft if m and float(m.group(1)) <= SOFT_MAX else keep).append(e)
    return keep, list(warnings) + [e + "（旁白切不动，照出）" for e in soft]


def main(argv=None):
    ap = argparse.ArgumentParser(description="日报新闻视频 · 积木版（试验线）")
    ap.add_argument("shotlist")
    ap.add_argument("--shots-dir", help="素材目录（默认 output/video/<date>/）")
    ap.add_argument("--slug", help="产物目录名（默认 daily-<date>）")
    ap.add_argument("--digest", help="当天的 digest（默认 data/digest_<date>.json；校验画面上的字要用摘要）")
    ap.add_argument("--no-llm", action="store_true", help="不调模型，只用兜底画面")
    ap.add_argument("--render", action="store_true", help="规范校验没有错误就渲染成片")
    ap.add_argument("--scale", type=float, default=1.0, help="1 = 1920×1080；1.3334 ≈ 2560×1440")
    a = ap.parse_args(argv)
    sl = FV.load(a.shotlist)
    shots_dir = a.shots_dir or os.path.join(FV.ROOT, "output", "video", sl.get("date") or "")
    digest, llm = None, None
    dpath = a.digest or os.path.join(FV.ROOT, "data", f"digest_{sl.get('date')}.json")
    if os.path.exists(dpath):
        digest = FV.load(dpath)
    if not a.no_llm and os.environ.get("OPENAI_API_KEY"):
        import build_shotlist as BS
        llm = BS.call_llm
    else:
        print("[daily_blocks] 不调模型（--no-llm 或没有 OPENAI_API_KEY）：没有现成画面内容的段落用兜底画面")
    sb = build(sl, shots_dir, a.slug, llm=llm, digest=digest)
    path = os.path.join(FV.work_dir(sb), "storyboard.json")
    FV.save(path, sb)
    errors, warnings = FV.lint(sb)
    warnings = [w for w in warnings if "search-excerpt" not in w and "未注明" not in w]      # 日报的来源核对在上游做过，这里不逐条重复
    errors, warnings = soften_long_scenes(errors, warnings)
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
