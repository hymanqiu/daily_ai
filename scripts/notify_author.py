# -*- coding: utf-8 -*-
"""
发给作者的提醒：优先 Telegram，发不出去再走邮件（Resend）
══════════════════════════════════════════════════════════════════════════
失败告警、审核提醒、请核对数字 / 核对改动、视频质检、监控告警都走这里（2026-10-26 起）。
发给订阅者的日报（Buttondown）和发布时作者自己那份成品邮件（send_email.py）不走这里。

  · 配了 TELEGRAM_BOT_TOKEN + TELEGRAM_CHAT_ID → 把邮件的 HTML 转成 Telegram 能显示的短文本（标题加粗、链接保留）发过去；
  · 没配、或 Telegram 接口出错 → 照旧发邮件（RESEND_API_KEY / FROM_EMAIL，收件人由调用方给）。
尽力而为：两边都发不出去只打一行警告，不抛异常。

  import notify_author
  notify_author.send(subject, html_body, to=[...], label="notify_failure")   # → "telegram" / "email" / None
  notify_author.telegram(text)                                               # 直接发一段 Telegram HTML（日报汇总用）
"""

import os
import re
import sys
import json
import html
import urllib.request
import urllib.error

import usage_log  # 用量记账（token / 配音 / 邮件），见 usage_log.py

TG_LIMIT = 4000          # Telegram 单条上限 4096 字符，留点余量


def telegram_configured():
    return bool((os.environ.get("TELEGRAM_BOT_TOKEN") or "").strip() and (os.environ.get("TELEGRAM_CHAT_ID") or "").strip())


def _post(method, payload, timeout=20):
    token = os.environ["TELEGRAM_BOT_TOKEN"].strip()
    req = urllib.request.Request(f"https://api.telegram.org/bot{token}/{method}", data=json.dumps(payload).encode("utf-8"),
                                 headers={"Content-Type": "application/json"}, method="POST")
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read().decode("utf-8"))


def _tg_reason(e):
    """HTTPError 里 Telegram 给的 description（HTTPError 本身只有「Bad Request」）。"""
    try:
        return (json.loads(e.read().decode("utf-8")) or {}).get("description") or str(e)
    except Exception:  # noqa: BLE001
        return str(e)


def split_message(text, limit=TG_LIMIT):
    """按行切成不超过 limit 的几段（Telegram 单条有上限）；单行超长就硬切。"""
    parts, cur = [], []
    for line in text.split("\n"):
        while len(line) > limit:
            if cur:
                parts.append("\n".join(cur)); cur = []
            parts.append(line[:limit]); line = line[limit:]
        if cur and len("\n".join(cur + [line])) > limit:
            parts.append("\n".join(cur)); cur = []
        cur.append(line)
    if cur:
        parts.append("\n".join(cur))
    return [p for p in parts if p.strip()] or [""]


def telegram(text, label="telegram"):
    """发一段 Telegram HTML（只支持 <b> <i> <a href> <code> <pre>）。成功返回 True。"""
    if not telegram_configured():
        return False
    try:
        for part in split_message(text):
            chat = os.environ["TELEGRAM_CHAT_ID"].strip()
            try:
                r = _post("sendMessage", {"chat_id": chat, "text": part, "parse_mode": "HTML", "disable_web_page_preview": True})
            except urllib.error.HTTPError as e:
                if e.code != 400:
                    raise
                # 400 多半是 HTML 解析不了（哪段文字里有没转义的 < & ，11-09 的汇总就这样整条没发出去）：
                # 去掉标签、按纯文本再发一次，宁可没加粗 / 没链接，也别让整条提醒丢掉
                print(f"Telegram 拒收 HTML（{_tg_reason(e)}），改发纯文本", file=sys.stderr)
                r = _post("sendMessage", {"chat_id": chat, "text": html.unescape(re.sub(r"<[^>]+>", "", part)),
                                          "disable_web_page_preview": True})
            if not r.get("ok"):
                raise RuntimeError(r.get("description") or "Telegram 没接受")
        usage_log.email("telegram", to=1, label=label)
        return True
    except (urllib.error.URLError, OSError, ValueError, RuntimeError, KeyError) as e:
        # 不回显 token：urllib 的错误里不带 URL，这里也只打原因
        print(f"Telegram 没发出去（改发邮件）：{str(e)[:200]}", file=sys.stderr)
        usage_log.email("telegram", to=1, ok=False, label=label)
        return False


_BLOCK = re.compile(r"<\s*(br|/p|/div|/tr|/li|/h\d|/table)\b[^>]*>", re.I)


def html_to_telegram(subject, body):
    """邮件 HTML → Telegram HTML：标题加粗；链接保留成 <a>；段落、列表、表格行变成换行；其余标签去掉、文字转义。"""
    body = re.sub(r"(?is)<(style|script|head)\b.*?</\1>", "", body or "")
    links = []

    def keep_link(m):
        href, txt = m.group(1), re.sub(r"<[^>]+>", "", m.group(2))
        links.append((html.unescape(href), " ".join(html.unescape(txt).split()) or "链接"))
        return f"\x00{len(links) - 1}\x00"
    body = re.sub(r'(?is)<a\b[^>]*href="([^"]+)"[^>]*>(.*?)</a>', keep_link, body)
    body = re.sub(r"(?i)<li\b[^>]*>", "\n• ", body)
    body = _BLOCK.sub("\n", body)
    text = html.unescape(re.sub(r"<[^>]+>", "", body))
    lines = [" ".join(l.split()) for l in text.split("\n")]
    text = "\n".join(l for l in lines if l)
    out = html.escape(text, quote=False)
    out = re.sub(r"\x00(\d+)\x00", lambda m: f'<a href="{html.escape(links[int(m.group(1))][0])}">{html.escape(links[int(m.group(1))][1])}</a>', out)
    return f"<b>{html.escape(subject, quote=False)}</b>\n\n{out}".strip()


def send(subject, body_html, to=None, label="notify"):
    """先 Telegram，不行再邮件。返回走了哪条路："telegram" / "email" / None。"""
    if telegram(html_to_telegram(subject, body_html), label=label):
        return "telegram"
    api_key, from_email = os.environ.get("RESEND_API_KEY"), os.environ.get("FROM_EMAIL")
    to = [t for t in (to or []) if t]
    if not (api_key and from_email and to):
        print(f"提醒没发出去：Telegram 没配好，邮件也缺 RESEND_API_KEY / FROM_EMAIL / 收件人（{subject}）", file=sys.stderr)
        return None
    try:
        import resend
        resend.api_key = api_key
        resend.Emails.send({"from": from_email, "to": to, "subject": subject, "html": body_html})
        usage_log.email("resend", to=len(to), label=label)
        return "email"
    except Exception as e:  # noqa: BLE001  尽力而为
        print(f"提醒邮件也没发出去：{str(e)[:200]}", file=sys.stderr)
        return None


def author_address():
    """作者邮箱：AUTHOR_EMAIL，没设用 TO_EMAIL 第一个（邮件兜底用）。"""
    return (os.environ.get("AUTHOR_EMAIL") or "").strip() or (os.environ.get("TO_EMAIL") or "").split(",")[0].strip()
