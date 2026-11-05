#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
一手 AI 日报 · YouTube 上传（新闻视频第五步；news-video.yml 调用）
══════════════════════════════════════════════════════════════════════════
吃下分镜表 data/video_<date>.json（第四步已写入 video.file），用 YouTube Data API v3 上传到你的频道：
  - 标题：<headline>（2026-11-05 起只说事，不带「｜一手 AI 日报 X月X日」）
  - **一周最多传 YOUTUBE_LONG_PER_WEEK 条**（默认 3，见 long_upload_decision）：不传时 yt_ok=held，Shorts / 国内竖屏照常
  - 简介：栏目名 · 日期 → 作者判断 → 章节时间戳（每件事的章节卡起点）→ 本期来源链接 → 全文链接 → 说明
  - 标签：品牌 + 当期事件标题里的公司名等
  - 可见性 YOUTUBE_PRIVACY，**默认 unlisted**（看过再手动公开）；按 YouTube 规则声明「含合成声音」
    （status.containsSyntheticMedia = true：旁白是 TTS）。
  - 上传成功把 {id, url, privacy} 写回分镜表 video.youtube 和 digest.youtube。
  - 缩略图：第二步 capture_shots.py 渲染的片头标题卡 output/video/<date>/intro.png（1920×1080）用 ffmpeg 缩成
    1280×720 的 jpg（YouTube 上限 2 MB、推荐 1280×720）后 thumbnails().set；没有 intro.png / 没有 ffmpeg 就不设
    （YouTube 会自动抽帧），设失败只打印警告、不影响上传结果。
    权限：按 YouTube Data API 文档，thumbnails.set 接受 youtube.upload 这个 scope（与 videos.insert 同一个），
    所以不用加 scope、不用重新 --auth。

诚实边界：三种结局退出码都是 0，绝不阻断发布；结局写进 GITHUB_OUTPUT 的 yt_ok 给工作流看：
  - yt_ok=1        上传成功（另有 youtube_url / youtube_id）
  - yt_ok=skipped  没配凭证 → 打印指引、跳过（作者自己的选择，不算失败）
  - yt_ok=0        找不到分镜表 / mp4、上传抛异常（异常前 300 字进 stderr）
  日播模式下 news-video.yml 看到成片已出但 yt_ok 不是 1 也不是 skipped，会把运行标红并发告警邮件。
兼容：也可以直接给 digest 路径（老用法），此时 mp4 按 output/video/<date>/<date>.mp4 找。

用法：
  1) 一次性本地授权（拿 refresh token）：
       YOUTUBE_CLIENT_ID=… YOUTUBE_CLIENT_SECRET=… python scripts/publish_youtube.py --auth
  2) 上传：
       python scripts/publish_youtube.py data/video_2026-10-07.json
