#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
一手 AI 日报 · 日播播客源（site/podcast.xml）
══════════════════════════════════════════════════════════════════════════
把新闻视频流水线已经出好的旁白（output/video/<date>/narration.mp3）变成一期播客：

  1. 转成适合听的 mp3（单声道 64 kbps，约 4~5 MB / 8~10 分钟）→ site/audio/daily_<date>.mp3
  2. 把这一期登记进 data/podcast_episodes.json（同一天重跑只替换，不重复）
  3. 重写 site/podcast.xml（RSS 2.0 + iTunes 标签，最近 60 期）；超出的旧 mp3 从 site/audio/ 里删掉
  4. 回填 digest 的 podcast.audio / duration，网页上就出播放器和「🎧 有音频」标记（build_site.py 读它）

在 Apple Podcasts / 小宇宙 / Overcast / Pocket Casts 里用「通过 URL 添加节目」订阅 <站点>/podcast.xml。
不调模型、不联网（ffmpeg 本地转码）。没有 narration.mp3 / 没有 ffmpeg → 跳过，exit 0，不影响别的步骤。

用法：
  python scripts/build_podcast_feed.py --date 2026-10-15
  python scripts/build_podcast_feed.py --date 2026-10-15 --audio output/video/2026-10-15/narration.mp3
