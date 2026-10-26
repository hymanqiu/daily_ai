#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
一手 AI 日报 · 邮件发送（速读 + 专题清单 + 频道更新 + 全文链接 + 日播入口）
══════════════════════════════════════════════════════════════════════════
作用：当天 digest 已生成、网站已构建后，发一封【邮件安全】的日报到你邮箱——
      精致排版留在网页端，邮件只放：今日速读 + 各专题标题/要点 + 「阅读全文」链接 +
      日播入口「▶ 看视频 · 🎧 听音频」（发邮件时已有才加；音频链到网页播放器，不直链 mp3）。避免 Gmail/Outlook 破坏复杂 CSS。

诚实边界：密钥与地址全部从环境变量读取，不硬编码。

环境变量：
  RESEND_API_KEY  必填
  FROM_EMAIL      必填（需在 Resend 验证过的发件域名，如 "一手 AI <daily@yourdomain.com>"）
  TO_EMAIL        必填（你的收件邮箱；逗号分隔可多个）
  SITE_BASE_URL   必填（部署后的站点根，如 https://ai.example.com；用于拼永久链接/音频链接）
  SUBSCRIBE_URL   可选（订阅页链接；设了就在邮件末尾加「转发 / 订阅」提示，方便读者拉新）

用法：
  python scripts/send_email.py data/digest_2026-06-23.json