依赖：google-api-python-client / google-auth / google-auth-oauthlib（见 requirements.txt）。
"""

import os
import re
import sys
import json
import datetime
import glob
import shutil
import argparse
import subprocess

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE)
from brand import BRAND_ZH, PRODUCT_ZH  # noqa: E402
from safe_url import safe_url  # noqa: E402

OUTPUT_BASE = os.path.abspath(os.environ.get("VIDEO_OUTPUT_DIR") or os.path.join(ROOT, "output"))
DATA = os.environ.get("DAILY_AI_DATA_DIR") or os.path.join(ROOT, "data")

# youtube.upload 同时覆盖 videos.insert 与 thumbnails.set（见 API 文档各自的 Authorization 一节），不要为缩略图加别的 scope：
# 加了 scope，旧 refresh token 刷新时 google-auth 会报「Not all requested scopes were granted」，连上传都会挂。
SCOPES = ["https://www.googleapis.com/auth/youtube.upload"]
THUMB_NAME = "thumbnail_1280x720.jpg"
THUMB_MAX_BYTES = 2 * 1024 * 1024          # YouTube 缩略图上限 2 MB
TOKEN_URI = "https://oauth2.googleapis.com/token"
PRIVACY = (os.environ.get("YOUTUBE_PRIVACY") or "unlisted").strip().lower()
if PRIVACY not in ("public", "unlisted", "private"):
    PRIVACY = "unlisted"
CATEGORY_ID = os.environ.get("YOUTUBE_CATEGORY_ID") or "28"   # 28 = Science & Technology
NOTE = "画面均来自新闻来源页面的真实截图，旁白为合成声音；每条消息的原始链接见上。"
BASE_TAGS = ["AI", "人工智能", "大模型", "AI日报", "AI新闻", BRAND_ZH, PRODUCT_ZH]
# 公司 / 产品名当标签。不用 \b：中文标题里「OpenAI公开」没有词界，\b 会漏掉
TAG_RE = re.compile(r"(?<![A-Za-z])(OpenAI|Anthropic|Claude|Google|Gemini|DeepMind|Mistral|Meta|Llama|Nvidia|Microsoft|Apple|xAI|Grok|"
                    r"DeepSeek|Qwen|阿里|字节|腾讯|百度|Hugging Face|GitHub|Cursor|Perplexity)(?![A-Za-z])", re.I)


# ─────────────────────────────────────────────────────────
# 一次性本地授权：拿 refresh token
# ─────────────────────────────────────────────────────────
def run_auth():
    cid = os.environ.get("YOUTUBE_CLIENT_ID")
    csec = os.environ.get("YOUTUBE_CLIENT_SECRET")
    if not (cid and csec):
        print("请先设环境变量 YOUTUBE_CLIENT_ID 和 YOUTUBE_CLIENT_SECRET 再跑 --auth。", file=sys.stderr)
        print("（来自 Google Cloud → API 和服务 → 凭据 → OAuth 客户端 ID，类型选「桌面应用」。）", file=sys.stderr)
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
# 元数据
# ─────────────────────────────────────────────────────────
def plain(text):
    return re.sub(r"\s+", " ", re.sub(r"<[^>]+>", "", str(text or ""))).strip()


def _ts(sec):
    sec = int(round(max(sec or 0, 0)))
    return f"{sec // 60:02d}:{sec % 60:02d}"


def _clean(s, limit):
    """YouTube 不允许标题 / 简介里出现尖括号；顺手做长度上限。"""
    return str(s or "").replace("<", "（").replace(">", "）")[:limit]


def build_metadata(digest, video=None):
    """(title, description, tags)。video 是分镜表（可为 None，老用法只有 digest）。"""
    video = video or {}
    date_iso = digest.get("date") or video.get("date") or ""
    try:
        y, m, d = date_iso.split("-")
        date_disp = f"{int(m)}月{int(d)}日"
    except ValueError:
        date_disp = date_iso
    headline = plain(video.get("headline") or digest.get("headline") or "今日 AI")
    # 2026-11-05 起标题只说事：以前结尾「｜一手 AI 日报 11月4日」第二天就过时、也没人搜，长视频大多 1～7 次播放。
    # 日期和栏目名挪到简介第一行。
    title = _clean(headline, 100)

    parts = [f"{PRODUCT_ZH} · {date_disp}"] if date_disp else []
    take = plain(video.get("take") if video.get("take_approved") else "")
    if take:
        parts.append(f"我的判断：{take}")
    tldr = plain(digest.get("tldr"))
    if tldr and not take:
        parts.append(tldr)

    # 章节：片头偏移 + 每个章节卡的起点；YouTube 章节要求第一条是 00:00，且至少 3 条
    intro = float((video.get("video") or {}).get("intro_sec") or 0)
    chapters = []
    for s in video.get("shots") or []:
        if s.get("kind") == "chapter" and s.get("start") is not None and s.get("label"):
            chapters.append((intro + float(s["start"]), plain(s["label"])))
    if chapters:
        lines = ["00:00 开场"] + [f"{_ts(t)} {label}" for t, label in chapters]
        if video.get("shots") and video["shots"][-1].get("kind") == "outro" and video["shots"][-1].get("start") is not None:
            lines.append(f"{_ts(intro + float(video['shots'][-1]['start']))} 明天看什么")
        if len(lines) >= 3:
            parts.append("章节：\n" + "\n".join(lines))

    links = []
    for st in video.get("stories") or []:
        u = safe_url(st.get("url"))
        if u:
            links.append(f"· {plain(st.get('title'))}：{u}")
    if links:
        parts.append("本期来源：\n" + "\n".join(links))

    slug = date_iso + (f"_{digest.get('edition')}" if digest.get("edition") else "")
    base = (os.environ.get("SITE_BASE_URL") or "").rstrip("/")
    if base and date_iso:
        parts.append(f"📄 完整图文与全部原始链接：{base}/digests/digest_{slug}.html")
    parts.append(f"{BRAND_ZH} · {PRODUCT_ZH}。{NOTE}")
    description = _clean("\n\n".join(parts), 4900)

    tags, total = [], 0
    names = []
    for st in video.get("stories") or []:
        for m in TAG_RE.findall(plain(st.get("title"))):
            if m not in names:
                names.append(m)
    for t in BASE_TAGS + names:
        if total + len(t) + 1 > 480:        # 标签总长上限 500
            break
        if t and t not in tags:
            tags.append(t)
            total += len(t) + 1
    return title, description, tags


# ─────────────────────────────────────────────────────────
# 上传
# ─────────────────────────────────────────────────────────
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
    creds.refresh(Request())
    return creds


def request_body(title, description, tags):
    return {
        "snippet": {"title": title, "description": description, "tags": tags, "categoryId": CATEGORY_ID,
                    "defaultLanguage": "zh-Hans", "defaultAudioLanguage": "zh-Hans"},
        # containsSyntheticMedia：旁白是合成声音（YouTube 要求对仿真的 AI 生成内容做标注）
        "status": {"privacyStatus": PRIVACY, "selfDeclaredMadeForKids": False, "containsSyntheticMedia": True},
    }


def make_thumbnail(intro_png, dst, runner=subprocess.run, which=shutil.which):
    """片头标题卡（1920×1080 png）→ 1280×720 jpg。返回 jpg 路径；没有图 / 没有 ffmpeg / 失败 / 超 2 MB 都返回 None（不设缩略图）。
    质量先取 2（最清晰），超过 2 MB 再降到 5 重压一次；标题卡是黑底白字，通常只有一两百 KB。"""
    if not (intro_png and os.path.isfile(intro_png)):
        return None
    if not which("ffmpeg"):
        print("提示：没有 ffmpeg，缩略图跳过（YouTube 会自动抽帧）。", file=sys.stderr)
        return None
    for q in (2, 5):
        r = runner(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-i", intro_png,
                    "-vf", "scale=1280:720:flags=lanczos", "-frames:v", "1", "-q:v", str(q), dst],
                   capture_output=True, text=True, timeout=120)
        if getattr(r, "returncode", 1) != 0 or not os.path.isfile(dst):
            print(f"警告：缩略图没生成（{(getattr(r, 'stderr', '') or 'ffmpeg 失败')[-160:]}）。", file=sys.stderr)
            return None
        if os.path.getsize(dst) <= THUMB_MAX_BYTES:
            return dst
    print("警告：缩略图压不到 2 MB 以内，跳过。", file=sys.stderr)
    return None


def set_thumbnail(youtube, video_id, jpg, media_factory=None):
    """thumbnails().set。media_factory 便于测试注入；默认用 googleapiclient 的 MediaFileUpload。失败抛异常，由调用方降级成警告。"""
    if media_factory is None:
        from googleapiclient.http import MediaFileUpload
        media_factory = lambda p: MediaFileUpload(p, mimetype="image/jpeg")
    youtube.thumbnails().set(videoId=video_id, media_body=media_factory(jpg)).execute()


def upload(mp4_path, title, description, tags, thumb_jpg=None, client=None, media_factory=None):
    """上传并（有 thumb_jpg 时）设缩略图。返回 video id；没配凭证返回 None。
    client / media_factory 只给测试注入假执行器用；缩略图失败只打印警告，不影响已经上传成功的结果。"""
    youtube = client
    if youtube is None:
        creds = get_credentials()
        if creds is None:
            print("未配置 YOUTUBE_CLIENT_ID/SECRET/REFRESH_TOKEN → 跳过 YouTube 上传。"
                  "（一次性授权见 `python scripts/publish_youtube.py --auth`，详见 部署指南.md。）", file=sys.stderr)
            return None
        from googleapiclient.discovery import build
        youtube = build("youtube", "v3", credentials=creds, cache_discovery=False)
    if media_factory is None:
        from googleapiclient.http import MediaFileUpload
        media_factory = lambda p, **kw: MediaFileUpload(p, **kw)
    media = media_factory(mp4_path, mimetype="video/mp4", resumable=True, chunksize=8 * 1024 * 1024)
    req = youtube.videos().insert(part="snippet,status", body=request_body(title, description, tags), media_body=media)
    resp = None
    while resp is None:
        status, resp = req.next_chunk()
        if status:
            print(f"  上传中… {int(status.progress() * 100)}%")
    video_id = resp.get("id")
    if video_id and thumb_jpg:
        try:
            set_thumbnail(youtube, video_id, thumb_jpg, media_factory=lambda p: media_factory(p, mimetype="image/jpeg"))
            print("  缩略图 ✓（片头标题卡）")
        except Exception as e:
            print(f"警告：缩略图没设上（{str(e)[:160]}），视频已上传、YouTube 会自动抽帧。", file=sys.stderr)
    return video_id


def load_inputs(path):
    """给的是分镜表还是 digest？返回 (video 或 None, digest, mp4_path, video_path, digest_path)。"""
    with open(path, encoding="utf-8") as f:
        obj = json.load(f)
    if "shots" in obj:
        video, video_path = obj, path
        date_iso = obj.get("date", "")
        digest_path = os.path.join(DATA, f"digest_{date_iso}.json")
        digest = json.load(open(digest_path, encoding="utf-8")) if os.path.exists(digest_path) else {"date": date_iso}
        rel = (obj.get("video") or {}).get("file") or ""
        mp4 = os.path.join(ROOT, rel) if rel and not os.path.isabs(rel) else rel
    else:
        video, video_path, digest, digest_path = None, "", obj, path
        date_iso = obj.get("date", "")
        slug = date_iso + (f"_{obj.get('edition')}" if obj.get("edition") else "")
        mp4 = os.path.join(OUTPUT_BASE, "video", slug, f"{slug}.mp4")
    return video, digest, mp4, video_path, digest_path


def has_credentials():
    """三个凭证都配了才算；没配 = 作者还没授权，属于「跳过」，不是失败。"""
    return all(os.environ.get(k) for k in ("YOUTUBE_CLIENT_ID", "YOUTUBE_CLIENT_SECRET", "YOUTUBE_REFRESH_TOKEN"))


def _fail(e, what="YouTube 上传失败"):
    """失败：异常前 300 字进 stderr、GITHUB_OUTPUT 写 yt_ok=0（日播模式下工作流据此标红并发告警）。
    退出码仍是 0——这一步本来就不阻断发布，标红由工作流里专门那一步来做。"""
    msg = f"{type(e).__name__}: {e}"[:300]
    print(f"警告：{what}（{msg}），不影响已发布的日报。", file=sys.stderr)
    low = msg.lower()
    if "invalid_grant" in low or "expired" in low or "revoked" in low:
        print("  多半是 refresh token 被撤销 / 失效（改过 Google 密码、撤销过授权、或应用被改回「测试」状态）：本机重新跑 "
              "`python scripts/publish_youtube.py --auth` 拿新 token，更新 Secret YOUTUBE_REFRESH_TOKEN 后重跑这一期。", file=sys.stderr)
    _gh_output(yt_ok="0")


# ─────────────────────────────────────────────────────────
# 横屏长视频一周最多传几条（2026-11-05 起）
# ─────────────────────────────────────────────────────────
# 每天一条模板化的 AI 新闻长视频，YouTube 会当成批量生产的低质内容、少给推荐，还拖累整个频道（品牌路线图定过新闻视频每周 ≤ 3 条）。
# 成片照旧每天出（播客、网页、Shorts、国内竖屏都要用），只是 YouTube 横屏按周限额：本周（周一～周日，荷兰时间）已传满就不传；
# 没满时，当天最强那件事的选题分 ≥ LONG_MIN_SCORE 才传，或者剩下的天数刚好够把限额用完（保证每周有这么几条）。
# 不传时 yt_ok=held：Shorts、国内竖屏、B站照常，每日汇总写「本周已传 N 条」。
LONG_PER_WEEK = int(os.environ.get("YOUTUBE_LONG_PER_WEEK") or 3)
LONG_MIN_SCORE = int(os.environ.get("YOUTUBE_LONG_MIN_SCORE") or 7)


def _week_start(day):
    return day - datetime.timedelta(days=day.weekday())


def uploaded_this_week(data_dir, day):
    """本周（day 所在的周一～周日）已经传了 YouTube 横屏的期次日期（不含 day 本身）。"""
    start, out = _week_start(day), []
    for f in glob.glob(os.path.join(data_dir, "video_????-??-??.json")):
        d = os.path.basename(f)[6:16]
        try:
            dd = datetime.date.fromisoformat(d)
        except ValueError:
            continue
        if not (start <= dd < day):
            continue
        try:
            with open(f, encoding="utf-8") as fh:
                v = json.loads(fh.read(), strict=False)
        except (OSError, ValueError):
            continue
        if ((v.get("video") or {}).get("youtube") or {}).get("id"):
            out.append(d)
    return sorted(out)


def long_upload_decision(video, data_dir, day=None, per_week=None, min_score=None):
    """(要不要传, 原因)。per_week ≤ 0 = 不限（回到每天传）。"""
    import story_score
    per_week = LONG_PER_WEEK if per_week is None else per_week
    min_score = LONG_MIN_SCORE if min_score is None else min_score
    if per_week <= 0:
        return True, "不限条数"
    try:
        day = day or datetime.date.fromisoformat(str(video.get("date") or ""))
    except ValueError:
        return True, "分镜表没有日期，照传"
    done = uploaded_this_week(data_dir, day)
    left = per_week - len(done)
    if left <= 0:
        return False, f"本周已传 {len(done)} 条横屏（上限 {per_week}）"
    stories = [s for s in video.get("stories") or [] if isinstance(s, dict)]
    top = max((story_score.score(s)[0] for s in stories), default=0)
    days_left = 7 - day.weekday()                       # 含今天
    if top >= min_score:
        return True, f"今天最强的一件 {top} 分（≥ {min_score}），本周第 {len(done) + 1} 条"
    if days_left <= left:
        return True, f"本周还差 {left} 条、只剩 {days_left} 天，补上（最强的一件 {top} 分）"
    return False, f"今天最强的一件只有 {top} 分（< {min_score}），本周已传 {len(done)} 条，留给后面更强的日子"


def main():
    ap = argparse.ArgumentParser(description="把新闻视频上传到 YouTube")
    ap.add_argument("path", nargs="?", help="data/video_<date>.json（或 digest 路径）")
    ap.add_argument("--auth", action="store_true", help="一次性本地授权，打印 refresh token")
    ap.add_argument("--dry-run", action="store_true", help="只打印标题 / 简介 / 标签，不上传")
    args = ap.parse_args()
    if args.auth:
        run_auth()
        return
    path = args.path or os.environ.get("VIDEO_JSON") or ""
    if not (path and os.path.exists(path)):
        print(f"提示：找不到分镜表（{path}），没法上传 YouTube。", file=sys.stderr)
        _gh_output(yt_ok="0")
        return
    try:
        video, digest, mp4, video_path, digest_path = load_inputs(path)
        title, description, tags = build_metadata(digest, video)
    except Exception as e:                       # 分镜表坏了 / 读不了：也算失败，别让 yt_ok 空着
        _fail(e, "读分镜表 / 组元数据失败")
        return
    prev = ((video or {}).get("video") or {}).get("youtube") or {}
    if prev.get("id") and os.environ.get("YOUTUBE_REUPLOAD") != "1" and not args.dry_run:
        # 这期已经传过（重跑新闻视频补 Shorts / 播客时常见）：不再传一条重复的；确实要换成新成片，设 YOUTUBE_REUPLOAD=1
        print(f"这期已经上传过 YouTube：{prev.get('url')}，跳过（要重传设 YOUTUBE_REUPLOAD=1）。")
        _gh_output(yt_ok="1", youtube_url=prev.get("url", ""), youtube_id=prev["id"])
        return
    go, why = long_upload_decision(video or {}, os.path.dirname(os.path.abspath(video_path or path)))
    print(f"横屏长视频：{'传' if go else '这期不传'}——{why}")
    if not go and os.environ.get("YOUTUBE_REUPLOAD") != "1":
        if not args.dry_run and video_path and video:
            video.setdefault("video", {})["youtube_held"] = {"reason": why, "at": datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds")}
            try:
                with open(video_path, "w", encoding="utf-8") as f:
                    json.dump(video, f, ensure_ascii=False, indent=2)
            except OSError:
                pass
        _gh_output(yt_ok="held")
        return
    print(f"准备上传：{mp4}\n  标题：{title}\n  可见性：{PRIVACY}\n  标签：{' '.join(tags)}")
    if args.dry_run:
        print("\n" + description)
        return
    if not (mp4 and os.path.exists(mp4)):
        print(f"提示：找不到视频 {mp4}（第四步没出片），没法上传 YouTube。", file=sys.stderr)
        _gh_output(yt_ok="0")
        return
    if not has_credentials():
        print("未配置 YOUTUBE_CLIENT_ID/SECRET/REFRESH_TOKEN → 跳过 YouTube 上传。"
              "（一次性授权见 `python scripts/publish_youtube.py --auth`，详见 部署指南.md。）", file=sys.stderr)
        _gh_output(yt_ok="skipped")
        return
    # 缩略图：片头标题卡与 mp4 同目录（output/video/<date>/intro.png），缩成 1280×720 jpg 放在旁边
    thumb = make_thumbnail(os.path.join(os.path.dirname(mp4), "intro.png"), os.path.join(os.path.dirname(mp4), THUMB_NAME))
    try:
        video_id = upload(mp4, title, description, tags, thumb_jpg=thumb)
    except Exception as e:
        _fail(e)
        return
    if not video_id:
        _fail(RuntimeError("YouTube 没有返回视频 id"))
        return
    url = f"https://youtu.be/{video_id}"
    print(f"✅ 已上传 YouTube（{PRIVACY}）：{url}")
    rec = {"id": video_id, "url": url, "privacy": PRIVACY}
    for p, obj, key in ((video_path, video, "video"), (digest_path, digest, None)):
        if not (p and obj):
            continue
        if key:
            obj.setdefault(key, {})["youtube"] = rec
        else:
            obj["youtube"] = rec
        try:
            with open(p, "w", encoding="utf-8") as f:
                json.dump(obj, f, ensure_ascii=False, indent=2)
        except OSError:
            pass
    _gh_output(yt_ok="1", youtube_url=url, youtube_id=video_id)


def _gh_output(**kv):
    gh_out = os.environ.get("GITHUB_OUTPUT")
    if not gh_out:
        return
    with open(gh_out, "a", encoding="utf-8") as f:
        for k, v in kv.items():
            f.write(f"{k}={v}\n")


if __name__ == "__main__":
    main()
