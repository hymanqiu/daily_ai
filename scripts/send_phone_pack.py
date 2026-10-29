#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
一手 AI 日报 · 手机发布包（竖屏 + 各平台文案 → 作者的 Telegram；news-video.yml 的 shorts job 调用）
══════════════════════════════════════════════════════════════════════════
视频号、抖音、小红书没有个人能用的发布接口，只能在手机 App 里发。这里把每件事的竖屏和写好的文案推到作者的 Telegram，
在手机上「保存视频 → 打开 App → 粘贴文案」就能发，不用开电脑：
  1. 出小红书人设的竖屏（build_vertical_video.build(brand="xhs")：顶部「AI晨读 · 每日晨读」，和 Shorts 的 NeuronX 分开）；
     和 Shorts 共用「干净横屏」缓存 clean.mp4，Shorts 刚出过的话每条只要合成几十秒；
  2. 先发一条说明（几条、发到哪、勾 AI 声明；B站投过就提一句），再每件事：
       · sendVideo 竖屏（Telegram 机器人上传上限 50 MB，超了只发文案并提示去电脑上拿）；
       · 一条文案：抖音 / 小红书 / 视频号各一段，标题、短标题放 <code>（手机上点一下就复制），正文 + 话题放 <pre>；
     文案和分发包同一份（build_distribute.posts）。
  3. 每发完一件事记进分镜表 video.phone_pack.sent（重跑跳过已发的；要全部重发设 PHONE_PACK_RESEND=1）。

诚实边界：退出码恒为 0，不阻断任何东西；GITHUB_OUTPUT 的 phone_ok：
  - phone_ok=1        都发了（或这期已经发过）
  - phone_ok=skipped  没配 TELEGRAM_BOT_TOKEN / TELEGRAM_CHAT_ID
  - phone_ok=0        出竖屏失败、Telegram 报错（发到一半的，已发的照样记下）

用法：
  python scripts/send_phone_pack.py data/video_2026-10-29.json               # 素材包要在 output/video/<date>/
  python scripts/send_phone_pack.py data/video_2026-10-29.json --dry-run     # 出竖屏 + 打印要发的文案，不发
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

TG_MAX_UPLOAD = 50 * 1000 * 1000          # Telegram 机器人 sendVideo 上限 50 MB
TG_TEXT_MAX = 4000                        # 单条消息 4096，留余量
SEND_GAP_SEC = 1.0                        # 同一个聊天大约每秒 1 条，连发十来条会被 429；每条之间隔一下
RETRY_AFTER_MAX = 60                      # 429 让等多久就等多久，但最多 60 秒、只重试一次
PLATFORMS = (("douyin", "抖音"), ("xiaohongshu", "小红书"), ("channels", "视频号"))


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


def multipart(fields, file_field, path):
    """(body, content_type)：普通字段 + 一个文件（整个读进内存；竖屏一条几十 MB 以内）。"""
    boundary = uuid.uuid4().hex
    out = []
    for k, v in fields.items():
        out.append(f"--{boundary}\r\nContent-Disposition: form-data; name=\"{k}\"\r\n\r\n{v}\r\n".encode("utf-8"))
    name = os.path.basename(path)
    out.append(f"--{boundary}\r\nContent-Disposition: form-data; name=\"{file_field}\"; filename=\"{name}\"\r\n"
               "Content-Type: video/mp4\r\n\r\n".encode("utf-8"))
    with open(path, "rb") as f:
        out.append(f.read())
    out.append(f"\r\n--{boundary}--\r\n".encode("utf-8"))
    return b"".join(out), f"multipart/form-data; boundary={boundary}"


def tg_video(path, caption, duration=None, opener=urllib.request.urlopen):
    fields = {"chat_id": os.environ["TELEGRAM_CHAT_ID"].strip(), "caption": caption, "parse_mode": "HTML",
              "supports_streaming": "true", "width": "1080", "height": "1920"}
    if duration:
        fields["duration"] = str(int(round(duration)))
    body, ctype = multipart(fields, "video", path)
    req = urllib.request.Request(_url("sendVideo"), data=body, headers={"Content-Type": ctype}, method="POST")
    return _call(req, opener, 300)


# ─────────────────────────────────────────────────────────
# 文案（纯函数）
# ─────────────────────────────────────────────────────────
def _e(s):
    return html.escape(str(s or ""), quote=False)


def _tags(tags):
    return " ".join("#" + t for t in tags or [])


def platform_block(name, p):
    """一个平台的一段：标题 / 短标题点一下复制（<code>），正文 + 话题一整块（<pre>，手机上有复制按钮）。"""
    lines = [f"<b>{name}</b>"]
    for w in p.get("warns") or []:
        lines.append(f"⚠ {_e(w)}")
    if "short_title" in p:
        lines.append(f"短标题：<code>{_e(p['short_title'])}</code>" if p["short_title"] else "短标题：（请自己写，6～16 字）")
    else:
        lines.append(f"标题：<code>{_e(p['title'])}</code>")
    lines.append(f"<pre>{_e(p['description'])}\n\n{_e(_tags(p['tags']))}</pre>")
    return "\n".join(lines)


