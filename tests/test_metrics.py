# -*- coding: utf-8 -*-
"""监控面板一期：source_stats.py（每期按源统计）→ collect_metrics.py（每天汇总 + 告警）→ metrics 分支 → 编辑台 /metrics。

不变量：
  1. 按源统计只解析素材文本，不动抓取代码；「用上」= 条目链接出现在该源当天的内容里；
  2. 用量汇总读 data/usage/；有一笔没单价就不报花费；
  3. 停更告警只针对配置里启用的源，且要有按源统计的历史；
  4. 同一条告警只在第一次出现时发邮件；
  5. 监控数据只推 metrics 分支，Vercel 不部署它；编辑台只读、不碰工作区。
全部离线。
"""

# ── 路径自举 ──
import os, sys, tempfile
_HERE = os.path.dirname(os.path.abspath(__file__))
_ROOT = os.path.dirname(_HERE)
sys.path.insert(0, os.path.join(_ROOT, "scripts"))
os.chdir(_ROOT)
_TMP = os.path.join(tempfile.gettempdir(), "daily_ai_tests", "metrics")
import io, re, json, shutil, types, subprocess

sys.modules.setdefault("resend", types.ModuleType("resend"))

import source_stats as SS
import collect_metrics as CM

ok = fail = 0
def check(name, cond, extra=""):
    global ok, fail
    if cond: ok += 1; print(f"  ✓ {name}")
    else:    fail += 1; print(f"  ✗ {name}  {extra}")

shutil.rmtree(_TMP, ignore_errors=True)
os.makedirs(_TMP)

# ── 1. 按源统计 ───────────────────────────────────────────────
print("1. source_stats")
S1 = ("## Ann (CEO @ acme)\n- 推文一\n  URL: https://x.com/ann/status/1\n- 推文二\n  URL: https://x.com/ann/status/2\n"
      "## Bob (researcher)\n- 推文三\n  URL: https://x.com/bob/status/3\n\n"
      "### PODCAST: Pod Show — Ep 9\nURL: https://pod.example.com/9\nTRANSCRIPT(excerpt):\n…\n"
      "[source1 blog feed 拉取失败: timeout]")
S2 = ("\n## NEWSLETTER: AINews\n### 今天\nURL: https://www.latent.space/p/x\n正文提到 https://openai.com/a 和 https://github.com/b/c\n"
      "### 昨天\nURL: https://www.latent.space/p/y\n…\n"
      "\n## NEWSLETTER: Simon Willison\n### 一篇\nURL: https://simonwillison.net/1\n"
      "[source2 部分源失败(忽略): ['Mistral News: HTTP 403', 'x: [y]']]")
S3 = "\n## YOUTUBE 频道: Andrej Karpathy（feed 里的频道名: Andrej）\n### VIDEO: 讲座\nURL: https://www.youtube.com/watch?v=k1\nPUBLISHED: …"
DG = {"themes": [{"items": [{"url": "https://openai.com/a"}, {"url": "https://x.com/ann/status/2", "extra_urls": [{"url": "https://www.youtube.com/watch?v=k1"}]},
                            {"url": "https://unrelated.example.com/z"}]}]}
st = SS.compute(S1, S2, S3, DG)
by = {(r["group"], r["name"]): r for r in st["sources"]}
check("X 账号按名字分开、名字去掉括号里的简介", ("X", "Ann") in by and ("X", "Bob") in by and by[("X", "Ann")]["entries"] == 2)
check("播客单独一行，不算进上面的 X 账号", ("播客", "Pod Show") in by and by[("X", "Bob")]["entries"] == 1)
check("简报按名字、条数按「### 」数", by[("简报", "AINews")]["entries"] == 2 and by[("简报", "Simon Willison")]["entries"] == 1)
check("YouTube 频道名去掉「feed 里的频道名」", ("YouTube", "Andrej Karpathy") in by)
check("「用上」：条目链接（含 extra_urls）出现在该源的内容里", by[("简报", "AINews")]["selected"] == 1 and by[("X", "Ann")]["selected"] == 1
      and by[("YouTube", "Andrej Karpathy")]["selected"] == 1 and by[("X", "Bob")]["selected"] == 0 and by[("简报", "Simon Willison")]["selected"] == 0)
