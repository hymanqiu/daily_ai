#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
一手 AI 日报 · 手机发布包（竖屏 + 各平台文案 → 作者的 Telegram；news-video.yml 的 shorts job 调用）
══════════════════════════════════════════════════════════════════════════
视频号、抖音、小红书没有个人能用的发布接口，只能在手机 App 里发。这里把当天要发的那一条推到作者的 Telegram，
在手机上「保存视频 → 打开 App → 粘贴文案」就能发，不用开电脑。

2026-10-31 起国内三个平台每天只发一条（选题分最高的那件，build_short.pick_story → story_score），优先用精修版（build_short.py，同一个 job 里刚出的）：
  · 小红书：AI晨读 版竖屏；抖音 / 视频号：NeuronX 版竖屏（只有小红书用 AI晨读 人设）；
  · 三个平台的文案合成一条（2026-11-01 起：最上面一行状态——精修版 / 试水版、有警告才附上，不再单独发说明；封面也不发，上传时从视频里选）。
精修版没出成（output/video/<date>/short/ 里没有两个版本的成片）→ 改发试水版：同一件事从整期横屏切出来的竖屏
（build_vertical_video，两个品牌各一条），文案用分发包那份（抖音 / 视频号的结尾换成 NeuronX），说明里写明是试水版。

消息顺序：小红书 AI晨读 版视频 → 抖音 / 视频号 NeuronX 版视频 →（有的话）抖音 / 视频号第 2 条（short_extra/，2026-11-04 起）→ 一条文案（状态 + 小红书 / 抖音 / 视频号三段）→ 小红书图文（2026-10-30 起：视频 job 用同一份日报
出的 3:4 图文卡 build_xhs.py → 素材包 xhs/，一组相册 sendMediaGroup + 一条标题 / 正文 / 话题；没出图只发文案）。
每段文案下面一个「发完记一笔」链接（设了 DESK_URL 才有）：打开编辑台「数据」→「各平台」，日期和平台已经选好。视频超 50 MB（机器人上传上限）只发文案并提示。
标题、短标题放 <code>（手机上点一下就复制），正文 + 话题放 <pre>；三段超过一条消息的上限才按平台拆开。
每发完一步记进分镜表 video.phone_pack {mode, story, sent: [xhs, neuronx, copy], want: 3}，图文发过记 xhs_sent_at
（重跑只补没发的；要全部重发设 PHONE_PACK_RESEND=1）。

诚实边界：退出码恒为 0，不阻断任何东西；GITHUB_OUTPUT 的 phone_ok：
  - phone_ok=1        都发了（或这期已经发过）
  - phone_ok=skipped  没配 TELEGRAM_BOT_TOKEN / TELEGRAM_CHAT_ID
  - phone_ok=0        精修版、试水版都没有，或 Telegram 报错（发到一半的，已发的照样记下）

  图文卡没出成（素材包里没有 xhs/）不算失败：只发标题 / 正文，提示去编辑台出图。

环境变量：TELEGRAM_BOT_TOKEN / TELEGRAM_CHAT_ID、DESK_URL（编辑台地址，如 https://cut.<tailnet>.ts.net:8443；不设就不带链接）、
         PHONE_PACK_RESEND=1（全部重发）

用法：
  python scripts/send_phone_pack.py data/video_2026-10-29.json               # 素材包要在 output/video/<date>/
  python scripts/send_phone_pack.py data/video_2026-10-29.json --dry-run     # 打印要发的东西，不发
