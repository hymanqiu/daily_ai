#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
AI内参日报 · 审核提醒（每天生成完草稿后发给作者）
══════════════════════════════════════════════════════════════════════════
草稿闸门下，每天出刊那次运行**不再给读者发邮件**，而是给作者发这一封：今天这期的标题、速读、
AI 起草的「我的判断」，以及三个链接——预览页、审核与发布表单、直接改 JSON。
作者看完在表单里选「发布这期」，读者邮件才发出。

收件人：AUTHOR_EMAIL；没设就用 TO_EMAIL 的第一个地址（有真实订阅者后务必单设 AUTHOR_EMAIL，
别把审核提醒发给读者）。本脚本尽力而为：发不出去也以 0 退出，不拖垮出刊。

用法：
  python scripts/notify_review.py data/digest_<date>.json
  环境变量：RESEND_API_KEY / FROM_EMAIL / AUTHOR_EMAIL（或 TO_EMAIL）/ SITE_BASE_URL（可选，用于预览链接）
            GITHUB_SERVER_URL / GITHUB_REPOSITORY（Actions 自带，用于表单与编辑链接）
"""

import os
import re
import sys
import json
import html
import usage_log  # 用量记账（token / 配音 / 邮件），见 usage_log.py

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from digest_take import draft_take, is_approved  # noqa: E402
from issue_status import is_draft  # noqa: E402
import brand as B  # noqa: E402

REVIEW_WORKFLOW = "review.yml"


def plain(s):
    return " ".join(re.sub(r"<[^>]+>", "", str(s or "")).split())


def esc(s):
    return html.escape(str(s or ""), quote=True)


def links(digest, site_base):
    """(预览页, 表单, 编辑 JSON)；拿不到的给空串。"""
    slug = digest["date"] + (f"_{digest['edition']}" if digest.get("edition") else "")
    preview = f"{site_base.rstrip('/')}/digests/digest_{slug}.html" if site_base else ""
    server, repo = os.environ.get("GITHUB_SERVER_URL", "https://github.com"), os.environ.get("GITHUB_REPOSITORY", "")
    weekly = digest.get("edition") == "weekly"
    form = f"{server}/{repo}/actions/workflows/{'weekly.yml' if weekly else REVIEW_WORKFLOW}" if repo else ""
    edit_file = f"data/weekly/{digest['week']}.json" if weekly and digest.get("week") else f"data/digest_{digest['date']}.json"
    edit = f"{server}/{repo}/edit/main/{edit_file}" if repo else ""
    return preview, form, edit


def render(digest, site_base):
    preview, form, edit = links(digest, site_base)
    y, m, d = digest["date"].split("-")
    headline = plain(digest.get("headline"))
    tldr = plain(digest.get("tldr"))
    zh, en = draft_take(digest, "zh"), draft_take(digest, "en")
    take_state = "✅ 已审核" if is_approved(digest) else "📝 草稿，需审核"
    n_items = sum(len(t.get("items", [])) for t in digest.get("themes", []))
    status_line = "草稿 · 未进归档 · 未发邮件" if is_draft(digest) else "已发布"

    def btn(href, text, bg):
        return (f'<td style="border-radius:8px;background:{bg};padding:0 6px 0 0;">'
                f'<a href="{esc(href)}" style="display:inline-block;padding:11px 18px;font-family:Arial,Helvetica,sans-serif;'
                f'font-size:14px;font-weight:bold;color:#ffffff;text-decoration:none;border-radius:8px;">{esc(text)}</a></td>') if href else ""

    take_html = ""
    if zh or en:
        take_html = (f'<div style="border-left:5px solid #b8862f;background:#faf6ee;padding:12px 16px;margin:18px 0;border-radius:0 8px 8px 0;">'
                     f'<div style="font-family:Arial,Helvetica,sans-serif;font-size:11px;letter-spacing:2px;text-transform:uppercase;color:#b8862f;font-weight:bold;">我的判断 · {esc(take_state)}</div>'
                     f'<p style="margin:8px 0 0;font-size:15px;line-height:1.8;color:#2b2722;">{esc(zh) or "（空）"}</p>'
                     f'<p style="margin:8px 0 0;font-family:Arial,Helvetica,sans-serif;font-size:13.5px;line-height:1.7;color:#4a463f;">{esc(en) or "（no English）"}</p></div>')
    pipe = digest.get("pipeline") if isinstance(digest.get("pipeline"), dict) else {}
    quality_html = ""
    if pipe:
        checks = "".join(f'<li>{esc(c.get("title"))}：{esc("、".join(c.get("numbers") or []))}</li>'
                         for c in (pipe.get("check_numbers") or []) if isinstance(c, dict))
        quality_html = (f'<div style="font-family:Arial,Helvetica,sans-serif;font-size:13px;line-height:1.7;color:#4a463f;'
                        f'background:#f3efe6;border-radius:8px;padding:10px 14px;margin:14px 0 0;">'
                        f'流水线 {esc(pipe.get("version", ""))}：{esc(pipe.get("items", ""))} 条，'
                        f'其中 {esc(pipe.get("with_primary_text", 0))} 条的事实主要来自抓到的原文，'
                        f'{esc(pipe.get("primary_links", 0))} 条链到一手来源。'
                        + (f'<br><b>请核对这些数字</b>（在原文和素材里都没按字面找到，可能是单位换算，也可能写错了）：<ul style="margin:6px 0 0 18px;padding:0;">{checks}</ul>' if checks else "")
                        + fact_check_html(digest)
                        + "</div>")
    subject = (f"[待审核] {B.WEEKLY_ZH} · {digest.get('week_label') or digest['date']} · {headline}" if digest.get("edition") == "weekly"
               else f"[待审核] {B.PRODUCT_ZH} · {int(m)}月{int(d)}日 · {headline}")
    # 自动发布模式下只有出问题才发这封（比如 v2 回落 v1）：主题换成原因，作者一眼知道为什么这期没自动发
    reason = (os.environ.get("REVIEW_REASON") or "").strip()
    if reason:
        subject = subject.replace("[待审核]", f"[没自动发布：{reason}]", 1)
    # 本地编辑台只管日报；周刊的提醒里不提它
    desk_tip = "" if digest.get("edition") == "weekly" else (
        "<br>在电脑上改正文：运行 <code>python scripts/admin.py --open</code> 打开本地编辑台，改完可以直接在那里发布（不用再填表）。")
    body = f"""<!DOCTYPE html>
