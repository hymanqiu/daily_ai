# -*- coding: utf-8 -*-
"""第五轮：文档漂移哨兵。

前四轮反复出现同一类问题——代码改了、旁边的注释/docstring 没跟着改。这套测试把
「代码里客观存在的东西」和「文档里声称的东西」机械地对起来，让下次漂移自己红出来。
"""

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
import os, sys, io, re, ast, json



import fetch_youtube as Y, generate_brief as G

ok = fail = 0
def check(n, c, e=""):
    global ok, fail
    if c: ok += 1; print(f"  ✓ {n}")
    else: fail += 1; print(f"  ✗ {n}  {e}")

SRC = io.open("scripts/fetch_youtube.py", encoding="utf-8").read()
DOC = ast.get_docstring(ast.parse(SRC)) or ""

print("哨兵 1 · argparse 的每个参数都必须出现在模块 docstring 的用法段")
flags = set(re.findall(r'ap\.add_argument\("(--[a-z-]+)"', SRC))
usage = DOC[DOC.index("用法"):] if "用法" in DOC else ""
check(f"共 {len(flags)} 个参数", len(flags) >= 5, flags)
for f in sorted(flags):
    check(f"  {f} 在用法段里", f in usage)
# 反向：用法段里不能出现已不存在的参数
for f in sorted(set(re.findall(r'(--[a-z-]+)', usage))):
    check(f"  用法段里的 {f} 确实存在", f in flags, "docstring 提了但 argparse 没有")

print("\n哨兵 2 · 输出 JSON 的每个键都必须在 docstring 的输出结构里说明")
# 用 AST 精确取「main 里赋给 out 的那个字典字面量的键」+「out["x"] = ...」的键。
# 先前用缩进正则会误伤 fetch() 里的 HTTP 头字典（Accept / Cookie），是哨兵自己的 bug。
_tree = ast.parse(SRC)
_main = next(n for n in ast.walk(_tree) if isinstance(n, ast.FunctionDef) and n.name == "main")
keys = set()
for node in ast.walk(_main):
    if (isinstance(node, ast.Assign) and len(node.targets) == 1
            and isinstance(node.targets[0], ast.Name) and node.targets[0].id == "out"
            and isinstance(node.value, ast.Dict)):
        keys |= {k.value for k in node.value.keys if isinstance(k, ast.Constant)}
    if (isinstance(node, ast.Assign) and len(node.targets) == 1
            and isinstance(node.targets[0], ast.Subscript)
            and isinstance(node.targets[0].value, ast.Name)
            and node.targets[0].value.id == "out"
            and isinstance(node.targets[0].slice, ast.Constant)):
        keys.add(node.targets[0].slice.value)
schema = DOC[DOC.index("输出结构"):DOC.index("两步走")] if "输出结构" in DOC else ""
check(f"docstring 里有输出结构块", bool(schema))
for k in sorted(keys):
    check(f"  顶层键 {k} 有说明", f'"{k}"' in schema, f"代码产出但 docstring 没写")

print("\n哨兵 3 · 每个 transcript_status 都要有人话文案，且在 fetch_transcript 的 docstring 里")
fn = next(n for n in ast.walk(ast.parse(SRC))
          if isinstance(n, ast.FunctionDef) and n.name == "fetch_transcript")
statuses = {c.value for node in ast.walk(fn) if isinstance(node, ast.Return)
            for c in ast.walk(node) if isinstance(c, ast.Constant) and isinstance(c.value, str)
            and c.value in {"ok","none","blocked","error","parse_error"}}
extra = {"skipped"} | ({"budget"} if "budget" in io.open("scripts/generate_brief.py",
                                                         encoding="utf-8").read() else set())
fndoc = ast.get_docstring(fn) or ""
check(f"fetch_transcript 产出 {len(statuses)} 种状态", statuses == {"ok","none","blocked","error","parse_error"}, statuses)
for st in sorted(statuses):
    check(f"  {st} 在 fetch_transcript 的 docstring 里", re.search(rf"^\s*{st}\s+——", fndoc, re.M) is not None)
for st in sorted((statuses | extra) - {"ok"}):
    check(f"  {st} 有下游人话文案", st in G._NO_TRANSCRIPT_HINT, f"缺 _NO_TRANSCRIPT_HINT[{st}]")

print("\n哨兵 4 · --resolve 的自我描述必须与实际行为一致")
check("help 里说了不受时间预算约束", "不受时间预算约束" in SRC)
check("代码里 --resolve 确实跳过预算", "if not args.resolve and _past_deadline():" in SRC)
check("help 里说了会取回 resolved_title", "resolved_title" in SRC[SRC.index('"--resolve"'):SRC.index('"--resolve"')+400])
check("代码里 --resolve 确实取 feed 拿标题",
      "parse_channel_feed(fetch(FEED_URL" in SRC)

print("\n哨兵 5 · resolve 模式的输出字段不得误导")
import subprocess
out = json.loads(subprocess.run([sys.executable, "scripts/fetch_youtube.py", "--resolve"],
                                capture_output=True, text=True, timeout=300).stdout)
check("mode 标为 resolve", out.get("mode") == "resolve", out.get("mode"))
check("transcripts 为 False（resolve 不取字幕）", out.get("transcripts") is False, out.get("transcripts"))
check("deadlineSeconds 为 null（不受约束）", out.get("deadlineSeconds") is None, out.get("deadlineSeconds"))
check("hitDeadline 为 False", out.get("hitDeadline") is False, out.get("hitDeadline"))
out2 = json.loads(subprocess.run([sys.executable, "scripts/fetch_youtube.py", "--no-transcript"],
                                 capture_output=True, text=True, timeout=300).stdout)
check("普通模式 mode 为 fetch", out2.get("mode") == "fetch")
check("普通模式 deadlineSeconds 是数字", isinstance(out2.get("deadlineSeconds"), (int, float)))

print(f"\n{ok} passed, {fail} failed")
sys.exit(1 if fail else 0)
