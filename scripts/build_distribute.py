#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
一手 AI 日报 · 分发包（本机：output/video/<date>/ 的成片 + 竖屏 → output/distribute/<date>/）
══════════════════════════════════════════════════════════════════════════
国内平台大多没有个人能用的发布接口（视频号、小红书没有；抖音、B站要申请），一期要发好几个平台时，
每个平台的标题字数、话题个数、能不能放链接都不一样。这里把一期要发的东西收进一个文件夹，
拖进蚁小二 / 易媒助手这类一键分发工具，或者手动逐个平台发：

  output/distribute/<date>/
    00_先看我.txt          哪个文件发哪个平台、发布前要勾的声明、这期缺什么
    横屏_整期.mp4 / 横屏_字幕.srt / 横屏_封面.png      → B站、视频号
    竖屏_s1_<标题>.mp4 …                               → 抖音、小红书、视频号（每件事一条）
    B站.txt / 视频号.txt / 抖音.txt / 小红书.txt       每个平台一份写好的标题 / 简介 / 话题，按平台上限截好
    manifest.json          同样的内容给程序用（以后接 MultiPost 之类的工具）

视频文件是硬链接（不多占空间；跨磁盘才复制）。文案只用日报和分镜里已有的文字：
  · B站（横屏整期）：标题、简介 = YouTube 那套（publish_youtube.build_metadata：章节时间戳 + 来源链接 + 合成声音声明），
    标题截到 80 字、简介 2000 字、标签最多 10 个；B站简介里放链接问题不大。
  · 视频号：整期一条（横屏）+ 每件事一条（竖屏）。短标题 6～16 字；正文不放链接（点不了，还可能限流）。
  · 抖音 / 小红书（竖屏单件）：正文 = 编辑台竖屏区块那份发布文案（build_vertical_video.post_texts）；
    抖音标题 30 字以内（用完整标题），小红书 20 字（超了截短并提示你改）；抖音话题最多 5 个。
重跑只改有变化的文件（文件夹开着也不会闪），不在这期里的旧文件会删掉——别把自己的文件放进这个目录
（. 开头的不动：访达的 .DS_Store）。同一期同时只做一份（文件锁 output/distribute/.<date>.lock：编辑台按钮、
出竖屏的线程、每小时的 pull_videos.py 可能撞在一起）。视频是硬链接：别在这个文件夹里原地改视频（会连 output/video/ 里的一起改）；
删 output/video/ 腾地方时，这里的同名视频也要删，空间才会真的空出来。

谁来调用：
  · 每小时的 pull_videos.py 拉完片顺手更新最近几期；
  · 编辑台「视频」标签 →「分发包」→「生成并在访达里打开」；出完竖屏也会自动更新一次；
  · 命令行（下面）。

用法：
  python scripts/build_distribute.py --date 2026-10-28            # 线上（origin/main）的日报 + 分镜表 → 分发包
  python scripts/build_distribute.py --date 2026-10-28 --open     # 做完在访达里打开（macOS）