<html lang="zh"><head><meta charset="UTF-8"><meta name="viewport" content="width=device-width,initial-scale=1.0"></head>
<body style="margin:0;background:#f7f4ee;padding:24px 12px;font-family:Georgia,'Times New Roman',serif;color:#14110f;">
  <table role="presentation" width="100%" cellpadding="0" cellspacing="0" style="max-width:600px;margin:0 auto;background:#ffffff;border:1px solid #d8d0c2;border-left:5px solid #b8862f;border-radius:12px;">
    <tr><td style="padding:26px 30px;">
      <div style="font-family:Arial,Helvetica,sans-serif;font-size:11px;letter-spacing:2px;text-transform:uppercase;color:#b8862f;font-weight:bold;">{esc(B.PRODUCT_ZH)} &middot; 待你审核 &middot; {esc(status_line)}</div>
      <h1 style="font-size:21px;line-height:1.4;margin:10px 0 8px;color:#14110f;">{esc(headline)}</h1>
      <p style="font-family:Arial,Helvetica,sans-serif;font-size:13px;color:#6f675c;margin:0 0 16px;">{esc(digest["date"])} · {n_items} 条 · {len(digest.get("themes", []))} 个专题</p>
      <p style="font-size:15px;line-height:1.8;color:#2b2722;margin:0 0 6px;">{esc(tldr)}</p>
      {take_html}
      {quality_html}
      <table role="presentation" cellpadding="0" cellspacing="0" style="margin:18px 0 0;"><tr>
        {btn(preview, "预览全文 →", "#1c2b3a")}{btn(form, "审核与发布（表单）", "#3b5bdb")}{btn(edit, "改 JSON", "#6f675c")}
      </tr></table>
      <p style="font-family:Arial,Helvetica,sans-serif;font-size:12px;line-height:1.7;color:#6f675c;margin:22px 0 0;border-top:1px solid #efe9df;padding-top:14px;">
        这期现在只是草稿：网页可预览，但不在归档和 RSS 里，读者邮件也没有发。看过改过之后，在表单里把「发布」选成「发布这期」，它才进归档并发邮件；
        「我的判断」同一张表里审。不发布就一直是草稿。{desk_tip}
      </p>
    </td></tr>
  </table>
