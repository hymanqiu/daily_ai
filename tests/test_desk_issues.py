# -*- coding: utf-8 -*-
"""本地编辑台：读 origin/main 上的一期 → 本机存改动 → 预览 → 推送并触发发布（scripts/desk_issues.py）。

核心不变量：
  1. 只认 origin/main：不读、不写工作区，不切分支，不动暂存区；
  2. 只能改白名单里的字段；其余字段推送后原样不变；
  3. 改动在点推送之前只存在本机；推送的提交只含这一期的 JSON 和改稿记录；
  4. 线上版本在你动手之后变了 → 报冲突、不推送、草稿保留；被别的提交抢先 → 重取后重推；
  5. 发布只通过触发 review.yml 完成（编辑台自己不改 status、不发邮件），触发参数与表单选项一致；
  6. 推送接口要登录、要确认，还要带上作者预览过的线上版本——线上变了就不推（不把没看过的内容发出去）。
全部离线：远端是临时目录里的一个裸仓库，gh 一律打桩；绝不碰真实仓库和真实的 origin。
"""

# ── 路径自举 ──
import os, sys, tempfile
_HERE = os.path.dirname(os.path.abspath(__file__))
_ROOT = os.path.dirname(_HERE)
sys.path.insert(0, os.path.join(_ROOT, "scripts"))
os.chdir(_ROOT)
_TMP = os.path.join(tempfile.gettempdir(), "daily_ai_tests", "desk_issues")
import io, re, json, copy, shutil, secrets, threading, subprocess, http.client
shutil.rmtree(_TMP, ignore_errors=True)
os.makedirs(_TMP)
ORIGIN, WORK, OTHER = (os.path.join(_TMP, n) for n in ("origin.git", "work", "other"))
os.environ["DESK_REPO"] = WORK
os.environ["DESK_DIR"] = os.path.join(_TMP, "desk")
os.environ["DESK_AUTH_FILE"] = os.path.join(_TMP, "admin_auth.json")
os.environ["SITE_DIR"] = os.path.join(_TMP, "site")
os.environ["DESK_ENV_FILE"] = os.path.join(_TMP, "test.env")     # 不读真实的 .env
os.environ.pop("SITE_BASE_URL", None); os.environ.pop("SUBSCRIBE_URL", None)
os.environ["YOUTUBE_CACHE_PATH"] = os.path.join(_TMP, "yt_cache_test.json")

import desk_issues as DI
import desk_auth as DA
import desk_page
import admin as A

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

# ── 造一个临时远端 + 两个克隆（work = 编辑台用的仓库；other = 模拟 CI / 别人往 main 推） ──
D1, D2 = "2026-10-01", "2026-10-02"
SRC = json.load(io.open(os.path.join(_ROOT, "data", "digest_2026-10-02.json"), encoding="utf-8"))
def dump(d): return json.dumps(d, ensure_ascii=False, indent=2) + "\n"
draft_issue = copy.deepcopy(SRC); draft_issue.update(date=D2, status="draft")
draft_issue.pop("published_at", None)
draft_issue["my_take"] = {"zh": "AI 起草的中文判断。", "en": "AI drafted take.", "approved": False}
old_issue = copy.deepcopy(SRC); old_issue.update(date=D1, status="published")

subprocess.run(["git", "init", "-q", "--bare", ORIGIN], check=True)
git(ORIGIN, "symbolic-ref", "HEAD", "refs/heads/main")
subprocess.run(["git", "init", "-q", OTHER], check=True)
for repo_dir in (OTHER,):
    git(repo_dir, "config", "user.name", "CI Bot"); git(repo_dir, "config", "user.email", "ci@example.invalid")
git(OTHER, "checkout", "-q", "-b", "main")
os.makedirs(os.path.join(OTHER, "data"))
io.open(os.path.join(OTHER, "data", f"digest_{D1}.json"), "w", encoding="utf-8").write(dump(old_issue))
io.open(os.path.join(OTHER, "data", f"digest_{D2}.json"), "w", encoding="utf-8").write(dump(draft_issue))
io.open(os.path.join(OTHER, "README.md"), "w", encoding="utf-8").write("readme\n")
git(OTHER, "add", "-A"); git(OTHER, "commit", "-q", "-m", "seed")
git(OTHER, "remote", "add", "origin", ORIGIN); git(OTHER, "push", "-q", "origin", "main")
subprocess.run(["git", "clone", "-q", ORIGIN, WORK], check=True)
git(WORK, "config", "user.name", "Author"); git(WORK, "config", "user.email", "author@example.invalid")
# 编辑台所在的检出停在别的分支上，而且那个分支里根本没有 data/ ——编辑台不该受影响
git(WORK, "checkout", "-q", "-b", "feat/something-else")
git(WORK, "rm", "-q", "-r", "data"); git(WORK, "commit", "-q", "-m", "no data here")
WORK_HEAD = git(WORK, "rev-parse", "HEAD")

def remote_tip(): return git(ORIGIN, "rev-parse", "main")
def remote_file(path, rev="main"): return git(ORIGIN, "show", f"{rev}:{path}")
def remote_digest(date=D2): return json.loads(remote_file(f"data/digest_{date}.json"))
def other_push(mutate, msg="remote change", date=D2):
    """模拟别人 / CI 往 main 推了一个提交。"""
    git(OTHER, "pull", "-q", "origin", "main")
    p = os.path.join(OTHER, "data", f"digest_{date}.json")
    d = json.load(io.open(p, encoding="utf-8")); mutate(d)
    io.open(p, "w", encoding="utf-8").write(dump(d))
    git(OTHER, "commit", "-q", "-am", msg); git(OTHER, "push", "-q", "origin", "main")
def work_untouched():
    return (git(WORK, "rev-parse", "HEAD") == WORK_HEAD and git(WORK, "status", "--porcelain") == ""
            and git(WORK, "rev-parse", "--abbrev-ref", "HEAD") == "feat/something-else")

check("测试用的是临时仓库，不是真实仓库", DI.repo() == WORK and DI.repo() != _ROOT and DI.desk_dir().startswith(_TMP))

# ── 1. 只认 origin/main ────────────────────────────────────────
print("1. 读：只认 origin/main，不看工作区")
DI.fetch()
issues = DI.list_issues()
check("工作区里没有 data/，照样列出两期（新的在前）", [i["date"] for i in issues] == [D2, D1], issues)
check("状态、判断、标题都带上", issues[0]["status"] == "draft" and issues[1]["status"] == "published"
      and issues[0]["take"] == "draft" and issues[0]["headline"] and issues[0]["local_changes"] == 0)
base, blob, raw = DI.read_base(D2)
check("read_base 给出 digest / blob / 原文", base["date"] == D2 and len(blob) == 40 and raw == dump(draft_issue))
check("不改就序列化 = 原文一字不差", DI.serialize(base, raw) == raw)
check("真实的 digest 文件也是这个格式（往返不变）", all(
    DI.serialize(json.loads(t), t) == t for t in (io.open(os.path.join(_ROOT, "data", n), encoding="utf-8").read()
                                                   for n in sorted(os.listdir(os.path.join(_ROOT, "data"))) if DI.DATE_RE.search(n) and n.startswith("digest_"))))
check("日期两头的空白会去掉", DI.check_date("  2026-10-02\n") == "2026-10-02")
for bad in ("", "2026-10-2", "../../etc/passwd", "2026-10-02; rm -rf /", "2026-10-02\nx", None, 20261002):
    check(f"日期 {bad!r} → 拒绝", raises(lambda: DI.read_base(bad), "日期格式"))
check("不存在的一期 → 人话错误", raises(lambda: DI.read_base("2030-01-01"), "没有"))

# ── 2. 字段白名单 ──────────────────────────────────────────────
print("2. 只能改白名单里的字段")
for p in ("headline", "tldr_en", "subhead", "themes.0.title", "themes.2.analysis_en", "themes.0.emoji",
          "themes.1.items.0.summary", "themes.1.items.0.tag_en", "themes.0.items.3.url", "themes.0.items.3.source",
          "keywords.0.term", "keywords.1.desc_en", "watchlist.0", "watchlist_en.2"):
    check(f"可改：{p}", DI._matches(p, DI.SET_PATTERNS))
