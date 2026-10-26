#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
把一期日报发给订阅者（Buttondown）
══════════════════════════════════════════════════════════════════════════
读者在站内订阅页留的邮箱存在 Buttondown 里（确认订阅、退订、合规都由它处理）。
作者在「审核与发布」表单里发布一期之后，工作流调用本脚本，把这一期通过 Buttondown 的接口交给它群发。
send_email.py（Resend → TO_EMAIL）仍保留，作为发给作者自己的那一份。

正文复用 send_email.render_email 的内容，只取 <body> 里面的部分：Buttondown 会套上它自己的信纸，
并在末尾加退订链接（这是合规要求，不能自己省掉）。

四种模式（--mode / BUTTONDOWN_MODE）：
  check   只检查：密钥是否有效、接口是否可用、现在有多少订阅者。不创建任何邮件。
  list    只读：按状态（已订阅 / 待确认 / 已退订 …）统计订阅者，并列出最近的订阅者（邮箱打码）。用来查「订了却没收到确认邮件」。
  draft   在 Buttondown 里建一封**草稿**，不发出。你可以去它的后台看排版，满意了手动点发送。（默认）
  send    建好并立即群发给全部订阅者。

草稿期次（status=draft）一律不发，与 send_email 同一道闸门。

用法：
  python scripts/send_buttondown.py --mode check
  python scripts/send_buttondown.py --mode list
  python scripts/send_buttondown.py data/digest_<date>.json                 # 建草稿
  python scripts/send_buttondown.py data/digest_<date>.json --mode send     # 群发
  环境变量：BUTTONDOWN_API_KEY（必填）/ SITE_BASE_URL（正文里的全文链接）/ BUTTONDOWN_MODE（可代替 --mode）
