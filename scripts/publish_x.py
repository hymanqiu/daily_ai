#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
把一期日报的 X thread 发出去（审核发布之后，手动触发）
══════════════════════════════════════════════════════════════════════════
thread 的内容与手动版完全一致（scripts/build_x_thread.py 生成）：钩子 → 我的判断（已批准才有）→ 各专题 → 收尾链接。
区别只是：不用再复制粘贴，由本脚本用 X API v2 按顺序发出，每条回复上一条，串成一个 thread。

默认只演练（dry-run）：打印将发的每一条、加权字数和估算费用，不调用 API。真发要明确写 --mode post。

安全闸门（任何一条不满足就拒绝，不是警告）：
  - 这一期必须已发布（草稿不发）；
  - 必须设了 SITE_BASE_URL（否则收尾推文里是占位符）；
  - 每条加权字数 ≤ 280（超了 X 会拒收，发到一半断掉比不发更糟）；
  - 同一期同一语言只发一次：发完在 digest 里记 x_posted.<lang>（每条的 id、时间）。再发需要 --force。
  - 中途失败（网络、限流、重复内容被拒）：已发的 id 照样记下，修好后再跑会**从断点接着发**，不会重发前面的。
    如果这期内容在断点之后变了（条数不同），拒绝续发，免得两段拼成一个乱 thread。

费用：X API 按量计费，普通帖约 0.015 美元，带链接的帖约 0.20 美元（官方价目，以你账户实际计费为准）。
一条 8 帖的 thread 只在末帖放链接，约 0.3 美元。

鉴权：OAuth 1.0a 用户令牌，四个环境变量（仓库 secrets）：
  X_API_KEY / X_API_SECRET / X_ACCESS_TOKEN / X_ACCESS_SECRET
  应用需要「读写」权限；令牌是在应用设置里生成的、属于要发帖的那个账号。依赖：pip install tweepy。
当前版本只发文字（不上传封面图）：媒体上传的接口在改版，先保证 thread 稳定。

用法：
  python scripts/publish_x.py                                    # 演练最新一期的中文 thread
  python scripts/publish_x.py data/digest_2026-10-02.json --lang zh --mode post
  python scripts/publish_x.py --date 2026-10-02 --lang en
  环境变量：X_MODE / X_LANG（可代替参数）、SITE_BASE_URL、SUBSCRIBE_URL、GITHUB_OUTPUT / GITHUB_STEP_SUMMARY