环境变量：SITE_BASE_URL（默认 https://<DOMAIN>）、SITE_DIR、DAILY_AI_DATA_DIR、PODCAST_OWNER_EMAIL（<itunes:owner> 的邮箱，
没设就不写 owner）、SUBSCRIBE_URL（简介末尾的订阅入口，没设用站内 subscribe.html）、PODCAST_STATS_PREFIX（下载统计前缀，默认 OP3，空 / off 关掉）；GITHUB_OUTPUT 里写 podcast_ok。封面 site/podcast_cover.png 由 build_brand_assets.py 出、已提交，缺了才补。
"""

import os
import re
import sys
import json
import uuid
import shutil
import argparse
import datetime
import subprocess
import email.utils
import xml.sax.saxutils as su

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE)
from brand import BRAND_ZH, PRODUCT_ZH, BLURB_ZH, DOMAIN  # noqa: E402

DATA = os.environ.get("DAILY_AI_DATA_DIR") or os.path.join(ROOT, "data")
SITE_DIR = os.path.abspath(os.environ.get("SITE_DIR") or os.path.join(ROOT, "site"))
OUTPUT_BASE = os.path.abspath(os.environ.get("VIDEO_OUTPUT_DIR") or os.path.join(ROOT, "output"))
INDEX_NAME = "podcast_episodes.json"
FEED_NAME = "podcast.xml"
COVER_NAME = "podcast_cover.png"
KEEP = 60                                   # 订阅源里保留最近多少期日播（也是 site/audio 里 daily_*.mp3 的上限）
HOST_KEEP = 200                             # 真人主持单集（kind=host，add_host_episode.py 加的）单独计数，不被日播挤掉
AI_VOICE_NOTE = "本期语音为 AI 合成。"
BITRATE = "64k"
EP_FILE_RE = re.compile(r"^daily_(\d{4}-\d{2}-\d{2})\.mp3$")


def base_url():
    return (os.environ.get("SITE_BASE_URL") or f"https://{DOMAIN}").rstrip("/")


def hms(sec):
    sec = int(round(sec or 0))
    return f"{sec // 3600:02d}:{sec % 3600 // 60:02d}:{sec % 60:02d}"


def rfc822(date_iso, kind="daily"):
    """日报是北京时间傍晚出的：pubDate 取当天 18:30 +0800，播客 App 里按发布日期排序。
    主持单集取 20:00，同一天和日播并存时排在日播前面（pubDate 相同的话 App 里顺序不定）。"""
    y, m, d = (int(x) for x in date_iso.split("-"))
    tz = datetime.timezone(datetime.timedelta(hours=8))
    hh, mm = (18, 30) if kind == "daily" else (20, 0)
    return email.utils.format_datetime(datetime.datetime(y, m, d, hh, mm, tzinfo=tz))


_XML_BAD = re.compile("[\x00-\x08\x0b\x0c\x0e-\x1f\ufffe\uffff]")


def xml_text(s):
    """转义并去掉 XML 1.0 不允许的控制字符——主持单集的简介是手写 / 从文档里粘来的，一个 \\x0b 就能让整个订阅源解析失败。"""
    return su.escape(_XML_BAD.sub("", str(s)))


def probe_duration(path):
    try:
        out = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration",
                              "-of", "default=noprint_wrappers=1:nokey=1", path],
                             capture_output=True, text=True, check=True, timeout=60)
        return round(float(out.stdout.strip()), 1)
    except Exception:
        return None


def encode_mp3(src, dst, runner=subprocess.run):
    """旁白 → 单声道 64 kbps mp3（人声够用，一期 4~5 MB）。失败抛 RuntimeError。"""
    os.makedirs(os.path.dirname(dst), exist_ok=True)
    tmp = dst + ".part.mp3"
    r = runner(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-i", src, "-vn", "-ac", "1", "-ar", "44100",
                "-c:a", "libmp3lame", "-b:a", BITRATE, tmp], capture_output=True, text=True, timeout=600)
    if r.returncode != 0 or not os.path.exists(tmp):
        raise RuntimeError((getattr(r, "stderr", "") or "ffmpeg 失败")[-300:])
    os.replace(tmp, dst)
    return os.path.getsize(dst)


# ─────────────────────────────────────────────────────────
# 期次索引与 RSS
# ─────────────────────────────────────────────────────────
def load_index(path):
    try:
        with open(path, encoding="utf-8") as f:
            idx = json.load(f)
        if isinstance(idx, dict) and isinstance(idx.get("episodes"), list):
            return idx
    except (OSError, ValueError):
        pass
    return {"episodes": []}


def ep_kind(e):
    return e.get("kind") or "daily"


def add_episode(idx, ep):
    """同一天同类型只留一条（重跑替换）；按日期从新到旧；日播只保留最近 KEEP 期、主持单集最多 HOST_KEEP 期，
    互不挤占。返回被挤掉的期次（用来删旧 mp3）。"""
    kind = ep_kind(ep)
    eps = [e for e in idx["episodes"] if not (e.get("date") == ep["date"] and ep_kind(e) == kind)] + [ep]
    eps.sort(key=lambda e: e["date"], reverse=True)
    daily = [e for e in eps if ep_kind(e) == "daily"]
    host = [e for e in eps if ep_kind(e) != "daily"]
    dropped = daily[KEEP:] + host[HOST_KEEP:]
    keep = {id(e) for e in daily[:KEEP] + host[:HOST_KEEP]}
    idx["episodes"] = [e for e in eps if id(e) in keep]
    return dropped


def subscribe_link(base=None):
    """订阅入口：环境变量 SUBSCRIBE_URL（托管表单页），没设就用站内订阅页 subscribe.html（build_site.py 出的）。
    base：站点地址，不给就取 SITE_BASE_URL / 品牌域名（编辑台没有 CI 的环境变量，自己传）。"""
    u = (os.environ.get("SUBSCRIBE_URL") or "").strip()
    return u if re.match(r"^https?://", u, re.I) else f"{(base or base_url()).rstrip('/')}/subscribe.html"


def describe(digest, video, page_url="", subscribe_url=""):
    """节目简介：速览 + 今天讲的几件事（来自分镜表的 stories）+ 全文 / 订阅链接。纯文本。
    旁白结尾固定说「全文和订阅入口在简介里」（build_shotlist.CTA），播客这边靠这两行链接兑现；播客 App 会把网址变成可点的链接。"""
    parts = []
    tldr = re.sub(r"<[^>]+>", "", str(digest.get("tldr") or "")).strip()
    if tldr:
        parts.append(tldr)
    titles = [str(s.get("title") or "").strip() for s in (video or {}).get("stories") or []]
    titles = [t for t in titles if t]
    if titles:
        parts.append("今天讲的几件事：" + "；".join(f"{i}. {t}" for i, t in enumerate(titles, 1)))
    links = [f"全文：{page_url}"] if page_url else []
    if subscribe_url:
        links.append(f"订阅邮件版：{subscribe_url}")
    if links:
        parts.append("\n".join(links))
    if parts:
        parts.append(AI_VOICE_NOTE)
    return "\n\n".join(parts)


# 下载量统计：给单集的音频地址加一个 OP3（Open Podcast Prefix Project，op3.dev，免费开源）的前缀。
# 听众的播客 App 先访问 op3.dev 记一次下载，再被跳转到我们自己的 mp3，所以 Spotify / Apple / 小宇宙 / 其他 App 的下载都算得到，
# 统计页是 op3.dev/show/<节目 guid>。PODCAST_STATS_PREFIX 设成空字符串（或 off）就不加前缀。OP3 的前缀写法是去掉 https:// 的原地址。
STATS_PREFIX = "https://op3.dev/e/"
PODCAST_NS = uuid.UUID("ead4c236-bf58-58c6-a2c6-a6b28d128cb6")          # 播客命名空间规范里写死的 UUID


def stats_prefix():
    v = os.environ.get("PODCAST_STATS_PREFIX")
    if v is None:
        return STATS_PREFIX
    v = v.strip()
    return "" if v.lower() in ("", "off", "none", "0") else v


def enclosure_url(url, prefix=None):
    """音频的对外地址：https 的原地址前面加统计前缀（去掉 https://）；http 的、没设前缀的原样返回。"""
    prefix = stats_prefix() if prefix is None else prefix
    if prefix and url.startswith("https://"):
        return prefix + url[len("https://"):]
    return url


