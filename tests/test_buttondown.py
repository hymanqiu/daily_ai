# -*- coding: utf-8 -*-
"""发给订阅者（Buttondown）：scripts/send_buttondown.py + 工作流。

核心不变量：草稿期次不发；默认只建草稿不群发；密钥只经 env、不出现在任何输出里；接口失败说人话。
全部离线：网络打桩。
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
import io, re, json, copy, types

sys.modules.setdefault("resend", types.ModuleType("resend"))
import send_buttondown as SB

ok = fail = 0
def check(name, cond, extra=""):
    global ok, fail
    if cond: ok += 1; print(f"  ✓ {name}")
    else:    fail += 1; print(f"  ✗ {name}  {extra}")

BASE = json.load(io.open(os.path.join(_ROOT, "data", "digest_2026-10-02.json"), encoding="utf-8"))
BASE.pop("status", None)
KEY = "bd-secret-key-123"

def run(argv, env, responder):
    """跑 main()：urlopen 打桩，返回 (退出码, stdout, stderr, 发出的请求列表)。"""
    sent = []
    class Resp:
        def __init__(self, code, body): self.status, self._b = code, json.dumps(body).encode()
        def read(self): return self._b
        def __enter__(self): return self
        def __exit__(self, *a): return False
    def fake(req, timeout=30):
        sent.append({"method": req.get_method(), "url": req.full_url, "auth": req.headers.get("Authorization"),
                     "live": req.get_header("X-buttondown-live-dangerously"),
                     "body": json.loads(req.data.decode()) if req.data else None})
        out = responder(req)
        if isinstance(out, Exception): raise out
        code, body = out
        if code >= 400:
            raise SB.urllib.error.HTTPError(req.full_url, code, "err", {}, io.BytesIO(json.dumps(body).encode()))
        return Resp(code, body)
    saved = (SB.urllib.request.urlopen, dict(os.environ), sys.argv, sys.stdout, sys.stderr)
    for k in ("BUTTONDOWN_API_KEY", "BUTTONDOWN_MODE", "SITE_BASE_URL"): os.environ.pop(k, None)
    os.environ.update(env); sys.argv = ["send_buttondown.py"] + argv
    SB.urllib.request.urlopen = fake; sys.stdout, sys.stderr = io.StringIO(), io.StringIO()
    try: code = SB.main(); out, err = sys.stdout.getvalue(), sys.stderr.getvalue()
    finally:
        SB.urllib.request.urlopen = saved[0]; os.environ.clear(); os.environ.update(saved[1]); sys.argv, sys.stdout, sys.stderr = saved[2:]
    return code, out, err, sent
def digest_file(d, name="bd_digest.json"):
    p = os.path.join(_TMP, name); json.dump(d, io.open(p, "w", encoding="utf-8"), ensure_ascii=False); return p
OK = lambda req: (201, {"id": "em_1"}) if req.get_method() == "POST" else (200, {"count": 7})

print("1. check 模式")
code, out, err, sent = run(["--mode", "check"], {"BUTTONDOWN_API_KEY": KEY}, OK)
check("只发 GET，不创建邮件", code == 0 and [s["method"] for s in sent] == ["GET", "GET"] and "订阅者：7" in out)
check("带 Token 认证头，走 api.buttondown.com/v1", all(s["auth"] == f"Token {KEY}" and s["url"].startswith("https://api.buttondown.com/v1/") for s in sent))
code, out, err, sent = run(["--mode", "check"], {"BUTTONDOWN_API_KEY": KEY}, lambda r: (401, {"detail": "Invalid token"}))
check("密钥无效 → 非 0，说人话", code == 1 and "密钥无效" in err and "401" in err)
code, out, err, sent = run(["--mode", "check"], {}, OK)
check("没有密钥：check 报错且不发请求", code == 1 and not sent)

print("1b. list 模式")
def LST(req):
    if "page=2" in req.full_url: return (200, {"count": 3, "next": None, "results": [{"email_address": "ab@x.com", "type": "unactivated", "creation_date": "2026-10-17T12:00:00Z"}]})
    return (200, {"count": 3, "next": "https://api.buttondown.com/v1/subscribers?page_size=100&page=2", "results": [
        {"email_address": "alice@qq.com", "type": "regular", "creation_date": "2026-10-18T01:00:00Z"},
        {"email_address": "bob.long@gmail.com", "type": "unactivated", "creation_date": "2026-10-17T13:00:00Z"}]})
code, out, err, sent = run(["--mode", "list"], {"BUTTONDOWN_API_KEY": KEY}, LST)
check("只发 GET，翻页读完；不带群发确认头", code == 0 and [s["method"] for s in sent] == ["GET", "GET"] and all(s["live"] is None for s in sent))
check("按状态统计", "regular: 1" in out and "unactivated: 2" in out and "总数（接口给的）：3" in out)
check("邮箱打码，不出现完整地址", "a***e@qq.com" in out and "b***g@gmail.com" in out and "a***@x.com" in out and "alice@qq.com" not in out and "bob.long" not in out)
code, out, err, sent = run(["--mode", "list"], {"BUTTONDOWN_API_KEY": KEY}, lambda r: (401, {"detail": "Invalid token"}))
check("list：密钥无效 → 非 0", code == 1 and "401" in err)
code, out, err, sent = run(["--mode", "list"], {}, OK)
check("list：没有密钥 → 非 0 且不发请求", code == 1 and not sent)
check("工作流里 list 与 check 一样不需要期次文件", 'MODE" = "list"' in io.open(".github/workflows/subscribers.yml", encoding="utf-8").read())

print("2. 建草稿 / 群发")
p = digest_file(dict(BASE, status="published"))
code, out, err, sent = run([p], {"BUTTONDOWN_API_KEY": KEY, "SITE_BASE_URL": "https://neuronxlab.com"}, OK)
b = sent[0]["body"]
check("建草稿不带「真的要发」的确认头", sent[0]["live"] is None)
check("默认模式是 draft：只建草稿不群发", code == 0 and len(sent) == 1 and b["status"] == "draft" and "未发出" in out)
check("主题 = 栏目名 · 日期 · 标题", b["subject"].startswith("一手 AI 日报 · 10月2日 · ") and "<" not in b["subject"])
check("正文是 <body> 内的片段（不带 html/head），并声明 plaintext 模式", b["body"].startswith("<!-- buttondown-editor-mode: plaintext -->") and "<html" not in b["body"].lower()
      and "<!doctype" not in b["body"].lower() and "<table" in b["body"])
check("正文带全文链接（新域名）", "https://neuronxlab.com/digests/digest_2026-10-02.html" in b["body"])
code, out, err, sent = run([p, "--mode", "send"], {"BUTTONDOWN_API_KEY": KEY}, OK)
check("--mode send → status=about_to_send", code == 0 and sent[0]["body"]["status"] == "about_to_send" and "群发" in out)
code, out, err, sent = run([p], {"BUTTONDOWN_API_KEY": KEY, "BUTTONDOWN_MODE": "send"}, OK)
check("--mode send 带上 X-Buttondown-Live-Dangerously（不带的话 Buttondown 回 400，邮件根本发不出去）", sent[0]["live"] == "true")
code, out, err, sent = run([p], {"BUTTONDOWN_API_KEY": KEY, "BUTTONDOWN_MODE": "send"}, OK)
check("BUTTONDOWN_MODE=send 等价", sent[0]["body"]["status"] == "about_to_send" and sent[0]["live"] == "true")
code, out, err, sent = run([p], {"BUTTONDOWN_API_KEY": KEY, "BUTTONDOWN_MODE": ""}, OK)
check("变量没设（空）→ 回落 draft", sent[0]["body"]["status"] == "draft")
code, out, err, sent = run([p, "--mode", "blast"], {"BUTTONDOWN_API_KEY": KEY}, OK)
check("未知模式 → 报错，不发请求", code == 1 and not sent)
legacy = digest_file(BASE, "bd_legacy.json")
code, out, err, sent = run([legacy], {"BUTTONDOWN_API_KEY": KEY}, OK)
check("旧期次（无 status = 已发布）可以发", code == 0 and len(sent) == 1)

print("3. 闸门与失败")
dr = digest_file(dict(BASE, status="draft"), "bd_draft.json")
for mode in ("draft", "send"):
    code, out, err, sent = run([dr, "--mode", mode], {"BUTTONDOWN_API_KEY": KEY}, OK)
    check(f"草稿期次 + {mode}：不发，不发请求", code == 1 and not sent and "还是草稿" in err)
code, out, err, sent = run([p], {}, OK)
check("没有密钥：跳过并以 0 退出（不拖垮发布流程）", code == 0 and not sent and "跳过" in err)
code, out, err, sent = run([p], {"BUTTONDOWN_API_KEY": KEY}, lambda r: (403, {"detail": "Upgrade required"}))
check("接口拒绝 → 非 0，给出原因", code == 1 and "403" in err and "Upgrade required" in err)
code, out, err, sent = run([p], {"BUTTONDOWN_API_KEY": KEY}, lambda r: OSError("dns failure"))
check("连不上 → 非 0，不抛堆栈", code == 1 and "连不上" in err)
code, out, err, sent = run([p, "--mode", "send"], {"BUTTONDOWN_API_KEY": KEY}, lambda r: (400, {"detail": KEY + " leaked?"}))
check("任何输出里都不出现完整响应之外的密钥来源（脚本自己不打印密钥）", KEY not in out and "Token" not in out + err)

print("4. 工作流与文档")
rv = io.open(".github/workflows/review.yml", encoding="utf-8").read()
step = rv[rv.index("发给订阅者（Buttondown；仅本次刚发布时）"):]
check("review.yml：只在本次刚发布时发给订阅者，且在读者邮件步骤之后", "if: steps.pub.outputs.published_now == 'true'" in step and rv.index("send_email.py") < rv.index("send_buttondown.py"))
check("review.yml：密钥来自 secrets，模式来自仓库变量，非阻断", "BUTTONDOWN_API_KEY: ${{ secrets.BUTTONDOWN_API_KEY }}" in step and "BUTTONDOWN_MODE: ${{ vars.BUTTONDOWN_MODE }}" in step and "continue-on-error: true" in step)
sw = io.open(".github/workflows/subscribers.yml", encoding="utf-8").read()
check("subscribers.yml：手动触发，默认 check，输入只经 env", "workflow_dispatch" in sw and "default: 'check'" in sw and "MODE: ${{ inputs.mode }}" in sw and "INPUT_DATE: ${{ inputs.date }}" in sw
      and not [l for l in sw.splitlines() if "${{ inputs." in l and not re.match(r"^\s+[A-Z_]+: \$\{\{ inputs\.\w+ \}\}$", l)])
check("subscribers.yml 只读仓库", "contents: read" in sw)
guide, readme = io.open("部署指南.md", encoding="utf-8").read(), io.open("README.md", encoding="utf-8").read()
check("部署指南说明 BUTTONDOWN_MODE 的两个取值与切换方法", "### 发给订阅者（Buttondown）" in guide and "BUTTONDOWN_MODE" in guide and "gh variable set BUTTONDOWN_MODE --body send" in guide)
check("README 列出脚本与工作流", "`scripts/send_buttondown.py`" in readme and "`.github/workflows/subscribers.yml`" in readme)
doc = SB.__doc__
check("脚本 docstring 列出各模式", all(m in doc for m in SB.MODES))

# ── 群发失败要让作者知道 ──
print("群发失败 → 告警作者（那一步非阻断，工作流不会变红）")
import types as _types
sys.modules.setdefault("resend", _types.ModuleType("resend"))
import notify_failure as NF
subj, body = NF.message("subscribers", "data/digest_2026-10-04.json", "https://github.com/o/r/actions/runs/1")
check("告警说清：已发布、订阅者没收到、哪一期", "订阅者邮件没发出去" in subj and "digest_2026-10-04.json" in subj
      and "已经发布" in body and "订阅者没有收到" in body)
check("告警带运行日志链接和补发办法", "https://github.com/o/r/actions/runs/1" in body and "发给订阅者（Buttondown）" in body and "send" in body)
check("期次文件名被转义", "<script>" not in NF.message("subscribers", "<script>x</script>.json", "u")[1])
subj0, body0 = NF.message("", "", "https://github.com/o/r/actions/runs/1")
check("不带参数仍是「当天没出刊」的告警", "未出刊" in subj0 and "没能出刊" in body0)
for wf, var in (("review.yml", "$DIGEST"), ("weekly.yml", "$FILE")):
    w = io.open(os.path.join(".github", "workflows", wf), encoding="utf-8").read()
    a, b = w.index("python scripts/send_buttondown.py"), w.index("python scripts/notify_failure.py subscribers")
    step = w[w.rindex("- name:", 0, a):a]
    check(f"{wf}：群发那一步有 id 且仍是非阻断", "id: subscribers" in step and "continue-on-error: true" in step)
    alert = w[w.rindex("- name:", 0, b):b + 80]
    check(f"{wf}：只在群发失败时告警，带 Resend 三个密钥，自身也非阻断", a < b and "if: steps.subscribers.outcome == 'failure'" in alert
          and all(k in alert for k in ("RESEND_API_KEY", "FROM_EMAIL", "TO_EMAIL")) and "continue-on-error: true" in alert and f'subscribers "{var}"' in alert)
guide = io.open("部署指南.md", encoding="utf-8").read()
check("部署指南写了群发失败会告警", "订阅者邮件没发出去" in guide)

print(f"\n{ok} passed, {fail} failed")
sys.exit(1 if fail else 0)
