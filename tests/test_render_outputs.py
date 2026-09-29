# -*- coding: utf-8 -*-
"""验证 video_updates 的网页/邮件渲染，以及对旧 digest 的向后兼容。"""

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
import sys, io, json, types

sys.modules.setdefault("resend", types.ModuleType("resend"))   # 本机没装 resend，桩掉

import build_site as BS
import send_email as SE

ok = fail = 0
def check(name, cond, extra=""):
    global ok, fail
    if cond: ok += 1; print(f"  ✓ {name}")
    else:    fail += 1; print(f"  ✗ {name}  {extra}")

OLD = json.load(io.open(_ROOT + "/data/digest_2026-09-29.json", encoding="utf-8"))

# ── 1. 向后兼容：旧 digest（没有 video_updates）────────────────
print("1. 旧 digest 向后兼容")
check("build_site: 空串不留空壳", BS.render_video_updates(OLD) == "")
html_old = BS.render_page(OLD, OLD["date"])
check("build_site: 整页照常渲染", "<html" in html_old and len(html_old) > 5000, len(html_old))
mail_old = SE.render_email(OLD, "https://ai.example.com")
check("send_email: 整封照常渲染", "<html" in mail_old and "今日频道更新" not in mail_old)

# ── 2. 带 video_updates ───────────────────────────────────────
print("2. 带 video_updates")
NEW = json.loads(json.dumps(OLD))
NEW["video_updates"] = [
    {"channel": "Anthropic", "title": "Claude & agents <script>alert(1)</script>",
     "url": "https://www.youtube.com/watch?v=AAAAAAAAAAA",
     "published": "2026-09-29T08:00:00+00:00", "has_transcript": True},
    {"channel": "AI Explained", "title": "无字幕的一期",
     "url": "https://www.youtube.com/watch?v=BBBBBBBBBBB",
     "published": "2026-09-29T09:00:00+00:00", "has_transcript": False},
    {"channel": "坏数据", "title": "没有链接", "url": "", "has_transcript": True},
]
blk = BS.render_video_updates(NEW)
check("统计只算有链接的（3 条里 2 条）", "📺 今日频道更新 · 2 条" in blk, blk[:80])
check("无链接条目被丢弃", "没有链接" not in blk)
check("频道名徽标在", 'class="ch">Anthropic<' in blk)
check("链接可点", 'href="https://www.youtube.com/watch?v=AAAAAAAAAAA"' in blk)
check("XSS 被转义", "<script>" not in blk and "&lt;script&gt;" in blk, blk[blk.find("Claude"):][:90])
check("无字幕的标了出来", "未取到字幕" in blk)
check("有字幕的没乱标", blk.count("未取到字幕") == 1)

html_new = BS.render_page(NEW, NEW["date"])
check("区块进了整页", "📺 今日频道更新" in html_new)
check("CSS 类已定义", ".vids{" in html_new)

mail_new = SE.render_email(NEW, "https://ai.example.com")
check("邮件里也有", "📺 今日频道更新 · 2 条" in mail_new)
check("邮件里 XSS 也被转义", "<script>alert" not in mail_new)

# ── 3. YouTube 来源徽标 ───────────────────────────────────────
print("3. 来源徽标")
check("src_class('YouTube')", BS.src_class("YouTube") == "youtube")
check("src_class 大小写无关", BS.src_class("youtube") == "youtube")
check("旧标签没被影响", BS.src_class("AINews") == "ainews" and BS.src_class("X") == "x")
check("CSS 有 .src.youtube", ".item .src.youtube{" in html_new)

YT = json.loads(json.dumps(OLD))
YT["themes"][0]["items"][0]["source"] = "YouTube"
check("条目渲染出红色 youtube 徽标", 'class="src youtube"' in BS.render_page(YT, YT["date"]))

print(f"\n{ok} passed, {fail} failed")
sys.exit(1 if fail else 0)