"""

import os
import re
import sys
import json
import argparse
import urllib.request
import urllib.error
import usage_log  # 用量记账（token / 配音 / 邮件），见 usage_log.py

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from issue_status import is_draft  # noqa: E402
import brand as B  # noqa: E402

API = "https://api.buttondown.com/v1"
MODES = ("check", "list", "draft", "send")
LIST_LIMIT = 200      # list 模式最多翻这么多位订阅者，再多就只报总数
STATUS = {"draft": "draft", "send": "about_to_send"}


def call(method, path, key, payload=None, timeout=30, live=False):
    """调 Buttondown 接口 → (HTTP 状态码, 解析后的 JSON 或原始文本)。网络错误抛 OSError。
    live=True：带上 X-Buttondown-Live-Dangerously 头。Buttondown 要求用接口直接群发（status=about_to_send）时
    带这个头表示「我知道这会真的发出去」，不带就回 400；建草稿不需要，所以只在 send 模式带。"""
    data = json.dumps(payload).encode("utf-8") if payload is not None else None
    headers = {"Authorization": f"Token {key}", "Content-Type": "application/json", "Accept": "application/json",
               "User-Agent": "neuronx-daily/1.0"}
    if live:
        headers["X-Buttondown-Live-Dangerously"] = "true"
    req = urllib.request.Request(API + path, data=data, method=method, headers=headers)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            code, body = r.status, r.read().decode("utf-8", errors="replace")
    except urllib.error.HTTPError as e:
        code, body = e.code, e.read().decode("utf-8", errors="replace")
    try:
        return code, json.loads(body) if body else {}
    except ValueError:
        return code, body[:500]


def explain(code, body):
    """把接口的失败翻译成作者看得懂的话（不回显密钥，也不整段回显响应）。"""
    detail = ""
    if isinstance(body, dict):
        detail = str(body.get("detail") or body.get("code") or body.get("error") or "")[:200]
    elif isinstance(body, str):
        detail = " ".join(body.split())[:200]
    hint = {401: "密钥无效：检查 BUTTONDOWN_API_KEY 是否粘贴完整。", 403: "没有权限：可能是当前套餐不开放接口，或密钥权限不足。",
            402: "需要付费套餐才能用这个接口。", 404: "接口地址不存在（Buttondown 可能改了路径）。", 429: "请求太频繁，稍后再试。"}.get(code, "")
    return f"HTTP {code}。{hint}{(' 接口说：' + detail) if detail else ''}"


def email_body(digest, site_base):
    """邮件正文：取 send_email 渲染结果里 <body> 内的部分，交给 Buttondown 套信纸并加退订链接。"""
    import types
    sys.modules.setdefault("resend", types.ModuleType("resend"))     # send_email 顶层 import resend；这里只用它的渲染函数
    import send_email
    html = send_email.render_email(digest, site_base or "", for_author=False)   # 读者版：不带公众号版按钮
    m = re.search(r"(?is)<body[^>]*>(.*)</body>", html)
    return "<!-- buttondown-editor-mode: plaintext -->\n" + (m.group(1) if m else html).strip()


def email_subject(digest):
    import types
    sys.modules.setdefault("resend", types.ModuleType("resend"))
    import send_email
    return send_email.subject_for(digest)


def check(key):
    code, body = call("GET", "/subscribers?page_size=1", key)
    if code != 200:
        print(f"订阅者接口不可用：{explain(code, body)}", file=sys.stderr)
        return 1
    n = body.get("count") if isinstance(body, dict) else None
    print(f"✓ 密钥有效，订阅者接口可用。当前订阅者：{n if n is not None else '（接口没给数量）'}")
    code, body = call("GET", "/emails?page_size=1", key)
    if code != 200:
        print(f"邮件接口不可用：{explain(code, body)}", file=sys.stderr)
        return 1
    print(f"✓ 邮件接口可用。已有邮件：{body.get('count') if isinstance(body, dict) else '?'} 封")
    return 0


def mask_email(addr):
    """邮箱打码：名字只留首尾字符。日志在仓库的 Actions 里，不要把读者邮箱整个摊开。"""
    name, _, dom = str(addr or "").partition("@")
    if not dom:
        return "（无邮箱）"
    return (name[:1] + "***" + name[-1:] if len(name) > 2 else name[:1] + "***") + "@" + dom


def list_subscribers(key):
    """只读：各状态的订阅者数量 + 最近的订阅者（打码）。订阅者接口默认按创建时间倒序。"""
    rows, path, total = [], "/subscribers?page_size=100", None
    while path and len(rows) < LIST_LIMIT:
        code, body = call("GET", path, key)
        if code != 200 or not isinstance(body, dict):
            print(f"订阅者接口不可用：{explain(code, body)}", file=sys.stderr)
            return 1
        total = body.get("count", total)
        rows += [r for r in body.get("results") or [] if isinstance(r, dict)]
        nxt = body.get("next")
        path = nxt[len(API):] if isinstance(nxt, str) and nxt.startswith(API) else None
    by = {}
    for r in rows:
        t = str(r.get("type") or r.get("subscriber_type") or "?")
        by[t] = by.get(t, 0) + 1
    print(f"订阅者总数（接口给的）：{total if total is not None else '?'}；本次读到 {len(rows)} 位")
    for t, n in sorted(by.items(), key=lambda kv: -kv[1]):
        print(f"  {t}: {n}")
    print("最近的订阅者（新→旧）：")
    for r in rows[:20]:
        when = str(r.get("creation_date") or r.get("created") or "")[:19]
        print(f"  {mask_email(r.get('email_address') or r.get('email'))}  {r.get('type') or r.get('subscriber_type') or '?'}  {when}")
    if len(rows) < (total or 0):
        print(f"（只读了前 {len(rows)} 位，还有更多没列出）")
    return 0


def main():
    ap = argparse.ArgumentParser(description="把一期日报发给 Buttondown 的订阅者")
    ap.add_argument("digest_path", nargs="?", help="data/digest_<date>.json（check 模式不需要）")
    ap.add_argument("--mode", default=(os.environ.get("BUTTONDOWN_MODE") or "").strip().lower() or "draft",
                    help="check / list / draft（默认）/ send")
    args = ap.parse_args()
    if args.mode not in MODES:
        print(f"mode 只能是 {' / '.join(MODES)}", file=sys.stderr)
        return 1
    key = (os.environ.get("BUTTONDOWN_API_KEY") or "").strip()
    if not key:
        print("没有 BUTTONDOWN_API_KEY，跳过发给订阅者这一步。", file=sys.stderr)
        return 0 if args.mode not in ("check", "list") else 1
    try:
        if args.mode == "check":
            return check(key)
        if args.mode == "list":
            return list_subscribers(key)
        if not args.digest_path:
            print("用法：python scripts/send_buttondown.py data/digest_<date>.json [--mode draft|send]", file=sys.stderr)
            return 1
        with open(args.digest_path, encoding="utf-8") as f:
            digest = json.load(f)
        if is_draft(digest):
            print(f"这一期（{digest.get('date')}）还是草稿，没有发布，不发给订阅者。", file=sys.stderr)
            return 1
        subject = email_subject(digest)
        code, body = call("POST", "/emails", key, {"subject": subject, "body": email_body(digest, (os.environ.get("SITE_BASE_URL") or "").strip()),
                                                   "status": STATUS[args.mode]}, live=(args.mode == "send"))
    except OSError as e:
        print(f"连不上 Buttondown：{e}", file=sys.stderr)
        return 1
    if code not in (200, 201):
        print(f"Buttondown 没有接受这封邮件：{explain(code, body)}", file=sys.stderr)
        usage_log.email("buttondown", to=0, ok=False, label=f"buttondown_{args.mode}")
        return 1
    usage_log.email("buttondown", to=0, label=f"buttondown_{args.mode}")    # 收件人数以 Buttondown 后台为准
    eid = body.get("id", "?") if isinstance(body, dict) else "?"
    if args.mode == "send":
        print(f"✓ 已交给 Buttondown 群发：{subject}（id={eid}）")
    else:
        print(f"✓ 已在 Buttondown 建草稿（未发出）：{subject}（id={eid}）。去 Buttondown 后台 Emails 里查看，满意后点发送。")
    return 0


if __name__ == "__main__":
    sys.exit(main())
