# -*- coding: utf-8 -*-
"""离线自测 fetch_youtube.py 的纯解析函数（不联网）。"""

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
import sys, os, json, datetime

import fetch_youtube as Y

ok = fail = 0
def check(name, cond, extra=""):
    global ok, fail
    if cond: ok += 1; print(f"  ✓ {name}")
    else:    fail += 1; print(f"  ✗ {name}  {extra}")

# ── 1. 频道 Atom feed ──────────────────────────────────────
now = datetime.datetime.now(datetime.timezone.utc)
recent = (now - datetime.timedelta(hours=3)).strftime("%Y-%m-%dT%H:%M:%S+00:00")
old    = (now - datetime.timedelta(days=9)).strftime("%Y-%m-%dT%H:%M:%S+00:00")
FEED = f"""<?xml version="1.0" encoding="UTF-8"?>
<feed xmlns:yt="http://www.youtube.com/xml/schemas/2015"
      xmlns:media="http://search.yahoo.com/mrss/" xmlns="http://www.w3.org/2005/Atom">
 <yt:channelId>UCrDwWp7EBBv4NwvScIpBDOA</yt:channelId>
 <title>Anthropic</title>
 <link rel="alternate" href="https://www.youtube.com/channel/UCrDwWp7EBBv4NwvScIpBDOA"/>
 <entry>
  <id>yt:video:AAAAAAAAAAA</id>
  <yt:videoId>AAAAAAAAAAA</yt:videoId>
  <title>Claude &amp; the future of agents</title>
  <link rel="alternate" href="https://www.youtube.com/watch?v=AAAAAAAAAAA"/>
  <published>{recent}</published>
  <media:group>
    <media:title>Claude &amp; the future of agents</media:title>
    <media:description>Chapters:
0:00 Intro &lt;b&gt;bold&lt;/b&gt;
2:15 Tool use &amp; MCP</media:description>
  </media:group>
 </entry>
 <entry>
  <id>yt:video:BBBBBBBBBBB</id>
  <yt:videoId>BBBBBBBBBBB</yt:videoId>
  <title>An old video</title>
  <link rel="alternate" href="https://www.youtube.com/watch?v=BBBBBBBBBBB"/>
  <published>{old}</published>
  <media:group><media:description>stale</media:description></media:group>
 </entry>
</feed>"""

print("1. parse_channel_feed")
title, vids, _ = Y.parse_channel_feed(FEED, max_items=10, cutoff=None)
check("频道名", title == "Anthropic", repr(title))
check("无 cutoff 取到 2 个", len(vids) == 2, len(vids))
check("videoId", vids[0]["video_id"] == "AAAAAAAAAAA", vids[0]["video_id"])
check("标题反转义 &amp;", vids[0]["title"] == "Claude & the future of agents", repr(vids[0]["title"]))
check("链接", vids[0]["url"] == "https://www.youtube.com/watch?v=AAAAAAAAAAA", vids[0]["url"])
check("简介取 media:description 且清了转义标签",
      "0:00 Intro bold" in vids[0]["description"] and "2:15 Tool use & MCP" in vids[0]["description"],
      repr(vids[0]["description"]))

cutoff = now - datetime.timedelta(hours=30)
_, vids2, _ = Y.parse_channel_feed(FEED, max_items=10, cutoff=cutoff)
check("cutoff=30h 只剩新视频", len(vids2) == 1 and vids2[0]["video_id"] == "AAAAAAAAAAA", len(vids2))

_, vids3, _ = Y.parse_channel_feed(FEED, max_items=1, cutoff=None)
check("max_items 生效", len(vids3) == 1, len(vids3))

NOTIME = FEED.replace(f"<published>{old}</published>", "")
_, vids4, _ = Y.parse_channel_feed(NOTIME, max_items=10, cutoff=cutoff)
check("解析不出时间的条目保留（宁可多收）", len(vids4) == 2, len(vids4))

