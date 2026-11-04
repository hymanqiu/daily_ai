# -*- coding: utf-8 -*-
"""用量记账（scripts/usage_log.py）：每次调模型 / 配音 / 发邮件记一行 → data/usage/<日期>/<运行标识>.jsonl。

不变量：
  1. 本机和测试默认不记，Actions 里默认记，DAILY_AI_USAGE 显式开关优先；
  2. 一次运行一个文件，几个工作流同一天写也不会在 git 里冲突；
  3. 记账出错绝不抛异常；
  4. 所有调模型 / 配音 / 发邮件的出口都接上了，工作流最后都会补提交 data/usage/。
全部离线。
"""

# ── 路径自举 ──
import os, sys, tempfile
_HERE = os.path.dirname(os.path.abspath(__file__))
_ROOT = os.path.dirname(_HERE)
sys.path.insert(0, os.path.join(_ROOT, "scripts"))
os.chdir(_ROOT)
_TMP = os.path.join(tempfile.gettempdir(), "daily_ai_tests", "usage_log")
import io, re, json, shutil, types

sys.modules.setdefault("resend", types.ModuleType("resend"))

import usage_log as U

ok = fail = 0
def check(name, cond, extra=""):
    global ok, fail
    if cond: ok += 1; print(f"  ✓ {name}")
    else:    fail += 1; print(f"  ✗ {name}  {extra}")

KEYS = ("DAILY_AI_USAGE", "GITHUB_ACTIONS", "GITHUB_RUN_ID", "GITHUB_RUN_ATTEMPT", "GITHUB_JOB", "GITHUB_WORKFLOW",
        "GITHUB_WORKFLOW_REF", "DAILY_AI_USAGE_DIR")
SAVED = {k: os.environ.get(k) for k in KEYS}
def env(**kw):
    for k in KEYS:
        os.environ.pop(k, None)
    os.environ["DAILY_AI_USAGE_DIR"] = _TMP
    for k, v in kw.items():
        os.environ[k] = v

shutil.rmtree(_TMP, ignore_errors=True)

print("1. 什么时候记")
env()
check("本机默认不记", not U.enabled() and U.record("llm", "x") is None)
env(GITHUB_ACTIONS="true")
check("Actions 里默认记", U.enabled())
env(GITHUB_ACTIONS="true", DAILY_AI_USAGE="0")
check("DAILY_AI_USAGE=0 压过 Actions", not U.enabled())
env(DAILY_AI_USAGE="1")
check("本机 DAILY_AI_USAGE=1 才记", U.enabled())
check("run_all 给测试关掉记账", 'os.environ["DAILY_AI_USAGE"] = "0"' in io.open("tests/run_all.py", encoding="utf-8").read())

print("2. 运行标识：一次运行一个文件")
env(GITHUB_ACTIONS="true", GITHUB_RUN_ID="123", GITHUB_RUN_ATTEMPT="2", GITHUB_JOB="video",
    GITHUB_WORKFLOW="一手 AI 日报 · 新闻视频", GITHUB_WORKFLOW_REF="me/daily_ai/.github/workflows/news-video.yml@refs/heads/main")
check("Actions：工作流文件名 + run + attempt + job", U.run_key() == "news-video-123-2-video", U.run_key())
env(GITHUB_ACTIONS="true", GITHUB_RUN_ID="9", GITHUB_WORKFLOW="中文 名字/有斜杠")
check("没有 WORKFLOW_REF 时用名字，只留安全字符", re.fullmatch(r"[A-Za-z0-9_.-]+", U.run_key()) is not None, U.run_key())
env(DAILY_AI_USAGE="1")
check("本机：local-主机名", U.run_key().startswith("local-"))

print("3. 三种记录")
env(GITHUB_ACTIONS="true", GITHUB_RUN_ID="77", GITHUB_JOB="publish", GITHUB_WORKFLOW="daily",
    GITHUB_WORKFLOW_REF="me/r/.github/workflows/daily-ai.yml@refs/heads/main")
resp = types.SimpleNamespace(model="m-1", usage=types.SimpleNamespace(
    input_tokens=1000, output_tokens=200, total_tokens=1200, input_tokens_details=types.SimpleNamespace(cached_tokens=600)))
r = U.llm(resp, label="select", model="m-x")
check("llm：tokens / 缓存 / 模型都记下", r and (r["input"], r["output"], r["cached"], r["total"], r["model"]) == (1000, 200, 600, 1200, "m-x"), r)
r = U.llm(types.SimpleNamespace(usage=None, model="m-2"), label="nousage")
check("llm：没 usage 也记一笔（tokens 为空）", r and r["input"] is None and r["model"] == "m-2", r)
r = U.llm({"usage": {"input_tokens": 5, "output_tokens": 6, "total_tokens": 11}}, label="dict")
check("llm：字典形式的返回也能取", r and r["total"] == 11 and r["cached"] is None, r)
r = U.tts("doubao_podcast", 2345, 512.345, label="podcast")
check("tts：字数 + 秒数（一位小数）", r and r["chars"] == 2345 and r["seconds"] == 512.3 and r["provider"] == "doubao_podcast", r)
r = U.email("resend", to=2, label="send_email")
check("email：服务商 + 收件人数 + 成功", r and (r["provider"], r["to"], r["ok"]) == ("resend", 2, True), r)
rows = U.read_day(r["ts"][:10])
check("read_day 读回 5 行，都带运行信息", len(rows) == 5 and all(x["run_id"] == "77" and x["workflow"] == "daily" for x in rows), rows)
files = os.listdir(os.path.join(_TMP, r["ts"][:10]))
check("写在 <日期>/daily-ai-77-1-publish.jsonl", files == ["daily-ai-77-1-publish.jsonl"], files)

