# -*- coding: utf-8 -*-
"""编辑台的「翻译成英文」、X thread 视图、公众号版链接；以及订阅者邮件不带公众号版按钮。

核心不变量：
  1. 只翻译「中文改了、英文没改」的地方：你手改过的英文、被删掉的条目、没有英文版的位置都不碰；
  2. 译文只回给页面填进英文栏——翻译接口自己不保存、不推送；模型回复不合格的那几处不采用；
  3. 密钥只交给 OpenAI 客户端：不进提示词、不进报错、不回给页面；
  4. 公众号版是作者的工作页：作者那封邮件有按钮，发给订阅者的那封没有；
  5. 编辑台里的 X thread 与工作流写进仓库的那份出自同一个函数，未批准的判断不进 thread。
全部离线：模型调用一律打桩，远端是临时目录里的裸仓库。
"""

# ── 路径自举 ──
import os, sys, tempfile
_HERE = os.path.dirname(os.path.abspath(__file__))
_ROOT = os.path.dirname(_HERE)
sys.path.insert(0, os.path.join(_ROOT, "scripts"))
os.chdir(_ROOT)
_TMP = os.path.join(tempfile.gettempdir(), "daily_ai_tests", "desk_translate")
import io, re, json, copy, types, shutil, secrets, threading, subprocess, http.client
shutil.rmtree(_TMP, ignore_errors=True)
os.makedirs(_TMP)
ORIGIN, WORK = os.path.join(_TMP, "origin.git"), os.path.join(_TMP, "work")
ENVF = os.path.join(_TMP, "dotenv")
os.environ.update(DESK_REPO=WORK, DESK_DIR=os.path.join(_TMP, "desk"), DESK_AUTH_FILE=os.path.join(_TMP, "auth.json"),
                  DESK_ENV_FILE=ENVF, SITE_DIR=os.path.join(_TMP, "site"),
                  YOUTUBE_CACHE_PATH=os.path.join(_TMP, "yt_cache_test.json"))
for k in ("OPENAI_API_KEY", "OPENAI_MODEL", "SITE_BASE_URL", "SUBSCRIBE_URL"):
    os.environ.pop(k, None)
sys.modules.setdefault("resend", types.ModuleType("resend"))

import desk_issues as DI
import desk_translate as DT
import desk_auth as DA
import desk_page
import admin as A
import send_email as SE
import send_buttondown as SB
import notify_review as NR
import build_x_thread as BX
import brand

ok = fail = 0
def check(name, cond, extra=""):
    global ok, fail
    if cond: ok += 1; print(f"  ✓ {name}")
    else:    fail += 1; print(f"  ✗ {name}  {extra}")
def raises(fn, needle=""):
    try: fn()
    except DI.DeskError as e: return needle in str(e)
    return False
def git(cwd, *args):
    r = subprocess.run(["git", "-C", cwd, *args], capture_output=True, text=True)
    assert r.returncode == 0, (args, r.stderr)
    return r.stdout.strip()

D = "2026-10-02"
SRC = json.load(io.open(os.path.join(_ROOT, "data", "digest_2026-10-02.json"), encoding="utf-8"))
issue = copy.deepcopy(SRC); issue.update(date=D, status="draft"); issue.pop("published_at", None)
issue["my_take"] = {"zh": "AI 起草的中文判断。", "en": "AI drafted take.", "approved": False}
issue["themes"][0]["items"][0].pop("tag_en", None)                 # 这一条没有英文标签
subprocess.run(["git", "init", "-q", "--bare", ORIGIN], check=True)
git(ORIGIN, "symbolic-ref", "HEAD", "refs/heads/main")
subprocess.run(["git", "clone", "-q", ORIGIN, WORK], check=True, capture_output=True)   # 空仓库的提示不用打出来
git(WORK, "config", "user.name", "Author"); git(WORK, "config", "user.email", "author@example.invalid")
git(WORK, "checkout", "-q", "-b", "main")
os.makedirs(os.path.join(WORK, "data"))
io.open(os.path.join(WORK, "data", f"digest_{D}.json"), "w", encoding="utf-8").write(json.dumps(issue, ensure_ascii=False, indent=2) + "\n")
git(WORK, "add", "-A"); git(WORK, "commit", "-q", "-m", "seed"); git(WORK, "push", "-q", "origin", "main")
DI.fetch()
base, blob, raw = DI.read_base(D)
T0, I0 = base["themes"][0], base["themes"][0]["items"][0]
check("测试用的是临时仓库", DI.repo() == WORK != _ROOT)

