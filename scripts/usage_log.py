# -*- coding: utf-8 -*-
"""
用量记账：每次调模型、每次配音、每封邮件记一行，给以后的监控面板（dashboard）用
══════════════════════════════════════════════════════════════════════════
以前 token 只打印在 Actions 日志里，跑完就没了；配音字数、发信量更是没人记。现在每一笔都写进
  data/usage/<日期>/<运行标识>.jsonl
一次运行一个文件（GitHub Actions 里是 <工作流>-<run_id>-<attempt>-<job>），所以几个工作流同一天各写各的，
提交回仓库时不会互相冲突。

每行一个 JSON：
  {"ts", "kind": "llm" | "tts" | "email", "label", "script", "workflow", "run_id", ...}
  llm   ：model, input, output, cached, total（tokens）
  tts   ：provider, chars, seconds
  email ：provider（resend / buttondown）, to（收件人数；Buttondown 群发记 0，人数以它后台为准）, ok

什么时候记：
  · GitHub Actions 里默认记（GITHUB_ACTIONS=true）；
  · 本机默认不记（试跑、测试别把假数据混进去），要记就设 DAILY_AI_USAGE=1；
  · DAILY_AI_USAGE=0 一律不记（tests/run_all.py 就这么设）。
记账失败只打一行警告，绝不影响出刊。

用法（在别的脚本里）：
  import usage_log
  usage_log.llm(resp, label="select", model=MODEL)       # resp 是 OpenAI Responses 的返回
  usage_log.tts("doubao_podcast", chars=1234, seconds=280.5, label="news-video")
  usage_log.email("resend", to=1, label="notify_review")
"""

import os
import re
import sys
import json
import socket
import datetime

try:
    from zoneinfo import ZoneInfo
    _TZ = ZoneInfo(os.environ.get("DAILY_AI_TZ") or "Europe/Amsterdam")
except Exception:  # noqa: BLE001  没有时区库就用 UTC，日期偶尔差一天无妨
    _TZ = datetime.timezone.utc

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)


def enabled():
    flag = (os.environ.get("DAILY_AI_USAGE") or "").strip()
    if flag in ("0", "1"):
        return flag == "1"
    return os.environ.get("GITHUB_ACTIONS") == "true"


def usage_dir():
    base = os.environ.get("DAILY_AI_DATA_DIR") or os.path.join(ROOT, "data")
    return os.environ.get("DAILY_AI_USAGE_DIR") or os.path.join(base, "usage")


def run_key():
    """这次运行的文件名：Actions 里按工作流 + run + attempt + job，本机按主机名。只留安全字符。"""
    if os.environ.get("GITHUB_RUN_ID"):
        parts = [os.environ.get("GITHUB_WORKFLOW_REF", "").split("@")[0].rsplit("/", 1)[-1].replace(".yml", "")
                 or os.environ.get("GITHUB_WORKFLOW", "wf"),
                 os.environ["GITHUB_RUN_ID"], os.environ.get("GITHUB_RUN_ATTEMPT", "1"), os.environ.get("GITHUB_JOB", "")]
    else:
        parts = ["local", socket.gethostname().split(".")[0]]
    return re.sub(r"[^A-Za-z0-9_.-]+", "_", "-".join(p for p in parts if p)) or "run"


def record(kind, label="", **fields):
    """追加一行。返回写入的那一行（不记时返回 None）。任何异常都吞掉。"""
    if not enabled():
        return None
    try:
        now = datetime.datetime.now(_TZ)
        row = {"ts": now.isoformat(timespec="seconds"), "kind": kind, "label": label,
               "script": os.path.basename(sys.argv[0] or "") or "?",
               "workflow": os.environ.get("GITHUB_WORKFLOW", ""), "run_id": os.environ.get("GITHUB_RUN_ID", "")}
        row.update(fields)
        d = os.path.join(usage_dir(), now.date().isoformat())
        os.makedirs(d, exist_ok=True)
        with open(os.path.join(d, run_key() + ".jsonl"), "a", encoding="utf-8") as f:
            f.write(json.dumps(row, ensure_ascii=False) + "\n")
        return row
    except Exception as e:  # noqa: BLE001
        print(f"  [用量记账] 没写进去（不影响本步）：{e}", file=sys.stderr)
        return None


def _get(obj, *path):
    for p in path:
        obj = getattr(obj, p, None) if not isinstance(obj, dict) else obj.get(p)
        if obj is None:
            return None
    return obj


def llm(resp, label="", model=""):
    """从 OpenAI Responses 的返回里取 usage 记一笔。没有 usage 字段也记（tokens 为 None），至少知道调过一次。"""
    u = _get(resp, "usage")
    n = lambda *p: _get(u, *p) if u is not None else None  # noqa: E731
    return record("llm", label, model=model or _get(resp, "model") or "",
                  input=n("input_tokens"), output=n("output_tokens"),
                  cached=n("input_tokens_details", "cached_tokens"), total=n("total_tokens"))


def tts(provider, chars, seconds=None, label=""):
    return record("tts", label, provider=provider, chars=int(chars or 0),
                  seconds=round(float(seconds), 1) if seconds else None)


def email(provider, to=1, ok=True, label=""):
    return record("email", label, provider=provider, to=int(to or 0), ok=bool(ok))


def read_day(date_iso, base=None):
    """读某一天的全部记录（给面板 / 测试用）。"""
    d = os.path.join(base or usage_dir(), date_iso)
    rows = []
    if not os.path.isdir(d):
        return rows
    for name in sorted(os.listdir(d)):
        if not name.endswith(".jsonl"):
            continue
        with open(os.path.join(d, name), encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if line:
                    try:
                        rows.append(json.loads(line))
                    except ValueError:
                        pass
    return rows
