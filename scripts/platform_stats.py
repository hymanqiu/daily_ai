# -*- coding: utf-8 -*-
"""
各平台发布数据（手填）：data/platform_stats.json ← 编辑台「数据」页 →「各平台」标签
══════════════════════════════════════════════════════════════════════════
小红书 / 抖音 / 视频号 / B站 / YouTube / X 的 24 小时数据大多拿不到接口，作者在编辑台手填；攒两周回答「留哪几个平台」。
粒度是「每天 × 每个平台一行」（当天这个平台发的几条加起来），越少越容易坚持：
  posts 发了几条 · views 播放 / 阅读 · likes 点赞 · saves 收藏 · comments 评论 · followers 涨粉 · links 作品链接（最多 5 个）
数字都可以空着（没看就别填 0）；一行全空 = 删掉这一行。

文件结构：{"about": "…", "entries": {"2026-10-29": {"xiaohongshu": {"posts": 2, "views": 830, …, "updated_at": "…"}}}}
保存：和主持单集一样用临时索引在 origin/main 上叠一个提交再推（不碰工作区）；被别的提交抢先就重取再来一次。

汇总（近 N 天，默认 14）：每个平台发布天数、条数、播放、每条播放、互动率（(点赞 + 收藏 + 评论) / 播放，只算播放和互动数都填了的天）、涨粉、每条涨粉。
邮件订阅的变化在页面上用监控快照的 history.json 配着看（订阅不分平台来源，只能对着时间看）。
"""

import json
import datetime

import desk_issues as DI
from desk_issues import DeskError
from safe_url import safe_url

PATH = "data/platform_stats.json"
ABOUT = "各平台每天的发布数据（手填，编辑台「数据」页 →「各平台」）。每天 × 每个平台一行，是当天这个平台所有作品的合计。"
PLATFORMS = [("xiaohongshu", "小红书"), ("douyin", "抖音"), ("channels", "视频号"), ("bilibili", "B站"),
             ("youtube", "YouTube"), ("x", "X")]
FIELDS = ["posts", "views", "likes", "saves", "comments", "followers"]
FIELD_NAMES = {"posts": "条数", "views": "播放 / 阅读", "likes": "点赞", "saves": "收藏", "comments": "评论", "followers": "涨粉"}
MAX_LINKS = 5
MAX_NUMBER = 10 ** 9
SUMMARY_DAYS = 14


def platform_keys():
    return [k for k, _ in PLATFORMS]


def _number(name, v):
    """空 → None；整数（容忍「1,234」「1.2万」「3k」）→ int；负数 / 乱写 → DeskError。涨粉可以是负数（那天掉粉）。"""
    if v is None or (isinstance(v, str) and not v.strip()):
        return None
    if isinstance(v, bool):
        raise DeskError(f"{FIELD_NAMES[name]}要填数字")
    if isinstance(v, (int, float)):
        n = v
    else:
        s = str(v).strip().replace(",", "").replace("，", "").lower()
        mult = 1
        for suf, m in (("万", 10_000), ("w", 10_000), ("k", 1_000), ("千", 1_000)):
            if s.endswith(suf):
                s, mult = s[: -len(suf)].strip(), m
                break
        try:
            n = float(s) * mult
        except ValueError:
            raise DeskError(f"{FIELD_NAMES[name]}「{v}」不是数字") from None
    low = -MAX_NUMBER if name == "followers" else 0
    if n != n or n < low or n > MAX_NUMBER:          # NaN / 负数（涨粉除外）/ 大得离谱
        raise DeskError(f"{FIELD_NAMES[name]}「{v}」不对")
    return int(round(n))


def clean_row(platform, row):
    """一行 → 规范化的 dict；全空 → None（= 删掉这一行）。不认识的平台 / 字段不合法 → DeskError。"""
    if platform not in platform_keys():
        raise DeskError(f"不认识的平台：{platform}")
    if not isinstance(row, dict):
        raise DeskError("每个平台要给一组数")
    out = {}
    for f in FIELDS:
        n = _number(f, row.get(f))
        if n is not None:
            out[f] = n
    raw = row.get("links") or []
    if isinstance(raw, str):
        raw = raw.split()
    links = []
    for u in raw if isinstance(raw, list) else []:
        s = safe_url(str(u).strip()) if str(u).strip() else ""
        if str(u).strip() and not s:
            raise DeskError(f"链接「{str(u)[:60]}」不是 http / https 地址")
        if len(s) > 500:
            raise DeskError(f"链接「{s[:60]}…」太长（超过 500 字）")
        if s and s not in links:
            links.append(s)
    if len(links) > MAX_LINKS:
        raise DeskError(f"链接最多 {MAX_LINKS} 个")
    if links:
        out["links"] = links
    return out or None


def apply_rows(stats, date, rows, now=None, base=None):
    """把编辑台交上来的一天（{平台: 一行}）套进 stats（就地改、也返回）。没交的平台不动；交了全空的 = 删掉。
    base = {平台: 页面打开时这一行的 updated_at（没有这一行 → None）}：线上这一行已经不是那一版（手机和电脑同时开着、
    别处先存了）→ DeskError，不覆盖别人刚存的数。不给 base 就不查（命令行 / 测试）。"""
    date = DI.check_date(date)
    if not isinstance(rows, dict) or not rows:
        raise DeskError("没有要保存的数据")
    stats = stats if isinstance(stats, dict) else {}
    stats["about"] = ABOUT
    entries = stats.setdefault("entries", {})
    day = dict(entries.get(date) or {})
    stamp = (now or datetime.datetime.now(datetime.timezone.utc)).isoformat(timespec="seconds")
    if base is not None and not isinstance(base, dict):
        raise DeskError("base 要是 {平台: updated_at}")
    for p in rows:
        if base is not None and p in base and (day.get(p) or {}).get("updated_at") != base[p]:
            name = dict(PLATFORMS).get(p, p)
            raise DeskError(f"{date} 的{name}在别处（另一台设备 / 另一个页面）刚改过：点「刷新」看最新的再改，这次没存。")
    for p, row in rows.items():
        r = clean_row(p, row)
        if r is None:
            day.pop(p, None)
        elif {k: v for k, v in (day.get(p) or {}).items() if k != "updated_at"} != r:
            day[p] = dict(r, updated_at=stamp)
    if day:
        entries[date] = day
    else:
        entries.pop(date, None)
    stats["entries"] = dict(sorted(entries.items()))
    return stats


