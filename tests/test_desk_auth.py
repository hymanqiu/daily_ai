# -*- coding: utf-8 -*-
"""后台 / 编辑台的登录层：只有知道管理员密码的人能进（scripts/desk_auth.py + scripts/admin.py）。

核心不变量：
  1. 密码只存加盐哈希（权限 600、被 git 忽略）；没设密码后台拒绝启动；
  2. 没登录：页面一律跳登录页，接口一律 401，且**不产生任何写入**；
  3. 别的网页借浏览器发来的请求进不来：Host 不是本机 / Origin 不是后台自己 / 不是 JSON → 拒绝，
     带着有效会话也一样；
  4. 连续输错密码会锁定；会话会过期；退出登录后令牌立刻作废。
全部离线：服务起在 127.0.0.1 的随机端口上，配置与密码文件都指到临时目录，不碰仓库里的文件、不跑 git。
"""

# ── 路径自举 ──
import os, sys, tempfile
_HERE = os.path.dirname(os.path.abspath(__file__))
_ROOT = os.path.dirname(_HERE)
sys.path.insert(0, os.path.join(_ROOT, "scripts"))
os.chdir(_ROOT)
_TMP = os.path.join(tempfile.gettempdir(), "daily_ai_tests", "desk_auth")
import io, json, shutil, stat, secrets, threading, subprocess, http.client
shutil.rmtree(_TMP, ignore_errors=True)
os.makedirs(_TMP)
AUTH_FILE = os.path.join(_TMP, "admin_auth.json")
os.environ["DESK_AUTH_FILE"] = AUTH_FILE

import desk_auth as DA
import admin as A

ok = fail = 0
def check(name, cond, extra=""):
    global ok, fail
    if cond: ok += 1; print(f"  ✓ {name}")
    else:    fail += 1; print(f"  ✗ {name}  {extra}")

PW = secrets.token_urlsafe(12)            # 每次运行随机生成的测试密码，不写进仓库
FAST = 1000                               # 测试用的低迭代次数（记录里带着参数，验证时照用）

# ── 1. 密码哈希 ────────────────────────────────────────────────
print("1. 密码：只存加盐哈希")
rec = DA.hash_password(PW, iters=FAST)
check("记录里没有明文", PW not in json.dumps(rec))
check("对的密码通过", DA.verify_password(PW, rec))
check("错的密码不通过", not DA.verify_password(PW + "x", rec) and not DA.verify_password("", rec))
check("同一密码两次哈希不同（随机盐）", DA.hash_password(PW, iters=FAST)["hash"] != rec["hash"])
check("默认迭代次数不低于 60 万", DA.PBKDF2_ITERS >= 600_000 and DA.hash_password("x" * 12)["iters"] == DA.PBKDF2_ITERS)
for bad in (None, {}, {"algo": "md5", "iters": 1, "salt": "00", "hash": "00"}, {"algo": "pbkdf2_sha256"},
            {"algo": "pbkdf2_sha256", "iters": "x", "salt": "00", "hash": "00"},
            {"algo": "pbkdf2_sha256", "iters": 0, "salt": "00", "hash": "00"},
            {"algo": "pbkdf2_sha256", "iters": 10, "salt": "zz", "hash": "00"},
            {"algo": "pbkdf2_sha256", "iters": 10, "salt": "", "hash": ""}):
    check(f"坏记录 {str(bad)[:40]} → 不通过、不抛错", DA.verify_password(PW, bad) is False)
check("太短的密码不合格", DA.password_problem("short") and not DA.password_problem("x" * DA.MIN_PASSWORD_LEN))
check("首尾带空格的密码不合格", bool(DA.password_problem(" " + "x" * 12)))

print("2. 密码文件：权限 600、原子写、交互式设置")
check("没有文件 → load_auth 返回 None", DA.load_auth() is None)
io.open(AUTH_FILE, "w").write("{broken")
check("文件损坏 → None（不抛错）", DA.load_auth() is None)
io.open(AUTH_FILE, "w").write('{"algo": "pbkdf2_sha256"}')
check("缺哈希 → None", DA.load_auth() is None)
os.remove(AUTH_FILE)