# ── 1. 密钥与模型 ──────────────────────────────────────────────
print("1. 密钥：环境变量优先，其次 .env；不存在就说没有")
check("没有 .env、没有环境变量 → 不可用", DT.settings() == ("", DT.DEFAULT_MODEL) and not DT.ready())
KEY = "sk-test-" + secrets.token_hex(12)
io.open(ENVF, "w", encoding="utf-8").write(f"# 注释\n\nOPENAI_API_KEY='{KEY}'\nexport OPENAI_MODEL=model-from-file\nBROKEN LINE\nEMPTY=\n")
check(".env：去引号、认 export、跳过注释和坏行", DT.read_env_file() == {"OPENAI_API_KEY": KEY, "OPENAI_MODEL": "model-from-file", "EMPTY": ""})
check("读到密钥与模型", DT.settings() == (KEY, "model-from-file") and DT.ready())
os.environ["OPENAI_MODEL"] = "model-from-env"
check("环境变量优先于 .env", DT.settings() == (KEY, "model-from-env"))
os.environ.pop("OPENAI_MODEL")
check("默认模型与 generate_brief 一致", f'"{DT.DEFAULT_MODEL}"' in io.open("scripts/generate_brief.py", encoding="utf-8").read())
check("真实仓库的 .env 被 git 忽略", subprocess.run(["git", "check-ignore", "-q", ".env"]).returncode == 0)

# ── 2. 翻译哪些地方 ────────────────────────────────────────────
print("2. 只翻译「中文改了、英文没改」的地方")
payload = {"set": {
    "headline": "改过的大标题",                                   # → 译
    "tldr": "改过的速览", "tldr_en": "My own English TL;DR",      # 英文我自己改了 → 不译
    "themes.0.items.0.summary": "改过的正文 <span class='term'>术语</span>",   # → 译
    "themes.0.items.0.tag": "改过的标签",                          # 这一条原来没有英文标签 → 不凭空造
    "themes.0.items.0.url": "https://example.com/new",            # 没有英文版的字段
    "themes.0.emoji": "🧪",
    "themes.1.title": "要被删掉的专题里的修改",                    # 所在专题被删 → 不译
    "watchlist.0": "改过的观察清单",                               # → 译
    "keywords.0.term_en": "Only English edited",                   # 只改了英文 → 没有要译的
}, "remove": ["themes.1"], "take": {"zh": "我改写的判断。", "en": "AI drafted take.", "approved": True}}
draft = DI.make_draft(base, blob, payload)
todo = DT.jobs(base, draft)
check("选中的正是这四处", set(todo) == {"headline_en", "themes.0.items.0.summary_en", "watchlist_en.0", "my_take.en"}, sorted(todo))
check("个数与 stale_english 一致", len(todo) == DI.stale_english(base, draft))
j = todo["themes.0.items.0.summary_en"]
check("每处带：新中文 / 原中文 / 原英文 / 位置", j["zh"].startswith("改过的正文") and j["old_zh"] == I0["summary"] and j["old_en"] == I0["summary_en"] and I0["title"] in j["where"])
check("判断：注明是第一人称", "第一人称" in todo["my_take.en"]["where"] and todo["my_take.en"]["old_en"] == "AI drafted take.")
t2 = DI.make_draft(base, blob, {"take": {"zh": "我改写的判断。", "en": "I rewrote the English too.", "approved": False}})
check("判断的英文我自己改了 → 不译", DT.jobs(base, t2) == {})
check("没有改动 → 没有要译的", DT.jobs(base, {}) == {} and DT.jobs(base, None) == {})
check("英文路径换算", DT.en_path("headline") == "headline_en" and DT.en_path("watchlist.3") == "watchlist_en.3" and DT.en_path("themes.0.items.1.title") == "themes.0.items.1.title_en")

