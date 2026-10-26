#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
AI内参日报 · 失败告警（由 workflow 的 `if: failure()` 步骤调用）
══════════════════════════════════════════════════════════════════════════
作用：每日流水线任一步骤失败时（取素材/OpenAI 报错、产出为空、部署或发信出错等），
      发一封提醒邮件到你邮箱，避免日报「静默断更」——你不点开 Actions 也能知道。

设计：本脚本是「尽力而为」——即使自己发不出去，也以 0 退出，绝不再叠加一个失败、
      也不掩盖最初那步的真正报错（GitHub 的红叉仍在）。复用与正刊同一套 Resend 密钥。

两种告警：
  python scripts/notify_failure.py                          当天没出刊（daily-ai.yml 的 if: failure()）
  python scripts/notify_failure.py subscribers <期次文件>   这一期已发布，但 Buttondown 群发失败（review.yml / weekly.yml）。
      那一步是非阻断的，失败了工作流照样是绿的——不发这封，作者不会知道读者没收到。
  python scripts/notify_failure.py video <期次文件>         日播 / 新闻视频没出成（news-video.yml 的 if: failure()）：
      没出片（最常见：判断没批准），或成片了但 YouTube 没传上（refresh token 过期 / 配额）。
"""

import os
import sys
import datetime
import html
import usage_log  # 用量记账（token / 配音 / 邮件），见 usage_log.py

try:
    import resend
except ImportError:
    print("失败告警：缺少 resend 库，无法发送告警。", file=sys.stderr)
    sys.exit(0)


def subscribers_message(target, run_url):
    """「这一期已发布，但发给订阅者那一步失败了」的告警。发布本身不受影响，所以工作流不会变红——
    不单独发这封的话，作者根本不知道读者没收到。"""
    name = html.escape(os.path.basename(target or "") or "这一期")
    subject = f"[失败] 订阅者邮件没发出去 · {os.path.basename(target or '') or '这一期'}"
    body = f"""\
<!DOCTYPE html>
<html lang="zh">
<head><meta charset="UTF-8"><meta name="viewport" content="width=device-width,initial-scale=1.0"></head>
<body style="margin:0;background:#f7f4ee;padding:24px 12px;font-family:Georgia,'Times New Roman',serif;color:#14110f;">
  <table role="presentation" width="100%" cellpadding="0" cellspacing="0" style="max-width:560px;margin:0 auto;background:#ffffff;border:1px solid #d8d0c2;border-left:5px solid #c0392b;border-radius:12px;">
    <tr><td style="padding:26px 30px;">
      <div style="font-family:Arial,Helvetica,sans-serif;font-size:11px;letter-spacing:2px;text-transform:uppercase;color:#c0392b;font-weight:bold;">一手 AI 日报 &middot; 订阅者邮件失败</div>
      <h1 style="font-size:21px;line-height:1.35;margin:10px 0 8px;color:#14110f;">已发布，但订阅者没有收到</h1>
      <p style="font-family:Arial,Helvetica,sans-serif;font-size:14px;line-height:1.7;color:#33302b;margin:0 0 20px;">
        <b>{name}</b> 已经发布（网页、归档、RSS 都正常），但交给 Buttondown 群发的那一步失败了，<b>订阅者没有收到这一期</b>。
        点下方按钮看运行日志里 Buttondown 回的原因。
      </p>
      <table role="presentation" cellpadding="0" cellspacing="0"><tr>
        <td style="border-radius:8px;background:#1c2b3a;">
          <a href="{html.escape(run_url)}" style="display:inline-block;padding:12px 24px;font-family:Arial,Helvetica,sans-serif;font-size:14px;font-weight:bold;color:#ffffff;text-decoration:none;border-radius:8px;">查看 Actions 运行日志 &rarr;</a>
        </td>
      </tr></table>
      <p style="font-family:Arial,Helvetica,sans-serif;font-size:12px;line-height:1.6;color:#6f675c;margin:22px 0 0;border-top:1px solid #efe9df;padding-top:14px;">
        补发：仓库 Actions →「发给订阅者（Buttondown）」→ Run workflow，模式选 send，填这一期的日期。重新发布不会补发（同一期只发一次）。
      </p>
    </td></tr>
  </table>
</body>
</html>"""
    return subject, body


def video_message(target, run_url):
    """新闻视频没出片（news-video.yml 的 if: failure()）。日报本身已发布，不影响读者。"""
    date = os.path.basename(target or "").replace("digest_", "").replace(".json", "") or "这一期"
    subject = f"[失败] 一手 AI 日报 · {date} 的新闻视频没出成"
    body = f"""\