answers = iter(["short"])
check("交互：密码太短 → 返回 1、不落盘", DA.set_password_interactive(ask=lambda p: next(answers)) == 1 and not os.path.exists(AUTH_FILE))
answers = iter([PW, PW + "typo"])
check("交互：两次不一致 → 返回 1、不落盘", DA.set_password_interactive(ask=lambda p: next(answers)) == 1 and not os.path.exists(AUTH_FILE))
answers = iter([PW, PW])
check("交互：合格 → 返回 0、落盘", DA.set_password_interactive(ask=lambda p: next(answers)) == 0 and os.path.exists(AUTH_FILE))
check("文件权限是 600", stat.S_IMODE(os.stat(AUTH_FILE).st_mode) == 0o600, oct(os.stat(AUTH_FILE).st_mode))
check("文件里没有明文", PW not in io.open(AUTH_FILE).read())
check("读回来能验证", DA.verify_password(PW, DA.load_auth()))
check("没留下临时文件", not os.path.exists(AUTH_FILE + ".tmp"))
DA.save_auth(rec)                        # 换成低迭代的记录，后面的 HTTP 测试跑得快
check("save_auth 覆盖后权限仍是 600", stat.S_IMODE(os.stat(AUTH_FILE).st_mode) == 0o600)

# ── 3. 会话与限速（假时钟） ────────────────────────────────────
print("3. 会话：随机令牌、会过期、可作废")
now = [1000.0]
S = DA.Sessions(ttl=100, clock=lambda: now[0])
t1, t2 = S.create(), S.create()
check("令牌够长且互不相同", len(t1) >= 40 and t1 != t2)
check("有效令牌通过；空 / 伪造的不通过", S.valid(t1) and not S.valid("") and not S.valid(None) and not S.valid(t1 + "x"))
now[0] += 99
check("过期前仍有效", S.valid(t1))
now[0] += 2
check("过期后失效", not S.valid(t1) and not S.valid(t2))
t3 = S.create(); S.drop(t3)
check("drop 后立刻失效", not S.valid(t3))
check("默认有效期不超过 24 小时", 0 < DA.SESSION_TTL <= 24 * 3600)

print("4. 限速：连续输错就锁定")
now = [5000.0]
G = DA.LoginGate(max_fails=3, lock_seconds=60, clock=lambda: now[0])
check("前两次输错：拒绝但不锁", G.attempt("no", rec) == (False, 0) and G.attempt("no", rec) == (False, 0))
check("第三次输错：锁定 60 秒", G.attempt("no", rec) == (False, 60))
r = G.attempt(PW, rec)
check("锁定期间对的密码也不放行", r[0] is False and r[1] > 0, r)
now[0] += 61
check("锁定结束后对的密码放行", G.attempt(PW, rec) == (True, 0))
G.attempt("no", rec); G.attempt("no", rec)
check("成功登录会清零计数（再错两次不锁）", G.attempt(PW, rec) == (True, 0))

# ── 5. 请求来源检查 ────────────────────────────────────────────
print("5. Host / Origin / Content-Type / Cookie")
AL = DA.allowed_hosts("127.0.0.1", 8787)
for h, want in [("127.0.0.1:8787", True), ("localhost:8787", True), ("LOCALHOST:8787", True), ("[::1]:8787", True),
                ("127.0.0.1", False), ("127.0.0.1:9999", False), ("evil.test:8787", False),
                ("127.0.0.1:8787.evil.test", False), ("", False), (None, False)]:
    check(f"Host {h!r} → {'放行' if want else '拒绝'}", DA.host_ok(h, AL) is want)
check("监听 0.0.0.0 不会把 0.0.0.0 加进白名单", "0.0.0.0:8787" not in DA.allowed_hosts("0.0.0.0", 8787))
check("监听局域网地址时该地址可用", DA.host_ok("192.168.1.5:8787", DA.allowed_hosts("192.168.1.5", 8787)))
for o, want in [("http://127.0.0.1:8787", True), ("http://localhost:8787", True), ("", True), (None, True),
                ("https://127.0.0.1:8787", False), ("http://evil.test", False), ("null", False),
                ("http://127.0.0.1:8787.evil.test", False), ("http://127.0.0.1:3000", False)]:
    check(f"Origin {o!r} → {'放行' if want else '拒绝'}", DA.origin_ok(o, AL) is want)
