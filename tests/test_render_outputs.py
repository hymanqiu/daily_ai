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
OLD.pop("my_take", None)       # 基线不含「我的判断」（作者可能事后用填表入口补过）

# ── 1. 向后兼容：旧 digest（没有 video_updates）────────────────
print("1. 旧 digest 向后兼容")
check("build_site: 空串不留空壳", BS.render_video_updates(OLD, "zh") == "")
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
blk = BS.render_video_updates(NEW, "zh")
# 网页版双语化后去掉了量词「条」（英文页不通），邮件/微信仍是中文单语、保留「条」
check("统计只算有链接的（3 条里 2 条）", "📺 今日频道更新 · 2" in blk, blk[:80])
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
print("2.5 双语：视频标题不翻译，只本地化标题栏与标注")
zh = BS.render_video_updates(NEW, "zh")
en = BS.render_video_updates(NEW, "en")
check("中文页用中文标题栏", "📺 今日频道更新" in zh)
check("英文页用英文标题栏", "📺 Channel updates today" in en, en[:90])
check("中文页的无字幕标注是中文", "仅据标题/简介" in zh)
check("英文页的无字幕标注是英文", "no transcript" in en and "仅据标题/简介" not in en)
check("视频标题两版一致（是 YouTube 原始标题，不该翻译）",
      "Claude & agents" in zh and "Claude & agents" in en or
      ("&lt;script&gt;" in zh and "&lt;script&gt;" in en))
check("英文页同样只算有链接的 2 条", "· 2" in en, en[:90])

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
