# -*- coding: utf-8 -*-
"""离线自测「视频跨期去重」—— generate_brief.published_urls + fetch_source3_text 的剔除逻辑。

背景（真实线上数据，不是假想）：新鲜度窗口 30h，出刊节奏 24h，必然重叠约 6 小时。
2026-09-30~10-16 的 17 期日报里，32 个唯一视频有 7 个连着两天各登了一次，
发布时间全部落在 13:55–17:20 UTC 的重叠区。这个文件守住修复不被改回去。
"""

import os, sys, json, glob, tempfile, shutil, subprocess

_HERE = os.path.dirname(os.path.abspath(__file__))
_ROOT = os.path.dirname(_HERE)
sys.path.insert(0, os.path.join(_ROOT, "scripts"))
os.chdir(_ROOT)

# published_urls / fetch_source3_text 读的是模块级的 DATA。指到临时目录，
# 绝不让测试看见（更不要说写到）仓库里真实的 data/digest_*.json。
_TMP = tempfile.mkdtemp(prefix="daily_ai_dedupe_")
os.environ["DAILY_AI_DATA_DIR"] = _TMP
os.environ.setdefault("YOUTUBE_CACHE_PATH", os.path.join(_TMP, "yt_cache.json"))

import generate_brief as G

ok = fail = 0
def check(name, cond, extra=""):
    global ok, fail
    if cond: ok += 1; print(f"  ✓ {name}")
    else:    fail += 1; print(f"  ✗ {name}  {extra}")

check("DATA 指向临时目录，不碰仓库 data/", G.DATA == _TMP, G.DATA)


def write_digest(date, item_urls=(), video_urls=()):
    d = {"date": date,
         "themes": [{"title": "T", "items": [{"title": "x", "url": u} for u in item_urls]}],
         "video_updates": [{"channel": "C", "title": "v", "url": u,
                            "published": date + "T12:00:00+00:00", "has_transcript": False}
                           for u in video_urls]}
    with open(os.path.join(_TMP, f"digest_{date}.json"), "w", encoding="utf-8") as f:
        json.dump(d, f, ensure_ascii=False)


# ── 1. published_urls：取哪几期、取哪些字段 ────────────────────
write_digest("2026-10-10", item_urls=["https://ex.com/a"], video_urls=["https://yt/1"])
write_digest("2026-10-11", video_urls=["https://yt/2"])
write_digest("2026-10-12", item_urls=["https://ex.com/b"])
write_digest("2026-10-13", video_urls=["https://yt/4"])
write_digest("2026-10-14", video_urls=["https://yt/5"])   # 「今天」这一期

u = G.published_urls("2026-10-14", days=3)
check("清单链接进集合", "https://yt/4" in u)
check("正文链接也进集合（昨天写进专题的视频今天不该再上清单）", "https://ex.com/b" in u)
check("超出 days 窗口的不进（只看最近 3 期）", "https://yt/1" not in u and "https://ex.com/a" not in u)
check("恰好在窗口边缘的进了", "https://yt/2" in u)
check("当天自己这一期不算已报道（重跑/重新发布不能自杀）", "https://yt/5" not in u)

check("days=0 关闭去重", G.published_urls("2026-10-14", days=0) == set())
# 默认回看几期是有来由的，不是随手填的 3：某天断更时，前天那期仍要挡得住重复。
# 这里断言的是那个能力，而不是常量本身——比常量相等更难糊弄过去。
check("默认窗口够宽：昨天断更时，前天登过的仍被挡住",
      "https://yt/2" in G.published_urls("2026-10-13"),
      f"VIDEO_DEDUPE_DAYS={G.VIDEO_DEDUPE_DAYS} 太小，断更一天就会重复出刊")

# 坏文件不能让整期断更
with open(os.path.join(_TMP, "digest_2026-10-09.json"), "w", encoding="utf-8") as f:
    f.write("{ 这不是 JSON")
try:
    G.published_urls("2026-10-14", days=9)
    check("坏掉的旧 digest 被跳过而不是抛异常", True)
except Exception as e:
    check("坏掉的旧 digest 被跳过而不是抛异常", False, repr(e))

# 文件名不规范的不参与（别把 digest_draft.json 之类当成一期）
with open(os.path.join(_TMP, "digest_latest.json"), "w", encoding="utf-8") as f:
    json.dump({"video_updates": [{"url": "https://yt/bogus"}]}, f)
check("非 YYYY-MM-DD 的 digest 文件被忽略", "https://yt/bogus" not in G.published_urls("2026-10-14", days=99))

