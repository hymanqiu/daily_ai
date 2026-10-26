#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
AI内参日报 · 审核「我的判断」（my_take）—— 填表式入口背后的那个小脚本
══════════════════════════════════════════════════════════════════════════
改写 data/digest_<日期>.json 里的 my_take，**别的字段一个字不动**。给
.github/workflows/review.yml（审核与发布表单；Actions 页面 / GitHub 手机 App 填表）用，本机也能直接跑。
它只改 JSON；重建网页 / 微信图文 / X thread 与部署由工作流的后续步骤做。

三种操作（--action / TAKE_ACTION；表单里是中文选项，见 ACTION_LABELS）：
  save       只保存文字，审核状态不变（默认——忘了选也不会误发布、也不会误撤回）
  approve    批准并发布：approved 设为 true
  unapprove  撤回：approved 改回 false

文字规则：
  - zh / en 留空 = 保留现有文字；填了就替换（空白与换行折叠成单个空格，上限 TAKE_MAX_CHARS）。
  - 改了 zh 却没填 en：
      · 现有 en 还是没人看过的 AI 草稿 → 清空 en 并告警：宁可英文页不显示判断，也不让一段
        你没看过、且可能与新中文意思不同的 AI 英文署你的名；
      · 现有 en 是你批准过或亲手改过的 → 保留，只提醒你核对中英文是否仍是一个意思
        （给已发布的判断改个中文错字，不该把英文页的判断弄没）。
  - approve 时 zh 为空 → 报错；en 为空 → 告警（英文页与英文 X thread 不显示判断）。
  - 这一期没有 my_take（AI 起草失败 / 旧期次）→ 至少填 zh 才会新建。
  - 第一次改写 AI 草稿时，把原草稿存进 my_take.ai_draft；批准时记 my_take.approved_at。
    两者只是留档（以后拿「草稿 → 你的改写」校准起草提示词），渲染方不读。

注入安全：工作流里表单输入只经 env（TAKE_*）进本脚本，绝不拼进 shell / python 文本；
date 严格校验后才拼路径；写给 $GITHUB_OUTPUT 的只有校验过的路径与状态，不含用户文字；
打到 stdout 的用户文字都带前缀，行首不会出现 `::` 工作流命令。

用法：
  python scripts/set_take.py                                   # 全部取自环境变量 TAKE_DATE / TAKE_ZH / TAKE_EN / TAKE_ACTION
  python scripts/set_take.py --action approve                  # 原样批准最新一期的草稿
  python scripts/set_take.py --action approve --zh "…" --en "…" --date 2026-10-01
  python scripts/set_take.py --show                            # 只看当前状态与草稿，不改文件
  python scripts/set_take.py --data-dir /path/to/data …        # 换 digest 目录（测试用）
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
from digest_take import normalize, text_problem  # noqa: E402
from issue_status import is_draft  # noqa: E402

ACTIONS = ("save", "approve", "unapprove")
# 表单（review.yml 的 take_action 选项）显示的中文 → 操作。tests 会核对两边一致。
ACTION_LABELS = {
    "只保存（审核状态不变）": "save",
    "批准并发布": "approve",
    "撤回（改回草稿）": "unapprove",
}
DIGEST_RE = re.compile(r"^digest_([0-9]{4}-[0-9]{2}-[0-9]{2})\.json$")
WORKFLOW_FILE = "review.yml"       # 审核与发布表单（判断 + 发布这期 在同一张表）


class TakeError(Exception):
    """输入不合法 / 找不到 digest —— 给作者看的人话错误，不带堆栈。"""


def parse_action(s):
    s = (s or "").strip()
    if not s:
        return "save"
    if s in ACTIONS:
        return s
    if s in ACTION_LABELS:
        return ACTION_LABELS[s]
    raise TakeError("action 只能是：" + " / ".join(ACTIONS) + "（或表单里的中文选项）")


