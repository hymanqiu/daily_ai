#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
一手 AI 日报 · 手机发布包（竖屏 + 各平台文案 → 作者的 Telegram；news-video.yml 的 shorts job 调用）
══════════════════════════════════════════════════════════════════════════
视频号、抖音、小红书没有个人能用的发布接口，只能在手机 App 里发。这里把当天要发的那一条推到作者的 Telegram，
在手机上「保存视频 → 打开 App → 粘贴文案」就能发，不用开电脑。

2026-10-31 起国内三个平台每天只发一条（头条，build_short.pick_story），优先用精修版（build_short.py，同一个 job 里刚出的）：
  · 小红书：AI晨读 版竖屏 + 3:4 封面 + 小红书文案；
  · 抖音 / 视频号：NeuronX 版竖屏 + 封面 + 抖音、视频号两段文案（只有小红书用 AI晨读 人设）。
精修版没出成（output/video/<date>/short/ 里没有两个版本的成片）→ 改发试水版：同一件事从整期横屏切出来的竖屏
（build_vertical_video，两个品牌各一条），文案用分发包那份（抖音 / 视频号的结尾换成 NeuronX），说明里写明是试水版。

消息顺序：一条说明 → 小红书那组（视频、封面、文案）→ 抖音 / 视频号那组。视频超 50 MB（机器人上传上限）只发文案并提示。
标题、短标题放 <code>（手机上点一下就复制），正文 + 话题放 <pre>。封面用 sendDocument 发原图（sendPhoto 会压缩）。
每发完一组记进分镜表 video.phone_pack {mode, story, sent: [xhs, neuronx]}（重跑只补没发的；要全部重发设 PHONE_PACK_RESEND=1）。

诚实边界：退出码恒为 0，不阻断任何东西；GITHUB_OUTPUT 的 phone_ok：
  - phone_ok=1        都发了（或这期已经发过）
  - phone_ok=skipped  没配 TELEGRAM_BOT_TOKEN / TELEGRAM_CHAT_ID
  - phone_ok=0        精修版、试水版都没有，或 Telegram 报错（发到一半的，已发的照样记下）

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

TG_MAX_UPLOAD = 50 * 1000 * 1000          # Telegram 机器人 sendVideo 上限 50 MB
TG_TEXT_MAX = 4000                        # 单条消息 4096，留余量
SEND_GAP_SEC = 1.0                        # 同一个聊天大约每秒 1 条，连发十来条会被 429；每条之间隔一下
RETRY_AFTER_MAX = 60                      # 429 让等多久就等多久，但最多 60 秒、只重试一次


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


def multipart(fields, file_field, path, mime="video/mp4"):
    """(body, content_type)：普通字段 + 一个文件（整个读进内存；竖屏一条几十 MB 以内）。"""
    boundary = uuid.uuid4().hex
    out = []
    for k, v in fields.items():
        out.append(f"--{boundary}\r\nContent-Disposition: form-data; name=\"{k}\"\r\n\r\n{v}\r\n".encode("utf-8"))
    name = os.path.basename(path)
    out.append(f"--{boundary}\r\nContent-Disposition: form-data; name=\"{file_field}\"; filename=\"{name}\"\r\n"
               f"Content-Type: {mime}\r\n\r\n".encode("utf-8"))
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


def tg_document(path, caption, opener=urllib.request.urlopen):
    """原图发（封面）：sendPhoto 会压缩，sendDocument 不会。"""
    fields = {"chat_id": os.environ["TELEGRAM_CHAT_ID"].strip(), "caption": caption, "parse_mode": "HTML"}
    body, ctype = multipart(fields, "document", path, mime="image/png")
    req = urllib.request.Request(_url("sendDocument"), data=body, headers={"Content-Type": ctype}, method="POST")
    return _call(req, opener, 120)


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


PART_NAMES = {"xhs": "小红书 · AI晨读 版", "neuronx": "抖音 / 视频号 · NeuronX 版"}