NOLINK = """<feed><entry><yt:videoId></yt:videoId><title>no link</title></entry></feed>"""
_, vids5, _ = Y.parse_channel_feed(NOLINK, max_items=10)
check("无链接条目丢弃（铁律B）", len(vids5) == 0, len(vids5))

# ── 2. captionTracks 括号配平 + 选轨 ────────────────────────
print("1.5 Shorts 过滤")
# 真实数据：6 个订阅频道近 15 条共 90 个条目里 20 条是 Shorts，Dwarkesh Patel 独占 13 条
# 且简介全空。feed 里 Shorts 的 link 是 /shorts/<id>，常规视频是 /watch?v=<id>。
def _feed(*paths):
    entries = "".join(
        f'<entry><yt:videoId>V{i}</yt:videoId><title>video {i}</title>'
        f'<link rel="alternate" href="{p}"/><published>{recent}</published>'
        f'<media:group><media:description>d{i}</media:description></media:group></entry>'
        for i, p in enumerate(paths))
    return ('<feed xmlns:yt="u" xmlns:media="m"><title>CH</title>' + entries + "</feed>")

S, W = "https://www.youtube.com/shorts/A", "https://www.youtube.com/watch?v=B"
_, v, n = Y.parse_channel_feed(_feed(S, W, S, W), 10)
check("默认丢弃 Shorts", len(v) == 2 and all("/watch" in x["url"] for x in v), [x["url"] for x in v])
check("丢弃数量被记录下来（否则无从排查）", n == 2, n)

Y.INCLUDE_SHORTS = True
_, v2, n2 = Y.parse_channel_feed(_feed(S, W, S, W), 10)
Y.INCLUDE_SHORTS = False
check("INCLUDE_SHORTS 打开时全收", len(v2) == 4 and n2 == 0, (len(v2), n2))

# 最关键的一条：过滤必须发生在 max_items 计数之前
_, v3, n3 = Y.parse_channel_feed(_feed(S, S, S, W, W), 2)
check("前面全是 Shorts 时，取 2 条仍能拿到 2 条正片（过滤在计数之前）",
      len(v3) == 2 and all("/watch" in x["url"] for x in v3), [x["url"] for x in v3])
check("  且记录了跳过的 3 条", n3 == 3, n3)

_, v4, n4 = Y.parse_channel_feed(_feed(S, S), 10)
check("整个频道只有 Shorts → 返回空列表但报出跳过数", v4 == [] and n4 == 2, (v4, n4))

print("2. _slice_json_array / _caption_tracks / _pick_track")
TRACKS = ('{"playerCaptionsTracklistRenderer":{"captionTracks":['
  '{"baseUrl":"https://www.youtube.com/api/timedtext?v=A\\u0026lang=en\\u0026kind=asr",'
   '"name":{"runs":[{"text":"English [auto] (nested ] brace)"}]},"languageCode":"en","kind":"asr"},'
  '{"baseUrl":"https://www.youtube.com/api/timedtext?v=A\\u0026lang=en","name":{"simpleText":"English"},'
   '"languageCode":"en"},'
  '{"baseUrl":"https://www.youtube.com/api/timedtext?v=A\\u0026lang=zh-Hans","name":{"simpleText":"\\u4e2d\\u6587"},'
   '"languageCode":"zh-Hans"}'
  ']},"more":true}')
tracks = Y._caption_tracks(TRACKS)
check("截出 3 条轨（字符串里的 ] 没把数组截断）", len(tracks) == 3, len(tracks))
pick = Y._pick_track(tracks)
check("语言优先级：选中文", pick and pick["languageCode"] == "zh-Hans", pick and pick.get("languageCode"))

en_only = [t for t in tracks if t["languageCode"] == "en"]
check("同语言下人工字幕优先于 asr", Y._pick_track(en_only).get("kind") != "asr",
      Y._pick_track(en_only).get("kind"))