</body></html>"""
    return subject, body


NUMBER_ALERT_MIN = int(os.environ.get("NUMBER_ALERT_MIN") or 3)   # 自动发布时：这么多条都有对不上的数字才发邮件

ACTION_ZH = {"rewritten": "重写", "trimmed": "删句", "rewritten+trimmed": "重写后删句", "dropped": "拿掉",
             "flagged": "有问题（只记录）", "error": "核对出错，原样保留", "reassembled": "重新汇编", "reassembled+trimmed": "重新汇编后删句"}
VERDICT_ZH = {"unsupported": "依据里没有", "contradicted": "和依据矛盾", "opinion_as_fact": "看法写成了事实", "advice": "给了建议"}


def fact_check_of(digest):
    pipe = digest.get("pipeline") if isinstance(digest.get("pipeline"), dict) else {}
    return pipe.get("fact_check") if isinstance(pipe.get("fact_check"), dict) else {}


def fact_check_changes(digest):
    """事实核对真动了稿（on 模式）或核对出错的条目 + 汇编部分。shadow 模式的「只记录」不算。"""
    fc = fact_check_of(digest)
    out = [e for e in fc.get("items", []) if isinstance(e, dict) and e.get("action") not in ("ok", "flagged", None)]
    dg = fc.get("digest") or {}
    if dg.get("action") not in ("ok", "flagged", None):
        out.append({"title": "头条 / 速读 / 专题解读", **dg})
    return out


def fact_check_html(digest):
    """事实核对的改动 + 英文版数字：邮件里一段。没有就空串。"""
    fc = fact_check_of(digest)
    rows = []
    for e in fact_check_changes(digest):
        probs = "；".join(f"{p.get('ref')} {VERDICT_ZH.get(p.get('verdict'), p.get('verdict'))}"
                         + (f"（{p.get('problem')}）" if p.get("problem") else "") for p in (e.get("problems") or [])[:4])
        rows.append(f'<li style="margin:4px 0;"><b>{esc(ACTION_ZH.get(e.get("action"), e.get("action")))}</b> · {esc(e.get("title"))}'
                    + (f'：{esc(probs)}' if probs else "") + (f'：{esc(e.get("error"))}' if e.get("error") else "") + "</li>")
    en = "".join(f'<li style="margin:4px 0;">{esc(m.get("where"))}：{esc("、".join(m.get("numbers") or []))}</li>'
                 for m in (fc.get("en_numbers") or []) if isinstance(m, dict))
    if not rows and not en:
        return ""
    return ((f'<br><b>发布前事实核对改了这些</b>（逐句对照原文 / 素材；详情在 digest 的 pipeline.fact_check）：'
             f'<ul style="margin:6px 0 0 18px;padding:0;">{"".join(rows)}</ul>' if rows else "")
            + (f'<br><b>英文版里这些数字在中文版里对不上</b>（可能是翻译换算错了）：<ul style="margin:6px 0 0 18px;padding:0;">{en}</ul>' if en else ""))


def number_checks(digest):
    pipe = digest.get("pipeline") if isinstance(digest.get("pipeline"), dict) else {}
    return [c for c in (pipe.get("check_numbers") or []) if isinstance(c, dict) and c.get("numbers")]


def render_numbers(digest, site_base):
    """自动发布模式的「请核对数字」提醒：这期照常发布，只列出原文和素材里都没按字面找到的数字（常见是单位换算，也可能写错）。"""
    preview, _, edit = links(digest, site_base)
    checks = number_checks(digest)
    items = "".join(f'<li style="margin:4px 0;">{esc(c.get("title"))}：<b>{esc("、".join(c.get("numbers") or []))}</b></li>' for c in checks)
    weekly = digest.get("edition") == "weekly"
    name, when = (B.WEEKLY_ZH, digest.get("week_label") or digest["date"]) if weekly else (B.PRODUCT_ZH, digest["date"])
    changes = fact_check_changes(digest)
    subject = f"[请核对数字] {name} · {when} · {len(checks)} 条"
    if changes:
        subject = f"[核对改动] {name} · {when} · 改了 {len(changes)} 处" + (f" · {len(checks)} 条数字待核对" if checks else "")
    body = f"""<!DOCTYPE html>
