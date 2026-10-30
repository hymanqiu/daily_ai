#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
本地后台 / 编辑台的登录层 —— 只有知道管理员密码的人能进。
══════════════════════════════════════════════════════════════════════════
scripts/admin.py 只监听 127.0.0.1，外网和局域网本来就连不上。但光靠这一条挡不住两种情况：
  1. 你在浏览器里开着别的网页时，那个网页可以悄悄向 http://127.0.0.1:8787 发请求
     （跨站请求 / DNS 重绑定）。后台能改配置、能 git push，编辑台以后还能发布，这个口子必须堵上；
  2. 别人坐到你没锁屏的电脑前，或者你以后把后台开到局域网给手机用。

所以这里加三道锁，全部只用 Python 标准库：
  - 管理员密码：只存加盐的 PBKDF2 哈希（config/.admin_auth.json，权限 600，已被 git 忽略），
    明文不落盘、不进日志。密码由你自己在终端里设：python scripts/admin.py --set-password
  - 会话：登录成功发一个随机令牌的 cookie（HttpOnly + SameSite=Strict），令牌只存在进程内存里，
    后台一重启所有人都要重新登录；默认 12 小时过期。
  - 请求来源检查：Host 必须是本机地址（防 DNS 重绑定）；写操作的 Origin 必须是后台自己、
    且 Content-Type 必须是 application/json（别的网页发不出这种请求而不被浏览器拦下）。