"""

import os
import sys
import json
import html
import time
import uuid
import argparse
import datetime
import urllib.error
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE)
import publish_youtube as YT  # noqa: E402
from safe_url import safe_url  # noqa: E402

TG_MAX_UPLOAD = 50 * 1000 * 1000          # Telegram 机器人 sendVideo 上限 50 MB
TG_TEXT_MAX = 4000                        # 单条消息 4096，留余量
SEND_GAP_SEC = 1.0                        # 同一个聊天大约每秒 1 条，连发十来条会被 429；每条之间隔一下
RETRY_AFTER_MAX = 60                      # 429 让等多久就等多久，但最多 60 秒、只重试一次
PLATFORMS = (("douyin", "抖音"), ("xiaohongshu", "小红书"), ("channels", "视频号"))   # 键和 platform_stats.PLATFORMS 一致
MEDIA_GROUP_MIN, MEDIA_GROUP_MAX = 2, 10   # sendMediaGroup 一组 2～10 张（图文卡 3～8 张：封面 + 专题 + 收尾）
XHS_DIR = "xhs"                           # 素材包里图文卡的子目录（news-video.yml 视频 job 出图）


def configured():
    return bool((os.environ.get("TELEGRAM_BOT_TOKEN") or "").strip() and (os.environ.get("TELEGRAM_CHAT_ID") or "").strip())


def _url(method):
    return f"https://api.telegram.org/bot{os.environ['TELEGRAM_BOT_TOKEN'].strip()}/{method}"


def _check(resp):
    if not resp.get("ok"):
        raise RuntimeError(resp.get("description") or "Telegram 没接受")
    return resp


def _call(req, opener, timeout, sleep=time.sleep):
    """发请求；4xx / 5xx 时把 Telegram 的 description 取出来（HTTPError 本身只有「Bad Request」，也不带 URL / token）。
    429（发太快）按返回的 retry_after 等一下再试一次。"""
    for attempt in (1, 2):
        try:
            with opener(req, timeout=timeout) as r:
                resp = _check(json.loads(r.read().decode("utf-8")))
            sleep(SEND_GAP_SEC)
            return resp
        except urllib.error.HTTPError as e:
            try:
                j = json.loads(e.read().decode("utf-8"))
            except (ValueError, OSError):
                j = {}
            wait = (j.get("parameters") or {}).get("retry_after")
            if e.code == 429 and attempt == 1 and isinstance(wait, (int, float)):
                sleep(min(max(wait, 1), RETRY_AFTER_MAX))
                continue
            raise RuntimeError(f"HTTP {e.code}：{j.get('description') or e.reason}") from None


def tg_text(text, opener=urllib.request.urlopen):
    body = json.dumps({"chat_id": os.environ["TELEGRAM_CHAT_ID"].strip(), "text": text, "parse_mode": "HTML",
                       "disable_web_page_preview": True}).encode("utf-8")
    req = urllib.request.Request(_url("sendMessage"), data=body, headers={"Content-Type": "application/json"}, method="POST")
    return _call(req, opener, 30)


def multipart(fields, file_field, path, files=None):
    """(body, content_type)：普通字段 + 文件（整个读进内存；竖屏一条几十 MB 以内）。
    一个文件：file_field + path（video/mp4）；多个：files = [(字段名, 路径, content-type)]。"""
    boundary = uuid.uuid4().hex
    out = []
    for k, v in fields.items():
        out.append(f"--{boundary}\r\nContent-Disposition: form-data; name=\"{k}\"\r\n\r\n{v}\r\n".encode("utf-8"))
    for field, fp, ctype in files or [(file_field, path, "video/mp4")]:
        out.append(f"--{boundary}\r\nContent-Disposition: form-data; name=\"{field}\"; filename=\"{os.path.basename(fp)}\"\r\n"
                   f"Content-Type: {ctype}\r\n\r\n".encode("utf-8"))
        with open(fp, "rb") as f:
            out.append(f.read())
        out.append(b"\r\n")
    out.append(f"--{boundary}--\r\n".encode("utf-8"))
    return b"".join(out), f"multipart/form-data; boundary={boundary}"


def tg_video(path, caption, duration=None, opener=urllib.request.urlopen):
    fields = {"chat_id": os.environ["TELEGRAM_CHAT_ID"].strip(), "caption": caption, "parse_mode": "HTML",
              "supports_streaming": "true", "width": "1080", "height": "1920"}
    if duration:
        fields["duration"] = str(int(round(duration)))
    body, ctype = multipart(fields, "video", path)
    req = urllib.request.Request(_url("sendVideo"), data=body, headers={"Content-Type": ctype}, method="POST")
    return _call(req, opener, 300)


def tg_photos(paths, caption, opener=urllib.request.urlopen):
    """一组图（sendMediaGroup，≤ 10 张，按顺序）；说明挂在第一张上。"""
    media = [dict({"type": "photo", "media": f"attach://p{i}"}, **({"caption": caption, "parse_mode": "HTML"} if i == 0 else {}))
             for i in range(len(paths))]
    fields = {"chat_id": os.environ["TELEGRAM_CHAT_ID"].strip(), "media": json.dumps(media, ensure_ascii=False)}
    body, ctype = multipart(fields, None, None, files=[(f"p{i}", p, "image/png") for i, p in enumerate(paths)])
    req = urllib.request.Request(_url("sendMediaGroup"), data=body, headers={"Content-Type": ctype}, method="POST")
    return _call(req, opener, 300)


# ─────────────────────────────────────────────────────────
# 文案（纯函数）
# ─────────────────────────────────────────────────────────
def _e(s):
    return html.escape(str(s or ""), quote=False)


def _tags(tags):
    return " ".join("#" + t for t in tags or [])


def desk_link(date, platform):
    """编辑台「数据」→「各平台」，日期和平台选好（desk_metrics.py 认 #platform:<日期>:<平台>）。没设 DESK_URL / 不是 http(s) → ""。"""
    base = safe_url((os.environ.get("DESK_URL") or "").strip())
    if not base or not date:
        return ""
    return f"{base.rstrip('/')}/metrics#platform:{date}:{platform}"