# ── 3. 提示词与回复 ────────────────────────────────────────────
print("3. 提示词与每日出刊同源；回复不合格的不采用")
prompt = DT.build_prompt(todo)
check("带上 translate-digest.md 的翻译铁律", "翻译铁律" in prompt and "只翻译，不新增" in prompt and "保留行内高亮标签" in prompt)
check("带上原英文，并要求只改变了的地方", I0["summary_en"][:40] in prompt and "只改中文里变了的地方" in prompt)
check("提示词里没有密钥", KEY not in prompt)
good = {"headline_en": " Edited headline ", "themes.0.items.0.summary_en": "Edited body <span class='term'>term</span>",
        "watchlist_en.0": "Edited watch item", "my_take.en": "My rewritten take.", "status": "published", "headline": "x"}
done, missed = DT.parse_reply("```json\n" + json.dumps(good, ensure_ascii=False) + "\n```", todo)
check("认围栏里的 JSON；只取问过的键；去掉两头空白", set(done) == set(todo) and done["headline_en"] == "Edited headline" and not missed)
bad = {"headline_en": "", "themes.0.items.0.summary_en": 123, "watchlist_en.0": "这一条模型没有翻译还是中文", "my_take.en": "x" * (DI.MAX_FIELD_CHARS + 1)}
done, missed = DT.parse_reply(json.dumps(bad, ensure_ascii=False), todo)
check("空的 / 不是文字 / 还是中文 / 超长 → 都不采用，并列出位置", done == {} and len(missed) == 4 and "大标题" in missed)
check("英文里夹个别中文专名不算没翻", DT.parse_reply(json.dumps({"headline_en": "Alibaba ships Tongyi Qianwen (通义千问) 3.0 for enterprise agents"}, ensure_ascii=False), {"headline_en": todo["headline_en"]})[0] != {})
check("少给了键 → 那一处记为没译出来", DT.parse_reply('{"headline_en": "Only one"}', todo)[1].__len__() == 3)
for junk in ("", "抱歉，我无法完成", "[1, 2]", "{broken"):
    check(f"回复不是 JSON 对象（{junk[:8]!r}）→ 报错、不改任何英文", raises(lambda: DT.parse_reply(junk, todo), "不是预期的格式"))

# ── 4. translate ───────────────────────────────────────────────
print("4. translate：调用一次模型，结果分成字段与判断")
calls = []
def fake(prompt, key, model): calls.append((prompt, key, model)); return json.dumps(good, ensure_ascii=False)
r = DT.translate(base, draft, call=fake)
check("一次调用，带的是 .env 里的密钥和模型", len(calls) == 1 and calls[0][1] == KEY and calls[0][2] == "model-from-file")
check("返回：字段译文 + 判断译文 + 个数", r["count"] == 4 and r["take_en"] == "My rewritten take." and set(r["set"]) == {"headline_en", "themes.0.items.0.summary_en", "watchlist_en.0"} and r["missed"] == [])
check("译文的路径都在可改字段的白名单里", all(DI._matches(p, DI.SET_PATTERNS) for p in r["set"]))
check("译文交回 make_draft 能通过校验，且不再有「英文没跟上」", DI.stale_english(base, DI.make_draft(base, blob, {
    "set": dict(payload["set"], **r["set"]), "remove": payload["remove"], "take": dict(payload["take"], en=r["take_en"])})) == 0)
