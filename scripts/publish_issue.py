#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
AI内参日报 · 发布某一期（把 status 从草稿改成已发布）
══════════════════════════════════════════════════════════════════════════
每天自动生成的一期先是草稿（见 issue_status.py）：网页可预览，但不进归档 / RSS、不发邮件。
作者看过改过之后，在「审核与发布」表单（.github/workflows/review.yml）里选「发布这期」，
工作流就调用本脚本把 digest 的 status 改成 published 并记 published_at，随后重建网站、提交、部署、发邮件。

只改 status / published_at 两个键，其余字段与文件格式原样（复用 set_take 的定位、写回逻辑）。
已经发布过的再发一次 = 无改动（幂等），工作流据 published_now 决定要不要再发邮件（不会重发）。

用法：
  python scripts/publish_issue.py                      # 环境变量：PUBLISH（表单选项）/ PUBLISH_DATE（留空 = 最新一期）
  python scripts/publish_issue.py --publish            # 发布最新一期
  python scripts/publish_issue.py --publish --date 2026-10-02
  python scripts/publish_issue.py --data-dir /path     # 换 digest 目录（测试用）
"""

import os
import re
import sys
import json
import argparse
import datetime

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE)
from issue_status import STATUS_PUBLISHED, status_of  # noqa: E402
from set_take import TakeError, resolve_digest, write_digest, DIGEST_RE, _append  # noqa: E402

# 表单（review.yml 的 choice 选项）显示的中文 → 操作。tests 会核对两边一致。
PUBLISH_LABELS = {
    "保持现状": "keep",
    "发布这期（进归档、发邮件、出 X thread）": "publish",
}


def parse_publish(s):
    s = (s or "").strip()
    if not s or s in ("keep", "no", "false"):
        return "keep"
    if s in ("publish", "yes", "true"):
        return "publish"
    if s in PUBLISH_LABELS:
        return PUBLISH_LABELS[s]
    raise TakeError("publish 只能是 keep / publish（或表单里的中文选项）")


def needs_publish(digest):
    """已发布（含旧期次缺 status 的）→ False；草稿 → True。"""
    return "status" in digest and status_of(digest) != STATUS_PUBLISHED


def main():
    ap = argparse.ArgumentParser(description="发布某一期：status 草稿 → 已发布（其余字段不动）")
    ap.add_argument("--date", default=os.environ.get("PUBLISH_DATE", ""), help="YYYY-MM-DD；留空 = 最新一期")
    ap.add_argument("--publish", action="store_true", help="发布（等价于 PUBLISH=publish）")
    ap.add_argument("--data-dir", default=os.path.join(ROOT, "data"), help="digest 所在目录")
    ap.add_argument("--file", default="", help="直接指定 JSON 文件（周刊 data/weekly/<周>.json 用）；指定后忽略 --date")
    args = ap.parse_args()

    try:
        action = "publish" if args.publish else parse_publish(os.environ.get("PUBLISH", ""))
        path = args.file or resolve_digest(args.data_dir, args.date)
        if args.file and not os.path.isfile(path):
            raise TakeError(f"找不到文件 {path}。")
        with open(path, encoding="utf-8") as f:
            raw = f.read()
        try:
            digest = json.loads(raw)
        except ValueError:
            raise TakeError(f"{os.path.basename(path)} 不是合法 JSON，先修好它再发布。") from None
        date = digest.get("date") or "" if args.file else DIGEST_RE.match(os.path.basename(path)).group(1)
        if args.file and not re.fullmatch(r"\d{4}-\d{2}-\d{2}", date):
            raise TakeError("文件里的 date 不是 YYYY-MM-DD。")
    except TakeError as e:
        print(f"错误：{e}", file=sys.stderr)
        if os.environ.get("GITHUB_ACTIONS"):
            print(f"::error title=发布::{e}")
        return 1

    before = status_of(digest)
    published_now = False
    if action == "publish" and needs_publish(digest):
        digest["status"] = STATUS_PUBLISHED
        digest["published_at"] = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        write_digest(path, digest, trailing_newline=raw.endswith("\n"))
        published_now = True
    after = status_of(digest)

    label = {"draft": "📝 草稿（不在归档，未发邮件）", "published": "✅ 已发布"}
    if action == "keep":
        print(f"  {date} · 保持现状 · {label[after]}")
    elif published_now:
        print(f"  {date} · 已发布：进归档 / RSS，工作流随后发邮件")
    else:
        print(f"  {date} · 之前已发布，这次不重复发布（也不会重发邮件）")
    _append("GITHUB_OUTPUT", f"digest={os.path.relpath(path)}\ndate={date}\nstatus={after}\n"
                             f"published_now={'true' if published_now else 'false'}\n")
    _append("GITHUB_STEP_SUMMARY", f"## 本期状态 · {date}\n\n{label[after]}"
                                   + ("（本次发布）" if published_now else "") + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