"""

import os
import re
import sys
import html
import json
import usage_log  # 用量记账（token / 配音 / 邮件），见 usage_log.py

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from digest_take import approved_take   # 「我的判断」审核门控：未审核的草稿绝不渲染
from issue_status import is_draft        # 草稿闸门：没发布的期次不发邮件
import brand as B                        # 品牌名唯一真源（一手 AI）
from safe_url import safe_url            # digest 里的 url 进 href 前只放行 http(s)

try:
    import resend
except ImportError:
    print("缺少 resend 库，请先运行: pip install resend", file=sys.stderr)
    sys.exit(1)

WEEKDAYS = ["周一", "周二", "周三", "周四", "周五", "周六", "周日"]


def plain(s):
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", "", s or "")).strip()


def esc(s):
    return html.escape(str(s or ""))


def render_email(d, base, for_author=True):
    """for_author=False：发给订阅者的版本（Buttondown 用）——不带「公众号版」按钮，封面图链到正式网页。
    公众号版是给作者复制去发微信的工作页，读者用不上。"""
    import datetime
    base = base.rstrip("/")
    date_iso = d.get("date") or ""
    if not re.match(r"^\d{4}-\d{2}-\d{2}$", date_iso):
        raise ValueError(f"digest 的 date 非法或缺失：{date_iso!r}（应为 YYYY-MM-DD）")
    edition = d.get("edition", "")
    slug = date_iso + (f"_{edition}" if edition else "")
    y, m, dd = map(int, date_iso.split("-"))
    wd = WEEKDAYS[datetime.date(y, m, dd).weekday()]
    date_disp = f"{y}年{m}月{dd}日 {wd}"
    permalink = f"{base}/digests/digest_{slug}.html"
    pod = d.get("podcast") or {}
    audio_url = f"{base}/audio/{pod['audio']}" if pod.get("audio") else ""
    dur = pod.get("duration_hms", "")
    # 微信版（由 build_wechat.py 回填进 digest 的 wechat 块；站点相对路径 → 拼绝对 URL）
    wx = d.get("wechat") or {}
    wx_page = f"{base}/{wx['html']}" if wx.get("html") and for_author else ""
    wx_cover = f"{base}/{wx['cover_wide']}" if wx.get("cover_wide") else ""

    # 专题清单：标题 + 每个专题第一条要点（纯文本）
    theme_rows = []
    for t in d.get("themes", []):
        items = t.get("items", [])
        first = plain(items[0]["summary"])[:90] + "…" if items else ""
        theme_rows.append(
            f'<tr><td style="padding:9px 0;border-bottom:1px solid #efe9df;">'
            f'<div style="font-family:Georgia,serif;font-size:15px;font-weight:bold;color:#14110f;">'
            f'{esc(t.get("emoji",""))} {esc(t.get("title",""))} '
            f'<span style="font-family:Arial,sans-serif;font-size:11px;color:#6f675c;font-weight:normal;">'
            f'· {len(items)} 条</span></div>'
            f'<div style="font-family:Arial,sans-serif;font-size:12.5px;color:#55504a;line-height:1.5;margin-top:2px;">{esc(first)}</div>'
            f'</td></tr>'
        )
    themes_html = "".join(theme_rows)

    # 「今日频道更新」：订阅的 YouTube 频道当天发了什么。数据由 generate_brief.py 从 feed 直接回填，
    # 不经过 LLM。没订阅频道 / 当天没更新 / 旧版 digest 没这个字段 → 整块省略，不留空壳。
    vid_rows = []
    for v in (d.get("video_updates") or []):
        url, title = safe_url(v.get("url")), v.get("title", "")
        if not url or not title:
            continue                       # 铁律 B：没链接不展示（非 http(s) 的也算没链接）
        note = "" if v.get("has_transcript") else (
            '<span style="color:#8a8378;font-size:11px;">（未取到字幕，仅据标题/简介）</span>')
        vid_rows.append(
            f'<tr><td style="padding:7px 0;border-bottom:1px solid #efe9df;'
            f'font-family:Arial,sans-serif;font-size:12.5px;line-height:1.5;">'
            f'<span style="color:#ff0000;font-weight:bold;">{esc(v.get("channel", ""))}</span> · '
            f'<a href="{esc(url)}" style="color:#14110f;">{esc(title)}</a> {note}</td></tr>')
    videos_html = (
        f'<div style="font-family:Arial,sans-serif;font-size:11px;letter-spacing:2px;'
        f'color:#6f675c;margin:26px 0 6px;">📺 今日频道更新 · {len(vid_rows)} 条</div>'
        f'<table role="presentation" width="100%" cellpadding="0" cellspacing="0">{"".join(vid_rows)}</table>'
    ) if vid_rows else ""

    # 我的判断：只渲染已审核（approved:true）的；邮件在 tldr 之后、专题之前
    take = approved_take(d, "zh")
    take_html = (
        f'<div style="border-left:4px solid #b8862f;background:#fbf7ee;border-radius:0 10px 10px 0;'
        f'padding:14px 18px;margin:0 0 20px;">'
        f'<div style="font-family:Arial,sans-serif;font-size:11px;letter-spacing:2px;color:#b8862f;'
        f'font-weight:bold;margin-bottom:6px;">我的判断</div>'
        f'<p style="font-size:15px;line-height:1.85;color:#2b2722;margin:0;">{esc(take)}</p></div>'
    ) if take else ""

    # 转发/订阅提示（可选）：SUBSCRIBE_URL 只接受 http(s)
    sub = (os.environ.get("SUBSCRIBE_URL") or "").strip()
    sub_html = (
        f'<p style="font-family:Arial,Helvetica,sans-serif;font-size:13px;line-height:1.7;color:#4a463f;'
        f'margin:22px 0 0;">觉得有用？转发给一个同样关心 AI 的朋友，或 '
        f'<a href="{esc(sub)}" style="color:#3b5bdb;">在这里订阅</a>。</p>'
    ) if re.match(r"^https?://", sub, re.I) else ""

    # 日播入口「▶ 看视频 · 🎧 听音频」：放在「阅读完整日报」按钮下面。
    # 时序说明：订阅者邮件在发布那一刻发出，而视频 / 播客要 news-video.yml 再跑十几分钟才有，
    # 所以这一行**只在发邮件时视频 / 音频已经存在**（digest.youtube.url / digest.podcast.audio 已回填）才加，
    # 自动发布的那封通常没有；补发、重发（或以后把订阅者邮件挪到日播之后）就会带上。不写「视频稍后在这里」的占位。
    # 音频链到这期网页的播放器锚点（#player），不直链 mp3：把人带回网页和订阅入口，而不是停在一个音频文件上。
    media = []
    yt = d.get("youtube") if isinstance(d.get("youtube"), dict) else {}
    yt_url = safe_url(yt.get("url"))
    if yt_url:
        media.append(f'<a href="{esc(yt_url)}" style="color:#3b5bdb;font-weight:bold;text-decoration:none;">▶ 看视频</a>')
    if audio_url:
        media.append(f'<a href="{esc(permalink)}#player" style="color:#3b5bdb;font-weight:bold;text-decoration:none;">🎧 听音频'
                     f'{(" · " + esc(dur)) if dur else ""}</a>')
    audio_btn = (
        f'<p style="font-family:Arial,sans-serif;font-size:13.5px;line-height:1.7;color:#4a463f;margin:12px 0 0;">'
        + " &middot; ".join(media) + "</p>"
    ) if media else ""

    # 封面图（邮件顶部 banner）：有微信宽封面就放，给邮件一个视觉头图
    cover_img = (
        f'<a href="{esc(wx_page or permalink)}"><img src="{esc(wx_cover)}" width="540" '
        f'style="width:100%;max-width:540px;height:auto;border-radius:10px;margin:0 0 18px;display:block;" '
        f'alt="封面"></a>' if wx_cover else "")

    # 微信公众号版按钮：跳到可直接复制排版的图文页
    wechat_btn = (
        f'<table role="presentation" cellpadding="0" cellspacing="0" style="margin:10px 0 0;"><tr>'
        f'<td style="border-radius:8px;border:1.5px solid #07c160;">'
        f'<a href="{esc(wx_page)}" style="display:inline-block;padding:11px 22px;font-family:Arial,sans-serif;'
        f'font-size:14px;font-weight:bold;color:#07c160;text-decoration:none;">📰 公众号版（可复制排版 + 封面图）'
        f'</a></td></tr></table>' if wx_page else "")

    return f"""\