# tailscale serve 转进来的 HTTPS 地址：Host / Origin 认登记过的，别的照拒
TS = "cut.example.ts.net:8443"
ALT = DA.allowed_hosts("127.0.0.1", 8787, [TS])
check("登记的代理 Host 放行", DA.host_ok(TS, ALT) and DA.host_ok(TS.upper(), ALT))
check("没登记时代理 Host 拒绝", not DA.host_ok(TS, AL) and not DA.host_ok("other.ts.net:8443", ALT))
check("代理 Origin https://登记地址 放行", DA.origin_ok("https://" + TS, ALT, [TS]))
check("代理 Origin 不带 https_hosts 拒绝（本机回环仍不认 https）", not DA.origin_ok("https://" + TS, ALT)
      and not DA.origin_ok("https://127.0.0.1:8787", ALT, [TS]))
check("别的站冒充 https Origin 拒绝", not DA.origin_ok("https://evil.test", ALT, [TS]))
check("Secure 标记仅在代理时加", "; Secure" in DA.session_cookie("T", 60, secure=True)
      and "Secure" not in DA.session_cookie("T", 60) and "; Secure" in DA.clear_cookie(secure=True))
check("JSON Content-Type 判定", DA.is_json_content_type("application/json; charset=utf-8")
      and not DA.is_json_content_type("text/plain") and not DA.is_json_content_type(None)
      and not DA.is_json_content_type("application/x-www-form-urlencoded"))
check("从 Cookie 头里取令牌", DA.cookie_token("a=1; desk_session=TOK; b=2") == "TOK" and DA.cookie_token("a=1") == "" and DA.cookie_token(None) == "")
c = DA.session_cookie("TOK", 60)
check("会话 cookie：HttpOnly + SameSite=Strict + 有期限", "HttpOnly" in c and "SameSite=Strict" in c and "Max-Age=60" in c and "Path=/" in c)

# ── 6. HTTP：真起一个后台 ──────────────────────────────────────
print("6. 后台：没登录什么都做不了")
CFG = os.path.join(_TMP, "sources.json")
shutil.copy(os.path.join(_ROOT, "config", "sources.json"), CFG)
A.CONFIG_PATH, A.BACKUP_DIR = CFG, os.path.join(_TMP, "backups")
git_calls = []
A.git_sync = lambda push=False: (git_calls.append(push), (True, "stub"))[1]     # 测试里绝不真跑 git
CFG_BEFORE = io.open(CFG, encoding="utf-8").read()

server = A.make_server("127.0.0.1", 0, DA.load_auth())
PORT = server.server_address[1]
threading.Thread(target=server.serve_forever, daemon=True).start()
HOST = f"127.0.0.1:{PORT}"

def req(method, path, body=None, cookie=None, host=HOST, origin=None, ctype="application/json"):
    conn = http.client.HTTPConnection("127.0.0.1", PORT, timeout=10)
    headers = {"Host": host}
    if cookie: headers["Cookie"] = cookie
    if origin: headers["Origin"] = origin
    data = None
    if method == "POST":
        data = (body if isinstance(body, (bytes, str)) else json.dumps(body if body is not None else {}))
        data = data.encode("utf-8") if isinstance(data, str) else data
        if ctype: headers["Content-Type"] = ctype
    conn.request(method, path, body=data, headers=headers)
    r = conn.getresponse(); raw = r.read().decode("utf-8"); conn.close()
    try: j = json.loads(raw)
    except ValueError: j = None
    return r.status, dict(r.getheaders()), raw, j

st, hd, raw, _ = req("GET", "/")
check("GET / 未登录 → 跳到 /login", st == 303 and hd.get("Location") == "/login", (st, hd.get("Location")))
check("跳转响应里没有后台页面内容", "sources.json" not in raw)
st, _, _, j = req("GET", "/api/config")
check("GET /api/config 未登录 → 401，不给配置", st == 401 and j and "config" not in j, st)
st, hd, raw, _ = req("GET", "/login")
check("GET /login → 登录页", st == 200 and 'type="password"' in raw and "/api/login" in raw)
check("登录页不缓存、不许被嵌进 iframe", hd.get("Cache-Control") == "no-store" and hd.get("X-Frame-Options") == "DENY")
for path in ("/api/save", "/api/commit", "/api/push", "/api/logout", "/api/whatever"):
    st, _, _, _ = req("POST", path, {"lookbackHours": 5})
    check(f"POST {path} 未登录 → 401", st == 401, st)
