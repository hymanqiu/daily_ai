# -*- coding: utf-8 -*-
"""编辑台审核体验：行内标签校验、预览定位标记（表单 ↔ 预览联动）、吸顶条 / 目录 / 手机端的页面约束。

核心不变量：
  1. 速览 / 正文 / 深度解读里的 <span class='hl'> 之类标签没配对 → 那一处不保存、报错并带上字段路径；
     线上本来就有问题的不拦；别的字段（标题等）不查；
  2. 预览里的 data-desk 标记只存在于预览副本：正式建站的输出一个字节都没变，推送出去的 digest 里也没有 _desk；
  3. 删掉专题 / 条目之后，标记换算回线上版本的路径（表单里的字段路径用的就是它）；某一层数量对不上就不标；
  4. 保存接口回包带 error_paths，预览带标记；
  5. 页面：状态条 / 目录吸顶，切语言、重画表单靠锚点回到原位，手机端顶栏收成一行、输入框 16px。
全部离线：远端是临时目录里的裸仓库，绝不碰真实仓库。
"""

# ── 路径自举 ──
import os, sys, tempfile
_HERE = os.path.dirname(os.path.abspath(__file__))
_ROOT = os.path.dirname(_HERE)
sys.path.insert(0, os.path.join(_ROOT, "scripts"))
os.chdir(_ROOT)
_TMP = os.path.join(tempfile.gettempdir(), "daily_ai_tests", "desk_review_ux")
import io, re, json, copy, shutil, secrets, threading, subprocess, http.client
shutil.rmtree(_TMP, ignore_errors=True)
os.makedirs(_TMP)
ORIGIN, WORK, OTHER = (os.path.join(_TMP, n) for n in ("origin.git", "work", "other"))
os.environ["DESK_REPO"] = WORK
os.environ["DESK_DIR"] = os.path.join(_TMP, "desk")
os.environ["DESK_AUTH_FILE"] = os.path.join(_TMP, "admin_auth.json")
os.environ["SITE_DIR"] = os.path.join(_TMP, "site")
os.environ["DESK_ENV_FILE"] = os.path.join(_TMP, "test.env")
os.environ["YOUTUBE_CACHE_PATH"] = os.path.join(_TMP, "yt_cache_test.json")
os.environ.pop("SITE_BASE_URL", None); os.environ.pop("SUBSCRIBE_URL", None)

import desk_issues as DI
import desk_auth as DA
import desk_page
import build_site as BS
import admin as A

ok = fail = 0
def check(name, cond, extra=""):
    global ok, fail
    if cond: ok += 1; print(f"  ✓ {name}")
    else:    fail += 1; print(f"  ✗ {name}  {extra}")

def git(cwd, *args):
    r = subprocess.run(["git", "-C", cwd, *args], capture_output=True, text=True)
    assert r.returncode == 0, (args, r.stderr)
    return r.stdout.strip()

D = "2026-10-02"
SRC = json.load(io.open(os.path.join(_ROOT, "data", "digest_2026-10-02.json"), encoding="utf-8"))
issue = copy.deepcopy(SRC); issue.update(date=D, status="draft")
issue.pop("published_at", None)
issue["my_take"] = {"zh": "我的判断。", "en": "My take.", "approved": True}

print("1. 行内标签配对")
P = DI.markup_problem
GOOD = ["", "没有标签的一句话", "<span class='hl'>高亮</span>后面是普通字", '<span class="term">术语</span>', "<span class='hl-d'>红</span>",
        "<b>粗</b><i>斜</i><strong>x</strong><em>y</em>", "<span class='hl'>里面<b>粗</b>也行</span>",
        "如果 a<b 那么 c，3 < 5，x<10B", None]