<!DOCTYPE html>
<html lang="zh">
<head><meta charset="UTF-8"><meta name="viewport" content="width=device-width,initial-scale=1.0"></head>
<body style="margin:0;background:#f7f4ee;padding:24px 12px;font-family:Georgia,'Times New Roman',serif;color:#14110f;">
  <table role="presentation" width="100%" cellpadding="0" cellspacing="0" style="max-width:600px;margin:0 auto;background:#ffffff;border:1px solid #d8d0c2;border-radius:12px;">
    <tr><td style="padding:28px 30px;">
      <div style="font-family:Arial,Helvetica,sans-serif;font-size:11px;letter-spacing:2px;text-transform:uppercase;color:#3b5bdb;font-weight:bold;">{B.FULL_ZH}</div>
      <h1 style="font-size:24px;line-height:1.25;margin:10px 0 4px;color:#14110f;">{esc(plain(d.get("headline","")))}</h1>
      <div style="font-family:Arial,Helvetica,sans-serif;font-size:12px;color:#6f675c;margin-bottom:18px;">{date_disp}</div>

      {cover_img}
      <div style="background:#1c2b3a;border-radius:10px;padding:18px 20px;margin:0 0 20px;">
        <div style="font-family:Arial,sans-serif;font-size:11px;letter-spacing:2px;color:#9fb0c4;margin-bottom:7px;">{"本周速读" if edition == "weekly" else "今日速读"}</div>
        <p style="font-size:14.5px;line-height:1.8;color:#e6ddca;margin:0;">{esc(plain(d.get("tldr","")))}</p>
      </div>
      {take_html}

      <table role="presentation" width="100%" cellpadding="0" cellspacing="0">{themes_html}</table>

      {videos_html}

      <table role="presentation" cellpadding="0" cellspacing="0" style="margin:22px 0 0;"><tr>
        <td style="border-radius:8px;background:#1c2b3a;">
          <a href="{esc(permalink)}" style="display:inline-block;padding:13px 26px;font-family:Arial,sans-serif;font-size:15px;font-weight:bold;color:#ffffff;text-decoration:none;border-radius:8px;">阅读完整{"周刊" if edition == "weekly" else "日报"} &rarr;</a>
        </td>
      </tr></table>
      {audio_btn}
      {wechat_btn}
      {sub_html}

      <p style="font-family:Arial,Helvetica,sans-serif;font-size:12px;line-height:1.7;color:#6f675c;margin:26px 0 0;border-top:1px solid #efe9df;padding-top:16px;">
        {"本周刊由这一周已发布的日报合成；每条均附原始链接，请以原文为准，AI 合成可能有疏漏。" if edition == "weekly" else "本日报由公开信息源（X / 播客 / 博客 + 订阅简报 + YouTube 频道）自动梳理、归类、改写；每条均附原始链接，请以原文为准，AI 改写可能有疏漏。"}
      </p>
    </td></tr>
  </table>
</body>
</html>"""


def subject_for(d):
    """邮件主题：日报「一手 AI 日报 · 10月2日 · 标题」；周刊「一手 AI 周刊 · 9月28日–10月4日 · 标题」。"""
    headline = plain(d.get("headline", ""))
    if d.get("edition") == "weekly":
        return f"{B.WEEKLY_ZH} · {d.get('week_label') or d['date']} · {headline}"
    _, m, dd = d["date"].split("-")
    return f"{B.PRODUCT_ZH} · {int(m)}月{int(dd)}日 · {headline}"


def main():
    if len(sys.argv) < 2:
        print("用法：python scripts/send_email.py data/digest_<date>.json", file=sys.stderr)
        sys.exit(1)
    digest_path = sys.argv[1]
    with open(digest_path, encoding="utf-8") as f:
        d = json.load(f)
    if is_draft(d) and os.environ.get("ALLOW_DRAFT_EMAIL") != "1":
        print(f"这一期（{d.get('date')}）还是草稿，没有发布，不发邮件。先在「审核与发布」表单里发布它；"
              "确实要把草稿发出去就设 ALLOW_DRAFT_EMAIL=1。", file=sys.stderr)
        sys.exit(1)

    api_key = os.environ.get("RESEND_API_KEY")
    from_email = os.environ.get("FROM_EMAIL")
    to_email = os.environ.get("TO_EMAIL")
    base = os.environ.get("SITE_BASE_URL")
    missing = [k for k, v in [("RESEND_API_KEY", api_key), ("FROM_EMAIL", from_email),
                              ("TO_EMAIL", to_email), ("SITE_BASE_URL", base)] if not v]
    if missing:
        print(f"错误：缺少环境变量 {missing}", file=sys.stderr)
        sys.exit(1)

    resend.api_key = api_key
    subject = subject_for(d)
    params = {
        "from": from_email,
        "to": [e.strip() for e in to_email.split(",") if e.strip()],
        "subject": subject,
        "html": render_email(d, base),
    }
    sent = resend.Emails.send(params)
    usage_log.email("resend", to=len(params["to"]), label="send_email")
    print(f"✓ 已发送：{subject} → {to_email}（id={sent.get('id') if isinstance(sent, dict) else sent}）")


if __name__ == "__main__":
    main()