for p in ("status", "published_at", "date", "my_take.approved", "my_take.zh", "pipeline.version", "wechat.html",
          "podcast.audio", "themes.0.items.0.url_en", "themes.0.emoji_en", "themes.x.title", "themes.0.items",
          "themes.0", "x_posts.zh", "headline.0", "themes.0.title\n", "", None, 3, "themes.-1.title"):
    check(f"不可改：{p!r}", not DI._matches(p, DI.SET_PATTERNS))
    check(f"  make_draft 拒绝 {p!r}", raises(lambda: DI.make_draft(base, blob, {"set": {p: "x"}}), "不能改") if isinstance(p, str)
          else not DI._matches(p, DI.SET_PATTERNS))
for p in ("themes.0", "themes.1.items.0", "keywords.2", "watchlist.1"):
    check(f"可删：{p}", DI._matches(p, DI.REMOVE_PATTERNS))
for p in ("themes", "my_take", "watchlist_en.0", "podcast", "themes.0.items", "status", "keywords"):
    check(f"不可删：{p}", raises(lambda: DI.make_draft(base, blob, {"remove": [p]}), "不能删除"))
check("值不是文字 → 拒绝", raises(lambda: DI.make_draft(base, blob, {"set": {"headline": {"a": 1}}}), "应为文字"))
check("过长 → 拒绝", raises(lambda: DI.make_draft(base, blob, {"set": {"tldr": "长" * (DI.MAX_FIELD_CHARS + 1)}}), "过长"))
check("链接不是 http(s) → 拒绝", raises(lambda: DI.make_draft(base, blob, {"set": {"themes.0.items.0.url": "javascript:alert(1)"}}), "http"))
errs = []
partial = DI.make_draft(base, blob, {"set": {"themes.0.items.0.url": "www.example.com", "tldr": "长" * (DI.MAX_FIELD_CHARS + 1), "headline": "合格的标题"}}, errors=errs)
check("给了 errors：不合格的字段跳过并记下，其余照常保存", set(partial["set"]) == {"headline"} and len(errs) == 2 and all("没有保存" in e for e in errs), errs)
check("  白名单外的字段即使给了 errors 也直接拒绝", raises(lambda: DI.make_draft(base, blob, {"set": {"status": "published"}}, errors=[]), "不能改"))
check("下标越界 → 拒绝", raises(lambda: DI.make_draft(base, blob, {"set": {"themes.99.title": "x"}}), "没有"))
check("删不存在的条目 → 拒绝", raises(lambda: DI.make_draft(base, blob, {"remove": ["themes.0.items.99"]}), "没有"))
check("请求不是对象 → 拒绝", raises(lambda: DI.make_draft(base, blob, [1]), "格式"))

# ── 3. 草稿与套用 ──────────────────────────────────────────────
print("3. 草稿：相对线上版本的一组修改")
T0 = base["themes"][0]
payload = {"set": {"headline": "  我改过的大标题  ", "subhead": base["subhead"],            # 第二个没变
                   "themes.0.items.0.summary": "我改过的正文", "themes.0.items.0.summary_en": "My edited summary",
                   "themes.1.title": "这个专题会被整个删掉，这处修改不该进记录"},
           "remove": ["themes.1", "themes.0.items.1", "watchlist.0"], "take": None}
d = DI.make_draft(base, blob, payload)
check("没变的字段不算改动；首尾空白去掉", "subhead" not in d["set"] and d["set"]["headline"]["after"] == "我改过的大标题")
check("每处修改记着改之前线上的文字", d["set"]["headline"]["before"] == base["headline"])
check("改动计数", DI.count_changes(d) == 7, DI.count_changes(d))
check("没有冲突", DI.conflicts(base, d) == [])
snapshot = copy.deepcopy(base)
new, entries, notes = DI.apply_draft(base, d)
check("apply_draft 不改传入的线上版本", base == snapshot)
check("文字改了", new["headline"] == "我改过的大标题" and new["themes"][0]["items"][0]["summary"] == "我改过的正文"
      and new["themes"][0]["items"][0]["summary_en"] == "My edited summary")
check("专题删了一个，后面的顺序不变", len(new["themes"]) == len(base["themes"]) - 1 and new["themes"][1] == base["themes"][2])
check("条目删了一条，后面的顺序不变", len(new["themes"][0]["items"]) == len(T0["items"]) - 1
      and [i["title"] for i in new["themes"][0]["items"][1:]] == [i["title"] for i in T0["items"][2:]])
check("观察清单中英文一起删", new["watchlist"] == base["watchlist"][1:] and new["watchlist_en"] == base["watchlist_en"][1:])
untouched = [k for k in base if k not in ("headline", "themes", "watchlist", "watchlist_en")]
check("其余顶层字段一个字没动", all(new[k] == base[k] for k in untouched) and set(new) == set(base))
check("被删专题里的修改不进记录", not any(e["path"] == "themes.1.title" for e in entries))
check("记录：3 处改字 + 3 处删除", sorted(e["op"] for e in entries) == ["remove"] * 3 + ["set"] * 3, [e["op"] for e in entries])
e0 = next(e for e in entries if e["path"] == "themes.0.items.0.summary")
check("记录带改之前 / 改之后 / 人能看懂的位置", e0["before"] == T0["items"][0]["summary"] and e0["after"] == "我改过的正文"
      and T0["title"] in e0["where"] and T0["items"][0]["title"] in e0["where"] and "正文" in e0["where"])
check("英文字段的位置标了（英文）", "（英文）" in next(e for e in entries if e["path"].endswith("summary_en"))["where"])
both = DI.make_draft(base, blob, {"remove": ["themes.0.items.0", "themes.0.items.2", "themes.0"]})
check("同时删条目和它所在的专题：不错位、不报错", len(DI.apply_draft(base, both)[0]["themes"]) == len(base["themes"]) - 1)
two = DI.apply_draft(base, DI.make_draft(base, blob, {"remove": ["themes.0.items.0", "themes.0.items.1"]}))[0]
check("同一专题删两条：留下的是对的", [i["title"] for i in two["themes"][0]["items"]] == [i["title"] for i in T0["items"][2:]])
check("中文改了英文没改的计数", DI.stale_english(base, d) == 1 and DI.stale_english(base, DI.make_draft(base, blob, {"set": {"headline": "x", "headline_en": "y"}})) == 0)
check("空草稿 → 套用后与线上完全一致", DI.apply_draft(base, {})[0] == base and DI.apply_draft(base, None)[1] == [])

