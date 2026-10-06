# -*- coding: utf-8 -*-
"""编辑台里的小红书视图：scripts/desk_issues.py（xhs_*）+ scripts/admin.py（/api/xhs/*）+ 页面。

核心不变量：
  1. 保存草稿的回包里带小红书文字素材，且和命令行 build_xhs.py 是同一个函数的结果；
  2. 「我的判断」批准前后：正文 / 卡片内容跟着变，内容指纹（key）也跟着变；
  3. 出图按内容指纹缓存：内容不变再点是复用；内容变了出新版并清掉旧版；
  4. 取图 / 打包接口要登录；文件名、版本号、日期不合格一律拒绝（不能借它读到别的文件）；
  5. 「在访达里打开」只打开这一版图片所在的目录。
全部离线：远端是临时目录里的裸仓库，绝不碰真实仓库。出图需要 playwright，没装时跳过那几条。
"""

# ── 路径自举 ──
import os, sys, tempfile
_HERE = os.path.dirname(os.path.abspath(__file__))
_ROOT = os.path.dirname(_HERE)
sys.path.insert(0, os.path.join(_ROOT, "scripts"))
os.chdir(_ROOT)
_TMP = os.path.join(tempfile.gettempdir(), "daily_ai_tests", "desk_xhs")
import io, re, json, copy, shutil, secrets, threading, subprocess, http.client, zipfile
shutil.rmtree(_TMP, ignore_errors=True)
os.makedirs(_TMP)
ORIGIN, WORK, OTHER = (os.path.join(_TMP, n) for n in ("origin.git", "work", "other"))
os.environ["DESK_REPO"] = WORK
os.environ["DESK_DIR"] = os.path.join(_TMP, "desk")
os.environ["DESK_AUTH_FILE"] = os.path.join(_TMP, "admin_auth.json")
os.environ["SITE_DIR"] = os.path.join(_TMP, "site")
os.environ["YOUTUBE_CACHE_PATH"] = os.path.join(_TMP, "yt_cache_test.json")

import desk_issues as DI
import desk_auth as DA
import desk_page
import build_xhs as BX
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
issue["my_take"] = {"zh": "AI 起草的中文判断。", "en": "AI drafted take.", "approved": False}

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

print("1. 文字素材：与命令行同一个函数")
base, blob, _ = DI.read_base(D)
pack = DI.xhs_pack(base)
check("回包结构", {"title", "body", "tags", "warns", "draft", "take_ok", "draft_take", "cards", "key"} <= pack.keys())
check("和 build_xhs.build_pack 一模一样", pack == BX.build_pack(base))
check("回包里有标题备选，第一条是默认标题", pack["titles"] and pack["titles"][0]["text"] == pack["title"] and all(x["len"] <= 20 for x in pack["titles"]))
check("草稿期次：标出 draft、判断未批准", pack["draft"] is True and pack["take_ok"] is False and pack["draft_take"] == "AI 起草的中文判断。")
check("未批准的判断不在正文里", "AI 起草的中文判断" not in pack["body"])
check("卡片清单：封面第一、收尾最后", pack["cards"][0]["kind"] == "cover" and pack["cards"][-1]["kind"] == "outro")
check("指纹是 12 位十六进制", re.fullmatch(r"[0-9a-f]{12}", pack["key"]) is not None)
approved = DI.apply_draft(base, DI.make_draft(base, blob, {"take": {"zh": "批准后的判断。", "en": "x", "approved": True}}))[0]
pack2 = DI.xhs_pack(approved)
check("批准后：正文有判断、多一张判断卡、指纹变了",
      "批准后的判断。" in pack2["body"] and pack2["take_ok"] and len(pack2["cards"]) == len(pack["cards"]) + 1 and pack2["key"] != pack["key"])
check("同样内容指纹不变", DI.xhs_pack(copy.deepcopy(base))["key"] == pack["key"])
edited = DI.apply_draft(base, DI.make_draft(base, blob, {"set": {"themes.0.title": "改过的专题名"}}))[0]
check("改专题名：标题、指纹都跟着变", "改过的专题名" in DI.xhs_pack(edited)["title"] and DI.xhs_pack(edited)["key"] != pack["key"])
broken = DI.xhs_pack({"date": "x", "themes": "不是列表"})
check("素材不成立（没有专题）：只回告警，没有指纹和卡片，不抛异常",
      broken["key"] == "" and broken["cards"] == [] and "没有专题" in broken["warns"][0] and broken["title"] == "")