calls.clear()
check("没有要译的 → 不调用模型", DT.translate(base, {}, call=fake)["count"] == 0 and not calls)
emptied = DI.make_draft(base, blob, {"set": {"subhead": "", "themes.0.lead": "", "themes.0.lead_en": "I keep my own lead"}})
r2 = DT.translate(base, emptied, call=fake)
check("中文清空了 → 英文跟着清空，不问模型；自己改过英文的不动", r2["set"] == {"subhead_en": ""} and r2["count"] == 1 and not calls, r2)
r3 = DT.translate(base, DI.make_draft(base, blob, {"set": {"subhead": "", "headline": "改过的大标题"}}), call=fake)
check("清空与翻译可以同一次完成", r3["set"].get("subhead_en") == "" and r3["set"].get("headline_en") == "Edited headline" and r3["count"] == 2)
def boom(prompt, key, model): raise RuntimeError(f"401 Incorrect API key provided: {key}")
try: DT.translate(base, draft, call=boom); msg = ""
except DI.DeskError as e: msg = str(e)
check("模型报错 → 人话错误，且把密钥遮掉", "翻译请求失败" in msg and KEY not in msg and "***" in msg, msg)
os.remove(ENVF)
real_call = DT._call_openai
DT._call_openai = lambda *a: (_ for _ in ()).throw(AssertionError("没有密钥时不该发请求"))
check("没有密钥 → 说明去 .env 里配，不发请求", raises(lambda: DT.translate(base, draft), ".env"))
DT._call_openai = real_call
io.open(ENVF, "w", encoding="utf-8").write(f"OPENAI_API_KEY={KEY}\n")

# ── 5. HTTP ────────────────────────────────────────────────────
print("5. 接口：要登录；只回译文，不保存、不推送")
PW = secrets.token_urlsafe(12)
DA.save_auth(DA.hash_password(PW, iters=1000))
DI.gh_ready = lambda runner=None: True
DT._call_openai = fake
server = A.make_server("127.0.0.1", 0, DA.load_auth())
PORT = server.server_address[1]
threading.Thread(target=server.serve_forever, daemon=True).start()
def req(method, path, body=None, cookie=None):
    conn = http.client.HTTPConnection("127.0.0.1", PORT, timeout=30)
    headers = {"Host": f"127.0.0.1:{PORT}"}
    if cookie: headers["Cookie"] = cookie
    data = None
    if method == "POST":
        data = json.dumps(body if body is not None else {}).encode("utf-8"); headers["Content-Type"] = "application/json"
    conn.request(method, path, body=data, headers=headers)
    resp = conn.getresponse(); rawb = resp.read().decode("utf-8"); conn.close()
    try: jj = json.loads(rawb)
    except ValueError: jj = None
    return resp.status, dict(resp.getheaders()), rawb, jj
tip0 = git(ORIGIN, "rev-parse", "main"); calls.clear()
check("未登录 → 401，且没有调用模型", req("POST", "/api/issue/translate", dict(payload, date=D))[0] == 401 and not calls)
COOKIE = req("POST", "/api/login", {"password": PW})[1]["Set-Cookie"].split(";")[0]
st, _, rawb, jj = req("POST", "/api/issue/translate", dict(payload, date=D), cookie=COOKIE)
check("登录后 → 回译文", st == 200 and jj["ok"] and jj["count"] == 4 and jj["take_en"] == "My rewritten take.")
check("回给页面的内容里没有密钥", KEY not in rawb)
check("翻译接口自己不存草稿、不动远端", DI.load_draft(D) is None and git(ORIGIN, "rev-parse", "main") == tip0)
check("白名单外的字段照样被拒", req("POST", "/api/issue/translate", {"date": D, "set": {"status": "published"}}, cookie=COOKIE)[0] == 400)
st, _, _, jj = req("GET", "/api/issues", cookie=COOKIE)
check("期次列表告诉页面翻译可不可用（只是真 / 假）", jj["translate"] is True and KEY not in json.dumps(jj))
st, _, _, jj = req("GET", f"/api/issue?date={D}", cookie=COOKIE)
check("取一期：带线上页面与公众号版的链接", jj["links"]["page"] == f"https://{brand.DOMAIN}/digests/digest_{D}.html"
      and jj["links"]["wechat"] == f"https://{brand.DOMAIN}/{base['wechat']['html']}" and jj["links"]["x_file"] == "")
