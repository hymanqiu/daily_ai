# -*- coding: utf-8 -*-
"""草稿闸门：生成出来的一期先是草稿（可预览、不进归档 / RSS、不发读者邮件），作者在「审核与发布」表单里发布后才算出刊。

核心不变量：
  1. status 不是 'published' 就按草稿处理；没有 status 的旧期次按已发布（向后兼容）；
  2. 草稿页 noindex + 预览横幅，且不进索引 / RSS / sitemap；发布后重建即进入；
  3. send_email 对草稿拒发；review.yml 只在「本次刚发布」时发读者邮件；
  4. 每日出刊：当天已有日报就整期跳过（兜底定时器不覆盖草稿），force 可重生成。
全部离线，不联网、不需要密钥，只在临时目录里写文件。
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
SITE = os.path.join(_TMP, "site_gate_test")
os.environ["SITE_DIR"] = SITE
import io, re, json, copy, glob, shutil, types, subprocess


def reset_site():
    """清空站点目录和它旁边的归档清单（清单不在 site/ 里，只删 site/ 不算「全新」）。"""
    shutil.rmtree(SITE, ignore_errors=True)
    if os.path.exists(SITE + ".manifest.json"): os.remove(SITE + ".manifest.json")

sys.modules.setdefault("resend", types.ModuleType("resend"))       # 本机没装 resend，桩掉

import issue_status as IS
import build_site as BS
import send_email as SE
import publish_issue as PI
import notify_review as NR
import generate_brief as G
import set_take as ST

ok = fail = 0
def check(name, cond, extra=""):
    global ok, fail
    if cond: ok += 1; print(f"  ✓ {name}")
    else:    fail += 1; print(f"  ✗ {name}  {extra}")

BASE = json.load(io.open(os.path.join(_ROOT, "data", "digest_2026-10-02.json"), encoding="utf-8"))
BASE.pop("my_take", None); BASE.pop("status", None); BASE.pop("published_at", None)
def digest(status=None, date="2026-10-02"):
    d = copy.deepcopy(BASE); d["date"] = date
    if status is not None: d["status"] = status
    return d

# ── 1. 状态语义 ─────────────────────────────────────────────────
print("1. issue_status：唯一真源")
check("没有 status（旧期次）→ 已发布", IS.status_of({}) == "published" and not IS.is_draft({}))
check("'published' → 已发布", IS.status_of({"status": "published"}) == "published")
check("'draft' → 草稿", IS.is_draft({"status": "draft"}))
for weird in ("Published", "published ", "", None, 1, True, "live"):
    check(f"status={weird!r}（不是严格的 published）→ 按草稿（宁严勿松）", IS.is_draft({"status": weird}))
check("非 dict → 已发布且不抛错", IS.status_of("x") == "published" and IS.status_of(None) == "published")
check("manifest 条目同一规则", IS.entry_is_published({"path": "a"}) and not IS.entry_is_published({"path": "a", "status": "draft"}))

# ── 2. 生成：新的一期是草稿；强制重跑保留已发布 ─────────────────
print("2. generate_brief：新生成 = 草稿；同日强制重跑保留已发布状态")
_core = {k: v for k, v in BASE.items() if not k.endswith("_en") and k not in ("wechat", "podcast", "video_updates")}
def _run_generate(out_dir, pre=None):
    shutil.rmtree(out_dir, ignore_errors=True); os.makedirs(out_dir)
    if pre is not None:
        import datetime
        today = datetime.datetime.now(G.TZ).date().isoformat()
        json.dump(pre, io.open(os.path.join(out_dir, f"digest_{today}.json"), "w", encoding="utf-8"), ensure_ascii=False)
    def fake(prompt, max_tokens=None, label="?"):
        if label.startswith("remix"): return json.dumps(_core, ensure_ascii=False)
        if label == "translate": return json.dumps({"headline_en": "H"})
        if label == "my_take": return json.dumps({"zh": "判断。", "en": "View."})
        raise AssertionError("unexpected " + label)
    saved = (G.call_openai, G.fetch_source1_text, G.fetch_source2_text, G.fetch_source3_text, G.DATA, G.NARRATION_ENABLED)
    G.call_openai = fake; G.DATA = out_dir; G.NARRATION_ENABLED = False
    G.fetch_source1_text = lambda c=None: "s1"; G.fetch_source2_text = lambda: "s2"; G.fetch_source3_text = lambda c=None, seen=(): ("s3", [])
    os.environ["OPENAI_API_KEY"] = "fake"
    _stdout = sys.stdout; sys.stdout = io.StringIO()
    try: G.main()
    finally:
        sys.stdout = _stdout
        (G.call_openai, G.fetch_source1_text, G.fetch_source2_text, G.fetch_source3_text, G.DATA, G.NARRATION_ENABLED) = saved
    return json.load(io.open(glob.glob(os.path.join(out_dir, "digest_*.json"))[0], encoding="utf-8"))
d_new = _run_generate(os.path.join(_TMP, "gb_gate_new"))
check("新生成的一期 status=draft", d_new.get("status") == "draft" and IS.is_draft(d_new))
d_pub = _run_generate(os.path.join(_TMP, "gb_gate_pub"), pre={"date": "x", "status": "published", "published_at": "2026-10-02T18:00:00Z", "headline": "old"})
check("当天已发布 + 强制重跑：内容刷新但仍是已发布、published_at 保留", d_pub["status"] == "published" and d_pub.get("published_at") == "2026-10-02T18:00:00Z")
d_dr = _run_generate(os.path.join(_TMP, "gb_gate_dr"), pre={"date": "x", "status": "draft", "headline": "old"})
check("当天只是草稿 + 强制重跑：仍是草稿", d_dr["status"] == "draft")
d_old = _run_generate(os.path.join(_TMP, "gb_gate_old"), pre={"date": "x", "headline": "old (no status)"})
check("当天是旧格式（无 status）+ 重跑：不把它当已发布去保留，新文件是草稿", d_old["status"] == "draft")

# ── 3. 网页：草稿页 noindex + 横幅；索引 / RSS / sitemap 只列已发布 ──
print("3. build_site：草稿可预览但不进索引 / RSS / sitemap")
pg_d = BS.render_page(digest("draft"), "2026-10-02", "zh", site_base="https://ai.example.com", has_other=True)
pg_p = BS.render_page(digest("published"), "2026-10-02", "zh", site_base="https://ai.example.com", has_other=True)
pg_l = BS.render_page(digest(None), "2026-10-02", "zh", site_base="https://ai.example.com", has_other=True)
check("草稿页：head 里 noindex,nofollow", '<meta name="robots" content="noindex,nofollow">' in pg_d)
check("草稿页：顶部有预览横幅", 'class="draft-banner"' in pg_d and "尚未发布" in pg_d)
check("横幅样式只在 CSS 里定义一次，不是靠字符串判断（防测试自欺）", pg_p.count("draft-banner") == 1)
check("已发布页：无 noindex、无横幅", 'name="robots"' not in pg_p and 'class="draft-banner"' not in pg_p)
check("旧期次（无 status）：等同已发布", 'name="robots"' not in pg_l and 'class="draft-banner"' not in pg_l)
pg_de = BS.render_page(digest("draft"), "2026-10-02", "en", site_base="https://ai.example.com", has_other=True)
check("英文草稿页同样 noindex + 英文横幅", 'content="noindex,nofollow"' in pg_de and "Preview draft" in pg_de)
check("横幅在免责声明之前、正文之前", pg_d.index('class="draft-banner"') < pg_d.index('class="disclaimer"') < pg_d.index('class="tldr"'))

def build(d):
    p = os.path.join(_TMP, f"gate_digest_{d['date']}.json")
    json.dump(d, io.open(p, "w", encoding="utf-8"), ensure_ascii=False)
    r = subprocess.run([sys.executable, "scripts/build_site.py", p], capture_output=True, text=True,
                       env={**os.environ, "SITE_DIR": SITE, "SITE_BASE_URL": "https://ai.example.com"})
    assert r.returncode == 0, r.stderr
    return r.stdout + r.stderr
def site(name): return io.open(os.path.join(SITE, name), encoding="utf-8").read()
reset_site()
build(digest("published", "2026-10-01"))
out = build(digest("draft", "2026-10-02"))
check("建站输出提示有草稿未进索引", "仍是草稿" in out)
check("草稿页文件生成了（可预览）", os.path.exists(os.path.join(SITE, "digests", "digest_2026-10-02.html")) and 'class="draft-banner"' in site("digests/digest_2026-10-02.html"))
check("索引页不列草稿、列已发布", "digest_2026-10-02.html" not in site("index.html") and "digest_2026-10-01.html" in site("index.html"))
check("RSS 不含草稿", "digest_2026-10-02" not in site("feed.xml") and "digest_2026-10-01" in site("feed.xml"))
check("sitemap 不含草稿", "digest_2026-10-02" not in site("sitemap.xml") and "digest_2026-10-01" in site("sitemap.xml"))
check("英文 RSS / 索引也不含草稿", "digest_2026-10-02" not in site("feed.en.xml") and "digest_2026-10-02" not in site("index.en.html"))
mf = json.load(io.open(BS.manifest_path(), encoding="utf-8"))
check("manifest 仍记着草稿（status=draft），发布后不用重新 ingest 全部期次", any(e["date"] == "2026-10-02" and e.get("status") == "draft" for e in mf))
check("manifest 里已发布条目 status=published", any(e["date"] == "2026-10-01" and e.get("status") == "published" for e in mf))
build(digest("published", "2026-10-02"))
check("发布后重建：进索引 / RSS / sitemap，横幅消失", "digest_2026-10-02.html" in site("index.html") and "digest_2026-10-02" in site("feed.xml")
      and "digest_2026-10-02" in site("sitemap.xml") and 'class="draft-banner"' not in site("digests/digest_2026-10-02.html") and 'name="robots"' not in site("digests/digest_2026-10-02.html"))
# 旧 manifest（条目没有 status）照常全列
legacy = [{"date": "2026-09-01", "edition": "", "title": "t", "summary": "s", "path": "digests/digest_2026-09-01.html", "audio": "", "themes": []}]
check("旧 manifest 条目（无 status）仍列在索引里", "digest_2026-09-01.html" in BS.render_index(legacy, "zh"))
# 只有英文版的那期是草稿时：不出英文索引（否则英文索引是空壳）
reset_site()
zh_only = digest("published", "2026-10-01")
for k in [k for k in zh_only if k.endswith("_en")]: zh_only.pop(k)
build(zh_only); build(digest("draft", "2026-10-02"))
check("唯一有英文版的期次是草稿 → 不出英文索引 / 英文 RSS", not os.path.exists(os.path.join(SITE, "index.en.html")) and not os.path.exists(os.path.join(SITE, "feed.en.xml")))

# 归档清单含草稿的标题 / 摘要：不能放在会被部署的 site/ 里
reset_site()
build(digest("published", "2026-10-01")); out = build(digest("draft", "2026-10-02"))
mf_text = io.open(BS.manifest_path(), encoding="utf-8").read()
check("归档清单在 site/ 之外，且仍记着草稿", not os.path.commonpath([BS.manifest_path(), SITE]) == SITE and "2026-10-02" in mf_text)
check("site/ 里没有 manifest.json（草稿标题 / 摘要不随站点公开）", not os.path.exists(os.path.join(SITE, "manifest.json")))
# 旧版把清单写在 site/manifest.json：新位置还没有 → 搬过去；搬完旧的删掉
os.remove(BS.manifest_path())
io.open(os.path.join(SITE, "manifest.json"), "w", encoding="utf-8").write(mf_text)
out = build(digest("published", "2026-10-02"))
check("旧位置的清单被迁到新位置（条目没丢）", "迁到" in out and any(e["date"] == "2026-10-01" for e in json.load(io.open(BS.manifest_path(), encoding="utf-8"))))
check("迁移后旧位置的清单被删掉", not os.path.exists(os.path.join(SITE, "manifest.json")))
vj = json.load(io.open("vercel.json", encoding="utf-8"))
check("/wechat/ 靠 X-Robots-Tag noindex 挡收录（robots.txt 不再 Disallow）", any(h["source"].startswith("/wechat/") and any(x["key"] == "X-Robots-Tag" and "noindex" in x["value"] for x in h["headers"]) for h in vj["headers"]))

# 访问统计（Cloudflare Web Analytics）：有 token 才出脚本；草稿页不统计（作者自己预览不该进数据）
print("3b. 访问统计")
TOK = "0123456789abcdef0123456789abcdef"
def beacons(html): return html.count("static.cloudflareinsights.com/beacon.min.js")
os.environ.pop("CF_ANALYTICS_TOKEN", None)
reset_site(); build(digest("published", "2026-10-01")); build(digest("draft", "2026-10-02"))
check("没设 CF_ANALYTICS_TOKEN：任何页面都不带统计脚本", all(beacons(site(f)) == 0 for f in ("index.html", "subscribe.html", "digests/digest_2026-10-01.html", "digests/digest_2026-10-02.html")))
os.environ["CF_ANALYTICS_TOKEN"] = TOK
reset_site(); build(digest("published", "2026-10-01")); build(digest("draft", "2026-10-02"))
check("设了 token：首页 / 订阅页 / 已发布日报页（中英）各带一个脚本，token 原样写入",
      all(beacons(site(f)) == 1 and f'data-cf-beacon=\'{{"token": "{TOK}"}}\'' in site(f)
          for f in ("index.html", "index.en.html", "subscribe.html", "subscribe.en.html", "digests/digest_2026-10-01.html", "digests/digest_2026-10-01.en.html")))
pv = lambda sb: BS.render_page(digest("published", "2026-10-01"), "2026-10-01", "zh", site_base=sb) + BS.render_index([], "zh", site_base=sb) + BS.render_subscribe_page([], "zh", site_base=sb)
check("没有 SITE_BASE_URL（编辑台预览 / 本机试跑）：即使设了 token 也不出脚本；有地址才出", beacons(pv(None)) == 0 and beacons(pv("")) == 0 and beacons(pv("https://ai.example.com")) == 3)
check("草稿页不带统计脚本（中英都是）", beacons(site("digests/digest_2026-10-02.html")) == 0 and beacons(site("digests/digest_2026-10-02.en.html")) == 0)
check("脚本在 </body> 之前、页面仍是合法收尾", all(site(f).rindex("beacon.min.js") < site(f).rindex("</body>") and site(f).rstrip().endswith("</html>") for f in ("index.html", "digests/digest_2026-10-01.html")))
for bad in ('x"><script>alert(1)</script>', "short", TOK + "'}</script><script>x", "0123456789abcdef 0123456789abcdef"):
    os.environ["CF_ANALYTICS_TOKEN"] = bad
    pg = BS.render_page(digest("published", "2026-10-01"), "2026-10-01", "zh", site_base="https://ai.example.com")
    ix = BS.render_index([], "zh", site_base="https://ai.example.com")
    check(f"token 格式不对（{bad[:14]!r}…）：不出脚本、不注入", beacons(pg) == 0 and beacons(ix) == 0 and "alert(1)" not in pg + ix and "<script>x" not in pg + ix)
os.environ["CF_ANALYTICS_TOKEN"] = "bad token!"
check("建站时 token 格式不对给出提示（不是静默吞掉）", "格式不对" in build(digest("published", "2026-10-01")))
os.environ.pop("CF_ANALYTICS_TOKEN", None)
for name in ("daily-ai.yml", "review.yml", "republish.yml", "weekly.yml"):
    wf = io.open(f".github/workflows/{name}", encoding="utf-8").read()
    i = wf.index("python scripts/build_site.py")
    step = wf[wf.rindex("- name:", 0, i):i]
    check(f"{name}: 建站步骤带 CF_ANALYTICS_TOKEN（仓库变量；否则这个工作流一重建页面，统计脚本就没了）", "CF_ANALYTICS_TOKEN: ${{ vars.CF_ANALYTICS_TOKEN }}" in step)

# ── 4. 邮件：草稿拒发 ───────────────────────────────────────────
print("4. send_email：草稿拒发")
def run_send(d, env):
    p = os.path.join(_TMP, "gate_mail.json"); json.dump(d, io.open(p, "w", encoding="utf-8"), ensure_ascii=False)
    saved_env = dict(os.environ); saved_argv = sys.argv
    for k in ("ALLOW_DRAFT_EMAIL", "RESEND_API_KEY", "FROM_EMAIL", "TO_EMAIL", "SITE_BASE_URL"): os.environ.pop(k, None)
    os.environ.update(env); sys.argv = ["send_email.py", p]
    err = io.StringIO(); _stderr = sys.stderr; sys.stderr = err
    try:
        SE.main(); code = 0
    except SystemExit as e: code = e.code
    finally:
        sys.stderr = _stderr; sys.argv = saved_argv; os.environ.clear(); os.environ.update(saved_env)
    return code, err.getvalue()
code, err = run_send(digest("draft"), {})
check("草稿 → 退出码非 0，说明要先发布", code == 1 and "还是草稿" in err and "审核与发布" in err)
code, err = run_send(digest("draft"), {"ALLOW_DRAFT_EMAIL": "1"})
check("ALLOW_DRAFT_EMAIL=1 → 放行到下一步（这里因缺密钥而停，但不是草稿原因）", "还是草稿" not in err and "缺少环境变量" in err)
code, err = run_send(digest("published"), {})
check("已发布 → 不因草稿被拦（因缺密钥而停）", "还是草稿" not in err and "缺少环境变量" in err)
code, err = run_send(digest(None), {})
check("旧期次（无 status）→ 不因草稿被拦", "还是草稿" not in err)

# ── 5. publish_issue ────────────────────────────────────────────
print("5. publish_issue：只改 status / published_at，幂等")
check("parse_publish：留空 / keep / 表单中文", PI.parse_publish("") == "keep" and PI.parse_publish("keep") == "keep"
      and PI.parse_publish("保持现状") == "keep" and PI.parse_publish("发布这期（进归档、发邮件、出 X thread）") == "publish" and PI.parse_publish("publish") == "publish")
try: PI.parse_publish("发布"); bad = False
except ST.TakeError: bad = True
check("未知选项 → 报错", bad)
check("needs_publish：草稿要发；已发布不重复；旧期次（无 status）不改", PI.needs_publish({"status": "draft"}) and not PI.needs_publish({"status": "published"}) and not PI.needs_publish({}))
DD = os.path.join(_TMP, "gate_pub_data"); shutil.rmtree(DD, ignore_errors=True); os.makedirs(DD)
def fresh(d): p = os.path.join(DD, f"digest_{d['date']}.json"); io.open(p, "w", encoding="utf-8").write(json.dumps(d, ensure_ascii=False, indent=2)); return p
def run_pub(env=None, *args):
    base = {k: v for k, v in os.environ.items() if not k.startswith(("PUBLISH", "GITHUB_"))}
    OUT = os.path.join(_TMP, "gate_pub_out.txt")
    if os.path.exists(OUT): os.remove(OUT)
    r = subprocess.run([sys.executable, "scripts/publish_issue.py", "--data-dir", DD, *args], capture_output=True, text=True,
                       env={**base, "GITHUB_OUTPUT": OUT, **(env or {})})
    return r, (io.open(OUT, encoding="utf-8").read() if os.path.exists(OUT) else "")
p = fresh(digest("draft")); before = io.open(p, encoding="utf-8").read()
r, out = run_pub({"PUBLISH": "保持现状"})
check("保持现状：文件逐字节不变，published_now=false", r.returncode == 0 and io.open(p, encoding="utf-8").read() == before and "published_now=false" in out and "status=draft" in out)
r, out = run_pub({"PUBLISH": "发布这期（进归档、发邮件、出 X thread）"})
after = json.load(io.open(p, encoding="utf-8"))
check("发布：status=published + published_at（UTC Z）", r.returncode == 0 and after["status"] == "published" and re.fullmatch(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z", after.get("published_at", "")))
check("发布：其余字段逐键相等、键序不变", {k: v for k, v in after.items() if k not in ("status", "published_at")} == {k: v for k, v in json.loads(before).items() if k != "status"}
      and list(after.keys())[:list(after.keys()).index("published_at")] == list(json.loads(before).keys()))
check("发布：输出 published_now=true、status=published", "published_now=true" in out and "status=published" in out and re.search(r"^digest=.*digest_2026-10-02\.json$", out, re.M))
check("写回格式一致（ensure_ascii=False, indent=2）", "\\u" not in io.open(p, encoding="utf-8").read() and io.open(p, encoding="utf-8").read().startswith('{\n  "date"'))
mid = io.open(p, encoding="utf-8").read()
r, out = run_pub({"PUBLISH": "publish"})
check("再发一次：幂等，不改文件，published_now=false（工作流据此不重发邮件）", r.returncode == 0 and io.open(p, encoding="utf-8").read() == mid and "published_now=false" in out)
p2 = fresh(digest(None, "2026-10-03")); before2 = io.open(p2, encoding="utf-8").read()
r, out = run_pub({"PUBLISH": "publish", "PUBLISH_DATE": "2026-10-03"})
check("旧期次（无 status）发布：视为已发布、不改文件、不发邮件", r.returncode == 0 and io.open(p2, encoding="utf-8").read() == before2 and "published_now=false" in out)
r, out = run_pub({"PUBLISH": "publish", "PUBLISH_DATE": "2026-13-40"})
check("非法日期 → 退出码非 0、不抛堆栈", r.returncode != 0 and "Traceback" not in r.stderr and "真实存在" in r.stderr)
r, out = run_pub({"PUBLISH": "publish", "PUBLISH_DATE": "2026-10-03; rm -rf /"})
check("注入样式的日期 → 格式错", r.returncode != 0 and "YYYY-MM-DD" in r.stderr)
r, out = run_pub({"PUBLISH": "publish", "PUBLISH_DATE": "2026-10-02"}, "--publish")
check("--publish 等价于 PUBLISH=publish", r.returncode == 0 and "status=published" in out)

# ── 6. 审核提醒 ─────────────────────────────────────────────────
print("6. notify_review：给作者的提醒")
dr = digest("draft"); dr["my_take"] = {"zh": "<b>判断</b>&", "en": "Take <i>en</i>", "approved": False}
saved = dict(os.environ); os.environ.update({"GITHUB_SERVER_URL": "https://github.com", "GITHUB_REPOSITORY": "o/r"})
subj, body = NR.render(dr, "https://ai.example.com/")
os.environ.clear(); os.environ.update(saved)
check("主题标明待审核与日期", subj.startswith("[待审核] 一手 AI 日报 · 10月2日") and dr["headline"][:10] in subj)
check("正文有三个链接：预览 / 表单 / 改 JSON", "https://ai.example.com/digests/digest_2026-10-02.html" in body
      and "https://github.com/o/r/actions/workflows/review.yml" in body and "https://github.com/o/r/edit/main/data/digest_2026-10-02.json" in body)
check("正文带判断草稿且已转义", "&lt;b&gt;判断&lt;/b&gt;&amp;" in body and "<b>判断</b>" not in body and "Take &lt;i&gt;en&lt;/i&gt;" in body)
check("正文说明这期是草稿、未发邮件", "未发邮件" in body and "草稿" in body)
os.environ.update({"GITHUB_SERVER_URL": "https://github.com", "GITHUB_REPOSITORY": "o/r"})
subj2, body2 = NR.render(digest("draft"), "")
os.environ.clear(); os.environ.update(saved)
check("没 SITE_BASE_URL：不出预览按钮，其余照常", "预览全文" not in body2 and "审核与发布" in body2)
r = subprocess.run([sys.executable, "scripts/notify_review.py", os.path.join(DD, "digest_2026-10-02.json")], capture_output=True, text=True,
                   env={k: v for k, v in os.environ.items() if k not in ("RESEND_API_KEY", "FROM_EMAIL", "TO_EMAIL", "AUTHOR_EMAIL")})
check("缺密钥（Telegram 和邮件都没配）：退出码 0（尽力而为，不拖垮出刊）", r.returncode == 0 and "没发出去" in r.stderr)
r = subprocess.run([sys.executable, "scripts/notify_review.py", os.path.join(_TMP, "nope.json")], capture_output=True, text=True)
check("digest 读不到：退出码 0", r.returncode == 0)

# ── 7. 工作流 ───────────────────────────────────────────────────
print("7. 工作流：每日出刊的保护 + 审核提醒；review.yml 的发布步骤")
WF = {os.path.basename(f): io.open(f, encoding="utf-8").read() for f in sorted(glob.glob(".github/workflows/*.yml"))}
daily, rv = WF["daily-ai.yml"], WF["review.yml"]
check("每日出刊：第一步检查今天这期是否已存在（荷兰时区）", "TZ=Europe/Amsterdam date +%F" in daily and 'echo "skip=true" >> "$GITHUB_OUTPUT"' in daily
      and daily.index("id: guard") < daily.index("Setup Python"))
check("每日出刊：force 输入经 env 进 shell，schedule 触发时为空即不强制", "FORCE: ${{ inputs.force }}" in daily and '[ "$FORCE" != "true" ]' in daily
      and "type: boolean" in daily)
names = re.findall(r"^      - name: (.+)$", daily, re.M)
lines = daily.splitlines()
missing = []
for i, l in enumerate(lines):
    m = re.match(r"^      - name: (.+)$", l)
    if not m: continue
    nm = m.group(1)
    if nm.startswith("取回旧素材"): continue   # 在保护步骤之前：它给出要查的日期
    if nm.startswith("今天这期已存在") or nm.startswith("失败告警") or nm.startswith("提交用量记录"): continue   # 后两个本来就是 failure() / always()
    if "if: steps.guard.outputs.skip != 'true'" not in lines[i + 1]: missing.append(nm)
check(f"每日出刊：保护步骤之后的每一步都带 skip 判断（共 {len(names)} 步）", not missing and len(names) >= 9, missing)
check("失败告警保持 if: failure()", "        if: failure()\n" in daily)
check("每日出刊不再给读者发邮件，改为给作者发审核提醒", "send_email.py" not in daily and "notify_review.py" in daily and "AUTHOR_EMAIL: ${{ secrets.AUTHOR_EMAIL }}" in daily)
check("Summary 步骤带 SITE_BASE_URL（预览链接）", re.search(r"TAKE_DATE: \$\{\{ steps\.gen\.outputs\.date \}\}\n\s+SITE_BASE_URL: \$\{\{ secrets\.SITE_BASE_URL \}\}\n\s+run: python scripts/set_take\.py --show", daily) is not None)
check("每日出刊说明里写明了外部定时器与兜底", "cron-job.org" in daily and "兜底" in daily)
check("review.yml：publish 输入经 env 进 publish_issue，日期取自 set_take 的输出", "PUBLISH: ${{ inputs.publish }}" in rv and "PUBLISH_DATE: ${{ steps.take.outputs.date }}" in rv and "run: python scripts/publish_issue.py" in rv)
check("review.yml：读者邮件只在 published_now 时发，且在部署之后", "if: steps.pub.outputs.published_now == 'true'" in rv and rv.index("vercel deploy") < rv.index("send_email.py")
      and "pip install --quiet resend" in rv)
check("review.yml 不装 Chromium、不重新生成", "playwright" not in rv.lower() and "generate_brief" not in rv)
check("email-only.yml 没有放行草稿的开关（草稿会被 send_email 拒发）", "ALLOW_DRAFT_EMAIL" not in WF["email-only.yml"])

# ── 8. 文档 ────────────────────────────────────────────────────
print("8. 文档")
guide = io.open("部署指南.md", encoding="utf-8").read(); readme = io.open("README.md", encoding="utf-8").read()
check("部署指南有「草稿闸门」说明与关闭方法", "草稿闸门" in guide and "status" in guide)
check("部署指南有「出刊时间」一节：cron-job.org + workflow_dispatch 接口 + 时区 + force", "### 出刊时间" in guide and "cron-job.org" in guide
      and "/actions/workflows/daily-ai.yml/dispatches" in guide and "Europe/Amsterdam" in guide and "force" in guide and "Actions: Read and write" in guide)
check("部署指南有「审核与发布」一节，含发布字段", "### 审核与发布" in guide and "发布这期" in guide and "AUTHOR_EMAIL" in guide)
check("流水线图里读者邮件已移到发布之后", guide.index("notify_review.py") < guide.index("publish_issue.py") < guide.index("send_email.py      Resend 发读者邮件"))
check("README 文件表列出新脚本与工作流", all(f"`scripts/{n}`" in readme for n in ("issue_status.py", "publish_issue.py", "notify_review.py")) and "`.github/workflows/review.yml`" in readme)

shutil.rmtree(DD, ignore_errors=True); reset_site()
print(f"\n{ok} passed, {fail} failed")
sys.exit(1 if fail else 0)
