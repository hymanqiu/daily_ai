# -*- coding: utf-8 -*-
"""品牌名（NeuronX · 一手 AI 日报）与站内订阅页。

核心不变量：
  1. 品牌名只有一个真源（scripts/brand.py）；对外渲染里不再出现旧名字；
  2. 订阅页的表单地址只接受 https，字段名、X 链接都校验，环境变量里的东西一律转义后才进 HTML；
  3. 没配邮件服务时如实写「即将开放」，不摆一个提交不了的表单。
全部离线。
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
SITE = os.path.join(_TMP, "site_brand_test")
os.environ["SITE_DIR"] = SITE
import io, re, json, copy, glob, shutil, types, subprocess


def reset_site():
    """清空站点目录和它旁边的归档清单（清单不在 site/ 里，只删 site/ 不算「全新」）。"""
    shutil.rmtree(SITE, ignore_errors=True)
    if os.path.exists(SITE + ".manifest.json"): os.remove(SITE + ".manifest.json")
import xml.dom.minidom as minidom

sys.modules.setdefault("resend", types.ModuleType("resend"))

import brand as B
import build_site as BS
import build_wechat as BW
import send_email as SE
import notify_review as NR

ok = fail = 0
def check(name, cond, extra=""):
    global ok, fail
    if cond: ok += 1; print(f"  ✓ {name}")
    else:    fail += 1; print(f"  ✗ {name}  {extra}")

ENV_KEYS = ("SUBSCRIBE_FORM_ACTION", "SUBSCRIBE_FORM_FIELD", "SUBSCRIBE_URL", "X_URL")
def env(**kw):
    for k in ENV_KEYS: os.environ.pop(k, None)
    os.environ.update(kw)

BASE = json.load(io.open(os.path.join(_ROOT, "data", "digest_2026-10-02.json"), encoding="utf-8"))
for k in ("my_take", "status", "published_at"): BASE.pop(k, None)
ENTRIES = [{"date": f"2026-10-0{i}", "edition": "", "title": f"第 {i} 期 <b>&", "summary": "s", "path": f"digests/digest_2026-10-0{i}.html",
            "path_en": f"digests/digest_2026-10-0{i}.en.html", "title_en": f"Issue {i}"} for i in (4, 3, 2, 1)]

# ── 1. 品牌名唯一真源 ───────────────────────────────────────────
print("1. 品牌名")
check("主品牌 = NeuronX，栏目 = 一手 AI 日报", (B.BRAND_ZH, B.PRODUCT_ZH, B.FULL_ZH) == ("NeuronX", "一手 AI 日报", "NeuronX · 一手 AI 日报"))
check("2026-10-26 起没有口号（「一手信息，打破焦虑」整个去掉）", not hasattr(B, "TAGLINE_ZH") and not hasattr(B, "TAGLINE_EN"))
check("品牌图上印的域名", B.DOMAIN == "neuronxlab.com")
env()
pg = BS.render_page(BASE, "2026-10-02", "zh", site_base="https://ai.example.com", has_other=True)
idx = BS.render_index(ENTRIES, "zh", other_exists=True, site_base="https://ai.example.com")
mail = SE.render_email(BASE, "https://ai.example.com")
wx = BW.build_wechat_html(BASE, "2026年10月2日", "src", "https://ai.example.com/x.html", "")
subj, body = NR.render(dict(BASE, status="draft"), "https://ai.example.com")
OLD = ("AI内参日报", "AI 内参", "一手 AI · NeuronX", "Yishou")
for name, text in (("单日页", pg), ("归档首页", idx), ("读者邮件", mail), ("微信图文", wx), ("审核提醒", subj + body),
                   ("英文页", BS.render_page(BASE, "2026-10-02", "en", site_base="https://ai.example.com", has_other=True)),
                   ("英文首页", BS.render_index(ENTRIES, "en", other_exists=True, site_base="https://ai.example.com"))):
    check(f"{name}里不再出现旧名字", not [o for o in OLD if o in text], [o for o in OLD if o in text])
check("单日页与首页用新品牌，页眉不带口号", "NeuronX · 一手 AI 日报" in pg and "打破焦虑" not in pg and "NeuronX · 一手 AI 日报 · 历史归档" in idx)
check("读者邮件页眉用新品牌，不带口号", "NeuronX · 一手 AI 日报" in mail and "打破焦虑" not in mail)
check("微信封面卡片的报头由 brand 模块给出", BW.KICKER == "NeuronX · 一手 AI 日报")
check("审核提醒主题用新品牌", subj.startswith("[待审核] 一手 AI 日报 · 10月2日"))
check("邮件主题由 brand 模块拼出（不是写死的字符串）", 'f"{B.PRODUCT_ZH} · {int(m)}月{int(dd)}日' in io.open("scripts/send_email.py", encoding="utf-8").read())
cover = io.open("templates/cover_branded.html", encoding="utf-8").read()
check("封面模板报头：一手 AI 日报（大）+ NeuronX（小），无口号、无英文标语", '<div class="brand">一手 AI 日报</div>' in cover and '<div class="sub">NeuronX</div>' in cover and "打破焦虑" not in cover and "FIRST-HAND" not in cover and "AI内参日报" not in cover and "THINK" not in cover)
for f in ("icon_dark_512.png", "icon_light_512.png", "icon_180.png", "x_banner_1500x500.png", "og_default_1200x630.png", "wordmark_1200x360.png"):
    p = os.path.join("assets", "brand", f)
    check(f"品牌图 {f} 已生成且是 PNG", os.path.exists(p) and io.open(p, "rb").read(8) == b"\x89PNG\r\n\x1a\n")
import struct
w, h = struct.unpack(">II", io.open("assets/brand/icon_180.png", "rb").read()[16:24])
check("favicon 是 180×180", (w, h) == (180, 180))
check("build_brand_assets 的文案取自 brand 模块", "from brand import" in io.open("scripts/build_brand_assets.py", encoding="utf-8").read())

# ── 2. 订阅页三种状态 ───────────────────────────────────────────
print("2. 订阅页")
env()
soon = BS.render_subscribe_page(ENTRIES, "zh", other_exists=True, site_base="https://ai.example.com")
check("什么都没配：如实写「即将开放」，没有表单", "邮件订阅即将开放" in soon and "<form" not in soon and 'type="email"' not in soon)
check("仍给 RSS 入口、最近三期、返回首页", 'href="feed.xml"' in soon and soon.count('class="d"') == 3 and 'href="index.html"' in soon)
check("最近三期取最新的三期，标题已转义", "digest_2026-10-04.html" in soon and "digest_2026-10-01.html" not in soon and "第 4 期 &lt;b&gt;&amp;" in soon)
check("页面讲清订了能得到什么（标题是栏目名，不再有口号）", "打破焦虑" not in soon and "<h1>一手 AI 日报</h1>" in soon and "读原文再写" in soon and "我的判断" in soon)
env(SUBSCRIBE_FORM_ACTION="https://buttondown.com/api/emails/embed-subscribe/yishou")
form = BS.render_subscribe_page(ENTRIES, "zh", other_exists=True, site_base="https://ai.example.com")
check("不在本页谎报成功：没有预设的「已发确认邮件」提示、没有隐藏 iframe 和 JS，结果页在新标签页，提示以确认页和确认邮件为准",
      "nx-thanks" not in form and "<iframe" not in form and "<script" not in form and "还差一步" not in form
      and 'target="_blank"' in form and "以那一页和邮箱里收到的确认邮件为准" in form)
check("配了表单地址：出邮箱表单，POST 到邮件服务", '<form class="signup" action="https://buttondown.com/api/emails/embed-subscribe/yishou" method="post"' in form
      and 'type="email" name="email" required' in form and "即将开放" not in form)
check("表单旁有隐私说明（只用于发日报、可退订）", "一键退订" in form and "不会转给任何人" in form)
check("带 canonical / hreflang / 分享卡", 'rel="canonical" href="https://ai.example.com/subscribe.html"' in form and "subscribe.en.html" in form and "og_default.png" in form)
env(SUBSCRIBE_URL="https://example.com/sub?a=1&b=2")
hosted = BS.render_subscribe_page(ENTRIES, "zh", site_base="https://ai.example.com")
check("只配了托管页链接：出跳转按钮，不出表单", "https://example.com/sub?a=1&amp;b=2" in hosted and "<form" not in hosted and "即将开放" not in hosted)
env(SUBSCRIBE_FORM_ACTION="https://buttondown.com/api/emails/embed-subscribe/yishou", SUBSCRIBE_URL="https://example.com/sub")
check("两个都配：表单优先", "<form" in BS.render_subscribe_page(ENTRIES, "zh") and "https://example.com/sub" not in BS.render_subscribe_page(ENTRIES, "zh"))
en = BS.render_subscribe_page(ENTRIES, "en", other_exists=True, site_base="https://ai.example.com")
check("英文订阅页：英文文案、英文期次、英文 RSS", "Subscribe" in en and "Issue 4" in en and "digest_2026-10-04.en.html" in en and 'href="feed.en.xml"' in en and 'lang="en"' in en)
check("没有期次时不出「最近几期」", "最近几期" not in BS.render_subscribe_page([], "zh"))

# ── 3. 环境变量校验与转义 ───────────────────────────────────────
print("3. 环境变量校验")
for bad in ("http://buttondown.com/x", "javascript:alert(1)", "//evil.example.com/x", "ftp://x", ' "><script>alert(1)</script>', ""):
    env(SUBSCRIBE_FORM_ACTION=bad)
    out = BS.render_subscribe_page(ENTRIES, "zh")
    check(f"表单地址 {bad!r} 不是 https → 不出表单", "<form" not in out and "<script>alert(1)" not in out and "javascript:" not in out)
env(SUBSCRIBE_FORM_ACTION='https://ok.example.com/sub?a=1&b="x"<y>')
out = BS.render_subscribe_page(ENTRIES, "zh")
check("表单地址里的特殊字符被转义", 'action="https://ok.example.com/sub?a=1&amp;b=&quot;x&quot;&lt;y&gt;"' in out)
for bad_field in ('email" onfocus="alert(1)', "<b>", "1abc", "a" * 60, ""):
    env(SUBSCRIBE_FORM_ACTION="https://ok.example.com/s", SUBSCRIBE_FORM_FIELD=bad_field)
    check(f"字段名 {bad_field[:14]!r} 不合法 → 回落 email", 'name="email"' in BS.render_subscribe_page(ENTRIES, "zh") and "onfocus" not in BS.render_subscribe_page(ENTRIES, "zh"))
env(SUBSCRIBE_FORM_ACTION="https://ok.example.com/s", SUBSCRIBE_FORM_FIELD="EMAIL")
check("合法的自定义字段名被采用", 'name="EMAIL"' in BS.render_subscribe_page(ENTRIES, "zh"))
env(X_URL="https://x.com/yishou_ai")
check("X 主页：合法地址出「在 X 上关注」", 'href="https://x.com/yishou_ai"' in BS.render_subscribe_page(ENTRIES, "zh") and "在 X 上关注" in BS.render_subscribe_page(ENTRIES, "zh"))
for bad in ("https://evil.example.com/yishou", "javascript:alert(1)", "https://x.com/a/b/c", "http://x.com/a"):
    env(X_URL=bad)
    check(f"X 主页 {bad!r} 不合法 → 不出链接", "在 X 上关注" not in BS.render_subscribe_page(ENTRIES, "zh") and "x.com" not in BS.render_subscribe_page(ENTRIES, "zh"))

# ── 4. 各页的订阅按钮 ───────────────────────────────────────────
print("4. 各页的订阅入口")
env(SUBSCRIBE_FORM_ACTION="https://buttondown.com/api/emails/embed-subscribe/yishou", SUBSCRIBE_URL="https://example.com/sub")
blk_page = BS.render_subscribe("zh", "https://ai.example.com", rel_prefix="../")
blk_idx = BS.render_subscribe("zh", "https://ai.example.com")
check("配了表单：单日页的按钮指向站内订阅页（相对路径 ../）", 'href="../subscribe.html"' in blk_page and "免费订阅" in blk_page and "example.com/sub" not in blk_page)
check("首页的按钮指向 subscribe.html", 'href="subscribe.html"' in blk_idx)
check("英文页指向 subscribe.en.html", 'href="../subscribe.en.html"' in BS.render_subscribe("en", "https://ai.example.com", rel_prefix="../"))
env(SUBSCRIBE_URL="https://example.com/sub")
check("只配托管页：按钮仍直达托管页（原有行为）", 'href="https://example.com/sub"' in BS.render_subscribe("zh", "https://ai.example.com"))
env()
check("都没配：只有 RSS", "subscribe.html" not in BS.render_subscribe("zh", "https://ai.example.com") and "feed.xml" in BS.render_subscribe("zh", "https://ai.example.com"))
check("订阅块文案用新品牌", "NeuronX · 一手 AI 日报" in BS.render_subscribe("zh", "https://ai.example.com") and "打破焦虑" not in BS.render_subscribe("zh", "https://ai.example.com"))

# ── 5. 建站：写出订阅页、favicon、分享卡、sitemap ────────────────
print("5. 建站产物")
reset_site()
def build(d, extra_env=None):
    p = os.path.join(_TMP, f"brand_digest_{d['date']}.json")
    json.dump(d, io.open(p, "w", encoding="utf-8"), ensure_ascii=False)
    base = {k: v for k, v in os.environ.items() if k not in ENV_KEYS}
    r = subprocess.run([sys.executable, "scripts/build_site.py", p], capture_output=True, text=True,
                       env={**base, "SITE_DIR": SITE, "SITE_BASE_URL": "https://ai.example.com", **(extra_env or {})})
    assert r.returncode == 0, r.stderr
def site(n): return io.open(os.path.join(SITE, n), encoding="utf-8").read()
build(BASE, {"SUBSCRIBE_FORM_ACTION": "https://buttondown.com/api/emails/embed-subscribe/yishou"})
check("写出 subscribe.html 与 subscribe.en.html", os.path.exists(os.path.join(SITE, "subscribe.html")) and os.path.exists(os.path.join(SITE, "subscribe.en.html")) and "<form" in site("subscribe.html"))
check("favicon 用品牌头像", io.open(os.path.join(SITE, "favicon.png"), "rb").read() == io.open("assets/brand/icon_180.png", "rb").read())
check("默认分享卡拷到站点根", io.open(os.path.join(SITE, "og_default.png"), "rb").read() == io.open("assets/brand/og_default_1200x630.png", "rb").read())
sm = site("sitemap.xml")
check("sitemap 含订阅页且仍是合法 XML", "https://ai.example.com/subscribe.html" in sm and "subscribe.en.html" in sm and minidom.parseString(sm.encode("utf-8")) is not None)
check("单日页的订阅按钮能点到订阅页", 'href="../subscribe.html"' in site("digests/digest_2026-10-02.html"))
zh_only = copy.deepcopy(BASE); zh_only["date"] = "2026-10-03"
for k in [k for k in zh_only if k.endswith("_en")]: zh_only.pop(k)
reset_site(); build(zh_only)
check("没有英文版期次：不出英文订阅页；中文订阅页如实写即将开放", not os.path.exists(os.path.join(SITE, "subscribe.en.html")) and "即将开放" in site("subscribe.html"))
draft = dict(copy.deepcopy(BASE), date="2026-10-05", status="draft", headline="草稿期标题不该出现")
build(draft)
check("草稿期次不出现在订阅页的「最近几期」里", "草稿期标题不该出现" not in site("subscribe.html"))

# ── 5b. 首页与订阅页的分享图 ─────────────────────────────────────
print("5b. 首页 / 订阅页被分享时的预览（标题、描述、地址、图）")
import re as _re
BASE_URL = "https://ai.example.com"
def og(h, prop): 
    m = _re.search(rf'<meta property="og:{prop}" content="([^"]*)"', h); return m.group(1) if m else None
def canonical(h):
    m = _re.search(r'<link rel="canonical" href="([^"]*)"', h); return m.group(1) if m else None
env()
zh_idx = BS.render_index(ENTRIES, "zh", other_exists=True, site_base=BASE_URL)
en_idx = BS.render_index(ENTRIES, "en", other_exists=True, site_base=BASE_URL)
check("中文首页：分享图是默认卡，卡片类型是大图", og(zh_idx, "image") == f"{BASE_URL}/og_default.png" and 'twitter:card" content="summary_large_image"' in zh_idx)
check("中文首页：标题是栏目名（不是「历史归档」），描述是一句话介绍，类型 website", og(zh_idx, "title") == "NeuronX · 一手 AI 日报" and og(zh_idx, "description") == B.BLURB_ZH and og(zh_idx, "type") == "website")
check("中文首页：og:url 与 canonical 一致（都是根 /）", og(zh_idx, "url") == canonical(zh_idx) == f"{BASE_URL}/")
check("英文首页：英文标题 / 描述 / locale，og:url 与 canonical 一致（index.en.html）", og(en_idx, "title") == "NeuronX AI Daily" and og(en_idx, "locale") == "en_US"
      and "AI moves fast" in og(en_idx, "description") and og(en_idx, "url") == canonical(en_idx) == f"{BASE_URL}/index.en.html")
check("每个首页只有一个 og:image / og:title / og:url（没有重复标签）", all(h.count(f'property="og:{k}"') == 1 for h in (zh_idx, en_idx) for k in ("image", "title", "url", "description")))
check("没有 SITE_BASE_URL：不写任何 og / twitter 标签", 'property="og:' not in BS.render_index(ENTRIES, "zh") and "twitter:card" not in BS.render_index(ENTRIES, "zh"))
_saved_dir = BS.BRAND_ASSETS_DIR; BS.BRAND_ASSETS_DIR = os.path.join(_TMP, "no_such_brand_dir_idx")
try: no_img = BS.render_index(ENTRIES, "zh", site_base=BASE_URL)
finally: BS.BRAND_ASSETS_DIR = _saved_dir
check("分享卡源图缺失：照常写标题和描述，但不写 og:image（不指向 404），卡片退成 summary", og(no_img, "title") and og(no_img, "image") is None and 'twitter:card" content="summary"' in no_img)
evil = BS.render_index(ENTRIES, "zh", site_base='https://x.example.com/"><script>alert(1)</script>')
check("站点地址里的特殊字符被转义（不会闭合属性 / 注入标签）", "<script>alert(1)" not in evil and "&lt;script&gt;" in evil)
hostile = BS.render_og_site("zh", BASE_URL, "x.html", 'T"><script>alert(1)</script>', 'D"><img src=x onerror=alert(1)> <b>粗体</b> ' + "长" * 400)
check("render_og_site 直接传入恶意标题 / 描述：属性不被闭合、标签不被注入；描述去标签并截断到 200 字", "<script>" not in hostile and "<img" not in hostile and 'onerror=alert(1)>' not in hostile
      and "&lt;script&gt;" in hostile and "粗体" in og(hostile, "description") and "&lt;b&gt;" not in og(hostile, "description") and len(og(hostile, "description")) <= 200 + 40)
check("空列表的首页也有分享图（刚上线、还没有任何一期时）", og(BS.render_index([], "zh", site_base=BASE_URL), "image") == f"{BASE_URL}/og_default.png")
sub_zh = BS.render_subscribe_page(ENTRIES, "zh", other_exists=True, site_base=BASE_URL)
sub_en = BS.render_subscribe_page(ENTRIES, "en", other_exists=True, site_base=BASE_URL)
check("订阅页改用共用 helper 后仍有分享图，并补全了 og:url / site_name / locale", og(sub_zh, "image") == f"{BASE_URL}/og_default.png" and og(sub_zh, "url") == canonical(sub_zh) == f"{BASE_URL}/subscribe.html"
      and og(sub_zh, "locale") == "zh_CN" and og(sub_zh, "site_name") and og(sub_en, "url") == canonical(sub_en) == f"{BASE_URL}/subscribe.en.html")
check("订阅页标题 / 描述不变", og(sub_zh, "title") == "订阅 NeuronX · 一手 AI 日报" and og(sub_zh, "description") == B.BLURB_ZH)
reset_site(); build(BASE, {"SUBSCRIBE_FORM_ACTION": "https://buttondown.com/api/emails/embed-subscribe/yishou"})
check("建站产物：index.html / index.en.html / subscribe.html 都有分享图，且图文件确实在站点根",
      all(og(site(f), "image") == f"{BASE_URL}/og_default.png" for f in ("index.html", "index.en.html", "subscribe.html")) and os.path.exists(os.path.join(SITE, "og_default.png")))
check("建站产物里每个页面引用的分享图都存在于站点（不会出现 404 的预览图）",
      all(os.path.exists(os.path.join(SITE, og(site(f), "image").replace(BASE_URL + "/", ""))) for f in ("index.html", "index.en.html", "subscribe.html")))

# ── 6. 工作流与文档 ─────────────────────────────────────────────
print("6. 工作流与文档")
for name in ("daily-ai.yml", "review.yml", "republish.yml"):
    wf = io.open(f".github/workflows/{name}", encoding="utf-8").read()
    step = wf[wf.rindex("- name:", 0, wf.index("run: python scripts/build_site.py")):wf.index("run: python scripts/build_site.py")]
    check(f"{name}: 建站步骤带 SUBSCRIBE_FORM_ACTION 与 X_URL（仓库变量）", "SUBSCRIBE_FORM_ACTION: ${{ vars.SUBSCRIBE_FORM_ACTION }}" in step and "X_URL: ${{ vars.X_URL }}" in step)
guide, readme = io.open("部署指南.md", encoding="utf-8").read(), io.open("README.md", encoding="utf-8").read()
check("部署指南有品牌一节与订阅页变量说明", "### 品牌：NeuronX" in guide and "neuronxlab.com" in guide and "SUBSCRIBE_FORM_ACTION" in guide and "embed-subscribe" in guide and "X_URL" in guide and "即将开放" in guide)
check("README 文件表列出 brand.py 与 build_brand_assets.py", "`scripts/brand.py`" in readme and "`scripts/build_brand_assets.py`" in readme and "subscribe.html" in readme)

print("隐私政策页（Google OAuth 品牌页要填的链接）")
pz = BS.render_privacy_page("zh", site_base="https://ai.example.com")
pe = BS.render_privacy_page("en", site_base="https://ai.example.com")
check("中文版：写明 Buttondown / Cloudflare / Vercel / 只申请 youtube.upload / 联系方式",
      all(k in pz for k in ("Buttondown", "Cloudflare Web Analytics", "Vercel", "youtube.upload", "@NeuronXlab", BS.PRIVACY_UPDATED)))
check("英文版：同样几项，且互链", all(k in pe for k in ("Buttondown", "youtube.upload", "Privacy Policy")) and 'href="privacy.html"' in pe
      and 'href="privacy.en.html"' in pz)
check("不暴露个人邮箱", "@gmail.com" not in pz + pe)
check("订阅页和首页页脚都链到隐私政策", 'href="privacy.html"' in BS.render_subscribe_page(ENTRIES, "zh", site_base="https://ai.example.com")
      and 'href="privacy.en.html"' in BS.render_index(ENTRIES, "en", other_exists=True, site_base="https://ai.example.com"))

env(); reset_site()
print(f"\n{ok} passed, {fail} failed")
sys.exit(1 if fail else 0)
