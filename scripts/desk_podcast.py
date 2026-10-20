# -*- coding: utf-8 -*-
"""
编辑台 · 播客（主持单集）
══════════════════════════════════════════════════════════════════════════
作者每周自己录一期点评，在编辑台上传：本机转成 mp3 → 页面上试听 → 确认后推到 origin/main
（和 push_issue 一样用临时索引叠一个提交，不碰工作区、暂存区和当前分支），Vercel 随推送自动部署。

文件都在 .desk/host/<日期>/ 下（.desk 已被 git 忽略）：raw.<扩展名> 原始录音、episode.mp3 转码结果、meta.json 标题 / 简介 / 要点。
推上去的三样：data/podcast_episodes.json（索引）、site/podcast.xml（订阅源）、site/audio/host_<日期>.mp3。
"""

import os
import json
import subprocess
import threading

import desk_issues as DI
from desk_issues import DeskError
import build_podcast_feed as P
import add_host_episode as H

MAX_UPLOAD = 400 * 1024 * 1024
EXTS = (".m4a", ".mp3", ".wav", ".aac", ".aif", ".aiff", ".flac", ".ogg", ".opus", ".caf")
INDEX_PATH = f"data/{P.INDEX_NAME}"
FEED_PATH = f"site/{P.FEED_NAME}"
LIMITS = {"title": 200, "description": 600, "notes": 3000}
CHUNK = 1024 * 1024
_UPLOAD_LOCK = threading.Lock()      # 同一时间只处理一个上传（收文件 + 转码），不占编辑台的全局写锁


def folder(date):
    return os.path.join(DI.desk_dir(), "host", DI.check_date(date))


def episode_path(date):
    return os.path.join(folder(date), "episode.mp3")


def _meta_path(date):
    return os.path.join(folder(date), "meta.json")


def load_meta(date):
    try:
        with open(_meta_path(date), encoding="utf-8") as f:
            m = json.load(f)
    except (OSError, ValueError):
        m = {}
    m = m if isinstance(m, dict) else {}
    return {k: str(m.get(k) or "") for k in ("title", "description", "notes", "file")}


def save_meta(date, meta, file=None):
    """只收 title / description / notes（file 是上传时记的原文件名，只有 save_upload 能改）。"""
    cur = load_meta(date)
    if file is not None:
        cur["file"] = file
    for k, n in LIMITS.items():
        if k in meta:
            v = str(meta.get(k) or "")
            if len(v) > n:
                raise DeskError(f"「{ {'title': '标题', 'description': '一句话简介', 'notes': '要点'}[k] }」太长了（最多 {n} 字）")
            cur[k] = v
    os.makedirs(folder(date), exist_ok=True)
    tmp = _meta_path(date) + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(cur, f, ensure_ascii=False, indent=2)
    os.replace(tmp, _meta_path(date))
    return cur


def _clear_audio(date):
    d = folder(date)
    if os.path.isdir(d):
        for n in os.listdir(d):
            if n.startswith("raw") or n == "episode.mp3" or n.endswith(".part") or n.endswith(".part.mp3"):
                try:
                    os.remove(os.path.join(d, n))
                except OSError:
                    pass


def save_upload(date, filename, stream, length, runner=None):
    with _UPLOAD_LOCK:
        return _save_upload(date, filename, stream, length, runner)


def _save_upload(date, filename, stream, length, runner=None):
    """把请求体（stream，共 length 字节）存成 raw.<扩展名>，再转成 episode.mp3。返回 state(date)。
    任何一步失败都不留半截文件：旧的录音（如果有）只在新的收齐、转码成功之后才被换掉。"""
    date = DI.check_date(date)
    ext = os.path.splitext(os.path.basename(filename or ""))[1].lower()
    if ext not in EXTS:
        raise DeskError(f"不认识的录音格式「{ext or '无扩展名'}」，支持：{' '.join(EXTS)}")
    if length <= 0:
        raise DeskError("没收到录音内容")
    if length > MAX_UPLOAD:
        raise DeskError(f"文件太大了（上限 {MAX_UPLOAD // 1024 // 1024} MB）。先在语音备忘录 / 剪映里导出成 m4a 再传。")
    d = folder(date)
    os.makedirs(d, exist_ok=True)
    part, got = os.path.join(d, "upload.part"), 0
    try:
        with open(part, "wb") as f:
            while got < length:
                chunk = stream.read(min(CHUNK, length - got))
                if not chunk:
                    break
                f.write(chunk)
                got += len(chunk)
        if got != length:
            raise DeskError("上传中断了（没收齐），请重新选一次文件。")
        new_raw = os.path.join(d, "new" + ext)
        os.replace(part, new_raw)
    finally:
        if os.path.exists(part):
            os.remove(part)
    new_mp3 = os.path.join(d, "new.mp3")
    try:
        try:
            P.encode_mp3(new_raw, new_mp3, runner or subprocess.run)
        except RuntimeError as e:
            raise DeskError(f"转码失败，多半不是有效的音频文件：{str(e)[-200:]}") from None
        except FileNotFoundError:
            raise DeskError("本机没找到 ffmpeg，装一下：brew install ffmpeg") from None
        dur = P.probe_duration(new_mp3)
        if not dur or dur < 1:
            raise DeskError("读不出音频时长，文件可能是空的或已损坏。")
        _clear_audio(date)
        os.replace(new_raw, os.path.join(d, "raw" + ext))
        os.replace(new_mp3, episode_path(date))
    finally:
        for n in (new_raw, new_mp3, new_mp3 + ".part.mp3"):
            if os.path.exists(n):
                os.remove(n)
    save_meta(date, {}, file=os.path.basename(filename))
    return state(date)


