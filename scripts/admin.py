#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
本地后台 —— 编辑台（首页 /：改稿、预览、发布）+ 订阅频道（/sources：管理 config/sources.json）+ 数据（/metrics：监控面板），只在本机跑。

编辑台的逻辑在 scripts/desk_issues.py（读 origin/main 上的那一期、本机存改动、推送并触发发布），
页面在 scripts/desk_page.py；本文件负责 HTTP、登录检查，以及下面这个订阅频道后台。

为什么这样设计：
- 本项目是纯静态站（Vercel 只读托管），没有服务器/登录/数据库。订阅频道就是
  config/sources.json 里的几路源，原本靠手改 JSON。这个后台给你一个表单去改它。
- 「只有 admin 能用」靠两层：【只监听 127.0.0.1（本机回环）】——外网、同一局域网的别人
  都访问不到；【管理员密码登录】——没登录的请求一律拒绝，别的网页也没法借你的浏览器
  偷偷调后台的接口（来源检查，见 scripts/desk_auth.py）。
- 零新增依赖：只用 Python 标准库。保存时先备份、再原子写回，只改订阅相关字段，
  其余键（project / podcast / delivery / 各种 _comment）原样保留。

用法：
    python scripts/admin.py --set-password # 第一次用：设管理员密码（终端里输入，不回显；只存哈希）
    python scripts/admin.py                # 起后台，浏览器开 http://127.0.0.1:8787，先登录
    python scripts/admin.py --port 9000    # 换端口
    python scripts/admin.py --open         # 起好后自动打开浏览器（首页是编辑台；订阅频道在 /sources）

