# -*- coding: utf-8 -*-
"""链接协议白名单：digest 里的 url 进 href 之前只放行 http(s)。

digest 是第三方素材经 LLM 改写的产物，esc() 只做 HTML 转义，拦不住 `javascript:` / `data:` 这类
「转义后照样能点」的链接。这是纵深防御——目前没有已知的真实利用。

核心不变量：
  1. safe_url 只认「去首尾空白后以 http:// 或 https:// 开头」，其余一律返回空串；
  2. 非 http(s) 的 url 在网页 / 邮件里的表现和 url 为空完全一致（条目照常显示、没有链接；视频更新整条不展示）；
  3. 正常的 https 链接渲染结果不变；
  4. build_site / send_email 里从 digest 取 url 的地方全部经过 safe_url（新增渲染点漏掉会红）。
全部离线，不联网、不需要密钥，不写任何文件。
"""

# ── 路径自举 ──
import os, sys, tempfile
_HERE = os.path.dirname(os.path.abspath(__file__))
_ROOT = os.path.dirname(_HERE)
sys.path.insert(0, os.path.join(_ROOT, "scripts"))
os.chdir(_ROOT)
_TMP = os.path.join(tempfile.gettempdir(), "daily_ai_tests")
os.makedirs(_TMP, exist_ok=True)
os.environ["YOUTUBE_CACHE_PATH"] = os.path.join(_TMP, "yt_cache_test.json")
os.environ["SITE_DIR"] = os.path.join(_TMP, "site_safe_url_test")
import io, re, json, copy, types

sys.modules.setdefault("resend", types.ModuleType("resend"))       # 本机没装 resend，桩掉

from safe_url import safe_url
import build_site as BS
import send_email as SE
import send_buttondown as BD
import build_wechat as BW

ok = fail = 0
def check(name, cond, extra=""):
    global ok, fail
    if cond: ok += 1; print(f"  ✓ {name}")
    else:    fail += 1; print(f"  ✗ {name}  {extra}")

JS = "javascript:alert(document.domain)"
DATA = "data:text/html;base64,PHNjcmlwdD5hbGVydCgxKTwvc2NyaXB0Pg=="

# ── 1. safe_url 本身 ────────────────────────────────────────────
print("1. safe_url：只放行 http(s)")
for good in ("https://example.com/a?b=1&c=2#frag", "http://example.com", "https://x.com/karpathy/status/123",
             "https://www.youtube.com/watch?v=AAAAAAAAAAA", "https://例子.测试/路径"):
    check(f"{good[:44]:<46} → 原样放行", safe_url(good) == good, safe_url(good))
check("协议名大小写不敏感：HTTPS://Example.com 原样放行", safe_url("HTTPS://Example.com/A") == "HTTPS://Example.com/A")
check("首尾空白去掉后放行", safe_url("  https://example.com/a \n") == "https://example.com/a")

for bad in (JS, DATA, "vbscript:msgbox(1)", "file:///etc/passwd", "mailto:a@b.c", "ftp://example.com/x",
            "JaVaScRiPt:alert(1)", "JAVASCRIPT:alert(1)", "DATA:text/html,<script>alert(1)</script>",
            " javascript:alert(1)", "\tjavascript:alert(1)", "\n\r javascript:alert(1)", "\x01javascript:alert(1)",
            "java\tscript:alert(1)", "java\nscript:alert(1)", "  DaTa:text/html,x",
            "javascript://https://example.com/%0aalert(1)", "javascript:alert(1)//https://example.com",
            "//evil.example/x", "/relative/path", "example.com", "https:example.com", "http:/example.com",
            "\x01https://example.com", ""):
    check(f"{bad[:44]!r:<48} → 拦截", safe_url(bad) == "", safe_url(bad))
for weird in (None, 0, 1, True, 3.14, ["https://example.com"], {"url": "https://example.com"}, b"https://example.com"):
    check(f"非字符串 {weird!r:.40} → 空串且不抛错", safe_url(weird) == "")

