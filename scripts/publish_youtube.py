#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
AI内参日报 · YouTube 自动上传（视频版上线，免手动下载/上传）
══════════════════════════════════════════════════════════════════════════
吃下当天生成的视频 output/<slug>.mp4，用 YouTube Data API v3 自动上传到你的频道：
  - 标题 / 简介 / 标签自动取自当期 digest（含「不构成投资建议」声明 + 站点全文链接）
  - 可见性由 YOUTUBE_PRIVACY 决定（public / unlisted / private，默认 public）
  - 上传成功把视频 URL 写回 digest.youtube，供归档站 / 邮件引用

诚实边界：没配 YouTube 凭证 / 找不到 mp4 → 打印指引并优雅退出(exit 0)，绝不阻断日报与邮件。
上传是对外公开动作：默认 public 即直接发布；要先审再发就把 YOUTUBE_PRIVACY 设成 unlisted/private。

两种用法：
  1) 一次性本地授权（拿 refresh token）：
       YOUTUBE_CLIENT_ID=… YOUTUBE_CLIENT_SECRET=… python scripts/publish_youtube.py --auth
     浏览器弹出 → 选频道账号 → 同意 → 终端打印 refresh token，存成 GitHub Secret YOUTUBE_REFRESH_TOKEN。
  2) 上传（CI 自动 / 本地手动）：
       需 YOUTUBE_CLIENT_ID / YOUTUBE_CLIENT_SECRET / YOUTUBE_REFRESH_TOKEN；视频在 output/<slug>.mp4。
       python scripts/publish_youtube.py data/digest_2026-06-23.json