def part_messages(blocks):
    """一组的文案：几个平台拼成一条；超过上限就一个平台一条（不能在 <pre> 中间切）。blocks = [(平台名, post)]。"""
    out = [platform_block(name, p) for name, p in blocks]
    if not out:
        return []
    one = "\n\n".join(out)
    return [one] if len(one) <= TG_TEXT_MAX else out


def header_message(sl, pack, bili):
    date = sl.get("date", "")
    kind = "精修版" if pack["mode"] == "short" else "试水版"
    lines = [f"📱 <b>{_e(date)} 手机发布包 · {kind}</b>：今天一条「{_e(pack['title'])}」",
             "· 小红书发 AI晨读 版；抖音、视频号发 NeuronX 版。" + ("封面图跟在视频后面，发布时选它当封面。" if pack["mode"] == "short" else ""),
             "· 都要勾 AI 生成声明（配音是合成声音）；保存原片再传，别用别的平台下载的带水印版本。",
             "· 建议定时到北京时间早上 7～9 点。"]
    if pack["mode"] != "short":
        lines.insert(1, "⚠ 精修版今天没出成（见新闻视频运行日志），先发从整期横屏切出来的试水版。")
    if bili:
        lines.append("B站已自动投了整期横屏（有没有带 AI 声明看那条 B站提醒）。")
    for w in pack.get("warnings") or []:
        lines.append(f"⚠ {_e(w)}")
    return "\n".join(lines)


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
    cover = lambda b: os.path.join(d, files[b]["cover"]) if os.path.exists(os.path.join(d, files[b].get("cover") or "-")) else None  # noqa: E731
    return {"mode": "short", "story": meta.get("story"), "title": meta.get("title") or "", "warnings": meta.get("warnings") or [],
            "parts": {"xhs": {"video": os.path.join(d, files["xhs"]["video"]), "cover": cover("xhs"),
                              "blocks": [("小红书", _post(ps.get("xhs") or {}))]},
                      "neuronx": {"video": os.path.join(d, files["neuronx"]["video"]), "cover": cover("neuronx"),
                                  "blocks": [("抖音", _post(ps.get("douyin") or {})), ("视频号", _post(ps.get("channels") or {}, True))]}}}


def trial_pack(sl, shots_dir, build, digest):
    """试水版：头条从整期横屏切出来的竖屏（两个品牌各一条）+ 分发包那份文案；抖音 / 视频号的结尾换成 NeuronX。"""
    import build_short as BS
    import build_distribute as BD
    import build_xhs as BX
    sid = BS.pick_story(sl)
    out_dir = os.path.join(shots_dir, "vertical")
    xhs = build(sl, shots_dir, out_dir, stories=[sid], brand="xhs")[0]
    nx = build(sl, shots_dir, out_dir, stories=[sid], brand="neuronx")[0]
    posts = BD.posts(sl, digest, {"horizontal": None, "vertical": {sid: os.path.basename(xhs)}})
    pick = lambda k: dict(next((x for x in posts.get(k) or [] if x.get("story") == sid), {}))  # noqa: E731
    dy, ch = pick("douyin"), pick("channels")
    for p in (dy, ch):
        p["description"] = (p.get("description") or "").replace(BX.OUTRO_LINE_ZH, BS.NEURONX_OUTRO)
    title = next((s.get("title") for s in sl.get("stories") or [] if s.get("id") == sid), "") or ""
    return {"mode": "trial", "story": sid, "title": title, "warnings": [],
            "parts": {"xhs": {"video": xhs, "cover": None, "blocks": [("小红书", pick("xiaohongshu"))]},
                      "neuronx": {"video": nx, "cover": None, "blocks": [("抖音", dy), ("视频号", ch)]}}}


# ─────────────────────────────────────────────────────────
# 主流程
# ─────────────────────────────────────────────────────────
def _save(sl, path):
    with open(path, "w", encoding="utf-8") as f:
        json.dump(sl, f, ensure_ascii=False, indent=2)


def _digest(sl):
    p = os.path.join(YT.DATA, f"digest_{sl.get('date', '')}.json")
    return json.load(open(p, encoding="utf-8")) if os.path.exists(p) else {"date": sl.get("date", "")}


