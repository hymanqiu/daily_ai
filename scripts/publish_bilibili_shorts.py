#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
一手 AI 日报 · B站竖屏单件（news-video.yml 的 shorts job，YouTube Shorts 之后）
══════════════════════════════════════════════════════════════════════════
B站竖屏视频走的是同一个投稿接口，传上去自动进 App 的竖屏流。每期按选题分（story_score.shorts_picks，和 YouTube Shorts 同一套）挑最多 BILIBILI_SHORTS_MAX 件（默认 2；0 = 不投），
用和 YouTube Shorts 同一套 NeuronX 品牌的竖屏（output/video/<date>/vertical/<date>_sN_shorts.mp4；Shorts 那步出过就复用，
没有就用素材包现出），**按北京时间的固定时间点定时公开**：BILIBILI_SHORTS_TIMES（默认 "08:00,12:30"，早上通勤和午休），
取投稿后最早能用的那几个时间点，一条一个。日报荷兰 17:00 出 = 北京时间凌晨 0 点，横屏整期先上（publish_bilibili.py），
竖屏在当天早上和中午出现在粉丝动态里（2026-10-29 先试过「每隔 2 小时」，算出来是北京凌晨 2 点 / 4 点，没人看）。
B站定时最早是投稿后 2 小时（这里按 2 小时 15 分算），最晚 15 天。设 BILIBILI_SHORTS_TIMES=now = 审核通过就公开。

和横屏共用：扫码登录的 cookie（BILIBILI_COOKIES）、版权 / AI 创作声明（BILIBILI_COPYRIGHT + BILIBILI_EXTRA_FIELDS）、
分区、投稿接口（见 publish_bilibili.py 文件头）。文案见 build_distribute.bilibili_short_post（完整标题 + 摘要 + 原文 + 合成声音声明）。
每投上一条就记进分镜表 video.bilibili_shorts[<story id>]（重跑跳过已投的；要全部重投设 BILIBILI_REUPLOAD=1）。
连续投稿之间停 BILIBILI_SHORTS_PAUSE_SEC 秒（默认 30），一条失败就不再投后面的（多半是风控 / 登录，接着投只会更糟）。

GITHUB_OUTPUT 的 bili_shorts_ok：1（该投的都投了 / 都投过）/ skipped（没配 cookie、没装 biliup、BILIBILI_SHORTS_MAX=0）/ 0（失败）。
退出码恒为 0。

用法：
  python scripts/publish_bilibili_shorts.py data/video_2026-10-29.json             # 素材包要在 output/video/<date>/
  python scripts/publish_bilibili_shorts.py data/video_2026-10-29.json --dry-run   # 只打印每条的标题 / 简介 / 定时，不出片不投
