#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
一手 AI 日报 · B站投稿（新闻视频，YouTube 之后；news-video.yml 调用）
══════════════════════════════════════════════════════════════════════════
B站没有个人能直接用的发布接口，这里用 biliup 的 Python 绑定 stream_gears（`pip install --no-deps biliup==1.2.9`，
只要它的原生扩展，不要整套录播程序），用扫码登录存下的 cookie 投稿：
  - 标题 / 简介 / 标签：和分发包 B站.txt 同一份（build_distribute.bilibili_post：YouTube 那套，按 B站上限截好）；
  - 封面：片头卡 intro.png（没有就用 YouTube 缩好的 jpg）做成「4:3 安全」的 16:9 封面（bili_cover：卡片缩到中间 4:3 那块、
    四周铺模糊底），B站居中裁 4:3 时标题不会被切掉；
  - 分区 BILIBILI_TID（默认 231 = 科技 · 计算机技术，老分区号；新版分区号 BILIBILI_TID_V2 可选），版权 BILIBILI_COPYRIGHT（默认 1 自制，配 AI 声明时是 3）；
  - **AI 创作声明要在投稿时带上**（2026-10-29 实测：投稿后网页上「创作声明」是灰的、改不了）。作者在网页投稿时选了声明、
    抓到的请求是 "copyright": 3 + "creation_statement": {"id": 1}：仓库变量 BILIBILI_COPYRIGHT=3、
    BILIBILI_EXTRA_FIELDS={"creation_statement":{"id":1}}。没设就照旧自制（copyright=1）、不带声明，提醒里会写明。
  - **定时发布**：默认投稿后 BILIBILI_DELAY_HOURS=3 小时才公开（B站要求 2 小时～15 天），给作者留出核对 / 删掉的时间。
    设 0 = 审核通过就公开。
  - 投稿接口 BILIBILI_SUBMIT：web（默认，biliup 的默认）/ app / bcutandroid。2026 年有人报 web 接口常回 603
    （「系统检测到异常行为」，账号级风控）：遇到就换 app 或 bcutandroid，或改到本机跑。
  - 成功后把 {submitted_at, publish_at, title, submit, bvid, url} 写回分镜表 video.bilibili（stream_gears 不返回 bvid，
    upload_capture 从它打的日志里认出来；auto_stats.py 每天按 bvid 抓播放 / 点赞）；
    已有这条记录就不再投（重跑新闻视频时常见），确实要再投一次设 BILIBILI_REUPLOAD=1。

诚实边界：退出码恒为 0，绝不阻断发布；结局写进 GITHUB_OUTPUT 的 bili_ok：
  - bili_ok=1        投稿成功（或这期已经投过）
  - bili_ok=skipped  没配 BILIBILI_COOKIES / 没装 biliup → 跳过（作者的选择，不算失败）
  - bili_ok=0        cookie 失效、找不到成片、投稿抛异常（异常前 300 字进 stderr）
news-video.yml 看到成片已出但 bili_ok=0 会把运行标红并发告警。

一次性登录（本机，手机 B站 App 扫码）：
  pip install --no-deps biliup==1.2.9 && pip install qrcode     # qrcode 只用来在终端里画二维码
  python scripts/publish_bilibili.py --login                    # 存到 ~/.config/daily_ai/bilibili_cookies.json
  gh secret set BILIBILI_COOKIES < ~/.config/daily_ai/bilibili_cookies.json

用法：
  python scripts/publish_bilibili.py data/video_2026-10-29.json             # 投稿（CI 里 BILIBILI_COOKIES 是 cookie 文件内容）
  python scripts/publish_bilibili.py data/video_2026-10-29.json --dry-run   # 只打印标题 / 简介 / 标签 / 定时，不投
  python scripts/publish_bilibili.py --login [--cookie-file 路径]           # 扫码登录