连续输错 MAX_FAILS 次密码会锁 LOCK_SECONDS 秒。只有一个管理员，没有用户名、没有注册入口。
"""

import os
import json
import time
import hmac
import getpass
import hashlib
import secrets
import threading

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
AUTH_PATH = os.path.join(ROOT, "config", ".admin_auth.json")

PBKDF2_ITERS = 600_000        # PBKDF2-HMAC-SHA256 的迭代次数（验一次密码约 0.2 秒）
MIN_PASSWORD_LEN = 10
SESSION_TTL = 12 * 3600       # 会话有效期（秒）
MAX_FAILS = 5                 # 连续输错这么多次 → 锁定
LOCK_SECONDS = 60
COOKIE_NAME = "desk_session"
MAX_BODY_BYTES = 2 * 1024 * 1024   # 请求体上限：一期 digest 的 JSON 不到 100KB，2MB 足够


def auth_path():
    """密码哈希文件的位置；测试用 DESK_AUTH_FILE 指到临时目录。"""
    return os.environ.get("DESK_AUTH_FILE") or AUTH_PATH


# ────────────────────────────── 密码 ──────────────────────────────

def hash_password(password, iters=PBKDF2_ITERS):
    """明文 → 可落盘的记录（盐 + 哈希 + 参数）。"""
    salt = secrets.token_bytes(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt, iters)
    return {"algo": "pbkdf2_sha256", "iters": iters, "salt": salt.hex(), "hash": digest.hex()}


def verify_password(password, rec):
    """常数时间比较；记录形态不对一律返回 False，不抛错。"""
    try:
        if rec.get("algo") != "pbkdf2_sha256":
            return False
        iters = int(rec["iters"])
        salt, want = bytes.fromhex(rec["salt"]), bytes.fromhex(rec["hash"])
        if iters < 1 or not salt or not want:
            return False
    except (AttributeError, KeyError, TypeError, ValueError):
        return False
    got = hashlib.pbkdf2_hmac("sha256", str(password).encode("utf-8"), salt, iters)
    return hmac.compare_digest(got, want)


def password_problem(password):
    """密码能不能用：返回问题描述，合格返回 ''。"""
    if len(password) < MIN_PASSWORD_LEN:
        return f"至少 {MIN_PASSWORD_LEN} 个字符"
    if password.strip() != password:
        return "开头和结尾不能是空格"
    return ""


def load_auth(path=None):
    """读密码记录；文件不存在 / 坏了 → None（调用方据此拒绝启动）。"""
    try:
        with open(path or auth_path(), encoding="utf-8") as f:
            rec = json.load(f)
    except (OSError, ValueError):
        return None
    return rec if isinstance(rec, dict) and rec.get("hash") else None


def save_auth(rec, path=None):
    """原子写入，权限 600（只有本机当前用户可读）。"""
    path = path or auth_path()
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as f:
        json.dump(rec, f, indent=2)
        f.write("\n")
    os.replace(tmp, path)
    os.chmod(path, 0o600)


def set_password_interactive(path=None, ask=getpass.getpass):
    """终端里设 / 改管理员密码（输入不回显）。成功返回 0。"""
    path = path or auth_path()
    print("设置管理员密码" + ("（会覆盖现有密码）" if load_auth(path) else "") + "。输入时屏幕上不显示。")
    pw = ask("新密码：")
    problem = password_problem(pw)
    if problem:
        print(f"❌ 密码不合格：{problem}。没有保存。")
        return 1
    if ask("再输一次：") != pw:
        print("❌ 两次输入不一致。没有保存。")
        return 1
    save_auth(hash_password(pw), path)
    shown = os.path.relpath(path, ROOT) if os.path.abspath(path).startswith(ROOT + os.sep) else path
    print(f"✅ 已保存（只存了加盐哈希）：{shown}")
    return 0


# ────────────────────────────── 会话 ──────────────────────────────

class Sessions:
    """进程内存里的会话表：令牌 → 过期时间。重启即全部失效。"""

    def __init__(self, ttl=SESSION_TTL, clock=time.time):
        self._ttl, self._clock = ttl, clock
        self._lock = threading.Lock()
        self._exp = {}

    def create(self):
        token = secrets.token_urlsafe(32)
        with self._lock:
            now = self._clock()
            self._exp = {t: e for t, e in self._exp.items() if e > now}   # 顺手清掉过期的
            self._exp[token] = now + self._ttl
        return token

    def valid(self, token):
        if not token:
            return False
        with self._lock:
            exp = self._exp.get(token)
            if exp is None:
                return False
            if exp <= self._clock():
                del self._exp[token]
                return False
            return True

    def drop(self, token):
        with self._lock:
            self._exp.pop(token, None)

    @property
    def ttl(self):
        return self._ttl


class LoginGate:
    """输错密码的限速：连续 MAX_FAILS 次失败后锁 LOCK_SECONDS 秒。

    只有一个管理员、只在本机用，所以按全局计数（不分来源地址）。验密码的过程也串行，
    免得并发请求绕过计数。
    """

    def __init__(self, max_fails=MAX_FAILS, lock_seconds=LOCK_SECONDS, clock=time.time):
        self._max, self._secs, self._clock = max_fails, lock_seconds, clock
        self._lock = threading.Lock()
        self._fails = 0
        self._until = 0.0

    def attempt(self, password, rec):
        """返回 (ok, 还要等多少秒)。锁定期间不验密码，直接拒绝。"""
        with self._lock:
            wait = self._until - self._clock()
            if wait > 0:
                return False, int(wait) + 1
            if verify_password(password, rec):
                self._fails = 0
                return True, 0
            self._fails += 1
            if self._fails >= self._max:
                self._fails = 0
                self._until = self._clock() + self._secs
                return False, self._secs
            return False, 0


# ────────────────────────────── 请求来源检查 ──────────────────────────────

LOOPBACK_HOSTS = ("127.0.0.1", "localhost", "[::1]")


def allowed_hosts(bind_host, port, extra=()):
    """后台认的 Host 头：本机回环地址 + 启动时指定的监听地址，都带端口。
    extra：经 `tailscale serve` 之类的 HTTPS 代理转进来的完整 Host（带端口，如 cut.xxx.ts.net:8443）。"""
    names = set(LOOPBACK_HOSTS)
    if bind_host and bind_host not in ("0.0.0.0", "::"):
        names.add(f"[{bind_host}]" if ":" in bind_host and not bind_host.startswith("[") else bind_host)
    return {f"{n}:{port}".lower() for n in names} | {h.strip().lower() for h in extra if h and h.strip()}


def host_ok(host_header, allowed):
    """Host 头必须是后台自己的地址。恶意网站把自己的域名解析到 127.0.0.1（DNS 重绑定）时，
    浏览器发来的 Host 仍是那个域名，在这里被拒。"""
    return (host_header or "").strip().lower() in allowed


def origin_ok(origin_header, allowed, https_hosts=()):
    """写操作的 Origin：浏览器发起的 POST 一定带 Origin，必须是后台自己。
    没有 Origin = 不是浏览器的跨站请求（比如本机 curl），放行，后面还有会话检查。
    https:// 只认 https_hosts（经 HTTPS 代理转进来的那几个 Host）；本机回环地址仍只认 http://。"""
    origin = (origin_header or "").strip().lower()
    if not origin:
        return True
    if origin.startswith("https://"):
        return origin[len("https://"):] in {h.lower() for h in https_hosts}
    return origin.startswith("http://") and origin[len("http://"):] in allowed