check("未登录的写请求没有改配置、没有跑 git", io.open(CFG, encoding="utf-8").read() == CFG_BEFORE and not git_calls)
st, _, _, _ = req("GET", "/", cookie="desk_session=" + "A" * 43)
check("伪造的会话 cookie → 仍跳登录页", st == 303)
st, hd, _, _ = req("GET", "/metrics")
check("GET /metrics 未登录 → /login?next=/metrics（登录完回数据页，手机发布包的「发完记一笔」链接）", st == 303 and hd.get("Location") == "/login?next=/metrics", hd.get("Location"))
st, hd, raw, _ = req("GET", "/login?next=/metrics")
check("登录页认 next 白名单、带上 # 回原页", "NEXT_OK = ['/metrics', '/sources']" in raw and "NEXT_OK.includes(n) ? n : '/'" in raw and "+ location.hash" in raw)

print("7. 登录")
st, hd, _, j = req("POST", "/api/login", {"password": PW + "x"})
check("错的密码 → 401，不发 cookie", st == 401 and "Set-Cookie" not in hd and j["ok"] is False)
st, hd, _, j = req("POST", "/api/login", {})
check("没带密码 → 401", st == 401)
st, hd, _, j = req("POST", "/api/login", "[1,2]")
check("请求体不是对象 → 400", st == 400, st)
st, hd, _, j = req("POST", "/api/login", {"password": PW}, origin=f"http://{HOST}")
sc = hd.get("Set-Cookie", "")
check("对的密码 → 200 + 会话 cookie", st == 200 and j == {"ok": True} and sc.startswith("desk_session="), (st, sc[:30]))
check("cookie 带 HttpOnly 与 SameSite=Strict", "HttpOnly" in sc and "SameSite=Strict" in sc)
check("响应里不回显密码", PW not in json.dumps(j) and PW not in sc)
COOKIE = sc.split(";")[0]

st, _, raw, _ = req("GET", "/", cookie=COOKIE)
check("登录后 GET / → 后台页面（编辑台）", st == 200 and "编辑台" in raw and "退出登录" in raw)
st, _, raw, _ = req("GET", "/sources", cookie=COOKIE)
check("登录后 GET /sources → 订阅频道页（左侧导航条带退出登录）", st == 200 and "<h1>订阅频道" in raw and "退出登录" in raw)
st, _, _, j = req("GET", "/api/config", cookie=COOKIE)
check("登录后 GET /api/config → 配置", st == 200 and j["ok"] and "web_newsletters" in j["config"])
st, hd, _, _ = req("GET", "/login", cookie=COOKIE)
check("已登录再开 /login → 回首页", st == 303 and hd.get("Location") == "/")
st, hd, _, _ = req("GET", "/login?next=/metrics", cookie=COOKIE)
check("已登录再开 /login?next=/metrics → 回数据页", st == 303 and hd.get("Location") == "/metrics")
st, hd, _, _ = req("GET", "/login?next=https://evil.test/", cookie=COOKIE)
check("next 不在白名单（站外地址）→ 回首页，不跳出去", st == 303 and hd.get("Location") == "/")

print("8. 别的网页借浏览器发来的请求（带着有效会话也不行）")
st, _, _, _ = req("POST", "/api/save", {"lookbackHours": 5}, cookie=COOKIE, origin="http://evil.test")
check("Origin 是别的网站 → 403", st == 403, st)
st, _, _, _ = req("POST", "/api/push", {}, cookie=COOKIE, origin="null")
check("Origin: null（沙箱 iframe / 本地文件）→ 403", st == 403, st)
st, _, _, _ = req("POST", "/api/save", json.dumps({"lookbackHours": 5}), cookie=COOKIE, ctype="text/plain")
check("Content-Type 是 text/plain（表单能发的类型）→ 415", st == 415, st)
st, _, _, _ = req("POST", "/api/push", "", cookie=COOKIE, ctype=None)
check("没有 Content-Type → 415", st == 415, st)
st, _, _, _ = req("GET", "/api/config", cookie=COOKIE, host="evil.test:%d" % PORT)
check("Host 是别的域名（DNS 重绑定）→ 403", st == 403, st)
st, _, _, _ = req("POST", "/api/login", {"password": PW}, host="evil.test")
check("Host 不对时连登录都不受理", st == 403, st)
check("以上请求都没有改配置、没有跑 git", io.open(CFG, encoding="utf-8").read() == CFG_BEFORE and not git_calls)