check("抓取出错的行都记下（列表里的每个错误都留）", len(st["errors"]) == 2 and "Mistral News: HTTP 403" in st["errors"][1] and "x: [y]" in st["errors"][1], st["errors"])
e2 = SS.compute("## Swyx (achieve (ambition) & more\n- t\n  URL: https://x.com/s/1", "",
                "[source3 部分频道无更新/失败(忽略): ['A: 近 30h 内无更新（已跳过）', 'B: 近 30h 内无更新（已跳过）']]\n"
                "[source3 部分频道无更新/失败(忽略): ['C: 近 30h 内无更新', 'D: HTTP 500']]", {"themes": []})
check("简介里套括号的账号名只取第一个「 (」之前", e2["sources"][0]["name"] == "Swyx")
check("「无更新」不算出错：全是无更新的整行丢掉，混着的只留真错误", e2["errors"] == ["source3 部分频道无更新/失败(忽略): D: HTTP 500"], e2["errors"])
check("按类别汇总", st["totals"]["X"] == {"sources": 2, "entries": 3, "selected": 1} and st["totals"]["简报"]["entries"] == 3)
check("不带内部的 URL 集合（digest 里不放大块数据）", all("_urls" not in r for r in st["sources"]))
check("空素材也不报错", SS.compute("", "", "", {"themes": []}) == {"sources": [], "errors": [], "totals": {}})
gb = io.open("scripts/generate_brief.py", encoding="utf-8").read()
check("generate_brief：统计放在所有模型调用之后（不进 prompt）、出错不拖垮出刊",
      gb.index("source_stats.compute") > gb.index('label="my_take"') and "统计不该拖垮出刊" in gb)

# ── 2. 用量汇总 ───────────────────────────────────────────────
print("2. 用量汇总")
UD = os.path.join(_TMP, "usage")
def put(day, rows, name="run-1.jsonl"):
    os.makedirs(os.path.join(UD, day), exist_ok=True)
    with open(os.path.join(UD, day, name), "a", encoding="utf-8") as f:
        for r in rows:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
put("2026-10-25", [{"kind": "llm", "label": "write:c1", "model": "m", "input": 1000, "output": 100, "cached": 400, "total": 1100},
                   {"kind": "llm", "label": "factcheck:c1", "model": "m", "input": 2000, "output": 200, "cached": 0, "total": 2200},
                   {"kind": "tts", "provider": "doubao_podcast", "chars": 2000, "seconds": 400.0},
                   {"kind": "email", "provider": "resend", "to": 1, "ok": True},
                   {"kind": "email", "provider": "buttondown", "to": 0, "ok": False}])
put("2026-10-26", [{"kind": "llm", "label": "select", "model": "m", "input": 500, "output": 50, "total": 550}], name="run-2.jsonl")
cfg = {"budget_usd_month": 400, "llm_prices_usd_per_million_tokens": {"m": {"input": 2.0, "cached_input": 0.5, "output": 8.0}},
       "tts_prices_usd_per_10k_chars": {"doubao_podcast": 1.0}}
u = CM.usage_summary(UD, "2026-10-26", cfg)
d25 = next(d for d in u["daily"] if d["date"] == "2026-10-25")
check("按天汇总 tokens / 缓存 / 配音 / 发信（成功和失败分开）", (d25["llm_calls"], d25["input"], d25["output"], d25["cached"], d25["tts_chars"]) == (2, 3000, 300, 400, 2000)
      and d25["emails"]["resend"]["sent"] == 1 and d25["emails"]["buttondown"]["failed"] == 1, d25)