改完点「保存」写回 config/sources.json；想让每天自动出刊（Option B）用上新配置，
再 git 提交并 push（后台也提供一个「保存并 git 提交」按钮，push 仍由你手动做）。
"""

import argparse
import glob
import json
import os
import re
import shutil
import subprocess
import sys
import threading
import webbrowser
from urllib.parse import parse_qs, urlsplit
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import desk_auth  # noqa: E402
import desk_issues  # noqa: E402
import desk_metrics  # noqa: E402
import platform_stats  # noqa: E402
import desk_theme  # noqa: E402
import desk_podcast  # noqa: E402
import desk_translate  # noqa: E402
from desk_page import DESK_HTML  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CONFIG_PATH = os.path.join(ROOT, "config", "sources.json")
BACKUP_DIR = os.path.join(ROOT, "config", ".backups")

# web_newsletters[] 里 method 的合法取值（与 fetch_newsletters.py 支持的取法一致）
VALID_METHODS = ["rss", "beehiiv_web", "html_index", "techmeme_river"]

# 每条订阅频道可选的细调字段（与 fetch_newsletters.py 一致）。后台保存时原样保留、按类型校验，
# 不认识的键丢掉——否则在后台点一次「保存」就会把 AINews 的 title_prefix / max_chars 静默抹掉。
OPTIONAL_STR_FIELDS = ("post_base", "title_prefix", "title_exclude_prefix", "link_pattern", "link_base", "note")
OPTIONAL_INT_FIELDS = ("max_chars", "max_items", "scan")
# 后台表单里没有输入框的字段：保存时从原配置按名称带过来。不带的话在后台点一次「保存」就把它们全抹掉——
# require_date 没了，Anthropic News 的分类页又会每天当新文进料；date_pattern 没了，DeepSeek 永远取不到日期。
PASSTHROUGH_FIELDS = ("require_date", "date_pattern", "keywords")

# 受保护分支：后台的「保存并 push」拒绝直接推到这些分支（防止误推 main）。
# 由 main() 从 --protected-branches 覆盖；元素统一小写比较。
PROTECTED_BRANCHES = {"main", "master"}

# 只保留最近这么多份自动备份（config/.backups/），避免无限增长。
MAX_BACKUPS = 30

# 全局写锁：server 是多线程的，用它把所有「写文件 / 跑 git」的操作串起来，
# 避免并发保存互相覆盖、或并发 git 撞 index.lock。
_WRITE_LOCK = threading.Lock()


# ────────────────────────────── 读 / 校验 / 写 ──────────────────────────────

def load_config():
    with open(CONFIG_PATH, "r", encoding="utf-8") as f:
        return json.load(f)


def _clean_str(v):
    return v.strip() if isinstance(v, str) else ""


def _validate_and_normalize(payload, full):
    """把前端提交的「订阅相关」字段合并进整份 config，做校验。

    只触碰订阅频道相关的键，其余（project/podcast/delivery/_comment…）保持不动。
    校验不通过时抛 ValueError（错误信息回给前端）。
    """
    cfg = json.loads(json.dumps(full))  # 深拷贝，校验通过后才替换

    # 1) 全局：deliveryTime / lookbackHours
    delivery_time = _clean_str(payload.get("deliveryTime"))
    if delivery_time:
        cfg["deliveryTime"] = delivery_time
    try:
        lookback = int(payload.get("lookbackHours"))
    except (TypeError, ValueError):
        raise ValueError("lookbackHours 必须是整数（小时）")
    if not (1 <= lookback <= 24 * 30):
        raise ValueError("lookbackHours 需在 1~720 小时之间")
    cfg["lookbackHours"] = lookback

    # 2) 源组总开关
    groups = payload.get("groupEnabled") or {}
    cfg.setdefault("sources", {})
    for key in ("follow_builders", "web_newsletters", "gmail_newsletters", "youtube_channels"):
        if key in cfg["sources"] and isinstance(cfg["sources"][key], dict):
            cfg["sources"][key]["enabled"] = bool(groups.get(key, cfg["sources"][key].get("enabled", True)))

    # 3) RSS/网页订阅频道（核心）：顶层 web_newsletters[]
    new_channels = []
    seen_names = set()
    prev_channels = {c.get("name"): c for c in cfg.get("web_newsletters") or [] if isinstance(c, dict)}
    for i, item in enumerate(payload.get("web_newsletters") or []):
        name = _clean_str(item.get("name"))
        method = _clean_str(item.get("method"))
        url = _clean_str(item.get("url"))
        if not name:
            raise ValueError(f"第 {i + 1} 个订阅频道缺少名称")
        if name in seen_names:
            raise ValueError(f"订阅频道名称重复：{name}")
        seen_names.add(name)
        if method not in VALID_METHODS:
            raise ValueError(f"「{name}」的抓取方式必须是 {VALID_METHODS} 之一")
        if not (url.startswith("http://") or url.startswith("https://")):
            raise ValueError(f"「{name}」的 url 需以 http(s):// 开头")
        chan = {
            "name": name,
            "enabled": bool(item.get("enabled", True)),
            "method": method,
            "url": url,
        }
        for key in OPTIONAL_STR_FIELDS:
            val = _clean_str(item.get(key))
            if val:
                chan[key] = val
        for key in OPTIONAL_INT_FIELDS:
            raw = item.get(key)
            if raw in (None, ""):
                continue
            try:
                val = int(raw)
            except (TypeError, ValueError):
                raise ValueError(f"「{name}」的 {key} 必须是正整数")
            if val <= 0:
                raise ValueError(f"「{name}」的 {key} 必须是正整数")
            chan[key] = val
        for key in PASSTHROUGH_FIELDS:
            val = item[key] if key in item else prev_channels.get(name, {}).get(key)
            if val not in (None, "", False):
                chan[key] = val
        if method == "html_index":
            pat = chan.get("link_pattern")
            if not pat:
                raise ValueError(f"「{name}」是 html_index，必须填 link_pattern（带一个分组的正则）")
            try:
                if re.compile(pat).groups < 1:
                    raise ValueError
            except (re.error, ValueError):
                raise ValueError(f"「{name}」的 link_pattern 不是合法正则，或没有分组")
        for key in ("link_base", "post_base"):
            if chan.get(key) and not chan[key].startswith(("http://", "https://")):
                raise ValueError(f"「{name}」的 {key} 需以 http(s):// 开头")
        new_channels.append(chan)
    cfg["web_newsletters"] = new_channels

    # 4) Gmail 订阅源：sources.gmail_newsletters.senders[]
    new_senders = []
    for i, item in enumerate(payload.get("gmail_senders") or []):
        name = _clean_str(item.get("name"))
        match = _clean_str(item.get("match"))
        if not name and not match:
            continue  # 整行空，跳过
        if not name:
            raise ValueError(f"第 {i + 1} 个 Gmail 源缺少名称")
        if not match:
            raise ValueError(f"「{name}」缺少匹配规则（如 from:hello@every.to）")
        sender = {"name": name, "match": match}
        note = _clean_str(item.get("note"))
        if note:
            sender["note"] = note
        new_senders.append(sender)
    cfg.setdefault("sources", {}).setdefault("gmail_newsletters", {})["senders"] = new_senders

    # 5) 专题分类：themes_taxonomy.candidates[]
    new_themes = []
    for i, item in enumerate(payload.get("themes") or []):
        title = _clean_str(item.get("title"))
        if not title:
            continue  # 空行跳过
        theme = {
            "emoji": _clean_str(item.get("emoji")) or "🔹",
            "title": title,
            "hint": _clean_str(item.get("hint")),
        }
        new_themes.append(theme)
    # 与 channels/senders 一致：无条件覆盖（删光专题也能生效），保留 themes_taxonomy 下的 _comment
    cfg.setdefault("themes_taxonomy", {})["candidates"] = new_themes

    # 6) YouTube 频道（深度抓取清单）：顶层 youtube_channels[]
    new_yt = []
    seen_yt = set()
    for i, item in enumerate(payload.get("youtube_channels") or []):
        name = _clean_str(item.get("name"))
        handle = _clean_str(item.get("handle"))
        url = _clean_str(item.get("url"))
        channel_id = _clean_str(item.get("channel_id"))
        if not (name or handle or url or channel_id):
            continue  # 整行空，跳过
        if handle and not handle.startswith("@"):
            handle = "@" + handle  # 规范化：补上 @
        if not (handle or url or channel_id):
            raise ValueError(f"第 {i + 1} 个 YouTube 频道缺少标识（handle / url / channel_id 至少填一个）")
        if channel_id and not channel_id.startswith("UC"):
            raise ValueError(f"「{name or handle or channel_id}」的 channel_id 应以 UC 开头（是不是把 @handle 或链接填进来了？）")
        if url:
            if not (url.startswith("http://") or url.startswith("https://")):
                raise ValueError(f"「{name or handle}」的 url 需以 http(s):// 开头")
        elif handle:
            url = "https://www.youtube.com/" + handle              # 只有 handle → 补 @handle 地址
        elif channel_id:
            url = "https://www.youtube.com/channel/" + channel_id  # 只有 channel_id → 补 /channel/UC… 地址
        if not name:
            name = handle.lstrip("@") or channel_id or url  # 名称留空的兜底
        key = channel_id or (handle or url).lower()
        if key in seen_yt:
            raise ValueError(f"YouTube 频道重复：{name}")
        seen_yt.add(key)
        note = _clean_str(item.get("note"))
        entry = {"name": name}
        if handle:
            entry["handle"] = handle
        if url:
            entry["url"] = url
        if channel_id:
            entry["channel_id"] = channel_id
        entry["enabled"] = bool(item.get("enabled", True))
        if note:
            entry["note"] = note
        new_yt.append(entry)
    cfg["youtube_channels"] = new_yt

    return cfg


def save_config(cfg):
    """先备份、再原子写回；只保留最近 MAX_BACKUPS 份备份。"""
    os.makedirs(BACKUP_DIR, exist_ok=True)
    if os.path.exists(CONFIG_PATH):
        stamp = datetime.now().strftime("%Y%m%d-%H%M%S-%f")  # 含微秒，避免同秒多次保存互相覆盖
        shutil.copy2(CONFIG_PATH, os.path.join(BACKUP_DIR, f"sources.{stamp}.json"))
        # 修剪旧备份（按文件名时间戳排序，删掉最旧的）
        backups = sorted(glob.glob(os.path.join(BACKUP_DIR, "sources.*.json")))
        for old in backups[:-MAX_BACKUPS]:
            try:
                os.remove(old)
            except OSError:
                pass
    tmp = CONFIG_PATH + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(cfg, f, ensure_ascii=False, indent=2)
        f.write("\n")
    os.replace(tmp, CONFIG_PATH)


def _run_git(*args, timeout=30):
    """跑一条 git 子命令，返回 CompletedProcess（不抛非零码）。"""
    return subprocess.run(["git", "-C", ROOT, *args],
                          capture_output=True, text=True, timeout=timeout)


def _current_branch():
    r = _run_git("rev-parse", "--abbrev-ref", "HEAD")
    return r.stdout.strip() if r.returncode == 0 else ""


def git_sync(push=False):
    """git add + commit config/sources.json；push=True 时再推到当前分支的 origin。

    返回 (ok, 输出文本)。commit 与 push 都做到「幂等且安全」：没改动就不提交，
    远端已最新则 push 显示 up-to-date；任何一步失败都把 git 原文回给前端。
    """
    try:
        # push 前先卡受保护分支：在 add/commit 之前拦下，连本地提交都不落到 main。
        branch = ""
        if push:
            branch = _current_branch()
            if not branch or branch == "HEAD":
                return False, "当前处于游离 HEAD，无法确定要推送的分支；请先切到功能分支再 push。"
            if branch.lower() in PROTECTED_BRANCHES:
                return False, (f"已保存到文件，但拒绝直接 push 到受保护分支「{branch}」。"
                               f"请先切到功能分支再推：git checkout -b my-config-change（或走 PR）。")

        add = _run_git("add", "config/sources.json")
        if add.returncode != 0:
            return False, (add.stderr or "git add 失败")

        # diff --cached --quiet：0=无暂存改动，1=有改动，其它=出错
        staged = _run_git("diff", "--cached", "--quiet")
        committed = False
        if staged.returncode == 1:
            msg = f"后台：更新订阅频道配置 {datetime.now():%Y-%m-%d %H:%M}"
            c = _run_git("commit", "-m", msg)
            if c.returncode != 0:
                return False, (c.stdout or "") + (c.stderr or "") or "git commit 失败"
            committed = True
        elif staged.returncode not in (0, 1):
            return False, (staged.stderr or "git diff 检查失败")

        if not push:
            return True, ("已本地提交，如需让每日自动出刊生效请 push（或用「保存并 push」）。"
                          if committed else "没有改动可提交（sources.json 未变化）。")

        # ── push ──（分支已在开头校验过；单次尝试，失败把 git 原文回给前端，可再点一次）
        try:
            p = _run_git("push", "origin", branch, timeout=60)
        except subprocess.TimeoutExpired:
            return False, f"push 超时（>60s，网络问题？）。已{'提交' if committed else '暂存'}，可稍后再点 push。"
        if p.returncode != 0:
            return False, (p.stdout or "") + (p.stderr or "") or "git push 失败"
        detail = (p.stderr or p.stdout or "").strip()  # git push 进度写在 stderr
        head = f"已提交并推送到 origin/{branch}。" if committed else f"无新提交，已同步 origin/{branch}。"
        return True, head + ("\n" + detail if detail else "")
    except subprocess.TimeoutExpired:
        return False, "git 命令超时。"
    except FileNotFoundError:
        return False, "找不到 git 命令。"


# ────────────────────────────── HTTP 处理 ──────────────────────────────

LOGIN_NEXT = ("/metrics", "/sources")       # 没登录被赶去 /login 时，登录完可以回的页面（白名单，防开放跳转）


class Handler(BaseHTTPRequestHandler):
    """每个请求先过三关：Host 是本机 → （写操作）来源是后台自己 → 已登录。"""

    def log_message(self, *args):  # 静音默认访问日志
        pass

    def _send(self, code, body, content_type="application/json; charset=utf-8", headers=()):
        data = body.encode("utf-8") if isinstance(body, str) else body
        self.send_response(code)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(data)))
        # 后台页面不缓存、不许被别的网页嵌进 iframe、不外泄来源地址
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        for k, v in headers:
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(data)

    def _send_file(self, path, content_type, download=False):
        """发本机文件，支持 Range（bytes=a-b / a- / -n）：Safari / iPhone 的 <video> 只认 206 分段响应，整文件 200 播不了。"""
        size = os.path.getsize(path)
        headers = [("Accept-Ranges", "bytes"),
                   ("Content-Disposition", f'{"attachment" if download else "inline"}; filename="{os.path.basename(path)}"')]
        m = re.fullmatch(r"bytes=(\d*)-(\d*)", (self.headers.get("Range") or "").strip())
        if not m or not (m.group(1) or m.group(2)):
            with open(path, "rb") as f:
                return self._send(200, f.read(), content_type, headers=headers)
        if m.group(1):
            start = int(m.group(1))
            end = min(int(m.group(2)), size - 1) if m.group(2) else size - 1
        else:                                       # bytes=-n：最后 n 个字节
            start, end = max(size - int(m.group(2)), 0), size - 1
        if start >= size or start > end:
            return self._send(416, b"", content_type, headers=[("Content-Range", f"bytes */{size}")])
        with open(path, "rb") as f:
            f.seek(start)
            data = f.read(end - start + 1)
        self._send(206, data, content_type, headers=headers + [("Content-Range", f"bytes {start}-{end}/{size}")])

    def _send_json(self, code, obj, headers=()):
        self._send(code, json.dumps(obj, ensure_ascii=False), headers=headers)

    def _redirect(self, location):
        self._send(303, "", "text/plain; charset=utf-8", headers=[("Location", location)])

    def _token(self):
        return desk_auth.cookie_token(self.headers.get("Cookie"))

    def _logged_in(self):
        return self.server.sessions.valid(self._token())

    def _via_https(self):
        """这个请求是不是经 HTTPS 代理（tailscale serve）转进来的：Host 是登记过的代理地址。"""
        return (self.headers.get("Host") or "").strip().lower() in self.server.https_hosts

    def _host_guard(self):
        if desk_auth.host_ok(self.headers.get("Host"), self.server.allowed_hosts):
            return True
        self._send_json(403, {"ok": False, "error": "只接受发往本机地址的请求"})
        return False

    def do_GET(self):
        if not self._host_guard():
            return
        path = self.path.split("?", 1)[0]
        if path == "/login":
            if self._logged_in():
                nxt = (parse_qs(urlsplit(self.path).query).get("next") or [""])[0]
                self._redirect(nxt if nxt in LOGIN_NEXT else "/")
            else:
                self._send(200, desk_auth.LOGIN_HTML, "text/html; charset=utf-8")
            return
        if not self._logged_in():
            if path.startswith("/api/"):
                self._send_json(401, {"ok": False, "error": "未登录"})
            else:                                       # 登录完回这一页（只认白名单；# 后面的部分浏览器会自己带着）
                self._redirect("/login" + (f"?next={path}" if path in LOGIN_NEXT else ""))
            return

        query = parse_qs(urlsplit(self.path).query)
        try:
            if path in ("/", "/index.html"):
                self._send(200, DESK_HTML, "text/html; charset=utf-8")
            elif path == "/sources":
                self._send(200, PAGE_HTML, "text/html; charset=utf-8")
            elif path == "/metrics":                      # 数据页：读 metrics 分支（collect_metrics.py 每天写）
                self._send(200, desk_metrics.METRICS_HTML, "text/html; charset=utf-8")
            elif path == "/api/metrics":
                self._send_json(200, desk_metrics.load())
            elif path == "/api/config":
                self._send_json(200, {"ok": True, "config": load_config()})
            elif path == "/api/issues":
                self._send_json(200, self._issues(sync=query.get("sync") == ["1"]))
            elif path == "/api/issue":
                self._send_json(200, self._issue((query.get("date") or [""])[0]))
            elif path == "/api/xhs/card":
                date, key, name = ((query.get(k) or [""])[0] for k in ("date", "key", "name"))
                with open(desk_issues.xhs_card_path(date, key, name), "rb") as f:
                    self._send(200, f.read(), "image/png")
            elif path == "/api/xhs/zip":
                date, key = ((query.get(k) or [""])[0] for k in ("date", "key"))
                self._send(200, desk_issues.xhs_zip(date, key), "application/zip",
                           headers=[("Content-Disposition", f'attachment; filename="xhs_{date}.zip"')])
            elif path == "/api/video":
                date = desk_issues.check_date((query.get("date") or [""])[0])
                digest = self._current_digest(date)
                self._send_json(200, dict(desk_issues.video_state(date), ok=True, board=desk_issues.video_board(date, digest),
                                          vertical=desk_issues.vertical_state(date, digest)))
            elif path == "/api/video/vertical":          # 竖屏进度轮询（出竖屏时页面每几秒取一次）
                date = desk_issues.check_date((query.get("date") or [""])[0])
                self._send_json(200, dict(desk_issues.vertical_state(date, self._current_digest(date)), ok=True))
            elif path == "/api/video/vertical/file":
                date, name = ((query.get(k) or [""])[0] for k in ("date", "name"))
                p = desk_issues.vertical_file_path(date, name)
                self._send_file(p, "video/mp4", bool(query.get("dl")))
            elif path == "/api/podcast":
                self._send_json(200, desk_podcast.state((query.get("date") or [""])[0]))
            elif path == "/api/podcast/audio":
                p = desk_podcast.episode_path((query.get("date") or [""])[0])
                if not os.path.isfile(p):
                    raise desk_issues.DeskError("还没有上传录音")
                self._send_file(p, "audio/mpeg")
            elif path == "/api/video/shot":
                date, name = ((query.get(k) or [""])[0] for k in ("date", "name"))
                with open(desk_issues.board_image_path(date, name), "rb") as f:
                    self._send(200, f.read(), "image/png")
            elif path == "/api/video/file":
                date, kind = ((query.get(k) or [""])[0] for k in ("date", "kind"))
                kind = kind or "mp4"
                p = desk_issues.video_file_path(date, kind)
                self._send_file(p, "video/mp4" if kind == "mp4" else "text/plain; charset=utf-8", bool(query.get("dl")))
            else:
                self._send_json(404, {"ok": False, "error": "not found"})
        except desk_issues.DeskError as e:
            self._send_json(400, {"ok": False, "error": str(e)})
        except Exception as e:  # noqa: BLE001
            self._send_json(500, {"ok": False, "error": str(e)})

    # ── 编辑台 ──
    def _issues(self, sync=False):
        """期次列表。sync=True 先 git fetch；取不到网也照常列出本机已有的版本，并说明原因。"""
        warning = ""
        if sync:
            try:
                desk_issues.fetch()
            except desk_issues.DeskError as e:
                warning = f"没能同步到最新（{e}），下面是上次同步时的版本。"
        return {"ok": True, "issues": desk_issues.list_issues(), "warning": warning,
                "gh": desk_issues.gh_ready(), "actions_url": desk_issues.actions_url(),
                "translate": desk_translate.ready()}

    def _issue(self, date):
        base, blob, _ = desk_issues.read_base(date)
        draft = desk_issues.load_draft(date)
        digest = desk_issues.apply_draft(base, {} if desk_issues.conflicts(base, draft) else draft)[0]
        return {"ok": True, "date": date, "status": desk_issues.status_of(base), "base": base, "blob": blob,
                "links": desk_issues.links(date, base),
                "x_state": {l: desk_issues.x_state(base, l) for l in desk_issues.X_LANGS},
                "video": dict(desk_issues.video_state(date), board=desk_issues.video_board(date, digest),
                              vertical=desk_issues.vertical_state(date, digest)),
                "draft": desk_issues.draft_for_client(draft),
                "conflicts": desk_issues.conflicts(base, draft)}

    def _save_draft(self, payload):
        """存本机草稿并回预览（一次请求做完，前端每次改动只发这一个）。"""
        date = desk_issues.check_date(payload.get("date"))
        errors = []          # 填得不合格的地方：那一处不存，其余照存，并告诉作者
        error_paths = {}     # 同上，按字段路径记一句话，页面用来在那个字段下面标红
        with _WRITE_LOCK:
            base, blob, _ = desk_issues.read_base(date)
            draft = desk_issues.make_draft(base, blob, payload, desk_issues.load_draft(date),
                                           accept_base=payload.get("accept_base") is True, errors=errors,
                                           error_paths=error_paths)
            bad = desk_issues.conflicts(base, draft)
            try:
                digest, _, notes = desk_issues.apply_draft(base, {} if bad else draft)
            except desk_issues.DeskError as e:      # 套用时才查得出的只有「我的判断」（过长 / 没有中文）
                errors.append(f"{e}（判断这一处没有保存）")
                draft["take"] = None
                digest, _, notes = desk_issues.apply_draft(base, {} if bad else draft)
            desk_issues.save_draft(date, draft)
        # 预览用打了「对应表单哪个字段」标记的副本渲染（点预览跳到输入框、聚焦输入框预览跟着滚）；X / 小红书用真实内容
        preview = desk_issues.annotate_preview(digest, base, {} if bad else draft)
        return {"ok": True, "changes": desk_issues.count_changes(draft), "notes": notes, "conflicts": bad,
                "errors": errors, "error_paths": error_paths, "blob": blob,
                "x": desk_issues.x_thread(digest, payload.get("lang")),
                "xhs": desk_issues.xhs_pack(digest),
                "stale_en": desk_issues.stale_english(base, draft), "draft": desk_issues.draft_for_client(draft),
                "html": desk_issues.render_preview(preview, payload.get("lang"))}

    def _current_digest(self, date):
        """线上版本套上本机草稿后的样子（线上版本在你改之后变了的话，用线上版本，和预览一致）。"""
        base, blob, _ = desk_issues.read_base(date)
        draft = desk_issues.load_draft(date)
        digest, _, _ = desk_issues.apply_draft(base, {} if desk_issues.conflicts(base, draft) else draft)
        return digest

    def _xhs_render(self, payload):
        date = desk_issues.check_date(payload.get("date"))
        result = desk_issues.render_xhs(date, self._current_digest(date))
        print(f"   🖼  {datetime.now():%H:%M:%S} {date}：小红书卡片 {len(result['cards'])} 张"
              + ("（复用上次的）" if result.get("cached") else ""))
        return dict(result, ok=True)

    def _xhs_reveal(self, payload):
        """在访达里打开图片所在的文件夹（只有 macOS 有；方便直接 AirDrop 到手机）。"""
        d = desk_issues.xhs_folder(desk_issues.check_date(payload.get("date")), payload.get("key"))
        if sys.platform != "darwin":
            raise desk_issues.DeskError(f"这个系统没法替你打开文件夹，图片在：{d}")
        subprocess.run(["open", d], check=False)
        return {"ok": True, "path": d}

    def _distribute(self, payload):
        """做 / 更新这期的分发包（output/distribute/<date>/），macOS 上顺手在访达里打开。用线上版本（已发布的那份）。"""
        import build_distribute
        date = desk_issues.check_date(payload.get("date"))
        res = build_distribute.build_online(date)
        print(f"   📤 {datetime.now():%H:%M:%S} {date}：分发包 {len(res['changed'])} 个文件有更新")
        opened = sys.platform == "darwin"
        if opened:
            subprocess.run(["open", res["path"]], check=False)
        return {"ok": True, "path": res["path"], "missing": res["missing"],
                "message": build_distribute.summary(res) + ("" if opened else "\n（这个系统没法替你打开文件夹）")}

    def _translate(self, payload):
        """把「中文改了、英文没改」的地方译成英文，回给页面填进英文栏。不保存、不推送。"""
        date = desk_issues.check_date(payload.get("date"))
        base, blob, _ = desk_issues.read_base(date)
        draft = desk_issues.make_draft(base, blob, payload, desk_issues.load_draft(date), errors=[])
        result = desk_translate.translate(base, draft)
        print(f"   🌐 {datetime.now():%H:%M:%S} {date}：译了 {result['count']} 处")
        return dict(result, ok=True)

    def _push_issue(self, payload):
        date = desk_issues.check_date(payload.get("date"))
        if payload.get("confirm") != date:      # 前端弹过确认框才会带上；防止误触和脚本误调
            raise desk_issues.DeskError("推送需要确认（confirm 应等于日期）")
        expect = payload.get("base_blob")       # 页面上预览过的那个线上版本；变了就不推
        if not (isinstance(expect, str) and len(expect) == 40):
            raise desk_issues.DeskError("推送需要带上你预览过的版本（base_blob）")
        publish = payload.get("publish") is True
        video = payload.get("video") is True
        with _WRITE_LOCK:
            result = desk_issues.push_issue(date, publish=publish, expect_blob=expect, video=video)
        print(f"   📤 {datetime.now():%H:%M:%S} {date}：{result['message']}")
        return dict(result, ok=True)

    def _post_x(self, payload):
        """触发「发 X thread」工作流：演练随便点；真发要确认（confirm 等于日期）并带上预览过的线上版本。"""
        date = desk_issues.check_date(payload.get("date"))
        mode = payload.get("mode")
        if mode not in desk_issues.X_MODES:
            raise desk_issues.DeskError("mode 只能是 dry-run 或 post")
        expect = None
        if mode == "post":
            if payload.get("confirm") != date:      # 前端弹过确认框才会带上；防止误触和脚本误调
                raise desk_issues.DeskError("真发需要确认（confirm 应等于日期）")
            expect = payload.get("base_blob")       # 页面上看过的那个线上版本；变了就不发
            if not (isinstance(expect, str) and len(expect) == 40):
                raise desk_issues.DeskError("真发需要带上你看过的版本（base_blob）")
        with _WRITE_LOCK:
            result = desk_issues.post_x(date, payload.get("lang"), mode, expect_blob=expect)
        print(f"   🐦 {datetime.now():%H:%M:%S} {date}：{mode} {payload.get('lang')}：{result['message']}")
        return dict(result, ok=True)

    def _read_json_body(self):
        try:
            length = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            raise ValueError("Content-Length 不合法") from None
        if length < 0 or length > desk_auth.MAX_BODY_BYTES:
            raise ValueError("请求体过大")
        raw = self.rfile.read(length) if length else b"{}"
        try:
            payload = json.loads(raw.decode("utf-8") or "{}")
        except ValueError:
            raise ValueError("请求体不是合法 JSON") from None
        if not isinstance(payload, dict):
            raise ValueError("请求体应为 JSON 对象")
        return payload

    def _login(self):
        payload = self._read_json_body()
        ok, wait = self.server.gate.attempt(str(payload.get("password") or ""), self.server.auth_rec)
        if ok:
            token = self.server.sessions.create()
            print(f"   🔓 {datetime.now():%H:%M:%S} 管理员登录")
            self._send_json(200, {"ok": True},
                            headers=[("Set-Cookie", desk_auth.session_cookie(
                                token, self.server.sessions.ttl, secure=self._via_https()))])
        elif wait:
            print(f"   🔒 {datetime.now():%H:%M:%S} 密码连续输错，锁定中（还剩 {wait} 秒）")
            self._send_json(429, {"ok": False, "error": f"密码输错次数过多，请 {wait} 秒后再试"})
        else:
            print(f"   ⚠️  {datetime.now():%H:%M:%S} 登录失败：密码不对")
            self._send_json(401, {"ok": False, "error": "密码不对"})

    def do_POST(self):
        if not self._host_guard():
            return
        # 别的网页借你的浏览器发来的请求：Origin 不是后台自己，或发不出 application/json（会先被浏览器拦下）
        if not desk_auth.origin_ok(self.headers.get("Origin"), self.server.allowed_hosts,
                                       self.server.https_hosts):
            self._send_json(403, {"ok": False, "error": "拒绝跨站请求"})
            return
        path = self.path.split("?", 1)[0]
        if path == "/api/podcast/upload":
            # 录音是二进制，走 application/octet-stream；再要求一个自定义头：别的网页不经预检就发不出它
            ct = (self.headers.get("Content-Type") or "").split(";")[0].strip().lower()
            if ct != "application/octet-stream" or self.headers.get("X-Desk-Upload") != "1":
                self._send_json(415, {"ok": False, "error": "上传要用 application/octet-stream 并带 X-Desk-Upload: 1"})
                return
        elif not desk_auth.is_json_content_type(self.headers.get("Content-Type")):
            self._send_json(415, {"ok": False, "error": "Content-Type 必须是 application/json"})
            return
        try:
            if path == "/api/login":
                self._login()
                return
            if not self._logged_in():
                self._send_json(401, {"ok": False, "error": "未登录"})
                return

            if path == "/api/logout":
                self.server.sessions.drop(self._token())
                self._send_json(200, {"ok": True}, headers=[("Set-Cookie", desk_auth.clear_cookie(secure=self._via_https()))])
            elif path == "/api/save":
                payload = self._read_json_body()
                with _WRITE_LOCK:  # 串行化写文件，避免并发保存互相覆盖
                    full = load_config()
                    cfg = _validate_and_normalize(payload, full)
                    save_config(cfg)
                self._send_json(200, {"ok": True, "message": "已保存到 config/sources.json（旧版已备份到 config/.backups/）", "config": cfg})
            elif path == "/api/issue/draft":
                self._send_json(200, self._save_draft(self._read_json_body()))
            elif path == "/api/xhs/render":
                self._send_json(200, self._xhs_render(self._read_json_body()))
            elif path == "/api/xhs/reveal":
                self._send_json(200, self._xhs_reveal(self._read_json_body()))
            elif path == "/api/issue/translate":
                self._send_json(200, self._translate(self._read_json_body()))
            elif path == "/api/issue/discard":
                desk_issues.clear_draft(desk_issues.check_date(self._read_json_body().get("date")))
                self._send_json(200, {"ok": True})
            elif path == "/api/issue/push":
                self._send_json(200, self._push_issue(self._read_json_body()))
            elif path == "/api/video/download":
                payload = self._read_json_body()
                date = desk_issues.check_date(payload.get("date"))
                p = desk_issues.download_video(date)      # 不占写锁：只写 output/video/，不碰 git；下载可能要一两分钟
                print(f"   🎬 {datetime.now():%H:%M:%S} {date}：成片已下载 {p}")
                self._send_json(200, dict(desk_issues.video_state(date), ok=True, message="已下载到本机"))
            elif path == "/api/video/pack":
                payload = self._read_json_body()
                date = desk_issues.check_date(payload.get("date"))
                p = desk_issues.download_pack(date)       # 不占写锁：只写 output/video/，不碰 git
                print(f"   📦 {datetime.now():%H:%M:%S} {date}：素材包已下载 {os.path.dirname(p)}")
                self._send_json(200, dict(desk_issues.video_state(date), ok=True, message="素材包已下载到本机"))
            elif path == "/api/video/vertical":
                payload = self._read_json_body()
                date = desk_issues.check_date(payload.get("date"))
                desk_issues.start_vertical(date)          # 后台线程跑（第一次 7～14 分钟），马上返回；页面轮询 GET 看进度
                print(f"   📱 {datetime.now():%H:%M:%S} {date}：开始出竖屏")
                self._send_json(200, dict(desk_issues.vertical_state(date, self._current_digest(date)), ok=True))
            elif path == "/api/video/install":
                payload = self._read_json_body()
                date = desk_issues.check_date(payload.get("date"))
                res = desk_issues.install_draft(date, payload.get("app"))
                print(f"   🎞  {datetime.now():%H:%M:%S} {date}：草稿已装进 {res['installed']}")
                self._send_json(200, dict(desk_issues.video_state(date), ok=True, install=res,
                                          message=f"已装进 {'CapCut' if payload.get('app') == 'capcut' else '剪映'}：草稿「{res['installed_name']}」"
                                                  + "".join("\n⚠ " + w for w in res["warnings"])))
            elif path == "/api/video/make":
                payload = self._read_json_body()
                date = desk_issues.check_date(payload.get("date"))
                if payload.get("confirm") != date:
                    raise desk_issues.DeskError("补做视频需要确认（confirm 应等于日期）")
                ok, msg = desk_issues.trigger_video(date)
                self._send_json(200, {"ok": ok, "message": msg, "error": "" if ok else msg,
                                      "actions_url": desk_issues.actions_url(desk_issues.VIDEO_WORKFLOW)})
            elif path == "/api/video/draft":
                payload = self._read_json_body()
                date = desk_issues.check_date(payload.get("date"))
                with _WRITE_LOCK:
                    desk_issues.update_video_draft(date, payload.get("set") if isinstance(payload.get("set"), dict) else {},
                                                   payload.get("remove") if isinstance(payload.get("remove"), list) else None)
                self._send_json(200, {"ok": True, "board": desk_issues.video_board(date, self._current_digest(date))})
            elif path == "/api/video/discard":
                payload = self._read_json_body()
                date = desk_issues.check_date(payload.get("date"))
                with _WRITE_LOCK:
                    desk_issues.clear_video_draft(date)
                self._send_json(200, {"ok": True, "board": desk_issues.video_board(date, self._current_digest(date))})
            elif path == "/api/video/regenerate":
                payload = self._read_json_body()
                date = desk_issues.check_date(payload.get("date"))
                digest = self._current_digest(date)
                with _WRITE_LOCK:
                    desk_issues.regenerate_video(date, digest)
                print(f"   🎬 {datetime.now():%H:%M:%S} {date}：分镜重新生成")
                self._send_json(200, {"ok": True, "board": desk_issues.video_board(date, digest)})
            elif path == "/api/video/board":
                payload = self._read_json_body()
                date = desk_issues.check_date(payload.get("date"))
                digest = self._current_digest(date)
                ids = desk_issues.render_board(date, digest)
                print(f"   🖼  {datetime.now():%H:%M:%S} {date}：分镜画面 {len(ids)} 张")
                self._send_json(200, {"ok": True, "board": desk_issues.video_board(date, digest)})
            elif path == "/api/metrics/platform":         # 各平台发布数据：存一天（推到 main）
                payload = self._read_json_body()
                with _WRITE_LOCK:
                    res = platform_stats.save(payload.get("date"), payload.get("rows"), base=payload.get("base"))
                print(f"   📊 {datetime.now():%H:%M:%S} {payload.get('date')}：各平台发布数据 {res.get('message', '')}")
                self._send_json(200, dict(res, ok=True))
            elif path == "/api/video/distribute":
                self._send_json(200, self._distribute(self._read_json_body()))     # 不占写锁：只写 output/distribute/
            elif path == "/api/video/reveal":
                payload = self._read_json_body()
                date = desk_issues.check_date(payload.get("date"))
                d = desk_issues.video_folder(date)
                # kind=mp4：本机有成片就在访达里选中这个文件（open -R），没有才退回打开文件夹
                if payload.get("kind") == "vertical":     # 竖屏：在访达里选中这一条
                    target = desk_issues.vertical_file_path(date, payload.get("name"))
                else:
                    target = desk_issues.video_file_path(date, "mp4") if payload.get("kind") == "mp4" else d
                if sys.platform != "darwin":
                    raise desk_issues.DeskError(f"这个系统没法替你打开文件夹，成片在：{target}")
                subprocess.run(["open", "-R", target] if target != d else ["open", d], check=False)
                self._send_json(200, {"ok": True, "path": target})
            elif path == "/api/podcast/upload":
                q = parse_qs(urlsplit(self.path).query)
                date = desk_issues.check_date((q.get("date") or [""])[0])
                try:
                    length = int(self.headers.get("Content-Length") or 0)
                except ValueError:
                    raise ValueError("Content-Length 不合法") from None
                name = (q.get("name") or [""])[0]
                st = desk_podcast.save_upload(date, name, self.rfile, length)     # 有自己的锁：传大文件不该卡住别的保存
                print(f"   🎙  {datetime.now():%H:%M:%S} {date}：录音已上传并转码 {st['duration_hms']}")
                self._send_json(200, st)
            elif path == "/api/podcast/meta":
                payload = self._read_json_body()
                date = desk_issues.check_date(payload.get("date"))
                with _WRITE_LOCK:
                    desk_podcast.save_meta(date, payload)
                self._send_json(200, {"ok": True})
            elif path == "/api/podcast/publish":
                payload = self._read_json_body()
                date = desk_issues.check_date(payload.get("date"))
                with _WRITE_LOCK:
                    res = desk_podcast.publish(date, payload.get("title"), confirm=payload.get("confirm"))
                print(f"   🎙  {datetime.now():%H:%M:%S} {date}：主持单集已发布")
                self._send_json(200, res)
            elif path == "/api/issue/post-x":
                self._send_json(200, self._post_x(self._read_json_body()))
            elif path in ("/api/commit", "/api/push"):
                with _WRITE_LOCK:  # 串行化 git 操作，避免并发撞 index.lock
                    ok, out = git_sync(push=(path == "/api/push"))
                self._send_json(200 if ok else 500, {"ok": ok, "message": out})
            else:
                self._send_json(404, {"ok": False, "error": "not found"})
        except (ValueError, desk_issues.DeskError) as e:  # 校验错误：明确回给前端
            self._send_json(400, {"ok": False, "error": str(e)})
        except Exception as e:  # noqa: BLE001
            self._send_json(500, {"ok": False, "error": str(e)})


def make_server(host, port, auth_rec, https_hosts=()):
    """起 HTTP 服务并挂上登录状态（会话表、限速、认可的 Host）。port=0 时由系统分配（测试用）。
    https_hosts：经 `tailscale serve` 等 HTTPS 代理转进来的完整 Host（带端口）；仍只监听 host。"""
    server = ThreadingHTTPServer((host, port), Handler)
    server.auth_rec = auth_rec
    server.sessions = desk_auth.Sessions()
    server.gate = desk_auth.LoginGate()
    server.https_hosts = {h.strip().lower() for h in https_hosts if h and h.strip()}
    server.allowed_hosts = desk_auth.allowed_hosts(host, server.server_address[1], server.https_hosts)
    return server


# ────────────────────────────── 前端页面（内联，无外部依赖） ──────────────────────────────

PAGE_HTML = r"""<!doctype html>
<html lang="zh">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>订阅频道 · NeuronX</title>
<style>
  /* 配色和左侧导航条：三个后台页面共用，见 scripts/desk_theme.py */