try:
    DI.render_xhs(D, {"date": D, "themes": []})
    check("没有专题：拒绝出图", False)
except DI.DeskError:
    check("没有专题：拒绝出图", True)

print("2. 路径与文件名校验")
def raises(fn, needle=""):
    try: fn()
    except DI.DeskError as e: return needle in str(e)
    return False
check("版本号不合法 → 拒绝", all(raises(lambda k=k: DI._xhs_dir(D, k)) for k in ("", "../x", "ZZZZZZZZZZZZ", "abc", "a" * 13, None)))
check("日期不合法 → 拒绝", raises(lambda: DI._xhs_dir("../etc", "0" * 12)))
check("卡片名不合法 → 拒绝", all(raises(lambda n=n: DI.xhs_card_path(D, "0" * 12, n))
                         for n in ("../../x.png", "01_cover.png/../../a", "meta.json", "", "01_evil.png", None)))
check("没生成过的图 → 说明", raises(lambda: DI.xhs_card_path(D, "0" * 12, "01_cover.png"), "还没生成"))
check("没图时打包 / 开文件夹 → 说明", raises(lambda: DI.xhs_zip(D, "0" * 12), "还没有") and raises(lambda: DI.xhs_folder(D, "0" * 12), "还没有"))

print("3. 后台接口")
PW = secrets.token_urlsafe(12)
DA.save_auth(DA.hash_password(PW, iters=1000))
opened = []
A.subprocess = type("S", (), {"run": staticmethod(lambda cmd, **kw: opened.append(cmd)), "PIPE": subprocess.PIPE,
                              "CalledProcessError": subprocess.CalledProcessError, "TimeoutExpired": subprocess.TimeoutExpired,
                              "Popen": subprocess.Popen, "DEVNULL": subprocess.DEVNULL, "STDOUT": subprocess.STDOUT})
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

for m, p, b in [("POST", "/api/xhs/render", {"date": D}), ("POST", "/api/xhs/reveal", {"date": D, "key": "0" * 12}),
                ("GET", f"/api/xhs/card?date={D}&key={'0' * 12}&name=01_cover.png", None), ("GET", f"/api/xhs/zip?date={D}&key={'0' * 12}", None)]:
    check(f"{m} {p.split('?')[0]} 未登录 → 401", req(m, p, b)[0] == 401)
st, hd, _ = req("POST", "/api/login", {"password": PW})
COOKIE = hd["Set-Cookie"].split(";")[0]
st, _, page = req("GET", "/", cookie=COOKIE, raw=True)
page = page.decode("utf-8")
check("文字区和图片区分开重绘（保存时不重复下载整组图）", "setHtml($('xhs_t')" in page and "setHtml($('xhs_i')" in page and "el._html !== html" in page)
check("复制图片不另发请求（用已加载的 img 画 canvas）", "toBlob" in page and "fetch(xq" not in page)
_js = page.split("<script>", 1)[1].rsplit("</script>", 1)[0]
_seen = {}
for _ln, _l in enumerate(_js.split("\n"), 1):
    _m = re.match(r"^(?:async\s+)?function\s+(\w+)", _l)
    _names = [_m.group(1)] if _m else []
    _m = re.match(r"^(?:let|const|var)\s+(.+?);?\s*(?://.*)?$", _l)
    if _m:
        _names += [mm.group(1) for mm in (re.match(r"^\s*(\w+)\s*(=|$)", pc) for pc in _m.group(1).split(",")) if mm]
    for _n in _names: _seen.setdefault(_n, []).append(_ln)
check("页面脚本里没有重复声明的顶层名字（别的功能合并进来时撞名会让整页打不开）",
      not {k: v for k, v in _seen.items() if len(v) > 1}, {k: v for k, v in _seen.items() if len(v) > 1})
check("首页有小红书视图和接口", st == 200 and 'id="view_xhs"' in page and 'id="xhsv"' in page and "/api/xhs/render" in page and "data-xcopy" in page)