want = (600 * 2.0 + 400 * 0.5 + 100 * 8.0 + 2000 * 2.0 + 200 * 8.0) / 1e6 + 2000 / 1e4 * 1.0
check("花费：未缓存 / 缓存 / 输出分开计价，加上配音", abs(d25["cost_usd"] - round(want, 4)) < 1e-9, (d25["cost_usd"], want))
check("近 7 天按步骤（write:c1 → write）", {r["label"] for r in u["by_label_7d"]} == {"write", "factcheck", "select"})
check("本月：调用数、tokens、按天数推算月底、带预算", u["month"]["llm_calls"] == 3 and u["month"]["tokens"] == 3850 and u["month"]["budget_usd"] == 400
      and u["month"]["projected_usd"] == round(u["month"]["cost_usd"] / 26 * 31, 2))
u2 = CM.usage_summary(UD, "2026-10-26", {"llm_prices_usd_per_million_tokens": {"m": {"input": None, "output": None}}})
check("有一笔没单价 → 不报花费（避免少算），每天的花费也是空、不是 0", u2["month"]["cost_usd"] is None and u2["priced"] is False
      and all(d["cost_usd"] is None for d in u2["daily"]))
check("一笔都没有 → 也不报花费", CM.usage_summary(os.path.join(_TMP, "none"), "2026-10-26", cfg)["month"]["cost_usd"] is None)

# ── 3. 内容源与质量 ───────────────────────────────────────────
print("3. 内容源与质量")
DD = os.path.join(_TMP, "data")
os.makedirs(DD)
def digest(day, stats=None, **kw):
    d = {"date": day, "status": "published", "themes": [{"items": [{"url": "https://www.anthropic.com/news/x"}, {"url": "https://x.com/a/status/1"}]}], **kw}
    if stats is not None:
        d["source_stats"] = stats
    json.dump(d, open(os.path.join(DD, f"digest_{day}.json"), "w"), ensure_ascii=False)
row = lambda g, n, e, s: {"group": g, "name": n, "entries": e, "chars": 100, "selected": s}  # noqa: E731
digest("2026-10-10")                                     # 还没按源统计的老期次
digest("2026-10-15", {"sources": [row("简报", "AINews", 3, 1), row("简报", "Import AI", 1, 0)], "errors": [], "totals": {"简报": {"sources": 2, "entries": 4, "selected": 1}}})
digest("2026-10-24", {"sources": [row("简报", "AINews", 2, 2), row("X", "Ann", 4, 1)], "errors": ["[source2 部分源失败(忽略): ['Mistral: 403']]"],
                      "totals": {}}, pipeline={"version": "v2", "check_numbers": [{"t": 1}], "weak_links": [{}, {}],
                                               "fact_check": {"mode": "shadow", "flagged": 2, "dropped": 0, "errors": 0}})
json.dump({"video": {"file": "x.mp4", "youtube": {"id": "abc"}, "shorts": {"s1": {}, "s2": {}}}, "qc": {"errors": [], "warnings": ["w"]}},
          open(os.path.join(DD, "video_2026-10-24.json"), "w"))