"""

import os
import re
import sys
import json
import argparse
import datetime

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE)
import build_x_thread as X  # noqa: E402
from issue_status import is_draft  # noqa: E402
from set_take import TakeError, resolve_digest, write_digest, _append  # noqa: E402

MODES = ("dry-run", "post")
LANGS = ("zh", "en")
COST_PLAIN, COST_LINK = 0.015, 0.20          # 美元 / 帖（X 官方按量计费价目）
ENV_KEYS = ("X_API_KEY", "X_API_SECRET", "X_ACCESS_TOKEN", "X_ACCESS_SECRET")


def estimate_cost(tweets):
    return sum(COST_LINK if X.URL_RE.search(t) else COST_PLAIN for t in tweets)


def preflight(digest, lang, tweets, site_base):
    """阻断性问题列表；空 = 可以发。"""
    problems = []
    if is_draft(digest):
        problems.append("这一期还是草稿，没有发布。先在「审核与发布」里发布它。")
    if not site_base:
        problems.append("没有设置 SITE_BASE_URL：收尾推文里的链接会是占位符，不能发。")
    if lang == "en" and not (digest.get("headline_en") or "").strip():
        problems.append("这一期没有英文版（headline_en 为空），不能发英文 thread。")
    for i, t in enumerate(tweets, 1):
        if X.x_len(t) > X.X_LIMIT:
            problems.append(f"第 {i} 条加权字数 {X.x_len(t)} > {X.X_LIMIT}，X 会拒收。先缩短它（改判断或专题文字）。")
    if len(tweets) < 2:
        problems.append("thread 只有不到 2 条，内容不完整，不发。")
    return problems


def make_client():
    """从环境变量建 X 客户端。缺密钥 / 缺依赖时抛 TakeError（说人话，不回显任何密钥）。"""
    missing = [k for k in ENV_KEYS if not (os.environ.get(k) or "").strip()]
    if missing:
        raise TakeError("缺少 X 密钥：" + "、".join(missing) + "。在仓库 Settings → Secrets 里设置，见部署指南「X 自动发帖」。")
    try:
        import tweepy
    except ImportError:
        raise TakeError("没有安装 tweepy：pip install tweepy") from None
    return tweepy.Client(consumer_key=os.environ["X_API_KEY"].strip(), consumer_secret=os.environ["X_API_SECRET"].strip(),
                         access_token=os.environ["X_ACCESS_TOKEN"].strip(), access_token_secret=os.environ["X_ACCESS_SECRET"].strip())


def explain_error(e):
    """X / 网络的异常 → 一行说明 + 最可能的原因与处理办法。不依赖 tweepy 的异常类（靠状态码和报错文字判断）。"""
    code = getattr(getattr(e, "response", None), "status_code", None)
    text = " ".join(str(e).split())
    low = text.lower()
    hint = ""
    if "oauth1 app permissions" in low or "not configured with the appropriate" in low:
        hint = "应用的权限不是「读写」。去开发者后台把 App permissions 改成 Read and write，然后**重新生成** Access Token（旧令牌仍是只读）。"
    elif code == 401:
        hint = "密钥或令牌无效：检查四个 X_* 密钥是否粘贴完整、是否来自同一个应用、令牌是否属于要发帖的那个账号。"
    elif code == 402 or "credit" in low:
        hint = "X 账户余额不足：开发者后台 → Billing → Credits 充值（按量计费，没有余额就发不了）。"
    elif code == 429:
        hint = "触发 X 的限流，稍后再跑（会从断点接着发）。"
    elif "duplicate" in low:
        hint = "X 拒绝重复内容：这条和账号里已有的帖子太像。"
    return f"{type(e).__name__}: {text[:200]}" + (f" → {hint}" if hint else "")


def get_state(digest, lang):
    st = (digest.get("x_posted") or {}).get(lang)
    return st if isinstance(st, dict) else None


def set_state(digest, lang, state):
    posted = digest.get("x_posted") if isinstance(digest.get("x_posted"), dict) else {}
    posted[lang] = state
    digest["x_posted"] = posted


def post_thread(tweets, client, state, save, now=None):
    """按顺序发 thread，每条回复上一条。每发一条就调 save(state) 落盘。返回完整 state。
    state 非空且未完成 = 断点续发（从 len(ids) 接着发，回复最后一条）。"""
    ids = [str(i) for i in (state or {}).get("ids", [])]
    started = (state or {}).get("started_at") or (now or datetime.datetime.now(datetime.timezone.utc)).strftime("%Y-%m-%dT%H:%M:%SZ")
    reply_to = ids[-1] if ids else None
    for i in range(len(ids), len(tweets)):
        kwargs = {"text": tweets[i]}
        if reply_to:
            kwargs["in_reply_to_tweet_id"] = reply_to
        resp = client.create_tweet(**kwargs)
        tid = str((getattr(resp, "data", None) or {}).get("id") or "")
        if not tid:
            raise TakeError(f"第 {i + 1} 条发出了但没拿到 id，已停在这里（前 {len(ids)} 条已记录）。")
        ids.append(tid)
        reply_to = tid
        state = {"ids": ids, "total": len(tweets), "done": len(ids) == len(tweets), "started_at": started,
                 "updated_at": (now or datetime.datetime.now(datetime.timezone.utc)).strftime("%Y-%m-%dT%H:%M:%SZ")}
        save(state)
    return state or {"ids": ids, "total": len(tweets), "done": True}


def summary_md(date, lang, tweets, mode, state=None, cost=0.0, notes=()):
    lines = [f"## X thread · {date} · {'中文' if lang == 'zh' else 'English'} · {'已发出' if mode == 'post' else '演练（未发出）'}", ""]
    for i, t in enumerate(tweets, 1):
        lines += [f"**{i}/{len(tweets)}** · {X.x_len(t)}/{X.X_LIMIT}", "", "```text", t, "```", ""]
    lines.append(f"估算费用 ≈ ${cost:.2f}（按 X 官方按量计费价目，以账户实际计费为准）")
    if state and state.get("ids"):
        lines += ["", "已发出的帖子：" + " · ".join(f"[{i + 1}](https://x.com/i/web/status/{tid})" for i, tid in enumerate(state["ids"]))]
    lines += [""] + [f"- ⚠️ {n}" for n in notes]
    return "\n".join(lines) + "\n"


def main(argv=None, client_factory=None):
    ap = argparse.ArgumentParser(description="把一期日报的 X thread 发出去（默认只演练）")
    ap.add_argument("digest_path", nargs="?", help="data/digest_<date>.json；省略则按 --date / 最新一期")
    ap.add_argument("--date", default="", help="YYYY-MM-DD；留空 = 最新一期")
    ap.add_argument("--lang", default=(os.environ.get("X_LANG") or "").strip().lower() or "zh", help="zh（默认）/ en")
    ap.add_argument("--mode", default=(os.environ.get("X_MODE") or "").strip().lower() or "dry-run", help="dry-run（默认）/ post")
    ap.add_argument("--force", action="store_true", help="这一期这个语言已经发完时，仍然再发一遍（会产生重复 thread）")
    ap.add_argument("--data-dir", default=os.path.join(ROOT, "data"), help="digest 所在目录（测试用）")
    args = ap.parse_args(argv)

    try:
        if args.mode not in MODES:
            raise TakeError(f"mode 只能是 {' / '.join(MODES)}")
        if args.lang not in LANGS:
            raise TakeError(f"lang 只能是 {' / '.join(LANGS)}")
        path = args.digest_path or resolve_digest(args.data_dir, args.date)
        with open(path, encoding="utf-8") as f:
            raw = f.read()
        try:
            digest = json.loads(raw)
        except ValueError:
            raise TakeError(f"{os.path.basename(path)} 不是合法 JSON。") from None
        if not isinstance(digest, dict) or not digest.get("date"):
            raise TakeError("digest 缺少 date。")
        date = digest["date"]
        site_base = (os.environ.get("SITE_BASE_URL") or "").strip()
        sub = (os.environ.get("SUBSCRIBE_URL") or "").strip()
        sub = sub if re.match(r"^https?://", sub, re.I) else ""
        tweets, warns = X.build_thread(digest, site_base, sub, args.lang)
        cost = estimate_cost(tweets)

        problems = preflight(digest, args.lang, tweets, site_base)
        state = get_state(digest, args.lang)
        resume = bool(state and not state.get("done"))
        if state and state.get("done") and not args.force:
            problems.append(f"这一期的 {args.lang} thread 已经发过了（{len(state.get('ids', []))} 条，{state.get('updated_at', '')}）。要再发一遍请加 --force。")
        if resume and state.get("total") != len(tweets):
            problems.append(f"上次发到一半（{len(state.get('ids', []))}/{state.get('total')}），但现在这期的 thread 是 {len(tweets)} 条，内容变了，"
                            "不能续发。确认已发出的那几条后，手动处理或加 --force 整个重发。")

        print(f"X thread · {date} · {args.lang} · {len(tweets)} 条 · 估算费用 ≈ ${cost:.2f}")
        for i, t in enumerate(tweets, 1):
            print(f"  [{i}/{len(tweets)} · {X.x_len(t)}/{X.X_LIMIT}] " + t.replace("\n", " ⏎ ")[:110])
        for w in warns:
            print(f"  ⚠️ {w}", file=sys.stderr)

        if args.mode == "dry-run":
            note = "（演练）" + ("；真发会从断点接着发" if resume else "")
            if problems:
                print("  ✗ 真发会被拒绝：\n    - " + "\n    - ".join(problems), file=sys.stderr)
            else:
                print(f"  ✓ 闸门全部通过。{note}要真发：--mode post")
            _append("GITHUB_STEP_SUMMARY", summary_md(date, args.lang, tweets, "dry-run", state, cost, warns + problems))
            return 0 if not problems else 1

        if problems and not (args.force and all("--force" in p for p in problems)):
            raise TakeError("不发：\n  - " + "\n  - ".join(problems))
        client = (client_factory or make_client)()
        if state and state.get("done"):          # --force 整个重发
            state = None

        def save(st):
            set_state(digest, args.lang, st)
            write_digest(path, digest, trailing_newline=raw.endswith("\n"))
        try:
            final = post_thread(tweets, client, state, save)
        except TakeError:
            raise
        except Exception as e:                      # 网络 / 限流 / 重复内容 / 权限：已发的已经落盘，说明断点
            got = len((get_state(digest, args.lang) or {}).get("ids", []))
            raise TakeError(f"发到第 {got + 1}/{len(tweets)} 条时失败：{explain_error(e)}。"
                            f"已发的 {got} 条已记录，修好后再跑会从断点接着发。") from None
        print(f"✓ 已发出 {len(final['ids'])} 条：https://x.com/i/web/status/{final['ids'][0]}")
        _append("GITHUB_OUTPUT", f"posted=true\ndate={date}\nfirst_id={final['ids'][0]}\n")
        _append("GITHUB_STEP_SUMMARY", summary_md(date, args.lang, tweets, "post", final, cost, warns))
        return 0
    except TakeError as e:
        print(f"错误：{e}", file=sys.stderr)
        _append("GITHUB_STEP_SUMMARY", f"## X thread · 未发出\n\n❌ {e}\n")
        _append("GITHUB_OUTPUT", "posted=false\n")
        return 1


if __name__ == "__main__":
    sys.exit(main())