def summary(stats, today, days=SUMMARY_DAYS):
    """近 days 天每个平台的合计 / 比率。返回 {"since", "until", "platforms": [ … 按平台顺序 ]}。"""
    t = datetime.date.fromisoformat(DI.check_date(today))
    dates = {(t - datetime.timedelta(days=i)).isoformat() for i in range(days)}
    entries = (stats or {}).get("entries") or {}
    out = []
    for key, name in PLATFORMS:
        rows = [entries[d][key] for d in sorted(entries) if d in dates and key in (entries[d] or {})]
        n_posts = lambda rs: sum(r.get("posts") or 1 for r in rs)    # noqa: E731  填了这一行却没填条数 → 按 1 条算
        seen = [r for r in rows if r.get("views")]
        views = sum(r["views"] for r in seen)
        eng_rows = [r for r in seen if any(r.get(f) is not None for f in ("likes", "saves", "comments"))]   # 只填了播放的天不算互动率
        eng_views = sum(r["views"] for r in eng_rows)
        eng = sum((r.get("likes") or 0) + (r.get("saves") or 0) + (r.get("comments") or 0) for r in eng_rows)
        follow_rows = [r for r in rows if r.get("followers") is not None]
        followers = sum(r["followers"] for r in follow_rows)
        out.append({"platform": key, "name": name, "days": len(rows), "posts": n_posts(rows),
                    "views": views if seen else None,
                    "views_per_post": round(views / n_posts(seen)) if seen else None,
                    "engagement_rate": round(eng / eng_views, 4) if eng_views else None,
                    "followers": followers if follow_rows else None,
                    "followers_per_post": round(followers / n_posts(follow_rows), 1) if follow_rows else None})
    return {"since": min(dates), "until": max(dates), "days": days, "platforms": out}


# ─────────────────────────────────────────────────────────
# 读写 origin/main
# ─────────────────────────────────────────────────────────
def load_remote():
    """线上的 data/platform_stats.json（没有 → 空）。坏了 → DeskError（别在坏文件上覆盖）。"""
    _, raw = DI._blob(PATH)
    if not raw:
        return {"about": ABOUT, "entries": {}}
    try:
        d = json.loads(raw)
    except ValueError:
        raise DeskError(f"{PATH} 不是合法 JSON，先在 GitHub 上修好它") from None
    if not isinstance(d, dict) or not isinstance(d.get("entries", {}), dict):
        raise DeskError(f"{PATH} 的结构不对，先在 GitHub 上修好它")
    d.setdefault("entries", {})
    return d


def state(today=None, fetch=True):
    """「各平台」标签要的全部：平台 / 字段列表、近 days 天的行、汇总。取不到最新的就用本机上次取到的（warning）。"""
    today = today or datetime.date.today().isoformat()
    warning = ""
    if fetch:
        try:
            DI.fetch()
        except DeskError as e:
            warning = f"没取到最新的发布数据（{e}），下面是本机上次取到的。"
    try:
        stats = load_remote()
    except DeskError as e:
        return {"ok": False, "error": str(e), "warning": warning}
    t = datetime.date.fromisoformat(today)
    dates = [(t - datetime.timedelta(days=i)).isoformat() for i in range(SUMMARY_DAYS)]
    return {"ok": True, "warning": warning, "today": today, "platforms": [{"key": k, "name": n} for k, n in PLATFORMS],
            "fields": [{"key": f, "name": FIELD_NAMES[f]} for f in FIELDS],
            "entries": {d: stats["entries"][d] for d in dates if d in stats["entries"]},
            "summary": summary(stats, today)}


def save(date, rows, now=None, base=None):
    """存一天的数据并推到 main。返回最新的 state。被别的提交抢先 → 重取再来一次；推不上 → DeskError（什么都没推出去）。"""
    date = DI.check_date(date)
    last_err = ""
    for _ in range(2):
        DI.fetch()
        parent = DI.tip()
        stats = apply_rows(load_remote(), date, rows, now=now, base=base)
        text = json.dumps(stats, ensure_ascii=False, indent=1) + "\n"
        _, old = DI._blob(PATH)
        if old == text:
            return dict(state(fetch=False), message="没有变化，不用保存。")
        commit = DI._commit(parent, {PATH: text}, f"编辑台：各平台发布数据 {date}")
        try:
            code, out, err = DI._git("push", DI.REMOTE, f"{commit}:refs/heads/{DI.BRANCH}", check=False, timeout=120)
        except DeskError as e:               # 超时：也许其实推上去了
            if DI._landed(commit):
                break
            raise DeskError(f"{e}。不确定这次有没有推上去，刷新看看数字在不在再决定要不要重存。") from None
        if code == 0:
            break
        last_err = (err or out).strip()[:300]
    else:
        raise DeskError(f"推送到 {DI.BRANCH} 失败，这次没存上：{last_err}")
    DI.fetch()
    return dict(state(fetch=False), message=f"{date} 已保存。")