st, _, _, jj = req("POST", "/api/issue/draft", {"date": D, "set": {"headline": "X 里要出现的标题"}, "lang": "zh"}, cookie=COOKIE)
x = jj["x"]
check("存草稿的回音带上现算的 X thread", st == 200 and len(x["tweets"]) >= 3 and x["tweets"][0]["text"].startswith("X 里要出现的标题") and x["limit"] == BX.X_LIMIT)
check("每条带加权字数", all(t["len"] == BX.x_len(t["text"]) for t in x["tweets"]))
server.shutdown(); server.server_close(); DI.clear_draft(D)

# ── 6. X thread 与链接 ─────────────────────────────────────────
print("6. X thread：与写进仓库的那份同一个函数")
x = DI.x_thread(base, "zh")
want, _ = BX.build_thread(base, f"https://{brand.DOMAIN}", "", "zh")
check("内容与 build_x_thread.build_thread 完全一致", [t["text"] for t in x["tweets"]] == want)
check("未批准的判断不进 thread", not any("AI 起草的中文判断" in t["text"] for t in x["tweets"]))
appr = copy.deepcopy(base); appr["my_take"]["approved"] = True
check("批准后才进", any("AI 起草的中文判断" in t["text"] for t in DI.x_thread(appr, "zh")["tweets"]))
check("收尾一条带正式页链接", f"https://{brand.DOMAIN}/digests/digest_{D}.html" in x["tweets"][-1]["text"])
check("第 1 条配图给出封面地址", x["cover"] == f"https://{brand.DOMAIN}/{base['wechat']['cover_wide']}")
noen = {k: v for k, v in base.items() if k != "headline_en"}
check("没有英文版 → 英文 thread 为空并说明", DI.x_thread(noen, "en") == {"tweets": [], "warns": ["这一期没有英文版，没有英文 thread。"], "cover": ""})
check("英文 thread 用英文标题", DI.x_thread(base, "en")["tweets"][0]["text"].startswith(BX.plain(base["headline_en"])[:20]))
os.environ["SITE_BASE_URL"] = "https://staging.example.com/"
check("SITE_BASE_URL 优先于品牌域名", DI.site_base() == "https://staging.example.com" and DI.links(D, base)["page"].startswith("https://staging.example.com/digests/"))
os.environ.pop("SITE_BASE_URL")
check("没有公众号版时链接为空", DI.links(D, {k: v for k, v in base.items() if k != "wechat"})["wechat"] == "")

print("7. 推送草稿不发布：说清「首页看不到，要看预览页」")
trig = []
DI.save_draft(D, DI.make_draft(base, blob, {"set": {"headline": "只推送不发布"}}))
res = DI.push_issue(D, publish=False, trigger=lambda d, p: (trig.append((d, p)), (True, "stub"))[1])
check("草稿：提示预览页，并给出地址", res["pushed"] and "草稿" in res["message"] and "预览页" in res["message"] and "不会发邮件" in res["message"]
      and res["page_url"] == f"https://{brand.DOMAIN}/digests/digest_{D}.html")
git(WORK, "fetch", "-q", "origin"); pub = DI.read_base(D)[0]
pub["status"] = "published"
tmpc = os.path.join(_TMP, "pubclone"); subprocess.run(["git", "clone", "-q", ORIGIN, tmpc], check=True)
git(tmpc, "config", "user.name", "CI"); git(tmpc, "config", "user.email", "ci@example.invalid")
io.open(os.path.join(tmpc, "data", f"digest_{D}.json"), "w", encoding="utf-8").write(json.dumps(pub, ensure_ascii=False, indent=2) + "\n")
git(tmpc, "commit", "-q", "-am", "审核：发布"); git(tmpc, "push", "-q", "origin", "main")
DI.fetch(); b2, bl2, _ = DI.read_base(D)
DI.save_draft(D, DI.make_draft(b2, bl2, {"set": {"headline": "发布后改错字"}}))
res = DI.push_issue(D, publish=False, trigger=lambda d, p: (True, "stub"))
check("已发布的期次：说线上页面更新，不提草稿", "线上页面更新" in res["message"] and "草稿" not in res["message"])