def remote_index():
    """origin/main 上的播客索引（上次 fetch 的结果）。读不出 → 空。"""
    _, raw = DI._blob(INDEX_PATH)
    try:
        idx = json.loads(raw) if raw else {}
    except ValueError:
        idx = {}
    return idx if isinstance(idx, dict) and isinstance(idx.get("episodes"), list) else {"episodes": []}


def state(date):
    date = DI.check_date(date)
    path = episode_path(date)
    has = os.path.isfile(path)
    dur = P.probe_duration(path) if has else None
    hosts = [e for e in remote_index()["episodes"] if P.ep_kind(e) == "host"]
    return {"ok": True, "date": date, "meta": load_meta(date), "has_audio": has,
            "bytes": os.path.getsize(path) if has else 0,
            "duration_sec": dur or 0, "duration_hms": P.hms(dur) if dur else "",
            "published": next((e["title"] for e in hosts if e.get("date") == date), ""),
            "hosts": [{"date": e.get("date"), "title": e.get("title"), "duration_hms": P.hms(e.get("duration_sec"))} for e in hosts],
            "feed_url": f"{DI.site_base()}/{P.FEED_NAME}"}


def publish(date, title, confirm=None):
    """把转好的 episode.mp3 + 索引 + 订阅源推到 main。标题 / 简介 / 要点用 meta.json 里存的（页面失焦时已保存）。
    返回 {"message", "commit", "feed_url"}。出错 → DeskError，什么都没推出去。"""
    date = DI.check_date(date)
    if confirm != date:
        raise DeskError("发布需要确认（confirm 应等于日期）")
    path = episode_path(date)
    if not os.path.isfile(path):
        raise DeskError("这个日期还没有上传录音。")
    meta = save_meta(date, {"title": title} if title is not None else {})
    size, dur = os.path.getsize(path), P.probe_duration(path) or 0
    base = DI.site_base()
    owner = DI.env_value("PODCAST_OWNER_EMAIL")
    try:
        ep = H.make_episode(date, meta["title"], meta["description"], meta["notes"], size, dur, base=base)
    except ValueError as e:
        raise DeskError(str(e).replace("（--title）", "").replace("--date", "日期")) from None
    with open(path, "rb") as f:
        mp3 = f.read()
    commit, last_err = None, ""
    for _ in range(2):                       # 被别的提交（比如当天的日播）抢先了 → 重取再来一次
        DI.fetch()
        parent = DI.tip()
        idx = remote_index()
        P.add_episode(idx, ep)
        files = {INDEX_PATH: json.dumps(idx, ensure_ascii=False, indent=2) + "\n",
                 FEED_PATH: P.build_feed(idx, base, owner_email=owner),
                 f"site/audio/{ep['audio']}": mp3}
        commit = DI._commit(parent, files, f"编辑台：主持单集 {date}")
        try:
            code, out, err = DI._git("push", DI.REMOTE, f"{commit}:refs/heads/{DI.BRANCH}", check=False, timeout=180)
        except DeskError as e:               # 超时：也许其实推上去了，查证后再下结论
            if DI._landed(commit):
                break
            raise DeskError(f"{e}。不确定这次有没有推上去，稍后刷新看「已发布」再决定要不要重发。") from None
        if code == 0:
            break
        commit, last_err = None, (err or out).strip()[:300]
    else:
        raise DeskError(f"推送到 {DI.BRANCH} 失败，录音还在本机：{last_err}")
    return {"ok": True, "commit": commit, "feed_url": f"{base}/{P.FEED_NAME}",
            "message": f"已发布「{ep['title']}」（{P.hms(dur)}，{size / 1e6:.1f} MB）。推送后 Vercel 会自动部署，约 1–2 分钟后订阅源里出现；"
                       f"Spotify / 小宇宙一般再等几十分钟到几小时才会抓到。"
                       + ("" if owner else "\n⚠ 还没设 PODCAST_OWNER_EMAIL（写进仓库根目录 .env），订阅源里没有 owner 邮箱，Spotify / Apple 认领节目时要用。")}