def resolve_digest(data_dir, date_str=""):
    """date 留空 → data_dir 里最新一期；否则严格校验 YYYY-MM-DD 后定位文件。"""
    date_str = (date_str or "").strip()
    names = sorted(n for n in os.listdir(data_dir) if DIGEST_RE.match(n)) if os.path.isdir(data_dir) else []
    latest = f"现有最新一期是 {DIGEST_RE.match(names[-1]).group(1)}。" if names else "data/ 里还没有任何 digest。"
    if not date_str:
        if not names:
            raise TakeError("找不到 digest：" + latest)
        return os.path.join(data_dir, names[-1])
    if not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", date_str):
        raise TakeError("date 格式应为 YYYY-MM-DD（例如 2026-10-01）。")
    try:
        datetime.date.fromisoformat(date_str)
    except ValueError:
        raise TakeError("date 不是一个真实存在的日期。") from None
    path = os.path.join(data_dir, f"digest_{date_str}.json")
    if not os.path.isfile(path):
        raise TakeError(f"找不到 {date_str} 这一期的 digest。{latest}")
    return path


def apply_take(digest, zh_in="", en_in="", action="save", now=None):
    """算出新的 my_take。返回 (take, notes, changed)；不合法抛 TakeError。不改传入的 digest。"""
    zh_in, en_in = normalize(zh_in), normalize(en_in)
    old = digest.get("my_take")
    had = isinstance(old, dict)
    old = old if had else {}
    old_zh, old_en = normalize(old.get("zh")), normalize(old.get("en"))
    was_approved = old.get("approved") is True
    notes = []

    if not had and not zh_in:
        raise TakeError("这一期没有 my_take 草稿（AI 起草失败，或是功能上线前的旧期次）。要新建，请至少填写 zh。")

    zh = zh_in or old_zh
    # 现有英文有人看过吗？批准过 = 看过；有 ai_draft 留档 = 文字被人改写过（英文要么是人写的，要么已被清空）
    en_reviewed = was_approved or "ai_draft" in old
    if en_in:
        en = en_in
    elif zh != old_zh and old_en and not en_reviewed:
        en = ""
        notes.append("你改了中文但没填英文：原英文草稿已清空（它可能与新的中文不是一个意思）。")
    else:
        en = old_en
        if zh != old_zh and old_en:
            notes.append("你改了中文、英文保持不变：请确认两者仍是一个意思（要改英文就再填一次 en）。")

    for name, text in (("zh", zh), ("en", en)):
        if text and text_problem(text):
            raise TakeError(f"{name} {text_problem(text)}。一段判断不该是长文，请缩短。")

    if action == "approve":
        if not zh:
            raise TakeError("中文判断为空，不能批准。请填写 zh。")
        approved = True
    elif action == "unapprove":
        approved = False
    else:
        approved = was_approved
    if not en and approved:
        notes.append("英文为空：英文页和英文 X thread 不会显示判断（中文各渠道正常显示）。")

    take = dict(old)
    take.update({"zh": zh, "en": en, "approved": approved})
    text_changed = (zh, en) != (old_zh, old_en)
    # 留档 AI 原稿：只在「草稿第一次被人改写」时存一次（已审核过的不是 AI 原稿，不存）
    if had and text_changed and not was_approved and "ai_draft" not in old and (old_zh or old_en):
        take["ai_draft"] = {"zh": old_zh, "en": old_en}
    if approved and not was_approved:
        now = now or datetime.datetime.now(datetime.timezone.utc)
        take["approved_at"] = now.strftime("%Y-%m-%dT%H:%M:%SZ")
    elif not approved:
        take.pop("approved_at", None)
    return take, notes, take != digest.get("my_take")


def write_digest(path, digest, trailing_newline=False):
    """原子写回，格式与 generate_brief 一致（ensure_ascii=False, indent=2）。"""
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        f.write(json.dumps(digest, ensure_ascii=False, indent=2) + ("\n" if trailing_newline else ""))
    os.replace(tmp, path)


def status_line(take):
    if not isinstance(take, dict):
        return "（这一期没有 my_take）"
    return "✅ 已审核，对外显示" if take.get("approved") is True else "📝 草稿，不对外显示"