digs = CM.daily_digests(DD, CM.days_back("2026-10-26", 30))
conf = [("简报", "AINews"), ("简报", "Import AI"), ("简报", "Never Seen")]
ss = CM.source_summary(digs, "2026-10-26", conf, stale_days=7)
sp = {(p["group"], p["name"]): p for p in ss["sources"]}
check("从第一份按源统计的期次开始算", ss["tracked_since"] == "2026-10-15")
check("累计有内容天数 / 来了几条 / 用上几条 / 使用率", (sp[("简报", "AINews")]["days"], sp[("简报", "AINews")]["entries"], sp[("简报", "AINews")]["selected"], sp[("简报", "AINews")]["use_rate"]) == (2, 5, 3, 0.6))
check("配置里启用、11 天没内容 → 停更", sp[("简报", "Import AI")]["stale"] and sp[("简报", "Import AI")]["stale_days"] == 11)
check("配置里有、统计以来从没来过 → 从统计开始那天算", sp[("简报", "Never Seen")]["stale"] and sp[("简报", "Never Seen")]["stale_days"] == 12)
check("X 账号不在配置里 → 不报停更", not sp[("X", "Ann")]["stale"])
check("停更的排最前", ss["sources"][0]["stale"])
check("链接站点分布（去掉 www.，老期次也算）", ss["link_hosts_30d"][0] == {"host": "anthropic.com", "items": 3} or ss["link_hosts_30d"][0]["items"] == 3, ss["link_hosts_30d"])
check("近 7 天抓取出错", ss["errors_7d"] and ss["errors_7d"][0]["date"] == "2026-10-24")
check("没有任何按源统计 → 不报停更（刚上线时不误报）", not any(p["stale"] for p in CM.source_summary({}, "2026-10-26", conf)["sources"]))
q = CM.quality_summary(digs, DD, "2026-10-26")["daily"]
q24 = next(r for r in q if r["date"] == "2026-10-24")
check("质量：流水线、请核对数字、链接对不上、事实核对、视频 / YouTube / Shorts、质检",
      (q24["pipeline"], q24["check_numbers"], q24["weak_links"], q24["fact_check"]["flagged"], q24["youtube"], q24["shorts"], q24["qc_warnings"]) == ("v2", 1, 2, 2, True, 2, 1), q24)
check("老期次没有 pipeline → 算 v1、没有事实核对", next(r for r in q if r["date"] == "2026-10-10")["pipeline"] == "v1")

# ── 4. 工作流成功率 ───────────────────────────────────────────
print("4. 工作流")
def run(wf, concl, day, mins=5, status="completed"):
    return {"path": f".github/workflows/{wf}", "name": wf, "status": status, "conclusion": concl, "event": "schedule",
            "created_at": f"{day}T10:00:00Z", "run_started_at": f"{day}T10:00:00Z", "updated_at": f"{day}T10:{mins:02d}:00Z", "html_url": f"https://gh/{wf}/{day}"}
runs = [run("daily-ai.yml", "success", "2026-10-25"), run("daily-ai.yml", "failure", "2026-10-24", 9), run("daily-ai.yml", "success", "2026-10-01"),
        run("news-video.yml", "cancelled", "2026-10-26"), run("news-video.yml", None, "2026-10-26", status="in_progress")]
rs = {r["workflow"]: r for r in CM.runs_summary(runs, "2026-10-26", ["daily-ai.yml", "news-video.yml", "weekly.yml"])}
check("近 7 天：成功 / 失败 / 成功率 / 平均耗时", rs["daily-ai.yml"]["7d"]["success"] == 1 and rs["daily-ai.yml"]["7d"]["failure"] == 1
      and rs["daily-ai.yml"]["7d"]["success_rate"] == 0.5 and rs["daily-ai.yml"]["7d"]["avg_minutes"] == 7.0)
check("近 30 天包含更早的", rs["daily-ai.yml"]["30d"]["runs"] == 3)
check("最近一次失败带链接", rs["daily-ai.yml"]["last_failure"]["url"] == "https://gh/daily-ai.yml/2026-10-24")
check("取消算失败率的分母；进行中的不算", rs["news-video.yml"]["7d"]["runs"] == 1 and rs["news-video.yml"]["7d"]["success_rate"] == 0.0)
check("没跑过的工作流：成功率为空", rs["weekly.yml"]["7d"]["success_rate"] is None and rs["weekly.yml"]["last"] is None)

# ── 5. 告警与输出 ─────────────────────────────────────────────
print("5. 告警与输出")
snap = {"date": "2026-10-26", "sources": ss, "runs": list(rs.values()), "github": {"repo_size_mb": 2000, "artifacts": {"mb": 810}},
        "usage": {"daily": [{"date": f"2026-10-{d:02d}", "llm_calls": 9, "input": 30000, "output": 5000} for d in range(20, 26)]
                           + [{"date": "2026-10-26", "llm_calls": 30, "input": 120000, "output": 20000}],
                  "month": {"month": "2026-10", "projected_usd": 350, "budget_usd": 400}},
        "quality": {"daily": [{"date": "2026-10-26", "fact_check": {"block": True}}]}, "errors": {"buttondown": "HTTP 401"}}