def is_json_content_type(content_type):
    return (content_type or "").split(";")[0].strip().lower() == "application/json"


def cookie_token(cookie_header, name=COOKIE_NAME):
    for part in (cookie_header or "").split(";"):
        k, _, v = part.strip().partition("=")
        if k == name:
            return v
    return ""


def session_cookie(token, ttl, name=COOKIE_NAME, secure=False):
    return f"{name}={token}; Path=/; Max-Age={int(ttl)}; HttpOnly; SameSite=Strict" + ("; Secure" if secure else "")


def clear_cookie(name=COOKIE_NAME, secure=False):
    return f"{name}=; Path=/; Max-Age=0; HttpOnly; SameSite=Strict" + ("; Secure" if secure else "")


# ────────────────────────────── 登录页 ──────────────────────────────

LOGIN_HTML = r"""<!doctype html>
<html lang="zh">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>登录 · NeuronX 后台</title>
<style>
  :root { --bg:#0f1115; --panel:#171a21; --panel2:#1e222b; --line:#2a2f3a; --fg:#e6e8ee;
    --muted:#98a0b0; --accent:#6ea8fe; --err:#e5605f; }
  * { box-sizing: border-box; }
  body { margin:0; min-height:100vh; display:flex; align-items:center; justify-content:center;
    background:var(--bg); color:var(--fg);
    font:15px/1.5 -apple-system,"PingFang SC","Microsoft Yahei",Segoe UI,Roboto,sans-serif; }
  form { width:min(360px, calc(100vw - 32px)); background:var(--panel); border:1px solid var(--line);
    border-radius:12px; padding:26px 24px 22px; }
  h1 { margin:0 0 4px; font-size:18px; }
  p.sub { margin:0 0 18px; color:var(--muted); font-size:13px; }
  label { display:block; font-size:12.5px; color:var(--muted); margin-bottom:4px; }
  input { width:100%; background:var(--panel2); border:1px solid var(--line); color:var(--fg);
    border-radius:8px; padding:9px 10px; font:inherit; margin-bottom:14px; }
  input:focus { outline:none; border-color:var(--accent); }
  input[readonly] { color:var(--muted); }
  button { width:100%; background:var(--accent); color:#08111f; border:0; border-radius:8px;
    padding:10px; font:inherit; font-weight:600; cursor:pointer; }
  button:disabled { opacity:.6; cursor:default; }
  #msg { min-height:20px; margin-top:12px; font-size:13px; color:var(--err); text-align:center; }
</style>
</head>
<body>
<form id="f" autocomplete="on">
  <h1>NeuronX 后台</h1>
  <p class="sub">只有管理员能进。这个页面只在你的电脑上运行。</p>
  <label for="u">账号</label>
  <input id="u" name="username" type="text" value="admin" readonly autocomplete="username">
  <label for="p">密码</label>
  <input id="p" name="password" type="password" autocomplete="current-password" autofocus required>
  <button id="b" type="submit">登录</button>
  <div id="msg" role="alert"></div>
</form>
<script>
const NEXT_OK = ['/metrics', '/sources'];
const f = document.getElementById('f'), b = document.getElementById('b'), msg = document.getElementById('msg');
f.addEventListener('submit', async (e) => {
  e.preventDefault();
  b.disabled = true; msg.textContent = '';
  try {
    const r = await fetch('/api/login', {method:'POST', headers:{'Content-Type':'application/json'},
      body: JSON.stringify({password: document.getElementById('p').value})});
    const j = await r.json();
    // 从别的页面被赶来登录的（?next=/metrics，手机发布包里「发完记一笔」的链接）：登录完回原页，# 后面的日期 / 平台带上。只认白名单里的页面
    if (j.ok) { const n = new URLSearchParams(location.search).get('next'); location.replace((NEXT_OK.includes(n) ? n : '/') + location.hash); return; }
    msg.textContent = j.error || '登录失败';
  } catch (err) { msg.textContent = '请求出错：' + err; }
  b.disabled = false;
});
</script>
</body>
</html>
"""
