# -*- coding: utf-8 -*-
"""第四轮：S1 凭据擦洗 / S2 baseUrl host 白名单 / S3 --resolve 不受预算约束。"""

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
import sys, io, os, json, types, subprocess, shutil, re

# 缓存指到 scratchpad：仓库里的 data/youtube_channel_ids.json 是被 git 跟踪的，
# 测试往它里写会有「假 channel_id 被 git add -A 提交进去」的风险。


import fetch_youtube as Y, generate_brief as G

ok = fail = 0
def check(n, c, e=""):
    global ok, fail
    if c: ok += 1; print(f"  ✓ {n}")
    else: fail += 1; print(f"  ✗ {n}  {e}")

print("S1 · 代理凭据不得随报错发给 OpenAI")
SECRET = "SUPERSECRET123"
cases = [
    (f"URLError: <urlopen error tunnel to http://myuser:{SECRET}@px.example.com:8080 failed>", True),
    (f"HTTPError: https://user:{SECRET}@px.io/path 407", True),
    ("URLError: <urlopen error [Errno -2] Name or service not known>", False),
]
for raw, has_cred in cases:
    out = Y._scrub(raw)
    check(f"擦洗后不含密码：{raw[:44]}…", SECRET not in out, out[:70])
    if has_cred:
        check("  凭据被替换成 ***", "//***:***@" in out, out[:70])
    check("  其余排查信息保留", ("Errno" in out) == ("Errno" in raw))
check("非字符串输入不炸", Y._scrub(None) == "None" and Y._scrub(123) == "123")

# 端到端：errors 里的密码不能出现在 fetch_youtube 的 stdout 里
env = dict(os.environ, YOUTUBE_PROXY=f"http://myuser:{SECRET}@bad-proxy.invalid:8080")
cache = os.environ["YOUTUBE_CACHE_PATH"]; bak = cache + ".r4bak"
had = os.path.exists(cache)
if had: shutil.copy(cache, bak)
r = subprocess.run([sys.executable, "scripts/fetch_youtube.py", "--no-transcript"],
                   capture_output=True, text=True, timeout=300, env=env)
check("整份 stdout 里不含密码", SECRET not in r.stdout, r.stdout[:200])
check("stdout 仍是合法 JSON 且有 errors", bool(json.loads(r.stdout).get("errors")))
check("proxy 只以布尔暴露，不暴露 URL", json.loads(r.stdout)["proxy"] is True)
if had: shutil.move(bak, cache)
elif os.path.exists(cache): os.remove(cache)

print("\nS2 · baseUrl 必须指向 youtube.com 才请求")
for url, want in [("https://www.youtube.com/api/timedtext?v=A", True),
                  ("https://youtube.com/api/timedtext", True),
                  ("http://169.254.169.254/latest/meta-data/", False),
                  ("http://localhost:8080/x", False),
                  ("https://youtube.com.evil.test/x", False),
                  ("https://evilyoutube.com/x", False),
                  ("not a url", False)]:
    check(f"{url[:44]:<46} → {'放行' if want else '拦截'}", Y._is_youtube_url(url) is want)

# 拦截时必须「压根不发请求」
calls = []
real_fetch = Y.fetch
Y.fetch = lambda u, **k: (calls.append(u), "")[1]
EVIL = ('{"captionTracks":[{"baseUrl":"http://169.254.169.254/latest/","languageCode":"en"}]}'
        '"ytInitialPlayerResponse"')
Y.fetch = lambda u, **k: (calls.append(u), EVIL)[1] if "watch" in u else (calls.append(u), "")[1]
txt, st = Y.fetch_transcript("VIDEOID123")
Y.fetch = real_fetch
check("恶意 baseUrl → 返回 parse_error", st == "parse_error", st)
check("恶意 baseUrl → 没有发起对该地址的请求",
      not any("169.254" in c for c in calls), calls)

print("\nS3 · --resolve 不受日常时间预算约束")
src = io.open("scripts/fetch_youtube.py", encoding="utf-8").read()
check("预算闸加了 `not args.resolve` 条件", "if not args.resolve and _past_deadline():" in src)
check("预算闸文案说明是超时而非配置问题", "这是超时，" in src)

if had: shutil.copy(cache, bak) if os.path.exists(cache) else None
out0 = json.loads(subprocess.run([sys.executable, "scripts/fetch_youtube.py",
                                  "--resolve", "--deadline-seconds", "0"],
                                 capture_output=True, text=True, timeout=300).stdout)
check("预算=0 时 --resolve 仍尝试所有频道（无「未抓取」）",
      not any("未抓取" in e for e in out0["errors"]), out0["errors"][:1])
out1 = json.loads(subprocess.run([sys.executable, "scripts/fetch_youtube.py",
                                  "--deadline-seconds", "0"],
                                 capture_output=True, text=True, timeout=300).stdout)
check("预算=0 时 非resolve 模式照旧跳过", all("未抓取" in e for e in out1["errors"]),
      out1["errors"][:1])
if had and os.path.exists(bak): shutil.move(bak, cache)
elif not had and os.path.exists(cache): os.remove(cache)

print("\nS5 · 跨站跳转必须在发生时截住（真实踩到：/watch 302 到 google.com/sorry）")
import urllib.request, urllib.error
check("_NoOffsiteRedirect 装进了 opener",
      any(isinstance(h, Y._NoOffsiteRedirect) for h in Y._OPENER.handlers))

h = Y._NoOffsiteRedirect()
class _Req:  # 够用的假 Request
    def get_full_url(self): return "https://www.youtube.com/watch?v=x"
    def __getattr__(self, n): raise AttributeError(n)
try:
    h.redirect_request(_Req(), None, 302, "Found", {},
                       "https://www.google.com/sorry/index?continue=x")
    check("跳到 google.com/sorry 会抛 _OffsiteRedirect", False, "没抛异常")
except Y._OffsiteRedirect as e:
    check("跳到 google.com/sorry 会抛 _OffsiteRedirect", True)
    check("异常带上了目标 URL 便于排查", "google.com/sorry" in e.url, e.url)
except Exception as e:
    check("跳到 google.com/sorry 会抛 _OffsiteRedirect", False, f"{type(e).__name__}: {e}")

# 站内跳转不该被拦（youtube 自己的重定向很常见）
try:
    h.redirect_request(_Req(), None, 302, "Found", {}, "https://www.youtube.com/watch?v=y")
    check("站内跳转不拦（交给父类处理）", True)
except Y._OffsiteRedirect:
    check("站内跳转不拦（交给父类处理）", False, "误拦了 youtube 自己的跳转")
except Exception:
    check("站内跳转不拦（交给父类处理）", True)   # 父类因假 Request 而抛，说明没被我们拦下

# fetch_transcript 遇到跨站跳转要判 blocked，而不是 error
_saved = Y.fetch
def _boom(url, **kw):
    raise Y._OffsiteRedirect("https://www.google.com/sorry/index")
Y.fetch = _boom
try:
    txt, st = Y.fetch_transcript("VIDEOID1234")
finally:
    Y.fetch = _saved
check("被拦截页踢走 → 判 blocked（不是 error）", st == "blocked", st)
check("blocked 的下游文案指向限流而非「没字幕」",
      "限流" in G._NO_TRANSCRIPT_HINT["blocked"], G._NO_TRANSCRIPT_HINT["blocked"])

print(f"\n{ok} passed, {fail} failed")
sys.exit(1 if fail else 0)