依赖：google-api-python-client / google-auth / google-auth-oauthlib（见 requirements.txt）。
"""

import os
import sys
import json
import argparse
import datetime

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
OUTPUT_DIR = os.path.abspath(os.environ.get("VIDEO_OUTPUT_DIR") or os.path.join(ROOT, "output"))

SCOPES = ["https://www.googleapis.com/auth/youtube.upload"]
TOKEN_URI = "https://oauth2.googleapis.com/token"

DISCLAIMER = "本视频由公开信息源自动梳理、改写，不构成任何投资或决策建议。"
PRIVACY = (os.environ.get("YOUTUBE_PRIVACY") or "public").strip().lower()
CATEGORY_ID = os.environ.get("YOUTUBE_CATEGORY_ID") or "28"   # 28 = Science & Technology
DEFAULT_TAGS = ["AI", "人工智能", "大模型", "AI日报", "AI内参", "科技", "OpenAI", "Claude", "NeuronX"]


# ─────────────────────────────────────────────────────────
# 一次性本地授权：拿 refresh token
# ─────────────────────────────────────────────────────────
def run_auth():
    cid = os.environ.get("YOUTUBE_CLIENT_ID")
    csec = os.environ.get("YOUTUBE_CLIENT_SECRET")
    if not (cid and csec):
        print("请先设环境变量 YOUTUBE_CLIENT_ID 和 YOUTUBE_CLIENT_SECRET 再跑 --auth。", file=sys.stderr)
        print("（来自 Google Cloud → API 和服务 → 凭据 → OAuth 客户端 ID，类型选「桌面应用」。）",
              file=sys.stderr)
        sys.exit(1)
    try:
        from google_auth_oauthlib.flow import InstalledAppFlow
    except ImportError:
        print("缺少 google-auth-oauthlib，请先 pip install -r requirements.txt。", file=sys.stderr)
        sys.exit(1)
    client_config = {"installed": {
        "client_id": cid, "client_secret": csec,
        "auth_uri": "https://accounts.google.com/o/oauth2/auth",
        "token_uri": TOKEN_URI,
        "redirect_uris": ["http://localhost"],
    }}
    flow = InstalledAppFlow.from_client_config(client_config, scopes=SCOPES)
    creds = flow.run_local_server(port=0, access_type="offline", prompt="consent")
    print("\n" + "=" * 60)
    print("✅ 授权成功！把下面这串存成 GitHub Secret： YOUTUBE_REFRESH_TOKEN")
    print("=" * 60)
    print(creds.refresh_token or "（没拿到 refresh_token；请确认在同意屏点了允许、且用了 prompt=consent）")
    print("=" * 60)


# ─────────────────────────────────────────────────────────
# 上传
# ─────────────────────────────────────────────────────────
def plain(text):
    import re
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", "", str(text or ""))).strip()


def build_metadata(digest):
    """从 digest 拼 YouTube 标题、简介、标签（都做长度上限保护）。"""
    date_iso = digest.get("date", "")
    try:
        y, m, d = date_iso.split("-")
        date_disp = f"{int(m)}月{int(d)}日"
    except ValueError:
        date_disp = date_iso

    headline = plain(digest.get("headline") or "AI 今日要闻")
    title = f"{headline}｜AI内参日报 · 深度解读 {date_disp}"
    title = title.replace("<", "（").replace(">", "）")[:100]   # YouTube 标题上限 100

    tldr = plain(digest.get("tldr") or "")
    permalink = ""
    slug = date_iso + (f"_{digest.get('edition')}" if digest.get("edition") else "")
    base = (os.environ.get("SITE_BASE_URL") or "").rstrip("/")
    if base:
        permalink = f"{base}/digests/digest_{slug}.html"

    parts = [tldr] if tldr else []
    # 各专题标题列一下，方便观众/算法理解内容
    themes = [plain(t.get("title")) for t in digest.get("themes", []) if t.get("title")]
    if themes:
        parts.append("本期专题：" + " · ".join(themes))
    if permalink:
        parts.append(f"📄 完整图文与原始链接：{permalink}")
    parts.append(DISCLAIMER)
    description = "\n\n".join(parts).replace("<", "（").replace(">", "）")[:4900]   # 简介上限 5000

    tags, total = [], 0
    for t in DEFAULT_TAGS:                       # 标签总长上限 500，逐个累加
        if total + len(t) + 1 > 480:
            break
        tags.append(t)
        total += len(t) + 1
    return title, description, tags


def get_credentials():
    cid = os.environ.get("YOUTUBE_CLIENT_ID")
    csec = os.environ.get("YOUTUBE_CLIENT_SECRET")
    rt = os.environ.get("YOUTUBE_REFRESH_TOKEN")
    if not (cid and csec and rt):
        return None
    from google.oauth2.credentials import Credentials
    from google.auth.transport.requests import Request
    creds = Credentials(None, refresh_token=rt, client_id=cid, client_secret=csec,
                        token_uri=TOKEN_URI, scopes=SCOPES)
    creds.refresh(Request())                     # 用 refresh token 换 access token（也校验凭证有效）
    return creds


def upload(mp4_path, title, description, tags):
    creds = get_credentials()          # 先查密钥：没配就干净跳过，不触碰 google 库
    if creds is None:
        print("未配置 YOUTUBE_CLIENT_ID/SECRET/REFRESH_TOKEN → 跳过 YouTube 上传。"
              "（一次性授权见 `python scripts/publish_youtube.py --auth`，详见 部署指南.md。）",
              file=sys.stderr)
        return None
    from googleapiclient.discovery import build
    from googleapiclient.http import MediaFileUpload
    youtube = build("youtube", "v3", credentials=creds, cache_discovery=False)
    body = {
        "snippet": {"title": title, "description": description,
                    "tags": tags, "categoryId": CATEGORY_ID},
        "status": {"privacyStatus": PRIVACY, "selfDeclaredMadeForKids": False},
    }
    media = MediaFileUpload(mp4_path, mimetype="video/mp4", resumable=True, chunksize=8 * 1024 * 1024)
    req = youtube.videos().insert(part="snippet,status", body=body, media_body=media)
    resp = None
    while resp is None:
        status, resp = req.next_chunk()
        if status:
            print(f"  上传中… {int(status.progress() * 100)}%")
    return resp.get("id")


def main():
    ap = argparse.ArgumentParser(description="把当天的视频自动上传到 YouTube")
    ap.add_argument("digest_path", nargs="?", help="data/digest_<date>.json")
    ap.add_argument("--auth", action="store_true", help="一次性本地授权，打印 refresh token")
    args = ap.parse_args()

    if args.auth:
        run_auth()
        return

    digest_path = args.digest_path or os.environ.get("DIGEST_PATH") or ""
    if not (digest_path and os.path.exists(digest_path)):
        print(f"提示：找不到 digest（{digest_path}），跳过 YouTube 上传。", file=sys.stderr)
        return
    with open(digest_path, encoding="utf-8") as f:
        digest = json.load(f)

    date_iso = digest.get("date") or datetime.date.today().isoformat()
    slug = date_iso + (f"_{digest.get('edition')}" if digest.get("edition") else "")
    mp4_path = os.path.join(OUTPUT_DIR, f"{slug}.mp4")
    if not os.path.exists(mp4_path):
        print(f"提示：找不到视频 {mp4_path}（视频未生成或非本次运行产物），跳过 YouTube 上传。",
              file=sys.stderr)
        return

    title, description, tags = build_metadata(digest)
    print(f"准备上传：{mp4_path}\n  标题：{title}\n  可见性：{PRIVACY}")
    try:
        video_id = upload(mp4_path, title, description, tags)
    except Exception as e:
        print(f"警告：YouTube 上传失败（{e}），不影响日报/邮件。", file=sys.stderr)
        video_id = None

    if not video_id:
        _gh_output(youtube_ok="0")
        return

    url = f"https://youtu.be/{video_id}"
    print(f"✅ 已上传 YouTube（{PRIVACY}）：{url}")

    # 回写 digest，供归档站 / 邮件引用
    digest["youtube"] = {"id": video_id, "url": url, "privacy": PRIVACY}
    try:
        with open(digest_path, "w", encoding="utf-8") as f:
            json.dump(digest, f, ensure_ascii=False, indent=2)
    except OSError:
        pass
    _gh_output(youtube_ok="1", youtube_url=url, youtube_id=video_id)


def _gh_output(**kv):
    gh_out = os.environ.get("GITHUB_OUTPUT")
    if not gh_out:
        return
    with open(gh_out, "a", encoding="utf-8") as f:
        for k, v in kv.items():
            f.write(f"{k}={v}\n")


if __name__ == "__main__":
    main()