<!DOCTYPE html>
<html lang="zh"><head><meta charset="UTF-8"></head>
<body style="margin:0;background:#f7f4ee;padding:24px 12px;font-family:Georgia,'Times New Roman',serif;color:#14110f;">
  <table role="presentation" width="100%" cellpadding="0" cellspacing="0" style="max-width:560px;margin:0 auto;background:#ffffff;border:1px solid #d8d0c2;border-left:5px solid #c0392b;border-radius:12px;">
    <tr><td style="padding:26px 30px;">
      <div style="font-family:Arial,Helvetica,sans-serif;font-size:11px;letter-spacing:2px;text-transform:uppercase;color:#c0392b;font-weight:bold;">一手 AI 日报 &middot; 新闻视频失败</div>
      <h1 style="font-size:21px;line-height:1.35;margin:10px 0 8px;">{html.escape(date)} 的新闻视频没出成（没出片，或成片了但 YouTube 没传上）</h1>
      <p style="font-family:Arial,Helvetica,sans-serif;font-size:14px;line-height:1.7;color:#33302b;margin:0 0 20px;">
        日报本身已经发布、读者已收到，只是日播这条线（分镜 / 抓画面 / 配音 / 合成 / 上传 YouTube / 竖屏 Shorts）有一步失败了。
        常见原因：抓画面 / 配音 / 合成失败；视频质检发现严重问题拦下了上传（另有一封质检邮件写明原因）；
        <b>成片已出、只是 YouTube 或 Shorts 没传上</b>，多半是 refresh token 被撤销 / 失效（改过 Google 密码、撤销过授权、或应用被改回「测试」状态）或当天配额用完：
        本机重新跑 <code>python scripts/publish_youtube.py --auth</code> 拿 token、更新 Secret YOUTUBE_REFRESH_TOKEN（见 部署指南 §5）；
        播客那一侧不受影响，成片 mp4 在这次运行的产物里留 3 天，也可以下载后手动传。
        看日志定位后，到 Actions → 新闻视频 → Run workflow 填这一期的日期重跑即可（已传过的 Shorts 会跳过）。
      </p>
      <a href="{html.escape(run_url)}" style="display:inline-block;padding:12px 24px;background:#1c2b3a;font-family:Arial,Helvetica,sans-serif;font-size:14px;font-weight:bold;color:#ffffff;text-decoration:none;border-radius:8px;">查看 Actions 运行日志 &rarr;</a>
    </td></tr>
  </table>
</body></html>"""
    return subject, body


def publish_message(target, run_url):
    """发布这一期（review.yml，含每天的自动发布）出错。日报已生成，但可能还是草稿、读者邮件可能没发。"""
    date = os.path.basename(target or "").replace("digest_", "").replace(".json", "") or "这一期"
    subject = f"[失败] 一手 AI 日报 · {date} 发布时出错"
    body = f"""\
<!DOCTYPE html>
<html lang="zh"><head><meta charset="UTF-8"></head>
<body style="margin:0;background:#f7f4ee;padding:24px 12px;font-family:Georgia,'Times New Roman',serif;color:#14110f;">
  <table role="presentation" width="100%" cellpadding="0" cellspacing="0" style="max-width:560px;margin:0 auto;background:#ffffff;border:1px solid #d8d0c2;border-left:5px solid #c0392b;border-radius:12px;">
    <tr><td style="padding:26px 30px;">
      <div style="font-family:Arial,Helvetica,sans-serif;font-size:11px;letter-spacing:2px;text-transform:uppercase;color:#c0392b;font-weight:bold;">一手 AI 日报 &middot; 发布失败</div>
      <h1 style="font-size:21px;line-height:1.35;margin:10px 0 8px;">{html.escape(date)} 这期发布时有一步出错</h1>
      <p style="font-family:Arial,Helvetica,sans-serif;font-size:14px;line-height:1.7;color:#33302b;margin:0 0 20px;">
        日报已经生成，但「审核与发布」这次运行失败了：这期可能还是草稿、读者邮件可能没发、日播可能没触发。
        看日志定位后，到 Actions → 审核与发布 → Run workflow，填这一期的日期、选「发布这期」和「发布后出日播」重跑（已发过的读者邮件不会重发）。
      </p>
      <a href="{html.escape(run_url)}" style="display:inline-block;padding:12px 24px;background:#1c2b3a;font-family:Arial,Helvetica,sans-serif;font-size:14px;font-weight:bold;color:#ffffff;text-decoration:none;border-radius:8px;">查看 Actions 运行日志 &rarr;</a>
    </td></tr>
  </table>