check("正确的写法都放行（单 / 双引号、粗斜体、嵌套、普通的小于号）", all(P(t) == "" for t in GOOD), [t for t in GOOD if P(t)])
check("少一个 </span> → 说明高亮会延续到段尾", "没有用 </span> 收尾" in P("<span class='hl'>OpenAI 推出 Dot；后面的字") and "段尾" in P("<span class='hl'>x"))
check("多一个 </span> → 说明前面没有开头", "多了一个 </span>" in P("OpenAI</span> 推出"))
check("交叉嵌套 → 对不上", "对不上" in P("<span class='hl'>a<b>b</span></b>"))
check("class 不在白名单 → 不认识的标签", "不认识的标签" in P("<span class='foo'>x</span>"))
check("别的标签（script / div）→ 不认识的标签", "不认识的标签" in P("x <script>alert(1)</script>") and "不认识的标签" in P("<div>x</div>"))
check("写了一半的 <span class='hl' → 拦住", "不认识的标签" in P("<span class='hl' OpenAI</span>"))
check("每种问题的说明都是人话，不为空", all(P(t) for t in ("<span class='hl'>x", "x</span>", "<span class='foo'>x</span>", "<b>x")))

print("2. make_draft：没配对的字段不保存，其余照存")
base = copy.deepcopy(issue)
blob = "0" * 40
tl = DI.get_field(base, "tldr")
check("前提：样本里的速览带 span 标签", "<span" in tl and "</span>" in tl)
broken_tl = tl.replace("</span>", "", 1)
errs, paths = [], {}
d = DI.make_draft(base, blob, {"set": {"tldr": broken_tl, "headline": "改过的大标题"}}, errors=errs, error_paths=paths)
check("速览少了 </span>：不保存、报错、带字段路径", "tldr" not in d["set"] and len(errs) == 1 and list(paths) == ["tldr"], (errs, paths))
check("完整说明带位置（速览），字段下面的短说明不重复位置", errs[0].startswith("速览") and "没有保存" in errs[0] and not paths["tldr"].startswith("速览") and "段尾" in paths["tldr"])
check("同一次提交里别的字段照常保存", d["set"].get("headline", {}).get("after") == "改过的大标题")
errs, paths = [], {}
d = DI.make_draft(base, blob, {"set": {"tldr": tl + "（补一句）"}}, errors=errs, error_paths=paths)
check("改好之后正常保存、没有错误", "tldr" in d["set"] and not errs and not paths)
for path, text in (("themes.0.items.0.summary", "<span class='hl'>没收尾"), ("themes.0.analysis", "多了</span>"),
                   ("tldr_en", "<span class='hl'>unclosed"), ("themes.0.items.0.summary_en", "x <script>")):
    errs, paths = [], {}
    d = DI.make_draft(base, blob, {"set": {path: text}}, errors=errs, error_paths=paths)
    check(f"{path} 同样检查", path not in d["set"] and list(paths) == [path], (errs, paths))
errs, paths = [], {}
d = DI.make_draft(base, blob, {"set": {"themes.0.title": "<script>标题里的尖括号</script>", "headline": "a <b 大标题", "themes.0.lead": "<span class='hl'>导语"}},
                  errors=errs, error_paths=paths)
check("标题 / 导语不走行内标签渲染（网页上是纯文字），不查", not errs and len(d["set"]) == 3, (errs, d["set"].keys()))
try:
    DI.make_draft(base, blob, {"set": {"tldr": broken_tl}})
    check("不传 errors（翻译等内部调用）：直接抛错", False)
except DI.DeskError as e:
    check("不传 errors（翻译等内部调用）：直接抛错", "收尾" in str(e))
check("不传 error_paths 也能用（向后兼容）", DI.make_draft(base, blob, {"set": {"tldr": broken_tl}}, errors=[])["set"] == {})
old_broken = copy.deepcopy(base); old_broken["tldr"] = "<span class='hl'>线上本来就没收尾"
errs, paths = [], {}
d = DI.make_draft(old_broken, blob, {"set": {"tldr": "<span class='hl'>改了别的字，仍然没收尾"}}, errors=errs, error_paths=paths)
check("线上版本本来就有问题的字段：不拦（不是这次改出来的）", "tldr" in d["set"] and not errs)
errs, paths = [], {}
DI.make_draft(base, blob, {"set": {"themes.0.items.0.url": "ftp://x"}}, errors=errs, error_paths=paths)
check("链接填错也带上字段路径", list(paths) == ["themes.0.items.0.url"] and "http" in paths["themes.0.items.0.url"])