<html lang="zh"><head><meta charset="UTF-8"></head>
<body style="margin:0;background:#f7f4ee;padding:24px 12px;font-family:Arial,Helvetica,sans-serif;color:#14110f;">
  <table role="presentation" width="100%" cellpadding="0" cellspacing="0" style="max-width:600px;margin:0 auto;background:#ffffff;border:1px solid #d8d0c2;border-left:5px solid #b8862f;border-radius:12px;">
    <tr><td style="padding:26px 30px;font-size:14px;line-height:1.7;">
      <h1 style="font-family:Georgia,serif;font-size:20px;margin:0 0 10px;">{esc(digest["date"])} 这期{"事实核对改了稿" if changes else ""}{"，" if changes and checks else ""}{f"有 {len(checks)} 条的数字没在原文里找到" if checks else ""}</h1>
      <p>这期已经照常自动发布。{"发布前的事实核对已经按下面的判定改过稿（拿掉的条目没有发出去）；看一眼判得对不对，判错了在编辑台改回来重新发布即可。" if changes else ""}{"下面这些数字在抓到的原文和素材里都没按字面找到——多半是单位换算（「10 亿」对 「1B」），也可能写错了。有空看一眼，错了在编辑台改完重新发布即可（已发过的读者邮件不会重发）。" if checks else ""}</p>
      {fact_check_html(digest)}
      <ul style="padding-left:18px;">{items}</ul>
      <table role="presentation" cellpadding="0" cellspacing="0" style="margin:14px 0 0;"><tr>
        {'<td style="padding-right:8px;"><a href="' + esc(preview) + '" style="display:inline-block;padding:10px 18px;background:#1c2b3a;color:#ffffff;font-weight:bold;text-decoration:none;border-radius:8px;">看这期 &rarr;</a></td>' if preview else ''}
        {'<td><a href="' + esc(edit) + '" style="display:inline-block;padding:10px 18px;background:#6f675c;color:#ffffff;font-weight:bold;text-decoration:none;border-radius:8px;">改 JSON</a></td>' if edit else ''}
      </tr></table>
      <p style="color:#6f675c;font-size:12px;margin-top:18px;">少于 {NUMBER_ALERT_MIN} 条不发这封（仓库变量 NUMBER_ALERT_MIN 可调）；完整列表每天都在 Actions 运行的 Summary 里。</p>
    </td></tr>
  </table>
</body></html>"""
    return subject, body


def main():
    numbers_only = "--numbers" in sys.argv          # 自动发布模式：只在对不上的数字够多时发「请核对数字」
    sys.argv = [a for a in sys.argv if a != "--numbers"]
    if len(sys.argv) < 2:
        print("用法：python scripts/notify_review.py data/digest_<date>.json", file=sys.stderr)
        return 0
    try:
        with open(sys.argv[1], encoding="utf-8") as f:
            digest = json.load(f)
    except (OSError, ValueError) as e:
        print(f"审核提醒：读不到 digest（{e}），跳过。", file=sys.stderr)
        return 0
    if numbers_only and len(number_checks(digest)) < NUMBER_ALERT_MIN and not fact_check_changes(digest):
        print(f"数字核对：{len(number_checks(digest))} 条对不上（少于 {NUMBER_ALERT_MIN}），事实核对也没改稿，不发邮件。")
        return 0
    api_key, from_email = os.environ.get("RESEND_API_KEY"), os.environ.get("FROM_EMAIL")
    to = (os.environ.get("AUTHOR_EMAIL") or "").strip() or (os.environ.get("TO_EMAIL") or "").split(",")[0].strip()
    if not (api_key and from_email and to):
        print("审核提醒：缺少 RESEND_API_KEY / FROM_EMAIL / AUTHOR_EMAIL(或 TO_EMAIL)，跳过（草稿仍在，表单照常可用）。", file=sys.stderr)
        return 0
    try:
        import resend
    except ImportError:
        print("审核提醒：缺少 resend 库，跳过。", file=sys.stderr)
        return 0
    subject, body = (render_numbers if numbers_only else render)(digest, (os.environ.get("SITE_BASE_URL") or "").strip())
    try:
        resend.api_key = api_key
        sent = resend.Emails.send({"from": from_email, "to": [to], "subject": subject, "html": body})
        usage_log.email("resend", to=1, label="notify_review_numbers" if numbers_only else "notify_review")
        print(f"✓ 审核提醒已发：{subject} → {to}（id={sent.get('id') if isinstance(sent, dict) else sent}）")
    except Exception as e:  # 尽力而为
        print(f"审核提醒发送失败（不影响出刊）：{e}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