print("9. 登录后的正常操作")
conn = http.client.HTTPConnection("127.0.0.1", PORT, timeout=10)
conn.putrequest("POST", "/api/save"); conn.putheader("Host", HOST); conn.putheader("Cookie", COOKIE)
conn.putheader("Content-Type", "application/json"); conn.putheader("Content-Length", str(DA.MAX_BODY_BYTES + 1)); conn.endheaders()
r = conn.getresponse(); st = r.status; r.read(); conn.close()
check("超大的请求体 → 400（不读进内存）", st == 400, st)
st, _, _, j = req("POST", "/api/save", {"lookbackHours": "abc"}, cookie=COOKIE)
check("校验不过 → 400，带人话错误", st == 400 and "lookbackHours" in j["error"])
cfg = json.loads(CFG_BEFORE)
payload = {"deliveryTime": cfg.get("deliveryTime", ""), "lookbackHours": 37, "groupEnabled": {},
           "web_newsletters": cfg.get("web_newsletters", []),
           "gmail_senders": cfg.get("sources", {}).get("gmail_newsletters", {}).get("senders", []),
           "themes": cfg.get("themes_taxonomy", {}).get("candidates", []),
           "youtube_channels": cfg.get("youtube_channels", [])}
st, _, _, j = req("POST", "/api/save", payload, cookie=COOKIE, origin=f"http://localhost:{PORT}")
check("登录后保存 → 写进（临时目录里的）配置", st == 200 and json.load(io.open(CFG, encoding="utf-8"))["lookbackHours"] == 37, (st, j))
st, _, _, j = req("POST", "/api/commit", {}, cookie=COOKIE)
check("登录后 /api/commit → 走到 git_sync（已打桩）", st == 200 and git_calls == [False])

print("10. 退出登录")
st, hd, _, _ = req("POST", "/api/logout", {}, cookie=COOKIE)
check("退出 → 200，cookie 被清掉", st == 200 and "Max-Age=0" in hd.get("Set-Cookie", ""))
st, _, _, _ = req("GET", "/api/config", cookie=COOKIE)
check("旧令牌立刻作废", st == 401, st)

print("11. 输错太多次 → 锁定")
server.gate = DA.LoginGate(max_fails=3, lock_seconds=60)
codes = [req("POST", "/api/login", {"password": "wrong-%d" % i})[0] for i in range(3)]
check("第 3 次输错返回 429", codes == [401, 401, 429], codes)
st, hd, _, j = req("POST", "/api/login", {"password": PW})
check("锁定期间对的密码也被拒，且不发 cookie", st == 429 and "Set-Cookie" not in hd and "秒" in j["error"], st)
server.shutdown(); server.server_close()

# ── 12. 启动 / 仓库 / 文档 ─────────────────────────────────────
print("12. 没设密码不启动；密码文件不入库；文档")
env = dict(os.environ, DESK_AUTH_FILE=os.path.join(_TMP, "nope.json"))
r = subprocess.run([sys.executable, "scripts/admin.py", "--port", "0"], capture_output=True, text=True, timeout=30, env=env)
check("没有密码文件 → 拒绝启动并提示 --set-password", r.returncode != 0 and "--set-password" in (r.stderr + r.stdout), r.returncode)
gi = io.open(".gitignore", encoding="utf-8").read()
check(".gitignore 排除了密码文件", "config/.admin_auth.json" in gi)
r = subprocess.run(["git", "check-ignore", "-q", "config/.admin_auth.json"], capture_output=True)
check("git 确实忽略它", r.returncode == 0)
check(".vercelignore 不上传 config/", "config/" in io.open(".vercelignore", encoding="utf-8").read())
check("默认密码文件在 config/ 下", os.path.relpath(DA.AUTH_PATH, _ROOT) == os.path.join("config", ".admin_auth.json"))
src = io.open("scripts/admin.py", encoding="utf-8").read()
check("admin.py 的用法段写了 --set-password", "--set-password" in src[:src.index("import argparse")])
check("后台页面的写请求都走 api()（带 JSON Content-Type）", "fetch(ep, {method:'POST'})" not in A.PAGE_HTML and "await api('/api/save'" in A.PAGE_HTML)
readme = io.open("README.md", encoding="utf-8").read(); guide = io.open("部署指南.md", encoding="utf-8").read()
check("README 说明了登录与 --set-password", "--set-password" in readme and "`scripts/desk_auth.py`" in readme and "无需登录" not in readme)
check("部署指南说明了怎么设密码", "--set-password" in guide)

shutil.rmtree(_TMP, ignore_errors=True)
print(f"\n{ok} passed, {fail} failed")
sys.exit(1 if fail else 0)