# ── 2. 网页：条目的「阅读原文」 ─────────────────────────────────
print("2. build_site.render_item：非 http(s) = 没有链接")
ITEM = {"title": "标题", "summary": "正文", "source": "X", "tag": "模型", "url": "https://example.com/a?b=1&c=2"}
def item(url):
    it = dict(ITEM); it["url"] = url
    return it
EMPTY = BS.render_item(item(""), "zh")
normal = BS.render_item(ITEM, "zh")
check("正常 https：链接在，且只做了 HTML 转义", 'class="more" href="https://example.com/a?b=1&amp;c=2"' in normal, normal)
check("空 url：没有「阅读原文」（基线）", 'class="more"' not in EMPTY and "<a " not in EMPTY)
for label, bad in (("javascript:", JS), ("data:", DATA), ("大小写混写", "JaVaScRiPt:alert(1)"), ("前导空白", " \tjavascript:alert(1)"),
                   ("None", None), ("非字符串", 123)):
    for lang in BS.LANGS:
        out = BS.render_item(item(bad), lang)
        check(f"{label}（{lang}）→ 和空 url 的渲染完全一致", out == BS.render_item(item(""), lang), out)
check("条目本身照常显示（只是没链接）", "标题" in EMPTY and "正文" in EMPTY)
check("首尾空白的 https：去空白后可点", 'href="https://example.com/x"' in BS.render_item(item(" https://example.com/x\n"), "zh"))

# ── 3. 网页：今日频道更新 ───────────────────────────────────────
print("3. build_site.render_video_updates：非 http(s) 的整条不展示")
def vid(title, url):
    return {"channel": "频道", "title": title, "url": url, "has_transcript": True}
GOOD_V = vid("正常视频", "https://www.youtube.com/watch?v=AAAAAAAAAAA")
BAD_VS = [vid("坏一", JS), vid("坏二", DATA), vid("坏三", "JaVaScRiPt:alert(1)"), vid("坏四", "  javascript:alert(1)"), vid("坏五", None)]
only_good = BS.render_video_updates({"video_updates": [GOOD_V]}, "zh")
mixed = BS.render_video_updates({"video_updates": BAD_VS[:2] + [GOOD_V] + BAD_VS[2:]}, "zh")
check("正常视频：链接可点", 'href="https://www.youtube.com/watch?v=AAAAAAAAAAA"' in only_good, only_good)
check("混入 5 条坏链接 → 和只有正常那条时完全一致（计数也只算 1）", mixed == only_good, mixed)
check("全是坏链接 → 空串，不留空壳", BS.render_video_updates({"video_updates": BAD_VS}, "zh") == "")
check("英文页同样", BS.render_video_updates({"video_updates": BAD_VS + [GOOD_V]}, "en") == BS.render_video_updates({"video_updates": [GOOD_V]}, "en"))

# ── 4. 整页 / 邮件：端到端 ──────────────────────────────────────
print("4. 整页与邮件：恶意 url 不出现在任何 href 里；真实期次渲染不变")
BASE = json.load(io.open(os.path.join(_ROOT, "data", "digest_2026-10-02.json"), encoding="utf-8"))
real_urls = [it.get("url") for t in BASE["themes"] for it in t.get("items", [])] + [v.get("url") for v in BASE.get("video_updates") or []]
check(f"真实期次的 {len(real_urls)} 个链接全部原样放行", len(real_urls) > 5 and all(safe_url(u) == u for u in real_urls),
      [u for u in real_urls if safe_url(u) != u])
EVIL = copy.deepcopy(BASE)
first = EVIL["themes"][0]["items"][0]
kept_url, first["url"] = EVIL["themes"][0]["items"][1]["url"], JS
EVIL["themes"][-1]["items"][-1]["url"] = DATA
EVIL["video_updates"] = [vid("恶意视频甲", JS), vid("恶意视频乙", DATA), GOOD_V]
def hrefs(html_text):
    return re.findall(r'href="([^"]*)"', html_text)