# ── 8. 邮件 ────────────────────────────────────────────────────
print("8. 公众号版只给作者：订阅者的邮件里没有")
pubd = copy.deepcopy(SRC); pubd["status"] = "published"
B = "https://ai.example.com"
author, reader = SE.render_email(pubd, B), SE.render_email(pubd, B, for_author=False)
wx_url = f"{B}/{pubd['wechat']['html']}"
check("作者那封：有公众号版按钮和链接", "公众号版" in author and wx_url in author)
check("读者那封：没有公众号版按钮、没有那个链接", "公众号版" not in reader and wx_url not in reader)
check("读者那封：封面图还在，点了去正式网页", f"{B}/{pubd['wechat']['cover_wide']}" in reader
      and f'<a href="{B}/digests/digest_{pubd["date"]}.html"><img' in reader)
check("除此之外两封一样（标题、速览、全文按钮）", reader.replace(wx_url, "") != "" and all(
    s in reader for s in (SE.plain(pubd["headline"])[:20], "阅读完整日报", f"{B}/digests/digest_{pubd['date']}.html")))
body = SB.email_body(pubd, B)
check("Buttondown 发给订阅者的正文：没有公众号版", "公众号版" not in body and wx_url not in body and "阅读完整日报" in body)
check("默认仍是作者版（发给自己的那封不变）", SE.render_email(pubd, B) == SE.render_email(pubd, B, for_author=True))
os.environ.update(GITHUB_SERVER_URL="https://github.com", GITHUB_REPOSITORY="o/r")
subj, nbody = NR.render(issue, B) if hasattr(NR, "render") else (None, io.open("scripts/notify_review.py", encoding="utf-8").read())
check("审核提醒里提到本地编辑台", "python scripts/admin.py --open" in nbody and "编辑台" in nbody)
check("周刊的审核提醒不提编辑台（它只管日报）", "admin.py" not in NR.render(dict(issue, edition="weekly"), B)[1])

# ── 9. 页面与文档 ──────────────────────────────────────────────
print("9. 页面与文档")
H = desk_page.DESK_HTML
check("「翻译成英文」按钮只在可用时出现，否则说明怎么配", 'onclick="translateStale()"' in H and "CAN_TRANSLATE ?" in H and "OPENAI_API_KEY" in H)
tj = H[H.index("async function translateStale(){"):H.index("function setState(text, kind){")]
check("翻译前先保存；译文填进表单后再保存；不调用推送", tj.index("await sync()") < tj.index("/api/issue/translate") < tj.index("P.set[ep] = text")
      and "/api/issue/push" not in tj and "finally { busy = false; await sync(); }" in tj)
check("等翻译时又改过的那一处，译文不采用", "P.set[zp] === sent[zp] && !(ep in P.set)" in tj and "now.zh === sentTake.zh" in tj and "if (date !== DATE) return;" in tj)
check("翻译结果提示「还没推送，切到 English 看一遍」", "还没推送" in tj and "English" in tj)
check("右边可切到 X thread，逐条可复制", "setView('x')" in H and "data-copy" in H and "navigator.clipboard.writeText" in H)
check("X thread 的文字经过转义", "<pre>${esc(t.text)}</pre>" in H)
check("页面上有公众号版和线上页面的链接", "公众号版（复制去发微信）" in H and "LINKS.page" in H)
check("页面仍然没有外部资源、只有一处 fetch", not re.search(r'(src|href)="https?://', H) and H.count("fetch(") == 1)
src = io.open("scripts/desk_translate.py", encoding="utf-8").read()
check("desk_translate 不打印、不记录密钥", "print(" not in src and "logging" not in src)
readme = io.open("README.md", encoding="utf-8").read(); guide = io.open("部署指南.md", encoding="utf-8").read()
check("README 文件表列出 desk_translate.py", "`scripts/desk_translate.py`" in readme)
check("部署指南：翻译按钮、X thread 视图、公众号版在哪看", "翻译成英文" in guide and "X thread" in guide and "公众号版（复制去发微信）" in guide)
check("部署指南：订阅者邮件不带公众号版", "订阅者" in guide and "不带「公众号版」" in guide)

shutil.rmtree(_TMP, ignore_errors=True)
print(f"\n{ok} passed, {fail} failed")
sys.exit(1 if fail else 0)