def _link_line(link):
    return f'<a href="{html.escape(link, quote=True)}">✏️ 发完记一笔（编辑台「各平台」）</a>' if link else ""


def platform_block(name, p, link=""):
    """一个平台的一段：标题 / 短标题点一下复制（<code>），正文 + 话题一整块（<pre>，手机上有复制按钮）；
    最后一行「发完记一笔」（有 link 时）。"""
    lines = [f"<b>{name}</b>"]
    for w in p.get("warns") or []:
        lines.append(f"⚠ {_e(w)}")
    if "short_title" in p:
        lines.append(f"短标题：<code>{_e(p['short_title'])}</code>" if p["short_title"] else "短标题：（请自己写，6～16 字）")
    else:
        lines.append(f"标题：<code>{_e(p['title'])}</code>")
    lines.append(f"<pre>{_e(p['description'])}\n\n{_e(_tags(p['tags']))}</pre>")
    if link:
        lines.append(_link_line(link))
    return "\n".join(lines)


def xhs_messages(pack, date="", has_images=True):
    """小红书图文的文案：标题 <code>、正文 + 话题 <pre>（build_xhs.build_pack 的结果，和编辑台「小红书」同一份）。"""
    lines = ["<b>小红书图文</b>（上面那组图按顺序传，封面在第一张）" if has_images
             else "<b>小红书图文</b>（⚠ 这次图文卡没出成：在编辑台「小红书」点出图，或电脑上跑 build_xhs.py）"]
    for w in pack.get("warns") or []:
        lines.append(f"⚠ {_e(w)}")
    lines.append(f"标题：<code>{_e(pack['title'])}</code>")
    link = desk_link(date, "xiaohongshu")
    tail = [_link_line(link)] if link else []
    body, tags, cut = pack.get("body") or "", _tags(pack.get("tags")), False
    while True:                                        # 超长就截正文（不能截 HTML：<pre> 没闭合 Telegram 整条拒收）
        shown = body + ("…（太长，截断了，完整的在编辑台「小红书」）" if cut else "")
        text = "\n".join(lines + [f"<pre>{_e(shown)}\n\n{_e(tags)}</pre>"] + tail)
        if len(text) <= TG_TEXT_MAX or not body:
            return [text]
        body, cut = body[:int(len(body) * 0.9)].rstrip(), True


def xhs_pack(sl, shots_dir, digest):
    """(build_pack 结果, 图文卡路径列表) 或 None（这期出不了图文）。卡片按 build_pack 的清单找：缺一张就当没出成（不发残缺的一组）。"""
    import build_xhs as XH
    pack = XH.build_pack(digest)
    if not pack.get("title"):
        return None
    d = os.path.join(shots_dir, XHS_DIR)
    imgs = [os.path.join(d, c["name"]) for c in pack.get("cards") or []]
    if not MEDIA_GROUP_MIN <= len(imgs) <= MEDIA_GROUP_MAX or not all(os.path.isfile(p) for p in imgs):
        imgs = []
    return pack, imgs


PART_NAMES = {"xhs": "小红书 · AI晨读 版", "neuronx": "抖音 / 视频号 · NeuronX 版", "extra": "抖音 / 视频号 · 第 2 条"}