print("3. 预览标记：只在预览副本里，正式页面逐字节不变")
slug = BS.digest_path_for(D, base.get("edition", ""))
def render(digest, lang="zh"): return BS.render_page(digest, slug, lang, site_base=None, has_other=False)
plain = render(base)
check("正式渲染里没有 data-desk", "data-desk" not in plain and "_desk" not in plain)
ann0 = DI.annotate_preview(base, base, {})
marked0 = render(ann0)
paths0 = re.findall(r'data-desk="([^"]*)"', marked0)
n_items = sum(1 for t in base["themes"] for it in t["items"] if it.get("title"))
check("没删东西：去掉标记就和正式渲染完全一样", re.sub(r' data-desk="[^"]*"', "", marked0) == plain)
check("标题 / 副标题 / 速览 / 我的判断都有标记", {"headline", "subhead", "tldr", "take"} <= set(paths0), paths0[:6])
check("每个条目的 标题 / 正文 都有标记，数量等于渲染出来的条目数",
      all(sum(bool(re.fullmatch(r"themes\.\d+\.items\.\d+\." + k, x)) for x in paths0) == n_items for k in ("title", "summary")), (n_items, paths0[:8]))
check("专题有 标题 / emoji 的标记", all(f"themes.0.{k}" in paths0 for k in ("title", "emoji")))
check("关键词和观察清单也有标记", all(f"keywords.{i}.term" in paths0 for i in range(len(base["keywords"]))) and all(f"watchlist.{i}" in paths0 for i in range(len(base["watchlist"]))))
check("标记里的路径都是表单能改的字段（或段落）路径", all(any(p.fullmatch(x) for p in DI.SET_PATTERNS) or x in ("take",) for x in paths0), [x for x in paths0 if not any(p.fullmatch(x) for p in DI.SET_PATTERNS) and x != "take"])
check("英文页同样带标记，路径还是中文版路径（表单自己换成 _en）", set(re.findall(r'data-desk="([^"]*)"', render(DI.annotate_preview(base, base, {}), "en"))) >= {"headline", "tldr", "themes.0.title"})
check("没有改动原来的 digest", "_desk" not in json.dumps(base) and "_desk_watch" not in json.dumps(base))

draft_rm = DI.make_draft(base, blob, {"remove": ["themes.0.items.0", "themes.1", "watchlist.0", "keywords.0"]})
applied, _, _ = DI.apply_draft(base, draft_rm)
check("推送要提交的 digest 里没有 _desk（标记只打在预览副本上）", "_desk" not in DI.serialize(applied, "") and "_desk" not in json.dumps(applied))
ann = DI.annotate_preview(applied, base, draft_rm)
marked = render(ann); paths1 = re.findall(r'data-desk="([^"]*)"', marked)
check("删掉之后：去掉标记就和直接渲染删后的版本完全一样", re.sub(r' data-desk="[^"]*"', "", marked) == render(applied))
check("被删的条目 / 专题 / 关键词 / 观察行没有标记", not any(p.startswith(x) for p in paths1 for x in ("themes.0.items.0.", "themes.1.", "keywords.0.")) and "watchlist.0" not in paths1)
check("剩下的条目换算回线上下标（原来的第 2 条现在是第 1 个，标记仍是 items.1）",
      len(base["themes"][0]["items"]) < 2 or "themes.0.items.1.summary" in paths1)
check("后面的专题换算回线上下标（原来的第 3 个专题，标记仍是 themes.2）", len(base["themes"]) < 3 or "themes.2.title" in paths1)
check("观察清单：后面的行标记仍是线上下标", len(base["watchlist"]) < 2 or "watchlist.1" in paths1)
lonely = copy.deepcopy(applied); lonely["themes"] = lonely["themes"][:-1]
a2 = DI.annotate_preview(lonely, base, draft_rm)
check("某一层数量对不上（线上结构变了）：不标这一层，不标错", all("_desk" not in t for t in a2["themes"]) and a2.get("_desk") == "")
check("有冲突时前端传空草稿：按线上版本原样标", re.findall(r'data-desk="([^"]*)"', render(DI.annotate_preview(base, base, {}))) == paths0)