/*DESK_THEME*/
  * { box-sizing: border-box; }
  body { margin: 0; background: var(--bg); color: var(--fg); display: grid; grid-template-columns: 68px minmax(0, 1fr); min-height: 100vh;
    font: 15px/1.55 -apple-system, "PingFang SC", "Microsoft Yahei", Segoe UI, Roboto, sans-serif; }
  @media (min-width: 901px) { .rail { position: sticky; top: 0; height: 100vh; } }   /* 窄屏下导航条横排、不撑满屏高（desk_theme） */
  .app { min-width: 0; }
  header { padding: 16px 24px; border-bottom: 1px solid var(--line);
    position: sticky; top: 0; background: var(--panel); z-index: 5; }
  header h1 { margin: 0; font: 600 19px/1.3 var(--serif); }
  header .sub { color: var(--muted); font-size: 13px; margin-top: 4px; }
  .wrap { max-width: 980px; margin: 0 auto; padding: 24px 16px 120px; }
  section { background: var(--panel); border: 1px solid var(--line); border-radius: 14px;
    padding: 18px 18px 8px; margin-bottom: 20px; box-shadow: var(--shadow); }
  section > h2 { margin: 0 0 4px; font: 600 16px/1.35 var(--serif); }
  section > .hint { color: var(--muted); font-size: 12.5px; margin: 0 0 14px; }
  .row { display: grid; gap: 10px; margin-bottom: 12px; }
  label { font-size: 12.5px; color: var(--muted); display: block; margin-bottom: 4px; }
  input[type=text], input[type=number], select, textarea {
    width: 100%; background: var(--panel2); border: 1px solid var(--line); color: var(--fg);
    border-radius: 10px; padding: 8px 11px; font: inherit; }
  textarea { resize: vertical; min-height: 38px; }
  input:focus, select:focus, textarea:focus { outline: none; border-color: var(--accent); box-shadow: 0 0 0 3px var(--accent-soft); background: var(--panel); }
  .card { background: var(--panel2); border: 1px solid var(--line); border-radius: 12px;
    padding: 14px; margin-bottom: 12px; }
  .card .grid { display: grid; grid-template-columns: 1fr 150px 2fr; gap: 10px; }
  .card .grid2 { display: grid; grid-template-columns: 1fr 2fr; gap: 10px; margin-top: 10px; }
  .card .grid3 { display: grid; grid-template-columns: 70px 1fr 3fr; gap: 10px; }
  .card .top { display: flex; align-items: center; justify-content: space-between; margin-bottom: 10px; }
  .toggle { display: inline-flex; align-items: center; gap: 6px; color: var(--fg); font-size: 13px; }
  .btn { background: var(--panel); color: var(--fg); border: 1px solid var(--line2);
    border-radius: 9px; padding: 8px 14px; cursor: pointer; font: inherit; }
  .btn:hover { border-color: var(--accent); }
  .btn.small { padding: 5px 10px; font-size: 12.5px; }
  .btn.danger { color: var(--err); }
  .btn.primary { background: var(--accent); color: var(--on-accent); border-color: var(--accent); font-weight: 600; }
  .btn.ghost { background: transparent; }
  .addbtn { margin: 2px 0 14px; }
  .grouprow { display: flex; gap: 22px; flex-wrap: wrap; }
  .globals { display: grid; grid-template-columns: 1fr 1fr; gap: 14px; }
  .bar { position: fixed; left: 68px; right: 0; bottom: 0; background: rgba(255,253,248,.96);
    border-top: 1px solid var(--line); padding: 12px 16px; display: flex; gap: 12px;
    align-items: center; justify-content: center; backdrop-filter: blur(8px); z-index: 10; }
  .status { min-height: 20px; font-size: 13px; text-align: center; padding: 0 16px; }
  .status.ok { color: var(--ok); } .status.err { color: var(--err); }
  .pill { font-size: 11px; padding: 2px 8px; border-radius: 999px; border: 1px solid var(--line); color: var(--muted); }
  code { background: var(--panel2); padding: 1px 5px; border-radius: 5px; font-size: 12.5px; }
  @media (max-width: 720px) {
    .card .grid, .card .grid2, .card .grid3, .globals { grid-template-columns: 1fr; }
  }
  @media (max-width: 900px) { body { display: block; } .bar { left: 0; } header { position: static; } }