al = CM.alerts(snap, {"thresholds": {}})
keys = [a["key"] for a in al]
texts = " | ".join(a["text"] for a in al)
check("停更的源告警", "stale:简报:Import AI" in keys)
check("成功率低于 80% 告警（error 级）", any(a["key"] == "rate:daily-ai.yml" and a["level"] == "error" for a in al))
check("仓库超过阈值、产物超过 400 MB 告警", "repo_size" in keys and "artifacts" in keys)
check("当天 tokens 是平常 3 倍以上告警", any(k.startswith("spike:2026-10-26") for k in keys), texts)
check("月底预计超预算 80% 告警", "budget:2026-10" in keys)
check("事实核对停在草稿告警；采集出错、单次抓取出错是 info 级（不发邮件）", "fcblock:2026-10-26" in keys and any(a["key"] == "collect:buttondown" and a["level"] == "info" for a in al)
      and all(a["level"] == "info" for a in al if a["key"].startswith("srcerr:")) and any(a["key"].startswith("srcerr:") for a in al))
prev = {"alerts": [a for a in al if a["key"] != "artifacts"]}
fresh = CM.new_alerts({"alerts": al}, prev)
check("只有新出现的告警算「新」（发邮件）；info 级不发", [a["key"] for a in fresh] == ["artifacts"])
check("没有上一份快照 → 全部（除 info）都是新的", len(CM.new_alerts({"alerts": al}, None)) == len([a for a in al if a["level"] != "info"]))
OUT = os.path.join(_TMP, "out")
for day in ("2026-10-25", "2026-10-26", "2026-10-26"):
    CM.write_out({"date": day, "generated_at": "x", "alerts": [], "usage": {"daily": [{"input": 1, "output": 2, "llm_calls": 1}]}, "github": {"repo_size_mb": 5}}, OUT)
hist = json.load(open(os.path.join(OUT, "history.json")))
check("输出 latest / daily / history；同一天重跑只留一行", os.path.exists(os.path.join(OUT, "latest.json")) and os.path.exists(os.path.join(OUT, "daily", "2026-10-25.json"))
      and [h["date"] for h in hist] == ["2026-10-25", "2026-10-26"] and hist[-1]["tokens"] == 3 and hist[-1]["repo_size_mb"] == 5)
snap2 = CM.collect("2026-10-26", data_dir=DD, network=False)
check("离线 collect：各块都在，联网的几块记明原因", all(k in snap2 for k in ("usage", "sources", "quality", "alerts", "pending")) and "runs" in snap2["errors"])

# ── 6. 分支、工作流、编辑台 ───────────────────────────────────
print("6. 分支、工作流、编辑台")
src = lambda p: io.open(p, encoding="utf-8").read()  # noqa: E731
vj = json.loads(src("vercel.json"))
check("vercel.json：metrics 分支不部署", vj.get("git", {}).get("deploymentEnabled", {}).get("metrics") is False)
wf = src(".github/workflows/metrics.yml")
check("metrics.yml：每天定时 + 手动；能读 Actions、能写仓库；有新告警才发邮件",
      "schedule:" in wf and "workflow_dispatch" in wf and "actions: read" in wf and "contents: write" in wf and "--email" in wf
      and "metrics_branch.sh prepare" in wf and "metrics_branch.sh publish" in wf)
mc = json.loads(src("config/metrics.json"))
check("config/metrics.json：预算 400、监控的工作流列表、阈值", mc["budget_usd_month"] == 400 and "daily-ai.yml" in mc["workflows"] and mc["thresholds"]["source_stale_days"] == 14)

# metrics_branch.sh：临时远端上建分支、追加、不带 main 的文件
G = os.path.join(_TMP, "git")
os.makedirs(G)
sh = lambda *a, cwd=None: subprocess.run(list(a), cwd=cwd, capture_output=True, text=True, env=dict(os.environ, GIT_TERMINAL_PROMPT="0"))  # noqa: E731
sh("git", "init", "-q", "--bare", "remote.git", cwd=G)
sh("git", "clone", "-q", "remote.git", "work", cwd=G)
W = os.path.join(G, "work")
for a in (("config", "user.email", "t@t"), ("config", "user.name", "t")):
    sh("git", *a, cwd=W)