# 草稿没对外发布（可能永远不发布，真实数据里 10-11 就是），里面的视频读者没看过，不能算「已报道」。
# 草稿也不能占「回看 days 期」的名额，否则一个草稿就把更早一期已发布的挤出窗口。
def write_status(date, status, video_urls):
    write_digest(date, video_urls=video_urls)
    fp = os.path.join(_TMP, f"digest_{date}.json")
    d = json.load(open(fp, encoding="utf-8")); d["status"] = status
    json.dump(d, open(fp, "w", encoding="utf-8"), ensure_ascii=False)

write_status("2026-09-20", "published", ["https://yt/pub-a"])
write_status("2026-09-21", "draft", ["https://yt/draft-b"])
write_status("2026-09-22", "published", ["https://yt/pub-c"])
write_status("2026-09-23", "draft", ["https://yt/draft-d"])
u2 = G.published_urls("2026-09-24", days=2)
check("草稿里的链接不算已报道（没发布 = 读者没看过）", "https://yt/draft-b" not in u2 and "https://yt/draft-d" not in u2)
check("明确标了 published 的算已报道", "https://yt/pub-c" in u2)
check("草稿不占回看名额：中间隔着草稿，仍取到前 2 期已发布的",
      "https://yt/pub-a" in u2 and "https://yt/pub-c" in u2, sorted(u2))
check("没有 status 字段的旧期次按已发布处理（向后兼容）",
      "https://yt/4" in G.published_urls("2026-10-14", days=3))


# ── 2. fetch_source3_text：剔除已登过的视频 ─────────────────────
# 不联网：打桩 subprocess.run，让它返回一份固定的 fetch_youtube 输出。
FAKE = {"channels": [
    {"name": "OpenAI", "resolved_title": "OpenAI", "videos": [
        {"title": "旧闻", "url": "https://yt/old", "published": "2026-10-13T16:00:00+00:00",
         "description": "昨天就登过了", "transcript_status": "blocked"},
        {"title": "新片", "url": "https://yt/new", "published": "2026-10-14T16:00:00+00:00",
         "description": "今天刚发", "transcript_status": "blocked"}]},
    {"name": "a16z", "resolved_title": "a16z", "videos": [
        {"title": "也是旧闻", "url": "https://yt/old2", "published": "2026-10-13T14:00:00+00:00",
         "description": "整个频道今天都没新东西", "transcript_status": "none"}]}],
    "errors": []}

class _Done:
    def __init__(self, payload): self.stdout = json.dumps(payload); self.returncode = 0

_real_run = subprocess.run
def _stub(payload):
    G.subprocess.run = lambda *a, **k: _Done(payload)

_stub(FAKE)
try:
    text, updates = G.fetch_source3_text(None, {"https://yt/old", "https://yt/old2"})
    urls = [v["url"] for v in updates]
    check("已登过的视频不进清单", urls == ["https://yt/new"], urls)
    check("已登过的视频不进 prompt", "https://yt/old" not in text and "https://yt/old2" not in text)
    check("新视频照常进 prompt", "https://yt/new" in text)
    # 这是最容易写错的一处：整个频道都被滤光时，不能留下一个空的频道标题
    check("整频道被滤光后不留空壳标题", "a16z" not in text, text)
    check("没被滤光的频道标题还在", "## YOUTUBE 频道: OpenAI" in text)

    # 不传 seen_urls 时行为不变（老调用方 / 关掉去重）
    text2, updates2 = G.fetch_source3_text(None)
    check("不传 seen_urls 时一条不丢（向后兼容）", len(updates2) == 3, len(updates2))
    check("不传 seen_urls 时空壳标题也不会出现", text2.count("## YOUTUBE 频道:") == 2)

    # 全部都登过 → 文本为空、清单为空，但不能炸
    text3, updates3 = G.fetch_source3_text(None, {"https://yt/old", "https://yt/old2", "https://yt/new"})
    check("全部已登过时清单为空且不抛错", updates3 == [], updates3)
    check("全部已登过时不留任何频道标题", "## YOUTUBE 频道:" not in text3, text3)

    # errors 仍要透传给模型（「今天这频道没更新」不是「这频道不存在」）
    _stub({"channels": [], "errors": ["OpenAI: 近 30h 内无更新（已跳过）"]})
    text4, updates4 = G.fetch_source3_text(None, {"https://yt/x"})
    check("无频道更新时 errors 仍进 prompt", "无更新" in text4, text4)
finally:
    G.subprocess.run = _real_run
    shutil.rmtree(_TMP, ignore_errors=True)

print(f"\n{__name__}: {ok} passed, {fail} failed")
if fail: sys.exit(1)
