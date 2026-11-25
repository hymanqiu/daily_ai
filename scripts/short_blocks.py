#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
竖屏精修版 · 积木版（试验线）：同一条短稿、同一条配音，换一种画法
══════════════════════════════════════════════════════════════════════════
竖屏精修版（build_short.py）现在的画面是「网页截图 / 配图 + 几张卡片」。这里用财经积木库的规矩另画一版：
每句旁白一个画面，全部由代码逐帧画（开场大数字、要点逐条出、关键词、引语、数字滚动），真实画面放进画框里。
Remotion 合成在 video_fx/src/fin/vertical.tsx（FinShort，1080×1920）。

不动正式版：build_short.build() 出完两个品牌的正式竖屏之后调这里，多出一条 <slug>_<sid>_short_blocks.mp4 放在旁边，
随手机发布包发一条「积木版（对比用）」。任何一步失败只记日志，正式版不受影响。开关：SHORT_BLOCKS（默认开，设 0 关）。

内容一个字不新写：
  · 钩子、数字卡、引语、观点 → 直接用短稿里已经过了校验的字段
  · 其余每句（原来配截图 / 配图的句子）→ 让模型选画面类型并填字（prompts/build-blocks.md，和横屏积木版同一套校验：
    数字、日期、英文名必须在材料里逐字出现）；竖屏放不下图表，只许 bigNumber / points / keyword / page，字数按竖屏收紧。
    没过校验、模型挂了、没密钥 → 用这句原来的真实画面（划亮片段 / 截图 / 配图）。
