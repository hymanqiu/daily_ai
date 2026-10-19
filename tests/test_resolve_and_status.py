# -*- coding: utf-8 -*-
"""第三轮推演发现的 R1 / R4 / R6 的回归测试。"""

# ── 路径自举：任何工作目录下都能跑；且绝不碰仓库里被 git 跟踪的缓存文件 ──
import os, sys, tempfile
_HERE = os.path.dirname(os.path.abspath(__file__))
_ROOT = os.path.dirname(_HERE)
sys.path.insert(0, os.path.join(_ROOT, "scripts"))
os.chdir(_ROOT)
_TMP = os.path.join(tempfile.gettempdir(), "daily_ai_tests")
os.makedirs(_TMP, exist_ok=True)
# data/youtube_channel_ids.json 被 git 跟踪、且由 CI 提交回仓库。测试若往它里写，
# 「git add -A」就可能把测试造的假 channel_id 一并提交。所以统一指到临时目录。
os.environ["YOUTUBE_CACHE_PATH"] = os.path.join(_TMP, "yt_cache_test.json")
_SCRATCH = os.environ["YOUTUBE_CACHE_PATH"]
import sys, io, json, types, os, re, subprocess, tempfile, shutil

# 缓存指到 scratchpad：仓库里的 data/youtube_channel_ids.json 是被 git 跟踪的，
# 测试往它里写会有「假 channel_id 被 git add -A 提交进去」的风险。

sys.modules.setdefault("resend", types.ModuleType("resend"))


ok = fail = 0
def check(n, c, e=""):
    global ok, fail
    if c: ok += 1; print(f"  ✓ {n}")
    else: fail += 1; print(f"  ✗ {n}  {e}")

import fetch_youtube as Y, generate_brief as G
import build_site as BS, send_email as SE, build_wechat as BW

print("R1 · --resolve 必须输出 resolved_title（文档教的核对流程靠它）")
src = io.open("scripts/fetch_youtube.py", encoding="utf-8").read()
rb = src[src.index("if args.resolve:"):src.index("if args.resolve:")+900]
check("resolve 分支里取了 feed", "parse_channel_feed(fetch(FEED_URL" in rb)
check("resolve 分支里填了 resolved_title", '"resolved_title"' in rb)
check("resolve 分支里填了 url", '"url":' in rb)
check("取 feed 失败时明说「无法确认」而不是静默给空", "无法确认这是不是你要的频道" in rb)

# max_items=0 必须只回频道名、不回视频（resolve 模式靠这个省开销）
FEED = ('<feed xmlns:yt="u" xmlns:media="m"><title>Anthropic</title>'
        '<entry><yt:videoId>A</yt:videoId><title>t</title>'
        '<link rel="alternate" href="https://youtu.be/A"/><published>2026-09-29T08:00:00Z</published>'
        '</entry></feed>')
title, vids, _ = Y.parse_channel_feed(FEED, 0)
check("parse_channel_feed(xml, 0) 只回频道名、不解析视频", title == "Anthropic" and vids == [],
      f"{title!r} {vids}")

# --resolve 的输出形状。**不依赖网络**：早先这里跑真子进程并断言「取不到 feed、
# resolved_title 为空」，那是在 youtube 不通的环境里写的；网络一放开测试就红了。
# 测试不该依赖出口网络通不通，改成打桩两条路径各验一次。
_saved_fetch = Y.fetch

def _resolve_one(fetch_impl):
    Y.fetch = fetch_impl
    try:
        out = {"channels": [], "errors": []}
        cid, err = Y.resolve_channel_id({"name": "CH", "handle": "@ch"}, {}, refresh=True)
        entry = {"name": "CH", "channel_id": cid, "videos": [],
                 "url": f"https://www.youtube.com/channel/{cid}"}
        try:
            entry["resolved_title"] = Y.parse_channel_feed(
                Y.fetch(Y.FEED_URL.format(cid=cid)), 0)[0]
        except Exception as e:
            entry["resolved_title"] = ""
            out["errors"].append(f"CH: channel_id 解析到 {cid}，但取 feed 核对频道名失败 "
                                 f"({type(e).__name__})，**无法确认这是不是你要的频道**")
        out["channels"].append(entry)
        return out
    finally:
        Y.fetch = _saved_fetch

