#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""补某一天（daily-ai.yml 的 replay_run）：把工作流里的脚本抽出来真跑一遍，gh 用假的，不联网。"""
import json
import os
import re
import subprocess
import sys
import tempfile
import textwrap

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
WF = open(os.path.join(ROOT, ".github", "workflows", "daily-ai.yml"), encoding="utf-8").read()
passed = failed = 0


def check(name, ok):
    global passed, failed
    passed, failed = passed + bool(ok), failed + (not ok)
    print(f"  {'✓' if ok else '✗'} {name}")


def step(name):
    m = re.search(r"      - name: " + re.escape(name) + r".*?(?=\n      - |\n      # |\Z)", WF, re.S)
    return m.group(0)


def script(block):
    return textwrap.dedent(block.split("        run: |\n", 1)[1])


def run(code, cwd, **env):
    out = os.path.join(cwd, "out.txt")
    open(out, "w").close()
    e = dict(os.environ, GITHUB_OUTPUT=out, RUNNER_TEMP=cwd, GITHUB_REPOSITORY="o/r", **env)
    e["PATH"] = os.path.join(cwd, "bin") + os.pathsep + e["PATH"]
    r = subprocess.run(["bash", "-e", "-c", code], cwd=cwd, env=e, capture_output=True, encoding="utf-8", errors="replace")
    with open(out, encoding="utf-8") as f:
        return r.returncode, dict(x.split("=", 1) for x in f.read().splitlines())


fetch, guard = step("取回旧素材"), step("今天这期已存在？")
with tempfile.TemporaryDirectory() as d:
    os.makedirs(os.path.join(d, "bin"))
    os.makedirs(os.path.join(d, "data"))
    gh = os.path.join(d, "bin", "gh")

    def fake_gh(date):
        body = json.dumps({"date": date})
        with open(gh, "w", encoding="utf-8") as f:
            f.write(f"#!/bin/sh\nmkdir -p \"$RUNNER_TEMP/replay/material-1\"\n"
                    f"echo '{body}' > \"$RUNNER_TEMP/replay/material-1/material_x.json\"\n")
        os.chmod(gh, 0o755)

    fake_gh("2026-12-28")
    rc, out = run(script(fetch), d, REPLAY_RUN="123")
    check("取回素材：日期以素材为准", rc == 0 and out.get("date") == "2026-12-28" and os.path.isfile(out.get("file", "")))
    check("运行编号不是数字就拒绝", run(script(fetch), d, REPLAY_RUN="1;id")[0] != 0)
    fake_gh("../../x")
    check("素材里的日期不合法就拒绝", run(script(fetch), d, REPLAY_RUN="123")[0] != 0)

    g = dict(FORCE="false", EVENT="workflow_dispatch")
    check("那天没出过 → 生成", run(script(guard), d, REPLAY_DATE="2026-12-28", **g)[1].get("skip") == "false")
    open(os.path.join(d, "data", "digest_2026-12-28.json"), "w").close()
    check("那天已出过 → 跳过", run(script(guard), d, REPLAY_DATE="2026-12-28", **g)[1].get("skip") == "true")
    check("没填 replay → 照旧查今天", run(script(guard), d, REPLAY_DATE="", **g)[1].get("skip") == "false")

check("素材文件传给生成脚本", "DAILY_AI_REPLAY: ${{ steps.replay.outputs.file }}" in step("生成日报"))
check("表单输入不进 run 文本", "inputs." not in script(fetch))
print(f"\n{passed} passed, {failed} failed")
sys.exit(1 if failed else 0)