def story_messages(sid, posts):
    """一件事的文案消息：三个平台拼成一条；超过上限就一个平台一条（不能在 <pre> 中间切）。"""
    blocks = []
    for key, name in PLATFORMS:
        p = next((x for x in posts.get(key) or [] if x.get("story") == sid), None)
        if p:
            blocks.append(platform_block(name, p))
    if not blocks:
        return []
    one = "\n\n".join(blocks)
    return [one] if len(one) <= TG_TEXT_MAX else blocks


def header_message(sl, n, bili):
    date = sl.get("date", "")
    lines = [f"📱 <b>{_e(date)} 手机发布包</b>：竖屏 {n} 条，每条下面是抖音 / 小红书 / 视频号的文案（标题点一下就复制）。",
             "发布时都要勾 AI 生成声明（配音是合成声音）；保存原片再传，别用别的平台下载的带水印版本。"]
    if bili:
        lines.append("B站已自动投了整期横屏（有没有带 AI 声明看那条 B站提醒）。")
    return "\n".join(lines)


# ─────────────────────────────────────────────────────────
# 主流程
# ─────────────────────────────────────────────────────────
def _save(sl, path):
    with open(path, "w", encoding="utf-8") as f:
        json.dump(sl, f, ensure_ascii=False, indent=2)


def _digest(sl):
    p = os.path.join(YT.DATA, f"digest_{sl.get('date', '')}.json")
    return json.load(open(p, encoding="utf-8")) if os.path.exists(p) else {"date": sl.get("date", "")}


def run(path, shots_dir=None, dry_run=False, build=None, send_text=None, send_video=None, probe=None, log=print):
    """build / send_text / send_video / probe 默认是真的（测试替换）。返回 phone_ok 的值。"""
    import build_vertical_video as VV
    import build_distribute as BD
    build = build or VV.build
    send_text = send_text or tg_text
    send_video = send_video or tg_video
    probe = probe or VV.V.probe
    with open(path, encoding="utf-8") as f:
        sl = json.load(f)
    if not dry_run and not configured():
        log("未配置 TELEGRAM_BOT_TOKEN / TELEGRAM_CHAT_ID → 跳过手机发布包。")
        YT._gh_output(phone_ok="skipped")
        return "skipped"
    sids = [s["id"] for s in sl.get("stories") or [] if isinstance(s, dict) and s.get("id")]
    rec = (sl.get("video") or {}).get("phone_pack") or {}
    done = [] if os.environ.get("PHONE_PACK_RESEND") == "1" else list(rec.get("sent") or [])
    todo = [s for s in sids if s not in done]
    if not todo:
        log("手机发布包：这期每件事都发过了（要重发设 PHONE_PACK_RESEND=1）。")
        YT._gh_output(phone_ok="1")
        return "1"
    slug = sl.get("date", "") + (f"_{sl['edition']}" if sl.get("edition") else "")
    shots_dir = os.path.abspath(shots_dir or os.path.join(VV.V.OUTPUT_BASE, "video", slug))
    try:
        mp4s = dict(zip(todo, build(sl, shots_dir, os.path.join(shots_dir, "vertical"), stories=todo, brand="xhs")))
        posts = BD.posts(sl, _digest(sl), {"horizontal": None, "vertical": {s: os.path.basename(p) for s, p in mp4s.items()}})
    except Exception as e:  # noqa: BLE001
        log(f"警告：手机发布包没做成（出竖屏 / 组文案失败：{str(e)[:300]}）。")
        YT._gh_output(phone_ok="0")
        return "0"
    bili = bool(((sl.get("video") or {}).get("bilibili") or {}).get("submitted_at"))
    if dry_run:
        log(header_message(sl, len(todo), bili))
        for sid in todo:
            log(f"\n[视频] {mp4s[sid]}")
            for m in story_messages(sid, posts):
                log(m)
        return "dry-run"
    ok = True
    try:
        if not done:                                  # 补发剩下几件时不再重复说明
            send_text(header_message(sl, len(todo), bili))
        titles = {s["id"]: s.get("title") or "" for s in sl.get("stories") or [] if isinstance(s, dict) and s.get("id")}
        for sid in todo:
            mp4 = mp4s[sid]
            cap = f"<b>{_e(sid)}</b> · {_e(titles.get(sid))}"
            if os.path.getsize(mp4) > TG_MAX_UPLOAD:
                send_text(f"{cap}\n⚠ 这条竖屏 {os.path.getsize(mp4) / 1e6:.0f} MB，超过 Telegram 机器人 50 MB 上限，没法发到手机；"
                          "在电脑上的分发包里拿（output/distribute/）。")
            else:
                send_video(mp4, cap, duration=probe(mp4))
            for m in story_messages(sid, posts):
                send_text(m)
            done.append(sid)
            sl.setdefault("video", {})["phone_pack"] = {"sent": list(done),
                                                        "sent_at": datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds")}
            _save(sl, path)                           # 每发完一件就记：中途挂了重跑只补剩下的
    except Exception as e:  # noqa: BLE001
        # 不回显 token：urllib 的错误里没有 URL，这里也只打原因
        log(f"警告：发到 Telegram 失败（{type(e).__name__}: {str(e)[:200]}），已发 {len(done)}/{len(sids)} 件，重跑只补剩下的。")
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
    ap.add_argument("--dry-run", action="store_true", help="出竖屏 + 打印要发的文案，不发")
    args = ap.parse_args()
    run(args.path, shots_dir=args.shots_dir, dry_run=args.dry_run)
    return 0


if __name__ == "__main__":
    sys.exit(main())
