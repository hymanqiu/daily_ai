#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
每天的汇总消息（Telegram）：出刊、发布、日播、播客、YouTube、Shorts 哪些 ✅ 哪些 ❌
══════════════════════════════════════════════════════════════════════════
daily-report.yml 在出刊 / 发布 / 新闻视频工作流结束时触发（workflow_run），读仓库里当天的期次、视频记录、
播客订阅源和用量记录，拼成一条消息发给作者。什么时候发：
  · 新闻视频跑完（不论成败）→ 发完整汇总（一天的最后一步）；
  · 出刊失败，或出刊后停在草稿（没自动发布）→ 马上发，标明卡在哪；
  · 发布失败 → 马上发；
  · 其余（出刊成功并已触发发布、发布成功并已触发日播）→ 不发，等后面那一步。

  📰 一手 AI 日报 · 10月26日
  ✅ 出刊：6 条（v2）· 事实核对 0 处问题
  ✅ 发布：网站已更新 · 订阅邮件已群发
  ✅ 日播：2:38 · 质检通过（1 处警告）
  ✅ 播客：已进订阅源（2:37）
  ✅ YouTube：youtu.be/xxxx
  ❌ Shorts：0/4 → 查看运行
  ✅ B站横屏：BV1xxxx · 审核过就公开（带 AI 声明）
  ✅ B站竖屏：2/2 · 08:00 / 12:30 公开（北京）
  ✅ 手机发布包：4/4 已发到 Telegram
  ⚠️ 请核对数字：2 条
  💰 今天 tokens 7.2 万 · 配音 1,200 字
  🎙 豆包 2.0 额度：剩 16,600 字（约 16 期）

用法：
  python scripts/daily_report.py                       # 工作流里：按 EVENT_* 环境变量判断要不要发
  python scripts/daily_report.py --date 2026-10-26 --print   # 本机：只打印，不发
  环境变量：EVENT_PATH（触发的工作流文件）、EVENT_CONCLUSION、EVENT_URL、EVENT_CREATED_AT、TELEGRAM_BOT_TOKEN、TELEGRAM_CHAT_ID