# 语义已细分：None = 解析失败（该修解析器），[] = 确实没有字幕轨（频道不配字幕）
check("没有 captionTracks 字样 → None", Y._caption_tracks('{"foo":1}') is None)
check("captionTracks 非法 JSON → None（不抛异常）", Y._caption_tracks('"captionTracks": [{bad') is None)
check("captionTracks 是空数组 → [] （真没字幕，不是解析失败）",
      Y._caption_tracks('{"captionTracks":[]}') == [])

# ── 3. 字幕正文解析 ────────────────────────────────────────
print("3. _transcript_from_json3 / _transcript_from_xml")
J3 = json.dumps({"events": [
    {"segs": [{"utf8": "Hello"}, {"utf8": " world"}]},
    {"segs": [{"utf8": "\n"}]},
    {"segs": [{"utf8": "second   line"}]},
    {"aAppend": 1},
]})
t = Y._transcript_from_json3(J3)
check("json3 拼接 + 收紧空白", t == "Hello world second line", repr(t))
check("json3 非法输入返回空", Y._transcript_from_json3("not json") == "")

XML = ('<transcript><text start="0" dur="1">Hello &amp;amp; welcome</text>'
       '<text start="1" dur="1">line&#39;s two</text></transcript>')
tx = Y._transcript_from_xml(XML)
check("xml 双重反转义", "Hello & welcome" in tx and "line's two" in tx, repr(tx))

# ── 4. handle → URL 归一 ──────────────────────────────────
print("3.5 频道页 → channel_id：必须取「这个页面自己的」而不是关联频道的")
# 真实踩过的坑：@DwarkeshPatel 的页面里，关联频道 "Dwarkesh Clips" 的 id 出现在
# 自己的 id 之前。旧实现取第一个 "channelId" 就解析成了 Clips 频道，而且毫无报错
# ——日报会天天抓错频道。修法是优先认 canonical / itemprop / og:url /
# channelMetadataRenderer 这几个「描述页面自身」的来源。
OWN, LINKED = "UC" + "a"*22, "UC" + "b"*22
PAGE = (
    '{"gridChannelRenderer":{"channelId":"' + LINKED + '","title":"Linked Channel"}}'
    '<link rel="canonical" href="https://www.youtube.com/channel/' + OWN + '">'
    '<meta itemprop="identifier" content="' + OWN + '">'
    '{"channelMetadataRenderer":{"title":"Real","externalId":"' + OWN + '"}}')
import types
_saved = Y.fetch
Y.fetch = lambda url, **kw: PAGE
try:
    cid, err = Y.resolve_channel_id({"name": "x", "handle": "@x"}, {}, refresh=True)
finally:
    Y.fetch = _saved
check("关联频道的 id 排在前面时，仍取页面自己的", cid == OWN, f"{cid} (期望 {OWN})")
check("没报错（说明不是靠失败兜住的）", err is None, err)

# 兜底路径：权威来源都不在时才退回「第一个 channelId」
Y.fetch = lambda url, **kw: '{"channelId":"' + LINKED + '"}'
try:
    cid2, _ = Y.resolve_channel_id({"name": "y", "handle": "@y"}, {}, refresh=True)
finally:
    Y.fetch = _saved
check("权威来源缺失时回退到旧启发式（有胜于无）", cid2 == LINKED, cid2)

print("4. _channel_page_url")
check("@handle", Y._channel_page_url({"handle": "@AnthropicAI"}) == "https://www.youtube.com/@AnthropicAI")
check("裸名加 @", Y._channel_page_url({"handle": "AnthropicAI"}) == "https://www.youtube.com/@AnthropicAI")
check("整条 URL 原样", Y._channel_page_url({"url": "https://www.youtube.com/channel/UC123"}) == "https://www.youtube.com/channel/UC123")
check("都没配返回 None", Y._channel_page_url({"name": "x"}) is None)

print(f"\n{ok} passed, {fail} failed")
sys.exit(1 if fail else 0)
