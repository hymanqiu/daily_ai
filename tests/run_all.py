#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""跑完 tests/ 下的全部测试，汇总通过/失败数。

这些测试覆盖「源 3（YouTube 频道订阅）」这条链路，全部离线、不联网、不需要任何密钥，
也不会碰仓库里被 git 跟踪的 data/youtube_channel_ids.json（缓存统一指向临时目录）。

用法：
  python tests/run_all.py          # 跑全部
  python tests/run_all.py -q       # 只出汇总
"""
import os
import re
import sys
import glob
import subprocess

HERE = os.path.dirname(os.path.abspath(__file__))
# 测试里的假模型 / 假配音别记进 data/usage/（CI 里 GITHUB_ACTIONS=true 默认会记）
os.environ["DAILY_AI_USAGE"] = "0"
# 读原文的浏览器渲染兜底会真联网、真开浏览器；测试一律关掉（要测它的用例自己打开并换掉渲染函数）
os.environ["FETCH_RENDER"] = "0"


def main():
    quiet = "-q" in sys.argv
    files = sorted(glob.glob(os.path.join(HERE, "test_*.py")))
    if not files:
        print("tests/ 下没有 test_*.py", file=sys.stderr)
        return 1

    total_p = total_f = 0
    failed_files = []
    for f in files:
        r = subprocess.run([sys.executable, f], capture_output=True, text=True)
        # 取**最后**一个汇总行：某些测试文件会把别的输出也打出来，
        # re.search 取第一个会抓错（这里踩过一次：抓到了嵌套子测试的汇总）。
        ms = re.findall(r"(\d+) passed, (\d+) failed", r.stdout)
        p, fl = (int(ms[-1][0]), int(ms[-1][1])) if ms else (0, 1)
        total_p += p
        total_f += fl
        name = os.path.basename(f)
        print(f"  {name:<34} {p:>3} passed, {fl} failed" + ("" if ms else "   ← 没跑完，见下方输出"))
        if fl or not ms:
            failed_files.append(name)
            if not quiet:
                # 只打印失败行与结尾，避免刷屏
                for line in r.stdout.splitlines():
                    if line.strip().startswith("✗"):
                        print(f"      {line.strip()}")
                if r.stderr.strip():
                    print(f"      stderr: {r.stderr.strip()[:500]}")

    print("  " + "─" * 46)
    print(f"  合计 {total_p} passed, {total_f} failed"
          + (f"  （失败文件：{', '.join(failed_files)}）" if failed_files else "  ✓"))
    return 1 if total_f else 0


if __name__ == "__main__":
    sys.exit(main())