st, _, j = req("POST", "/api/issue/draft", {"date": D, "set": {}, "remove": [], "take": None, "lang": "zh"}, cookie=COOKIE)
check("保存草稿的回包带 xhs，且与直接算的一致", st == 200 and j["xhs"] == DI.xhs_pack(base), j.get("xhs", {}).get("warns") if j else "")
st, _, j2 = req("POST", "/api/issue/draft", {"date": D, "set": {}, "remove": [], "take": {"zh": "批准后的判断。", "en": "x", "approved": True}, "lang": "en"}, cookie=COOKIE)
check("批准判断后回包跟着变；English 切换不影响小红书", j2["xhs"]["take_ok"] and "批准后的判断。" in j2["xhs"]["body"] and j2["xhs"]["key"] != j["xhs"]["key"])
req("POST", "/api/issue/draft", {"date": D, "set": {}, "remove": [], "take": None, "lang": "zh"}, cookie=COOKIE)

st, _, j = req("POST", "/api/xhs/render", {"date": "../x"}, cookie=COOKIE)
check("坏日期 → 400", st == 400)
for q in (f"date={D}&key=../../x&name=01_cover.png", f"date={D}&key={'0' * 12}&name=../../../etc/passwd", f"date={D}&key={'0' * 12}&name=01_cover.png", "date=&key=&name="):
    check(f"取图被拒绝：{q[:48]}", req("GET", "/api/xhs/card?" + q, cookie=COOKIE)[0] == 400)
check("没图时打包 → 400", req("GET", f"/api/xhs/zip?date={D}&key={'0' * 12}", cookie=COOKIE)[0] == 400)

print("4. 真实出图（没装 playwright / 浏览器时跳过）")
try:
    from playwright.sync_api import sync_playwright
    with sync_playwright() as _p:
        try: _b = _p.chromium.launch()
        except Exception: _b = _p.chromium.launch(channel="chrome")
        _b.close()
    can = True
except Exception as e:
    can = False
    print(f"  - 跳过：{type(e).__name__}")