</style>
</head>
<body>
<!--DESK_RAIL:sources-->
<div class="app">
<header>
  <h1>订阅频道 <span class="pill">仅本机 · 已登录</span></h1>
  <div class="sub">管理 <code>config/sources.json</code>：增删/启停订阅源、改专题与新鲜度窗口。改完点底部「保存」。</div>
</header>

<div class="wrap">
  <section>
    <h2>全局设置</h2>
    <p class="hint">出刊时间只是标注（当前不依赖精确触发时刻）；lookbackHours = 多旧的条目还算「今天」的新鲜度窗口。</p>
    <div class="globals">
      <div><label>出刊时间标注 deliveryTime</label><input id="deliveryTime" type="text" placeholder="17:00"></div>
      <div><label>新鲜度窗口 lookbackHours（小时，1~720）</label><input id="lookbackHours" type="number" min="1" max="720"></div>
    </div>
  </section>

  <section>
    <h2>源组总开关</h2>
    <p class="hint">三路信息源的总闸。关掉某一路，则整组在生成时被跳过（不影响下面各频道的单独启停）。</p>
    <div class="grouprow">
      <label class="toggle"><input id="grp_follow_builders" type="checkbox"> follow-builders feed（X / 播客 / 博客）</label>
      <label class="toggle"><input id="grp_web_newsletters" type="checkbox"> RSS/网页订阅简报</label>
      <label class="toggle"><input id="grp_gmail_newsletters" type="checkbox"> Gmail 订阅源</label>
      <label class="toggle"><input id="grp_youtube_channels" type="checkbox"> YouTube 频道（深度抓取）</label>
    </div>
  </section>

  <section>
    <h2>RSS / 网页订阅频道</h2>
    <p class="hint">核心订阅频道。<code>rss</code> 直接抓 feed；<code>beehiiv_web</code> 抓 beehiiv 自建站首页最新文章正文（需填 post_base）；
    <code>html_index</code> 抓没有 RSS 的官方博客（需填 link_pattern，带一个分组的正则）。
    「高级字段」是 JSON：<code>title_prefix</code> / <code>title_exclude_prefix</code>（按标题开头挑选或排除）、<code>max_chars</code>（单篇正文上限）、<code>max_items</code>（每次最多取几条）、
    <code>link_pattern</code> / <code>link_base</code> / <code>scan</code>（html_index 用）。</p>
    <div id="channels"></div>
    <button class="btn small addbtn" onclick="addChannel()">＋ 新增订阅频道</button>
  </section>

  <section>
    <h2>Gmail 订阅源</h2>
    <p class="hint">无法直接从 RSS/网页抓、只能走邮箱的源（如 Every）。匹配规则形如 <code>from:hello@every.to</code>。</p>
    <div id="senders"></div>
    <button class="btn small addbtn" onclick="addSender()">＋ 新增 Gmail 源</button>
  </section>

  <section>
    <h2>YouTube 频道（深度抓取）</h2>
    <p class="hint">这里决定<b>抓哪些 YouTube 频道</b>；整集转写/深度提取由另一条 pipeline 读本清单完成（只处理已启用的）。用 <code>handle（@xxx）</code>或频道 <code>url</code> 标识，<code>channel_id（UC…）</code>可选、更稳。深度内容不走 RSS。</p>
    <div id="youtube"></div>
    <button class="btn small addbtn" onclick="addYt()">＋ 新增 YouTube 频道</button>
  </section>

  <section>
    <h2>专题分类</h2>
    <p class="hint">归类日报内容的候选专题（每天动态选用 3~6 个）。emoji 空则默认 🔹。</p>
    <div id="themes"></div>
    <button class="btn small addbtn" onclick="addTheme()">＋ 新增专题</button>
  </section>
