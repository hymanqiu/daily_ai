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
title, vids = Y.parse_channel_feed(FEED, 0)
check("parse_channel_feed(xml, 0) 只回频道名、不解析视频", title == "Anthropic" and vids == [],
      f"{title!r} {vids}")

# 端到端：喂缓存跑 --resolve，断言字段形状（feed 请求会因本容器网络策略失败，正是要测的降级路径）
cache = os.environ["YOUTUBE_CACHE_PATH"]; bak = cache + ".r3bak"
had = os.path.exists(cache)
if had: shutil.copy(cache, bak)
io.open(cache, "w", encoding="utf-8").write(json.dumps({"@anthropic-ai": "UCrDwWp7EBBv4NwvScIpBDOA"}))
out = json.loads(subprocess.run([sys.executable, "scripts/fetch_youtube.py", "--resolve"],
                                capture_output=True, text=True, timeout=180).stdout)
chans = out["channels"]
check("每个频道都带 resolved_title 键", all("resolved_title" in c for c in chans) and len(chans) > 0,
      f"{len(chans)} 个频道")
check("每个频道都带可点的 url", all(c.get("url", "").startswith("https://www.youtube.com/channel/UC")
                                     for c in chans))
check("取不到 feed 时 resolved_title 为空且 errors 里说清了",
      all(c["resolved_title"] == "" for c in chans)
      and any("无法确认" in e for e in out["errors"]), out["errors"][:1])
if had: shutil.move(bak, cache)
else: os.remove(cache)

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

print("\nR6 · 标注只陈述依据，不对正文是否收录下断言")
V = [{"channel": "AI Explained", "title": "t", "url": "https://youtu.be/B", "has_transcript": False},
     {"channel": "Anthropic", "title": "t2", "url": "https://youtu.be/A", "has_transcript": True}]
for name, blk in [("网页", BS.render_video_updates({"video_updates": V})),
                  ("微信", BW.render_video_updates(V)),
                  ("邮件", SE.render_email({**json.load(io.open("data/digest_2026-09-29.json",
                                            encoding="utf-8")), "video_updates": V},
                                           "https://x.example.com"))]:
    check(f"{name}：用新文案", "仅据标题/简介" in blk)
    check(f"{name}：不再断言「正文未展开」", "正文未展开" not in blk)
    check(f"{name}：有字幕的条目不带任何标注", blk.count("未取到字幕") == 1)

print(f"\n{ok} passed, {fail} failed")
sys.exit(1 if fail else 0)