def podcast_guid(base):
    """<podcast:guid>：按播客命名空间规范，由订阅源地址（去掉 scheme 和结尾斜杠）算出的固定 UUID。
    OP3 / Podcast Index 靠它认出这是同一档节目，订阅源搬家后也不变。"""
    feed = re.sub(r"^https?://", "", f"{base}/{FEED_NAME}").rstrip("/")
    return str(uuid.uuid5(PODCAST_NS, feed))


def build_feed(idx, base, owner_email=None, prefix=None):
    """RSS 2.0 + iTunes 标签。所有文本转义；enclosure 用站点绝对地址（默认前面加 OP3 统计前缀，见 enclosure_url）。
    owner_email：<itunes:owner> 的邮箱，不给就读 PODCAST_OWNER_EMAIL（编辑台从 .env 读了传进来）。
    prefix：统计前缀，不给就读 PODCAST_STATS_PREFIX（默认 OP3）；传 "" 表示不加。"""
    q = xml_text
    now = email.utils.format_datetime(datetime.datetime.now(datetime.timezone.utc))
    out = ['<?xml version="1.0" encoding="UTF-8"?>',
           '<rss version="2.0" xmlns:itunes="http://www.itunes.com/dtds/podcast-1.0.dtd" '
           'xmlns:atom="http://www.w3.org/2005/Atom" xmlns:podcast="https://podcastindex.org/namespace/1.0">', "<channel>",
           f"<title>{q(BRAND_ZH + ' · ' + PRODUCT_ZH)}</title>",
           f"<link>{q(base)}</link>",
           f'<atom:link href="{q(base + "/" + FEED_NAME)}" rel="self" type="application/rss+xml"/>',
           "<language>zh-CN</language>",
           f"<podcast:guid>{podcast_guid(base)}</podcast:guid>",
           f"<description>{q(BLURB_ZH)}</description>",
           f"<lastBuildDate>{now}</lastBuildDate>",
           f"<itunes:author>{q(BRAND_ZH)}</itunes:author>",
           f"<itunes:summary>{q(BLURB_ZH)}</itunes:summary>",
           "<itunes:explicit>false</itunes:explicit>",
           "<itunes:type>episodic</itunes:type>",
           '<itunes:category text="Technology"/>',
           f'<itunes:image href="{q(base + "/" + COVER_NAME)}"/>',
           "<image>"
           f"<url>{q(base + '/' + COVER_NAME)}</url><title>{q(PRODUCT_ZH)}</title><link>{q(base)}</link></image>"]
    # <itunes:owner>：Apple Podcasts 用它联系节目主（审核 / 认领用，不公开展示）。名字取品牌名，邮箱读 PODCAST_OWNER_EMAIL；
    # 邮箱没设就整个不写——Apple 要求 owner 里必须有 email，只写名字反而会被校验器标为不合格。
    owner_email = (os.environ.get("PODCAST_OWNER_EMAIL") if owner_email is None else owner_email) or ""
    owner_email = owner_email.strip()
    if owner_email:
        out.append(f"<itunes:owner><itunes:name>{q(BRAND_ZH)}</itunes:name><itunes:email>{q(owner_email)}</itunes:email></itunes:owner>")
    for e in idx["episodes"]:
        url = f"{base}/audio/{e['audio']}"
        link = f"{base}/{e['page']}" if e.get("page") else base
        out += ["<item>",
                f"<title>{q(e['title'])}</title>",
                f"<description>{q(e.get('description') or e['title'])}</description>",
                f"<link>{q(link)}</link>",
                f'<guid isPermaLink="false">{q(e["audio"])}</guid>',
                f"<pubDate>{rfc822(e['date'], ep_kind(e))}</pubDate>",
                f'<enclosure url="{q(enclosure_url(url, prefix))}" length="{int(e.get("bytes") or 0)}" type="audio/mpeg"/>',
                f"<itunes:duration>{hms(e.get('duration_sec'))}</itunes:duration>",
                "<itunes:explicit>false</itunes:explicit>",
                "</item>"]
    out += ["</channel>", "</rss>"]
    return "\n".join(out) + "\n"