</div>

<div class="bar">
  <button class="btn primary" onclick="save('save')">保存到文件</button>
  <button class="btn ghost" onclick="save('commit')">保存并 git 提交</button>
  <button class="btn ghost" onclick="save('push')" title="推到当前分支的 origin；main/master 等受保护分支会被拒绝">保存并 push</button>
  <div id="status" class="status"></div>
</div>

<script>
const $ = (id) => document.getElementById(id);
let CFG = null;

// HTML 转义：值要塞进 value="..." 属性里，含 " < & 等字符必须转义，否则属性截断、数据丢失
function esc(s){
  return (s==null?'':String(s))
    .replace(/&/g,'&amp;').replace(/</g,'&lt;').replace(/>/g,'&gt;')
    .replace(/"/g,'&quot;').replace(/'/g,'&#39;');
}

const ADVANCED_KEYS = ['title_prefix', 'title_exclude_prefix', 'max_chars', 'max_items', 'link_pattern', 'link_base', 'scan'];

function channelCard(c){
  c = c || {name:'', enabled:true, method:'rss', url:'', post_base:'', note:''};
  const adv = {};
  ADVANCED_KEYS.forEach(k => { if (c[k] !== undefined && c[k] !== '') adv[k] = c[k]; });
  const advText = Object.keys(adv).length ? JSON.stringify(adv) : '';
  const el = document.createElement('div'); el.className = 'card channel';
  el.innerHTML = `
    <div class="top">
      <label class="toggle"><input type="checkbox" class="c_enabled" ${c.enabled!==false?'checked':''}> 启用</label>
      <button class="btn small danger" onclick="this.closest('.card').remove()">删除</button>
    </div>
    <div class="grid">
      <div><label>名称</label><input type="text" class="c_name" value="${esc(c.name)}"></div>
      <div><label>抓取方式</label>
        <select class="c_method">
          <option value="rss" ${c.method==='rss'?'selected':''}>rss</option>
          <option value="beehiiv_web" ${c.method==='beehiiv_web'?'selected':''}>beehiiv_web</option>
          <option value="techmeme_river" ${c.method==='techmeme_river'?'selected':''}>techmeme_river</option>
          <option value="html_index" ${c.method==='html_index'?'selected':''}>html_index</option>
        </select>
      </div>
      <div><label>url（feed 或首页）</label><input type="text" class="c_url" value="${esc(c.url)}"></div>
    </div>
    <div class="grid2">
      <div><label>post_base（beehiiv_web 才需要）</label><input type="text" class="c_post_base" value="${esc(c.post_base)}"></div>
      <div><label>备注 note（可空）</label><input type="text" class="c_note" value="${esc(c.note)}"></div>
    </div>
    <div class="grid2">
      <div><label>高级字段（JSON，可空）</label><input type="text" class="c_extra" value="${esc(advText)}" placeholder='{"title_prefix":"[AINews]","max_chars":40000}'></div>
    </div>`;
  return el;
}

function parseExtra(el){
  const raw = (el.querySelector('.c_extra').value || '').trim();
  if (!raw) return {};
  let obj;
  try { obj = JSON.parse(raw); } catch (e) { throw new Error('高级字段不是合法 JSON：' + raw); }
  const out = {};
  ADVANCED_KEYS.forEach(k => { if (obj[k] !== undefined && obj[k] !== '') out[k] = obj[k]; });
  return out;
}
function addChannel(){ $('channels').appendChild(channelCard()); }

function senderCard(s){
  s = s || {name:'', match:'', note:''};
  const el = document.createElement('div'); el.className = 'card sender';
  el.innerHTML = `
    <div class="top">
      <span class="pill">Gmail</span>
      <button class="btn small danger" onclick="this.closest('.card').remove()">删除</button>
    </div>
    <div class="grid2">
      <div><label>名称</label><input type="text" class="s_name" value="${esc(s.name)}"></div>
      <div><label>匹配规则 match</label><input type="text" class="s_match" value="${esc(s.match)}" placeholder="from:hello@every.to"></div>
    </div>
    <div class="row" style="margin-top:10px"><div><label>备注 note（可空）</label><input type="text" class="s_note" value="${esc(s.note)}"></div></div>`;
  return el;
}
function addSender(){ $('senders').appendChild(senderCard()); }

function themeCard(t){
  t = t || {emoji:'', title:'', hint:''};
  const el = document.createElement('div'); el.className = 'card theme';
  el.innerHTML = `
    <div class="top"><span class="pill">专题</span>
      <button class="btn small danger" onclick="this.closest('.card').remove()">删除</button></div>
    <div class="grid3">
      <div><label>emoji</label><input type="text" class="t_emoji" value="${esc(t.emoji)}"></div>
      <div><label>标题</label><input type="text" class="t_title" value="${esc(t.title)}"></div>
      <div><label>判定线索 hint</label><input type="text" class="t_hint" value="${esc(t.hint)}"></div>
    </div>`;
  return el;
}
function addTheme(){ $('themes').appendChild(themeCard()); }

function ytCard(y){
  y = y || {name:'', handle:'', url:'', channel_id:'', enabled:true, note:''};
  const el = document.createElement('div'); el.className = 'card yt';
  el.innerHTML = `
    <div class="top">
      <label class="toggle"><input type="checkbox" class="y_enabled" ${y.enabled!==false?'checked':''}> 启用</label>
      <button class="btn small danger" onclick="this.closest('.card').remove()">删除</button>
    </div>
    <div class="grid">
      <div><label>名称</label><input type="text" class="y_name" value="${esc(y.name)}"></div>
      <div><label>handle（@xxx）</label><input type="text" class="y_handle" value="${esc(y.handle)}" placeholder="@AndrejKarpathy"></div>
      <div><label>url（频道地址，可留空自动补）</label><input type="text" class="y_url" value="${esc(y.url)}" placeholder="https://www.youtube.com/@..."></div>
    </div>
    <div class="grid2">
      <div><label>channel_id（UC…，可选、更稳）</label><input type="text" class="y_cid" value="${esc(y.channel_id)}" placeholder="UC..."></div>
      <div><label>备注 note（可空）</label><input type="text" class="y_note" value="${esc(y.note)}"></div>
    </div>`;
  return el;
}
function addYt(){ $('youtube').appendChild(ytCard()); }

function render(cfg){
  CFG = cfg;
  $('deliveryTime').value = cfg.deliveryTime || '';
  $('lookbackHours').value = cfg.lookbackHours ?? 30;
  const src = cfg.sources || {};
  $('grp_follow_builders').checked = (src.follow_builders||{}).enabled !== false;
  $('grp_web_newsletters').checked = (src.web_newsletters||{}).enabled !== false;
  $('grp_gmail_newsletters').checked = (src.gmail_newsletters||{}).enabled !== false;
  $('grp_youtube_channels').checked = (src.youtube_channels||{}).enabled !== false;

  const ch = $('channels'); ch.innerHTML = '';
  (cfg.web_newsletters||[]).forEach(c => ch.appendChild(channelCard(c)));

  const se = $('senders'); se.innerHTML = '';
  ((src.gmail_newsletters||{}).senders||[]).forEach(s => se.appendChild(senderCard(s)));

  const th = $('themes'); th.innerHTML = '';
  ((cfg.themes_taxonomy||{}).candidates||[]).forEach(t => th.appendChild(themeCard(t)));

  const yt = $('youtube'); yt.innerHTML = '';
  (cfg.youtube_channels||[]).forEach(y => yt.appendChild(ytCard(y)));
}

function collect(){
  const channels = [...document.querySelectorAll('#channels .channel')].map(el => Object.assign({
    enabled: el.querySelector('.c_enabled').checked,
    name: el.querySelector('.c_name').value,
    method: el.querySelector('.c_method').value,
    url: el.querySelector('.c_url').value,
    post_base: el.querySelector('.c_post_base').value,
    note: el.querySelector('.c_note').value,
  }, parseExtra(el)));
  const senders = [...document.querySelectorAll('#senders .sender')].map(el => ({
    name: el.querySelector('.s_name').value,
    match: el.querySelector('.s_match').value,
    note: el.querySelector('.s_note').value,
  }));
  const themes = [...document.querySelectorAll('#themes .theme')].map(el => ({
    emoji: el.querySelector('.t_emoji').value,
    title: el.querySelector('.t_title').value,
    hint: el.querySelector('.t_hint').value,
  }));
  const youtube = [...document.querySelectorAll('#youtube .yt')].map(el => ({
    enabled: el.querySelector('.y_enabled').checked,
    name: el.querySelector('.y_name').value,
    handle: el.querySelector('.y_handle').value,
    url: el.querySelector('.y_url').value,
    channel_id: el.querySelector('.y_cid').value,
    note: el.querySelector('.y_note').value,
  }));
  return {
    deliveryTime: $('deliveryTime').value,
    lookbackHours: $('lookbackHours').value,
    groupEnabled: {
      follow_builders: $('grp_follow_builders').checked,
      web_newsletters: $('grp_web_newsletters').checked,
      gmail_newsletters: $('grp_gmail_newsletters').checked,
      youtube_channels: $('grp_youtube_channels').checked,
    },
    web_newsletters: channels,
    gmail_senders: senders,
    themes: themes,
    youtube_channels: youtube,
  };
}

function setStatus(msg, kind){
  const el = $('status'); el.textContent = msg; el.className = 'status ' + (kind||'');
}

// 调后台接口：带 body = POST（必须是 JSON，后台据此拒绝跨站请求）；会话过期（401）→ 回登录页
async function api(path, body){
  const opt = body === undefined ? {} :
    {method:'POST', headers:{'Content-Type':'application/json'}, body: JSON.stringify(body)};
  const r = await fetch(path, opt);
  if (r.status === 401) { location.replace('/login'); throw new Error('登录已过期，请重新登录'); }
  return r.json();
}
async function logout(){
  try { await api('/api/logout', {}); } catch (e) {}
  location.replace('/login');
}

// mode: 'save' 仅写文件 | 'commit' 写文件+git 提交 | 'push' 写文件+提交+推送
let BUSY = false;  // 防重复提交：一次请求在途时忽略再次点击
async function save(mode){
  if (BUSY) return;
  BUSY = true;
  setStatus('保存中…');
  try {
    const j = await api('/api/save', collect());
    if (!j.ok) { setStatus('保存失败：' + j.error, 'err'); return; }
    render(j.config);
    if (mode === 'save') { setStatus(j.message || '已保存', 'ok'); return; }

    setStatus(mode === 'push' ? '已保存，提交并推送中…' : '已保存，提交中…');
    const ep = mode === 'push' ? '/api/push' : '/api/commit';
    const j2 = await api(ep, {});
    setStatus((j.message||'已保存') + ' ｜ ' + (j2.message||''), j2.ok ? 'ok' : 'err');
  } catch (e) { setStatus('请求出错：' + e, 'err'); }
  finally { BUSY = false; }
}

async function boot(){
  try {
    const j = await api('/api/config');
    if (j.ok) render(j.config); else setStatus('读取配置失败：' + j.error, 'err');
  } catch (e) { setStatus('读取配置失败：' + e, 'err'); }
}
boot();
</script>
</div>
</body>
</html>
"""
PAGE_HTML = desk_theme.apply(PAGE_HTML)   # 配色和左侧导航条和编辑台 / 数据页共用


# ────────────────────────────── 入口 ──────────────────────────────

def main():
    ap = argparse.ArgumentParser(description="订阅频道后台（本地版，管理 config/sources.json）")
    ap.add_argument("--host", default="127.0.0.1",
                    help="监听地址，默认 127.0.0.1（仅本机可访问 = admin-only）。改成 0.0.0.0 会暴露到局域网，不建议。")
    ap.add_argument("--port", type=int, default=8787, help="端口，默认 8787")
    ap.add_argument("--open", action="store_true", help="起好后自动打开浏览器")
    ap.add_argument("--allow-host", action="append", default=[], metavar="HOST:PORT",
                    help="再认一个经 HTTPS 代理（tailscale serve）转进来的 Host，带端口，如 cut.xxx.ts.net:8443；"
                         "可重复，也可用环境变量 DESK_ALLOW_HOSTS（逗号分隔）。后台仍只监听 --host。")
    ap.add_argument("--set-password", action="store_true",
                    help="设 / 改管理员密码后退出（终端里输入，不回显；只存加盐哈希到 config/.admin_auth.json）")
    ap.add_argument("--protected-branches", default="main,master",
                    help="逗号分隔的受保护分支，「保存并 push」拒绝直接推到这些分支（默认 main,master）；传空串可关闭该保护。")
    args = ap.parse_args()

    global PROTECTED_BRANCHES
    PROTECTED_BRANCHES = {b.strip().lower() for b in args.protected_branches.split(",") if b.strip()}

    if args.set_password:
        raise SystemExit(desk_auth.set_password_interactive())

    if not os.path.exists(CONFIG_PATH):
        raise SystemExit(f"找不到配置文件：{CONFIG_PATH}")

    auth_rec = desk_auth.load_auth()
    if not auth_rec:
        raise SystemExit("❌ 还没设管理员密码，后台不会在没有密码的情况下启动。\n"
                         "   先运行：python scripts/admin.py --set-password")

    url = f"http://{args.host}:{args.port}"
    https_hosts = args.allow_host + [h for h in os.environ.get("DESK_ALLOW_HOSTS", "").split(",") if h.strip()]
    if args.host not in ("127.0.0.1", "localhost", "::1"):
        print(f"⚠️  正监听 {args.host} —— 非本机地址，局域网内他人能打开登录页，"
              "而且密码是明文 HTTP 传输（同一网络里可被截获）。确认无误再用。")
    print(f"✅ 本地后台已启动（仅本机可访问，需管理员密码登录）：{url}")
    print(f"   编辑台 {url}/ ：改稿存在本机 .desk/，点推送 / 发布才会动 origin/main。")
    for h in https_hosts:
        print(f"   也认 https://{h}/ （经代理转进来；登录 cookie 带 Secure）")
    print(f"   订阅频道 {url}/sources ：管理 config/sources.json；改动会先备份到 config/.backups/ 再写回。")
    if PROTECTED_BRANCHES:
        print(f"   「保存并 push」拒绝直接推到受保护分支：{', '.join(sorted(PROTECTED_BRANCHES))}")
    else:
        print("   ⚠️  受保护分支保护已关闭（--protected-branches 为空），push 会直接推到当前分支。")
    print("   Ctrl+C 结束。")
    try:
        server = make_server(args.host, args.port, auth_rec, https_hosts)
    except OSError as e:
        raise SystemExit(f"❌ 无法在 {args.host}:{args.port} 起服务：{e}\n   换个端口试试：python scripts/admin.py --port <其它端口>")
    if args.open:               # 端口已经在听了再开浏览器，免得浏览器先到、看到「无法连接」
        try:
            webbrowser.open(url)
        except Exception:  # noqa: BLE001
            pass

    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\n已停止。")
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