if can:
    # 页面脚本真的能跑：没有脚本报错、小红书区域有内容、三个视图能来回切（单元测试看不出脚本一加载就报错）
    from playwright.sync_api import sync_playwright as _sp2
    with _sp2() as _p2:
        try: _br2 = _p2.chromium.launch()
        except Exception: _br2 = _p2.chromium.launch(channel="chrome")
        _ctx = _br2.new_context(viewport={"width": 1400, "height": 900}, permissions=["clipboard-read", "clipboard-write"])
        _ctx.add_cookies([{"name": COOKIE.split("=", 1)[0], "value": COOKIE.split("=", 1)[1], "url": f"http://127.0.0.1:{PORT}"}])
        _pg = _ctx.new_page(); _errs = []
        _pg.on("pageerror", lambda e: _errs.append(str(e)))
        _pg.goto(f"http://127.0.0.1:{PORT}/")
        try: _pg.wait_for_selector("#xhs_t .tw", state="attached", timeout=15000); _loaded = True
        except Exception: _loaded = False
        check("页面脚本无报错，小红书区域有内容", _loaded and not _errs, _errs)
        _vis = lambda: _pg.evaluate("['pv','xv','xhsv'].filter(i=>!document.getElementById(i).hidden)")
        _seq = []
        for _b in ("view_x", "view_xhs", "view_web"): _pg.click("#" + _b); _seq.append(_vis())
        check("网页 / X thread / 小红书三个视图能来回切", _seq == [["xv"], ["xhsv"], ["pv"]], _seq)
        check("切视图不报错", not _errs, _errs)
        _pg.click("#view_xhs")
        _alts = _pg.evaluate("[...document.querySelectorAll('#xhs_t [data-xtitle]')].length")
        _expect = pack["titles"][1]["text"] if len(pack["titles"]) > 1 else None
        if _expect:
            _pg.click("#xhs_t [data-xtitle]"); _pg.wait_for_timeout(300)
            check("界面上有标题备选，点一条复制的就是那一条", _alts == len(pack["titles"]) - 1 and _pg.evaluate("navigator.clipboard.readText()") == _expect,
                  (_alts, _expect))
        else:
            check("没有备选时界面不出这一块", _alts == 0)
        check("点备选不报错", not _errs, _errs)
        _br2.close()
    req("POST", "/api/issue/discard", {"date": D}, cookie=COOKIE)
    check("没有本机草稿时也能直接出图", DI.load_draft(D) is None and req("POST", "/api/xhs/render", {"date": D}, cookie=COOKIE)[0] == 200)
    shutil.rmtree(os.path.join(os.environ["DESK_DIR"], "xhs"), ignore_errors=True)
    st, _, r1 = req("POST", "/api/xhs/render", {"date": D}, cookie=COOKIE)
    key1 = r1.get("key")
    check("出图：返回指纹和卡片清单，与文字素材一致", st == 200 and key1 == pack["key"] and r1["cards"] == [c["name"] for c in pack["cards"]] and r1["cached"] is False, r1)
    st, hd, png = req("GET", f"/api/xhs/card?date={D}&key={key1}&name={r1['cards'][0]}", cookie=COOKIE, raw=True)
    check("取图：是 PNG，不缓存，不被浏览器猜类型", st == 200 and png[:8] == b"\x89PNG\r\n\x1a\n" and hd.get("Content-Type") == "image/png"
          and hd.get("Cache-Control") == "no-store" and hd.get("X-Content-Type-Options") == "nosniff", hd)
    st, _, r2 = req("POST", "/api/xhs/render", {"date": D}, cookie=COOKIE)
    check("内容没变再点：复用，不重出", r2["cached"] is True and r2["key"] == key1)
    st, hd, zb = req("GET", f"/api/xhs/zip?date={D}&key={key1}", cookie=COOKIE, raw=True)
    z = zipfile.ZipFile(io.BytesIO(zb))
    check("打包：全部卡片按顺序在里面，且是 zip 附件", st == 200 and z.namelist() == r1["cards"] and "attachment" in hd.get("Content-Disposition", "")
          and hd.get("Content-Type") == "application/zip")
    check("zip 里的图是完整的 PNG", all(z.read(n)[:4] == b"\x89PNG" for n in z.namelist()))
    st, _, rv = req("POST", "/api/xhs/reveal", {"date": D, "key": key1}, cookie=COOKIE)
    if sys.platform == "darwin":
        check("在访达里打开：只 open 这一版的目录", st == 200 and opened == [["open", os.path.join(os.environ["DESK_DIR"], "xhs", D, key1)]], (st, rv, opened))
    else:
        check("非 macOS：说明图片在哪，不乱开", st == 400 and key1 in rv["error"])
    st, _, _ = req("POST", "/api/xhs/reveal", {"date": D, "key": "f" * 12}, cookie=COOKIE)
    check("在访达里打开：没生成过的版本 → 400", st == 400)
    # 内容变了：出新版，旧版清掉
    req("POST", "/api/issue/draft", {"date": D, "set": {"themes.0.title": "出图后改的专题名"}, "remove": [], "take": None}, cookie=COOKIE)
    st, _, r3 = req("POST", "/api/xhs/render", {"date": D}, cookie=COOKIE)
    check("内容变了：出新版（指纹变、不是复用）", st == 200 and r3["key"] != key1 and r3["cached"] is False)
    check("旧版被清掉，同一天只留最新一版", os.listdir(os.path.join(os.environ["DESK_DIR"], "xhs", D)) == [r3["key"]])
    check("旧版的图取不到了", req("GET", f"/api/xhs/card?date={D}&key={key1}&name={r1['cards'][0]}", cookie=COOKIE)[0] == 400)
    # 并发点两下：不重复出图、不出错
    req("POST", "/api/issue/draft", {"date": D, "set": {"themes.0.title": "并发测试的专题名"}, "remove": [], "take": None}, cookie=COOKIE)
    res = []
    ts = [threading.Thread(target=lambda: res.append(req("POST", "/api/xhs/render", {"date": D}, cookie=COOKIE)[2])) for _ in range(2)]
    [t.start() for t in ts]; [t.join() for t in ts]
    check("并发出图：两次都成功，同一版本，只有一次真出", len(res) == 2 and res[0]["key"] == res[1]["key"] and sorted(x["cached"] for x in res) == [False, True], res)

print(f"\n{ok} passed, {fail} failed")
sys.exit(1 if fail else 0)
