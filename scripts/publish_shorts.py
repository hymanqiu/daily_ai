#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
一手 AI 日报 · 竖屏 Shorts 自动上传（data/video_<date>.json → 每件事一条 YouTube Shorts）
══════════════════════════════════════════════════════════════════════════
日播横屏传完 YouTube 之后跑（news-video.yml 的 shorts job）：
  0. 挑出的件已经有精修版（build_short.py 的 short/ / short_extra/ NeuronX 版，2026-11-05 起同一个 job 里先出）→ 直接传精修版，
     标题用精修版的抖音标题；精修版复制成 vertical/<date>_sN_shorts.mp4，B站竖屏复用。没有精修版的件才走下面第 1 步；
  1. 用素材包按件出竖屏（build_vertical_video.build，brand=neuronx：顶部写 NeuronX · 一手 AI 日报，
     和小红书版的「AI晨读」分开，文件名 <date>_sN_shorts.mp4）；
  2. 按选题分（story_score.shorts_picks，2026-11-04 起）取够分的最多 SHORTS_MAX 件（默认 2；都不够分也保底 1 件）——
     以前按日报顺序取前 4 件，一半是没人看的小众新闻，拉低整个频道的平均播放；
     超过 SHORTS_MAX_SEC（180 秒，Shorts 上限）的跳过并警告——传上去也只会是普通视频；
  3. 逐条上传（隐私同 YOUTUBE_PRIVACY），记录写回分镜表 video.shorts[<story id>]。
     重跑时已传过的件跳过，不会重复上传、也不浪费配额。

GITHUB_OUTPUT：shorts_ok=1（要传的都传上了，或都已传过）/ 0（有一条失败）/ skipped（没配凭证）。退出码恒为 0，
标红由工作流里专门那一步做（和 publish_youtube.py 一致）。

用法：
  python scripts/publish_shorts.py data/video_2026-10-24.json
  python scripts/publish_shorts.py data/video_2026-10-24.json --dry-run     # 只出竖屏 + 打印元数据，不上传