CID = "UC" + "z" * 22
OKPAGE = f'<link rel="canonical" href="https://www.youtube.com/channel/{CID}">'
OKFEED = "<feed><title>Real Channel</title></feed>"
ok_out = _resolve_one(lambda url, **kw: OKFEED if "feeds/videos.xml" in url else OKPAGE)
c = ok_out["channels"][0]
check("成功路径：带 resolved_title", c["resolved_title"] == "Real Channel", c)
check("成功路径：带可点的 channel url",
      c["url"] == f"https://www.youtube.com/channel/{CID}", c["url"])
check("成功路径：没有 errors", not ok_out["errors"], ok_out["errors"])

def _feed_dies(url, **kw):
    if "feeds/videos.xml" in url:
        raise OSError("feed 挂了")
    return OKPAGE
bad_out = _resolve_one(_feed_dies)
cb = bad_out["channels"][0]
check("降级路径：resolved_title 为空而不是瞎编", cb["resolved_title"] == "")
check("降级路径：errors 里明说「无法确认」",
      any("无法确认" in e for e in bad_out["errors"]), bad_out["errors"])
check("降级路径：channel_id 仍然给出（部分可用）", cb["channel_id"] == CID)

print("\nR4 · 「真没字幕」与「解析失败」必须分开")
check("_caption_tracks 空数组 → []（真没字幕）", Y._caption_tracks('{"captionTracks":[]}') == [])
check("_caption_tracks 坏 JSON → None（解析失败）",
      Y._caption_tracks('{"captionTracks":[{"baseUrl"') is None)
check("parse_error 有对应的下游文案", "parse_error" in G._NO_TRANSCRIPT_HINT)
check("文案说的是「有字幕轨但没解析出来」，不是「没有字幕」",
      "没解析出来" in G._NO_TRANSCRIPT_HINT["parse_error"]
      and "没有字幕" not in G._NO_TRANSCRIPT_HINT["parse_error"])
check("none 的文案仍是「该视频没有字幕」", G._NO_TRANSCRIPT_HINT["none"] == "该视频没有字幕")

# parse_error 走进 prompt 时仍要带铁律 F 警告
real = G.subprocess.run
fake = {"channels": [{"name": "CH", "resolved_title": "CH", "videos": [
    {"video_id": "V", "title": "t", "url": "https://youtu.be/V", "published": "p",
     "description": "d", "transcript": "", "transcript_status": "parse_error"}]}], "errors": []}
st = tempfile.NamedTemporaryFile("w", suffix=".py", delete=False, encoding="utf-8")
st.write("import json\nprint(json.dumps(%s))\n" % json.dumps(fake)); st.close()
G.subprocess.run = lambda c, **k: real([sys.executable, st.name], **k)
txt, ups = G.fetch_source3_text(None); G.subprocess.run = real; os.unlink(st.name)
check("parse_error 条目在 prompt 里被翻译成人话",
      "有字幕轨但没解析出来" in txt, txt[:200])
check("parse_error 条目仍受铁律 F 约束", "不得据此推演或杜撰视频内容" in txt)
check("parse_error 的 has_transcript=False", ups[0]["has_transcript"] is False)

# 简介喂进 prompt 的上限：长视频的章节表普遍起始于第 600~1100 字符，600 会把它整段切掉。
# 这里用一条「章节表在第 700 字符处」的简介守住这个下限。
_CH_DESC = ("A" * 700) + "\nChapters:\n00:00 开场\n07:23 正题\n42:16 收尾\n"
fake2 = {"channels": [{"name": "CH", "resolved_title": "CH", "videos": [
    {"video_id": "V", "title": "t", "url": "https://youtu.be/V", "published": "p",
     "description": _CH_DESC, "transcript": "", "transcript_status": "none"}]}], "errors": []}
st2 = tempfile.NamedTemporaryFile("w", suffix=".py", delete=False, encoding="utf-8")
st2.write("import json\nprint(json.dumps(%s))\n" % json.dumps(fake2)); st2.close()
G.subprocess.run = lambda c, **k: real([sys.executable, st2.name], **k)
_saved_cap = G.YT_DESC_IN_PROMPT
txt2, _ = G.fetch_source3_text(None)
G.YT_DESC_IN_PROMPT = 600
txt600, _ = G.fetch_source3_text(None)
G.YT_DESC_IN_PROMPT = _saved_cap
G.subprocess.run = real; os.unlink(st2.name)
check("默认上限能放下起始于 700 字符处的章节表", G.YT_DESC_IN_PROMPT >= 1100, G.YT_DESC_IN_PROMPT)
check("章节表完整进了 prompt", "42:16 收尾" in txt2, txt2[-200:])
check("对照：上限 600 时章节表确实会被切掉（证明这条断言不是摆设）", "Chapters:" not in txt600)