print("4. 保存接口：回包带 error_paths，预览带标记")
subprocess.run(["git", "init", "-q", "--bare", ORIGIN], check=True)
git(ORIGIN, "symbolic-ref", "HEAD", "refs/heads/main")
subprocess.run(["git", "init", "-q", OTHER], check=True)
git(OTHER, "config", "user.name", "CI Bot"); git(OTHER, "config", "user.email", "ci@example.invalid")
git(OTHER, "checkout", "-q", "-b", "main")
os.makedirs(os.path.join(OTHER, "data"))
io.open(os.path.join(OTHER, "data", f"digest_{D}.json"), "w", encoding="utf-8").write(json.dumps(issue, ensure_ascii=False, indent=2) + "\n")
git(OTHER, "add", "-A"); git(OTHER, "commit", "-q", "-m", "seed")
git(OTHER, "remote", "add", "origin", ORIGIN); git(OTHER, "push", "-q", "origin", "main")
subprocess.run(["git", "clone", "-q", ORIGIN, WORK], check=True)
git(WORK, "config", "user.name", "Author"); git(WORK, "config", "user.email", "author@example.invalid")

PW = secrets.token_urlsafe(12)
DA.save_auth(DA.hash_password(PW, iters=1000))
server = A.make_server("127.0.0.1", 0, DA.load_auth())
PORT = server.server_address[1]
threading.Thread(target=server.serve_forever, daemon=True).start()
def req(method, path, body=None, cookie=None, raw=False):
    conn = http.client.HTTPConnection("127.0.0.1", PORT, timeout=120)
    headers = {"Host": f"127.0.0.1:{PORT}"}
    if cookie: headers["Cookie"] = cookie
    data = None
    if method == "POST":
        data = json.dumps(body if body is not None else {}).encode("utf-8"); headers["Content-Type"] = "application/json"
    conn.request(method, path, body=data, headers=headers)
    r = conn.getresponse(); b = r.read(); conn.close()
    if raw: return r.status, dict(r.getheaders()), b
    try: j = json.loads(b.decode("utf-8"))
    except ValueError: j = None
    return r.status, dict(r.getheaders()), j
st, hd, _ = req("POST", "/api/login", {"password": PW})
COOKIE = hd["Set-Cookie"].split(";")[0]
DI.fetch()
st, _, j = req("POST", "/api/issue/draft", {"date": D, "set": {"tldr": broken_tl, "headline": "接口测试的大标题"}, "remove": [], "take": None, "lang": "zh"}, cookie=COOKIE)
check("没配对：回包 errors / error_paths 都有，其余改动照存", st == 200 and len(j["errors"]) == 1 and list(j["error_paths"]) == ["tldr"] and j["changes"] == 1, (st, j and j.get("errors")))
check("预览带 data-desk 标记", 'data-desk="tldr"' in j["html"] and 'data-desk="themes.0.items.0.summary"' in j["html"])
check("坏的速览没有存进去，预览里仍是线上那一版（高亮没有吞掉后面）",
      j["html"].count("<span class=\"hl\">") == tl.count("<span class='hl'>") and j["html"].count("<span class=\"hl\">") >= 1)
check("X thread / 小红书 的素材用真实内容，不带标记", "_desk" not in json.dumps(j["x"]) and "_desk" not in json.dumps(j["xhs"]))
st, _, j = req("POST", "/api/issue/draft", {"date": D, "set": {}, "remove": ["themes.0.items.0"], "take": None, "lang": "zh"}, cookie=COOKIE)
check("删一条后接口回包的标记换算回线上下标", st == 200 and 'data-desk="themes.0.items.0.summary"' not in j["html"] and not j["error_paths"]
      and (len(base["themes"][0]["items"]) < 2 or 'data-desk="themes.0.items.1.summary"' in j["html"]))
st, _, j = req("POST", "/api/issue/draft", {"date": D, "set": {"themes.0.items.0.url": "javascript:1"}, "remove": [], "take": None, "lang": "zh"}, cookie=COOKIE)
check("链接填错：error_paths 也有", list(j["error_paths"]) == ["themes.0.items.0.url"])
st, _, page = req("GET", "/", cookie=COOKIE, raw=True)
page = page.decode("utf-8")
server.shutdown(); server.server_close()