"""

import os
import re
import sys
import json
import shutil
import argparse

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE)
import publish_youtube as YT  # noqa: E402
import story_score  # noqa: E402
from brand import BRAND_ZH, PRODUCT_ZH  # noqa: E402
from safe_url import safe_url  # noqa: E402

SHORTS_MAX = int(os.environ.get("SHORTS_MAX") or 2)
SHORTS_MAX_SEC = 180
SUBSCRIBE_CTA = "🔔 订阅频道：每天一条 AI 圈大事，30 秒讲清楚，不水。"
_SENT_RE = re.compile(r"[^。！？!?]+[。！？!?]?")


def stories_to_post(sl, limit=SHORTS_MAX):
    """按选题分挑出的 limit 件里还没传过的 story id（重跑不重传；打分只看分镜表，重跑挑出的还是同几件）。"""
    done = ((sl.get("video") or {}).get("shorts") or {})
    ids = story_score.shorts_picks(sl, limit)
    return [sid for sid in ids if sid not in done]


def shorts_metadata(sl, digest, sid, hook_title=""):
    """(title, description, tags)。标题：有精修版就用它的抖音标题（hook_title，更抓人），否则用这件事在日报里的完整标题
    （YouTube 上限 100 字）；简介 = 摘要前两句 + 原文 + 整期链接。"""
    story = next((s for s in sl.get("stories") or [] if s.get("id") == sid), {})
    items = {it.get("url"): it for t in digest.get("themes") or [] if isinstance(t, dict)
             for it in t.get("items") or [] if isinstance(it, dict)}
    it = items.get(story.get("url")) or {}
    title = YT.plain(hook_title or it.get("title") or story.get("title") or sl.get("headline") or "今日 AI")
    title = YT._clean(f"{title} #Shorts", 100)
    parts = []
    sents = [x.strip() for x in _SENT_RE.findall(YT.plain(it.get("summary"))) if x.strip()][:2]
    if sents:
        parts.append("".join(sents))
    # 订阅引导放在摘要后第一位（2026-11-09 后台数据：28 天 7806 次观看只换来 7 个订阅，观众 99.7% 是新观众、没人回头）
    parts.append(SUBSCRIBE_CTA)
    u = safe_url(story.get("url"))
    if u:
        parts.append(f"原文：{u}")
    date_iso = sl.get("date") or digest.get("date") or ""
    slug = date_iso + (f"_{sl['edition']}" if sl.get("edition") else "")
    base = (os.environ.get("SITE_BASE_URL") or "").rstrip("/")
    if base and date_iso:
        parts.append(f"📄 这一期完整图文：{base}/digests/digest_{slug}.html")
    yt = ((sl.get("video") or {}).get("youtube") or {}).get("url")
    if yt:
        parts.append(f"▶ 今天的完整日播：{yt}")
    parts.append(f"{BRAND_ZH} · {PRODUCT_ZH}。{YT.NOTE}")
    description = YT._clean("\n\n".join(parts), 4900)
    tags = ["Shorts"] + [t for t in YT.BASE_TAGS]
    for m in YT.TAG_RE.findall(title):
        if m not in tags:
            tags.append(m)
    return title, description, tags


def save(sl, path):
    with open(path, "w", encoding="utf-8") as f:
        json.dump(sl, f, ensure_ascii=False, indent=2)


def main():
    ap = argparse.ArgumentParser(description="竖屏 Shorts：每件事一条传 YouTube")
    ap.add_argument("path", help="data/video_<date>.json")
    ap.add_argument("--shots-dir", help="素材包目录（默认 output/video/<date>/）")
    ap.add_argument("--dry-run", action="store_true", help="只出竖屏 + 打印元数据，不上传")
    args = ap.parse_args()
    import build_vertical_video as BV

    with open(args.path, encoding="utf-8") as f:
        sl = json.load(f)
    date_iso = sl.get("date", "")
    digest_path = os.path.join(YT.DATA, f"digest_{date_iso}.json")
    digest = json.load(open(digest_path, encoding="utf-8")) if os.path.exists(digest_path) else {"date": date_iso}

    todo = stories_to_post(sl)
    if not todo:
        print("Shorts：挑出的几件都已传过（或分镜表没有 stories），跳过。")
        YT._gh_output(shorts_ok="1")
        return
    if not args.dry_run and not YT.has_credentials():
        print("未配置 YOUTUBE_CLIENT_ID/SECRET/REFRESH_TOKEN → 跳过 Shorts。", file=sys.stderr)
        YT._gh_output(shorts_ok="skipped")
        return

    slug = date_iso + (f"_{sl['edition']}" if sl.get("edition") else "")
    shots_dir = os.path.abspath(args.shots_dir or os.path.join(BV.V.OUTPUT_BASE, "video", slug))
    import build_short as BS
    vdir = os.path.join(shots_dir, "vertical")
    pol = {sid: BS.polished(sl, shots_dir, sid) for sid in todo}
    pol = {k: v for k, v in pol.items() if v}
    for sid, p in pol.items():                  # 精修版复制成切片版的文件名：后面 B站竖屏直接复用这一份
        os.makedirs(vdir, exist_ok=True)
        shutil.copyfile(p["video"], os.path.join(vdir, f"{slug}_{sid}_shorts.mp4"))
        print(f"Shorts {sid}：用精修版（{os.path.relpath(p['video'], shots_dir)}）")
    rest = [sid for sid in todo if sid not in pol]
    try:
        cut = dict(zip(rest, BV.build(sl, shots_dir, vdir, stories=rest, brand="neuronx"))) if rest else {}
    except Exception as e:
        YT._fail(e, "竖屏没出成")
        YT._gh_output(shorts_ok="0")
        return

    ok = True
    for sid in todo:
        mp4 = os.path.join(vdir, f"{slug}_{sid}_shorts.mp4") if sid in pol else cut.get(sid)
        if not mp4:
            continue
        dur = BV.V.probe(mp4)
        title, description, tags = shorts_metadata(sl, digest, sid, (pol.get(sid) or {}).get("title", ""))
        print(f"\nShorts {sid}：{os.path.relpath(mp4, ROOT)} · {dur}s\n  标题：{title}\n  可见性：{YT.PRIVACY}")
        if dur and dur > SHORTS_MAX_SEC:
            print(f"警告：{sid} 有 {dur:.0f} 秒，超过 Shorts 上限 {SHORTS_MAX_SEC} 秒，不传。", file=sys.stderr)
            continue
        if args.dry_run:
            print(description)
            continue
        try:
            video_id = YT.upload(mp4, title, description, tags)
        except Exception as e:
            YT._fail(e, f"Shorts {sid} 上传失败")
            ok = False
            continue
        if not video_id:
            print(f"警告：Shorts {sid} 没有返回视频 id。", file=sys.stderr)
            ok = False
            continue
        url = f"https://youtube.com/shorts/{video_id}"
        print(f"✅ Shorts {sid} 已上传（{YT.PRIVACY}）：{url}")
        sl.setdefault("video", {}).setdefault("shorts", {})[sid] = {"id": video_id, "url": url, "privacy": YT.PRIVACY}
        save(sl, args.path)                    # 每传一条就写回：后面那条失败、重跑时这条也不会重传
    if not args.dry_run:
        YT._gh_output(shorts_ok="1" if ok else "0")


if __name__ == "__main__":
    main()