</body></html>"""
    return subject, body


def message(kind, target, run_url):
    """(主题, 正文)。kind='subscribers'：订阅者邮件没发出去；'video'：新闻视频没出片；'publish'：发布这一期出错；其余：当天没出刊。"""
    if kind == "subscribers":
        return subscribers_message(target, run_url)
    if kind == "video":
        return video_message(target, run_url)
    if kind == "publish":
        return publish_message(target, run_url)
    today = datetime.date.today().strftime("%Y年%m月%d日")
    subject = f"[失败] 一手 AI 日报 · {today} 未出刊"

    body = f"""\
<!DOCTYPE html>
<html lang="zh">
<head><meta charset="UTF-8"><meta name="viewport" content="width=device-width,initial-scale=1.0"></head>
<body style="margin:0;background:#f7f4ee;padding:24px 12px;font-family:Georgia,'Times New Roman',serif;color:#14110f;">
  <table role="presentation" width="100%" cellpadding="0" cellspacing="0" style="max-width:560px;margin:0 auto;background:#ffffff;border:1px solid #d8d0c2;border-left:5px solid #c0392b;border-radius:12px;">
    <tr><td style="padding:26px 30px;">
      <div style="font-family:Arial,Helvetica,sans-serif;font-size:11px;letter-spacing:2px;text-transform:uppercase;color:#c0392b;font-weight:bold;">一手 AI 日报 &middot; 运行失败</div>
      <h1 style="font-size:21px;line-height:1.35;margin:10px 0 8px;color:#14110f;">{today} 的日报没能出刊</h1>
      <p style="font-family:Arial,Helvetica,sans-serif;font-size:14px;line-height:1.7;color:#33302b;margin:0 0 20px;">
        今天的自动流水线有一步失败了（可能是取素材/OpenAI 报错、产出为空，或部署/发信出错），所以<b>没有出刊、也没有发出当天日报</b>。请点下方按钮看运行日志定位原因，通常重跑一次即可。
      </p>
      <table role="presentation" cellpadding="0" cellspacing="0"><tr>
        <td style="border-radius:8px;background:#1c2b3a;">
          <a href="{run_url}" style="display:inline-block;padding:12px 24px;font-family:Arial,Helvetica,sans-serif;font-size:14px;font-weight:bold;color:#ffffff;text-decoration:none;border-radius:8px;">查看 Actions 运行日志 &rarr;</a>
        </td>
      </tr></table>
      <p style="font-family:Arial,Helvetica,sans-serif;font-size:12px;line-height:1.6;color:#6f675c;margin:22px 0 0;border-top:1px solid #efe9df;padding-top:14px;">
        手动重跑：仓库 Actions → 每日自动出刊 → Run workflow。
      </p>
    </td></tr>
  </table>
</body>
</html>"""
    return subject, body


def main():
    api_key = os.environ.get("RESEND_API_KEY")
    from_email = os.environ.get("FROM_EMAIL")
    to_email = os.environ.get("TO_EMAIL")
    if not (api_key and from_email and to_email):
        print("失败告警：缺少邮件环境变量（RESEND_API_KEY/FROM_EMAIL/TO_EMAIL），无法发送。", file=sys.stderr)
        sys.exit(0)

    # GitHub Actions 注入的标准环境变量，用于拼出本次运行的日志链接
    repo = os.environ.get("GITHUB_REPOSITORY", "")
    run_id = os.environ.get("GITHUB_RUN_ID", "")
    server = os.environ.get("GITHUB_SERVER_URL", "https://github.com")
    run_url = f"{server}/{repo}/actions/runs/{run_id}" if (repo and run_id) else server

    subject, body = message(sys.argv[1] if len(sys.argv) > 1 else "", sys.argv[2] if len(sys.argv) > 2 else "", run_url)

    resend.api_key = api_key
    print(f"[{datetime.datetime.now():%H:%M:%S}] 正在发送失败告警到 {to_email} …")
    try:
        result = resend.Emails.send({
            "from": from_email,
            "to": [e.strip() for e in to_email.split(",") if e.strip()],
            "subject": subject,
            "html": body,
        })
        rid = result.get("id", "unknown") if isinstance(result, dict) else result
        usage_log.email("resend", to=len([e for e in to_email.split(",") if e.strip()]), label="notify_failure")
        print(f"失败告警已发送 ✓  邮件 ID: {rid}")
    except Exception as e:
        print(f"失败告警也发送失败（不影响原始失败状态）：{e}", file=sys.stderr)
    sys.exit(0)


if __name__ == "__main__":
    main()