def prune_audio(audio_dir, keep_files):
    """删掉不在保留名单里的 daily_*.mp3（June 的 digest_*.mp3 不碰）。返回删掉的文件名。"""
    gone = []
    try:
        names = os.listdir(audio_dir)
    except OSError:
        return gone
    for n in names:
        if EP_FILE_RE.match(n) and n not in keep_files:
            try:
                os.remove(os.path.join(audio_dir, n))
                gone.append(n)
            except OSError:
                pass
    return gone


BRAND_COVER = os.path.join(ROOT, "assets", "brand", "podcast_cover_1400.png")   # build_brand_assets.py 出的正式封面


def make_cover(path, runner=subprocess.run):
    """播客封面 1400×1400。已有就不动（site/podcast_cover.png 已提交进仓库，正常情况下这里什么都不做）；
    缺了就先拷 assets/brand/ 里的正式封面，再没有才用 ffmpeg 画一张黑底 + 居中 NeuronX 图标的应急版。失败只提示，RSS 仍可用。"""
    if os.path.exists(path):
        return True
    icon = os.path.join(ROOT, "assets", "neuronx_icon_512.png")
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        if os.path.isfile(BRAND_COVER):
            shutil.copyfile(BRAND_COVER, path)
            return True
        r = runner(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-f", "lavfi", "-i", "color=c=black:s=1400x1400",
                    "-i", icon, "-filter_complex", "[1:v]scale=820:820:flags=lanczos[i];[0:v][i]overlay=290:290",
                    "-frames:v", "1", path], capture_output=True, text=True, timeout=120)
        if r.returncode == 0 and os.path.exists(path):
            return True
        raise RuntimeError((r.stderr or "")[-120:])
    except Exception as e:
        print(f"提示：播客封面没生成（{str(e)[:100]}）；订阅源仍可用，App 里会没有封面。", file=sys.stderr)
        return False


def write_feed(idx, site_dir=None):
    """按索引重写 site/podcast.xml 并补封面（日播和主持单集共用）。"""
    site_dir = site_dir or SITE_DIR
    make_cover(os.path.join(site_dir, COVER_NAME))
    with open(os.path.join(site_dir, FEED_NAME), "w", encoding="utf-8") as f:
        f.write(build_feed(idx, base_url()))