print("4. 出错不抛")
blocker = os.path.join(_TMP, "blocker")
io.open(blocker, "w").write("x")
os.environ["DAILY_AI_USAGE_DIR"] = blocker          # 目录位置被一个文件占着 → makedirs 失败
check("写不进去返回 None，不抛异常", U.record("llm", "x") is None)
os.environ["DAILY_AI_USAGE_DIR"] = _TMP

print("5. 出口都接上了")
src = lambda p: io.open(p, encoding="utf-8").read()  # noqa: E731
for path, needle in [("scripts/generate_brief.py", "usage_log.llm("), ("scripts/build_shotlist.py", "usage_log.llm("),
                     ("scripts/desk_translate.py", "usage_log.llm("), ("scripts/tts.py", 'usage_log.tts(provider'),
                     ("scripts/tts.py", 'usage_log.tts("doubao_podcast"'), ("scripts/send_email.py", "usage_log.email("),
                     ("scripts/notify_author.py", 'usage_log.email("telegram"'), ("scripts/notify_author.py", 'usage_log.email("resend"'),
                     ("scripts/send_buttondown.py", 'usage_log.email("buttondown"'), ("scripts/stats_inbox.py", "usage_log.llm(")]:
    check(f"{path} 接了 {needle}", needle in src(path))
calls = re.findall(r"responses\.create\(", "".join(src(p) for p in __import__("glob").glob("scripts/*.py")))
check("全仓只有这 4 处直接调模型（新加的出口别忘了记账；2026-11-04 加了截图识图 stats_inbox.py）", len(calls) == 4, len(calls))
sends = re.findall(r"Emails\.send\(", "".join(src(p) for p in __import__("glob").glob("scripts/*.py")))
check("全仓只有 2 处用 Resend 发信：成品邮件 send_email.py + 发给作者的提醒 notify_author.py（新加的出口别忘了记账）", len(sends) == 2, len(sends))
check("发给作者的提醒都走 notify_author（先 Telegram、不行再邮件）", all("notify_author.send(" in src(p) for p in ("scripts/notify_review.py", "scripts/notify_failure.py", "scripts/check_video.py", "scripts/collect_metrics.py")))

# generate_brief.call_openai 真的记了：假 openai 模块
env(DAILY_AI_USAGE="1")
fake = types.ModuleType("openai")
class _Resp:
    output_text = ' {"a": 1} '
    model = "fake"
    usage = types.SimpleNamespace(input_tokens=10, output_tokens=2, total_tokens=12, input_tokens_details=None)
class _Client:
    def __init__(self, **kw): self.responses = types.SimpleNamespace(create=lambda **k: _Resp())
fake.OpenAI = _Client
sys.modules["openai"] = fake
import generate_brief as G
shutil.rmtree(_TMP, ignore_errors=True)
out = G.call_openai("hi", 10, label="unit")
day = [d for d in os.listdir(_TMP)][0]
rows = U.read_day(day)
check("call_openai 返回文本并记一笔", out == '{"a": 1}' and len(rows) == 1 and rows[0]["label"] == "unit" and rows[0]["total"] == 12, rows)

print("6. 工作流最后都补提交 data/usage/")
# CI 的测试不装依赖（没有 PyYAML），所以按文本切：每个 job 从「  <名字>:」行起，到下一个 job 或文件尾
def job_text(wf_text, job):
    lines = wf_text.split("\n")
    start = lines.index(f"  {job}:")
    end = next((i for i in range(start + 1, len(lines)) if re.match(r"  [a-z_-]+:\s*$", lines[i])), len(lines))
    return "\n".join(lines[start:end])
for wf, jobs in [("daily-ai", ["publish"]), ("review", ["review"]), ("news-video", ["video", "shorts"]), ("weekly", ["weekly"]), ("metrics", ["collect"])]:
    t = src(f".github/workflows/{wf}.yml")
    for j in jobs:
        last = job_text(t, j).split("      - name: ")[-1]
        check(f"{wf}/{j}：最后一步 always() 跑 commit_usage.sh、非阻断",
              "if: always()" in last and "continue-on-error: true" in last and "commit_usage.sh" in last, last[:200])
check("用量记录的提交不触发测试", "'data/usage/**'" in src(".github/workflows/tests.yml"))
sh = src("scripts/commit_usage.sh")
check("提交脚本只 add data/usage/、推不上去只警告", "git add data/usage/" in sh and "git add -A" not in sh and sh.rstrip().endswith("exit 0"))

for k, v in SAVED.items():
    if v is None: os.environ.pop(k, None)
    else: os.environ[k] = v
shutil.rmtree(_TMP, ignore_errors=True)
print(f"\n{ok} passed, {fail} failed")
sys.exit(1 if fail else 0)