"""

import os
import re
import sys
import json
import time
import subprocess
import argparse
import datetime
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import publish_youtube as YT  # noqa: E402
import build_distribute as BD  # noqa: E402

DEFAULT_COOKIE_FILE = os.path.join(os.path.expanduser("~"), ".config", "daily_ai", "bilibili_cookies.json")
DEFAULT_TID = 231                         # 科技 · 计算机技术（老分区号；B站会映射到新分区，首投后在创作中心核对）
MIN_DELAY_SEC = 2 * 3600 + 15 * 60        # B站定时发布最早是提交后 2 小时；上传本身要几分钟，留 15 分钟余量
MAX_DELAY_SEC = 15 * 86400 - 3600
SUBMITS = ("web", "app", "bcutandroid")
COPYRIGHTS = (1, 2, 3)                    # 1 自制、2 转载；3 是 2026-10 网页投稿选了「创作声明」后发出的值（作者抓包），配合 creation_statement
# stream_gears 自己有参数的字段：extra_fields 是平铺进投稿请求的，再写一遍会出现两个同名键（B站认哪个说不准）→ 拒绝
FIRST_CLASS = ("title", "tid", "tid_v2", "tag", "copyright", "source", "desc", "dynamic", "cover", "dtime", "videos",
               "no_reprint", "up_close_reply", "up_selection_reply", "up_close_danmu", "dolby", "lossless_music")
BEIJING = datetime.timezone(datetime.timedelta(hours=8))
MANAGE_URL = "https://member.bilibili.com/platform/upload-manager/article"


def _gh_output(**kv):
    gh_out = os.environ.get("GITHUB_OUTPUT")
    if not gh_out:
        return
    with open(gh_out, "a", encoding="utf-8") as f:
        for k, v in kv.items():
            f.write(f"{k}={v}\n")


def _env_int(env, name, default):
    raw = (env.get(name) or "").strip()
    if not raw:
        return default
    try:
        return int(float(raw))
    except ValueError:
        raise ValueError(f"{name}={raw!r} 不是数字") from None


def settings(env=None):
    """读环境变量 → 投稿参数。不合法 → ValueError（人话）。env 默认 os.environ（测试传字典）。"""
    env = os.environ if env is None else env
    tid = _env_int(env, "BILIBILI_TID", DEFAULT_TID)
    tid_v2 = _env_int(env, "BILIBILI_TID_V2", 0) or None
    delay_h = _env_int(env, "BILIBILI_DELAY_HOURS", 3)
    copyright_ = _env_int(env, "BILIBILI_COPYRIGHT", 1)
    if copyright_ not in COPYRIGHTS:
        raise ValueError(f"BILIBILI_COPYRIGHT={copyright_} 只能是 1（自制）/ 2（转载）/ 3（带创作声明）")
    submit = (env.get("BILIBILI_SUBMIT") or "web").strip().lower()
    if submit not in SUBMITS:
        raise ValueError(f"BILIBILI_SUBMIT={submit!r} 只能是 {' / '.join(SUBMITS)}")
    extra = (env.get("BILIBILI_EXTRA_FIELDS") or "").strip()
    fields = {}
    if extra:
        try:
            fields = json.loads(extra)
            if not isinstance(fields, dict):
                raise ValueError
        except ValueError:
            raise ValueError("BILIBILI_EXTRA_FIELDS 要是一个 JSON 对象，比如 {\"字段\": 1}") from None
        dup = [k for k in fields if k in FIRST_CLASS]
        if dup:
            raise ValueError(f"BILIBILI_EXTRA_FIELDS 里别写 {', '.join(dup)}：这些有专门的设置（版权用 BILIBILI_COPYRIGHT，分区用 BILIBILI_TID）")
    # 抓包里这两个是一起出现的：只设一个，B站会怎么处理不知道 → 拦下
    declared = "creation_statement" in fields
    if declared != (copyright_ == 3):
        raise ValueError("AI 创作声明要两个一起设：BILIBILI_COPYRIGHT=3 和 BILIBILI_EXTRA_FIELDS={\"creation_statement\":{\"id\":1}}"
                         f"（现在版权是 {copyright_}，附加字段里{'有' if declared else '没有'} creation_statement）")
    if delay_h < 0:
        raise ValueError("BILIBILI_DELAY_HOURS 不能是负数")
    return {"tid": tid, "tid_v2": tid_v2, "delay_h": delay_h, "submit": submit, "extra_fields": extra, "copyright": copyright_,
            "declared": declared}


def publish_time(delay_h, now=None):
    """定时发布的 10 位时间戳：0 → None（立即公开）；不足 2 小时按 2 小时 15 分算，超过 15 天按 15 天算。"""
    if not delay_h:
        return None
    now = time.time() if now is None else now
    sec = min(max(delay_h * 3600, MIN_DELAY_SEC), MAX_DELAY_SEC)
    return int(now + sec)


def cover_for(mp4):
    d = os.path.dirname(mp4)
    for name in ("intro.png", YT.THUMB_NAME):          # 片头卡原图分辨率更高，B站封面先用它（4:3 版要再缩一次）
        p = os.path.join(d, name)
        if os.path.isfile(p):
            return p
    return ""


BILI_COVER = "bilibili_cover.jpg"


def bili_cover(src, dst, runner=subprocess.run):
    """「4:3 安全」的 16:9 封面：片头卡缩到画面高度的 3/4、放在正中间（宽度正好是中间 4:3 那块），四周铺同一张图的模糊压暗版。
    B站另要一张 4:3 封面（网页投稿请求里的 cover43），不给就从 16:9 封面居中裁；原片头卡字靠左排，一裁就切掉标题开头
    （2026-10-28 实测：「5000万行证明代码」只剩「00万行证明代码」）。这样居中裁出来的 4:3 正好是整张卡。
    成功返回 dst，ffmpeg 不在 / 失败返回 src（照旧用原图）。"""
    vf = ("[0:v]split=2[a][b];[a]boxblur=24:2,eq=brightness=-0.22[bg];"
          "[b]scale=trunc(ih*4/3/2)*2:-2[fg];[bg][fg]overlay=(W-w)/2:(H-h)/2")
    try:
        r = runner(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-i", src, "-filter_complex", vf,
                    "-frames:v", "1", "-q:v", "3", dst], capture_output=True, timeout=120)
        if r.returncode == 0 and os.path.isfile(dst) and os.path.getsize(dst) > 0:
            return dst
        print(f"警告：B站封面没做成（{(r.stderr or b'').decode('utf-8', 'replace')[-200:]}），用原图。", file=sys.stderr)
    except (OSError, subprocess.SubprocessError) as e:
        print(f"警告：B站封面没做成（{e}），用原图。", file=sys.stderr)
    return src


_BVID_RE = (re.compile(r'"bvid":\s*String\("(BV[0-9A-Za-z]{10})"\)'), re.compile(r"\b(BV[0-9A-Za-z]{10})\b"))


def upload_capture(sg, *args, **kwargs):
    """调 sg.upload，顺便把 B站返回的 bvid 抓出来（stream_gears 不返回它，只在日志里打「ResponseData … "bvid": String("BV…")」）。
    日志是 Rust 直接写进 1 / 2 号文件描述符的，Python 层接不到：上传期间把两个描述符临时指到一个文件，结束后原样打回日志。
    返回 bvid，没认出来返回 ""；上传抛的异常照样抛出（日志也照样打回）。"""
    sys.stdout.flush()
    sys.stderr.flush()
    with tempfile.TemporaryFile() as cap:
        saved = (os.dup(1), os.dup(2))
        os.dup2(cap.fileno(), 1)
        os.dup2(cap.fileno(), 2)
        err = None
        try:
            sg.upload(*args, **kwargs)
        except Exception as e:  # noqa: BLE001  先把描述符还原、日志打回，再抛
            err = e
        finally:
            sys.stdout.flush()
            sys.stderr.flush()
            os.dup2(saved[0], 1)
            os.dup2(saved[1], 2)
            os.close(saved[0])
            os.close(saved[1])
        cap.seek(0)
        out = cap.read().decode("utf-8", "replace")
    if out:
        sys.stdout.write(out if out.endswith("\n") else out + "\n")
        sys.stdout.flush()
    if err is not None:
        raise err
    for rx in _BVID_RE:
        m = rx.search(out)
        if m:
            return m.group(1)
    return ""


def hint(msg):
    """常见失败给一句该怎么办。"""
    low = msg.lower()
    if "603" in msg or "异常行为" in msg:
        return ("B站风控（603，账号级）：仓库变量 BILIBILI_SUBMIT 换成 app 或 bcutandroid 再重跑；还不行就改到本机跑"
                "（python scripts/publish_bilibili.py data/video_<日期>.json），并去 B站 App 看账号有没有被要求实名 / 重新登录。")
    if "-101" in msg or "未登录" in msg or "not login" in low or "cookie" in low or "token" in low:
        return ("登录失效：本机重新 `python scripts/publish_bilibili.py --login` 扫码，"
                "再 `gh secret set BILIBILI_COOKIES < ~/.config/daily_ai/bilibili_cookies.json`，重跑这一期。")
    if "21566" in msg or "重复" in msg:
        return "B站说稿件重复：多半这期已经投过（去创作中心看看），不用再投。"
    return ""


def _fail(what, e):
    msg = f"{type(e).__name__}: {e}"[:300]
    print(f"警告：{what}（{msg}），不影响已发布的日报和 YouTube。", file=sys.stderr)
    h = hint(msg)
    if h:
        print("  " + h, file=sys.stderr)
    _gh_output(bili_ok="0")


def _notify(title, publish_at, sl_date, declared=False):
    """投上了：提醒作者核对（没带 AI 创作声明时，提醒在公开前处理）。尽力而为。"""
    try:
        import notify_author
    except Exception:  # noqa: BLE001
        return
    when = (datetime.datetime.fromtimestamp(publish_at, BEIJING).strftime("%m-%d %H:%M") + "（北京时间）"
            if publish_at else "审核通过后立即")
    if declared:
        body = (f"<p>{sl_date} 的日播已投到 B站：<b>{title}</b></p>"
                f"<p>{when}公开，已带 AI 创作声明。有空去 <a href=\"{MANAGE_URL}\">创作中心 · 稿件管理</a> 看一眼标题、封面、分区。</p>")
        subject = f"B站已投稿（带 AI 声明），{when}公开"
    else:
        body = (f"<p>{sl_date} 的日播已投到 B站：<b>{title}</b></p>"
                f"<p>{when}公开。<b>这条没带 AI 创作声明</b>（投稿后网页上改不了）：没设 BILIBILI_COPYRIGHT=3 和 "
                "BILIBILI_EXTRA_FIELDS={\"creation_statement\":{\"id\":1}}，见部署指南「自动投 B站」。"
                f"不想让它这样公开，就在公开前去 <a href=\"{MANAGE_URL}\">稿件管理</a> 删掉。</p>")
        subject = f"B站已投稿，{when}公开：没带 AI 声明"
    notify_author.send(subject, body, to=[notify_author.author_address()], label="bilibili")


def _write_back(video_path, video, rec):
    video.setdefault("video", {})["bilibili"] = rec
    try:
        with open(video_path, "w", encoding="utf-8") as f:
            json.dump(video, f, ensure_ascii=False, indent=2)
    except OSError as e:
        print(f"警告：B站记录没写回分镜表（{e}），重跑会再投一次。", file=sys.stderr)


def cookie_file_from_env(tmpdir):
    """CI：BILIBILI_COOKIES 是 cookie 文件的内容 → 写进临时目录（0600）；本机：BILIBILI_COOKIE_FILE 或默认路径。没有 → None。"""
    raw = (os.environ.get("BILIBILI_COOKIES") or "").strip()
    if raw:
        p = os.path.join(tmpdir, "cookies.json")
        fd = os.open(p, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(raw)
        return p
    p = os.path.abspath(os.environ.get("BILIBILI_COOKIE_FILE") or DEFAULT_COOKIE_FILE)
    return p if os.path.isfile(p) else None


def run(path, dry_run=False, sg=None, now=None):
    """投稿一期。sg = stream_gears 模块（测试传假的）。返回 bili_ok 的值。"""
    path = os.path.abspath(path) if path else path    # 投稿时会 chdir 到临时目录，写回分镜表要绝对路径
    if not (path and os.path.exists(path)):
        print(f"提示：找不到分镜表（{path}），没法投 B站。", file=sys.stderr)
        _gh_output(bili_ok="0")
        return "0"
    try:
        video, digest, mp4, video_path, _ = YT.load_inputs(path)
        if not video:
            raise ValueError("要给分镜表 data/video_<日期>.json（不是 digest）")
        post = BD.bilibili_post(video, digest)
        cfg = settings()
    except Exception as e:  # noqa: BLE001
        _fail("读分镜表 / 组投稿信息失败", e)
        return "0"
    prev = (video.get("video") or {}).get("bilibili") or {}
    if prev.get("submitted_at") and os.environ.get("BILIBILI_REUPLOAD") != "1" and not dry_run:
        print(f"这期已经投过 B站（{prev['submitted_at']}），跳过（要再投一次设 BILIBILI_REUPLOAD=1）。")
        _gh_output(bili_ok="1")
        return "1"
    dtime = publish_time(cfg["delay_h"], now=now)
    cover = cover_for(mp4) if mp4 else ""
    print(f"准备投 B站：{mp4}\n  标题：{post['title']}\n  分区：{cfg['tid']}" + (f"（新版 {cfg['tid_v2']}）" if cfg["tid_v2"] else "")
          + f"\n  标签：{','.join(post['tags'])}\n  封面：{cover or '（不设，B站自动截帧）'}\n  接口：{cfg['submit']}"
          + f"\n  版权：{cfg['copyright']}" + (f"\n  附加字段：{cfg['extra_fields']}" if cfg["extra_fields"] else "")
          + "\n  公开：" + (datetime.datetime.fromtimestamp(dtime, BEIJING).strftime("%Y-%m-%d %H:%M 北京时间") if dtime else "审核通过后立即"))
    for w in post["warns"]:
        print(f"  ⚠ {w}")
    if dry_run:
        print("\n" + post["description"])
        return "dry-run"
    if not (mp4 and os.path.exists(mp4)):
        print(f"提示：找不到成片 {mp4}，没法投 B站。", file=sys.stderr)
        _gh_output(bili_ok="0")
        return "0"
    with tempfile.TemporaryDirectory(prefix="bili_") as tmp:
        cookie = cookie_file_from_env(tmp)
        if not cookie:
            print("未配置 BILIBILI_COOKIES → 跳过 B站投稿（一次性扫码登录见 `python scripts/publish_bilibili.py --login`）。",
                  file=sys.stderr)
            _gh_output(bili_ok="skipped")
            return "skipped"
        if sg is None:
            try:
                import stream_gears as sg
            except ImportError:
                print("没装 biliup（pip install --no-deps biliup==1.2.9）→ 跳过 B站投稿。", file=sys.stderr)
                _gh_output(bili_ok="skipped")
                return "skipped"
        mp4, cover, cwd = os.path.abspath(mp4), (os.path.abspath(cover) if cover else ""), os.getcwd()
        if cover:
            cover = bili_cover(cover, os.path.join(tmp, BILI_COVER))
        os.chdir(tmp)                      # stream_gears 在当前目录写 upload.log（请求日志可能带 token）：写进临时目录，用完一起删
        try:
            try:
                sg.login_by_cookies(cookie)
            except Exception as e:  # noqa: BLE001
                _fail("B站登录失败（cookie 失效？）", e)
                return "0"
            try:
                bvid = upload_capture(sg, [mp4], cookie, post["title"], tid=cfg["tid"], tid_v2=cfg["tid_v2"],
                                      tag=",".join(post["tags"]), copyright=cfg["copyright"], desc=post["description"],
                                      cover=cover, dtime=dtime, extra_fields=cfg["extra_fields"], submit=cfg["submit"])
            except Exception as e:  # noqa: BLE001
                _fail("B站投稿失败", e)
                return "0"
        finally:
            os.chdir(cwd)
    rec = {"submitted_at": datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds"),
           "publish_at": (datetime.datetime.fromtimestamp(dtime, datetime.timezone.utc).isoformat(timespec="seconds")
                          if dtime else ""),
           "title": post["title"], "submit": cfg["submit"], "bvid": bvid,
           "url": f"https://www.bilibili.com/video/{bvid}" if bvid else ""}
    _write_back(video_path, video, rec)
    print(f"✅ 已投 B站 {bvid or '（日志里没认出 bvid）'}（{'定时 ' + rec['publish_at'] if dtime else '审核后公开'}）：稿件管理 {MANAGE_URL}")
    _gh_output(bili_ok="1")                # 先记成功：提醒发不出去也不能把已经投上的这次标成失败
    try:
        _notify(post["title"], dtime, video.get("date", ""), declared=cfg["declared"])
    except Exception as e:  # noqa: BLE001
        print(f"警告：投稿提醒没发出去（{str(e)[:200]}），记得自己去创作中心看一眼这条稿件。", file=sys.stderr)
    return "1"


def _qr_url(ret):
    """get_qrcode 返回的 JSON 里找扫码链接（字段名随 biliup 版本可能变：找第一个 http 开头的 url）。"""
    def walk(o):
        if isinstance(o, dict):
            for k, v in o.items():
                if k.lower() in ("url", "qrcode_url") and isinstance(v, str) and v.startswith("http"):
                    return v
                r = walk(v)
                if r:
                    return r
        elif isinstance(o, list):
            for v in o:
                r = walk(v)
                if r:
                    return r
        return None
    try:
        return walk(json.loads(ret))
    except ValueError:
        return None


def login(cookie_file):
    try:
        import stream_gears as sg
    except ImportError:
        sys.exit("先装 biliup：pip install --no-deps biliup==1.2.9")
    ret = sg.get_qrcode()
    url = _qr_url(ret)
    if not url:
        sys.exit(f"没认出扫码链接，B站返回：{ret[:300]}")
    try:
        import qrcode
        qr = qrcode.QRCode(border=1)
        qr.add_data(url)
        qr.print_ascii(invert=True)
    except ImportError:
        print("（装了 qrcode 就能直接在终端里画二维码：pip install qrcode）")
    print(f"用手机 B站 App 扫码（或把这个链接转成二维码）：\n{url}\n等你扫码确认…")
    cookie_file = os.path.abspath(cookie_file)
    os.makedirs(os.path.dirname(cookie_file), exist_ok=True)
    cwd = os.getcwd()
    with tempfile.TemporaryDirectory(prefix="bili_login_") as tmp:
        os.chdir(tmp)                      # 同投稿：upload.log 别落进仓库
        try:
            sg.login_by_qrcode(ret, file=cookie_file)
        finally:
            os.chdir(cwd)
    if not os.path.isfile(cookie_file):
        sys.exit(f"扫码像是成功了，但 {cookie_file} 没写出来；换个 --cookie-file 路径再试。")
    os.chmod(cookie_file, 0o600)
    print(f"✅ 登录成功，cookie 存在 {cookie_file}（别提交进仓库）。配进 GitHub：\n"
          f"  gh secret set BILIBILI_COOKIES < {cookie_file}")


def main():
    ap = argparse.ArgumentParser(description="把新闻视频投到 B站（带 AI 创作声明；投完提醒作者核对）")
    ap.add_argument("path", nargs="?", help="data/video_<date>.json")
    ap.add_argument("--dry-run", action="store_true", help="只打印标题 / 简介 / 标签 / 定时，不投")
    ap.add_argument("--login", action="store_true", help="一次性扫码登录，存 cookie 文件")
    ap.add_argument("--cookie-file", default=DEFAULT_COOKIE_FILE, help=f"--login 存到哪（默认 {DEFAULT_COOKIE_FILE}）")
    args = ap.parse_args()
    if args.login:
        login(args.cookie_file)
        return 0
    run(args.path or os.environ.get("VIDEO_JSON") or "", dry_run=args.dry_run)
    return 0


if __name__ == "__main__":
    sys.exit(main())
