#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
本地编辑台 · 读一期 / 改稿 / 预览 / 推送并触发发布（scripts/admin.py 的后端逻辑）
══════════════════════════════════════════════════════════════════════════
每天的草稿由 CI 生成并提交到 origin/main；你本机的检出往往停在别的分支、也不一定拉过。
所以编辑台**不读也不写工作区里的 data/**，一律以 origin/main 为准：

  读      git fetch 后直接从 origin/main 取 data/digest_<日期>.json（不切分支、不动工作区）
  改      你的改动存成「相对线上版本的一组修改」，放在本机 .desk/drafts/（已被 git 忽略），
          关掉后台再开还在；线上那份在你点推送之前一个字不变
  预览    把修改套到线上版本上，用 build_site.render_page 渲染——和正式网页是同一个函数
  推送    用临时索引在 origin/main 的最新提交上叠一个只含这一期 JSON（和改稿记录）的提交，
          推到 main；被别的提交抢先了就重取再来一次
  发布    推送后用 gh 触发「审核与发布」工作流（review.yml）。改 status、重建网页、发读者邮件
          仍然只由那个工作流做——编辑台自己不发邮件，所以不会多出第二个发信入口

能改的字段是白名单（见 SET_PATTERNS / REMOVE_PATTERNS）：标题、速览、专题与条目的文字、关键词、
观察清单，以及「我的判断」（走 set_take.apply_take，与填表入口同一套规则）。其余字段原样保留。

改稿记录：每次推送把「改之前 → 改之后」追加到 data/edits/edits_<日期>.json。第 1 轮的
before 是模型原稿，以后拿它给写作提示词做样例。
"""

import os
import re
import sys
import io
import copy
import json
import shutil
import zipfile
import threading
import datetime
import tempfile
import subprocess

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE)
from digest_take import normalize, raw_take  # noqa: E402
from issue_status import status_of  # noqa: E402
from publish_issue import PUBLISH_LABELS  # noqa: E402
from set_take import ACTION_LABELS, WORKFLOW_FILE, TakeError, apply_take  # noqa: E402

REMOTE = "origin"
BRANCH = "main"
POST_X_WORKFLOW = "post-x.yml"
X_MODES = ("dry-run", "post")
X_LANGS = ("zh", "en")
EDITS_DIR = "data/edits"
MAX_FIELD_CHARS = 6000        # 单个字段的长度上限（防误贴整篇）
LIST_LIMIT = 30               # 期次下拉里最多列多少期
DATE_RE = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}")

# 允许改的字段（路径相对 digest 顶层，数组用下标）。不在这里的路径一律拒绝。
SET_PATTERNS = [re.compile(p) for p in (
    r"(headline|subhead|tldr)(_en)?",
    r"themes\.\d+\.(title|lead|analysis)(_en)?",
    r"themes\.\d+\.emoji",
    r"themes\.\d+\.items\.\d+\.(title|summary|tag)(_en)?",
    r"themes\.\d+\.items\.\d+\.(url|source)",
    r"keywords\.\d+\.(term|desc)(_en)?",
    r"watchlist(_en)?\.\d+",
)]
# 允许整条删掉的东西：专题、条目、关键词、观察清单的一行。
REMOVE_PATTERNS = [re.compile(p) for p in (
    r"themes\.\d+", r"themes\.\d+\.items\.\d+", r"keywords\.\d+", r"watchlist\.\d+",
)]
FIELD_NAMES = {"headline": "大标题", "subhead": "副标题", "tldr": "速览", "title": "标题", "lead": "导语",
               "analysis": "深度解读", "emoji": "emoji", "summary": "正文", "tag": "标签", "url": "链接",
               "source": "来源", "term": "词", "desc": "解释"}

# 正式网页里会按「行内标签」渲染的字段（build_site.safe_inline）：速览、条目正文、深度解读。
# 别的字段一律转义成纯文字，写什么都不会变成标签，所以只有这几类要查标签配对。
RICH_PATTERNS = [re.compile(p) for p in (
    r"tldr(_en)?",
    r"themes\.\d+\.items\.\d+\.summary(_en)?",
    r"themes\.\d+\.analysis(_en)?",
)]
# 和 build_site.safe_inline 放行的写法一致：<span class='hl|hl-d|term'>…</span> 与 <b> <i> <strong> <em>
_TAG_TOKEN = re.compile(r"<(?=/?[A-Za-z])[^<>]*>?")
_SPAN_OPEN = re.compile(r"<span class=(['\"])(?:hl-d|hl|term)\1>")
_BARE_TAG = re.compile(r"<(/?)(b|i|strong|em)>")


class DeskError(Exception):
    """给作者看的人话错误（输入不合法 / 线上版本变了 / git 失败），不带堆栈。"""


def repo():
    return os.environ.get("DESK_REPO") or ROOT


def desk_dir():
    return os.environ.get("DESK_DIR") or os.path.join(repo(), ".desk")


def ref():
    return f"{REMOTE}/{BRANCH}"


# ────────────────────────────── git ──────────────────────────────

def _git(*args, env=None, stdin=None, timeout=60, check=True):
    """跑一条 git（参数列表，不经 shell）。stdin 传 bytes。失败抛 DeskError。"""
    # 后台没有终端可供输入：凭据缺失时让 git 立刻报错，而不是停在那里等人敲用户名
    env = dict(env or os.environ, GIT_TERMINAL_PROMPT="0")
    try:
        r = subprocess.run(["git", "-C", repo(), *args], capture_output=True, input=stdin,
                           timeout=timeout, env=env)
    except subprocess.TimeoutExpired:
        raise DeskError(f"git {args[0]} 超时（网络问题？）") from None
    except FileNotFoundError:
        raise DeskError("找不到 git 命令") from None
    out, err = r.stdout.decode("utf-8", "replace"), r.stderr.decode("utf-8", "replace")
    if check and r.returncode != 0:
        raise DeskError(f"git {args[0]} 失败：{(err or out).strip()[:400]}")
    return r.returncode, out, err


def fetch():
    """把 origin/main 更新到最新（只动远端跟踪引用，不碰工作区和当前分支）。"""
    _git("fetch", "--quiet", REMOTE, BRANCH, timeout=90)


def tip():
    return _git("rev-parse", "--verify", ref())[1].strip()


def digest_path(date):
    return f"data/digest_{date}.json"


def edits_path(date):
    return f"{EDITS_DIR}/edits_{date}.json"


def check_date(date):
    date = str(date or "").strip()
    if not DATE_RE.fullmatch(date):
        raise DeskError("日期格式应为 YYYY-MM-DD")
    return date


def _blob(path):
    """origin/main 上某个文件的 (blob id, 文本)；不存在 → (None, None)。"""
    code, out, _ = _git("rev-parse", "--verify", "-q", f"{ref()}:{path}", check=False)
    if code != 0:
        return None, None
    blob = out.strip()
    return blob, _git("cat-file", "blob", blob)[1]


def read_base(date):
    """线上版本：返回 (digest, blob id, 原始文本)。"""
    date = check_date(date)
    blob, raw = _blob(digest_path(date))
    if blob is None:
        raise DeskError(f"origin/{BRANCH} 上没有 {date} 这一期（先点「同步」试试）")
    try:
        digest = json.loads(raw)
    except ValueError:
        raise DeskError(f"{digest_path(date)} 不是合法 JSON，先在 GitHub 上修好它") from None
    if not isinstance(digest, dict):
        raise DeskError(f"{digest_path(date)} 的顶层不是对象")
    return digest, blob, raw


def list_issues(limit=LIST_LIMIT):
    """origin/main 上最近的期次（新的在前），带状态与本机是否有没推送的改动。"""
    _, out, _ = _git("ls-tree", "--name-only", ref(), "data/")
    dates = sorted((m.group(1) for m in (re.fullmatch(r"data/digest_(" + DATE_RE.pattern + r")\.json", n)
                                          for n in out.splitlines()) if m), reverse=True)[:limit]
    issues = []
    for date in dates:
        try:
            digest, _, _ = read_base(date)
        except DeskError:
            continue
        take = raw_take(digest)
        draft = load_draft(date)
        issues.append({
            "date": date,
            "status": status_of(digest),
            "headline": re.sub(r"<[^>]+>", "", str(digest.get("headline") or "")),
            "take": "approved" if take.get("approved") is True else ("draft" if take else "none"),
            "local_changes": count_changes(draft),
        })
    return issues


# ────────────────────────────── 字段路径 ──────────────────────────────

def _parts(path):
    return [int(p) if p.isdigit() else p for p in path.split(".")]


def _matches(path, patterns):
    return isinstance(path, str) and any(p.fullmatch(path) for p in patterns)


def _container(digest, path):
    """走到路径的倒数第二层，返回 (容器, 最后一段)。路径在线上版本里不存在 → DeskError。"""
    parts = _parts(path)
    node = digest
    for p in parts[:-1]:
        try:
            node = node[p]
        except (KeyError, IndexError, TypeError):
            raise DeskError(f"线上版本里没有 {path}（这一期的结构变了？）") from None
    last = parts[-1]
    if isinstance(last, int):
        if not isinstance(node, list) or last >= len(node):
            raise DeskError(f"线上版本里没有 {path}（这一期的结构变了？）")
    elif not isinstance(node, dict):
        raise DeskError(f"线上版本里没有 {path}（这一期的结构变了？）")
    return node, last


def get_field(digest, path):
    """取一个文字字段；字典里缺这个键算空串（比如某条没有 tag_en）。"""
    node, last = _container(digest, path)
    v = node[last] if isinstance(last, int) else node.get(last)
    return v if isinstance(v, str) else ("" if v is None else str(v))


def _title_of(node):
    if isinstance(node, dict):
        return re.sub(r"<[^>]+>", "", str(node.get("title") or node.get("term") or ""))
    return str(node or "")


def where(digest, path):
    """给人看的位置描述，写进改稿记录和冲突提示。"""
    parts = _parts(path)
    try:
        if parts[0] == "themes":
            theme = digest["themes"][parts[1]]
            s = f"专题「{_title_of(theme)}」"
            if len(parts) >= 4 and parts[2] == "items":
                s += f" · 条目「{_title_of(theme['items'][parts[3]])}」"
        elif parts[0] == "keywords":
            s = f"关键词「{_title_of(digest['keywords'][parts[1]])}」"
        elif parts[0] in ("watchlist", "watchlist_en"):
            s = f"观察清单第 {parts[1] + 1} 条"
        else:
            s = ""
    except (KeyError, IndexError, TypeError):
        s = path
    last = parts[-1]
    if isinstance(last, str) and parts[0] not in ("watchlist", "watchlist_en"):
        name = last[:-3] if last.endswith("_en") else last
        s = (s + " · " if s else "") + FIELD_NAMES.get(name, name)
    return s + ("（英文）" if str(parts[0]).endswith("_en") or str(last).endswith("_en") else "")


def _removal_label(digest, path):
    node, last = _container(digest, path)
    return _title_of(node[last])[:120]


def markup_problem(text):
    """速览 / 正文 / 深度解读里的行内标签有没有配对。没问题返回 ''，有问题返回一句人话。

    典型事故：审核时不小心删掉一个 </span>，网页上高亮会一路延续到段尾，而页面不会报任何错。
    不认识的标签（或写了一半的 <span class='hl'）在网页上会被原样显示成文字，同样要拦住。
    """
    stack = []
    for m in _TAG_TOKEN.finditer(str(text or "")):
        tok = m.group(0)
        name = closing = None
        if _SPAN_OPEN.fullmatch(tok):
            name, closing = "span", False
        elif tok == "</span>":
            name, closing = "span", True
        else:
            bare = _BARE_TAG.fullmatch(tok)
            if bare:
                name, closing = bare.group(2), bool(bare.group(1))
        if name is None:
            if tok.endswith(">") or tok.startswith(("<span", "</span")):
                return (f"有不认识的标签「{tok[:30]}」：这里只能用 <span class='hl'>、<span class='hl-d'>、"
                        "<span class='term'> 加 </span>（其余标签会在网页上原样显示成文字）")
            continue                  # 没写完、也不像高亮标签的 “a<b” 之类：网页上就是普通文字，不管
        if not closing:
            stack.append(name)
        elif not stack:
            return f"多了一个 {tok}，前面没有对应的开头"
        elif stack[-1] != name:
            return f"{tok} 和前面还没收尾的 <{stack[-1]}> 对不上"
        else:
            stack.pop()
    if stack:
        return (f"有 {len(stack)} 个 <{stack[-1]}…> 没有用 </{stack[-1]}> 收尾"
                "（高亮会一直延续到段尾）")
    return ""


def markup_problems(draft):
    """草稿里每处「这次改出来的」标签没配对 → 人话列表。保存时已经拦过一次；推送前再查一遍，
    是为了旧页面、直接调接口、升级前存下的旧草稿也绕不过去。"""
    out = []
    for path, e in ((draft or {}).get("set") or {}).items():
        if not _matches(path, RICH_PATTERNS) or not isinstance(e, dict):
            continue
        bad = markup_problem(e.get("after"))
        if bad and not markup_problem(e.get("before")):
            out.append(f"{e.get('where') or path}：{bad}")
    return out


def _under(path, removed):
    """path 是不是落在某个要删掉的东西里面（含观察清单英文行跟着中文行走）。"""
    for r in removed:
        if path == r or path.startswith(r + "."):
            return True
        if r.startswith("watchlist.") and path == "watchlist_en." + r.split(".")[1]:
            return True
    return False


# ────────────────────────────── 本机草稿 ──────────────────────────────

def _take_state(digest):
    t = raw_take(digest)
    return {"zh": normalize(t.get("zh")), "en": normalize(t.get("en")), "approved": t.get("approved") is True}


def make_draft(base, blob, payload, old=None, accept_base=False, errors=None, error_paths=None):
    """把前端交来的修改校验成一份草稿。

    payload：{"set": {路径: 新文字}, "remove": [路径], "take": {"zh","en","approved"} 或 None}
    草稿里每处修改都记着「改之前线上是什么」（before）和「改的是哪一条」（where）。线上版本后来变了，
    就靠这两样发现冲突；accept_base=True 表示作者看过冲突、决定以自己的为准——按线上现在的样子重记。
    errors：传一个列表进来，则「某个字段填得不合格」（过长 / 链接不是 http）只记进列表、跳过那个字段，
    其余照常保存（否则一个填错的链接会让之后所有改动都存不上）；不传则直接抛错。
    error_paths：再传一个字典进来，就把「哪个字段、一句话说明」也记进去，页面用它在字段下面标红。
    """
    if not isinstance(payload, dict):
        raise DeskError("请求格式不对")

    def problem(msg, path=None, short=None):
        if errors is None:
            raise DeskError(msg)
        errors.append(msg)
        if error_paths is not None and path:
            error_paths[path] = short or msg
    # 草稿里已有、但线上版本里已经没有的位置（比如那个专题在别处被删了）：原样留着，由 conflicts() 报出来；
    # accept_base 时丢掉。新提交的修改指向不存在的位置，才是请求本身有错。
    prev = old if isinstance(old, dict) else {}
    prev_set = prev.get("set") if isinstance(prev.get("set"), dict) else {}
    prev_remove = prev.get("remove") if isinstance(prev.get("remove"), dict) else {}
    old = prev if not accept_base else {}
    draft = {"date": base.get("date", ""), "base_blob": blob, "set": {}, "remove": {}, "take": None}

    removes = payload.get("remove") or []
    if not isinstance(removes, list):
        raise DeskError("remove 应为列表")
    for path in removes:
        if not _matches(path, REMOVE_PATTERNS):
            raise DeskError(f"不能删除：{str(path)[:80]}")
        try:
            label = _removal_label(base, path)
        except DeskError:
            if isinstance(prev_remove.get(path), dict):
                if not accept_base:
                    draft["remove"][path] = prev_remove[path]
                continue
            raise
        kept = (old.get("remove") or {}).get(path)
        draft["remove"][path] = {"label": kept["label"] if isinstance(kept, dict) and "label" in kept else label}

    sets = payload.get("set") or {}
    if not isinstance(sets, dict):
        raise DeskError("set 应为对象")
    for path, after in sets.items():
        if not _matches(path, SET_PATTERNS):
            raise DeskError(f"这个字段不能改：{str(path)[:80]}")
        if not isinstance(after, str):
            raise DeskError(f"{path} 应为文字")
        after = after.strip()
        if len(after) > MAX_FIELD_CHARS:
            problem(f"{where(base, path)} 过长（{len(after)} 字 > 上限 {MAX_FIELD_CHARS}），这一处没有保存",
                    path, f"过长（{len(after)} 字 > 上限 {MAX_FIELD_CHARS}），这一处没有保存")
            continue
        if path.endswith(".url") and after and not re.match(r"https?://", after):
            problem(f"{where(base, path)} 需以 http(s):// 开头，这一处没有保存",
                    path, "需以 http(s):// 开头，这一处没有保存")
            continue
        try:
            cur = get_field(base, path)
        except DeskError:
            if isinstance(prev_set.get(path), dict):
                if not accept_base:
                    draft["set"][path] = dict(prev_set[path], after=after)
                continue
            raise
        kept = (old.get("set") or {}).get(path)
        before = kept["before"] if isinstance(kept, dict) and isinstance(kept.get("before"), str) else cur
        if after == cur.strip():
            continue                      # 和线上一样 = 没改（或者线上已经是这个样子了）
        if _matches(path, RICH_PATTERNS):
            bad = markup_problem(after)
            if bad and not markup_problem(cur):      # 线上本来就有问题的不拦：不是这次改出来的
                problem(f"{where(base, path)}：{bad}，这一处没有保存", path, f"{bad}，这一处没有保存")
                continue
        # where：动手时这个位置是哪一条（专题 / 条目的标题）。路径只是下标——线上要是删了前面的专题，
        # 同一个下标就指向别的条目了；conflicts() 靠它发现「位置还在，但已经不是那一条」。
        spot = kept["where"] if isinstance(kept, dict) and isinstance(kept.get("where"), str) else where(base, path)
        draft["set"][path] = {"before": before, "after": after, "where": spot}

    take = payload.get("take")
    if take is not None:
        if not isinstance(take, dict):
            raise DeskError("take 应为对象")
        after = {"zh": normalize(take.get("zh")), "en": normalize(take.get("en")),
                 "approved": take.get("approved") is True}
        cur = _take_state(base)
        kept = old.get("take")
        before = kept["before"] if isinstance(kept, dict) and isinstance(kept.get("before"), dict) else cur
        if after != cur:
            draft["take"] = dict(after, before=before)
    return draft


def count_changes(draft):
    if not isinstance(draft, dict):
        return 0
    return len(draft.get("set") or {}) + len(draft.get("remove") or {}) + (1 if draft.get("take") else 0)


def conflicts(base, draft):
    """线上版本在你动手之后又变了的地方（人话列表）。空 = 可以放心套用。"""
    out = []
    if not isinstance(draft, dict):
        return out
    for path, e in (draft.get("set") or {}).items():
        try:
            cur = get_field(base, path)
        except DeskError:
            out.append(f"{e.get('where') or path}：线上版本里已经没有这个位置")
            continue
        if cur not in (e.get("before"), e.get("after")):
            out.append(f"{where(base, path)}：线上的文字在你修改之后变了")
        elif e.get("where") and where(base, path) != e["where"]:
            out.append(f"{e['where']}：线上这个位置现在是别的内容（{where(base, path)}）")
    for path, e in (draft.get("remove") or {}).items():
        try:
            label = _removal_label(base, path)
        except DeskError:
            out.append(f"要删除的「{e.get('label') or path}」：线上版本里已经没有这个位置")
            continue
        if label != e.get("label"):
            out.append(f"要删除的「{e.get('label')}」：线上这个位置现在是「{label}」")
    take = draft.get("take")
    if take:
        cur = _take_state(base)
        after = {k: take.get(k) for k in ("zh", "en", "approved")}
        if cur not in (take.get("before"), after):
            out.append("我的判断：线上的文字或审核状态在你修改之后变了")
    return out


def _draft_file(date):
    return os.path.join(desk_dir(), "drafts", f"{check_date(date)}.json")


def load_draft(date):
    try:
        with open(_draft_file(date), encoding="utf-8") as f:
            d = json.load(f)
    except (OSError, ValueError):
        return None
    return d if isinstance(d, dict) else None


def save_draft(date, draft):
    """原子写到 .desk/drafts/；没有任何改动就删掉文件。"""
    path = _draft_file(date)
    if not count_changes(draft):
        clear_draft(date)
        return
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(draft, f, ensure_ascii=False, indent=2)
        f.write("\n")
    os.replace(tmp, path)


def clear_draft(date):
    try:
        os.remove(_draft_file(date))
    except OSError:
        pass


def draft_for_client(draft):
    """草稿 → 前端用的简化形态（只要「改成了什么」）。"""
    d = draft if isinstance(draft, dict) else {}
    take = d.get("take")
    return {"set": {p: e.get("after", "") for p, e in (d.get("set") or {}).items()},
            "remove": sorted(d.get("remove") or {}),
            "take": {k: take.get(k) for k in ("zh", "en", "approved")} if take else None}


# ────────────────────────────── 套用修改 ──────────────────────────────

def apply_draft(base, draft):
    """把草稿套到线上版本上。返回 (新 digest, 改稿记录条目, 提示)；不改传入的 base。"""
    digest = copy.deepcopy(base)
    entries, notes = [], []
    draft = draft if isinstance(draft, dict) else {}
    removed = sorted(draft.get("remove") or {})

    for path, e in (draft.get("set") or {}).items():
        if _under(path, removed):
            continue                      # 整条都要删了，里面的修改不用记
        node, last = _container(digest, path)
        cur = get_field(base, path)
        if cur == e["after"]:
            continue
        node[last] = e["after"]
        entries.append({"op": "set", "path": path, "where": where(base, path), "before": cur, "after": e["after"]})

    take = draft.get("take")
    if take:
        cur = _take_state(base)
        action = "approve" if take["approved"] and not cur["approved"] else (
            "unapprove" if cur["approved"] and not take["approved"] else "save")
        # 编辑台里中英文两段都摆在你眼前，所以英文按你看到的原样交过去（所见即所得）；
        # 填表入口那条「改了中文没填英文就清掉 AI 英文草稿」的保护在这里不触发，改由「英文没跟上」的提示代替。
        zh_in = take["zh"] if take["zh"] != cur["zh"] else ""
        if cur["zh"] and not take["zh"]:
            notes.append("中文判断留空 = 保留原来的文字；不想显示这段判断，取消「批准」即可。")
        try:
            new_take, take_notes, _ = apply_take(base, zh_in, take["en"], action)
        except TakeError as err:
            raise DeskError(f"我的判断：{err}") from None
        notes += take_notes
        if not take["en"] and new_take.get("en"):
            new_take["en"] = ""           # 你把英文清空了：就是不要英文判断
            if new_take.get("approved"):
                notes.append("英文为空：英文页和英文 X thread 不会显示判断（中文各渠道正常显示）。")
        if new_take != base.get("my_take"):
            digest["my_take"] = new_take
            for lang in ("zh", "en"):
                if normalize(new_take.get(lang)) != cur[lang]:
                    entries.append({"op": "set", "path": f"my_take.{lang}", "where": "我的判断" + ("（英文）" if lang == "en" else ""),
                                    "before": cur[lang], "after": normalize(new_take.get(lang))})
            if new_take.get("approved") is not cur["approved"]:
                entries.append({"op": "approve" if new_take.get("approved") else "unapprove",
                                "path": "my_take.approved", "where": "我的判断"})

    # 删除放最后做，且先删深的、下标大的——前面的下标才不会错位
    wl, wl_en = base.get("watchlist"), base.get("watchlist_en")
    paired = isinstance(wl, list) and isinstance(wl_en, list) and len(wl) == len(wl_en)
    for path in sorted(removed, key=lambda p: (len(_parts(p)), [x for x in _parts(p) if isinstance(x, int)]), reverse=True):
        label = _removal_label(base, path)
        node, last = _container(digest, path)
        del node[last]
        if path.startswith("watchlist.") and paired:
            del digest["watchlist_en"][last]
        entries.append({"op": "remove", "path": path, "where": where(base, path), "before": label})
    return digest, entries, notes


def env_value(name):
    """环境变量优先，其次仓库根目录的 .env（已被 git 忽略；与「翻译成英文」读密钥是同一个文件）。都没有 → ''。"""
    import desk_translate               # 放在函数里：desk_translate 反过来要 import 本模块
    return (os.environ.get(name) or "").strip() or (desk_translate.read_env_file().get(name) or "").strip()


def site_base():
    """正式站点的地址：SITE_BASE_URL（环境变量或 .env，和 CI 里的同名密钥保持一致，预览才与真发的 thread 一样），
    都没设就用品牌域名。"""
    import brand
    return (env_value("SITE_BASE_URL") or f"https://{brand.DOMAIN}").rstrip("/")


def links(date, digest):
    """这一期在线上的几个地方：预览 / 正式页、公众号版（给你复制去发微信的那一页）、X thread 文件。"""
    base, slug = site_base(), repo_slug()
    wx = (digest.get("wechat") or {}).get("html") if isinstance(digest.get("wechat"), dict) else ""
    return {"page": f"{base}/digests/digest_{date}.html",
            "wechat": f"{base}/{wx}" if wx else "",
            "x_file": f"https://github.com/{slug}/blob/{BRANCH}/data/x_thread_{date}.md" if slug else ""}


def x_thread(digest, lang="zh"):
    """按现在的内容生成 X thread（与工作流写进 data/x_thread_<日期>.md 的是同一个函数）。
    返回 {"tweets": [{"text", "len"}], "warns": [...], "cover": 第 1 条配图的地址}。"""
    import build_x_thread as BX
    lang = "en" if lang == "en" else "zh"
    if lang == "en" and not str(digest.get("headline_en") or "").strip():
        return {"tweets": [], "warns": ["这一期没有英文版，没有英文 thread。"], "cover": ""}
    try:
        tweets, warns = BX.build_thread(digest, site_base(), env_value("SUBSCRIBE_URL"), lang)
    except Exception as e:  # noqa: BLE001  thread 只是辅助视图，出错不该拖垮保存
        return {"tweets": [], "warns": [f"生成 X thread 出错：{e}"], "cover": ""}
    cover = (digest.get("wechat") or {}).get("cover_wide") if isinstance(digest.get("wechat"), dict) else ""
    return {"tweets": [{"text": t, "len": BX.x_len(t)} for t in tweets], "warns": warns,
            "limit": BX.X_LIMIT, "cover": f"{site_base()}/{cover}" if cover else ""}


# ────────────────────────────── 小红书 ──────────────────────────────
# 文字实时算（和 X thread 一样，每次保存草稿都回一份）；图片要起浏览器截图，点「生成图片」才出，
# 按内容指纹缓存在 .desk/xhs/<日期>/<指纹>/，内容没变再点就是秒开。
XHS_KEY_RE = re.compile(r"[0-9a-f]{12}")
_XHS_RENDER_LOCK = threading.Lock()          # 同一时间只起一个浏览器截图


def xhs_pack(digest):
    """按现在的内容算小红书文字素材（与命令行 build_xhs.py 是同一个函数）。出错只回告警，不拖垮保存。"""
    import build_xhs as BX
    try:
        return BX.build_pack(digest)
    except Exception as e:  # noqa: BLE001
        return {"title": "", "body": "", "tags": [], "warns": [f"生成小红书素材出错：{e}"], "draft": False,
                "take_ok": False, "draft_take": "", "cards": [], "key": "", "title_max": BX.TITLE_MAX,
                "body_max": BX.BODY_MAX}


def _xhs_dir(date, key):
    check_date(date)
    if not XHS_KEY_RE.fullmatch(str(key or "")):
        raise DeskError("图片版本号不合法")
    return os.path.join(desk_dir(), "xhs", date, key)


def render_xhs(date, digest):
    """把当前内容的卡片截成图。返回 {"key", "cards": [文件名], "warns": [...]}。已出过的直接复用。"""
    import build_xhs as BX
    pack = xhs_pack(digest)
    key = pack["key"]
    if not key:
        raise DeskError("；".join(pack["warns"]) or "这一期出不了小红书素材")
    out_dir = _xhs_dir(date, key)
    meta = os.path.join(out_dir, "meta.json")
    with _XHS_RENDER_LOCK:
        if os.path.exists(meta):
            try:
                with open(meta, encoding="utf-8") as f:
                    m = json.load(f)
                if all(os.path.exists(os.path.join(out_dir, n)) for n in m["cards"]):
                    return {"key": key, "cards": m["cards"], "warns": m["warns"], "cached": True}
            except (OSError, ValueError, KeyError):
                pass
        try:
            names, warns = BX.render_images(digest, out_dir)
        except ImportError:
            raise DeskError("没装 playwright，出不了图。装法：pip install playwright && python -m playwright install chromium") from None
        except Exception as e:  # noqa: BLE001
            raise DeskError(f"出图失败：{e}") from None
        with open(meta, "w", encoding="utf-8") as f:
            json.dump({"cards": names, "warns": warns}, f, ensure_ascii=False)
        day = os.path.dirname(out_dir)             # 同一天只留最新这一版，别越攒越多
        for d in os.listdir(day):
            if d != key:
                shutil.rmtree(os.path.join(day, d), ignore_errors=True)
    return {"key": key, "cards": names, "warns": warns, "cached": False}


def xhs_card_path(date, key, name):
    """一张卡的文件路径；只认我们自己命名、且已生成的图，别的一律拒绝（防路径穿越）。"""
    import build_xhs as BX
    if not BX._CARD_FILE.fullmatch(str(name or "")):
        raise DeskError("卡片名不合法")
    path = os.path.join(_xhs_dir(date, key), name)
    if not os.path.isfile(path):
        raise DeskError("这张图还没生成，或内容已经变了，请重新生成图片")
    return path


def xhs_zip(date, key):
    """这一版全部卡片打成一个 zip（按顺序命名，解压即可按顺序上传）。"""
    d = _xhs_dir(date, key)
    import build_xhs as BX
    names = sorted(n for n in (os.listdir(d) if os.path.isdir(d) else []) if BX._CARD_FILE.fullmatch(n))
    if not names:
        raise DeskError("还没有生成图片")
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_STORED) as z:     # png 已压缩，不再压
        for n in names:
            z.write(os.path.join(d, n), n)
    return buf.getvalue()


def xhs_folder(date, key):
    d = _xhs_dir(date, key)
    if not os.path.isdir(d):
        raise DeskError("还没有生成图片")
    return d


# ─────────────────────────────────────────────────────────
# 新闻视频：看这期有没有成片、从 Actions 产物下载到本机、补做
# ─────────────────────────────────────────────────────────
VIDEO_WORKFLOW = "news-video.yml"
PACK_MODE = "素材包（截图 + 配音 + 字幕，本机装进 CapCut / 剪映）"     # 与 news-video.yml 的 mode 选项一致（tests 核对）
DAILY_MODE = "日播（旁白 mp3 进播客订阅源 + 合成视频传 YouTube）"        # 同上；发布勾「出日播」时由 review.yml 触发
VIDEO_ARTIFACT = "news-video-{date}"
PACK_ARTIFACT = "news-pack-{date}"


def video_dir(date):
    return os.path.join(repo(), "output", "video", check_date(date))


def video_file_path(date, kind="mp4"):
    """本机成片 / 字幕的路径；只认 output/video/<date>/<date>.<mp4|srt>，别的一律拒绝。不存在 → DeskError。"""
    date = check_date(date)
    if kind not in ("mp4", "srt"):
        raise DeskError("只能取 mp4 或 srt")
    p = os.path.join(video_dir(date), f"{date}.{kind}")
    if not os.path.isfile(p):
        raise DeskError("这期的成片还没下载到本机" if kind == "mp4" else "这期的字幕文件不在本机")
    return p


def video_state(date):
    """这期视频的状态：线上分镜表（origin/main 的 data/video_<date>.json）+ 本机有没有成片。"""
    date = check_date(date)
    _, raw = _blob(f"data/video_{date}.json")
    st = {"date": date, "exists": raw is not None, "rendered": False, "take_approved": False, "shots": 0, "narration_chars": 0,
          "duration_sec": None, "size_mb": None, "rendered_at": "", "youtube": "", "privacy": "",
          "local": False, "local_srt": False, "local_path": "", "actions_url": actions_url(VIDEO_WORKFLOW),
          "pack_remote": False, "pack_local": False, "apps": {}}
    if raw:
        try:
            v = json.loads(raw)
        except ValueError:
            v = {}
        vid = v.get("video") if isinstance(v.get("video"), dict) else {}
        yt = vid.get("youtube") if isinstance(vid.get("youtube"), dict) else {}
        st["pack_remote"] = bool(v.get("audio")) and any(x.get("start") is not None for x in v.get("shots") or [])
        st.update({"take_approved": v.get("take_approved") is True, "shots": len(v.get("shots") or []),
                   "narration_chars": v.get("narration_chars") or 0, "duration_sec": vid.get("duration_sec"),
                   "size_mb": vid.get("size_mb"), "rendered_at": vid.get("rendered_at") or "",
                   "rendered": bool(vid.get("file")),
                   "youtube": yt.get("url") or "", "privacy": yt.get("privacy") or ""})
    try:
        import build_capcut_draft as CD
        st["apps"] = {k: bool(v) for k, v in CD.app_dirs().items()}
    except Exception:                      # 没有这个模块也别拖垮状态读取
        st["apps"] = {}
    st["pack_local"] = pack_local_ok(date)
    mp4 = os.path.join(video_dir(date), f"{date}.mp4")
    st["local"] = os.path.isfile(mp4)
    st["local_srt"] = os.path.isfile(os.path.join(video_dir(date), f"{date}.srt"))
    st["local_path"] = mp4 if st["local"] else ""
    if st["local"]:
        st["size_mb"] = st["size_mb"] or round(os.path.getsize(mp4) / 1e6, 1)
    return st


def _gh(args, runner, timeout):
    cmd = ["gh"] + args
    slug = repo_slug()
    if slug:
        cmd += ["-R", slug]
    try:
        return runner(cmd, capture_output=True, timeout=timeout, cwd=repo())
    except FileNotFoundError:
        raise DeskError("没装 gh 命令行工具") from None
    except subprocess.TimeoutExpired:
        raise DeskError("gh 命令超时") from None


def _out(r):
    o = r.stdout or b""
    return o.decode("utf-8", "replace") if isinstance(o, bytes) else str(o)


def _err(r):
    e = r.stderr or r.stdout or b""
    return (e.decode("utf-8", "replace") if isinstance(e, bytes) else str(e)).strip()[:300]


def _download_artifact(date, artifact, marker, exts, runner):
    """从「新闻视频」工作流的 Actions 产物 artifact 下载到 output/video/<date>/。产物只留 1 天（2026-10-26 起）；
    从最近的运行往前找，找到就停。marker 是下载后必须在 output/video/<date>/ 里出现的文件名。返回 marker 的路径。
    每次先下到 output/video/ 下一个新建的临时目录，只在这次下来的文件里找 marker，再把同目录的同类文件挪进
    output/video/<date>/——不能在整个 output/video/ 里找：10-19 曾把本机另一个目录里同名的试听版成片当成了下载结果。"""
    import tempfile
    r = _gh(["run", "list", "--workflow", VIDEO_WORKFLOW, "--branch", BRANCH, "--json", "databaseId,conclusion,createdAt",
             "--limit", "30"], runner, 60)
    if r.returncode != 0:
        raise DeskError(f"列不出工作流运行记录：{_err(r)}")
    try:
        runs = json.loads(_out(r) or "[]")
    except ValueError:
        raise DeskError("gh 返回的运行记录不是 JSON") from None
    if not runs:
        raise DeskError("「新闻视频」工作流还没跑过")
    dest = os.path.join(repo(), "output", "video")
    os.makedirs(dest, exist_ok=True)
    target = os.path.join(video_dir(date), marker)
    tried = 0
    for run in runs:
        rid = str(run.get("databaseId") or "")
        if not rid.isdigit():
            continue
        tried += 1
        tmp = tempfile.mkdtemp(prefix=".dl_", dir=dest)
        try:
            r = _gh(["run", "download", rid, "-n", artifact, "-D", tmp], runner, 600)
            if r.returncode != 0:
                continue                      # 这次运行没有这期的产物（或已过期），看下一次
            for root, _, files in os.walk(tmp):
                if marker in files:
                    os.makedirs(video_dir(date), exist_ok=True)
                    for f in files:
                        if f.lower().endswith(exts):
                            shutil.move(os.path.join(root, f), os.path.join(video_dir(date), f))
                    return target
        finally:
            shutil.rmtree(tmp, ignore_errors=True)
    raise DeskError(f"最近 {tried} 次运行里都没有 {date} 的产物（只留 1 天；或这期还没出）。过期了就在 Actions 里用「素材包」模式重跑这期")


VIDEO_MARK = ".video.json"        # 成片下载时记下它对应线上哪一版成片（渲染时间 + 时长），判断本机 mp4 是不是重跑之前的旧片


def _video_stamp(sl):
    vid = (sl or {}).get("video") if isinstance((sl or {}).get("video"), dict) else {}
    return {"rendered_at": vid.get("rendered_at") or "", "duration_sec": vid.get("duration_sec")}


def download_video(date, runner=subprocess.run):
    """下载全自动成片（mp4 + srt）。产物名 news-video-<date>。
    下完在目录里写 .video.json，记下这时线上分镜表里成片的版本（video_fresh 据此判断本机的 mp4 是不是旧的）。"""
    date = check_date(date)
    p = _download_artifact(date, VIDEO_ARTIFACT.format(date=date), f"{date}.mp4", (".mp4", ".srt"), runner)
    sl = _online_shotlist(date)
    if sl and isinstance(sl.get("video"), dict):
        with open(os.path.join(video_dir(date), VIDEO_MARK), "w", encoding="utf-8") as f:
            json.dump(_video_stamp(sl), f, ensure_ascii=False)
    return p


def video_fresh(date, sl=None):
    """本机成片是不是线上这一版：同一期 CI 重跑过（重抓画面 / 换旁白、重新渲染）而本机还是先前下的 mp4 → 旧的。
    有 .video.json → 比渲染时间 + 时长；没有（这个记号之前下的 / 手动换的）→ 比 mp4 时长（差 0.5 秒以上算旧）；
    本机没有 mp4 → False；线上没有分镜表 / 没有成片记录 / 量不出时长 → True（没法判断就不拦）。"""
    mp4 = os.path.join(video_dir(date), f"{date}.mp4")
    if not os.path.isfile(mp4):
        return False
    sl = sl if sl is not None else _online_shotlist(date)
    if not sl or not isinstance(sl.get("video"), dict):
        return True
    try:
        with open(os.path.join(video_dir(date), VIDEO_MARK), encoding="utf-8") as f:
            return json.load(f) == _video_stamp(sl)
    except (OSError, ValueError):
        pass
    want = sl["video"].get("duration_sec")
    if not want:
        return True
    try:
        r = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", mp4],
                           capture_output=True, text=True, timeout=30)
        return abs(float(r.stdout.strip()) - float(want)) < 0.5
    except (OSError, ValueError, subprocess.SubprocessError):
        return True


PACK_MARK = ".pack.json"          # 素材包下载时记下它对应线上哪一版分镜表（截图时间 + 配音时间），判断本机的是不是旧包


def _pack_stamp(sl):
    return {"captured_at": (sl or {}).get("captured_at") or "",
            "synthesized_at": ((sl or {}).get("audio") or {}).get("synthesized_at") or ""}


def _online_shotlist(date):
    """线上（origin/main）的分镜表；没有 / 读不出 → None。"""
    _, raw = _blob(video_path(date))
    try:
        return json.loads(raw) if raw else None
    except ValueError:
        return None


def download_pack(date, runner=subprocess.run):
    """下载素材包（每镜截图 + 片头卡 + 配音 + 原文划亮片段 fx_NN.mp4 / .json）。产物名 news-pack-<date>。
    下完在目录里写 .pack.json，记下这时线上分镜表的版本（pack_fresh 据此判断本机的包是不是旧的）。"""
    date = check_date(date)
    p = _download_artifact(date, PACK_ARTIFACT.format(date=date), "narration.mp3", (".png", ".mp3", ".mp4", ".json"), runner)
    sl = _online_shotlist(date)
    if sl:
        with open(os.path.join(video_dir(date), PACK_MARK), "w", encoding="utf-8") as f:
            json.dump(_pack_stamp(sl), f, ensure_ascii=False)
    return p


def pack_fresh(date, sl=None):
    """本机素材包是不是线上这一版分镜表的：同一期 CI 重跑过（换旁白 / 重抓画面）而本机还是先前下的包时，
    画面和配音是旧的、时间轴是新的，竖屏 / 草稿的字幕会对不上。
    有 .pack.json → 比截图时间 + 配音时间；没有（这个记号之前下的包）→ 比配音时长（差 0.5 秒以上算旧）；
    本机没有包 → False；线上没有分镜表 / 量不出时长 → True（没法判断就不拦）。"""
    if not pack_local_ok(date):
        return False
    sl = sl if sl is not None else _online_shotlist(date)
    if not sl:
        return True
    try:
        with open(os.path.join(video_dir(date), PACK_MARK), encoding="utf-8") as f:
            return json.load(f) == _pack_stamp(sl)
    except (OSError, ValueError):
        pass
    want = (sl.get("audio") or {}).get("duration_sec")
    if not want:
        return True
    try:
        r = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0",
                            os.path.join(video_dir(date), "narration.mp3")], capture_output=True, text=True, timeout=30)
        return abs(float(r.stdout.strip()) - float(want)) < 0.5
    except (OSError, ValueError, subprocess.SubprocessError):
        return True


def pack_local_ok(date):
    d = video_dir(date)
    try:
        names = os.listdir(d)
    except OSError:
        return False
    return "narration.mp3" in names and any(re.fullmatch(r"shot_\d{2}\.png", n) for n in names)


def _timed_shotlist(date):
    """线上分镜表（含配音时间轴，即出过素材包的那份）。没有 / 还没出素材包 → DeskError。"""
    _, raw = _blob(video_path(date))
    if raw is None:
        raise DeskError("这一期还没有分镜表")
    try:
        sl = json.loads(raw)
    except ValueError:
        raise DeskError("线上的分镜表读不出来") from None
    if not sl.get("audio") or not any(s.get("start") is not None for s in sl.get("shots") or []):
        raise DeskError("这期还没出素材包（没有配音和时间轴）：先发布并勾「出素材包」，或点「补做素材包」")
    return sl


def install_draft(date, app, now=None):
    """用线上分镜表（含时间轴）+ 已下载的素材包，在本机生成 CapCut / 剪映草稿并装进软件的草稿目录。
    不联网；已有同名草稿不会被覆盖。返回 {"installed", "name", "segments", "subs", "duration_sec", "broll", "warnings"}。"""
    import build_capcut_draft as CD
    date = check_date(date)
    if app not in ("capcut", "jianying"):
        raise DeskError("app 只能是 capcut 或 jianying")
    label = "CapCut" if app == "capcut" else "剪映"
    target = CD.app_dirs().get(app) or ""
    if not target:
        raise DeskError(f"没找到 {label} 的草稿目录：先安装并打开一次 {label}")
    sl = _timed_shotlist(date)
    if not pack_local_ok(date):
        raise DeskError("素材包还没下载到本机：先点「下载素材包」")
    if not pack_fresh(date, sl):
        raise DeskError("本机素材包是这期重跑之前的旧包（画面 / 配音和现在的分镜表对不上）：先点「下载素材包」重新下载")
    out_root = os.path.join(video_dir(date), "capcut")
    return CD.export_draft(sl, video_dir(date), out_root, install_dir=target)


def trigger_video(date, runner=subprocess.run):
    """手动补做这一期：触发 news-video.yml（它自己会核对已发布 + 判断已批准）。返回 (ok, 给作者看的话)。"""
    date = check_date(date)
    r = _gh(["workflow", "run", VIDEO_WORKFLOW, "--ref", BRANCH, "-f", f"date={date}", "-f", f"mode={PACK_MODE}"], runner, 60)
    if r.returncode != 0:
        return False, f"触发失败：{_err(r)}"
    return True, "已触发「新闻视频」工作流，约 10 分钟出素材包；出完回这里点「下载素材包」"


def video_folder(date):
    d = video_dir(date)
    if not os.path.isdir(d):
        raise DeskError("这期的成片还没下载到本机")
    return d


# ─────────────────────────────────────────────────────────
# 竖屏试水版（小红书 / 抖音）：素材包 → build_vertical_video.build，每件事一条；在后台线程里跑，页面轮询进度
# ─────────────────────────────────────────────────────────
FFMPEG_FULL_BIN = "/opt/homebrew/opt/ffmpeg-full/bin"     # 带 libass 的 ffmpeg（brew install ffmpeg-full）
VERTICAL_FILE = re.compile(r"([0-9]{4}-[0-9]{2}-[0-9]{2})(?:_[A-Za-z0-9]+)?_(s[0-9]{1,2})_vertical\.mp4")
VERTICAL_LOG_KEEP = 200
_VJOBS = {}                                  # 日期 → 这次出竖屏的进度（只在内存里；后台重启就没了，文件还在）
_VJOBS_LOCK = threading.Lock()


def vertical_dir(date):
    return os.path.join(video_dir(date), "vertical")


def _ffmpeg_path():
    """让本进程（及它起的 ffmpeg / ffprobe）先找带 libass 的 ffmpeg-full。只加一次。"""
    if os.path.isdir(FFMPEG_FULL_BIN):
        parts = os.environ.get("PATH", "").split(os.pathsep)
        if FFMPEG_FULL_BIN not in parts:
            os.environ["PATH"] = os.pathsep.join([FFMPEG_FULL_BIN] + [p for p in parts if p])


def vertical_job(date):
    """这期出竖屏的进度快照（没跑过 → None）。"""
    with _VJOBS_LOCK:
        j = _VJOBS.get(date)
        if not j:
            return None
        out = {k: v for k, v in j.items() if k != "log"}
        out["log"] = j["log"][-6:]
    end = out["finished"] or datetime.datetime.now().timestamp()
    out["elapsed_sec"] = int(end - out["started"])
    return out


def _vertical_worker(date, sl, stories, job, runner, ffmpeg_runner):
    import build_vertical_video as VV

    def step(text):
        with _VJOBS_LOCK:
            job["step"] = text

    def log(msg):
        msg = str(msg)
        with _VJOBS_LOCK:
            job["log"] = (job["log"] + [msg])[-VERTICAL_LOG_KEEP:]
            if msg.startswith("竖屏 ✓"):
                job["done"] += 1
                job["step"] = f"合成竖屏 {job['done']}/{job['total']}"
            elif msg.startswith("干净横屏：重渲"):
                job["step"] = "重渲不带字幕的横屏（第一次要 7～14 分钟），然后逐条合成竖屏"
            elif msg.startswith("干净横屏：复用"):
                job["step"] = f"合成竖屏 0/{job['total']}（每条一两分钟）"

    try:
        if not pack_local_ok(date):
            step("下载素材包（一两分钟）")
            download_pack(date, runner=runner)
        elif not pack_fresh(date, sl):
            step("本机素材包是这期重跑之前的旧包，重新下载（一两分钟）")
            download_pack(date, runner=runner)
        _ffmpeg_path()
        if ffmpeg_runner is None:
            import build_news_video as V
            if not V.has_libass():
                raise DeskError(f"ffmpeg 没有 libass，烧不了字幕：brew install ffmpeg-full（装到 {FFMPEG_FULL_BIN}）")
            ffmpeg_runner = V.run_ffmpeg
        step("检查干净横屏缓存…")
        outs = VV.build(copy.deepcopy(sl), video_dir(date), vertical_dir(date), stories=stories, log=log, runner=ffmpeg_runner)
        try:                                     # 分发包里的竖屏跟着更新（失败只记一行，不算出竖屏失败）
            import build_distribute as BD
            BD.build(date, sl, read_base(date)[0])
        except Exception as e:  # noqa: BLE001
            log(f"分发包没更新：{e}")
        with _VJOBS_LOCK:
            job.update(state="done", step=f"出完了：{len(outs)} 条", files=[os.path.basename(p) for p in outs])
    except Exception as e:  # noqa: BLE001  后台线程：错误交给页面显示，不往外抛
        with _VJOBS_LOCK:
            job.update(state="error", error=str(e)[:800] or type(e).__name__)
    finally:
        with _VJOBS_LOCK:
            job["finished"] = datetime.datetime.now().timestamp()


def start_vertical(date, runner=subprocess.run, ffmpeg_runner=None, wait=False):
    """开始出这一期全部单件竖屏（后台线程，马上返回进度快照）。同一时间只跑一个。
    runner：gh 的执行器（下载素材包用）；ffmpeg_runner：None = 真 ffmpeg（要 libass），测试传假的；wait：测试用，等跑完。"""
    date = check_date(date)
    sl = _timed_shotlist(date)
    stories = [s["id"] for s in sl.get("stories") or [] if isinstance(s, dict) and s.get("id")]
    if not stories:
        raise DeskError("分镜表里没有 stories，出不了单件竖屏")
    with _VJOBS_LOCK:
        busy = [d for d, j in _VJOBS.items() if j["state"] == "running"]
        if busy:
            raise DeskError(f"{busy[0]} 的竖屏还在出，等它出完再点")
        job = {"date": date, "state": "running", "step": "准备中…", "log": [], "done": 0, "total": len(stories),
               "started": datetime.datetime.now().timestamp(), "finished": None, "error": "", "files": []}
        _VJOBS[date] = job
    t = threading.Thread(target=_vertical_worker, args=(date, sl, stories, job, runner, ffmpeg_runner), daemon=True)
    t.start()
    if wait:
        t.join()
    return vertical_job(date)


def vertical_state(date, digest=None):
    """竖屏区块要的全部：能不能出、进度、每件事一行（本机有没有这条 mp4、发布文案）。"""
    date = check_date(date)
    st = {"ready": False, "reason": "", "pack_local": pack_local_ok(date), "job": vertical_job(date), "stories": []}
    try:
        import build_vertical_video as VV
        sl = _timed_shotlist(date)
    except (DeskError, ImportError) as e:
        st["reason"] = str(e)
        return st
    st["ready"] = True
    slug = date + (f"_{sl['edition']}" if sl.get("edition") else "")
    texts = {}
    if digest:
        try:
            texts = {p["id"]: p for p in VV.post_texts(sl, digest)}
        except Exception as e:  # noqa: BLE001  文案只是辅助，出错不拖垮视频页
            st["reason"] = f"生成发布文案出错：{e}"
    for s in sl.get("stories") or []:
        if not isinstance(s, dict) or not s.get("id"):
            continue
        name = f"{slug}_{s['id']}_vertical.mp4"
        p = os.path.join(vertical_dir(date), name)
        have = os.path.isfile(p)
        st["stories"].append({"id": s["id"], "story_title": s.get("title") or "", "file": name if have else "",
                              "size_mb": round(os.path.getsize(p) / 1e6, 1) if have else None,
                              "mtime": int(os.path.getmtime(p)) if have else 0,
                              "post": texts.get(s["id"])})
    return st


def vertical_file_path(date, name):
    """一条竖屏 mp4 的路径；只认 output/video/<date>/vertical/<date>[_版次]_sN_vertical.mp4，别的一律拒绝。"""
    date = check_date(date)
    m = VERTICAL_FILE.fullmatch(str(name or ""))
    if not m or m.group(1) != date:
        raise DeskError("竖屏文件名不合法")
    p = os.path.join(vertical_dir(date), name)
    if not os.path.isfile(p):
        raise DeskError("这条竖屏还没出")
    return p


# ─────────────────────────────────────────────────────────
# 分镜稿（发布前看旁白、改旁白、删镜头；随推送一起提交到 data/video_<date>.json）
# ─────────────────────────────────────────────────────────
# 本机分镜草稿 .desk/video/<date>.json：{"set": {"<镜头号>": 改后的旁白}, "remove": [镜头号], "full": 重新生成的整份或 null}
# 和日报草稿一样：相对 origin/main 上那份分镜表的改动；推送时套上去、重新校验、合格才进提交。
BOARD_FILE = re.compile(r"(shot_\d{2}|intro)\.png")
MAX_NARRATION_CHARS = 400


def video_path(date):
    return f"data/video_{check_date(date)}.json"


def _video_draft_file(date):
    return os.path.join(desk_dir(), "video", f"{check_date(date)}.json")


def _board_dir(date):
    return os.path.join(desk_dir(), "video", check_date(date), "shots")


def load_video_draft(date):
    try:
        with open(_video_draft_file(date), encoding="utf-8") as f:
            d = json.load(f)
    except (OSError, ValueError):
        d = {}
    d = d if isinstance(d, dict) else {}
    return {"set": {str(k): str(v) for k, v in (d.get("set") or {}).items() if isinstance(d.get("set"), dict)},
            "remove": sorted({int(x) for x in (d.get("remove") or []) if str(x).isdigit()}),
            "full": d.get("full") if isinstance(d.get("full"), dict) else None}


def video_draft_changes(d):
    return len(d.get("set") or {}) + len(d.get("remove") or []) + (1 if d.get("full") else 0)


def save_video_draft(date, d):
    path = _video_draft_file(date)
    if not video_draft_changes(d):
        clear_video_draft(date)
        return
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(d, f, ensure_ascii=False, indent=2)
        f.write("\n")
    os.replace(tmp, path)


def clear_video_draft(date):
    try:
        os.remove(_video_draft_file(date))
    except OSError:
        pass


def video_base(date):
    """origin/main 上这期的分镜表（每日出刊生成的草稿）；没有 → None。"""
    _, raw = _blob(video_path(date))
    if raw is None:
        return None
    try:
        v = json.loads(raw)
    except ValueError:
        return None
    return v if isinstance(v, dict) and isinstance(v.get("shots"), list) else None


def update_video_draft(date, set_map=None, remove=None):
    """前端传来的改动（镜头号 → 旁白；删除的镜头号）→ 合进本机分镜草稿。旁白与线上一样的不算改动。"""
    date = check_date(date)
    d = load_video_draft(date)
    base = d.get("full") or video_base(date)
    if not base:
        raise DeskError("这一期还没有分镜表（不再每天自动生成：先点「生成分镜」）")
    orig = {int(s["id"]): s.get("narration", "") for s in base["shots"] if isinstance(s.get("id"), int)}
    for k, v in (set_map or {}).items():
        if not str(k).isdigit() or int(k) not in orig:
            continue
        v = re.sub(r"\s+", " ", str(v or "")).strip()
        if len(v) > MAX_NARRATION_CHARS:
            raise DeskError(f"第 {k} 镜的旁白太长（{len(v)} 字，上限 {MAX_NARRATION_CHARS}）")
        if v and v != orig[int(k)]:
            d["set"][str(k)] = v
        else:
            d["set"].pop(str(k), None)
    if remove is not None:
        d["remove"] = sorted({int(x) for x in remove if str(x).isdigit() and int(x) in orig})
        for r in d["remove"]:
            d["set"].pop(str(r), None)
    save_video_draft(date, d)
    return d


def video_merged(date, digest):
    """线上分镜表（或本机重新生成的）套上本机改动，再按现在的日报重新校验。
    返回 (分镜表 or None, 错误列表, 警告列表, 改动数)。错误非空时返回的是没校验过的合并稿（仍可显示、继续改）。"""
    import build_shotlist as BS
    d = load_video_draft(date)
    base = d.get("full") or video_base(date)
    if not base:
        return None, [], [], 0
    sl = copy.deepcopy(base)
    removed = set(d.get("remove") or [])
    sl["shots"] = [s for s in sl["shots"] if s.get("id") not in removed]
    for s in sl["shots"]:
        k = str(s.get("id"))
        if k in d["set"]:
            s["narration"] = d["set"][k]
    sl["edited"] = bool(d["set"] or removed)
    changes = video_draft_changes(d)
    try:
        out = BS.revalidate(sl, digest)
        errors = []
    except BS.ShotlistError as e:
        out, errors = sl, [str(e)]
        out.setdefault("warnings", [])
    return out, errors, list(out.get("warnings") or []), changes


def video_board(date, digest):
    """给前端的分镜板：每镜的旁白（含你的改动）、画面类型、所属事件、本机有没有分镜画面；是否按旧内容写的。"""
    import build_shotlist as BS
    sl, errors, warnings, changes = video_merged(date, digest)
    if not sl:
        return {"exists": False, "changes": 0, "errors": [], "warnings": [], "shots": [], "stale": False, "edited": False}
    titles = {s["id"]: s.get("title", "") for s in sl.get("stories") or []}
    bdir = _board_dir(date)
    d = load_video_draft(date)
    base = d.get("full") or video_base(date) or sl
    merged = {s["id"]: s for s in sl["shots"]}
    removed = set(d.get("remove") or [])
    shots = []
    for s in base["shots"]:                      # 按线上那份列，删掉的也列出来（标 removed，可恢复）
        sid = s.get("id")
        m = merged.get(sid, s)
        nar = d["set"].get(str(sid), m.get("narration", ""))
        img = (m.get("image") if BOARD_FILE.fullmatch(str(m.get("image") or "")) else "") or (f"shot_{sid:02d}.png" if isinstance(sid, int) else "")
        shots.append({"id": sid, "kind": s.get("kind"), "story": titles.get(s.get("story"), ""),
                      "label": s.get("label") or s.get("number") or s.get("quote") or "",
                      "narration": nar, "chars": BS.narration_len(nar), "removed": sid in removed,
                      "changed": str(sid) in d["set"],
                      "broll": m.get("broll") or "", "visual_prompt": m.get("visual_prompt") or "",
                      "image": img if img and os.path.isfile(os.path.join(bdir, img)) else ""})
    return {"exists": True, "changes": changes, "errors": errors, "warnings": warnings, "shots": shots,
            "removed": sorted(removed),
            "stale": sl.get("source_hash") != BS.source_hash(digest), "edited": bool(sl.get("edited")),
            "take_approved": bool(sl.get("take_approved")), "narration_chars": sl.get("narration_chars") or 0,
            "generated_at": sl.get("generated_at") or "", "board_images": bool(os.path.isdir(bdir)),
            "shot_min": BS.SHOT_MIN, "shot_max": BS.SHOT_MAX, "total_min": BS.TOTAL_MIN, "total_max": BS.TOTAL_MAX}


def video_files_for_push(date, digest):
    """推送时要一起提交的分镜表 {路径: 文本}。没改动 → {}；改过但不合格 → DeskError（整次推送不做）。"""
    sl, errors, _, changes = video_merged(date, digest)
    if not sl or not changes:
        return {}
    if errors:
        raise DeskError("分镜稿不合格，没有推送：\n- " + "\n- ".join(errors) + "\n到「视频」视图改好（或丢弃分镜改动）再推。")
    return {video_path(date): json.dumps(sl, ensure_ascii=False, indent=2) + "\n"}


def regenerate_video(date, digest, llm=None):
    """用本机的 OpenAI 密钥按现在的内容重新生成整份分镜，存成本机草稿（full）；之前的逐镜改动作废。"""
    import build_shotlist as BS
    import desk_translate as DT
    date = check_date(date)
    if llm is None:
        key, model = DT.settings()
        if not key:
            raise DeskError("没找到 OpenAI 密钥：在仓库根目录的 .env 里写一行 OPENAI_API_KEY=…（这个文件不会被提交）。")
        os.environ["OPENAI_API_KEY"], os.environ["OPENAI_MODEL"] = key, model
        BS.MODEL = model
    try:
        sl = BS.generate(digest, llm=llm)
    except BS.ShotlistError as e:
        raise DeskError(f"分镜生成失败：{e}") from None
    sl["generated_at"] = datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds")
    save_video_draft(date, {"set": {}, "remove": [], "full": sl})
    shutil.rmtree(_board_dir(date), ignore_errors=True)       # 画面随分镜作废
    return sl


def render_board(date, digest, capturer=None):
    """给分镜板抓画面（截图 / 卡片）到 .desk/video/<date>/shots/，约一分钟。返回已有画面的镜头号列表。"""
    import capture_shots as C
    sl, errors, _, _ = video_merged(date, digest)
    if not sl:
        raise DeskError("这一期还没有分镜表")
    bdir = _board_dir(date)
    shutil.rmtree(bdir, ignore_errors=True)
    os.makedirs(bdir, exist_ok=True)
    ctx = C.build_ctx(sl)
    tpl = open(C.TEMPLATE, encoding="utf-8").read()
    if capturer is not None:
        C.capture_all(sl, bdir, capturer, log=lambda m: None)
    else:
        try:
            from playwright.sync_api import sync_playwright
        except ImportError:
            raise DeskError("本机没装 playwright，抓不了画面：pip install playwright && python -m playwright install chromium") from None
        with sync_playwright() as p:
            try:
                browser = p.chromium.launch()
            except Exception:
                browser = p.chromium.launch(channel="chrome")
            try:
                C.capture_all(sl, bdir, C.Capturer(browser, ctx, tpl), log=lambda m: None)
            finally:
                browser.close()
    return [s["id"] for s in sl["shots"] if os.path.isfile(os.path.join(bdir, s.get("image") or f"shot_{s['id']:02d}.png"))]


def board_image_path(date, name):
    if not BOARD_FILE.fullmatch(str(name or "")):
        raise DeskError("画面名不合法")
    p = os.path.join(_board_dir(date), name)
    if not os.path.isfile(p):
        raise DeskError("这张画面还没生成")
    return p


def serialize(digest, raw):
    """与 generate_brief / set_take 写出的格式一致，保留原文件末尾有没有换行。"""
    return json.dumps(digest, ensure_ascii=False, indent=2) + ("\n" if raw.endswith("\n") else "")


def annotate_preview(digest, base, draft):
    """给预览用的 digest 副本打上「这一块对应表单里的哪个字段」的标记（_desk）。

    套用草稿后删掉的专题 / 条目 / 关键词 / 观察清单行不在了，预览里的第 k 块就不再是线上版本的第 k 块；
    所以这里按「线上版本里没被删的那几个，按顺序对上」换算回线上版本的路径（表单里的字段路径用的就是它）。
    只打在这份副本上：build_site 见到 _desk 才输出 data-desk，真实的 digest 和正式网页里永远没有。
    某一层的数量对不上（线上结构变了之类）就不打那一层——宁可没标记，也不标错。
    """
    d = copy.deepcopy(digest)
    removed = set((draft or {}).get("remove") or {})

    def keep(items, prefix):
        return [i for i in range(len(items)) if f"{prefix}.{i}" not in removed]

    def mark(nodes, kept, prefix):
        if len(nodes) != len(kept):
            return
        for node, i in zip(nodes, kept):
            if isinstance(node, dict):
                node["_desk"] = f"{prefix}.{i}"

    d["_desk"] = ""
    b_themes = base.get("themes") if isinstance(base.get("themes"), list) else []
    themes = d.get("themes") if isinstance(d.get("themes"), list) else []
    kept_t = keep(b_themes, "themes")
    mark(themes, kept_t, "themes")
    if len(themes) == len(kept_t):
        for t, i in zip(themes, kept_t):
            b_items = (b_themes[i].get("items") if isinstance(b_themes[i], dict) else None) or []
            its = t.get("items") if isinstance(t, dict) and isinstance(t.get("items"), list) else []
            mark(its, keep(b_items, f"themes.{i}.items"), f"themes.{i}.items")
    b_kw = base.get("keywords") if isinstance(base.get("keywords"), list) else []
    kws = d.get("keywords") if isinstance(d.get("keywords"), list) else []
    mark(kws, keep(b_kw, "keywords"), "keywords")
    b_wl = base.get("watchlist") if isinstance(base.get("watchlist"), list) else []
    wl = d.get("watchlist") if isinstance(d.get("watchlist"), list) else []
    kept_w = keep(b_wl, "watchlist")
    if len(wl) == len(kept_w):
        d["_desk_watch"] = [f"watchlist.{i}" for i in kept_w]
    return d


def render_preview(digest, lang="zh"):
    """用正式网页的同一个渲染函数出预览；链接一律在新标签页打开。"""
    import build_site as BS
    lang = "en" if lang == "en" else "zh"
    slug = BS.digest_path_for(str(digest.get("date") or ""), digest.get("edition", ""))
    html = BS.render_page(digest, slug, lang, site_base=None, has_other=False)
    return html.replace("<head>", '<head>\n<base target="_blank">', 1)


def stale_english(base, draft):
    """中文改了、对应的英文没改的字段数——英文页会和中文页说的不一样。"""
    sets = (draft or {}).get("set") or {}
    removed = sorted((draft or {}).get("remove") or {})
    take = (draft or {}).get("take")
    cur = _take_state(base)
    n = 1 if take and take["zh"] != cur["zh"] and take["en"] and take["en"] == cur["en"] else 0
    for path in sets:
        if path.endswith("_en") or path.startswith("watchlist_en.") or _under(path, removed):
            continue
        en = "watchlist_en." + path.split(".")[1] if path.startswith("watchlist.") else path + "_en"
        if not _matches(en, SET_PATTERNS) or en in sets:
            continue
        try:
            if get_field(base, en):
                n += 1
        except DeskError:
            pass
    return n


# ────────────────────────────── 改稿记录 ──────────────────────────────

EDITS_ABOUT = ("编辑台每次推送时追加一轮：这一轮里每处「改之前 → 改之后」。"
               "第 1 轮的 before 是模型原稿（之后各轮是作者改自己的稿）。")


def append_edit_round(log_raw, date, entries, now=None):
    """在已有的改稿记录后面追加一轮，返回新的文件文本。"""
    try:
        log = json.loads(log_raw) if log_raw else {}
    except ValueError:
        log = {}
    if not isinstance(log, dict) or not isinstance(log.get("rounds"), list):
        log = {"date": date, "about": EDITS_ABOUT, "rounds": []}
    now = now or datetime.datetime.now(datetime.timezone.utc)
    log["rounds"].append({"round": len(log["rounds"]) + 1, "at": now.strftime("%Y-%m-%dT%H:%M:%SZ"), "edits": entries})
    return json.dumps(log, ensure_ascii=False, indent=2) + "\n"


# ────────────────────────────── 推送 ──────────────────────────────

def _commit(parent, files, message):
    """在 parent 上叠一个提交：files = {路径: 文本（str）或二进制（bytes，如 mp3）}。只用临时索引，不碰工作区、暂存区和当前分支。"""
    with tempfile.TemporaryDirectory() as td:
        env = dict(os.environ, GIT_INDEX_FILE=os.path.join(td, "index"))
        _git("read-tree", parent, env=env)
        for path, text in files.items():
            data = text if isinstance(text, bytes) else text.encode("utf-8")
            blob = _git("hash-object", "-w", "--stdin", stdin=data, timeout=180)[1].strip()
            _git("update-index", "--add", "--cacheinfo", f"100644,{blob},{path}", env=env)
        tree = _git("write-tree", env=env)[1].strip()
    return _git("commit-tree", tree, "-p", parent, "-m", message)[1].strip()


def repo_slug():
    """origin 的 owner/repo（https 与 ssh 两种地址都认）；认不出返回 ''。"""
    code, out, _ = _git("remote", "get-url", REMOTE, check=False)
    m = re.search(r"github\.com[:/]([\w.-]+/[\w.-]+?)(?:\.git)?/?$", out.strip()) if code == 0 else None
    return m.group(1) if m else ""


# review.yml 的「视频」选项（tests 会核对两边一致）。只在发布时才有意义：出片在发布之后另起工作流跑。
# True = 编辑台勾选框对应的选项（日播）；"pack" = 只在 GitHub 表单里能选的素材包。
VIDEO_LABELS = {"不出视频": False,
                "发布后出日播（旁白 mp3 进播客订阅源 + 合成视频传 YouTube）": True,
                "发布后出素材包（截图 + 配音 + 字幕，本机装进 CapCut / 剪映）": "pack"}


def review_inputs(date, publish, video=False):
    """「审核与发布」表单的填法：判断只保存（文字已经在推送的 JSON 里了），发布与否按参数；
    video=True 且发布时，再让工作流在发布后出新闻视频。"""
    take_label = next(k for k, v in ACTION_LABELS.items() if v == "save")
    publish_label = next(k for k, v in PUBLISH_LABELS.items() if v == ("publish" if publish else "keep"))
    inputs = {"take_action": take_label, "publish": publish_label, "date": date}
    if video and publish:                 # 不出视频时不传这个输入，走表单默认「不出视频」
        inputs["video"] = next(k for k, v in VIDEO_LABELS.items() if v is True)
    return inputs


def actions_url(workflow=WORKFLOW_FILE):
    slug = repo_slug()
    return f"https://github.com/{slug}/actions/workflows/{workflow}" if slug else ""


def gh_ready(runner=subprocess.run):
    """gh 装了且登录过吗（触发发布要用）。只看本机有没有存着令牌，不联网——断网时不会误报「没登录」。
    令牌本身不读：标准输出直接丢弃，只看退出码。"""
    try:
        return runner(["gh", "auth", "token"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                      timeout=20).returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False


def trigger_review(date, publish, runner=subprocess.run, video=False):
    """用 gh 触发 review.yml。返回 (ok, 给作者看的话)。"""
    cmd = ["gh", "workflow", "run", WORKFLOW_FILE, "--ref", BRANCH]
    slug = repo_slug()
    if slug:
        cmd += ["-R", slug]
    for k, v in review_inputs(date, publish, video).items():
        cmd += ["-f", f"{k}={v}"]          # -f = 原样字符串（-F 会把 @ 开头的值当文件读）
    try:
        r = runner(cmd, capture_output=True, timeout=60, cwd=repo())
    except FileNotFoundError:
        return False, "没装 gh 命令行工具，无法触发工作流"
    except subprocess.TimeoutExpired:
        return False, "触发工作流超时"
    if r.returncode != 0:
        err = (r.stderr or r.stdout or b"")
        err = err.decode("utf-8", "replace") if isinstance(err, bytes) else str(err)
        return False, f"触发工作流失败：{err.strip()[:300]}"
    return True, "已触发「审核与发布」工作流"


def x_state(digest, lang):
    """这一期这个语言的 X 发帖记录（publish_x.py 写在 digest 的 x_posted 里），整理成页面要的样子。
    {"posted": 发完了, "partial": 发了一部分, "count", "total", "at", "urls": 每条的链接}"""
    st = (digest.get("x_posted") or {}).get(lang) if isinstance(digest.get("x_posted"), dict) else None
    if not isinstance(st, dict) or not st.get("ids"):
        return {"posted": False, "partial": False, "count": 0, "total": 0, "at": "", "urls": []}
    raw_ids = st["ids"] if isinstance(st["ids"], list) else []
    ids = [str(i) for i in raw_ids if re.fullmatch(r"\d{1,25}", str(i))]
    if not ids:
        return {"posted": False, "partial": False, "count": 0, "total": 0, "at": "", "urls": []}
    done = bool(st.get("done"))
    total = st.get("total") if isinstance(st.get("total"), int) and st.get("total") >= len(ids) else len(ids)
    return {"posted": done, "partial": not done, "count": len(ids), "total": total,
            "at": str(st.get("updated_at") or ""), "urls": [f"https://x.com/i/web/status/{i}" for i in ids]}


def post_x_inputs(date, lang, mode):
    """「发 X thread」表单的填法（输入名与 post-x.yml 一致）。"""
    return {"mode": mode, "lang": lang, "date": date}


def trigger_post_x(date, lang, mode, runner=subprocess.run):
    """用 gh 触发 post-x.yml（演练或真发）。返回 (ok, 给作者看的话)。"""
    cmd = ["gh", "workflow", "run", POST_X_WORKFLOW, "--ref", BRANCH]
    slug = repo_slug()
    if slug:
        cmd += ["-R", slug]
    for k, v in post_x_inputs(date, lang, mode).items():
        cmd += ["-f", f"{k}={v}"]
    try:
        r = runner(cmd, capture_output=True, timeout=60, cwd=repo())
    except FileNotFoundError:
        return False, "没装 gh 命令行工具，无法触发工作流"
    except subprocess.TimeoutExpired:
        return False, "触发工作流超时"
    if r.returncode != 0:
        err = (r.stderr or r.stdout or b"")
        err = err.decode("utf-8", "replace") if isinstance(err, bytes) else str(err)
        return False, f"触发工作流失败：{err.strip()[:300]}"
    return True, "已触发「发 X thread」工作流"


def post_x(date, lang, mode, expect_blob=None, trigger=None):
    """触发「发 X thread」。工作流在 GitHub 上跑，用的是 origin/main 上的这一期——所以真发要先满足：
    这一期已发布、本机没有还没推送的改动（否则发出去的和你在页面上看到的不是一回事）、
    线上版本还是你预览过的那个、这个语言还没发完。演练不受这些限制（它不发，也不花钱）。
    返回 {"triggered", "message", "actions_url"}；真发的条件不满足 → DeskError（什么都没触发）。"""
    date = check_date(date)
    if mode not in X_MODES:
        raise DeskError("mode 只能是 dry-run 或 post")
    if lang not in X_LANGS:
        raise DeskError("lang 只能是 zh 或 en")
    fetch()
    base, blob, _ = read_base(date)
    if mode == "post":
        if expect_blob and blob != expect_blob:
            raise DeskError("这一期的线上版本在你打开之后变了，没有发。先点「同步」，看过最新的 thread 再发。")
        if status_of(base) != "published":
            raise DeskError("这一期还是草稿，没发布，不能发 X。先「发布这期」。")
        if count_changes(load_draft(date) or {}):
            raise DeskError("本机还有没推送的改动。发 X 用的是线上版本，先「推送改动」，等约 2 分钟页面更新后再发。")
        if lang == "en" and not str(base.get("headline_en") or "").strip():
            raise DeskError("这一期没有英文版，不能发英文 thread。")
        if x_state(base, lang)["posted"]:
            raise DeskError(f"这一期的{'中文' if lang == 'zh' else '英文'} thread 已经发过了，不再发。")
    ok, msg = (trigger or trigger_post_x)(date, lang, mode)
    url = actions_url(POST_X_WORKFLOW)
    if ok:
        tail = ("约 1 分钟后发完；点「同步」看每条的链接。第一次真发失败的话，多半是 X 账户没充值（日志里会写 402）。"
                if mode == "post" else "约 1 分钟后到 GitHub 上看这次运行的 Summary：列出将发的每一条和估算费用，不会发出。")
        return {"triggered": True, "actions_url": url, "message": msg + "。" + tail}
    return {"triggered": False, "actions_url": url,
            "message": f"{msg}。请到 GitHub 的「发 X thread」表单手动运行一次（模式选 {mode}，语言 {lang}，日期 {date}）。"}


def _landed(commit):
    """远端的 main 上有没有这个提交（推送超时后用来查证）。查不了（断网）按没有算。"""
    try:
        fetch()
        return _git("merge-base", "--is-ancestor", commit, ref(), check=False)[0] == 0
    except DeskError:
        return False


def push_issue(date, publish=False, trigger=None, now=None, expect_blob=None, video=False):
    """把本机草稿推到 main，再触发工作流重建（publish=True 时同时发布这一期；video=True 再在发布后出新闻视频）。

    expect_blob：作者在页面上看到、预览过的那个线上版本（/api/issue 给的 blob）。取到最新后发现这一期
    已经不是那个版本 → 拒绝：不能把作者没看过的内容连同他的改动一起发出去。
    返回 {"pushed", "commit", "changes", "triggered", "message", "notes", "actions_url"}。
    版本变了、线上版本与草稿冲突、推送两次都失败 → DeskError（此时什么都没发出去，草稿还在）。
    """
    date = check_date(date)
    draft = load_draft(date) or {}
    broken = markup_problems(draft)
    if broken:
        raise DeskError("有字段的高亮标签没配对，没有推送：\n- " + "\n- ".join(broken) + "\n改好后再推（页面上会标红）。")
    commit, entries, notes, last_err = None, [], [], ""
    for _ in range(2):                    # 被别的提交抢先了（非快进）→ 重取再来一次
        fetch()
        parent = tip()
        base, blob, raw = read_base(date)
        if expect_blob and blob != expect_blob:
            raise DeskError("这一期的线上版本在你打开之后变了，没有推送。先点「同步」，看过最新的预览再推。")
        bad = conflicts(base, draft)
        if bad:
            raise DeskError("线上版本在你修改之后变了，没有推送：\n- " + "\n- ".join(bad))
        digest, entries, notes = apply_draft(base, draft)
        if (entries or publish) and not isinstance(digest.get("my_take"), dict):
            # review.yml 的第一步（set_take）遇到没有 my_take 的期次会报错退出，后面的重建 / 发布都不会跑
            raise DeskError("这一期没有「我的判断」，「审核与发布」工作流会报错，所以没有推送。"
                            "请先写一段中文判断（不想对外显示就别勾「批准」）。")
        new_raw = serialize(digest, raw)
        vfiles = video_files_for_push(date, digest)     # 分镜稿的改动（不合格会在这里拒绝整次推送）
        if (not entries or new_raw == raw) and not vfiles:
            entries = []
            break                         # 没有要推的改动
        files = dict(vfiles)
        if entries and new_raw != raw:
            files[digest_path(date)] = new_raw
            files[edits_path(date)] = append_edit_round(_blob(edits_path(date))[1], date, entries, now)
        else:
            entries = []                  # 只有分镜稿改了
        msg = (f"编辑台：{digest_path(date)}（改 {len(entries)} 处）" if entries else f"编辑台：{date}") + ("，分镜稿" if vfiles else "")
        commit = _commit(parent, files, msg)
        try:
            code, out, err = _git("push", REMOTE, f"{commit}:refs/heads/{BRANCH}", check=False, timeout=120)
        except DeskError as e:            # 超时：也许其实已经推上去了，查证后再下结论
            if _landed(commit):
                break
            raise DeskError(f"{e}。草稿还在本机；不确定这次有没有推上去，稍后点「同步」看一眼再试。") from None
        if code == 0:
            break
        commit, last_err = None, (err or out).strip()[:300]
    else:
        raise DeskError(f"推送到 {BRANCH} 失败，草稿还在本机：{last_err}")

    clear_draft(date)                     # 改动已在线上（或本来就没有改动）
    if commit or not vfiles:
        clear_video_draft(date)           # 分镜改动已随提交上去（或本来没有）
    is_draft = status_of(digest) != "published"
    result = {"pushed": bool(commit), "commit": commit or "", "changes": len(entries), "notes": notes,
              "video_changed": bool(vfiles),
              "triggered": False, "actions_url": actions_url(),
              "page_url": f"{site_base()}/digests/digest_{date}.html"}
    already = not commit and count_changes(draft) > 0    # 草稿里的改动线上已经有了（比如上一次推送其实成功了）
    if not commit and not publish and not already:
        result["message"] = "没有要推送的改动。"
        return result
    # video 只在要出片时才作为关键字传入：老的 trigger 桩 / 调用方不认识这个参数也不受影响
    ok, msg = (trigger or trigger_review)(date, publish, **({"video": True} if (video and publish) else {}))
    result["triggered"] = ok
    head = (f"已把 {len(entries)} 处改动推到 {BRANCH}。" if commit
            else "这些改动线上已经有了，没有再推一次。" if already else "")
    if ok:
        tail = ("已触发发布：约 2 分钟后这一期进归档并发读者邮件。" if publish
                else "已触发重建：约 2 分钟后预览页更新（不会发邮件）。这一期还是草稿，首页和归档里看不到它，要看请开预览页。" if is_draft
                else "已触发重建：约 2 分钟后线上页面更新（不会发邮件）。")
    else:
        tail = (f"但{msg}。请到 GitHub 的「审核与发布」表单手动运行一次"
                + ("，「这一期是否发布」选「发布这期」。" if publish else "。"))
    result["message"] = head + tail
    return result