def part_messages(blocks, date=""):
    """一组的文案：几个平台拼成一条；超过上限就一个平台一条（不能在 <pre> 中间切）。
    blocks = [(平台名, post, 平台键)]，平台键用来带「发完记一笔」链接（和 platform_stats.PLATFORMS 一致）。"""
    out = [platform_block(name, p, desk_link(date, key)) for name, p, key in blocks]
    if not out:
        return []
    one = "\n\n".join(out)
    return [one] if len(one) <= TG_TEXT_MAX else out


STEPS = ("xhs", "neuronx", "copy")                     # 两条视频 + 一条文案；记进 phone_pack.sent，重跑只补没发的
STEPS_EXTRA = ("xhs", "neuronx", "extra", "copy")      # 有抖音 / 视频号第 2 条（2026-11-04 起）：三条视频 + 一条文案


def steps_for(pack):
    return STEPS_EXTRA if pack.get("extra") else STEPS


def status_line(sl, pack):
    """文案那条最上面的一行：哪天、精修版还是试水版、哪件事；有警告才附上（固定的提醒写在部署指南里，不再每天发）。"""
    kind = "精修版" if pack["mode"] == "short" else "试水版"
    lines = [f"📱 <b>{_e(sl.get('date', ''))} · {kind}</b>「{_e(pack['title'])}」"]
    ex = pack.get("extra")
    if ex:
        lines.append(f"＋ 抖音 / 视频号第 2 条「{_e(ex['title'])}」（小红书只发第 1 条）")
        for w in ex.get("warnings") or []:
            lines.append(f"⚠ 第 2 条：{_e(w)}")
    if pack["mode"] != "short":
        lines.append("⚠ 精修版今天没出成（见新闻视频运行日志），上面两条是从整期横屏切出来的试水版。")
    for w in pack.get("warnings") or []:
        lines.append(f"⚠ {_e(w)}")
    return "\n".join(lines)


def copy_messages(sl, pack):
    """一条文案：状态行 + 小红书 / 抖音 / 视频号三段；超过上限就按平台拆，状态行跟着第一段。"""
    blocks = pack["parts"]["xhs"]["blocks"] + pack["parts"]["neuronx"]["blocks"] + ((pack.get("extra") or {}).get("blocks") or [])
    msgs = part_messages(blocks, sl.get("date", ""))
    if msgs:
        msgs[0] = status_line(sl, pack) + "\n\n" + msgs[0]
    return msgs


def _post(p, short_title=False):
    out = {"title": p.get("title") or "", "description": p.get("body") or p.get("description") or "",
           "tags": p.get("tags") or [], "warns": p.get("warns") or []}
    if short_title:
        out["short_title"] = out.pop("title")
    return out


def short_pack(sl, shots_dir):
    """精修版（short/short.json + 两个版本的视频都在）→ pack；没有 → None。"""
    d = os.path.join(shots_dir, "short")
    meta_path = os.path.join(d, "short.json")
    if not os.path.exists(meta_path):
        return None
    with open(meta_path, encoding="utf-8") as f:
        meta = json.load(f)
    files = meta.get("files") or {}
    if meta.get("date") != sl.get("date") or any(not os.path.exists(os.path.join(d, (files.get(b) or {}).get("video") or "-"))
                                                 for b in ("xhs", "neuronx")):
        return None
    ps = meta.get("posts") or {}
    return {"mode": "short", "story": meta.get("story"), "title": meta.get("title") or "", "warnings": meta.get("warnings") or [],
            "parts": {"xhs": {"video": os.path.join(d, files["xhs"]["video"]),
                              "blocks": [("小红书", _post(ps.get("xhs") or {}), "xiaohongshu")]},
                      "neuronx": {"video": os.path.join(d, files["neuronx"]["video"]),
                                  "blocks": [("抖音", _post(ps.get("douyin") or {}), "douyin"), ("视频号", _post(ps.get("channels") or {}, True), "channels")]}}}