"""

import os
import sys
import json
import time
import argparse
import datetime
import shutil
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import publish_bilibili as PB  # noqa: E402
import story_score  # noqa: E402
import build_distribute as BD  # noqa: E402

SHORTS_MAX_LIMIT = 4
DEFAULT_TIMES = "08:00,12:30"             # 北京时间：早上通勤、午休


def _fail(what, e):
    """同 publish_bilibili._fail（人话 + 该怎么办），但结果写 bili_shorts_ok。"""
    msg = f"{type(e).__name__}: {e}"[:300]
    print(f"警告：{what}（{msg}），不影响横屏、YouTube 和日报。", file=sys.stderr)
    h = PB.hint(msg)
    if h:
        print("  " + h, file=sys.stderr)
    PB._gh_output(bili_shorts_ok="0")


def shorts_settings(env=None):
    env = os.environ if env is None else env
    n = PB._env_int(env, "BILIBILI_SHORTS_MAX", 2)
    pause = PB._env_int(env, "BILIBILI_SHORTS_PAUSE_SEC", 30)
    if not 0 <= n <= SHORTS_MAX_LIMIT:
        raise ValueError(f"BILIBILI_SHORTS_MAX 要在 0～{SHORTS_MAX_LIMIT} 之间")
    if pause < 0:
        raise ValueError("BILIBILI_SHORTS_PAUSE_SEC 不能是负数")
    raw = (env.get("BILIBILI_SHORTS_TIMES") or DEFAULT_TIMES).strip().lower()
    times = None if raw == "now" else parse_times(raw)
    return {"max": n, "times": times, "pause": pause}


def parse_times(raw):
    """"08:00,12:30" → [(8, 0), (12, 30)]（排好序、去重）。写错 → ValueError（人话）。"""
    out = set()
    for part in raw.replace("，", ",").split(","):
        part = part.strip()
        if not part:
            continue
        try:
            h, m = (int(x) for x in part.split(":"))
            if not (0 <= h < 24 and 0 <= m < 60):
                raise ValueError
        except ValueError:
            raise ValueError(f"BILIBILI_SHORTS_TIMES 里的「{part}」不是 HH:MM（北京时间，比如 08:00,12:30；或者写 now）") from None
        out.add((h, m))
    if not out:
        raise ValueError("BILIBILI_SHORTS_TIMES 是空的：写北京时间，比如 08:00,12:30；或者写 now")
    return sorted(out)


def slot_times(times, n, now):
    """投稿后最早能用的 n 个时间点（北京时间 times，每天重复）→ 10 位时间戳列表。times=None → [None] * n（立即公开）。
    最早 now + 2 小时 15 分（B站定时下限 + 上传余量），最晚 15 天内。"""
    if times is None:
        return [None] * n
    start = now + PB.MIN_DELAY_SEC
    day0 = datetime.datetime.fromtimestamp(start, PB.BEIJING).date()
    out = []
    for d in range(16):
        day = day0 + datetime.timedelta(days=d)
        for h, m in times:
            ts = int(datetime.datetime(day.year, day.month, day.day, h, m, tzinfo=PB.BEIJING).timestamp())
            if start <= ts <= now + PB.MAX_DELAY_SEC:
                out.append(ts)
                if len(out) == n:
                    return out
    return out


def todo_stories(sl, n, redo=False):
    """按选题分挑出的 n 件（story_score.shorts_picks，和 YouTube Shorts 同一套）里还没投过的 story id。"""
    done = {} if redo else ((sl.get("video") or {}).get("bilibili_shorts") or {})
    ids = story_score.shorts_picks(sl, n)
    return [sid for sid in ids if sid not in done]


def short_path(sl, shots_dir, sid):
    slug = sl.get("date", "") + (f"_{sl['edition']}" if sl.get("edition") else "")
    return os.path.join(shots_dir, "vertical", f"{slug}_{sid}_shorts.mp4")


def _when(dtime):
    return datetime.datetime.fromtimestamp(dtime, PB.BEIJING).strftime("%m-%d %H:%M 北京时间") if dtime else "审核通过后立即"


def _save(sl, path):
    with open(path, "w", encoding="utf-8") as f:
        json.dump(sl, f, ensure_ascii=False, indent=2)


def run(path, shots_dir=None, dry_run=False, sg=None, build=None, now=None, sleep=time.sleep, log=print):
    """sg = stream_gears（测试传假的）；build = build_vertical_video.build（测试传假的）。返回 bili_shorts_ok 的值。"""
    # 投稿时会 chdir 到临时目录（upload.log 别落进仓库），之后写回分镜表必须用绝对路径
    # （2026-10-29 实跑：工作流传的是相对路径 data/video_<日期>.json，第一条投上后写记录时找不到文件、崩了，第二条没投）
    path = os.path.abspath(path)
    with open(path, encoding="utf-8") as f:
        sl = json.load(f)
    try:
        cfg, sc = PB.settings(), shorts_settings()
    except ValueError as e:
        _fail("B站竖屏的设置不对", e)
        return "0"
    if not sc["max"]:
        log("BILIBILI_SHORTS_MAX=0 → 不投 B站竖屏。")
        PB._gh_output(bili_shorts_ok="skipped")
        return "skipped"
    todo = todo_stories(sl, sc["max"], redo=os.environ.get("BILIBILI_REUPLOAD") == "1")
    if not todo:
        log("B站竖屏：前几件都投过了（要重投设 BILIBILI_REUPLOAD=1）。")
        PB._gh_output(bili_shorts_ok="1")
        return "1"
    digest = PB.YT.load_inputs(path)[1]
    now = time.time() if now is None else now
    # 时间点按挑出的 N 件里的位置分：补投第 2 件时它拿第 2 个时间点（12:30），不和已投的第 1 件抢 08:00
    first = story_score.shorts_picks(sl, sc["max"])
    slots = slot_times(sc["times"], len(first), now)
    plan = []
    for sid in todo:
        i = first.index(sid)
        post = BD.bilibili_short_post(sl, digest, sid)
        dtime = slots[i] if i < len(slots) else None
        plan.append((sid, post, dtime))
        log(f"B站竖屏 {sid}：{post['title']}\n  公开：{_when(dtime)}\n  标签：{','.join(post['tags'])}"
            + "".join(f"\n  ⚠ {w}" for w in post["warns"]))
    if dry_run:
        for sid, post, _ in plan:
            log(f"\n[{sid}]\n{post['description']}")
        return "dry-run"
    with tempfile.TemporaryDirectory(prefix="bili_shorts_") as tmp:
        cookie = PB.cookie_file_from_env(tmp)
        if not cookie:
            log("未配置 BILIBILI_COOKIES → 跳过 B站竖屏。")
            PB._gh_output(bili_shorts_ok="skipped")
            return "skipped"
        if sg is None:
            try:
                import stream_gears as sg
            except ImportError:
                log("没装 biliup（pip install --no-deps biliup==1.2.9）→ 跳过 B站竖屏。")
                PB._gh_output(bili_shorts_ok="skipped")
                return "skipped"
        slug = sl.get("date", "") + (f"_{sl['edition']}" if sl.get("edition") else "")
        shots_dir = os.path.abspath(shots_dir or os.path.join(PB.YT.OUTPUT_BASE, "video", slug))
        missing = [sid for sid in todo if not os.path.isfile(short_path(sl, shots_dir, sid))]
        import build_short as BS
        for sid in list(missing):            # 有精修版（2026-11-05 起优先）→ 复制过来，不再从横屏里切
            p = BS.polished(sl, shots_dir, sid)
            if p:
                os.makedirs(os.path.dirname(short_path(sl, shots_dir, sid)), exist_ok=True)
                shutil.copyfile(p["video"], short_path(sl, shots_dir, sid))
                missing.remove(sid)
        if missing:                          # Shorts 那步没出（都传过 YouTube、重跑）、也没有精修版 → 用素材包现出
            try:
                if build is None:
                    import build_vertical_video as VV
                    build = VV.build
                build(sl, shots_dir, os.path.join(shots_dir, "vertical"), stories=missing, brand="neuronx")
            except Exception as e:  # noqa: BLE001
                _fail("B站竖屏没出成（出竖屏失败）", e)
                return "0"
        cwd = os.getcwd()
        os.chdir(tmp)                        # 同横屏：stream_gears 的 upload.log 写进临时目录
        ok, n_done = True, 0
        try:
            try:
                sg.login_by_cookies(cookie)
            except Exception as e:  # noqa: BLE001
                _fail("B站登录失败（cookie 失效？）", e)
                ok = False
            for i, (sid, post, dtime) in enumerate(plan if ok else []):
                mp4 = short_path(sl, shots_dir, sid)
                if not os.path.isfile(mp4):
                    _fail(f"B站竖屏 {sid} 没有文件", FileNotFoundError(mp4))
                    ok = False
                    break
                if i:
                    sleep(sc["pause"])       # 连着投之间停一下，别被当成刷稿
                try:
                    bvid = PB.upload_capture(sg, [mp4], cookie, post["title"], tid=cfg["tid"], tid_v2=cfg["tid_v2"],
                                             tag=",".join(post["tags"]), copyright=cfg["copyright"], desc=post["description"],
                                             cover="", dtime=dtime, extra_fields=cfg["extra_fields"], submit=cfg["submit"])
                except Exception as e:  # noqa: BLE001
                    _fail(f"B站竖屏 {sid} 投稿失败（后面的不投了）", e)
                    ok = False
                    break
                stamp = datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds")
                sl.setdefault("video", {}).setdefault("bilibili_shorts", {})[sid] = {
                    "submitted_at": stamp, "title": post["title"], "submit": cfg["submit"], "bvid": bvid,
                    "publish_at": (datetime.datetime.fromtimestamp(dtime, datetime.timezone.utc).isoformat(timespec="seconds")
                                   if dtime else "")}
                _save(sl, path)              # 每投上一条就记：后面那条失败、重跑时这条不会重投
                n_done += 1
                log(f"✅ B站竖屏 {sid} 已投 {bvid or '（日志里没认出 bvid）'}（{_when(dtime)}公开）")
        finally:
            os.chdir(cwd)
    PB._gh_output(bili_shorts_ok="1" if ok else "0")
    if n_done and not cfg["declared"]:   # 带了 AI 声明就不单独提醒（2026-11-01 起；每日汇总里有「B站竖屏」那一行）
        try:
            import notify_author
            lines = "".join(f"<li>{post['title']}：{_when(dtime)}公开</li>" for sid, post, dtime in plan[:n_done])
            notify_author.send(f"B站竖屏已投 {n_done} 条" + ("（带 AI 声明）" if cfg["declared"] else "：没带 AI 声明"),
                               f"<p>{sl.get('date', '')} 的竖屏单件：</p><ul>{lines}</ul>"
                               f"<p>稿件管理：<a href=\"{PB.MANAGE_URL}\">{PB.MANAGE_URL}</a></p>",
                               to=[notify_author.author_address()], label="bilibili_shorts")
        except Exception as e:  # noqa: BLE001  提醒发不出去不影响结果
            log(f"警告：B站竖屏的提醒没发出去（{str(e)[:200]}）。")
    return "1" if ok else "0"


def main():
    ap = argparse.ArgumentParser(description="每期前几件事的竖屏投到 B站（错开定时公开）")
    ap.add_argument("path", help="data/video_<date>.json")
    ap.add_argument("--shots-dir", help="素材包目录（默认 output/video/<date>/）")
    ap.add_argument("--dry-run", action="store_true", help="只打印每条的标题 / 简介 / 定时，不出片不投")
    args = ap.parse_args()
    run(args.path, shots_dir=args.shots_dir, dry_run=args.dry_run)
    return 0


if __name__ == "__main__":
    sys.exit(main())