def form_url():
    server, repo = os.environ.get("GITHUB_SERVER_URL"), os.environ.get("GITHUB_REPOSITORY")
    return f"{server}/{repo}/actions/workflows/{WORKFLOW_FILE}" if server and repo else ""


def preview_url(digest):
    base = (os.environ.get("SITE_BASE_URL") or "").strip().rstrip("/")
    if not base or not isinstance(digest, dict) or not digest.get("date"):
        return ""
    slug = digest["date"] + (f"_{digest['edition']}" if digest.get("edition") else "")
    return f"{base}/digests/digest_{slug}.html"


def summary_md(date, take, notes=(), heading="我的判断", digest=None):
    """给 Actions 的 Job Summary（手机上也看得到）：本期状态 + 判断的最终文字与状态 + 告警。"""
    t = take if isinstance(take, dict) else {}
    zh, en = normalize(t.get("zh")), normalize(t.get("en"))
    lines = [f"## {heading} · {date}", ""]
    if isinstance(digest, dict):
        issue = "📝 草稿（不在归档，未发邮件）" if is_draft(digest) else "✅ 已发布"
        lines += [f"**本期**：{issue}" + (f" · [预览]({preview_url(digest)})" if preview_url(digest) else ""), ""]
        pipe = digest.get("pipeline") if isinstance(digest.get("pipeline"), dict) else {}
        if pipe:
            lines += [f"**流水线 {pipe.get('version', '')}**：{pipe.get('items', '')} 条，{pipe.get('with_primary_text', 0)} 条的事实主要来自原文，"
                      f"{pipe.get('primary_links', 0)} 条链到一手来源", ""]
            for c in pipe.get("check_numbers") or []:
                if isinstance(c, dict):
                    lines.append(f"- ⚠️ 请核对数字：{normalize(c.get('title'))} → {'、'.join(str(n) for n in (c.get('numbers') or []))}")
            if pipe.get("check_numbers"):
                lines.append("")
            for w in pipe.get("weak_links") or []:      # 链接页面里几乎找不到正文的事实：读者点开核实不了
                if isinstance(w, dict):
                    lines.append(f"- 🔗 链接页面对不上正文（覆盖 {int(float(w.get('coverage') or 0) * 100)}%）：{normalize(w.get('title'))} → {w.get('url')}")
            if pipe.get("weak_links"):
                lines.append("")
            fc = pipe.get("fact_check") if isinstance(pipe.get("fact_check"), dict) else None
            if fc:      # 事实核对：shadow 模式下这里是看误报的主要入口
                lines += [f"**事实核对（{fc.get('mode')}）**：{fc.get('checked', 0)} 条核对、{fc.get('flagged', 0)} 条有问题、"
                          f"重写 {fc.get('rewritten', 0)}、删句 {fc.get('trimmed', 0)}、拿掉 {fc.get('dropped', 0)}、出错 {fc.get('errors', 0)}"
                          + (f" → **停在草稿**：{fc.get('block_reason')}" if fc.get("block") else ""), ""]
                for e in (fc.get("items") or []) + ([{"title": "头条 / 速读 / 解读", **fc["digest"]}] if isinstance(fc.get("digest"), dict) else []):
                    for pr in (e.get("problems") or []) if isinstance(e, dict) else []:
                        lines.append(f"- 🔎 {normalize(e.get('title'))[:24]} · {pr.get('ref')} {pr.get('verdict')}：{normalize(pr.get('sentence'))[:60]}"
                                     + (f" —— {normalize(pr.get('problem'))}" if pr.get("problem") else ""))
                    if isinstance(e, dict) and e.get("error"):
                        lines.append(f"- ❗ {normalize(e.get('title'))[:24]} 核对出错：{normalize(e.get('error'))}")
                for m in fc.get("en_numbers") or []:
                    lines.append(f"- 🔤 英文版数字对不上 · {normalize(m.get('where'))} → {'、'.join(m.get('numbers') or [])}")
                lines.append("")
    lines += [f"**判断**：{status_line(take)}", "",
             "**中文**", "", f"> {zh or '（空）'}", "",
             "**English**", "", f"> {en or '（空——英文页与英文 X thread 不显示判断）'}"]
    if notes:
        lines += [""] + [f"- ⚠️ {n}" for n in notes]
    if t.get("approved") is not True and form_url():
        tip = "文字留空 = 保留上面的草稿原文。" if zh else "这一期没有草稿，要发判断请至少填写中文。"
        lines += ["", f"审核入口（手机可用）：[审核与发布]({form_url()}) → Run workflow。{tip}"]
    return "\n".join(lines) + "\n"


