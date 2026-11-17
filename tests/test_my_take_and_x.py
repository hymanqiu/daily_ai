# -*- coding: utf-8 -*-
"""「我的判断」审核门控 · 可收录/订阅（RSS、sitemap、robots）· X thread 草稿。

核心不变量：AI 起草的 my_take 在人把 approved 改成布尔 true 之前，绝不出现在任何对外渲染里。
全部离线，不联网、不需要密钥。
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
os.environ["SITE_DIR"] = os.path.join(_TMP, "site_take_test")      # 绝不写进仓库的 site/
import io, json, types, copy
import xml.dom.minidom as minidom

sys.modules.setdefault("resend", types.ModuleType("resend"))       # 本机没装 resend，桩掉

import digest_take as DT
import build_site as BS
import build_wechat as BW
import send_email as SE
import build_x_thread as X
import generate_brief as G

ok = fail = 0
def check(name, cond, extra=""):
    global ok, fail
    if cond: ok += 1; print(f"  ✓ {name}")
    else:    fail += 1; print(f"  ✗ {name}  {extra}")

BASE = json.load(io.open(os.path.join(_ROOT, "data", "digest_2026-10-01.json"), encoding="utf-8"))
BASE.pop("my_take", None)      # 作者可能已用填表入口给这期批准了判断；测试的基线一律是「没有 my_take」
ZH_TAKE = "我更关心权限问题。"
EN_TAKE = "I care more about permissions than benchmarks."

def with_take(approved, zh=ZH_TAKE, en=EN_TAKE):
    d = copy.deepcopy(BASE)
    d["my_take"] = {"zh": zh, "en": en, "approved": approved}
    return d

# ── 1. 审核门控（唯一真源）────────────────────────────────────
print("1. digest_take 审核门控")
check("approved:true → 取得文字", DT.approved_take(with_take(True), "zh") == ZH_TAKE)
check("approved:false → 空", DT.approved_take(with_take(False), "zh") == "")
for bad in ("true", "True", 1, "yes", None):
    check(f"approved={bad!r}（非布尔 true）→ 空", DT.approved_take(with_take(bad), "zh") == "")
check("没有 my_take 字段 → 空", DT.approved_take(BASE, "zh") == "")
for weird in ("一段字符串", ["a"], 42):
    d = copy.deepcopy(BASE); d["my_take"] = weird
    check(f"my_take 形态不对 {type(weird).__name__} → 空且不抛错", DT.approved_take(d, "zh") == "")
check("英文只取 en，不拿中文顶替", DT.approved_take(with_take(True, en=""), "en") == "")
check("空白文字 → 空", DT.approved_take(with_take(True, zh="   \n "), "zh") == "")
check("误贴整篇（超长）→ 不渲染", DT.approved_take(with_take(True, zh="长" * (DT.TAKE_MAX_CHARS + 1)), "zh") == "")
check("草稿可读（供作者过目）但与审核无关", DT.draft_take(with_take(False), "zh") == ZH_TAKE)

# ── 2. 网页 ────────────────────────────────────────────────────
print("2. 网页：未审核不渲染 / 审核后渲染 / 转义 / 不再 noindex")
slug = BASE["date"]
pg_un = BS.render_page(with_take(False), slug, "zh", has_other=True)
pg_ok = BS.render_page(with_take(True), slug, "zh", has_other=True)
check("未审核：页面里没有判断文字", ZH_TAKE not in pg_un)
check("未审核：没有判断卡片元素", 'class="take"' not in pg_un)
check("审核后：判断文字在", ZH_TAKE in pg_ok and 'class="take"' in pg_ok)
xss = with_take(True, zh="<script>alert(1)</script>&")
pg_x = BS.render_page(xss, slug, "zh")
check("判断文字被转义（无 XSS）", "<script>alert(1)</script>" not in pg_x and "&lt;script&gt;" in pg_x)
en_ok = BS.render_page(with_take(True), slug, "en", has_other=True)
check("英文页显示 en 判断", EN_TAKE in en_ok and "My take" in en_ok)
check("英文页不显示中文判断", ZH_TAKE not in en_ok)
en_missing = BS.render_page(with_take(True, en=""), slug, "en", has_other=True)
check("缺 en → 英文页整块省略（不拿中文顶替）", 'class="take"' not in en_missing)
check("单日页不再带 noindex", "noindex" not in pg_ok and "noindex" not in en_ok)
idx = BS.render_index([{"date": "2026-10-01", "edition": "", "title": "t", "summary": "s",
                        "path": "digests/digest_2026-10-01.html", "audio": "", "themes": []}], "zh")
check("索引页不带 noindex", "noindex" not in idx)

# ── 3. SEO 标签 / 订阅入口 ──────────────────────────────────────
print("3. canonical / hreflang / RSS 链接 / 订阅入口")
seo = BS.render_page(BASE, slug, "zh", site_base="https://ai.example.com", has_other=True)
check("canonical 指向自己", '<link rel="canonical" href="https://ai.example.com/digests/digest_2026-10-01.html">' in seo)
check("hreflang zh + en 成对", 'hreflang="zh"' in seo and 'hreflang="en"' in seo
      and "digest_2026-10-01.en.html" in seo)
check("RSS alternate 在 head", 'type="application/rss+xml"' in seo and "https://ai.example.com/feed.xml" in seo)
check("有 description", '<meta name="description"' in seo)
import re as _re
_m = _re.search(r'<script type="application/ld\+json">(.*?)</script>', seo, _re.S)
_ld = json.loads(_m.group(1)) if _m else {}
check("Article JSON-LD：合法 JSON，类型/日期/语言/规范地址正确",
      _ld.get("@type") == "Article" and _ld.get("datePublished") == BASE["date"]
      and _ld.get("inLanguage") == "zh" and _ld.get("mainEntityOfPage") == "https://ai.example.com/digests/digest_2026-10-01.html"
      and _ld.get("publisher", {}).get("name") == "NeuronX" and _ld.get("headline"))
_evil = copy.deepcopy(BASE); _evil["tldr"] = "x</script><script>alert(1)</script>"
check("JSON-LD 里的 </script> 被转义，不会提前闭合标签",
      BS.render_page(_evil, slug, "zh", site_base="https://ai.example.com").count("</script>") == seo.count("</script>"))
_dr = copy.deepcopy(BASE); _dr["status"] = "draft"
check("草稿页（noindex）不出 JSON-LD", "ld+json" not in BS.render_page(_dr, slug, "zh", site_base="https://ai.example.com"))
no_base = BS.render_page(BASE, slug, "zh")
check("没 SITE_BASE_URL：不出 JSON-LD", "ld+json" not in no_base)
check("没 SITE_BASE_URL：不出 canonical（相对地址不能当 canonical）", 'rel="canonical"' not in no_base)

os.environ.pop("SUBSCRIBE_URL", None)
check("没设 SUBSCRIBE_URL 且没 base：不出订阅块", 'class="subscribe"' not in BS.render_page(BASE, slug, "zh"))
os.environ["SUBSCRIBE_URL"] = "https://example.com/sub?a=1&b=2"
sub_pg = BS.render_page(BASE, slug, "zh", site_base="https://ai.example.com")
check("设了 SUBSCRIBE_URL：出邮件订阅按钮（& 已转义）", "https://example.com/sub?a=1&amp;b=2" in sub_pg and "订阅每日邮件" in sub_pg)
check("单日页的 RSS 链接用 ../ 相对路径（页在 /digests/ 下）", 'href="../feed.xml"' in sub_pg)
os.environ["SUBSCRIBE_URL"] = "javascript:alert(1)"
check("SUBSCRIBE_URL 只收 http(s)：javascript: 被拒", "javascript:" not in BS.render_page(BASE, slug, "zh", site_base="https://ai.example.com"))
os.environ.pop("SUBSCRIBE_URL", None)

# ── 4. RSS / sitemap / robots ───────────────────────────────────
print("4. RSS / sitemap / robots")
ENTRIES = [
    {"date": "2026-10-01", "edition": "", "title": "有英文 <b>&", "summary": "摘要\x0b带控制符",
     "path": "digests/digest_2026-10-01.html", "path_en": "digests/digest_2026-10-01.en.html",
     "title_en": "EN title", "summary_en": "EN summary"},
    {"date": "2026-09-01", "edition": "", "title": "仅中文", "summary": "s", "path": "digests/digest_2026-09-01.html"},
]
feed = BS.render_feed(ENTRIES, "zh", "https://ai.example.com")
try: minidom.parseString(feed.encode("utf-8")); parsed = True
except Exception as e: parsed = False; feed_err = e
check("中文 RSS 是合法 XML（含 & < 与控制字符）", parsed)
check("中文 RSS 列全部期次", feed.count("<item>") == 2)
feed_en = BS.render_feed(ENTRIES, "en", "https://ai.example.com")
check("英文 RSS 只列有英文版的期次", feed_en.count("<item>") == 1 and "EN title" in feed_en)
check("RSS 链接是绝对地址", "<link>https://ai.example.com/digests/digest_2026-10-01.html</link>" in feed)
sm = BS.render_sitemap(ENTRIES, "https://ai.example.com", True)
try: minidom.parseString(sm.encode("utf-8")); sm_ok = True
except Exception: sm_ok = False
check("sitemap 合法 XML 且含英文页", sm_ok and "digest_2026-10-01.en.html" in sm and "index.en.html" in sm)
check("sitemap 期次页带 lastmod（当期日期），索引页取最新一期",
      "<loc>https://ai.example.com/digests/digest_2026-09-01.html</loc><lastmod>2026-09-01</lastmod>" in sm
      and "<loc>https://ai.example.com/</loc><lastmod>2026-10-01</lastmod>" in sm
      and "<loc>https://ai.example.com/index.en.html</loc><lastmod>2026-10-01</lastmod>" in sm)
check("sitemap 订阅页不写 lastmod（没有内容日期）",
      "<loc>https://ai.example.com/subscribe.html</loc></url>" in sm)
rb = BS.render_robots("https://ai.example.com/")
check("robots 允许抓取、不 Disallow /wechat/（og:image 在那里）、带 sitemap", "Allow: /" in rb and "Disallow" not in rb
      and "Sitemap: https://ai.example.com/sitemap.xml" in rb and "Disallow: /\n" not in rb)

# ── 5. vercel.json ─────────────────────────────────────────────
print("5. vercel.json：整站不再 noindex，仅微信复制页保留")
vj = json.load(io.open("vercel.json", encoding="utf-8"))
heads = vj.get("headers", [])
check("没有对全站 /(.*) 的 noindex", all(h["source"] != "/(.*)" for h in heads))
check("/wechat/ 保留 noindex", any(h["source"].startswith("/wechat/")
      and any("noindex" in x["value"] for x in h["headers"]) for h in heads))

# ── 6. 邮件 ─────────────────────────────────────────────────────
print("6. 邮件")
check("未审核：邮件里没有判断", ZH_TAKE not in SE.render_email(with_take(False), "https://ai.example.com"))
mail = SE.render_email(with_take(True), "https://ai.example.com")
check("审核后：邮件里有判断", ZH_TAKE in mail and "我的判断" in mail)
check("邮件里判断被转义", "<script>alert(1)" not in SE.render_email(xss, "https://ai.example.com"))
os.environ.pop("SUBSCRIBE_URL", None)
check("没设 SUBSCRIBE_URL：不出订阅提示", "在这里订阅" not in mail)
os.environ["SUBSCRIBE_URL"] = "https://example.com/sub"
check("设了：出订阅提示", "https://example.com/sub" in SE.render_email(BASE, "https://ai.example.com"))
os.environ["SUBSCRIBE_URL"] = "javascript:alert(1)"
check("javascript: 被拒", "javascript:" not in SE.render_email(BASE, "https://ai.example.com"))
os.environ.pop("SUBSCRIBE_URL", None)

# ── 7. 微信图文 ─────────────────────────────────────────────────
print("7. 微信图文")
def wx(d): return BW.build_wechat_html(d, "2026年10月1日", "src", "https://ai.example.com/x.html", "")
check("未审核：微信版没有判断", ZH_TAKE not in wx(with_take(False)))
check("审核后：微信版有判断", ZH_TAKE in wx(with_take(True)) and "我的判断" in wx(with_take(True)))
check("微信版判断被转义", "<script>alert(1)" not in wx(xss))
check("微信复制页自身仍 noindex（重复内容不收录）", 'noindex' in wx(BASE))

# ── 8. X thread ─────────────────────────────────────────────────
print("8. X thread（中文为主，英文可选）")
check("x_len：链接固定 23", X.x_len("a https://example.com/very/long/path/that/goes/on/and/on") == 2 + 23)
check("x_len：CJK 与 emoji 按 2", X.x_len("中文") == 4 and X.x_len("🚀") == 2 and X.x_len("abc") == 3)
SITE = "https://ai.example.com"

# 8a. 中文（默认）
zh_un, zw_un = X.build_thread(with_take(False), SITE, "")
zh_ok, zw_ok = X.build_thread(with_take(True), SITE, "")
check("默认语言是中文：第一条是中文标题钩子", zh_ok[0].startswith(BASE["headline"][:12]) and "今日 AI" in zh_ok[0])
check("中文·未审核：thread 里没有判断", all(ZH_TAKE not in t for t in zh_un))
check("中文·审核后：判断单独成一条并带「我的判断：」前缀", any(t.startswith("我的判断：") and ZH_TAKE in t for t in zh_ok))
check("中文·审核后比未审核多一条", len(zh_ok) == len(zh_un) + 1)
check("中文 thread 不混入英文判断", all(EN_TAKE not in t for t in zh_ok))
check("中文·每条 ≤ 280（含全部专题）", all(X.x_len(t) <= X.X_LIMIT for t in zh_ok), [X.x_len(t) for t in zh_ok])
check("中文·外链只在最后一条", sum("https://" in t for t in zh_ok) == 1 and "https://" in zh_ok[-1])
check("中文·最后一条链接指向中文页与中文 RSS", "digest_2026-10-01.html" in zh_ok[-1] and ".en." not in zh_ok[-1]
      and "feed.xml" in zh_ok[-1])
zh_sub, _ = X.build_thread(BASE, SITE, "https://example.com/sub")
check("中文·设了订阅链接则收尾放订阅链接", "https://example.com/sub" in zh_sub[-1] and "feed.xml" not in zh_sub[-1])
zh_only_take, _ = X.build_thread(with_take(True, en=""), SITE, "")
check("中文·en 为空不影响中文 thread 显示判断", any(ZH_TAKE in t for t in zh_only_take))

long_zh = "".join(f"这是第{i}句关于智能体权限与企业落地的个人判断，写得比较长。" for i in range(1, 13))
zh_long, zw_long = X.build_thread(with_take(True, zh=long_zh), SITE, "")
zjoined = "".join(t[len("我的判断："):] if t.startswith("我的判断：") else t for t in zh_long)
check("中文·超长判断按句号拆成多条", sum(1 for t in zh_long if "个人判断" in t) >= 2)
check("中文·拆分不丢句子（作者的话绝不被截断）", all(f"这是第{i}句" in zjoined for i in range(1, 13)) and not zw_long)
check("中文·拆分后每条仍 ≤ 280", all(X.x_len(t) <= X.X_LIMIT for t in zh_long))
SAMPLE = "他说：“这只是开始。”然后呢？！我不确定。（见下文。）好。"
pieces = [x for x in X.SENT_SPLIT.split(SAMPLE) if x]
check("中文·断句：收尾引号/括号留在本句，连续句末标点不拆开",
      pieces == ["他说：“这只是开始。”", "然后呢？！", "我不确定。", "（见下文。）", "好。"], pieces)
long_q = "他说：“" + "很长的一句话" * 8 + "。”" + "第二句也不短，要看企业愿不愿意把权限交出来。"
parts, _ = X.split_by_sentence(long_q, 120, prefix="我的判断：")
check("中文·恰好在引号处换条时，下一条不以 ” 开头，且拼回去与原文逐字相同",
      len(parts) == 2 and parts[1][0] != "”" and "".join(parts)[len("我的判断："):] == long_q, parts)
mixed = "Agents 很重要。Next sentence. Another one! 最后一句。"
check("中英混排：拼回去与原文逐字相同（英文断点补回空格，中文断点不加空格）",
      "".join(X.split_by_sentence(mixed, 275)[0]) == mixed and len(X.split_by_sentence(mixed, 275)[0]) == 1)
check("truncate：中文按字截断且不超限", X.x_len(X.truncate("很长的标题" * 60, 100)) <= 100 and X.truncate("很长的标题" * 60, 100).endswith("…"))
check("truncate：中英混排不会只剩第一个词", len(X.truncate("OpenAI " + "发布了新的代理平台" * 30, 120)) > 20)
no_lead = copy.deepcopy(BASE); no_lead["themes"][0].pop("lead", None)
check("中文·没有 lead 时取解读第一句并去掉「深度解读：」前缀",
      "深度解读" not in X.theme_tweet(no_lead["themes"][0], "zh") and "。" in X.theme_tweet(no_lead["themes"][0], "zh"))

md_un = X.render_markdown(with_take(False), zh_un, zw_un, SITE)
check("中文·未审核：草稿单列在文件头、标明未审核", "AI 起草，**未审核**" in md_un and ZH_TAKE in md_un and "（中文）" in md_un)
check("中文·未审核：草稿不在 thread 代码块里", "```text\n我的判断" not in md_un)
check("草稿提示指向填表入口（手机可用），不再只教人手改 JSON", "填表，手机可用" in md_un and "批准并发布" in md_un)
md_ok = X.render_markdown(with_take(True), zh_ok, zw_ok, SITE)
check("中文·审核后：文件标明已写入 thread", "已审核，已写入 thread" in md_ok)
check("文件含配图地址", "wechat/2026-10-01/cover_wide.png" in md_ok)

# 8b. 英文（--lang en）
tw_un, w_un = X.build_thread(with_take(False), SITE, "", "en")
tw_ok, w_ok = X.build_thread(with_take(True), SITE, "", "en")
check("英文·未审核：thread 里没有判断", all(EN_TAKE not in t for t in tw_un))
check("英文·审核后：判断单独成一条并带 My take 前缀", any(t.startswith("My take: ") and EN_TAKE in t for t in tw_ok))
check("英文·审核后比未审核多一条", len(tw_ok) == len(tw_un) + 1)
check("英文·每条 ≤ 280（含全部专题）", all(X.x_len(t) <= X.X_LIMIT for t in tw_ok), [X.x_len(t) for t in tw_ok])
check("英文·第一条是英文标题钩子", tw_ok[0].startswith(BASE["headline_en"][:30]))
check("英文·外链只在最后一条", sum("https://" in t for t in tw_ok) == 1 and "https://" in tw_ok[-1])
check("英文·最后一条链接指向英文页", "digest_2026-10-01.en.html" in tw_ok[-1])
check("英文·收尾带 RSS（没设订阅链接时）", "feed.en.xml" in tw_ok[-1])
tw_sub, _ = X.build_thread(BASE, SITE, "https://example.com/sub", "en")
check("英文·设了订阅链接则收尾放订阅链接", "https://example.com/sub" in tw_sub[-1])

long_take = " ".join(f"This is sentence number {i} of a rather long personal take about agents." for i in range(1, 9))
tw_long, w_long = X.build_thread(with_take(True, en=long_take), SITE, "", "en")
joined = " ".join(t[len("My take: "):] if t.startswith("My take: ") else t for t in tw_long)
check("英文·超长判断按句拆成多条", sum(1 for t in tw_long if "sentence number" in t) >= 2)
check("英文·拆分不丢句子（作者的话绝不被截断）", all(f"sentence number {i} of" in joined for i in range(1, 9)))
check("英文·拆分后每条仍 ≤ 280", all(X.x_len(t) <= X.X_LIMIT for t in tw_long))

for lg, hint in (("zh", "SITE_BASE_URL"), ("en", "set SITE_BASE_URL")):
    tw_nobase, w_nobase = X.build_thread(BASE, "", "", lg)
    check(f"{lg}·没 SITE_BASE_URL：给占位符并告警", hint in tw_nobase[-1] and "http" not in tw_nobase[-1]
          and any("SITE_BASE_URL" in w for w in w_nobase))

many = copy.deepcopy(BASE)
many["themes"] = many["themes"] + copy.deepcopy(many["themes"])
tw_many, w_many = X.build_thread(many, SITE, "")
check("专题过多只放前 5 个并告警", len(tw_many) <= 1 + X.MAX_THEME_TWEETS + 1 and any("前 5 个" in w for w in w_many))
md_en = X.render_markdown(with_take(True), tw_ok, w_ok, SITE, "en")
check("英文·文件标题标明 English", "（English）" in md_en and "已审核，已写入 thread" in md_en)

# 8c. 命令行：默认中文；en / both；无英文版时中文照出、英文跳过
import subprocess
def run_x(src, *args, env=None):
    return subprocess.run([sys.executable, "scripts/build_x_thread.py", src, *args], capture_output=True, text=True,
                          env={**{k: v for k, v in os.environ.items() if k != "X_THREAD_LANG"},
                               "SITE_BASE_URL": SITE, **(env or {})})
d_noen = copy.deepcopy(BASE)
for k in [k for k in d_noen if k.endswith("_en")]: d_noen.pop(k)
src = os.path.join(_TMP, "digest_noen.json"); out = os.path.join(_TMP, "x_noen.md")
json.dump(d_noen, io.open(src, "w", encoding="utf-8"), ensure_ascii=False)
if os.path.exists(out): os.remove(out)
r = run_x(src, "--out", out)
check("无英文版：中文 thread 照常生成", r.returncode == 0 and os.path.exists(out)
      and "（中文）" in io.open(out, encoding="utf-8").read(), r.stderr)
os.remove(out)
r = run_x(src, "--lang", "en", "--out", out)
check("无英文版 + --lang en：退出码 0、不生成文件、有提示", r.returncode == 0 and not os.path.exists(out) and "没有英文版" in r.stderr, r.stderr)
src2 = os.path.join(_TMP, "digest_en.json"); out2 = os.path.join(_TMP, "x_en.md")
json.dump(with_take(True), io.open(src2, "w", encoding="utf-8"), ensure_ascii=False)
r = run_x(src2, "--lang", "en", "--out", out2)
check("--lang en：生成英文文件", r.returncode == 0 and "My take: " in io.open(out2, encoding="utf-8").read(), r.stderr)
r = run_x(src2, "--out", out2, env={"X_THREAD_LANG": "en"})
check("X_THREAD_LANG=en 等价于 --lang en", r.returncode == 0 and "（English）" in io.open(out2, encoding="utf-8").read(), r.stderr)
r = run_x(src2, "--out", out2, env={"X_THREAD_LANG": ""})
check("X_THREAD_LANG 为空（仓库变量没设）→ 回落中文", r.returncode == 0 and "（中文）" in io.open(out2, encoding="utf-8").read(), r.stderr)
r = run_x(src2, "--lang", "both", "--out", out2)
check("--lang both 不接受 --out（一个路径装不下两份）", r.returncode != 0 and "--out" in r.stderr)
r = run_x(src2, "--out", out2, env={"X_THREAD_LANG": "chinese"})
check("X_THREAD_LANG 写错：不崩、按中文出并给出提示", r.returncode == 0 and "Traceback" not in r.stderr and "不认识" in r.stderr
      and "（中文）" in io.open(out2, encoding="utf-8").read(), r.stderr)
r = run_x(src2, "--out", out2, env={"X_THREAD_LANG": " EN "})
check("X_THREAD_LANG 大小写/空格不敏感", r.returncode == 0 and "（English）" in io.open(out2, encoding="utf-8").read(), r.stderr)
src_code = io.open("scripts/build_x_thread.py", encoding="utf-8").read()
check("both 时英文另存 .en.md，中文占用原文件名（工作流的 x_thread_*.md 通配两者都能带上）",
      "x_thread_{slug}{'.en' if lang == 'en' else ''}.md" in src_code)

# ── 9. 起草步骤（generate_brief）──────────────────────────────────
print("9. 起草：approved 恒为 False；同日重跑不吃掉已审核判断")
p = G.parse_take({"zh": "中文判断", "en": "English take", "approved": True})
check("模型即使回了 approved:true 也被改回 False", p and p["approved"] is False)
check("缺 en → 丢弃", G.parse_take({"zh": "中文判断"}) is None)
check("缺 zh → 丢弃", G.parse_take({"en": "English"}) is None)
check("过长 → 丢弃", G.parse_take({"zh": "a" * 1000, "en": "b"}) is None)
check("非 dict → 丢弃", G.parse_take("字符串") is None and G.parse_take(None) is None)
tp = G.take_prompt(BASE)
check("prompt 里没有链接等无关字段", "https://" not in tp)
check("prompt 带规则全文", "判断，不是预测" in tp or "是判断，不是预测" in tp)

path_ok = os.path.join(_TMP, "digest_keep_ok.json")
json.dump(with_take(True, zh="作者改过的"), io.open(path_ok, "w", encoding="utf-8"), ensure_ascii=False)
fresh = {"date": "2026-10-01", "my_take": {"zh": "新草稿", "en": "new", "approved": False}}
check("旧文件已审核 → 保留旧的", G.keep_approved_take(fresh, path_ok) and fresh["my_take"]["zh"] == "作者改过的")
path_dr = os.path.join(_TMP, "digest_keep_draft.json")
json.dump(with_take(False), io.open(path_dr, "w", encoding="utf-8"), ensure_ascii=False)
fresh2 = {"date": "2026-10-01", "my_take": {"zh": "新草稿", "en": "new", "approved": False}}
check("旧文件只是草稿 → 不保留（用新草稿）", not G.keep_approved_take(fresh2, path_dr) and fresh2["my_take"]["zh"] == "新草稿")
check("旧文件不存在 → 不保留、不抛错", not G.keep_approved_take({}, os.path.join(_TMP, "nope.json")))

# ── 10. 工作流 ───────────────────────────────────────────────────
print("10. 工作流")
rp = io.open(".github/workflows/republish.yml", encoding="utf-8").read()
check("republish 是手动触发", "workflow_dispatch" in rp and "schedule" not in rp)
check("republish 不重新生成内容、不发邮件", "generate_brief" not in rp and "send_email" not in rp)
check("republish 复用封面（不装 Chromium）", "--keep-cover" in rp and "playwright" not in rp.lower())
check("republish 的 date 只经 env 进 shell（防注入）", rp.count("${{ inputs.date }}") == 1 and "INPUT_DATE: ${{ inputs.date }}" in rp)
daily = io.open(".github/workflows/daily-ai.yml", encoding="utf-8").read()
check("每日工作流生成并提交 X thread 草稿", "build_x_thread.py" in daily and "data/x_thread_*.md" in daily)
check("每日工作流把 SUBSCRIBE_URL 传给建站与 X thread；读者邮件已移到 review.yml", daily.count("SUBSCRIBE_URL: ${{ vars.SUBSCRIBE_URL }}") >= 2
      and "SUBSCRIBE_URL: ${{ vars.SUBSCRIBE_URL }}" in io.open(".github/workflows/review.yml", encoding="utf-8").read())


# ── 11. 推演中发现的两个回归 ─────────────────────────────────────
print("11. 回归：git add 通配符 / cleanUrls 与 canonical")
import re as _re
for name in ("daily-ai.yml", "republish.yml", "review.yml"):
    wf = io.open(f".github/workflows/{name}", encoding="utf-8").read()
    # 无匹配的通配符会让 git add 整条 fatal（bash -e 下吃掉整个提交步骤）。x_thread 必须单独一行且 || true。
    bad = [l for l in wf.splitlines() if "git add" in l and "x_thread" in l and "digest_" in l]
    good = [l for l in wf.splitlines() if "git add" in l and "x_thread_*.md" in l and "|| true" in l]
    check(f"{name}: x_thread 不与必有文件同一条 git add", not bad, bad)
    check(f"{name}: x_thread 单独一行并容错 || true", len(good) == 1, good)
check("vercel cleanUrls=false（所有生成的 .html 地址即真实地址，不被 308 重定向）", vj.get("cleanUrls") is False)
zh_idx = BS.render_index(ENTRIES, "zh", other_exists=True, site_base="https://ai.example.com")
en_idx = BS.render_index(ENTRIES, "en", other_exists=True, site_base="https://ai.example.com")
check("中文首页 canonical 是根 /", '<link rel="canonical" href="https://ai.example.com/">' in zh_idx)
check("英文首页 canonical 是 index.en.html", 'rel="canonical" href="https://ai.example.com/index.en.html"' in en_idx)
check("sitemap 首页用根 /", "<loc>https://ai.example.com/</loc>" in sm and "index.html</loc>" not in sm)
md_noen = X.render_markdown(with_take(True, en=""), tw_un, [], "https://ai.example.com", "en")
check("approved 但 en 为空：英文文件如实提示而不是说『未审核』", "`en` 为空或过长" in md_noen and "未审核（approved" not in md_noen)


# ── 12. 口播稿默认停用 ───────────────────────────────────────────
print("12. 口播稿默认不生成（省一次长输出 + 一次扩写），可用 DAILY_AI_NARRATION=1 恢复")
import shutil
_core = {k: v for k, v in BASE.items() if not k.endswith("_en") and k not in ("wechat", "podcast", "video_updates", "my_take")}
def _run_generate(narration):
    calls = []
    def fake(prompt, max_tokens=None, label="?"):
        calls.append(label)
        if label.startswith("remix"): return json.dumps(_core, ensure_ascii=False)
        if label.startswith("narration"): return "口播" * 4000
        if label == "translate": return json.dumps({"headline_en": "H"})
        if label == "my_take": return json.dumps({"zh": "判断。", "en": "View."})
        raise AssertionError("unexpected " + label)
    out_dir = os.path.join(_TMP, "gb_narr"); shutil.rmtree(out_dir, ignore_errors=True)
    saved = (G.call_openai, G.fetch_source1_text, G.fetch_source2_text, G.fetch_source3_text, G.DATA, G.NARRATION_ENABLED)
    G.call_openai = fake; G.DATA = out_dir; G.NARRATION_ENABLED = narration
    G.fetch_source1_text = lambda c=None: "s1"; G.fetch_source2_text = lambda: "s2"
    G.fetch_source3_text = lambda c=None, seen=(): ("s3", [])
    os.environ["OPENAI_API_KEY"] = "fake"
    _stdout = sys.stdout; sys.stdout = io.StringIO()
    try: G.main()
    finally:
        sys.stdout = _stdout
        (G.call_openai, G.fetch_source1_text, G.fetch_source2_text, G.fetch_source3_text, G.DATA, G.NARRATION_ENABLED) = saved
    f = os.path.join(out_dir, next(n for n in sorted(os.listdir(out_dir)) if n.startswith("digest_") and n.endswith(".json")))  # 目录里还有 raw/（素材存档）
    return calls, json.load(io.open(f, encoding="utf-8"))
calls0, d0 = _run_generate(False)
check("默认：不调用口播稿生成（含扩写）", not any(c.startswith("narration") for c in calls0), calls0)
check("默认：podcast.script 为空串、其余步骤照常（翻译/判断草稿都在）",
      d0["podcast"]["script"] == "" and "translate" in calls0 and "my_take" in calls0 and d0["my_take"]["approved"] is False)
calls1, d1 = _run_generate(True)
check("DAILY_AI_NARRATION=1：恢复生成口播稿", "narration" in calls1 and len(d1["podcast"]["script"]) > 0, calls1)
# 无口播稿的 digest 照常渲染：无播放器/文字稿，不抛错
pg0 = BS.render_page(d0, d0["date"], "zh")
check("空口播稿：网页照常渲染且无播放器/文字稿", "<html" in pg0 and "<audio" not in pg0 and "transcript" not in pg0.split("</style>")[-1])
check("空口播稿：邮件照常渲染且无音频入口", "听音频" not in SE.render_email(d0, "https://ai.example.com"))
check("daily-ai.yml 注明如何恢复口播稿", "DAILY_AI_NARRATION" in io.open(".github/workflows/daily-ai.yml", encoding="utf-8").read())

skill = io.open(".claude/skills/daily-ai/SKILL.md", encoding="utf-8").read()
step4 = skill[skill.index("## Step 4"):skill.index("## Step 5")]
check("交互版 SKILL：Step 4 口播默认跳过、仅用户明确要求才做", "默认不写口播稿" in step4 and "只有用户明确说" in step4)
cmds = [l for l in skill.splitlines() if "build_audio.py data/" in l or "build_podcast_video.py data/" in l]
check("交互版 SKILL：配音/视频命令都已注释成『仅在用户要求时』", cmds and all(l.lstrip().startswith("#") for l in cmds), cmds)

print(f"\n{ok} passed, {fail} failed")
sys.exit(1 if fail else 0)