"""

import os
import re
import sys
import json
import shutil
import subprocess

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import daily_blocks as DB  # noqa: E402
import fx_clips as FX  # noqa: E402

FPS = 30
ENABLED = os.environ.get("SHORT_BLOCKS", "1") != "0"
AI_TAG = "AI 合成配音"
PLAN_TIMEOUT = 120         # 模型配画面最多等这么多秒：到点没回来就不等了，全用真实画面兜底
RENDER_TIMEOUT = 360       # Remotion 渲染最多这么多秒：超了算没出成（工作流里出竖屏那一步限时 20 分钟，正式版平时 4 分钟）
V_BLOCKS = ("bigNumber", "points", "keyword", "page")
POINT_MAX, KEY_MAX, LABEL_MAX, TITLE_MAX, HEAD_MAX = 14, 8, 14, 9, 13     # 竖屏一行放得下的全宽字数
NOTE = ("## 这一条是竖屏（1080×1920），版面窄\n\n"
        "- 只能用 `bigNumber`、`points`、`keyword`、`page` 四种；**不要**用 barCompare / timeline / relationGraph（竖屏放不下）。\n"
        f"- 字数收紧：`points` 的 title ≤ {TITLE_MAX} 字、每条 ≤ {POINT_MAX} 字；`keyword` 每行 ≤ {KEY_MAX} 字；`bigNumber` 的 label ≤ {LABEL_MAX} 字；"
        f"`page` 的 headline ≤ {HEAD_MAX} 字。\n- 不要写 `bg` 字段。\n")


def frames(t):
    return int(round(float(t) * FPS))


def fit_vertical(sc):
    """横屏校验过的画面 → 竖屏放不放得下。放得下返回 (kind, props)，否则 None（调用方用真实画面兜底）。"""
    if not sc:
        return None
    b, p = sc["block"], sc["props"]
    if b == "bigNumber":
        label = p.get("label") or ""
        if DB.flen(label) > LABEL_MAX:
            return None
        num = f"{p.get('prefix', '')}{p['value']:.{p.get('decimals', 0)}f}{(p.get('suffix') or '').strip()}"
        return "number", {"number": num, "label": label}
    if b == "points":
        if DB.flen(p["title"]) > TITLE_MAX or any(DB.flen(x) > POINT_MAX for x in p["points"]):
            return None
        return "points", {"title": p["title"], "points": p["points"]}
    if b == "title":
        if any(DB.flen(x) > KEY_MAX for x in p["lines"]):
            return None
        return "keyword", {"lines": p["lines"]}
    if b == "page":
        return "page", {"headline": DB.clip(p["headline"], HEAD_MAX)}
    return None


class Assets:
    """这条短稿能用的真实画面 → 复制 / 转码到渲染目录。同一个画面只用一次。"""

    def __init__(self, assets, shots_dir, pub, run=subprocess.run):
        self.by_id = {a["id"]: a for a in assets}
        self.shots_dir, self.pub, self.run, self.used = shots_dir, pub, run, set()
        os.makedirs(os.path.join(pub, "media"), exist_ok=True)

    def take(self, aid, dur):
        a = self.by_id.get(aid)
        if not a or aid in self.used:
            return None
        src = os.path.join(self.shots_dir, a["file"])
        if not os.path.exists(src):
            return None
        self.used.add(aid)
        name = re.sub(r"[^\w.]", "_", aid) + os.path.splitext(a["file"])[1].lower()
        dst = os.path.join("media", name)
        try:
            if name.endswith(".mp4"):       # 划亮片段：统一尺寸，最后一帧多停几秒（片段可能比这句短）
                self.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-i", src, "-an",
                          "-vf", f"scale=1920:1080,tpad=stop_mode=clone:stop_duration={max(2.0, dur):.1f}",
                          "-c:v", "libx264", "-crf", "18", "-pix_fmt", "yuv420p", os.path.join(self.pub, dst)], check=True)
            else:                            # 截图 / 配图：长网页只取上面一屏多一点，别把 4K 长图整张塞给渲染器
                self.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-i", src,
                          "-vf", "crop=iw:min(ih\\,iw*0.75):0:0,scale=1620:-2", "-frames:v", "1", "-q:v", "3",
                          os.path.join(self.pub, os.path.splitext(dst)[0] + ".jpg")], check=True)
                dst = os.path.splitext(dst)[0] + ".jpg"
        except (subprocess.CalledProcessError, OSError):
            return None
        return {"src": dst, "credit": a.get("host") or ""}

    def spare(self, dur):
        for aid in self.by_id:
            if aid not in self.used:
                f = self.take(aid, dur)
                if f:
                    return f
        return None


def cues_for(text, t0, t1, chunks):
    """一句旁白 → 几段字幕（相对场景起点的秒），按字数分时间。"""
    parts = [p for p in chunks(text) if p.strip()] or ([text] if text else [])
    total = sum(len(p) for p in parts) or 1
    out, t = [], t0
    for p in parts:
        d = (t1 - t0) * len(p) / total
        out.append({"t": round(max(0.0, t), 3), "d": round(max(0.2, d - 0.02), 3), "text": p})
        t += d
    return out


def build_board(script, segs, spans, assets, shots_dir, pub, title, brand, date, source="", llm=None, outro="", log=print, run=subprocess.run):
    """短稿 + 画面段（build_short.segments 的结果）→ FinShort 的分镜。素材放进 pub/media/。"""
    import build_short as BS
    pool = Assets(assets, shots_dir, pub, run)
    hook = script.get("hook") or {}
    hay = (title or "") + (source or "") + "".join(ln.get("text") or "" for ln in script["lines"])
    span_of = {id(ln): sp for ln, sp in zip(script["lines"], spans)}
    open_parts = []
    for i, sg in enumerate(segs):
        v = sg["visual"]
        if v not in ("hook", "number", "quote", "take", "end"):
            prev = segs[i - 1]["visual"] if i else None
            open_parts.append({"id": f"v{i:02d}", "story": "s", "text": sg["line"].get("text") or "",
                               **({"prev": {"number": "bigNumber", "quote": "quote", "hook": "bigNumber"}.get(prev, "page")} if prev else {})})
    chosen = {}
    if llm and open_parts:
        import concurrent.futures as cf
        ex = cf.ThreadPoolExecutor(max_workers=1)
        fut = ex.submit(DB.plan_scenes, open_parts, {"s": {"title": title or "", "summary": (source or "")[:1800], "hay": hay,
                                                          "visuals": len(assets)}}, llm, 1, log, NOTE)
        try:
            chosen = fut.result(timeout=PLAN_TIMEOUT)
        except cf.TimeoutError:
            log(f"  [积木] 模型 {PLAN_TIMEOUT} 秒没回来 → 不等了，用真实画面")
        ex.shutdown(wait=False)
    scenes = []
    for i, sg in enumerate(segs):
        v, ln = sg["visual"], sg["line"]
        dur = (frames(sg["end"]) - frames(sg["start"])) / FPS
        sc = {"id": f"v{i:02d}", "dur": round(dur, 4)}
        if v == "hook":
            sc.update(kind="hook", props={"big": hook.get("big") or title or "", **({"number": hook["number"]} if hook.get("number") else {})})
        elif v == "number":
            sc.update(kind="number", props={"number": ln.get("number") or "", "label": DB.clip(ln.get("label") or "", 16)})
        elif v == "quote":
            sc.update(kind="quote", props={"text": ln.get("quote") or ln.get("text") or ""})
        elif v == "take":
            sc.update(kind="quote", props={"text": ln.get("text") or "", "who": "我的看法"})
        elif v == "end":
            sc.update(kind="end", props={"line": outro})
        else:
            fit = fit_vertical(chosen.get(sc["id"]))
            own = v if v in pool.by_id else None
            if fit and fit[0] != "page":
                sc.update(kind=fit[0], props=fit[1])
            else:
                f = (pool.take(own, dur) if own else None) or pool.spare(dur)
                head = (fit[1]["headline"] if fit else "")
                if f:
                    sc.update(kind="footage", footage=f, props={"headline": head} if head else {})
                else:        # 没有画面可用：把这句话的开头当关键词
                    words = DB.two_lines(DB.clip(ln.get("text") or title or "", KEY_MAX * 2), KEY_MAX) or [DB.clip(ln.get("text") or title or "", KEY_MAX)]
                    sc.update(kind="keyword", props={"lines": words})
        if ln.get("text") and id(ln) in span_of:
            st, d = span_of[id(ln)]
            sc["cues"] = cues_for(ln["text"], st - sg["start"], st + d - sg["start"], BS.chunks)
        scenes.append(sc)
    # 一段里并了几句（相邻同画面）时，后面几句的字幕也要有
    for sc, sg in zip(scenes, segs):
        extra = [l2 for l2 in script["lines"] if l2 is not sg["line"] and l2.get("visual") == sg["visual"]
                 and id(l2) in span_of and sg["start"] <= span_of[id(l2)][0] < sg["end"]]
        for l2 in extra:
            st, d = span_of[id(l2)]
            sc.setdefault("cues", []).extend(cues_for(l2["text"], st - sg["start"], st + d - sg["start"], BS.chunks))
    return {"meta": {"title": title or "", "brand": brand, "date": date or "", "tag": AI_TAG}, "scenes": scenes}


def render(board, pub, audio, out_mp4, total, remotion=None, ffmpeg=None):
    """分镜 → Remotion 渲无声画面 → 配上旁白。"""
    remotion, ffmpeg = remotion or FX.run_remotion, ffmpeg or FX.run_ffmpeg
    work = os.path.dirname(pub.rstrip("/"))
    props = os.path.join(work, "blocks_props.json")
    with open(props, "w", encoding="utf-8") as f:
        json.dump({"board": board}, f, ensure_ascii=False)
    silent = os.path.join(work, "blocks_silent.mp4")
    remotion(["render", "src/fin/index.tsx", "FinShort", silent, f"--props={props}", f"--public-dir={pub}",
              "--codec=h264", "--pixel-format=yuv420p", "--crf=18"], timeout=RENDER_TIMEOUT)
    ffmpeg(["-i", silent, "-i", audio, "-map", "0:v", "-map", "1:a", "-vf", f"fade=t=out:st={max(total - 0.4, 0):.3f}:d=0.4,format=yuv420p",
            "-c:v", "libx264", "-preset", "fast", "-crf", "20", "-r", str(FPS), "-c:a", "aac", "-b:a", "160k", "-ar", "48000",
            "-t", f"{total:.3f}", "-movflags", "+faststart", out_mp4], work)
    return out_mp4


def make(script, segs, spans, total, assets, shots_dir, work, out_mp4, audio, title, brand, date, source="", llm=None, outro="", log=print):
    """build_short.build() 调这个：出一条积木版竖屏。成功返回成片路径；任何一步失败抛异常（调用方只记日志）。"""
    pub = os.path.join(work, "blocks_pub")
    shutil.rmtree(pub, ignore_errors=True)
    os.makedirs(pub)
    board = build_board(script, segs, spans, assets, shots_dir, pub, title, brand, date, source=source, llm=llm, outro=outro, log=log)
    kinds = {}
    for s in board["scenes"]:
        kinds[s["kind"]] = kinds.get(s["kind"], 0) + 1
    log("  积木版分镜：" + "、".join(f"{k} {n}" for k, n in sorted(kinds.items(), key=lambda x: -x[1])))
    with open(os.path.join(work, "blocks_board.json"), "w", encoding="utf-8") as f:
        json.dump(board, f, ensure_ascii=False, indent=1)
    return render(board, pub, audio, out_mp4, total)