io.open(os.path.join(W, "main_file.txt"), "w").write("x")
sh("git", "add", "main_file.txt", cwd=W); sh("git", "commit", "-qm", "init", cwd=W); sh("git", "push", "-q", "origin", "HEAD:main", cwd=W)
script = os.path.join(_ROOT, "scripts", "metrics_branch.sh")
r1 = sh("bash", script, "prepare", os.path.join(G, "m1"), cwd=W)
io.open(os.path.join(G, "m1", "metrics", "latest.json"), "w").write('{"date": "d1"}')
r2 = sh("bash", script, "publish", os.path.join(G, "m1"), cwd=W)
sh("git", "worktree", "remove", "--force", os.path.join(G, "m1"), cwd=W); sh("git", "branch", "-D", "metrics", cwd=W)
sh("bash", script, "prepare", os.path.join(G, "m2"), cwd=W)
io.open(os.path.join(G, "m2", "metrics", "latest.json"), "w").write('{"date": "d2"}')
sh("bash", script, "publish", os.path.join(G, "m2"), cwd=W)
files = sh("git", "ls-tree", "-r", "--name-only", "metrics", cwd=os.path.join(G, "remote.git")).stdout.split()
log = sh("git", "log", "--oneline", "metrics", cwd=os.path.join(G, "remote.git")).stdout.strip().splitlines()
check("metrics_branch.sh：第一次建孤立分支、之后接着追加；分支里没有 main 的文件", r1.returncode == 0 and r2.returncode == 0
      and sorted(files) == ["README.md", "metrics/latest.json", "vercel.json"] and len(log) == 2, (files, log, r1.stderr, r2.stderr))
vj_m = json.loads(sh("git", "show", "metrics:vercel.json", cwd=os.path.join(G, "remote.git")).stdout or "{}")
check("metrics 分支自带 vercel.json 关掉部署（Vercel 读被推送提交里的配置，main 上的设置管不到孤立分支）", vj_m.get("git", {}).get("deploymentEnabled") is False, vj_m)

# 编辑台：读远端 metrics 分支（假仓库）
os.environ["DESK_REPO"] = W
import desk_issues as DI
import desk_metrics as DM
j = DM.load()
check("编辑台 load：fetch 后读 latest.json（d2）", j["ok"] and j["latest"]["date"] == "d2" and j["history"] == [], j)
r = sh("git", "status", "--porcelain", cwd=W).stdout
check("编辑台只读：工作区不动、当前分支不变", r.strip() == "" and sh("git", "branch", "--show-current", cwd=W).stdout.strip() in ("main", "master"))
sh("git", "remote", "set-url", "origin", os.path.join(G, "nope.git"), cwd=W)
j2 = DM.load()
check("取不到最新（离线）→ 用本机上次取到的，并说明", j2["ok"] and j2["latest"]["date"] == "d2" and "上次取到的" in j2["warning"], j2.get("warning"))
sh("git", "update-ref", "-d", "refs/remotes/origin/metrics", cwd=W)
j3 = DM.load(fetch=False)
check("从没取到过 → 提示去跑一次「监控数据」", not j3["ok"] and "metrics.yml" in j3["error"])
os.environ.pop("DESK_REPO", None)
adm = src("scripts/admin.py")
check("admin：/metrics 页和 /api/metrics 都在登录之后", adm.index('path == "/metrics"') > adm.index("if not self._logged_in():") and '"/api/metrics"' in adm)
import desk_page, desk_theme, admin as _admin
check("三个后台页面都有同一条左侧导航（改稿 / 数据 / 订阅频道），各自高亮当前页",
      all('href="/metrics"' in h and 'href="/sources"' in h and 'class="rail"' in h for h in (desk_page.DESK_HTML, DM.METRICS_HTML, _admin.PAGE_HTML))
      and 'class="nav on" href="/metrics"' in DM.METRICS_HTML and 'class="nav on" href="/sources"' in _admin.PAGE_HTML and 'class="nav on" href="/"' in desk_page.DESK_HTML)