def extra_pack(sl, shots_dir, main_story=None):
    """抖音 / 视频号的第 2 条（build_short.py --extra 出的 short_extra/，只有 NeuronX 版）→ {story, title, video, blocks, warnings}；
    没出 / 不是这一期 / 和第 1 条是同一件事 → None（这天只发 1 条）。"""
    d = os.path.join(shots_dir, "short_extra")
    meta_path = os.path.join(d, "short.json")
    if not os.path.exists(meta_path):
        return None
    with open(meta_path, encoding="utf-8") as f:
        meta = json.load(f)
    mp4 = os.path.join(d, ((meta.get("files") or {}).get("neuronx") or {}).get("video") or "-")
    if meta.get("date") != sl.get("date") or meta.get("story") == main_story or not os.path.exists(mp4):
        return None
    ps = meta.get("posts") or {}
    return {"story": meta.get("story"), "title": meta.get("title") or "", "video": mp4, "warnings": meta.get("warnings") or [],
            "blocks": [("抖音 · 第 2 条", _post(ps.get("douyin") or {}), "douyin"),
                       ("视频号 · 第 2 条", _post(ps.get("channels") or {}, True), "channels")]}


def trial_pack(sl, shots_dir, build, digest):
    """试水版：头条从整期横屏切出来的竖屏（两个品牌各一条）+ 分发包那份文案；抖音 / 视频号的结尾换成 NeuronX。"""
    import build_short as BS
    import build_distribute as BD
    sid = BS.pick_story(sl)
    out_dir = os.path.join(shots_dir, "vertical")
    xhs = build(sl, shots_dir, out_dir, stories=[sid], brand="xhs")[0]
    nx = build(sl, shots_dir, out_dir, stories=[sid], brand="neuronx")[0]
    posts = BD.posts(sl, digest, {"horizontal": None, "vertical": {sid: os.path.basename(xhs)}})
    pick = lambda k: dict(next((x for x in posts.get(k) or [] if x.get("story") == sid), {}))  # noqa: E731
    dy, ch = pick("douyin"), pick("channels")                    # 分发包那份：抖音 / 视频号结尾已经是 NeuronX
    title = next((s.get("title") for s in sl.get("stories") or [] if s.get("id") == sid), "") or ""
    return {"mode": "trial", "story": sid, "title": title, "warnings": [],
            "parts": {"xhs": {"video": xhs, "blocks": [("小红书", pick("xiaohongshu"), "xiaohongshu")]},
                      "neuronx": {"video": nx, "blocks": [("抖音", dy, "douyin"), ("视频号", ch, "channels")]}}}


# ─────────────────────────────────────────────────────────
# 主流程
# ─────────────────────────────────────────────────────────
def _video(pack, k):
    return pack["extra"]["video"] if k == "extra" else pack["parts"][k]["video"]


def _save(sl, path):
    with open(path, "w", encoding="utf-8") as f:
        json.dump(sl, f, ensure_ascii=False, indent=2)


def _digest(sl):
    p = os.path.join(YT.DATA, f"digest_{sl.get('date', '')}.json")
    return json.load(open(p, encoding="utf-8")) if os.path.exists(p) else {"date": sl.get("date", "")}