"""

import os
import re
import sys
import json
import time
import fcntl
import shutil
import argparse
import subprocess
import threading

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import desk_issues as DI  # noqa: E402
import build_vertical_video as VV  # noqa: E402
import build_xhs as BX  # noqa: E402
import publish_youtube as YT  # noqa: E402
from brand import SHORT_OUTRO_ZH  # noqa: E402

BILI_TITLE_MAX, BILI_DESC_MAX, BILI_TAGS_MAX, BILI_TAG_LEN = 80, 2000, 10, 20
CHANNELS_SHORT_MIN, CHANNELS_SHORT_MAX, CHANNELS_DESC_MAX = 6, 16, 1000
DOUYIN_TITLE_MAX, DOUYIN_TAGS_MAX = 30, 5
EPISODE_TAGS = ["AI", "人工智能", "AI日报", "科技资讯"]
MANIFEST = "manifest.json"
README = "00_先看我.txt"
TMP_STALE_SEC = 600                           # 比这还旧的 .xxx.tmp 是上次中途挂掉留下的，清掉
_BAD_NAME = re.compile(r'[\\/:*?"<>|\s]+')

PLATFORM_FILES = {"bilibili": "B站.txt", "channels": "视频号.txt", "douyin": "抖音.txt", "xiaohongshu": "小红书.txt"}
UPLOAD_PAGES = {
    "bilibili": "member.bilibili.com（创作中心 → 投稿）",
    "channels": "channels.weixin.qq.com（视频号助手）或手机 App",
    "douyin": "creator.douyin.com（创作者中心）",
    "xiaohongshu": "creator.xiaohongshu.com（创作服务平台）",
}
AI_NOTICE = {
    "bilibili": "创作声明勾「内容含 AI 生成」（配音是合成声音）",
    "channels": "勾「内容由 AI 生成」声明（配音是合成声音）",
    "douyin": "勾「内容由 AI 生成」声明（配音是合成声音）",
    "xiaohongshu": "勾「AI 合成内容」声明（配音是合成声音）",
}


def out_dir(date):
    return os.path.join(DI.repo(), "output", "distribute", DI.check_date(date))


def _safe(name, limit=24):
    """文件名里的标题：去掉路径 / 空白等不能进文件名的字符，截到 limit 字。"""
    return _BAD_NAME.sub("", str(name or ""))[:limit] or "untitled"


def _tags_line(tags):
    return " ".join("#" + t for t in tags)


def _no_links(text):
    """整句去掉带链接 / 域名 / 微信号的句子（同竖屏文案的规则）。"""
    keep = [s for s in VV._sentences(text) if not VV._LINK_RE.search(s)]
    return "".join(keep)


def _short_title(text):
    """视频号短标题：6～16 字。太短 → 空（让作者自己写），太长 → 截短。"""
    t = VV.cut_title(re.sub(r"\s+", "", text or ""), CHANNELS_SHORT_MAX)
    return t if len(t) >= CHANNELS_SHORT_MIN else ""


def _chapter_labels(sl):
    """{story id: 章节卡小标题}（分镜里每件事的章节镜都有一句 6～14 字的小标题，比硬截标题读着顺）。"""
    return {x.get("story"): YT.plain(x.get("label")) for x in BX.dicts(sl.get("shots"))
            if x.get("kind") == "chapter" and x.get("story") and x.get("label")}


def _cut_desc(text, limit):
    """按行截到 limit 字以内（不截半行；一行就超了才硬截）。"""
    if len(text) <= limit:
        return text
    out = ""
    for line in text.split("\n"):
        if len(out) + len(line) + 1 > limit:
            break
        out += ("\n" if out else "") + line
    return out or text[:limit]


# ─────────────────────────────────────────────────────────
# 文案（纯函数：只看 digest + 分镜表 + 这期本机有哪些文件）
# ─────────────────────────────────────────────────────────
def _items(digest):
    return {it.get("url"): it for t in BX.dicts(digest.get("themes")) for it in BX.dicts(t.get("items"))}


def bilibili_post(sl, digest):
    """B站整期横屏那一条（分发包和 publish_bilibili.py 自动投稿共用）：YouTube 那套标题 / 简介 / 标签，按 B站上限截好。"""
    title, desc, tags = YT.build_metadata(digest, sl)
    btags = []
    for t in tags:
        t = re.sub(r"\s+", "", t)[:BILI_TAG_LEN]
        if t and t not in btags:
            btags.append(t)
    btitle = VV.cut_title(title, BILI_TITLE_MAX)
    bwarns = [] if btitle == title else [f"标题超过 {BILI_TITLE_MAX} 字，已截成「{btitle}」，请自己改一句"]
    return {"story": None, "video": None, "title": btitle, "description": _cut_desc(desc, BILI_DESC_MAX),
            "tags": btags[:BILI_TAGS_MAX], "warns": bwarns}


BILI_SHORT_BASE_TAGS = ["AI", "人工智能", "AI日报", "AI新闻", "竖屏"]


def bilibili_short_post(sl, digest, sid):
    """B站单件竖屏（publish_bilibili_shorts.py）：标题 = 这件事的完整标题（80 字内）；简介 = 摘要前两句 + 原文 + 整期图文 +
    合成声音声明（B站简介里放链接问题不大）；标签 = 标题里的公司 / 产品名 + 通用几个，最多 10 个、不带空格。"""
    import os
    items = _items(digest)
    st = next((s for s in BX.dicts(sl.get("stories")) if s.get("id") == sid), {})
    it = items.get(st.get("url")) or {}
    full = BX.plain(it.get("title") or st.get("title"))
    title = VV.cut_title(full, BILI_TITLE_MAX)
    warns = [] if title == full else [f"标题超过 {BILI_TITLE_MAX} 字，已截成「{title}」"]
    parts = []
    sents = VV._sentences(BX.plain(it.get("summary")))[:2]
    if sents:
        parts.append("".join(sents))
    else:
        warns.append("这件事在日报里没有摘要，简介只有链接")
    from safe_url import safe_url
    u = safe_url(st.get("url"))
    if u:
        parts.append(f"原文：{u}")
    date_iso = sl.get("date") or digest.get("date") or ""
    slug = date_iso + (f"_{sl['edition']}" if sl.get("edition") else "")
    base = (os.environ.get("SITE_BASE_URL") or "").rstrip("/")
    if base and date_iso:
        parts.append(f"这一期完整图文和订阅：{base}/digests/digest_{slug}.html")
    parts.append(f"{YT.BRAND_ZH} · {YT.PRODUCT_ZH}。{YT.NOTE}")
    tags = []
    for t in YT.TAG_RE.findall(full) + BILI_SHORT_BASE_TAGS + [YT.BRAND_ZH]:
        t = re.sub(r"\s+", "", t)[:BILI_TAG_LEN]
        if t and t not in tags:
            tags.append(t)
    return {"story": sid, "video": None, "title": title, "description": _cut_desc("\n\n".join(parts), BILI_DESC_MAX),
            "tags": tags[:BILI_TAGS_MAX], "warns": warns}


def posts(sl, digest, files):
    """{平台: [帖子]}。帖子 = {"story", "video", "title", "description", "tags", "warns"}，视频号多一个 "short_title"。
    files = plan_files 的结果（只用来填 "video"：这期本机没有的那条视频填 None）。"""
    horiz = files.get("horizontal")
    vert = files.get("vertical") or {}
    out = {k: [] for k in PLATFORM_FILES}

    out["bilibili"].append(dict(bilibili_post(sl, digest), video=horiz))

    headline = YT.plain(sl.get("headline") or digest.get("headline"))
    lead = _no_links(YT.plain(digest.get("tldr")))
    ep_tags = EPISODE_TAGS
    ep_warns = [] if lead else ["这期没有可用的导语，正文请自己写两句"]
    short = _short_title(sl.get("cover_title") or headline)
    if not short:
        ep_warns.append("短标题（6～16 字）没凑出来，请自己写一个")
    out["channels"].append({"story": None, "video": horiz, "title": headline, "short_title": short,
                            "description": _cut_desc(f"{headline}\n\n{lead}".strip(), CHANNELS_DESC_MAX),
                            "tags": ep_tags, "warns": ep_warns})

    items = _items(digest)
    stories = {s.get("id"): s for s in BX.dicts(sl.get("stories"))}
    labels = _chapter_labels(sl)
    for p in VV.post_texts(sl, digest):
        sid = p["id"]
        if not sid:                                # 分镜里没 id 的件：竖屏也出不了（编辑台同样跳过）
            continue
        st = stories.get(sid) or {}
        full = BX.plain((items.get(st.get("url")) or {}).get("title") or st.get("title"))
        video = vert.get(sid)
        out["xiaohongshu"].append({"story": sid, "video": video, "title": p["title"], "description": p["body"],
                                   "tags": p["tags"], "warns": list(p["warns"])})
        dwarns = [w for w in p["warns"] if not w.startswith("标题超过")]
        dtitle = VV.cut_title(full, DOUYIN_TITLE_MAX)
        if dtitle != full:
            dwarns.append(f"标题超过 {DOUYIN_TITLE_MAX} 字，已截成「{dtitle}」，请自己改一句")
        nbody = p["body"].replace(BX.OUTRO_LINE_ZH, SHORT_OUTRO_ZH)   # 抖音 / 视频号用 NeuronX，结尾不写 AI晨读
        out["douyin"].append({"story": sid, "video": video, "title": dtitle, "description": nbody,
                              "tags": p["tags"][:DOUYIN_TAGS_MAX], "warns": dwarns})
        cshort = _short_title(labels.get(sid) or full)
        if len(cshort) < len(labels.get(sid) or ""):          # 章节标题也超 16 字被截了 → 退回截完整标题
            cshort = _short_title(full)
        cwarns = list(dwarns) + ([] if cshort else ["短标题（6～16 字）没凑出来，请自己写一个"])
        out["channels"].append({"story": sid, "video": video, "title": full, "short_title": cshort,
                                "description": _cut_desc(f"{full}\n\n{nbody}", CHANNELS_DESC_MAX), "tags": p["tags"],
                                "warns": cwarns})
    return out


def _post_text(p):
    lines = [f"━━━━ {p['story'] or '整期'} ━━━━  文件：{p['video'] or '（本机还没有这条视频）'}"]
    for w in p.get("warns") or []:
        lines.append(f"⚠ {w}")
    if "short_title" in p:                        # 视频号没有标题栏：标题写在描述第一行，另有短标题
        lines += ["", f"【短标题】（{len(p['short_title'])} 字，6～16）", p["short_title"] or "（请自己写）"]
    else:
        lines += ["", f"【标题】（{len(p['title'])} 字）", p["title"]]
    lines += ["", "【简介 / 正文】", p["description"], "", f"【话题】（{len(p['tags'])} 个）", _tags_line(p["tags"]), ""]
    return "\n".join(lines)


def platform_text(platform, name, date, plist):
    head = [f"{name.removesuffix('.txt')} · {date}",
            f"上传：{UPLOAD_PAGES[platform]}",
            f"发布前：{AI_NOTICE[platform]}；传原片，别用别的平台下载的带水印版本。"]
    if platform == "bilibili":
        head.append("分区选科技 / 知识里和 AI 相关的子区；简介里的「00:00 …」时间戳 B站会自动变成可点的进度。")
    if platform == "channels":
        head.append("整期横屏和单件竖屏二选一或都发；正文不放链接，想引流在「扩展链接」里挂公众号文章。")
    if platform in ("douyin", "xiaohongshu"):
        head.append("只发单件竖屏；正文不放链接 / 域名 / 微信号。")
    return "\n".join(head) + "\n\n" + "\n".join(_post_text(p) for p in plist)


def readme_text(date, files, missing):
    lines = [f"一手 AI 日报 · 分发包 · {date}", "",
             "横屏整期 → B站、视频号；竖屏单件 → 抖音、小红书、视频号。每个平台的标题 / 简介 / 话题在同名 txt 里，",
             "manifest.json 是同样的内容给程序用。配音是合成声音：每个平台都要勾 AI 生成声明。",
             f"竖屏正文结尾：小红书写「{BX.ACCOUNT_ZH}」，抖音 / 视频号写 NeuronX。这里的竖屏是试水版（画面顶部是 {BX.ACCOUNT_ZH}）；",
             "每天发的精修版（小红书 AI晨读 版 / 抖音视频号 NeuronX 版，带封面）在 Telegram 手机发布包里。", ""]
    if files.get("horizontal"):
        lines.append(f"· 横屏：{files['horizontal']}" + (f"（字幕 {files['srt']}）" if files.get("srt") else "")
                     + (f"，封面 {files['cover']}" if files.get("cover") else ""))
    for sid, name in (files.get("vertical") or {}).items():
        lines.append(f"· 竖屏 {sid}：{name}")
    if missing:
        lines += ["", "这期还缺："] + [f"· {m}" for m in missing]
    return "\n".join(lines) + "\n"


# ─────────────────────────────────────────────────────────
# 文件：硬链接（同一块盘）或复制；只改有变化的
# ─────────────────────────────────────────────────────────
def plan_files(date, sl):
    """{目标文件名: 源路径}，以及给文案用的 files 摘要和缺了什么。"""
    vdir = DI.video_dir(date)
    slug = date + (f"_{sl['edition']}" if sl.get("edition") else "")
    links, files, missing = {}, {"horizontal": None, "srt": None, "cover": None, "vertical": {}}, []
    for kind, src, dst in (("horizontal", f"{date}.mp4", "横屏_整期.mp4"), ("srt", f"{date}.srt", "横屏_字幕.srt"),
                           ("cover", "intro.png", "横屏_封面.png")):
        p = os.path.join(vdir, src)
        if os.path.isfile(p):
            links[dst] = p
            files[kind] = dst
    if not files["horizontal"]:
        missing.append("横屏成片：还没拉到本机（等每小时的自动拉取，或编辑台「视频」→「下载成片」）")
    titles = {s.get("id"): s.get("title") for s in BX.dicts(sl.get("stories")) if s.get("id")}
    no_vert = []
    for sid in titles:
        p = os.path.join(DI.vertical_dir(date), f"{slug}_{sid}_vertical.mp4")
        if os.path.isfile(p):
            dst = f"竖屏_{sid}_{_safe(titles[sid])}.mp4"
            links[dst] = p
            files["vertical"][sid] = dst
        else:
            no_vert.append(sid)
    if no_vert:
        missing.append(f"竖屏 {'、'.join(no_vert)}：编辑台「视频」→「出竖屏」（出完分发包会自动更新）")
    return links, files, missing


def _same(src, dst):
    try:
        a, b = os.stat(src), os.stat(dst)
    except OSError:
        return False
    return (a.st_dev, a.st_ino) == (b.st_dev, b.st_ino) or (a.st_size == b.st_size and int(a.st_mtime) == int(b.st_mtime))


def _tmp_path(dst):
    """dst 同目录下的临时名：. 开头（清理旧文件时不会被当成这期以外的文件删掉）、带进程 / 线程号（不和别人撞）。"""
    d, n = os.path.split(dst)
    return os.path.join(d, f".{n}.{os.getpid()}.{threading.get_ident()}.tmp")


def _sync_file(src, dst):
    """dst 和 src 不是同一个文件（硬链接）或大小 / 修改时间对不上 → 重新链接（跨盘就复制）。返回有没有改。
    先链到临时名再 os.replace：替换的是目录项，dst 原先链着的旧文件内容不会被写。"""
    if _same(src, dst):
        return False
    tmp = _tmp_path(dst)
    try:
        try:
            os.link(src, tmp)
        except OSError:
            shutil.copy2(src, tmp)
        os.replace(tmp, dst)
    finally:
        if os.path.lexists(tmp):
            os.remove(tmp)
    return True


def _write_text(path, text):
    try:
        with open(path, encoding="utf-8") as f:
            if f.read() == text:
                return False
    except OSError:
        pass
    tmp = _tmp_path(path)
    try:
        with open(tmp, "w", encoding="utf-8") as f:
            f.write(text)
        os.replace(tmp, path)
    finally:
        if os.path.lexists(tmp):
            os.remove(tmp)
    return True


def _cleanup(d, keep):
    """删掉不在这期里的旧文件（换了标题的竖屏、删掉的件）；. 开头的不动（.DS_Store），只清自己挂掉留下的旧临时文件。"""
    removed = []
    now = time.time()
    for n in os.listdir(d):
        p = os.path.join(d, n)
        if not (os.path.isfile(p) or os.path.islink(p)):
            continue
        if n.startswith("."):
            if n.endswith(".tmp") and now - os.lstat(p).st_mtime > TMP_STALE_SEC:
                os.remove(p)
            continue
        if n not in keep:
            os.remove(p)
            removed.append(n)
    return removed


def build(date, sl, digest):
    """做 / 更新这期的分发包。返回 {"path", "changed": [改了的文件], "files", "missing", "posts"}。"""
    date = DI.check_date(date)
    d = out_dir(date)
    os.makedirs(d, exist_ok=True)
    with open(os.path.join(os.path.dirname(d), f".{date}.lock"), "w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)          # 同一期同时只做一份（别的线程 / 进程在做就等它做完）
        return _build_locked(date, d, sl, digest)


def _build_locked(date, d, sl, digest):
    links, files, missing = plan_files(date, sl)
    pl = posts(sl, digest, files)
    texts = {README: readme_text(date, files, missing)}
    for k, name in PLATFORM_FILES.items():
        texts[name] = platform_text(k, name, date, pl[k])
    texts[MANIFEST] = json.dumps({"date": date, "files": files, "missing": missing, "platforms": pl},
                                 ensure_ascii=False, indent=1) + "\n"
    changed = [n for n, src in links.items() if _sync_file(src, os.path.join(d, n))]
    changed += [n for n, t in texts.items() if _write_text(os.path.join(d, n), t)]
    changed += _cleanup(d, set(links) | set(texts))
    return {"path": d, "changed": changed, "files": files, "missing": missing, "posts": pl}


def build_online(date):
    """线上（origin/main）的日报 + 分镜表 → 分发包。没有分镜表 → DeskError。"""
    date = DI.check_date(date)
    digest = DI.read_base(date)[0]
    sl = DI._online_shotlist(date)
    if not sl:
        raise DI.DeskError("这一期还没有分镜表，做不了分发包")
    return build(date, sl, digest)


def summary(res):
    f = res["files"]
    parts = [f"分发包：{res['path']}",
             f"横屏 {'有' if f['horizontal'] else '没有'} · 竖屏 {len(f['vertical'])} 条 · 4 个平台的文案"]
    if res["missing"]:
        parts.append("还缺：" + "；".join(res["missing"]))
    return "\n".join(parts)


def main():
    ap = argparse.ArgumentParser(description="把一期的横屏 / 竖屏和各平台文案收进 output/distribute/<date>/")
    ap.add_argument("--date", required=True, help="日期 YYYY-MM-DD")
    ap.add_argument("--open", action="store_true", help="做完在访达里打开（macOS）")
    args = ap.parse_args()
    try:
        res = build_online(args.date)
    except DI.DeskError as e:
        sys.exit(f"错误：{e}")
    print(summary(res))
    if args.open and sys.platform == "darwin":
        subprocess.run(["open", res["path"]], check=False)
    return 0


if __name__ == "__main__":
    sys.exit(main())