check("三个页面共用一套配色（desk_theme.THEME_CSS），占位符都换掉了", all(desk_theme.THEME_CSS in h and "/*DESK_THEME*/" not in h and "DESK_RAIL" not in h
      for h in (desk_page.DESK_HTML, DM.METRICS_HTML, _admin.PAGE_HTML)))
check("页面里不再有旧的深色配色", all("#0f1115" not in h and "#6ea8fe" not in h for h in (desk_page.DESK_HTML, DM.METRICS_HTML, _admin.PAGE_HTML)))
html = DM.METRICS_HTML
check("数据页：一类一个标签页（各平台 / 告警 / 花费与用量 / 稳定性 / 内容源 / 内容质量 / 订阅与邮件 / 容量 / 待接入），标签上带告警数，记住上次选的",
      all(f"tab('{t}'" in html for t in ("platform", "alerts", "usage", "runs", "sources", "quality", "subs", "capacity", "pending"))
      and "TAB_OF" in html and "localStorage" in html and "hashchange" in html and 'role="tablist"' in html)
check("柱状图：刻度和日期在 SVG 外（宽屏不被拉扁），SVG 固定像素高度", 'class="axis"' in html and 'class="dates"' in html and 'height="${H}"' in html and not re.search(r"<text[\s>]", html))   # <textarea> 不算
check("数据页：七块都在、内联无外部依赖、输出都转义", all(s in html for s in ("告警", "花费与用量", "稳定性", "内容源", "内容质量", "订阅与邮件", "容量"))
      and "<script src" not in html and "http://" not in html.replace("http://www.w3.org", "") and "esc(" in html)

shutil.rmtree(_TMP, ignore_errors=True)
_mw = io.open(".github/workflows/metrics.yml", encoding="utf-8").read()
_wr = _mw.split("- name: 各平台周报")[1].split("\n      - name:")[0] if "- name: 各平台周报" in _mw else ""
check("metrics.yml：各平台周报在自动填之后、非阻断、Telegram 只经 secrets 进 env、读监控快照的 history.json",
      _mw.index("各平台数据自动填") < _mw.index("各平台周报") and "continue-on-error: true" in _wr
      and "secrets.TELEGRAM_BOT_TOKEN" in _wr and "secrets." not in _wr.split("run:")[1]
      and "metrics-branch/metrics/history.json" in _wr, _wr[:300])
_as = _mw.split("- name: 各平台数据自动填")[1].split("\n      - name:")[0] if "- name: 各平台数据自动填" in _mw else ""
check("metrics.yml：各平台数据自动填在推 metrics 分支之后、非阻断、YouTube key 只经 secrets 进 env、只提交 platform_stats.json",
      _mw.index("推到 metrics 分支") < _mw.index("各平台数据自动填") and "continue-on-error: true" in _as
      and "secrets.YOUTUBE_API_KEY" in _as and "secrets." not in _as.split("run:")[1]
      and "git add -- data/platform_stats.json" in _as, _as[:300])
_h = DM.METRICS_HTML
check("各平台：认 #platform:<日期>:<平台>（手机发布包「发完记一笔」）——日期选好、卡片亮框、用过就收起",
      "function pfHash()" in _h and "PF.date = hz.date" in _h and "pfFocus(hz.p)" in _h and ".pf .card.focus" in _h
      and "history.replaceState(null, '', '#' + cur)" in _h)
check("各平台：链接里的日期不在近 14 天 → 提示并回到昨天", "不在近 14 天里" in _h)
check("各平台：没登录 → 登录完回数据页、# 带上", "location.replace('/login?next=/metrics' + location.hash)" in _h)
print(f"\n{ok} passed, {fail} failed")
sys.exit(1 if fail else 0)