def run(path, shots_dir=None, dry_run=False, build=None, send_text=None, send_video=None, send_doc=None, probe=None, log=print):
    """build / send_text / send_video / send_doc / probe 默认是真的（测试替换）。返回 phone_ok 的值。"""
    import build_vertical_video as VV
    build = build or VV.build
    send_text = send_text or tg_text
    send_video = send_video or tg_video
    send_doc = send_doc or tg_document
    probe = probe or VV.V.probe
    with open(path, encoding="utf-8") as f:
        sl = json.load(f)
    if not dry_run and not configured():
        log("未配置 TELEGRAM_BOT_TOKEN / TELEGRAM_CHAT_ID → 跳过手机发布包。")
        YT._gh_output(phone_ok="skipped")
        return "skipped"
    slug = sl.get("date", "") + (f"_{sl['edition']}" if sl.get("edition") else "")
    shots_dir = os.path.abspath(shots_dir or os.path.join(VV.V.OUTPUT_BASE, "video", slug))
    try:
        pack = short_pack(sl, shots_dir)
        if pack is None:
            log("精修版不在 → 改发试水版。")
            pack = trial_pack(sl, shots_dir, build, _digest(sl))
    except Exception as e:  # noqa: BLE001
        log(f"警告：手机发布包没做成（精修版不在、试水版也没出成：{str(e)[:300]}）。")
        YT._gh_output(phone_ok="0")
        return "0"
    rec = (sl.get("video") or {}).get("phone_pack") or {}
    same = rec.get("mode") == pack["mode"] and rec.get("story") == pack["story"]
    done = [] if os.environ.get("PHONE_PACK_RESEND") == "1" or not same else list(rec.get("sent") or [])
    todo = [k for k in ("xhs", "neuronx") if k not in done]
    if not todo:
        log("手机发布包：这期已经发过（要重发设 PHONE_PACK_RESEND=1）。")
        YT._gh_output(phone_ok="1")
        return "1"
    bili = bool(((sl.get("video") or {}).get("bilibili") or {}).get("submitted_at"))
    if dry_run:
        log(header_message(sl, pack, bili))
        for k in todo:
            part = pack["parts"][k]
            log(f"\n[{PART_NAMES[k]}] {part['video']}" + (f" + 封面 {part['cover']}" if part["cover"] else ""))
            for m in part_messages(part["blocks"]):
                log(m)
        return "dry-run"
    ok = True
    try:
        if not done:                                  # 补发剩下一组时不再重复说明
            send_text(header_message(sl, pack, bili))
        for k in todo:
            part = pack["parts"][k]
            cap = f"<b>{_e(PART_NAMES[k])}</b> · {_e(pack['title'])}"
            mp4 = part["video"]
            if os.path.getsize(mp4) > TG_MAX_UPLOAD:
                send_text(f"{cap}\n⚠ 这条竖屏 {os.path.getsize(mp4) / 1e6:.0f} MB，超过 Telegram 机器人 50 MB 上限，没法发到手机；"
                          "在电脑上的素材包里拿（output/video/<日期>/short/）。")
            else:
                send_video(mp4, cap, duration=probe(mp4))
            if part["cover"]:
                send_doc(part["cover"], f"{_e(PART_NAMES[k])} · 封面（3:4）")
            for m in part_messages(part["blocks"]):
                send_text(m)
            done.append(k)
            sl.setdefault("video", {})["phone_pack"] = {
                "mode": pack["mode"], "story": pack["story"], "sent": list(done),
                "sent_at": datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds")}
            _save(sl, path)                           # 每发完一组就记：中途挂了重跑只补剩下的
    except Exception as e:  # noqa: BLE001
        # 不回显 token：urllib 的错误里没有 URL，这里也只打原因
        log(f"警告：发到 Telegram 失败（{type(e).__name__}: {str(e)[:200]}），已发 {len(done)}/2 组，重跑只补剩下的。")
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