print("4b. 推送前服务端再查一遍（旧草稿 / 直接调接口也绕不过去）")
DI.fetch()
tip0 = git(ORIGIN, "rev-parse", "main")
stale = DI.make_draft(base, blob, {"set": {"headline": "旧草稿里的大标题"}})
stale["set"]["tldr"] = {"before": tl, "after": broken_tl, "where": "速览"}      # 升级前存下的、没配对的改动
DI.save_draft(D, stale)
fired = []
try:
    DI.push_issue(D, publish=False, trigger=lambda *a: fired.append(a) or (True, ""))
    check("草稿里有没配对的标签：推送被拒绝", False)
except DI.DeskError as e:
    check("草稿里有没配对的标签：推送被拒绝，说明是哪一处", "没配对" in str(e) and "速览" in str(e) and "收尾" in str(e), str(e))
check("被拒之后：远端没变、没触发工作流、草稿还在", git(ORIGIN, "rev-parse", "main") == tip0 and not fired and DI.load_draft(D) is not None)
check("markup_problems：线上本来就坏的不算这次的；没有 where 时退回路径",
      DI.markup_problems({"set": {"tldr": {"before": "<span class='hl'>坏", "after": "<span class='hl'>仍坏"}}}) == []
      and DI.markup_problems({"set": {"tldr": {"before": "好", "after": "<b>坏"}}})[0].startswith("tldr："))
DI.clear_draft(D)
good = DI.make_draft(base, blob, {"set": {"headline": "配对没问题的大标题"}})
DI.save_draft(D, good)
res = DI.push_issue(D, publish=False, trigger=lambda *a: (True, ""))
check("没有问题的草稿照常推送", res["pushed"] and git(ORIGIN, "rev-parse", "main") != tip0)

print("5. 页面：吸顶条 / 目录 / 联动 / 手机端")
H = desk_page.DESK_HTML
css = H[H.index("<style>"):H.index("</style>")]
js = H.split("<script>", 1)[1].rsplit("</script>", 1)[0]
# 2026-10-26 改版：状态 / 阻塞问题 / 目录 / 检查独立成左边一栏（桌面上不随表单滚走），窄屏下这一栏吸在顶栏下面
check("状态、阻塞问题、目录在独立的左栏里（不会滚出视野）", re.search(r"#side \{[^}]*overflow: auto", css) is not None
      and H.index('id="side"') < H.index('id="bar"') < H.index('id="toc"') < H.index('id="left"') and 'id="alerts"' in H and 'id="checks"' in H)
check("滚动定位按改稿栏顶部算（目录不在改稿栏里，不再加它的高度）", "$('left').getBoundingClientRect().top;" in js and "$('side').offsetHeight" in js)
check("目录：每段一个按钮，带警告 / 改动 / 没保存的数量", all(t in js for t in ("function renderToc()", "data-toc", "bd err", "bd warn", "bd edit", "有数字要核对")))
check("目录跟着滚动高亮当前段", "function spy()" in js and "addEventListener('scroll', spyLater)" in js)
check("阻塞问题常驻吸顶条：线上已更新 / 冲突 / 没保存 / 英文没跟上 / 推送结果", all(t in js for t in ("线上已更新", "处冲突", "处没保存", "处英文没跟上", "推送结果")))
check("推送已成功但没能触发工作流时，不写「推送失败」（改成「推送有问题」）", "推送有问题" in js and "'推送失败'" not in js)
check("没存上的字段在字段下面标红并写原因", "function markFieldErrors()" in js and "LAST.error_paths" in js and ".f.bad" in css and ".ferr" in css)
check("有字段没存上时，状态文字不再说「与线上版本一致」", "处没能保存（见下方说明）" in js)
check("聚焦输入框 → 预览描边并滚到眼前（已在视野里就不动）", "addEventListener('focusin'" in js and "function markPreview(" in js and "function revealIn(" in js and "r.top >= 56" in js)
check("点预览里的文字 → 跳到对应输入框；链接照常打开、正在选字不跳", "function onPreviewClick(" in js and "closest('a[href]')" in js and "getSelection" in js and "function gotoField(" in js)
check("手机上跳转不聚焦（免得弹键盘）；字段在当前语言没有输入框时落到卡片 / 专题", "if (!isMobile()) el.focus" in js and "lastIndexOf('.')" in js)
check("预览里的标记样式在页面里注入，不依赖外部资源", "PV_CSS" in js and "[data-desk]:hover" in js and "desk-style" in js and not re.search(r"(src|href)=[\"']https?://", H))
check("切语言 / 刷新 / 删除后用锚点回到原位，不再跳回顶部", "formAnchor()" in js and "restoreFormAnchor(" in js and "render(); $('left').scrollTop = 0;" not in js
      and "const y = $('left').scrollTop" not in js)