def run(path, shots_dir=None, dry_run=False, build=None, send_text=None, send_video=None, probe=None, log=print,
        send_photos=None):
    """build / send_text / send_video / send_photos / probe 默认是真的（测试替换）。返回 phone_ok 的值。"""
    import build_vertical_video as VV
    build = build or VV.build
    send_text = send_text or tg_text
    send_video = send_video or tg_video
    send_photos = send_photos or tg_photos
    probe = probe or VV.V.probe
    with open(path, encoding="utf-8") as f:
        sl = json.load(f)
    if not dry_run and not configured():
        log("未配置 TELEGRAM_BOT_TOKEN / TELEGRAM_CHAT_ID → 跳过手机发布包。")
        YT._gh_output(phone_ok="skipped")
        return "skipped"
    date = sl.get("date", "")
    slug = date + (f"_{sl['edition']}" if sl.get("edition") else "")
    shots_dir = os.path.abspath(shots_dir or os.path.join(VV.V.OUTPUT_BASE, "video", slug))
    digest = _digest(sl)
    rec = (sl.get("video") or {}).get("phone_pack") or {}
    resend = os.environ.get("PHONE_PACK_RESEND") == "1"
    xhs = None
    if resend or not rec.get("xhs_sent_at"):
        try:
            xhs = xhs_pack(sl, shots_dir, digest)
        except Exception as e:  # noqa: BLE001  图文出问题不影响竖屏
            log(f"警告：小红书图文文案没组成（{str(e)[:200]}），这次只发竖屏。")
    try:
        pack = short_pack(sl, shots_dir)
        if pack is not None:
            pack["extra"] = extra_pack(sl, shots_dir, pack["story"])
        if pack is None:
            log("精修版不在 → 改发试水版。")
            pack = trial_pack(sl, shots_dir, build, digest)
    except Exception as e:  # noqa: BLE001
        log(f"警告：手机发布包没做成（精修版不在、试水版也没出成：{str(e)[:300]}）。")
        YT._gh_output(phone_ok="0")
        return "0"
    same = rec.get("mode") == pack["mode"] and rec.get("story") == pack["story"]
    done = [] if resend or not same else list(rec.get("sent") or [])
    steps = steps_for(pack)
    todo = [k for k in steps if k not in done]
    if not todo and not xhs:
        log("手机发布包：这期已经发过（要重发设 PHONE_PACK_RESEND=1）。")
        YT._gh_output(phone_ok="1")
        return "1"
    if dry_run:
        for k in todo:
            if k == "copy":
                for m in copy_messages(sl, pack):
                    log("\n" + m)
            else:
                log(f"\n[{PART_NAMES[k]}] {_video(pack, k)}")
        if xhs:
            log(f"\n[图文] {len(xhs[1])} 张：" + "、".join(os.path.basename(p) for p in xhs[1]))
            for m in xhs_messages(xhs[0], date, bool(xhs[1])):
                log(m)
        return "dry-run"

    def mark(**kv):
        pp = dict((sl.setdefault("video", {}).get("phone_pack") or {}), **kv)
        sl["video"]["phone_pack"] = pp
        _save(sl, path)                               # 每发完一组就记：中途挂了重跑只补剩下的

    ok = True
    try:
        for k in todo:
            if k == "copy":
                for m in copy_messages(sl, pack):
                    send_text(m)
            else:
                cap = f"<b>{_e(PART_NAMES[k])}</b> · {_e(pack['extra']['title'] if k == 'extra' else pack['title'])}"
                mp4 = _video(pack, k)
                if os.path.getsize(mp4) > TG_MAX_UPLOAD:
                    send_text(f"{cap}\n⚠ 这条竖屏 {os.path.getsize(mp4) / 1e6:.0f} MB，超过 Telegram 机器人 50 MB 上限，没法发到手机；"
                              "在电脑上的素材包里拿（output/video/<日期>/short/）。")
                else:
                    send_video(mp4, cap, duration=probe(mp4))
                if k == "extra" and "copy" in done:   # 文案那条之前已经发过（第 2 条是后补的）→ 单独补它的两段文案
                    for m in part_messages(pack["extra"]["blocks"], date):
                        send_text(m)
            done.append(k)
            mark(mode=pack["mode"], story=pack["story"], sent=list(done), want=len(steps),
                 sent_at=datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds"))
        if xhs:
            xp, imgs = xhs
            if imgs:
                send_photos(imgs, f"📕 <b>小红书图文</b> · {len(imgs)} 张（按顺序）")
            for m in xhs_messages(xp, date, bool(imgs)):
                send_text(m)
            mark(xhs_sent_at=datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds"), xhs_cards=len(imgs))
    except Exception as e:  # noqa: BLE001
        # 不回显 token：urllib 的错误里没有 URL，这里也只打原因
        log(f"警告：发到 Telegram 失败（{type(e).__name__}: {str(e)[:200]}），已发 {len(done)}/{len(steps)} 步，重跑只补剩下的。")
        ok = False
    try:
        import usage_log
        usage_log.email("telegram", to=1, ok=ok, label="phone_pack")
    except Exception:  # noqa: BLE001  记账失败不影响结果
        pass
    YT._gh_output(phone_ok="1" if ok else "0")
    return "1" if ok else "0"


def main():
    ap = argparse.ArgumentParser(description="竖屏 + 各平台文案发到作者的 Telegram（手机上直接发抖音 / 小红书 / 视频号）")
    ap.add_argument("path", help="data/video_<date>.json")
    ap.add_argument("--shots-dir", help="素材包目录（默认 output/video/<date>/）")
    ap.add_argument("--dry-run", action="store_true", help="打印要发的东西（精修版不在时会出试水版），不发")
    args = ap.parse_args()
    run(args.path, shots_dir=args.shots_dir, dry_run=args.dry_run)
    return 0


if __name__ == "__main__":
    sys.exit(main())