print("4. 我的判断：与填表入口同一套规则，英文所见即所得")
CUR = DI._take_state(base)
t = DI.make_draft(base, blob, {"take": dict(CUR)})
check("没改 → 不算改动", t["take"] is None)
t = DI.make_draft(base, blob, {"take": {"zh": "我改写的判断", "en": CUR["en"], "approved": True}})
nd, te, tn = DI.apply_draft(base, t)
mt = nd["my_take"]
check("批准：approved 为 true 并记时间", mt["approved"] is True and re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ", mt["approved_at"]))
check("中文换成我的；英文按我看到的保留", mt["zh"] == "我改写的判断" and mt["en"] == CUR["en"])
check("AI 原稿留档", mt["ai_draft"] == {"zh": CUR["zh"], "en": CUR["en"]})
check("记录里有判断的改字和批准", {e["path"] for e in te} == {"my_take.zh", "my_take.approved"}, [e["path"] for e in te])
check("中文判断改了、英文没动 → 计入「英文没跟上」", DI.stale_english(base, t) == 1)
t = DI.make_draft(base, blob, {"take": {"zh": CUR["zh"], "en": "", "approved": True}})
nd, _, tn = DI.apply_draft(base, t)
check("清空英文 = 不要英文判断，并提示", nd["my_take"]["en"] == "" and any("英文为空" in n for n in tn), tn)
t = DI.make_draft(base, blob, {"take": {"zh": "", "en": CUR["en"], "approved": False}})
check("中文留空 = 保留原文并提示", DI.apply_draft(base, t)[0].get("my_take", base["my_take"])["zh"] == CUR["zh"] and any("留空" in n for n in DI.apply_draft(base, t)[2]))
t = DI.make_draft(base, blob, {"take": {"zh": "长" * 700, "en": "", "approved": True}})
check("判断过长 → 人话错误", raises(lambda: DI.apply_draft(base, t), "我的判断"))
check("take 形态不对 → 拒绝", raises(lambda: DI.make_draft(base, blob, {"take": "approve"}), "take"))

print("5. 本机草稿文件")
check("没有草稿 → None", DI.load_draft(D2) is None)
DI.save_draft(D2, d)
f = os.path.join(os.environ["DESK_DIR"], "drafts", f"{D2}.json")
check("存在 DESK_DIR/drafts/ 下，读回来一样", os.path.isfile(f) and DI.load_draft(D2) == d and not os.path.exists(f + ".tmp"))
check("期次列表标出本机有改动", DI.list_issues()[0]["local_changes"] == 7)
check("给前端的形态只含「改成了什么」", DI.draft_for_client(d) == {
    "set": {p: e["after"] for p, e in d["set"].items()}, "remove": sorted(d["remove"]), "take": None})
DI.save_draft(D2, DI.make_draft(base, blob, {}))
check("改动清空 → 草稿文件删掉", not os.path.exists(f) and DI.load_draft(D2) is None)
check("存草稿没有动远端、没有动工作区", remote_file(f"data/digest_{D2}.json") + "\n" == raw and work_untouched())
check("日期不合法时不会拼出奇怪的路径", raises(lambda: DI.save_draft("../x", d), "日期格式"))

# ── 6. 推送 ────────────────────────────────────────────────────
print("6. 推送：只含这一期的 JSON 和改稿记录；发布只靠触发工作流")
calls = []
def stub_trigger(date, publish): calls.append((date, publish)); return True, "stub"
DI.save_draft(D2, d)
before_tip = remote_tip()
res = DI.push_issue(D2, publish=True, trigger=stub_trigger)
check("返回：已推送、已触发", res["pushed"] and res["triggered"] and res["changes"] == 6 and "已触发发布" in res["message"], res)
check("远端 main 多了一个提交，父提交是原来的顶端", git(ORIGIN, "rev-parse", "main^") == before_tip and remote_tip() == res["commit"])
changed = git(ORIGIN, "diff", "--name-only", "main^", "main").splitlines()
check("这个提交只动了两个文件", changed == [f"data/digest_{D2}.json", f"data/edits/edits_{D2}.json"], changed)
check("提交说明是中文、不带模型标识", "编辑台" in git(ORIGIN, "log", "-1", "--format=%B", "main") and "Co-Authored" not in git(ORIGIN, "log", "-1", "--format=%B", "main"))
rd = remote_digest()
check("远端的 digest 就是套用修改后的版本", rd == new)
check("编辑台没有自己改 status（发布由工作流做）", rd["status"] == "draft" and "published_at" not in rd)
check("触发：这一期、发布", calls == [(D2, True)])
check("工作区 / 当前分支 / 暂存区都没动", work_untouched())
check("本机 origin/main 已是新提交", git(WORK, "rev-parse", "origin/main") == res["commit"])
check("推送成功后草稿清掉", DI.load_draft(D2) is None)
log = json.loads(remote_file(f"data/edits/edits_{D2}.json"))
check("改稿记录第 1 轮：6 处，before 是模型原稿", len(log["rounds"]) == 1 and log["rounds"][0]["round"] == 1
      and len(log["rounds"][0]["edits"]) == 6 and log["date"] == D2
      and any(e.get("before") == base["headline"] and e["after"] == "我改过的大标题" for e in log["rounds"][0]["edits"]))
check("另一期没受影响", remote_digest(D1) == old_issue)

calls.clear(); tip1 = remote_tip()
res = DI.push_issue(D2, publish=False, trigger=stub_trigger)
check("没有改动 + 不发布 → 不提交、不触发", not res["pushed"] and not calls and remote_tip() == tip1 and "没有要推送" in res["message"])
res = DI.push_issue(D2, publish=True, trigger=stub_trigger)
check("没有改动 + 发布 → 不提交，但触发发布", not res["pushed"] and calls == [(D2, True)] and remote_tip() == tip1)

base2, blob2, raw2 = DI.read_base(D2)
DI.save_draft(D2, DI.make_draft(base2, blob2, {"set": {"headline": "第二轮改的标题"}}))
calls.clear()
res = DI.push_issue(D2, publish=False, trigger=stub_trigger)
log = json.loads(remote_file(f"data/edits/edits_{D2}.json"))
check("第二次推送：记录追加第 2 轮，第 1 轮还在", [r["round"] for r in log["rounds"]] == [1, 2]
      and log["rounds"][1]["edits"][0]["before"] == "我改过的大标题" and calls == [(D2, False)] and "不会发邮件" in res["message"])

print("7. 被别的提交抢先 → 重取后重推；线上同一处被改 → 冲突、不推送")
base3, blob3, _ = DI.read_base(D2)
DI.save_draft(D2, DI.make_draft(base3, blob3, {"set": {"subhead": "抢先之后仍要推上去的副标题"}}))
other_push(lambda x: x.update(status="published", published_at="2026-10-02T20:00:00Z"), "审核：发布")   # 工作流改了别的字段
real_fetch, n_fetch = DI.fetch, []
def lazy_fetch():
    n_fetch.append(1)
    if len(n_fetch) > 1: real_fetch()          # 第一次不取：本机以为的顶端是旧的 → 推送被拒
DI.fetch = lazy_fetch
res = DI.push_issue(D2, trigger=stub_trigger)
DI.fetch = real_fetch
rd = remote_digest()
check("第一次被拒后重取重推成功", res["pushed"] and len(n_fetch) == 2 and rd["subhead"] == "抢先之后仍要推上去的副标题")
check("别人的改动没被覆盖（status 仍是已发布）", rd["status"] == "published" and rd["published_at"] == "2026-10-02T20:00:00Z")
check("历史是线性的：我的提交叠在别人的提交上", "审核：发布" in git(ORIGIN, "log", "-1", "--format=%s", "main^"))

base4, blob4, _ = DI.read_base(D2)
mine = DI.make_draft(base4, blob4, {"set": {"tldr": "我的速览"}, "remove": ["keywords.0"], "take": {"zh": "我的新判断", "en": "", "approved": False}})
DI.save_draft(D2, mine)
def remote_edit(x):
    x["tldr"] = "别人在 GitHub 上改的速览"; x["keywords"].pop(0); x["my_take"]["zh"] = "别人改的判断"
other_push(remote_edit, "有人在网页上改了")
DI.fetch()
base5, blob5, _ = DI.read_base(D2)
bad = DI.conflicts(base5, DI.load_draft(D2))
check("三处都报冲突（改字 / 删除 / 判断）", len(bad) == 3 and any("速览" in b for b in bad) and any("我的判断" in b for b in bad), bad)
tip2 = remote_tip(); calls.clear()
check("推送被拒，说明原因", raises(lambda: DI.push_issue(D2, publish=True, trigger=stub_trigger), "线上版本在你修改之后变了"))
check("什么都没发出去：远端没变、没触发、草稿还在", remote_tip() == tip2 and not calls and DI.load_draft(D2) == mine)
kept = DI.make_draft(base5, blob5, DI.draft_for_client(mine), DI.load_draft(D2))
check("重新保存不会悄悄抹掉冲突", len(DI.conflicts(base5, kept)) == 3)
accepted = DI.make_draft(base5, blob5, DI.draft_for_client(mine), DI.load_draft(D2), accept_base=True)
check("「以我的修改为准」后冲突消失", DI.conflicts(base5, accepted) == [])
same = DI.make_draft(base5, blob5, {"set": {"tldr": "别人在 GitHub 上改的速览"}}, DI.load_draft(D2))
check("线上已经是我要的文字 → 不算改动", "tldr" not in same["set"])
DI.clear_draft(D2)

# 线上这一期变了（哪怕变的是你没碰的字段）：带着旧版本号来推 → 拒绝，不把没看过的内容发出去
base_a, blob_a, _ = DI.read_base(D2)
DI.save_draft(D2, DI.make_draft(base_a, blob_a, {"set": {"headline": "我只改了大标题"}}))
other_push(lambda x: x["themes"][0]["items"][0].update(summary="线上被别人重写的正文，作者没看过"), "强制重跑改了正文")
tip_a = remote_tip(); calls.clear()
check("线上版本不是预览过的那一版 → 拒绝推送", raises(lambda: DI.push_issue(D2, publish=True, trigger=stub_trigger, expect_blob=blob_a), "在你打开之后变了"))
check("  没推送、没触发、草稿还在", remote_tip() == tip_a and not calls and DI.load_draft(D2) is not None)
blob_b = DI.read_base(D2)[1]
res = DI.push_issue(D2, publish=False, trigger=stub_trigger, expect_blob=blob_b)
check("  同步后带着新版本号 → 可以推", res["pushed"] and blob_b != blob_a and remote_digest()["headline"] == "我只改了大标题")
calls.clear(); tip_b = remote_tip()
other_push(lambda x: x.update(subhead="另一期的副标题被改了"), "只动了另一期", date=D1)
blob_c = DI.read_base(D2)[1]
DI.save_draft(D2, DI.make_draft(DI.read_base(D2)[0], blob_c, {"set": {"subhead": "别的期次变了不碍事"}}))
check("  别的文件变了、这一期没变 → 不受影响", DI.push_issue(D2, trigger=stub_trigger, expect_blob=blob_c)["pushed"])

# 线上删了前面的专题：同一个下标现在指向别的条目。文字碰巧一样（来源 / 标签这类短字段）也要认出来
def same_source(x):
    for th in x["themes"][:3]:
        for it in th["items"]: it["source"] = "X"
other_push(same_source, "把前几个专题的来源都改成 X")
DI.fetch()
base_s, blob_s, _ = DI.read_base(D2)
shift = DI.make_draft(base_s, blob_s, {"set": {"themes.1.items.0.source": "Blog"}})
check("草稿记下动手时是哪一条", base_s["themes"][1]["items"][0]["title"] in shift["set"]["themes.1.items.0.source"]["where"])
DI.save_draft(D2, shift)
other_push(lambda x: x["themes"].pop(0), "线上删了第一个专题")
DI.fetch()
base_t, blob_t, _ = DI.read_base(D2)
check("  （前提）同一下标处的来源文字碰巧一样", base_t["themes"][1]["items"][0]["source"] == "X" and base_t["themes"][1]["items"][0]["title"] != base_s["themes"][1]["items"][0]["title"])
resaved = DI.make_draft(base_t, blob_t, DI.draft_for_client(shift), DI.load_draft(D2))
bad = DI.conflicts(base_t, resaved)
check("  下标错位 → 报冲突，不会悄悄改到别的条目上", len(bad) == 1 and "别的内容" in bad[0] and base_s["themes"][1]["items"][0]["title"] in bad[0], bad)
check("  推送被拦下", (DI.save_draft(D2, resaved), raises(lambda: DI.push_issue(D2, trigger=stub_trigger), "线上版本在你修改之后变了"))[1])
acc = DI.make_draft(base_t, blob_t, DI.draft_for_client(shift), DI.load_draft(D2), accept_base=True)
check("  「以我的修改为准」后按现在的位置重记", DI.conflicts(base_t, acc) == [] and base_t["themes"][1]["items"][0]["title"] in acc["set"]["themes.1.items.0.source"]["where"])
DI.clear_draft(D2)

# 线上的结构变了：草稿指向的专题 / 关键词已经不存在。不能让保存整个失败（页面会卡死、连丢弃都点不了）
base9, blob9, _ = DI.read_base(D2)
TP, KP = f"themes.{len(base9['themes']) - 1}.title", f"keywords.{len(base9['keywords']) - 1}"
gone_draft = DI.make_draft(base9, blob9, {"set": {TP: "给最后一个专题改的标题", "headline": "同时改的大标题"}, "remove": [KP]})
DI.save_draft(D2, gone_draft)
other_push(lambda x: (x["themes"].pop(), x["keywords"].pop()), "线上删了最后一个专题和最后一个关键词")
DI.fetch()
base10, blob10, _ = DI.read_base(D2)
again = DI.make_draft(base10, blob10, DI.draft_for_client(gone_draft), DI.load_draft(D2))
check("线上已没有的位置：再保存不报错，修改原样留着", again["set"][TP] == gone_draft["set"][TP] and again["remove"][KP] == gone_draft["remove"][KP])
bad = DI.conflicts(base10, again)
check("  并报成冲突，说得出是哪个专题 / 关键词（不是一串下标）", len(bad) == 2 and all("已经没有" in b for b in bad)
      and base9["themes"][-1]["title"] in bad[0] and base9["keywords"][-1]["term"] in bad[1] and "themes." not in "".join(bad), bad)
check("  推送被拦下", (DI.save_draft(D2, again), raises(lambda: DI.push_issue(D2, trigger=stub_trigger), "线上版本在你修改之后变了"))[1])
check("新提交的修改指向不存在的位置 → 仍然拒绝", raises(lambda: DI.make_draft(base10, blob10, {"set": {TP: "x"}}), "没有")
      and raises(lambda: DI.make_draft(base10, blob10, {"remove": [KP]}), "没有"))
acc = DI.make_draft(base10, blob10, DI.draft_for_client(gone_draft), DI.load_draft(D2), accept_base=True)
check("「以我的修改为准」：丢掉不存在的位置，其余保留", set(acc["set"]) == {"headline"} and acc["remove"] == {} and DI.conflicts(base10, acc) == [])
DI.clear_draft(D2)

def failing(date, publish): return False, "触发工作流失败：HTTP 403"
base6, blob6, _ = DI.read_base(D2)
DI.save_draft(D2, DI.make_draft(base6, blob6, {"set": {"headline": "触发失败时也已经推上去的标题"}}))
res = DI.push_issue(D2, publish=True, trigger=failing)
check("推送成功但触发失败：如实说明，并指到手动表单", res["pushed"] and not res["triggered"] and "手动" in res["message"] and "发布这期" in res["message"])
check("触发失败时改动确实已在远端", remote_digest()["headline"] == "触发失败时也已经推上去的标题")

real_git = DI._git
def no_push(*args, **kw):
    if args[0] == "push": return 1, "", "remote: Permission denied"
    return real_git(*args, **kw)
base7, blob7, _ = DI.read_base(D2)
DI.save_draft(D2, DI.make_draft(base7, blob7, {"set": {"headline": "推不上去的标题"}}))
DI._git = no_push; tip3 = remote_tip(); calls.clear()
check("两次都推不上去 → 报错并带上 git 的原话", raises(lambda: DI.push_issue(D2, publish=True, trigger=stub_trigger), "Permission denied"))
DI._git = real_git
check("推送失败：没触发发布、草稿还在", not calls and DI.load_draft(D2) is not None and remote_tip() == tip3)
DI.clear_draft(D2)
# 推送超时：可能其实已经推上去了 → 查证后再下结论
def slow_push_landed(*args, **kw):
    if args[0] == "push":
        real_git(*args, **kw)
        raise DI.DeskError("git push 超时（网络问题？）")
    return real_git(*args, **kw)
def slow_push_lost(*args, **kw):
    if args[0] == "push": raise DI.DeskError("git push 超时（网络问题？）")
    return real_git(*args, **kw)
b_to, bl_to, _ = DI.read_base(D2)
DI.save_draft(D2, DI.make_draft(b_to, bl_to, {"set": {"headline": "超时但其实推上去了"}}))
DI._git = slow_push_landed; calls.clear()
res = DI.push_issue(D2, trigger=stub_trigger)
DI._git = real_git
check("推送超时但远端已有这个提交 → 按成功处理并触发重建", res["pushed"] and calls == [(D2, False)] and remote_digest()["headline"] == "超时但其实推上去了" and DI.load_draft(D2) is None)
b_to, bl_to, _ = DI.read_base(D2)
DI.save_draft(D2, DI.make_draft(b_to, bl_to, {"set": {"headline": "超时且没推上去"}}))
DI._git = slow_push_lost; calls.clear(); tip_to = remote_tip()
check("推送超时且远端没有 → 如实说不确定，草稿保留", raises(lambda: DI.push_issue(D2, trigger=stub_trigger), "不确定") and DI.load_draft(D2) is not None and not calls and remote_tip() == tip_to)
DI._git = real_git
# 草稿里的改动线上已经有了（上一次其实成功了、或在别处改成了一样的）→ 不再提交，但仍触发重建
other_push(lambda x: x.update(headline="超时且没推上去"), "别处改成了一样的标题")
calls.clear(); tip_al = remote_tip()
res = DI.push_issue(D2, trigger=stub_trigger)
check("改动线上已有 → 不重复提交，仍触发重建并说明", not res["pushed"] and remote_tip() == tip_al and calls == [(D2, False)] and "线上已经有了" in res["message"] and DI.load_draft(D2) is None, res)

# 没有 my_take 的期次：review.yml 的第一步会报错，所以编辑台事先拦下
no_take = copy.deepcopy(old_issue); no_take.pop("my_take", None)
other_push(lambda x: x.pop("my_take", None), "旧期次没有判断", date=D1)
DI.fetch()
b1, bl1, _ = DI.read_base(D1)
DI.save_draft(D1, DI.make_draft(b1, bl1, {"set": {"headline": "旧期次改错字"}}))
tip5 = remote_tip(); calls.clear()
check("没有「我的判断」的期次 → 拦下并说明", raises(lambda: DI.push_issue(D1, trigger=stub_trigger), "没有「我的判断」"))
check("  没推送、没触发、草稿还在", remote_tip() == tip5 and not calls and DI.load_draft(D1) is not None)
DI.save_draft(D1, DI.make_draft(b1, bl1, {"set": {"headline": "旧期次改错字"}, "take": {"zh": "补一段判断。", "en": "", "approved": False}}))
res = DI.push_issue(D1, trigger=stub_trigger)
check("  补上判断后可以推送", res["pushed"] and remote_digest(D1)["my_take"]["zh"] == "补一段判断。" and remote_digest(D1)["my_take"]["approved"] is False)
check("整个过程工作区始终没被动过", work_untouched())

# ── 8. 触发工作流 ──────────────────────────────────────────────
print("8. 触发 review.yml：参数与表单选项一致")
wf = io.open(os.path.join(_ROOT, ".github", "workflows", "review.yml"), encoding="utf-8").read()
for publish in (True, False):
    inp = DI.review_inputs(D2, publish)
    check(f"publish={publish}：三个输入名都是表单里有的", all(re.search(rf"^      {k}:", wf, re.M) for k in inp))
    check(f"publish={publish}：选项文字原样出现在表单里", f"'{inp['take_action']}'" in wf and f"'{inp['publish']}'" in wf)
check("判断一律「只保存」（文字已在推送的 JSON 里）", DI.ACTION_LABELS[DI.review_inputs(D2, True)["take_action"]] == "save")
check("发布 / 不发布对应正确", DI.PUBLISH_LABELS[DI.review_inputs(D2, True)["publish"]] == "publish"
      and DI.PUBLISH_LABELS[DI.review_inputs(D2, False)["publish"]] == "keep")
ran = []
class R:
    def __init__(self, code=0, err=b""): self.returncode, self.stderr, self.stdout = code, err, b""
def runner(cmd, **kw): ran.append((cmd, kw)); return R()
okk, msg = DI.trigger_review(D2, True, runner=runner)
cmd = ran[0][0]
check("调的是 gh workflow run review.yml --ref main", okk and cmd[:6] == ["gh", "workflow", "run", "review.yml", "--ref", "main"], cmd)
check("参数以列表传给 gh（不经 shell）", isinstance(cmd, list) and "shell" not in ran[0][1])
check("输入用 -f（原样字符串），不用 -F", cmd.count("-f") == 3 and "-F" not in cmd and f"date={D2}" in cmd)
check("本地路径的远端认不出 owner/repo → 不带 -R", "-R" not in cmd and DI.repo_slug() == "")
check("gh 返回非零 → (False, 原因)", DI.trigger_review(D2, True, runner=lambda c, **k: R(1, b"HTTP 403: forbidden")) == (False, "触发工作流失败：HTTP 403: forbidden"))
def missing(c, **k): raise FileNotFoundError("gh")
ghr = []
check("gh_ready：只查本机有没有令牌（不联网），且不读令牌内容", DI.gh_ready(runner=lambda c, **k: (ghr.append((c, k)), R())[1])
      and ghr[0][0] == ["gh", "auth", "token"] and ghr[0][1].get("stdout") == subprocess.DEVNULL and "capture_output" not in ghr[0][1])
envs = []
real_run = subprocess.run
def spy(cmd, **kw):
    if cmd[0] == "git" and cmd[2] == WORK: envs.append(kw.get("env"))
    return real_run(cmd, **kw)
subprocess.run = spy
DI.tip(); DI._commit(DI.tip(), {"scratch.txt": "x\n"}, "悬空提交，不推送")
subprocess.run = real_run
check("git 一律不许停下来等终端输入", len(envs) >= 5 and all(e and e.get("GIT_TERMINAL_PROMPT") == "0" for e in envs))
check("  临时索引的调用同样带着", any(e.get("GIT_INDEX_FILE") for e in envs))
check("没装 gh → (False, 人话)", DI.trigger_review(D2, True, runner=missing)[0] is False and not DI.gh_ready(runner=missing))
for url, want in [("https://github.com/hymanqiu/daily_ai.git", "hymanqiu/daily_ai"), ("https://github.com/a/b", "a/b"),
                  ("git@github.com:a/b.git", "a/b"), ("ssh://git@github.com/a/b.git", "a/b"), ("https://gitlab.com/a/b.git", "")]:
    rp = os.path.join(_TMP, "slug"); shutil.rmtree(rp, ignore_errors=True)
    subprocess.run(["git", "init", "-q", rp], check=True); git(rp, "remote", "add", "origin", url)
    os.environ["DESK_REPO"] = rp
    check(f"owner/repo ← {url}", DI.repo_slug() == want, DI.repo_slug())
    if want:
        ran.clear(); DI.trigger_review(D2, False, runner=runner)
        check("  认出来就带 -R", ran[0][0][ran[0][0].index("-R") + 1] == want)
        check("  Actions 链接指向 review.yml", DI.actions_url() == f"https://github.com/{want}/actions/workflows/review.yml")
os.environ["DESK_REPO"] = WORK

# ── 8b. 发 X：触发 post-x.yml ─────────────────────────────────
print("8b. 发 X：只通过触发 post-x.yml 完成，真发有闸门")
px = io.open(os.path.join(_ROOT, ".github", "workflows", "post-x.yml"), encoding="utf-8").read()
inp = DI.post_x_inputs(D1, "zh", "post")
check("三个输入名都是 post-x.yml 表单里有的", set(inp) == {"mode", "lang", "date"} and all(re.search(rf"^      {k}:", px, re.M) for k in inp))
check("mode / lang 的取值都是表单里的选项", all(f"- '{v}'" in px for v in (*DI.X_MODES, *DI.X_LANGS)))
check("工作流文件名与常量一致", DI.POST_X_WORKFLOW == "post-x.yml" and DI.actions_url(DI.POST_X_WORKFLOW) == "")
ran.clear()
okk, msg = DI.trigger_post_x(D1, "en", "dry-run", runner=runner)
cmd = ran[0][0]
check("调的是 gh workflow run post-x.yml --ref main，参数以列表传（不经 shell）",
      okk and cmd[:6] == ["gh", "workflow", "run", "post-x.yml", "--ref", "main"] and "shell" not in ran[0][1], cmd)
check("输入用 -f", cmd.count("-f") == 3 and {"mode=dry-run", "lang=en", f"date={D1}"} <= set(cmd) and "-F" not in cmd)
check("gh 失败 / 没装 → (False, 人话)", DI.trigger_post_x(D1, "zh", "post", runner=lambda c, **k: R(1, b"HTTP 403"))
      == (False, "触发工作流失败：HTTP 403") and DI.trigger_post_x(D1, "zh", "post", runner=missing)[0] is False)

check("x_state：没发过", DI.x_state({}, "zh") == {"posted": False, "partial": False, "count": 0, "total": 0, "at": "", "urls": []})
check("x_state：x_posted 不是字典也不崩", DI.x_state({"x_posted": "oops"}, "zh")["posted"] is False)
done = DI.x_state({"x_posted": {"zh": {"ids": ["11", "22"], "total": 2, "done": True, "updated_at": "2026-10-05T19:00:00Z"}}}, "zh")
check("x_state：发完 → 每条一个链接", done["posted"] and not done["partial"] and done["count"] == 2
      and done["urls"] == ["https://x.com/i/web/status/11", "https://x.com/i/web/status/22"] and done["at"].startswith("2026"))
part = DI.x_state({"x_posted": {"zh": {"ids": ["11"], "total": 7, "done": False}}}, "zh")
check("x_state：发到一半 → partial，只算已发的", part["partial"] and not part["posted"] and part["count"] == 1 and part["total"] == 7)
check("x_state：ids 不是列表 / total 乱填 → 不崩、不拼出奇怪的链接",
      DI.x_state({"x_posted": {"zh": {"ids": "12345", "done": True}}}, "zh")["urls"] == []
      and DI.x_state({"x_posted": {"zh": {"ids": ["1", "2"], "total": "abc", "done": False}}}, "zh")["total"] == 2
      and DI.x_state({"x_posted": {"zh": {"ids": ["1", "2"], "total": 1, "done": False}}}, "zh")["total"] == 2)
check("x_state：只认这个语言；id 不是纯数字的丢掉（不拼出奇怪的链接）",
      not DI.x_state({"x_posted": {"zh": {"ids": ["1"], "done": True}}}, "en")["posted"]
      and DI.x_state({"x_posted": {"zh": {"ids": ["1", "../x", "2\n"], "done": True}}}, "zh")["urls"] == ["https://x.com/i/web/status/1"])

def set_draft(date, draft):
    """把远端的一期改成草稿 / 已发布（前面的章节已经把 D2 发布了）。"""
    other_push(lambda d: (d.update(status="draft"), d.pop("published_at", None)) if draft
               else d.update(status="published", published_at="2026-10-02T20:00:00Z"), f"测试：{date} {'草稿' if draft else '已发布'}", date)
xcalls = []
def xtrig(date, lang, mode): xcalls.append((date, lang, mode)); return True, "stub"
tip_x = remote_tip()
XD = lambda **k: DI.post_x(D1, k.pop("lang", "zh"), k.pop("mode", "post"), trigger=xtrig, **k)
blob_d1 = DI.read_base(D1)[1]
set_draft(D2, True)
check("演练：草稿期也能触发（它不发，也不花钱）", DI.post_x(D2, "zh", "dry-run", trigger=xtrig)["triggered"] and xcalls == [(D2, "zh", "dry-run")])
xcalls.clear()
check("真发：这一期还是草稿 → 拒绝，什么都没触发", raises(lambda: DI.post_x(D2, "zh", "post", trigger=xtrig), "草稿") and not xcalls)
set_draft(D2, False)
check("mode / lang 不合法 → 拒绝", raises(lambda: DI.post_x(D1, "zh", "yes", trigger=xtrig), "mode") and raises(lambda: DI.post_x(D1, "fr", "post", trigger=xtrig), "lang")
      and raises(lambda: DI.post_x("../x", "zh", "post", trigger=xtrig), "日期") and not xcalls)
check("真发：你看过的版本不是线上现在的 → 拒绝，要先同步", raises(lambda: XD(expect_blob="0" * 40), "同步") and not xcalls)
dr = DI.make_draft(DI.read_base(D1)[0], blob_d1, {"set": {"headline": "本机还没推送的标题"}}); DI.save_draft(D1, dr)
check("真发：本机有没推送的改动 → 拒绝（发出去的会和你看到的不一样）", raises(lambda: XD(expect_blob=blob_d1), "没推送") and not xcalls)
DI.clear_draft(D1)
r = XD(expect_blob=blob_d1)
check("真发：已发布、没本机改动 → 触发 post / zh", r["triggered"] and xcalls == [(D1, "zh", "post")] and "同步" in r["message"], r)
xcalls.clear()
no_en = lambda d: [d.pop("headline_en", None), d.pop("headline_en", None)]
other_push(lambda d: d.update(x_posted={"zh": {"ids": ["11", "22"], "total": 2, "done": True, "updated_at": "2026-10-05T19:00:00Z"}}), "已发 zh", D1)
check("真发：这个语言已经发完 → 拒绝", raises(lambda: XD(), "已经发过") and not xcalls)
check("  另一种语言不受影响", DI.read_base(D1)[0].get("headline_en") and XD(lang="en")["triggered"] and xcalls == [(D1, "en", "post")])
xcalls.clear()
other_push(lambda d: d.update(x_posted={"zh": {"ids": ["11"], "total": 7, "done": False}}), "只发了一条", D1)
check("真发：发到一半 → 允许（工作流从断点接着发）", XD()["triggered"] and xcalls == [(D1, "zh", "post")])
xcalls.clear()
other_push(lambda d: d.pop("headline_en", None), "去掉英文", D1)
check("真发英文：这一期没有英文版 → 拒绝", raises(lambda: XD(lang="en"), "没有英文版") and not xcalls)
r = DI.post_x(D1, "zh", "post", trigger=lambda *a: (False, "触发工作流失败：HTTP 403"))
check("gh 触发失败 → triggered False，并告诉怎么手动补", r["triggered"] is False and "手动" in r["message"] and "post" in r["message"] and D1 in r["message"], r)
check("以上都没动远端的发帖记录之外的东西（本机检出也没动）", work_untouched())
other_push(lambda d: [d.pop("x_posted", None), d.update(headline_en=old_issue.get("headline_en", "H"))], "还原", D1)

# ── 8c. 站点地址：环境变量 > .env > 品牌域名（预览要和 CI 里真发的 thread 一致） ──
print("8c. SITE_BASE_URL 的来源")
import brand
check("都没设 → 品牌域名", DI.site_base() == f"https://{brand.DOMAIN}")
io.open(os.environ["DESK_ENV_FILE"], "w", encoding="utf-8").write('# 注释\nexport SITE_BASE_URL="https://yishou.example.test/"\nSUBSCRIBE_URL=https://sub.example.test/x\nOPENAI_API_KEY=sk-not-real\n')
check(".env 里的 SITE_BASE_URL 生效（去引号、去末尾斜杠）", DI.site_base() == "https://yishou.example.test")
os.environ["SITE_BASE_URL"] = "https://env.example.test"
check("环境变量优先于 .env", DI.site_base() == "https://env.example.test")
os.environ["SITE_BASE_URL"] = "   "
check("环境变量是空白 → 回落到 .env", DI.site_base() == "https://yishou.example.test")
os.environ.pop("SITE_BASE_URL")
xt = DI.x_thread(DI.read_base(D1)[0], "zh")
check("X thread 预览用 .env 的站点地址和订阅页", xt["tweets"][-1]["text"].count("https://yishou.example.test/") >= 1
      and any("https://sub.example.test/x" in t["text"] for t in xt["tweets"]), xt["tweets"][-1])
check("links() 也用它", DI.links(D1, DI.read_base(D1)[0])["page"].startswith("https://yishou.example.test/digests/"))
os.remove(os.environ["DESK_ENV_FILE"])
check(".env 不存在 → 不崩，回落到品牌域名", DI.site_base() == f"https://{brand.DOMAIN}" and DI.env_value("SUBSCRIBE_URL") == "")

# ── 9. 预览 ────────────────────────────────────────────────────
print("9. 预览：与正式网页同一个渲染函数")
base8, blob8, _ = DI.read_base(D2)
pv = DI.apply_draft(base8, DI.make_draft(base8, blob8, {"set": {"headline": "预览里的标题<script>alert(1)</script>"}}))[0]
html = DI.render_preview(pv, "zh")
check("改过的标题出现在预览里，且被转义", "预览里的标题&lt;script&gt;" in html and "<script>alert(1)" not in html)
check("链接在新标签页打开", '<base target="_blank">' in html)
check("英文预览", 'lang="en"' in DI.render_preview(pv, "en") and 'lang="zh' in DI.render_preview(pv, "whatever"))
import build_site as BS
check("就是 build_site.render_page 的输出", html.replace('<head>\n<base target="_blank">', "<head>", 1)
      == BS.render_page(pv, BS.digest_path_for(pv["date"], pv.get("edition", "")), "zh", site_base=None, has_other=False))

# ── 10. HTTP ───────────────────────────────────────────────────
print("10. 后台接口：要登录、要确认")
PW = secrets.token_urlsafe(12)
DA.save_auth(DA.hash_password(PW, iters=1000))
http_calls = []
DI.trigger_review = lambda date, publish, runner=None: (http_calls.append((date, publish)), (True, "stub"))[1]
DI.gh_ready = lambda runner=None: True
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
    r = conn.getresponse(); rawb = r.read().decode("utf-8"); conn.close()
    try: j = json.loads(rawb)
    except ValueError: j = None
    return r.status, dict(r.getheaders()), rawb, j

tip4 = remote_tip()
for m, p, b in [("GET", "/api/issues", None), ("GET", f"/api/issue?date={D2}", None),
                ("POST", "/api/issue/draft", {"date": D2, "set": {"headline": "x"}}),
                ("POST", "/api/issue/push", {"date": D2, "publish": True, "confirm": D2}),
                ("POST", "/api/issue/discard", {"date": D2})]:
    check(f"{m} {p} 未登录 → 401", req(m, p, b)[0] == 401)
check("未登录的请求没存草稿、没推送、没触发", DI.load_draft(D2) is None and remote_tip() == tip4 and not http_calls)
st, hd, _, _ = req("POST", "/api/login", {"password": PW})
COOKIE = hd["Set-Cookie"].split(";")[0]
st, _, page, _ = req("GET", "/", cookie=COOKIE)
check("首页是编辑台", st == 200 and "编辑台" in page and "/api/issue/draft" in page)
st, _, page, _ = req("GET", "/sources", cookie=COOKIE)
check("订阅频道搬到 /sources，左侧导航条能回编辑台", st == 200 and "<h1>订阅频道" in page and 'class="nav" href="/"' in page)
st, _, _, j = req("GET", "/api/issues", cookie=COOKIE)
check("期次列表", st == 200 and [i["date"] for i in j["issues"]] == [D2, D1] and j["gh"] is True and j["issues"][1]["take"] == "draft")
st, _, _, j = req("GET", "/api/issues?sync=1", cookie=COOKIE)
check("同步后照常列出", st == 200 and j["warning"] == "" and len(j["issues"]) == 2)
st, _, _, j = req("GET", f"/api/issue?date={D2}", cookie=COOKIE)
BLOB = j["blob"]
check("取一期：带上线上版本号", BLOB == DI.read_base(D2)[1] and len(BLOB) == 40)
check("取一期：线上版本 + 本机草稿 + 冲突", st == 200 and j["base"]["date"] == D2 and j["draft"] == {"set": {}, "remove": [], "take": None} and j["conflicts"] == [])
check("坏日期 → 400", req("GET", "/api/issue?date=../x", cookie=COOKIE)[0] == 400 and req("GET", "/api/issue", cookie=COOKIE)[0] == 400)
st, _, _, j = req("POST", "/api/issue/draft", {"date": D2, "set": {"headline": "接口改的标题"}, "remove": [], "take": None, "lang": "zh"}, cookie=COOKIE)
check("存草稿：回传整理后的草稿", j["draft"] == {"set": {"headline": "接口改的标题"}, "remove": [], "take": None})
check("存草稿：回改动数与预览", st == 200 and j["changes"] == 1 and "接口改的标题" in j["html"] and j["conflicts"] == [] and j["stale_en"] == 1)
check("草稿落在本机，远端没变", DI.load_draft(D2)["set"]["headline"]["after"] == "接口改的标题" and remote_tip() == tip4)
st, _, _, j = req("POST", "/api/issue/draft", {"date": D2, "set": {"status": "published"}}, cookie=COOKIE)
check("白名单外的字段 → 400，原草稿不受影响", st == 400 and "不能改" in j["error"] and DI.load_draft(D2)["set"].keys() == {"headline"})
st, _, _, j = req("POST", "/api/issue/draft", {"date": D2, "set": {"headline": "接口改的标题"}, "take": {"zh": "长" * 700, "en": "", "approved": True}}, cookie=COOKIE)
check("判断不合格：这一处不存并说明，其余照存（不让一处错卡住全部保存）", st == 200 and len(j["errors"]) == 1 and "我的判断" in j["errors"][0]
      and DI.load_draft(D2).get("take") is None and DI.load_draft(D2)["set"].keys() == {"headline"})
st, _, _, j = req("POST", "/api/issue/draft", {"date": D2, "set": {"headline": "接口改的标题", "themes.0.items.0.url": "www.x.com", "subhead": "链接填错时照样存上的副标题"}}, cookie=COOKIE)
check("链接填错：只跳过那一处", st == 200 and len(j["errors"]) == 1 and "http" in j["errors"][0] and DI.load_draft(D2)["set"].keys() == {"headline", "subhead"} and j["blob"] == BLOB)
req("POST", "/api/issue/draft", {"date": D2, "set": {"headline": "接口改的标题"}}, cookie=COOKIE)
for body in ({"date": D2, "publish": True, "base_blob": BLOB}, {"date": D2, "publish": True, "confirm": "yes", "base_blob": BLOB}, {"date": D2, "publish": True, "confirm": D1, "base_blob": BLOB}):
    st, _, _, j = req("POST", "/api/issue/push", body, cookie=COOKIE)
    check(f"推送没带对确认（{body.get('confirm')!r}）→ 400", st == 400 and "确认" in j["error"])
check("没确认：远端没变、没触发", remote_tip() == tip4 and not http_calls)
for bb in (None, "", "abc", 123):
    st, _, _, j = req("POST", "/api/issue/push", {"date": D2, "publish": True, "confirm": D2, "base_blob": bb}, cookie=COOKIE)
    check(f"推送没带预览过的版本（{bb!r}）→ 400", st == 400 and "base_blob" in j["error"])
st, _, _, j = req("POST", "/api/issue/push", {"date": D2, "publish": True, "confirm": D2, "base_blob": "0" * 40}, cookie=COOKIE)
check("带的版本不是线上现在的版本 → 400，说明要先同步", st == 400 and "同步" in j["error"])
check("版本不对：远端没变、没触发、草稿还在", remote_tip() == tip4 and not http_calls and DI.load_draft(D2) is not None)
st, _, _, j = req("POST", "/api/issue/push", {"date": D2, "publish": "true", "confirm": D2, "base_blob": BLOB}, cookie=COOKIE)
check("publish 不是布尔 true → 只推送、不发布", st == 200 and j["pushed"] and http_calls == [(D2, False)], http_calls)
check("推到了（临时）远端", remote_digest()["headline"] == "接口改的标题" and remote_tip() != tip4)
req("POST", "/api/issue/draft", {"date": D2, "set": {"subhead": "要丢掉的副标题"}}, cookie=COOKIE)
st, _, _, _ = req("POST", "/api/issue/discard", {"date": D2}, cookie=COOKIE)
check("丢弃本机改动", st == 200 and DI.load_draft(D2) is None)
# 发 X 的接口：要登录；演练直接触发；真发要确认 + 预览过的版本
xhttp = []
DI.trigger_post_x = lambda date, lang, mode, runner=None: (xhttp.append((date, lang, mode)), (True, "stub"))[1]
for body in ({"date": D1, "lang": "zh", "mode": "dry-run"}, {"date": D1, "lang": "zh", "mode": "post", "confirm": D1}):
    check(f"发 X 未登录 → 401（{body['mode']}）", req("POST", "/api/issue/post-x", body)[0] == 401)
check("未登录没触发任何东西", not xhttp)
blob_d1 = DI.read_base(D1)[1]
st, _, _, j = req("GET", f"/api/issue?date={D1}", cookie=COOKIE)
check("取一期：带发帖记录（两种语言）", st == 200 and set(j["x_state"]) == {"zh", "en"} and j["x_state"]["zh"]["posted"] is False)
st, _, _, j = req("POST", "/api/issue/post-x", {"date": D1, "lang": "zh", "mode": "dry-run"}, cookie=COOKIE)
check("演练不需要确认 → 触发 dry-run", st == 200 and j["triggered"] and xhttp == [(D1, "zh", "dry-run")], j)
xhttp.clear()
for body in ({"date": D1, "lang": "zh", "mode": "post", "base_blob": blob_d1}, {"date": D1, "lang": "zh", "mode": "post", "confirm": "yes", "base_blob": blob_d1},
             {"date": D1, "lang": "zh", "mode": "post", "confirm": D2, "base_blob": blob_d1}):
    st, _, _, j = req("POST", "/api/issue/post-x", body, cookie=COOKIE)
    check(f"真发没带对确认（{body.get('confirm')!r}）→ 400", st == 400 and "确认" in j["error"])
for bb in (None, "", "abc", 123):
    st, _, _, j = req("POST", "/api/issue/post-x", {"date": D1, "lang": "zh", "mode": "post", "confirm": D1, "base_blob": bb}, cookie=COOKIE)
    check(f"真发没带看过的版本（{bb!r}）→ 400", st == 400 and "base_blob" in j["error"])
st, _, _, j = req("POST", "/api/issue/post-x", {"date": D1, "lang": "zh", "mode": "yes", "confirm": D1, "base_blob": blob_d1}, cookie=COOKIE)
check("mode 不合法 → 400", st == 400 and "mode" in j["error"])
set_draft(D2, True); DI.fetch()
st, _, _, j = req("POST", "/api/issue/post-x", {"date": D2, "lang": "zh", "mode": "post", "confirm": D2, "base_blob": DI.read_base(D2)[1]}, cookie=COOKIE)
check("真发草稿期 → 400", st == 400 and "草稿" in j["error"])
set_draft(D2, False)
check("以上都没触发", not xhttp)
st, _, _, j = req("POST", "/api/issue/post-x", {"date": D1, "lang": "zh", "mode": "post", "confirm": D1, "base_blob": blob_d1}, cookie=COOKIE)
check("确认齐全 → 触发 post", st == 200 and j["triggered"] and xhttp == [(D1, "zh", "post")], (st, j))
server.shutdown(); server.server_close()

# ── 11. 页面 / 仓库 / 文档 ─────────────────────────────────────
print("11. 页面、仓库设置、文档")
H = desk_page.DESK_HTML
sandbox = re.search(r'<iframe[^>]*sandbox="([^"]*)"', H).group(1)
check("预览 iframe 在沙箱里，不能跑脚本", "allow-scripts" not in sandbox and "allow-same-origin" in sandbox)
check("页面的写请求都带 JSON Content-Type", "'Content-Type': 'application/json'" in H and H.count("fetch(") == 1)
check("发布前弹确认框，写明会发邮件、收不回来", "confirm(" in H and "收不回来" in H and "confirm: DATE" in H)
check("保存请求排队执行（不会乱序覆盖）", "chain.then(() => doSync(o))" in H)
check("推送前一定先存一次，没存上就不推", "if (!(await sync())) return;" in H)
check("存不上时仍能丢弃本机改动", "$('btnDiscard').disabled = false" in H)
check("预览里只留 http(s) 链接（白名单）；表单里的「原文」只认 http(s)", "scrubLinks(doc)" in H and "!/^https?:\\/\\//i.test(a.getAttribute('href')" in H and "/^https?:\\/\\//i.test(it.url" in H)
check("推送带上预览过的版本", "base_blob: BLOB" in H and "BLOB = j.blob" in H)
push_js = H[H.index("async function push(publish){"):H.index("async function discard(){")]
check("推送一开始就占住（连点不会发两次）", push_js.index("busy = true") < push_js.index("await sync()") < push_js.index("confirm("))
xpage_js = H[H.index("async function postX(mode){"):H.index("function setView(v){")]
check("发 X：调 /api/issue/post-x，真发带确认和看过的版本", "/api/issue/post-x" in H and "confirm: DATE" in xpage_js and "base_blob: BLOB" in xpage_js)
check("发 X：真发前弹确认框，写明费用、公开、不退费、链接域名以仓库为准", "confirm(" in xpage_js and "估算费用" in xpage_js and "公开" in xpage_js and "不退" in xpage_js and "SITE_BASE_URL" in xpage_js)
check("发 X：一开始就占住（连点不会触发两次）", xpage_js.index("XBUSY = true") < xpage_js.index("await sync()") < xpage_js.index("confirm("))
check("发 X：草稿 / 有本机改动 / 版本过期 / 已发过时真发按钮不可用", "const canPost = GH && !stuck && !why.length;" in H
      and all(t in H for t in ("这一期还没发布", "本机有没推送的改动", "线上版本已更新", "已经发过了")))
check("发 X：演练按钮不受这些限制，真发按钮单独判断", 'data-xpost="dry-run"' in H and "${canPost ? '' : 'disabled'}" in H)
check("发 X：上一次触发的结果只在同一期、同一语言下显示，同步或重新点时清掉", "XRESULT.date === DATE && XRESULT.lang === LANG" in H and "XRESULT = null; renderXPanel();" in H and "RESULT = null; XRESULT = null;" in H)
check("发 X：发过的每一条给链接，发到一半会说从哪条接着发", "st.urls.map" in H and "接着发" in H)
check("版本过期 / 有没存上的字段 / 有冲突时按钮不可用", "const blocked = busy || STALE || (LAST.conflicts || []).length > 0 || (LAST.errors || []).length > 0;" in H)
check("换一期前改动没存上会先问", "仍要继续吗" in H and "if (timer || UNSAVED)" in H)
check("换了一期之后才回来的保存结果不采用", "if (date !== DATE) return false;" in H)
check("页面没有外部资源", not re.search(r'(src|href)="https?://', H))
gi = io.open(".gitignore", encoding="utf-8").read()
check(".gitignore 排除 .desk/", re.search(r"^\.desk/$", gi, re.M) is not None)
check("git 确实忽略 .desk/ 下的草稿", subprocess.run(["git", "check-ignore", "-q", ".desk/drafts/2026-10-02.json"]).returncode == 0)
check(".vercelignore 不上传 .desk/ 和 data/", ".desk/" in io.open(".vercelignore", encoding="utf-8").read() and "data/" in io.open(".vercelignore", encoding="utf-8").read())
check("测试没有在真实仓库里留下 .desk/drafts 的文件", not os.path.exists(os.path.join(_ROOT, ".desk", "drafts", f"{D2}.json")))
tests_yml = io.open(".github/workflows/tests.yml", encoding="utf-8").read()
check("改稿记录的提交不触发测试工作流", "'data/edits/**'" in tests_yml)
for wfname in ("daily-ai.yml", "review.yml", "republish.yml"):
    w = io.open(os.path.join(".github", "workflows", wfname), encoding="utf-8").read()
    check(f"{wfname} 的 git add 不会被 data/edits/ 绊住", "git add data/\n" not in w and "data/edits" not in w)
src = io.open("scripts/desk_issues.py", encoding="utf-8").read()
check("desk_issues 不发邮件、不直接调发信脚本", "send_email" not in src and "send_buttondown" not in src and "resend" not in src.lower())
check("desk_issues 跑 git / gh 都不经 shell", "shell=True" not in src and "os.system" not in src)
readme = io.open("README.md", encoding="utf-8").read(); guide = io.open("部署指南.md", encoding="utf-8").read()
check("README 文件表列出编辑台的脚本", all(f"`scripts/{n}`" in readme for n in ("desk_issues.py", "desk_page.py")) and "data/edits/" in readme)
check("部署指南有「本地编辑台」一节：怎么开、推送与发布的区别、改稿记录", "### 本地编辑台" in guide and "发布这期" in guide
      and "data/edits/" in guide and ".desk/" in guide and "gh auth login" in guide)

shutil.rmtree(_TMP, ignore_errors=True)
print(f"\n{ok} passed, {fail} failed")
sys.exit(1 if fail else 0)