for lang in BS.LANGS:
    page = BS.render_page(EVIL, EVIL["date"], lang, "https://ai.example.com")
    check(f"整页（{lang}）：没有 javascript: / data: 的 href", not [h for h in hrefs(page) if re.match(r"(?i)\s*(javascript|data|vbscript):", h)],
          [h for h in hrefs(page) if not h.startswith(("http", ".", "#"))][:3])
    check(f"整页（{lang}）：恶意 url 原文根本不出现", "alert(document.domain)" not in page and "PHNjcmlwdD5hbGVydCgxKTwvc2NyaXB0Pg" not in page)
    check(f"整页（{lang}）：被摘掉链接的条目正文还在", BS.esc(BS.pick(first, "title", lang)) in page)
    check(f"整页（{lang}）：其余条目的链接照旧", f'href="{BS.esc(kept_url)}"' in page)
    check(f"整页（{lang}）：恶意视频不展示、正常视频在", "恶意视频" not in page and "正常视频" in page)
mail = SE.render_email(EVIL, "https://ai.example.com")
check("邮件：没有 javascript: / data: 的 href", not [h for h in hrefs(mail) if re.match(r"(?i)\s*(javascript|data|vbscript):", h)])
check("邮件：恶意视频不展示、正常视频可点", "恶意视频" not in mail and 'href="https://www.youtube.com/watch?v=AAAAAAAAAAA"' in mail)
only_bad = copy.deepcopy(BASE); only_bad["video_updates"] = BAD_VS
none = copy.deepcopy(BASE); none["video_updates"] = []
check("邮件：视频全是坏链接 → 和没有视频更新时完全一致", SE.render_email(only_bad, "https://ai.example.com") == SE.render_email(none, "https://ai.example.com"))
body = BD.email_body(EVIL, "https://ai.example.com")
check("Buttondown 正文沿用同一份渲染（同样拦住）", "alert(document.domain)" not in body and "恶意视频" not in body and "正常视频" in body)

# ── 4b. 微信图文 ─────────────────────────────────────────────────
print("4b. build_wechat：和网页 / 邮件一致")
wx_item = lambda url: BW.render_item(item(url))
wx_empty = wx_item("")
check("正常 https：灰色文字里带链接", "🔗 https://example.com/a?b=1&amp;c=2" in wx_item(ITEM["url"]), wx_item(ITEM["url"]))
check("空 url：没有 🔗 行（基线）", "🔗" not in wx_empty)
for label, bad in (("javascript:", JS), ("data:", DATA), ("大小写混写", "JaVaScRiPt:alert(1)"), ("前导空白", " \tjavascript:alert(1)"), ("None", None)):
    check(f"{label} → 和空 url 的渲染完全一致", wx_item(bad) == wx_empty, wx_item(bad))
check("条目本身照常显示（只是没链接）", "标题" in wx_empty and "正文" in wx_empty)
wx_good = BW.render_video_updates([GOOD_V])
check("视频：正常的在、计数 1", "正常视频" in wx_good and "· 1 条" in wx_good, wx_good)
check("视频：混入 5 条坏链接 → 和只有正常那条时完全一致", BW.render_video_updates(BAD_VS[:2] + [GOOD_V] + BAD_VS[2:]) == wx_good)
check("视频：全是坏链接 → 空串，不留空壳", BW.render_video_updates(BAD_VS) == "")

# ── 5. 哨兵：取 url 的地方都过 safe_url ─────────────────────────
print("5. 哨兵：渲染脚本里从 digest 取 url 必须经过 safe_url")
for name in ("build_site.py", "send_email.py", "build_wechat.py"):
    src = io.open(os.path.join(_ROOT, "scripts", name), encoding="utf-8").read()
    gets = len(re.findall(r'\.get\("url"|\["url"\]', src))
    wrapped = len(re.findall(r'safe_url\(\w+\.get\("url"\)\)', src))
    check(f"{name}：{gets} 处取 url，全部包在 safe_url(...) 里", gets > 0 and wrapped == gets, (gets, wrapped))
    check(f"{name}：import 了 safe_url", "from safe_url import safe_url" in src)
readme = io.open(os.path.join(_ROOT, "README.md"), encoding="utf-8").read()
check("README 文件表列出 scripts/safe_url.py", "`scripts/safe_url.py`" in readme)

print(f"\n{ok} passed, {fail} failed")
sys.exit(1 if fail else 0)