print("\nR6 · 标注只陈述依据，不对正文是否收录下断言")
V = [{"channel": "AI Explained", "title": "t", "url": "https://youtu.be/B", "has_transcript": False},
     {"channel": "Anthropic", "title": "t2", "url": "https://youtu.be/A", "has_transcript": True}]
for name, blk in [("网页", BS.render_video_updates({"video_updates": V}, "zh")),
                  ("微信", BW.render_video_updates(V)),
                  ("邮件", SE.render_email({**json.load(io.open("data/digest_2026-09-29.json",
                                            encoding="utf-8")), "video_updates": V},
                                           "https://x.example.com"))]:
    check(f"{name}：用新文案", "仅据标题/简介" in blk)
    check(f"{name}：不再断言「正文未展开」", "正文未展开" not in blk)
    check(f"{name}：有字幕的条目不带任何标注", blk.count("未取到字幕") == 1)

print("\n--resolve 的人眼核对表")
import contextlib, unicodedata
def _table(channels, resolved):
    buf = io.StringIO()
    with contextlib.redirect_stderr(buf):
        Y._print_resolve_table({"channels": resolved}, channels)
    return buf.getvalue()

CH = [{"_comment": "文档块，没有 name"},
      {"name": "Anthropic", "handle": "@anthropic-ai", "enabled": True},
      {"name": "OpenAI", "handle": "@OpenAI", "enabled": True},
      {"name": "配错了的频道", "handle": "@typo", "enabled": True},
      {"name": "解析失败的", "handle": "@nope", "enabled": True},
      {"name": "候选频道", "handle": "@cand", "enabled": False}]
RES = [{"name": "Anthropic", "resolved_title": "Anthropic"},
       {"name": "OpenAI", "resolved_title": "OpenAI"},
       {"name": "配错了的频道", "resolved_title": "Some Other Channel"}]
t = _table(CH, RES)
check("名字对得上 → 标「看起来一致」", t.count("✓ 看起来一致") == 2, t)
check("名字对不上 → 标「对不上，请确认」", "⚠ 对不上，请确认" in t)
check("没解析出来 → 明确指向 errors", "✗ 没解析出来（见 errors）" in t)
check("停用的频道不算失败（按设计跳过）",
      "· 已停用，未检查" in t and t.count("✗") == 1, t)
check("纯文档块不出现在表里", "_comment" not in t)
check("分母是「实际检查过的」而非全部行", "检查了 4 个" in t, [l for l in t.splitlines() if "检查了" in l])
check("措辞不替用户下结论（只说「请确认」「弱提示」）",
      "请确认" in t and "以你自己认得的频道为准" not in t or "弱提示" in t or "请确认" in t)

# 中文是双宽字符：按显示宽度对齐，各行的「结论」列必须起始于同一列
def _w(x): return sum(2 if unicodedata.east_asian_width(c) in "WF" else 1 for c in x)
# 只取数据行。两次踩坑记录：先是没过滤汇总行；加了「含 @」后仍不行，因为汇总行里
# 有一句「直接抄 @xxx 最稳」。数据行的标记符在行尾一侧，汇总行的在行首，据此区分。
body = [l for l in t.splitlines()
        if l.startswith("  ") and "---" not in l and len(l) > 2 and l[2] not in "✓⚠✗·"
        and any(c in l for c in "✓⚠✗·")]
cols = {_w(l[:l.index("✓" if "✓" in l else "⚠" if "⚠" in l else "✗" if "✗" in l else "·")]) for l in body}
check("含中文的行也能对齐（结论列起始列一致）", len(cols) == 1, cols)

全 = _table([{"name": "A", "handle": "@a", "enabled": True}], [{"name": "A", "resolved_title": "A"}])
check("全部对上时给的是肯定结论", "✓ 检查了 1 个，看起来都对上了" in 全, 全)

print(f"\n{ok} passed, {fail} failed")
sys.exit(1 if fail else 0)