def save_index(idx, path):
    with open(path, "w", encoding="utf-8") as f:
        json.dump(idx, f, ensure_ascii=False, indent=2)
        f.write("\n")


def _emit(ok):
    gh = os.environ.get("GITHUB_OUTPUT")
    if gh:
        with open(gh, "a", encoding="utf-8") as f:
            f.write(f"podcast_ok={'1' if ok else '0'}\n")


def run(date, audio_src=None, runner=subprocess.run, log=print):
    """返回 episode 字典；条件不满足返回 None（调用方 exit 0）。"""
    digest_path = os.path.join(DATA, f"digest_{date}.json")
    if not os.path.isfile(digest_path):
        log(f"提示：找不到 {digest_path}，跳过播客。")
        return None
    with open(digest_path, encoding="utf-8") as f:
        digest = json.load(f)
    video = {}
    vp = os.path.join(DATA, f"video_{date}.json")
    if os.path.isfile(vp):
        try:
            with open(vp, encoding="utf-8") as f:
                video = json.load(f)
        except ValueError:
            video = {}
    src = audio_src or os.path.join(OUTPUT_BASE, "video", date, "narration.mp3")
    if not os.path.isfile(src):
        log(f"提示：没有旁白音频 {src}，跳过播客。")
        return None
    audio_dir = os.path.join(SITE_DIR, "audio")
    name = f"daily_{date}.mp3"
    size = encode_mp3(src, os.path.join(audio_dir, name), runner)
    dur = probe_duration(os.path.join(audio_dir, name)) or float((video.get("audio") or {}).get("duration_sec") or 0)
    slug = date
    ep = {"date": date, "title": re.sub(r"<[^>]+>", "", str(digest.get("headline") or f"{PRODUCT_ZH} {date}")).strip(),
          "description": describe(digest, video, page_url=f"{base_url()}/digests/digest_{slug}.html", subscribe_url=subscribe_link()),
          "audio": name, "bytes": size, "duration_sec": dur,
          "page": f"digests/digest_{slug}.html"}
    idx_path = os.path.join(DATA, INDEX_NAME)
    idx = load_index(idx_path)
    dropped = add_episode(idx, ep)
    save_index(idx, idx_path)
    write_feed(idx)
    prune_audio(audio_dir, {e["audio"] for e in idx["episodes"]})
    # 网页：给这一期回填播放器要用的字段（build_site.py 读 podcast.audio / duration_hms）
    pod = digest.setdefault("podcast", {})
    pod.update({"audio": name, "duration_sec": dur, "duration_hms": hms(dur)})
    with open(digest_path, "w", encoding="utf-8") as f:
        json.dump(digest, f, ensure_ascii=False, indent=2)
        f.write("\n")
    log(f"播客 ✓ {name} · {hms(dur)} · {size / 1e6:.1f} MB · 订阅源 {len(idx['episodes'])} 期 → {FEED_NAME}"
        + (f" · 挤掉 {len(dropped)} 期旧音频" if dropped else ""))
    return ep


def main():
    ap = argparse.ArgumentParser(description="旁白 mp3 → 播客订阅源")
    ap.add_argument("--date", required=True)
    ap.add_argument("--audio", help="旁白文件（默认 output/video/<date>/narration.mp3）")
    args = ap.parse_args()
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", args.date):
        print("错误：--date 要 YYYY-MM-DD", file=sys.stderr)
        sys.exit(2)
    if not shutil.which("ffmpeg"):
        print("提示：没有 ffmpeg，跳过播客。", file=sys.stderr)
        _emit(False)
        sys.exit(0)
    try:
        ep = run(args.date, args.audio)
    except Exception as e:
        print(f"提示：播客生成失败（{str(e)[:200]}），不影响视频与发布。", file=sys.stderr)
        _emit(False)
        sys.exit(0)
    _emit(ep is not None)


if __name__ == "__main__":
    main()