def _append(env_name, text):
    path = os.environ.get(env_name)
    if path:
        with open(path, "a", encoding="utf-8") as f:
            f.write(text)


def main():
    ap = argparse.ArgumentParser(description="审核「我的判断」：改写 digest 的 my_take（其余字段不动）")
    ap.add_argument("--date", default=os.environ.get("TAKE_DATE", ""), help="YYYY-MM-DD；留空 = 最新一期")
    ap.add_argument("--zh", default=os.environ.get("TAKE_ZH", ""), help="中文判断；留空 = 保留现有文字")
    ap.add_argument("--en", default=os.environ.get("TAKE_EN", ""), help="英文判断；留空 = 保留现有文字")
    ap.add_argument("--action", default=os.environ.get("TAKE_ACTION", ""), help="save（默认）/ approve / unapprove")
    ap.add_argument("--show", action="store_true", help="只显示当前状态与草稿，不改文件")
    ap.add_argument("--data-dir", default=os.path.join(ROOT, "data"), help="digest 所在目录")
    args = ap.parse_args()

    try:
        path = resolve_digest(args.data_dir, args.date)
        with open(path, encoding="utf-8") as f:
            raw = f.read()
        try:
            digest = json.loads(raw)
        except ValueError:
            raise TakeError(f"{os.path.basename(path)} 不是合法 JSON，先修好它再审核。") from None
        if not isinstance(digest, dict):
            raise TakeError(f"{os.path.basename(path)} 的顶层不是对象。")
        date = DIGEST_RE.match(os.path.basename(path)).group(1)

        if args.show:
            take = digest.get("my_take")
            print(f"  {date} · {status_line(take)}")
            if isinstance(take, dict):
                print(f"  zh: {normalize(take.get('zh')) or '（空）'}")
                print(f"  en: {normalize(take.get('en')) or '（空）'}")
            _append("GITHUB_STEP_SUMMARY", summary_md(date, take, heading="我的判断 · 待你审核"
                                                      if isinstance(take, dict) and take.get("approved") is not True
                                                      else "我的判断", digest=digest))
            return 0

        action = parse_action(args.action)
        take, notes, changed = apply_take(digest, args.zh, args.en, action)
    except TakeError as e:
        print(f"错误：{e}", file=sys.stderr)
        if os.environ.get("GITHUB_ACTIONS"):
            print(f"::error title=审核「我的判断」::{e}")
        _append("GITHUB_STEP_SUMMARY", f"## 我的判断 · 未保存\n\n❌ {e}\n")
        return 1

    if changed:
        digest["my_take"] = take
        write_digest(path, digest, trailing_newline=raw.endswith("\n"))
    rel = os.path.relpath(path)
    print(f"  {date} · {action} · {status_line(take)}" + ("" if changed else " · 文件无改动"))
    print(f"  zh: {take['zh'] or '（空）'}")
    print(f"  en: {take['en'] or '（空）'}")
    for n in notes:
        print(f"  ⚠️ {n}", file=sys.stderr)
    _append("GITHUB_OUTPUT", f"digest={rel}\ndate={date}\naction={action}\n"
                             f"changed={'true' if changed else 'false'}\n"
                             f"approved={'true' if take['approved'] else 'false'}\n")
    _append("GITHUB_STEP_SUMMARY", summary_md(date, take, notes, digest=digest))
    return 0


if __name__ == "__main__":
    sys.exit(main())
