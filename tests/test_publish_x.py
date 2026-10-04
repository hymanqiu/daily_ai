# -*- coding: utf-8 -*-
"""把 X thread 发出去：scripts/publish_x.py + .github/workflows/post-x.yml。

核心不变量：
  1. 默认只演练，不调用 API；真发必须明确 --mode post；
  2. 草稿 / 没有 SITE_BASE_URL / 超字数 → 拒绝；
  3. 同一期同一语言只发一次；中途失败留下断点，再跑从断点续发，绝不重发前面的；
  4. 密钥只经 env，不出现在任何输出里；
  5. 发帖记录 x_posted 不影响任何渲染。
全部离线：X 客户端用假的。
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
os.environ["SITE_DIR"] = os.path.join(_TMP, "site_x_test")
import io, re, json, copy, shutil, types
from types import SimpleNamespace

sys.modules.setdefault("resend", types.ModuleType("resend"))
import publish_x as PX
import build_x_thread as X
import build_site as BS
from set_take import TakeError

ok = fail = 0
def check(name, cond, extra=""):
    global ok, fail
    if cond: ok += 1; print(f"  ✓ {name}")
    else:    fail += 1; print(f"  ✗ {name}  {extra}")

SITE = "https://ai.example.com"
SECRETS = ("k-key-AAA", "k-secret-BBB", "k-token-CCC", "k-tsecret-DDD")
BASE = json.load(io.open(os.path.join(_ROOT, "data", "digest_2026-10-02.json"), encoding="utf-8"))
BASE.pop("my_take", None); BASE.pop("x_posted", None); BASE["status"] = "published"
DD = os.path.join(_TMP, "x_data")

class FakeClient:
    """记录每次 create_tweet；fail_at = 第几次调用抛异常（从 1 数）。"""
    def __init__(self, fail_at=None, no_id_at=None, start=1000):
        self.calls, self.fail_at, self.no_id_at, self.n = [], fail_at, no_id_at, start
    def create_tweet(self, text, in_reply_to_tweet_id=None):
        self.calls.append({"text": text, "reply": in_reply_to_tweet_id})
        if self.fail_at == len(self.calls): raise RuntimeError("403 Forbidden: duplicate content")
        self.n += 1
        return SimpleNamespace(data={} if self.no_id_at == len(self.calls) else {"id": self.n})

def fresh(digest=None, name="digest_2026-10-02.json"):
    shutil.rmtree(DD, ignore_errors=True); os.makedirs(DD)
    p = os.path.join(DD, name)
    io.open(p, "w", encoding="utf-8").write(json.dumps(digest or BASE, ensure_ascii=False, indent=2))
    return p

def run(argv, client=None, env=None, factory_boom=False):
    saved = (dict(os.environ), sys.stdout, sys.stderr)
    for k in ("SITE_BASE_URL", "SUBSCRIBE_URL", "X_MODE", "X_LANG", "GITHUB_OUTPUT", "GITHUB_STEP_SUMMARY") + PX.ENV_KEYS: os.environ.pop(k, None)
    os.environ.update({"SITE_BASE_URL": SITE, **(env or {})})
    sys.stdout, sys.stderr = io.StringIO(), io.StringIO()
    made = []
    def factory():
        made.append(1)
        if factory_boom: raise AssertionError("演练 / 被拒时不该建客户端")
        return client
    try: code = PX.main(argv, client_factory=None if client == "REAL" else factory); out, err = sys.stdout.getvalue(), sys.stderr.getvalue()
    finally:
        sys.stdout, sys.stderr = saved[1], saved[2]; os.environ.clear(); os.environ.update(saved[0])
    return code, out, err, bool(made)
def load(p): return json.load(io.open(p, encoding="utf-8"))
def expected(digest, lang="zh"):
    return X.build_thread(digest, SITE, "", lang)[0]

print("1. 演练（默认）")
p = fresh(); before = io.open(p, encoding="utf-8").read()
code, out, err, made = run([p], factory_boom=True)
check("默认 dry-run：不建客户端、不改文件、退出码 0", code == 0 and not made and io.open(p, encoding="utf-8").read() == before)
check("演练打印每一条、加权字数、估算费用与闸门结论", f"{len(expected(BASE))} 条" in out and "估算费用" in out and "闸门全部通过" in out and "[1/" in out)
check("估算费用：带链接的帖 0.20，其余 0.015", abs(PX.estimate_cost(["a", "b https://x.com/y"]) - 0.215) < 1e-9)
tw = expected(BASE)
check("费用估算与 thread 吻合（末帖有链接）", abs(PX.estimate_cost(tw) - (0.015 * (len(tw) - 1) + 0.20)) < 1e-9)
out_f, sum_f = os.path.join(_TMP, "x_gh_out.txt"), os.path.join(_TMP, "x_gh_sum.md")
for f in (out_f, sum_f):
    if os.path.exists(f): os.remove(f)
run([p], env={"GITHUB_STEP_SUMMARY": sum_f})
s = io.open(sum_f, encoding="utf-8").read()
check("演练也把完整 thread 写进 Job Summary（手机上能先看）", "演练（未发出）" in s and tw[0].splitlines()[0] in s and "估算费用" in s)

print("2. 闸门")
code, out, err, made = run([fresh(dict(BASE, status="draft"))], factory_boom=True)
check("草稿期次：演练就提示会被拒，退出码 1", code == 1 and "草稿" in err and not made)
code, out, err, made = run([fresh(), "--mode", "post"], env={"SITE_BASE_URL": ""}, client=FakeClient(), factory_boom=True)
check("没有 SITE_BASE_URL：真发被拒，且没建客户端", code == 1 and "SITE_BASE_URL" in err and not made)
code, out, err, made = run([fresh(dict(BASE, status="draft")), "--mode", "post"], client=FakeClient(), factory_boom=True)
check("草稿 + 真发：被拒", code == 1 and "草稿" in err and not made)
no_en = copy.deepcopy(BASE)
for k in [k for k in no_en if k.endswith("_en")]: no_en.pop(k)
code, out, err, made = run([fresh(no_en), "--lang", "en", "--mode", "post"], client=FakeClient(), factory_boom=True)
check("没有英文版：英文 thread 被拒", code == 1 and "没有英文版" in err and not made)
long_tw = ["短", "长" * 200]
check("preflight：超字数 / 不足 2 条都拦下", any("X 会拒收" in x for x in PX.preflight(BASE, "zh", long_tw, SITE)) and any("不到 2 条" in x for x in PX.preflight(BASE, "zh", ["只有一条"], SITE)))
check("未知 mode / lang → 报错", run([fresh(), "--mode", "blast"])[0] == 1 and run([fresh(), "--lang", "fr"])[0] == 1)
check("没有 digest → 清晰报错不抛堆栈", (lambda r: r[0] == 1 and "Traceback" not in r[2])(run(["--data-dir", os.path.join(_TMP, "nope_x")])))

print("3. 真发")
p = fresh(); orig = load(p); c = FakeClient()
code, out, err, made = run([p, "--mode", "post"], client=c, env={"GITHUB_OUTPUT": out_f, "GITHUB_STEP_SUMMARY": sum_f})
check("按顺序发出全部条数，文字与手动版 thread 逐条相同", code == 0 and [x["text"] for x in c.calls] == tw, [x["text"][:20] for x in c.calls])
check("第 1 条不是回复，之后每条回复上一条（串成 thread）", c.calls[0]["reply"] is None and all(c.calls[i]["reply"] == str(1000 + i) for i in range(1, len(c.calls))))
d = load(p); st = d["x_posted"]["zh"]
check("发完记录 x_posted.zh：每条 id、条数、done、时间", st["ids"] == [str(1001 + i) for i in range(len(tw))] and st["total"] == len(tw) and st["done"] is True
      and re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ", st["updated_at"]))
check("digest 其余字段原样（只多了 x_posted）", {k: v for k, v in d.items() if k != "x_posted"} == orig and list(d.keys())[:-1] == list(orig.keys()))
check("写回格式一致（ensure_ascii=False, indent=2）", "\\u" not in io.open(p, encoding="utf-8").read())
go = io.open(out_f, encoding="utf-8").read(); gs = io.open(sum_f, encoding="utf-8").read()
check("GITHUB_OUTPUT：posted / date / first_id", "posted=true" in go and "date=2026-10-02" in go and "first_id=1001" in go)
check("Summary 列出每条帖子的链接", "已发出" in gs and "https://x.com/i/web/status/1001" in gs and f"status/{1000 + len(tw)}" in gs)
check("输出里没有任何密钥", not [k for k in SECRETS if k in out + err + gs + go])

print("4. 只发一次")
c2 = FakeClient(start=5000)
code, out, err, made = run([p, "--mode", "post"], client=c2, factory_boom=True)
check("已发完的同一期同一语言：拒绝，不建客户端", code == 1 and "已经发过了" in err and "--force" in err and not made and not c2.calls)
code, out, err, made = run([p, "--mode", "post", "--force"], client=c2)
check("--force 才会整个重发，并覆盖记录", code == 0 and len(c2.calls) == len(tw) and c2.calls[0]["reply"] is None and load(p)["x_posted"]["zh"]["ids"][0] == "5001")
code, out, err, made = run([p], factory_boom=True)
check("演练里已发过的期次也会提示", code == 1 and "已经发过了" in err)

print("5. 断点续发")
p = fresh(); c = FakeClient(fail_at=4)
code, out, err, made = run([p, "--mode", "post"], client=c)
st = load(p)["x_posted"]["zh"]
check("第 4 条失败：退出码 1，说明停在哪、已发多少", code == 1 and "第 4/" in err and "已发的 3 条已记录" in err and "RuntimeError" in err, err)
check("已发的 3 条的 id 已落盘，done=False", st["ids"] == ["1001", "1002", "1003"] and st["done"] is False)
c = FakeClient(start=2000)
code, out, err, made = run([p, "--mode", "post"], client=c)
st = load(p)["x_posted"]["zh"]
check("再跑：只发剩下的，第一条回复断点那条（1003）", code == 0 and len(c.calls) == len(tw) - 3 and c.calls[0]["reply"] == "1003" and c.calls[0]["text"] == tw[3])
check("续发后记录完整：旧 id + 新 id，done=True，started_at 保留", st["ids"][:3] == ["1001", "1002", "1003"] and len(st["ids"]) == len(tw) and st["done"] is True and st["started_at"])
p = fresh(); run([p, "--mode", "post"], client=FakeClient(fail_at=3))
changed = load(p); changed["my_take"] = {"zh": "新加的判断。", "en": "A new take.", "approved": True}
io.open(p, "w", encoding="utf-8").write(json.dumps(changed, ensure_ascii=False, indent=2))
c = FakeClient()
code, out, err, made = run([p, "--mode", "post"], client=c, factory_boom=True)
check("断点之后这期内容变了（条数不同）：拒绝续发，免得拼出乱 thread", code == 1 and "内容变了" in err and not c.calls and not made)
p = fresh(); c = FakeClient(no_id_at=2)
code, out, err, made = run([p, "--mode", "post"], client=c)
check("接口没返回 id：停下并说明，已记录的只有确认过的", code == 1 and "没拿到 id" in err and load(p)["x_posted"]["zh"]["ids"] == ["1001"])

print("5b. 失败原因翻译成人话")
class HttpErr(Exception):
    def __init__(self, msg, code): super().__init__(msg); self.response = SimpleNamespace(status_code=code)
cases = [
    (HttpErr("403 Forbidden\nYour client app is not configured with the appropriate oauth1 app permissions for this endpoint.", 403), "Read and write", "重新生成"),
    (HttpErr("401 Unauthorized\nUnauthorized", 401), "密钥或令牌无效", "四个 X_*"),
    (HttpErr("402 Payment Required\nCreditsDepleted", 402), "余额不足", "Credits"),
    (RuntimeError("Your account has no credits left"), "余额不足", "充值"),
    (HttpErr("429 Too Many Requests", 429), "限流", "断点"),
    (HttpErr("403 Forbidden\nYou are not allowed to create a Tweet with duplicate content.", 403), "重复内容", "太像"),
]
for exc, a, b in cases:
    msg = PX.explain_error(exc)
    check(f"{type(exc).__name__}: {str(exc).splitlines()[0][:40]} → 给出处理办法", a in msg and b in msg and "\n" not in msg, msg)
check("无法识别的错误：原样给出类型和文字，不编原因", PX.explain_error(ValueError("weird")) == "ValueError: weird")
check("权限问题优先于通用的 403 判断", "Read and write" in PX.explain_error(HttpErr("403 Forbidden oauth1 app permissions", 403)))
p = fresh(); c = FakeClient(fail_at=1)
c.create_tweet_orig = c.create_tweet
def deny(text, in_reply_to_tweet_id=None): raise HttpErr("402 Payment Required\nCreditsDepleted", 402)
c.create_tweet = deny
code, out, err, made = run([p, "--mode", "post"], client=c)
check("余额为 0 的真实场景：退出码 1、提示充值、一条都没记录（下次从头发）", code == 1 and "余额不足" in err and "已发的 0 条" in err and "x_posted" not in load(p) or code == 1 and "余额不足" in err and load(p).get("x_posted", {}).get("zh", {}).get("ids", []) == [])

print("6. 语言")
p = fresh(); c = FakeClient()
code, *_ = run([p, "--mode", "post", "--lang", "en"], client=c)
d = load(p)
check("英文 thread 发的是英文，记录在 x_posted.en，中文那份不受影响", code == 0 and [x["text"] for x in c.calls] == expected(BASE, "en") and "en" in d["x_posted"] and "zh" not in d["x_posted"])
c = FakeClient(start=7000)
code, *_ = run([p, "--mode", "post", "--lang", "zh"], client=c)
check("同一期中文、英文各发一次互不影响", code == 0 and set(load(p)["x_posted"]) == {"zh", "en"})
code, out, err, made = run([p], env={"X_LANG": "en"}, factory_boom=True)
check("X_LANG / X_MODE 环境变量等价于参数", code == 1 and "en" in out and "已经发过了" in err)

print("7. 密钥与客户端")
saved = dict(os.environ)
for k in PX.ENV_KEYS: os.environ.pop(k, None)
os.environ["X_API_KEY"] = SECRETS[0]
try: PX.make_client(); msg = ""
except TakeError as e: msg = str(e)
os.environ.clear(); os.environ.update(saved)
check("缺密钥：列出缺哪几个，不回显已设置的那个", "X_API_SECRET" in msg and "X_ACCESS_TOKEN" in msg and "X_ACCESS_SECRET" in msg and SECRETS[0] not in msg and "X_API_KEY" not in msg.replace("X_API_KEY / ", ""))
p = fresh()
code, out, err, made = run([p, "--mode", "post"], client="REAL", env={})      # 不注入假客户端：走真实 make_client
check("真发但没配密钥：退出码 1、说人话，文件没被动", code == 1 and "缺少 X 密钥" in err and "x_posted" not in load(p))

print("8. 不影响渲染")
d1 = copy.deepcopy(BASE); d2 = dict(copy.deepcopy(BASE), x_posted={"zh": {"ids": ["1"], "total": 1, "done": True}})
check("x_posted 不影响网页渲染", BS.render_page(d1, "2026-10-02", "zh", site_base=SITE) == BS.render_page(d2, "2026-10-02", "zh", site_base=SITE))

print("9. 工作流与文档")
wf = io.open(".github/workflows/post-x.yml", encoding="utf-8").read()
check("手动触发，默认 dry-run + zh", "workflow_dispatch" in wf and "schedule" not in wf and "default: 'dry-run'" in wf and "default: 'zh'" in wf)
check("输入只经 env，run 文本里没有 ${{ }} 表达式", not [l for l in wf.splitlines() if "${{ inputs." in l and not re.match(r"^\s+[A-Z_]+: \$\{\{ inputs\.\w+ \}\}$", l)])
check("四个 X 密钥来自 secrets，SITE_BASE_URL / SUBSCRIBE_URL 传入", all(f"{k}: ${{{{ secrets.{k} }}}}" in wf for k in PX.ENV_KEYS) and "SITE_BASE_URL: ${{ secrets.SITE_BASE_URL }}" in wf)
check("tweepy 只在真发时安装", "if: inputs.mode == 'post'" in wf and "pip install --quiet tweepy" in wf)
check("发帖记录即使上一步失败也提交（if: always），且只在真发时", "if: always() && inputs.mode == 'post'" in wf and "git add \"$DIGEST\"" in wf and "git pull --rebase --autostash && git push" in wf)
check("与审核 / 重发同一并发组", re.search(r"concurrency:\n\s+group: take-publish\n\s+cancel-in-progress: false", wf) is not None and "contents: write" in wf)
check("date 经校验后才拼路径", "[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]) ;;" in wf)
guide, readme = io.open("部署指南.md", encoding="utf-8").read(), io.open("README.md", encoding="utf-8").read()
check("部署指南有 X 自动发帖一节：账号 / 应用权限 / 四个密钥 / 费用 / 断点续发", "### X 自动发帖" in guide and "X_ACCESS_SECRET" in guide and "读写" in guide and "0.015" in guide and "断点" in guide and "post-x.yml" in guide)
check("README 列出脚本与工作流", "`scripts/publish_x.py`" in readme and "`.github/workflows/post-x.yml`" in readme)
check("脚本 docstring 写明默认只演练、闸门与费用", all(s in PX.__doc__ for s in ("dry-run", "只发一次", "断点", "0.015", "--mode post")))

shutil.rmtree(DD, ignore_errors=True)
print(f"\n{ok} passed, {fail} failed")
sys.exit(1 if fail else 0)