"""

import os
import re
import sys
import json
import html
import argparse
import datetime
import subprocess

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE)
import usage_log  # noqa: E402
import notify_author  # noqa: E402
import story_score  # noqa: E402

DATA = os.environ.get("DAILY_AI_DATA_DIR") or os.path.join(ROOT, "data")
OK, BAD, WARN, NA = "✅", "❌", "⚠️", "⏸"


def load(path):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


def mmss(sec):
    sec = int(round(float(sec or 0)))
    return f"{sec // 60}:{sec % 60:02d}"


def wan(n):
    n = int(n or 0)
    return f"{n / 1e4:.1f} 万" if n >= 1e4 else f"{n:,}"


def link(url, text="查看运行"):
    return f'<a href="{html.escape(url)}">{html.escape(text)}</a>' if url else ""


def tts2_quota_line(date, data_dir=DATA, config_dir=None):
    """豆包 2.0 免费额度还剩多少：config/metrics.json 的 tts2_quota（起点）+ 用量记录里之后各天 provider=doubao2 的字数。
    没配就返回 None。快用完 / 用完时前面换成 ⚠️。
    免费额度用完后按量计费（price_per_10k 元 / 万字）：配了 topup_yuan（作者在火山引擎账户里充的钱）就估一下还剩多少元、
    约几期（只按日播配音的字数估，账户里别的扣费不算；以控制台为准），低于 warn_below_yuan 换成 ⚠️ 提醒再充。"""
    cfg = (load(os.path.join(config_dir or os.path.join(ROOT, "config"), "metrics.json")) or {}).get("tts2_quota")
    if not isinstance(cfg, dict) or not cfg.get("free_chars"):
        return None
    base, after = os.path.join(data_dir, "usage"), str(cfg.get("counted_after") or "")
    used = int(cfg.get("used_before") or 0)
    days = sorted(d for d in (os.listdir(base) if os.path.isdir(base) else []) if after < d <= date)
    per_day = []
    for d in days:
        n = sum(r.get("chars") or 0 for r in usage_log.read_day(d, base=base) if r.get("kind") == "tts" and r.get("provider") == "doubao2")
        used += n
        if n:
            per_day.append(n)
    left = int(cfg["free_chars"]) - used
    ep = sum(per_day[-7:]) / len(per_day[-7:]) if per_day else 1000
    if left <= 0:
        price, topup = float(cfg.get("price_per_10k") or 3), cfg.get("topup_yuan")
        if not topup:
            return f"{WARN} 豆包 2.0 免费额度已用完（超出 {-left:,} 字，按量计费中）"
        remain = float(topup) - (-left) / 10000 * price
        if remain <= 0:
            return f"{WARN} 豆包 2.0：充值的 {topup} 元按估算已用完（按量 {price:g} 元/万字），去火山引擎看余额、再充值"
        warn = remain < float(cfg.get("warn_below_yuan") or 5)
        return (f"{WARN if warn else '🎙'} 豆包 2.0：按量计费（{price:g} 元/万字），充值 {topup} 元约剩 {remain:.1f} 元"
                f"（约 {int(remain / (ep / 10000 * price))} 期）" + ("，快用完了，去火山引擎充值" if warn else ""))
    return f"{WARN if left < int(cfg.get('warn_below') or 0) else '🎙'} 豆包 2.0 额度：剩 {left:,} 字（约 {int(left // ep)} 期）"


BEIJING = datetime.timezone(datetime.timedelta(hours=8))


def _bj(iso):
    """B站定时公开时间（UTC ISO）→ 北京时间 HH:MM；没有 → ""。"""
    try:
        return datetime.datetime.fromisoformat(str(iso).replace("Z", "+00:00")).astimezone(BEIJING).strftime("%H:%M")
    except ValueError:
        return ""


def thin_material_line(d, date):
    """工作日 AINews 没更新（素材里一条都没有）→ 提醒一句：这天主力素材缺席，选题多半偏薄（2026-11-16 就是）。
    周末 AINews 本来不发，不提醒；老期数没有 source_stats，不提醒。"""
    ss = d.get("source_stats") if isinstance(d.get("source_stats"), dict) else None
    try:
        weekday = datetime.date.fromisoformat(date).weekday()
    except ValueError:
        return None
    if not ss or weekday >= 5:
        return None
    if any(s.get("name") == "AINews" and s.get("entries") for s in ss.get("sources") or []):
        return None
    p = d.get("pipeline") if isinstance(d.get("pipeline"), dict) else {}
    bare = p.get("headline_only")
    return f"{WARN} 今天没有 AINews，素材偏薄" + (f"（只有标题的条目 {bare} 条）" if isinstance(bare, int) else "")


def report(date, data_dir=DATA, event=None, shorts_max=2):
    """→ (消息 HTML, 有没有 ❌)。event = {path, conclusion, url}。"""
    ev = event or {}
    d = load(os.path.join(data_dir, f"digest_{date}.json"))
    v = load(os.path.join(data_dir, f"video_{date}.json")) or {}
    pods = (load(os.path.join(data_dir, "podcast_episodes.json")) or {}).get("episodes") or []
    vid = v.get("video") if isinstance(v.get("video"), dict) else {}
    qc = v.get("qc") if isinstance(v.get("qc"), dict) else {}
    y, m, dd = date.split("-")
    lines = [f"📰 <b>一手 AI 日报 · {int(m)}月{int(dd)}日</b>"]
    bad = False
    run = link(ev.get("url"))
    stage = os.path.basename(ev.get("path") or "")
    failed = ev.get("conclusion") not in (None, "", "success")

    # 出刊
    if not d:
        lines.append(f"{BAD} 出刊：没生成 {run}".rstrip()); bad = True
        return "\n".join(lines), bad
    p = d.get("pipeline") if isinstance(d.get("pipeline"), dict) else {}
    n_items = sum(len(t.get("items", [])) for t in d.get("themes", []))
    fc = p.get("fact_check") if isinstance(p.get("fact_check"), dict) else None
    fc_txt = (f" · 事实核对 {fc.get('flagged', 0)} 处问题" + (f"（{fc.get('mode')}）" if fc.get("mode") != "on" else "")) if fc else ""
    ver = p.get("version") or "v1"
    lines.append(f"{OK if ver == 'v2' else WARN} 出刊：{n_items} 条（{ver}）{fc_txt}" + ("　v2 回落到 v1" if ver != "v2" else ""))

    # 发布
    published = d.get("status") == "published"
    rows = usage_log.read_day(date, base=os.path.join(data_dir, "usage"))
    bd = [r for r in rows if r.get("kind") == "email" and r.get("provider") == "buttondown" and str(r.get("label", "")).endswith("send")]
    mail = "订阅邮件已群发" if any(r.get("ok", True) for r in bd) else ("订阅邮件没发出去" if bd else "订阅邮件：没有记录")
    if published:
        mail_bad = bool(bd) and not any(r.get("ok", True) for r in bd)
        lines.append(f"{BAD if mail_bad else OK} 发布：网站已更新 · {mail}"); bad |= mail_bad
    else:
        why = (("事实核对出错，没核对成" if (fc or {}).get("errors") or ((fc or {}).get("digest") or {}).get("action") == "error"
                else "事实核对拿掉太多") if (fc or {}).get("block") else ("v2 回落 v1" if ver != "v2" else ""))
        lines.append(f"{BAD} 发布：停在草稿{('（' + why + '）') if why else ''} {run if stage in ('daily-ai.yml', 'review.yml') else ''}".rstrip())
        bad = True
        return "\n".join(lines), bad

    # 日播成片 / 播客 / YouTube / Shorts
    video_run = run if stage == "news-video.yml" else ""
    # 日播模式下没出成片，news-video.yml 会主动把运行标红；所以「运行成功、却没有成片」只会是素材包模式（不合成、不上传）
    if stage == "news-video.yml" and not failed and not (vid.get("file") or vid.get("duration_sec")):
        lines.append(f"{NA} 日播：这次是素材包模式（只出截图和配音，不合成、不上传）")
        return "\n".join(lines), bad
    if vid.get("file") or vid.get("duration_sec"):
        errs, warns = len(qc.get("errors") or []), len(qc.get("warnings") or [])
        qtxt = "质检有错误" if errs else ("质检通过" + (f"（{warns} 处警告）" if warns else "")) if qc else "没做质检"
        if qc.get("fixed"):
            qtxt += f" · 配音前自动删了 {len(qc['fixed'])} 句"
        lines.append(f"{BAD if errs else OK} 日播：{mmss(vid.get('duration_sec'))} · {qtxt}"); bad |= bool(errs)
    elif stage == "news-video.yml":
        lines.append(f"{BAD} 日播：没出成片 {video_run}".rstrip()); bad = True
    else:
        lines.append(f"{NA} 日播：还没开始")
    ep = next((e for e in pods if e.get("date") == date), None)
    if ep:
        lines.append(f"{OK} 播客：已进订阅源（{mmss(ep.get('duration_sec'))}）")
    elif stage == "news-video.yml":
        lines.append(f"{BAD} 播客：没进订阅源 {video_run}".rstrip()); bad = True
    yt = (vid.get("youtube") or {}).get("url")
    held = (vid.get("youtube_held") or {}).get("reason")     # 2026-11-05 起横屏按周限额：这期不传不算失败
    if yt:
        lines.append(f"{OK} YouTube：{yt.replace('https://', '')}")
    elif held:
        # 原因是 publish_youtube.py 写的一句话，带「（< 7）」这种字符：不转义 Telegram HTML 整条拒收（11-09 的汇总就这样没发出去）
        lines.append(f"{NA} YouTube 横屏：这期不传（{html.escape(str(held), quote=False)}）")
    elif stage == "news-video.yml":
        lines.append(f"{BAD} YouTube：没传上 {video_run}".rstrip()); bad = True
    shorts = vid.get("shorts") or {}
    want = _want(v, shorts_max, shorts) if v.get("stories") else shorts_max
    if yt or held or shorts:
        sb = len(shorts) < want
        lines.append(f"{BAD if sb else OK} Shorts：{len(shorts)}/{want}" + (f" {video_run}" if sb and video_run else "")); bad |= sb
    elif stage == "news-video.yml":
        lines.append(f"{NA} Shorts：横屏没传上，跳过")
    bad |= _bili_and_phone(lines, v, vid, yt or held, video_run, stage)

    # 提醒
    nums, weak = len(p.get("check_numbers") or []), len(p.get("weak_links") or [])
    if nums:
        lines.append(f"{WARN} 请核对数字：{nums} 条")
    if weak:
        lines.append(f"{WARN} 链接对不上正文：{weak} 条")
    thin = thin_material_line(d, date)
    if thin:
        lines.append(thin)
    if failed and stage == "news-video.yml" and not bad:
        lines.append(f"{WARN} 视频工作流没跑完 {run}".rstrip())

    # 用量
    tok = sum((r.get("input") or 0) + (r.get("output") or 0) for r in rows if r.get("kind") == "llm")
    tts = sum(r.get("chars") or 0 for r in rows if r.get("kind") == "tts")
    lines.append(f"💰 今天 tokens {wan(tok)} · 配音 {tts:,} 字")
    q = tts2_quota_line(date, data_dir) if stage in ("", "news-video.yml") else None
    if q:
        lines.append(q)
    return "\n".join(lines), bad


def _want(v, limit, done):
    """竖屏该发几条：按选题分挑出的件数（story_score.shorts_picks，2026-11-04 起不再是固定前 N 件）；
    已经发了的总算在内（11-04 以前的期次是前 4 件）。stories 不是分镜表格式（只有条数）→ 按条数和上限取小。"""
    st = v.get("stories") or []
    n = (len(story_score.shorts_picks(v, limit)) if any(isinstance(s, dict) and s.get("id") for s in st)
         else min(limit, len(st)))
    return max(n, len(done or {})) if limit > 0 else 0


def _bili_and_phone(lines, v, vid, yt, video_run, stage):
    """B站横屏 / B站竖屏 / 手机发布包三行（2026-10-29 起）。返回有没有 ❌。
    B站没配 cookie（BILIBILI_ENABLED 不是 true）就不列 B站；竖屏条数 BILIBILI_SHORTS_MAX（默认 2，0 = 不投）。
    这几步都在 YouTube 之后，横屏没传上 YouTube 就整段不列（上面 Shorts 那行已经说了）。"""
    if not (yt or vid.get("bilibili") or vid.get("phone_pack")):
        return False
    bad = False
    final = stage == "news-video.yml"                  # 只有视频工作流跑完那次，「还没有」才算没做成
    n_stories = len([s for s in v.get("stories") or [] if isinstance(s, dict) and s.get("id")])
    if (os.environ.get("BILIBILI_ENABLED") or "").lower() == "true":
        b = vid.get("bilibili") or {}
        if b.get("submitted_at"):
            when = f"{_bj(b['publish_at'])} 公开（北京）" if b.get("publish_at") else "审核过就公开"
            lines.append(f"{OK} B站横屏：{b.get('bvid') or '已投'} · {when}")
        elif final:
            lines.append(f"{BAD} B站横屏：没投上 {video_run}".rstrip()); bad = True
        try:
            want = _want(v, int(os.environ.get("BILIBILI_SHORTS_MAX") or 2), vid.get("bilibili_shorts"))
        except ValueError:
            want = _want(v, 2, vid.get("bilibili_shorts"))
        if want > 0:
            got = vid.get("bilibili_shorts") or {}
            times = " / ".join(t for t in (_bj(r.get("publish_at")) for r in got.values()) if t)
            short_bad = final and len(got) < want
            lines.append(f"{BAD if short_bad else OK} B站竖屏：{len(got)}/{want}" + (f" · {times} 公开（北京）" if times else "")
                         + (f" {video_run}" if short_bad and video_run else ""))
            bad |= short_bad
    rec = vid.get("phone_pack") or {}
    pp = rec.get("sent") or []
    # 2026-10-31 起每天一条、两组（小红书 AI晨读 版 + 抖音 / 视频号 NeuronX 版）；旧记录是每件事一条
    if rec.get("mode"):
        want, kind = (rec.get("want") or 2), ("精修版" if rec["mode"] == "short" else "试水版")   # 11-01 起 3 步（两条视频 + 一条文案）；10-31 那天是 2 组
    else:                                              # 旧格式（2026-10-30 及以前，每件事一条）；还没记录就按新的两组算
        want, kind = (n_stories if pp else 3), ""
    if n_stories and (pp or final):
        pb = final and (len(pp) < want or rec.get("mode") == "trial")
        lines.append(f"{BAD if pb else OK} 手机发布包{('（' + kind + '）') if kind else ''}：{len(pp)}/{want} 已发到 Telegram"
                     + ("（精修版没出成，发的是试水版）" if rec.get("mode") == "trial" else "")
                     + (f" {video_run}" if pb and video_run else ""))
        bad |= pb
    return bad


def auto_publish_follows(digest, auto_publish=None):
    """出刊结束时这期还是草稿、但 daily-ai.yml 末尾已经交给 review.yml 自动发布——条件和那一步的 if 一致：
    AUTO_PUBLISH 不是 0、流水线是 v2、事实核对没拦。"""
    if auto_publish is None:
        auto_publish = os.environ.get("AUTO_PUBLISH") or "1"
    p = digest.get("pipeline") if isinstance(digest.get("pipeline"), dict) else {}
    fc = p.get("fact_check") if isinstance(p.get("fact_check"), dict) else {}
    return str(auto_publish) != "0" and p.get("version") == "v2" and not fc.get("block")


ISSUE_HOUR = 17      # 出刊的钟点（荷兰时间）；daily-ai.yml 的闸门在这之前触发的定时运行一律跳过


def should_send(stage, conclusion, digest, auto_publish=None, hour=None):
    """出刊成功并已触发发布、发布成功 → 不发（等后面那一步）；其余都发。
    出刊结束那一刻 review.yml 还没发布（10-27：汇总比自动发布早 10 秒读到草稿，误报「停在草稿」），
    所以出刊成功 + 草稿 + 自动发布会接着跑 → 不发；发布失败由 review.yml 结束时那次汇总报。
    hour：现在是荷兰时间几点。出刊「成功」却没有今天这期、又还没到 17 点 → 那是兜底定时器被闸门跳过的空跑
    （提前触发，或昨晚那次拖过午夜才触发），不是「没生成」——以前每晚都因此多一条「❌ 出刊：没生成」。
    真没出刊由看门狗（issue_watchdog.py）报。"""
    if stage == "news-video.yml":
        return True
    if conclusion != "success":
        return True
    if stage == "daily-ai.yml":
        if not digest:
            return not (hour is not None and hour < ISSUE_HOUR)
        if digest.get("status") == "published":
            return False
        return not auto_publish_follows(digest, auto_publish)
    return False


def date_for_event(stage, created_at, today):
    """新闻视频补做的可能是前几天：从这次运行之后的提交信息里找日期（「新闻视频：2026-10-26」之类），找不到用今天。"""
    if stage != "news-video.yml" or not created_at:
        return today
    try:
        out = subprocess.run(["git", "-C", ROOT, "log", "origin/main", f"--since={created_at}", "--format=%s"],
                             capture_output=True, text=True, timeout=30).stdout
    except (OSError, subprocess.SubprocessError):
        return today
    m = re.search(r"(?:新闻视频|Shorts|新闻视频分镜表（带配音时间轴）)：(\d{4}-\d{2}-\d{2})", out)
    return m.group(1) if m else today


def main(argv=None):
    ap = argparse.ArgumentParser(description="每天的汇总消息（Telegram）")
    ap.add_argument("--date", default=None, help="哪一期（默认按触发的运行推断，推断不出用今天）")
    ap.add_argument("--print", action="store_true", help="只打印，不发")
    args = ap.parse_args(argv)
    from zoneinfo import ZoneInfo
    now = datetime.datetime.now(ZoneInfo(os.environ.get("DAILY_AI_TZ") or "Europe/Amsterdam"))
    today = now.date().isoformat()
    stage = os.path.basename(os.environ.get("EVENT_PATH") or "")
    conclusion = os.environ.get("EVENT_CONCLUSION") or ""
    date = args.date or date_for_event(stage, os.environ.get("EVENT_CREATED_AT"), today)
    digest = load(os.path.join(DATA, f"digest_{date}.json"))
    if not args.print and stage and not should_send(stage, conclusion, digest, hour=now.hour):
        print(f"{stage} 正常结束、后面还有步骤 → 这次不发汇总。")
        return 0
    text, bad = report(date, event={"path": stage, "conclusion": conclusion, "url": os.environ.get("EVENT_URL")},
                       shorts_max=int(os.environ.get("SHORTS_MAX") or 2))
    print(re.sub(r"<[^>]+>", "", text))
    if args.print:
        return 0
    if not notify_author.telegram(text, label="daily_report"):
        print("汇总没发出去（Telegram 没配好或出错）。", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