check("切语言时预览也回到同一处（整页重载前记位置）；不要求保持就清掉，不留到下一次", "PV_KEEP = keep ? pvAnchor() : null" in js and "sync({full: true, keep: true})" in js)
check("恢复位置时锚点不存在（英文版没有「链接」框之类）：退到所在的卡片 / 专题", "id = id.slice(0, id.lastIndexOf('.'))" in js)
check("预览自动滚动：比视野还高的长段落露出一部分就不动，免得反复拉回", "const tall = r.height > vh - 120" in js and "r.top < vh - 24 && r.bottom > 56" in js)
check("换一期回到顶部，同一期重载（推送后）保持位置", "const same = j.date === DATE" in js and "keep: same" in js)
check("每个字段、卡片、区段都有锚点 id", all(t in H for t in ('id="sec-head"', 'id="sec-take"', 'id="sec-t${i}"', 'id="sec-kw"', 'id="sec-wl"', 'data-anchor="${path}"', 'data-anchor="${ip}"')))
mobile = css[css.index("@media (max-width: 900px)"):]
check("手机端：顶栏收成一行并吸顶，整页滚动，状态条吸在顶栏下面", all(t in mobile for t in ("header { position: sticky", "flex-wrap: nowrap", "#left { overflow: visible", "top: var(--hdr-h")))
check("手机端：选期、状态和发布 / 推送排前面；数据 / 订阅频道 / 退出在最上面横排的导航条里", "header > * { flex: none; order: 10; }" in mobile
      and ".issuebox { order: 1; }" in mobile and "#badge { order: 2; }" in mobile and "#btnPublish { order: 3; }" in mobile and ".rail { flex-direction: row" in mobile)
check("手机端：输入框 16px（iOS 聚焦不再自动放大页面）、按钮点按区域放大", "select, input[type=text], textarea { font-size: 16px; }" in mobile and "min-height: 38px" in mobile)
check("手机端：目录一行横滑，不撑出横向滚动条；左栏吸在顶栏下面", "#toc { flex-direction: row; overflow-x: auto;" in mobile and "#side { position: sticky; top: var(--hdr-h" in mobile)
check("原有的推送保护没动：版本过期 / 冲突 / 没存上时按钮不可用", "const blocked = busy || STALE || (LAST.conflicts || []).length > 0 || (LAST.errors || []).length > 0;" in js)
if shutil.which("node"):
    f = os.path.join(_TMP, "page.js"); io.open(f, "w", encoding="utf-8").write(js)
    r = subprocess.run(["node", "--check", f], capture_output=True, text=True)
    check("页面脚本语法正确（node --check）", r.returncode == 0, r.stderr[:300])
else:
    print("  - 没有 node，跳过脚本语法检查")

print("6. 仓库设置 / 文档")
src = io.open("scripts/build_site.py", encoding="utf-8").read()
check("build_site 只在 digest 里有 _desk 时才输出 data-desk", "def dk(node, key=\"\")" in src and "if base is None:" in src)
guide = io.open("部署指南.md", encoding="utf-8").read()
check("部署指南：吸顶条与目录、点预览跳到输入框、标签没配对会拦", "目录" in guide and "点预览" in guide and "没配对" in guide)

shutil.rmtree(_TMP, ignore_errors=True)
print(f"\n{ok} passed, {fail} failed")
sys.exit(1 if fail else 0)
