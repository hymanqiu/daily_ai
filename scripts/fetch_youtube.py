#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
AI内参日报 · 「源 3」YouTube 频道订阅：每天跟踪指定频道的新视频并取回可总结的内容。
══════════════════════════════════════════════════════════════════════════
定位：和「源 2」订阅简报同一个位置——不靠邮件、不靠登录，直接从公开端点取当天更新，
      交给 generate_brief.py 拼进同一份 prompt，由模型统一归类改写。

输出结构（**与 fetch_newsletters.py 的 newsletters[].items[] 不同**，别照搬）：
  {
    "generatedAt", "lookbackHours", "mode", "transcripts", "proxy",
    "deadlineSeconds", "elapsedSeconds", "hitDeadline",
    "includeShorts", "skippedShorts",        # Shorts 默认丢弃，见 INCLUDE_SHORTS
    "channels": [
      {"name", "channel_id", "resolved_title", "url",
       "videos": [{"video_id", "title", "url", "published", "description",
                   "transcript", "transcript_status"}]}
    ],
    "errors": [...]          # 已擦掉代理凭据，见 _scrub
  }

两步走：
  1. 频道更新 —— YouTube 官方 Atom feed（`/feeds/videos.xml?channel_id=UC…`）。
     公开、免费、无需 API key、无配额，返回该频道最近 ~15 个视频。**这一步几乎不会失败。**
  2. 视频内容 —— 按优先级尝试取字幕（见 fetch_transcript）：
     字幕 > 简介。取到字幕就能做真正的「内容总结」；取不到就只有标题 + 简介，
     此时条目会带 transcript_status != "ok"，下游 prompt 据此**明确告诉模型别硬编内容**。

关于「取不到字幕」：YouTube 会按 IP 限流/封禁机房出口，GitHub Actions 的 runner IP 常年在
封禁名单里，直取字幕大概率返回空或被挡。这是已知限制，不是 bug：
  - 默认行为：静默降级成「标题 + 简介」，并在 errors 里说明，绝不阻断当天出刊。
  - 想要稳定拿到字幕：设环境变量 YOUTUBE_PROXY=http://user:pass@host:port 指向一个住宅代理
    （youtube-transcript-api 官方也是这个建议），脚本会把所有 YouTube 请求走该代理。

频道怎么配：在 config/sources.json 的 youtube_channels[] 里写 handle（如 "@AnthropicAI"）
或频道页 URL 即可，脚本会自动解析成 channel_id 并缓存到 data/youtube_channel_ids.json
（缓存命中就不再联网解析；解析失败时回退用缓存，避免偶发网络问题导致漏掉整个频道）。
输出里每个频道都带 `resolved_title`（feed 里的频道真名），**用它核对 handle 有没有配错**。

只用标准库，无第三方依赖。

用法：
  python scripts/fetch_youtube.py                      # 读 config，输出 JSON 到 stdout
  python scripts/fetch_youtube.py --max 3              # 每个频道最多取 3 个新视频
  python scripts/fetch_youtube.py --lookback-hours 168 # 补抓：放宽到 7 天
  python scripts/fetch_youtube.py --no-transcript      # 只要标题+简介，跳过字幕（最快）
  python scripts/fetch_youtube.py --resolve            # 核对频道：解析 handle + 取频道真名，不抓视频
  python scripts/fetch_youtube.py --deadline-seconds 600  # 调整整体时间预算（不影响 --resolve）
  python scripts/fetch_youtube.py --include-shorts     # 连 Shorts 一起收（默认丢弃）
"""

import os
import re
import sys
import json
import html
import argparse
import datetime
import time
import unicodedata
import urllib.error
import urllib.parse
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
CONFIG_PATH = os.path.join(ROOT, "config", "sources.json")
# 缓存路径可用环境变量覆盖。默认那个是**被 git 跟踪的**文件，CI 会把它提交回仓库；
# 测试若直接往它里面写，`git add -A` 就可能把测试造的假 channel_id 一并提交，之后 CI
# 天天拿着一个编造的 ID 去抓（或抓错频道）。所以测试一律设 YOUTUBE_CACHE_PATH 指到别处。
CACHE_PATH = os.environ.get("YOUTUBE_CACHE_PATH") or os.path.join(ROOT, "data", "youtube_channel_ids.json")

# 用桌面浏览器 UA：YouTube 对无 UA / 脚本类 UA 的请求返回的页面里常常没有播放器数据。
UA = ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/124.0 Safari/537.36")
FEED_URL = "https://www.youtube.com/feeds/videos.xml?channel_id={cid}"
WATCH_URL = "https://www.youtube.com/watch?v={vid}&hl=en"

# 整体时间预算（秒）。单次请求最长 30s，最坏情况 6 频道 × (解析+feed+2 视频×3 次请求) 能跑到
# 20 分钟以上，会被 generate_brief 的 subprocess 超时直接 kill —— 那样当天频道更新会全丢。
# 所以自己先设一道闸：超预算就不再取字幕（标成 skipped），保住已经拿到的频道更新元数据。
# 必须明显小于 generate_brief 里的 subprocess timeout（600s），留出收尾时间。
# 余量怎么算：预算检查点通过的最晚时刻是 DEADLINE_SECONDS，之后到下一次检查之前，最坏还会发生
#   resolve 25s + feed 25s + 第一个视频的字幕 3 次请求 × 30s = 140s
# 所以最坏总时长 ≈ DEADLINE_SECONDS + 140s。取 360 → 约 500s，对 600s 留 100s 余量。
DEADLINE_SECONDS = float(os.environ.get("YOUTUBE_DEADLINE_SECONDS") or "360")
_STARTED = time.monotonic()


def _past_deadline():
    return (time.monotonic() - _STARTED) > DEADLINE_SECONDS


# YOUTUBE_PROXY 的推荐写法就是 http://user:pass@host:port，而网络异常的字符串有可能把整个
# 代理 URL 带出来。errors 会被 generate_brief 原样拼进 prompt 发给 OpenAI —— 那就等于把
# 代理密码发给第三方了。所以在 errors 离开本脚本前统一擦一遍凭据。
_CRED_RE = re.compile(r"//[^/\s:@]+:[^/\s@]+@")


def _scrub(text):
    """把 URL 里的 user:pass 换成 ***，其余信息原样保留（排查还得靠它们）。"""
    return _CRED_RE.sub("//***:***@", str(text))


# Shorts（60 秒竖屏短视频）默认不收。实测 6 个订阅频道近 15 条共 90 个条目里，20 条是
# Shorts，其中 16 条简介为空 —— 尤其 Dwarkesh Patel 是 13/15。没字幕（机房 IP 取不到）
# 又没简介，铁律 F 下模型什么都写不了，却会把「今日频道更新」清单占满。
# 代价是像 Anthropic「Meet Claude Fable 5.1」那种带 695 字符简介的发布通告也会被滤掉，
# 这是明确权衡后的选择；要它们回来就设 YOUTUBE_INCLUDE_SHORTS=1 或加 --include-shorts。
INCLUDE_SHORTS = bool(os.environ.get("YOUTUBE_INCLUDE_SHORTS"))

MAX_TRANSCRIPT_CHARS = int(os.environ.get("YOUTUBE_MAX_TRANSCRIPT_CHARS") or "8000")
# 简介保存上限。2500 而不是 1500：带章节表的长视频里，章节表最远结束在第 1717 字符
# （YC「AI Safety Fact vs. Fiction」，实测 2026-10-19 的 32 条正片）。1500 会把它切掉。
# 2000 就够覆盖当前全部 17 条带章节表的视频，取 2500 是留一点余量 —— 章节表只会越写越长。
# 再往上没意义：超出部分几乎全是参考链接清单（AI Explained 的简介 4000~4500 字符，
# 章节表在第 700 字符前就结束了，后面全是链接）。
MAX_DESC_CHARS = int(os.environ.get("YOUTUBE_MAX_DESC_CHARS") or "2500")
# 字幕语言优先级：先中文再英文（日报是中文的，有官方中文字幕当然更好），最后才是别的语种。
LANG_PREF = [s.strip() for s in (os.environ.get("YOUTUBE_LANG_PREF") or "zh,zh-Hans,zh-CN,en,en-US").split(",") if s.strip()]

# 复用源 2 已测过的发布时间解析（RFC822 / ISO8601 → 带时区 datetime）与 HTML 清洗
sys.path.insert(0, HERE)
from fetch_newsletters import parse_pub_date, strip_html  # noqa: E402


# ─────────────────────────────────────────────────────────
# HTTP（可选走代理）
# ─────────────────────────────────────────────────────────
class _OffsiteRedirect(Exception):
    """请求被重定向到 youtube.com 之外。

    实测：机房 IP 抓 /watch 会 302 到 https://www.google.com/sorry/index —— 那是 Google 的
    「异常流量」拦截页。旧实现会跟着跳过去，于是（a）白白向 google.com 发一次请求，
    （b）因为 google.com 不在网络白名单里而抛 URLError，最后被归类成 error。
    但这明明就是 blocked 的定义。这里在跳转发生时就截住，分类才对得上事实。
    """

    def __init__(self, url):
        super().__init__(url)
        self.url = url


class _NoOffsiteRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if not _is_youtube_url(newurl):
            raise _OffsiteRedirect(newurl)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def _build_opener():
    """所有 YouTube 请求共用一个 opener；设了 YOUTUBE_PROXY 就整体走该代理。

    只影响本脚本对 YouTube 的请求，不动全局环境变量（别的源照旧直连）。
    """
    handlers = [_NoOffsiteRedirect()]
    proxy = os.environ.get("YOUTUBE_PROXY")
    if proxy:
        handlers.append(urllib.request.ProxyHandler({"http": proxy, "https": proxy}))
    return urllib.request.build_opener(*handlers)


_OPENER = _build_opener()


def fetch(url, timeout=25, extra_headers=None):
    headers = {
        "User-Agent": UA,
        "Accept": "*/*",
        "Accept-Language": "en-US,en;q=0.9",
        # 欧盟 IP 不带同意 cookie 会被重定向到 consent.youtube.com，拿到的就不是视频页了。
        "Cookie": "CONSENT=YES+cb; SOCS=CAI",
    }
    headers.update(extra_headers or {})
    req = urllib.request.Request(url, headers=headers)
    with _OPENER.open(req, timeout=timeout) as r:
        raw = r.read()
        ctype = r.headers.get("Content-Type", "") or ""
    enc = "utf-8"
    m = re.search(r"charset=([\w-]+)", ctype)
    if m:
        enc = m.group(1)
    return raw.decode(enc, errors="replace")


# ─────────────────────────────────────────────────────────
# handle / URL → channel_id（带磁盘缓存）
# ─────────────────────────────────────────────────────────
def _load_cache():
    try:
        with open(CACHE_PATH, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, json.JSONDecodeError):
        return {}


def _save_cache(cache):
    try:
        os.makedirs(os.path.dirname(CACHE_PATH), exist_ok=True)
        with open(CACHE_PATH, "w", encoding="utf-8") as f:
            json.dump(cache, f, ensure_ascii=False, indent=2, sort_keys=True)
            f.write("\n")
    except OSError as e:
        print(f"  [warn] 写 channel_id 缓存失败（不影响本次运行）：{e}", file=sys.stderr)


def _channel_page_url(entry):
    """把配置里写的 handle / URL 归一成一个可抓的频道页 URL。"""
    raw = (entry.get("handle") or entry.get("url") or "").strip()
    if not raw:
        return None
    if raw.startswith("http://") or raw.startswith("https://"):
        return raw
    if raw.startswith("@"):
        return "https://www.youtube.com/" + raw
    return "https://www.youtube.com/@" + raw


def resolve_channel_id(entry, cache, refresh=False):
    """拿到 UC 开头的 channel_id。顺序：配置里写死 > 缓存 > 抓频道页解析。

    抓页面失败但缓存里有旧值时用缓存——偶发网络问题不该让整个频道当天消失。
    """
    cid = (entry.get("channel_id") or "").strip()
    if cid:
        return cid, None

    key = (entry.get("handle") or entry.get("url") or entry.get("name") or "").strip().lower()
    cached = cache.get(key)
    if cached and not refresh:
        return cached, None

    page_url = _channel_page_url(entry)
    if not page_url:
        return None, "既没配 channel_id 也没配 handle/url"
    try:
        page = fetch(page_url)
    except _OffsiteRedirect as e:
        if cached:
            return cached, None
        return None, f"解析 handle 时被重定向到 {e.url[:60]}（多半是出口 IP 被限流）"
    except Exception as e:                                  # noqa: BLE001 — 网络层什么都可能抛
        if cached:
            return cached, None                             # 回退缓存，静默续命
        return None, f"解析 handle 失败：{type(e).__name__}: {e}"

    # 按「权威程度」依次尝试。**顺序很重要**：频道页里会出现关联频道/推荐频道的 id，
    # 之前直接取第一个 "channelId" 就踩了坑 —— @DwarkeshPatel 被解析成了它的关联频道
    # "Dwarkesh Clips"，而且毫无报错。下面前四个来源描述的都是「这个页面自己」。
    m = None
    for pat in (r'<link\s+rel="canonical"\s+href="https://www\.youtube\.com/channel/(UC[\w-]{22})"',
                r'<meta\s+itemprop="identifier"\s+content="(UC[\w-]{22})"',
                r'<meta\s+property="og:url"\s+content="https://www\.youtube\.com/channel/(UC[\w-]{22})"',
                r'"channelMetadataRenderer":\{.*?"externalId":"(UC[\w-]{22})"',
                # 兜底：页面结构变了才会走到这里，此时取第一个 id 仍有取错的风险，
                # 所以 --resolve 的 resolved_title 核对依然是必须的一步。
                r'"(?:channelId|externalId)"\s*:\s*"(UC[\w-]{22})"',
                r'/channel/(UC[\w-]{22})'):
        m = re.search(pat, page, re.S)
        if m:
            break
    if not m:
        if cached:
            return cached, None
        return None, "频道页里没找到 channel_id（handle 写错了？或被要求登录）"
    cid = m.group(1)
    if key:
        cache[key] = cid
    return cid, None


# ─────────────────────────────────────────────────────────
# 频道 Atom feed → 视频条目
# ─────────────────────────────────────────────────────────
def _tag(block, name):
    m = re.search(rf"(?is)<{name}\b[^>]*>(.*?)</{name}>", block)
    if not m:
        return ""
    v = m.group(1)
    cm = re.search(r"<!\[CDATA\[(.*?)\]\]>", v, re.S)
    return (cm.group(1) if cm else v).strip()


def parse_channel_feed(xml, max_items, cutoff=None):
    """解析 YouTube 频道 Atom feed，返回 (channel_title, videos[], skipped_shorts)。

    cutoff 给定时按 <published> 过滤掉窗口外的旧视频——和源 1/源 2 同一套新鲜度逻辑，
    避免某频道今天没更新时把上周的视频当「今天的更新」塞进日报。
    解析不出时间的条目保留（宁可多收不误删）。

    Shorts 默认丢弃（见 INCLUDE_SHORTS）。判据是 feed 里 <link rel="alternate"> 给的路径：
    Shorts 是 /shorts/<id>，常规视频是 /watch?v=<id>。实测 6 频道 90 个条目只有这两种
    形式，不需要额外请求就能分辨。
    """
    head = xml.split("<entry", 1)[0]
    channel_title = strip_html(_tag(head, "title"))

    videos, skipped_shorts = [], 0
    for b in re.findall(r"(?is)<entry\b.*?</entry>", xml):
        if len(videos) >= max_items:
            break
        published = _tag(b, "published") or _tag(b, "updated")
        if cutoff is not None:
            dt = parse_pub_date(published)
            if dt is not None and dt < cutoff:
                continue
        vid = _tag(b, "yt:videoId")
        lm = (re.search(r'(?is)<link\b[^>]*\brel="alternate"[^>]*\bhref="([^"]+)"', b)
              or re.search(r'(?is)<link\b[^>]*\bhref="([^"]+)"', b))
        url = html.unescape(lm.group(1)) if lm else (f"https://www.youtube.com/watch?v={vid}" if vid else "")
        if not url:
            continue                                        # 铁律 B：没链接不收录
        if not INCLUDE_SHORTS and "/shorts/" in url:
            # 必须在 max_items 计数之前丢弃（用 continue 而非 break）：Dwarkesh 那种
            # 15 条里 13 条是 Shorts 的频道，否则「取 2 条」会一条正片都取不到。
            skipped_shorts += 1
            continue
        desc = strip_html(_tag(b, "media:description"))
        videos.append({
            "video_id": vid,
            "title": strip_html(_tag(b, "media:title") or _tag(b, "title")),
            "url": url,
            "published": published,
            "description": desc[:MAX_DESC_CHARS],
        })
    return channel_title, videos, skipped_shorts


# ─────────────────────────────────────────────────────────
# 字幕
# ─────────────────────────────────────────────────────────
def _slice_json_array(s, start):
    """从 s[start]（必须是 '['）起截出配平的 JSON 数组文本；截不出返回 None。

    正则没法可靠匹配嵌套结构，所以手动数括号，并跳过字符串里的括号与转义字符。
    """
    if start >= len(s) or s[start] != "[":
        return None
    depth, i, in_str, esc = 0, start, False, False
    while i < len(s):
        c = s[i]
        if in_str:
            if esc:
                esc = False
            elif c == "\\":
                esc = True
            elif c == '"':
                in_str = False
        elif c == '"':
            in_str = True
        elif c in "[{":
            depth += 1
        elif c in "]}":
            depth -= 1
            if depth == 0:
                return s[start:i + 1]
        i += 1
    return None


def _caption_tracks(watch_html):
    """解析出字幕轨列表。

    返回 None 表示**解析失败**（页面里有 captionTracks 字样却读不出来——多半是 YouTube 改了
    结构，或页面被截断），返回 [] 表示**确实没有字幕轨**。两者必须分开：都降级成「标题+简介」，
    但前者是「解析器该修了」，后者是「这个频道不配字幕」，混为一谈会把排查引向错误方向。
    """
    m = re.search(r'"captionTracks"\s*:\s*', watch_html)
    if not m:
        return None
    arr = _slice_json_array(watch_html, m.end())
    if not arr:
        return None
    try:
        tracks = json.loads(arr)
    except json.JSONDecodeError:
        return None
    return tracks if isinstance(tracks, list) else None


def _pick_track(tracks):
    """选一条字幕轨：先按语言偏好，再「人工字幕优先于自动生成(asr)」，最后兜底第一条。"""
    def score(t):
        lang = (t.get("languageCode") or "").lower()
        auto = 1 if (t.get("kind") == "asr") else 0
        try:
            li = next(i for i, p in enumerate(LANG_PREF) if lang == p.lower() or lang.startswith(p.lower() + "-"))
        except StopIteration:
            li = len(LANG_PREF)
        return (li, auto)                                   # 越小越优先
    return sorted(tracks, key=score)[0] if tracks else None


def _is_youtube_url(url):
    """baseUrl 是从 watch 页 HTML 里读出来的，属于「内容里给的 URL」。

    请求它时我们会带上自己的 Cookie 头、并走 YOUTUBE_PROXY，所以先卡一道 host 白名单：
    页面一旦被污染（或 YouTube 自己出问题），不至于把请求引到内网或云元数据端点去。
    """
    try:
        host = (urllib.parse.urlsplit(url).hostname or "").lower()
    except ValueError:
        return False
    return host == "youtube.com" or host.endswith(".youtube.com")


def _transcript_from_json3(payload):
    try:
        data = json.loads(payload)
    except json.JSONDecodeError:
        return ""
    parts = []
    for ev in data.get("events") or []:
        for seg in ev.get("segs") or []:
            parts.append(seg.get("utf8") or "")
    return re.sub(r"[ \t]+", " ", "".join(parts).replace("\n", " ")).strip()


def _transcript_from_xml(payload):
    parts = [html.unescape(html.unescape(t)) for t in re.findall(r"(?is)<text\b[^>]*>(.*?)</text>", payload)]
    return re.sub(r"[ \t]+", " ", " ".join(parts).replace("\n", " ")).strip()


def fetch_transcript(video_id):
    """取一集视频的字幕文本，返回 (text, status)。

    status 取值（下游据此决定「能不能总结内容」，是诚实性的关键）：
      ok          —— 拿到字幕正文
      none        —— 这个视频压根没有字幕轨（作者没传、也没自动生成）
      blocked     —— 被 YouTube 挡住（机房 IP 限流/要求登录）；设 YOUTUBE_PROXY 可解
      parse_error —— 两种情况：页面里有字幕轨却解析不出来（YouTube 改结构了，该修解析器），
                     或字幕地址不指向 youtube.com（页面不对劲，直接不请求，见 _is_youtube_url）
      error       —— 其它异常
    """
    try:
        page = fetch(WATCH_URL.format(vid=video_id), timeout=30)
    except _OffsiteRedirect:
        # 被踢到 google.com/sorry 之类的拦截页 ⇒ 这个出口 IP 被限流了
        return "", "blocked"
    except urllib.error.HTTPError as e:
        return "", ("blocked" if e.code in (401, 403, 429) else "error")
    except Exception:                                       # noqa: BLE001
        return "", "error"

    if "captionTracks" not in page:
        # 播放器数据整个不在页面里 ⇒ 多半是被当成机器人拦了；页面正常但真没字幕才算 none。
        if re.search(r"(?i)confirm you.?re not a bot|sign in to confirm", page):
            return "", "blocked"
        return "", ("none" if "ytInitialPlayerResponse" in page else "blocked")

    tracks = _caption_tracks(page)
    if tracks is None:
        return "", "parse_error"                # 有 captionTracks 字样却读不出来 ⇒ 解析器的问题
    track = _pick_track(tracks)
    if not track or not track.get("baseUrl"):
        return "", "none"                       # 字幕轨数组是空的 ⇒ 这个视频真没字幕

    base = html.unescape(track["baseUrl"].replace("\\u0026", "&"))
    if not _is_youtube_url(base):
        return "", "parse_error"                # 字幕地址不指向 youtube.com ⇒ 页面不对劲，不请求
    for fmt in ("json3", ""):                               # json3 干净；个别轨道只吐旧版 XML
        url = base + (f"&fmt={fmt}" if fmt else "")
        try:
            payload = fetch(url, timeout=30)
        except _OffsiteRedirect:
            return "", "blocked"
        except Exception:                                   # noqa: BLE001
            continue
        text = _transcript_from_json3(payload) if fmt == "json3" else _transcript_from_xml(payload)
        if text:
            return text[:MAX_TRANSCRIPT_CHARS], "ok"
    return "", "blocked"


# ─────────────────────────────────────────────────────────
# 主流程
# ─────────────────────────────────────────────────────────
def _print_resolve_table(out, channels):
    """--resolve 的人眼核对表，打到 stderr（stdout 保持纯 JSON，方便管道）。

    核对配置是个人工动作，让人从原始 JSON 里捞 resolved_title 太别扭。这里并排列出
    「你在 config 里写的名字 / handle」和「YouTube 那边的频道真名」，对不上就一眼看出来。
    """
    by_name = {c.get("name"): c for c in out.get("channels", [])}
    rows, suspect = [], 0
    for ch in channels:
        name = ch.get("name")
        if not name:                       # 配置里的纯文档块
            continue
        handle = ch.get("handle") or ch.get("url") or ch.get("channel_id") or ""
        if not ch.get("enabled", True):
            # 按设计跳过的，不是失败——别让它看起来像出了问题
            rows.append((name, handle, "—", "· 已停用，未检查"))
            continue
        c = by_name.get(name)
        if not c:
            rows.append((name, handle, "—", "✗ 没解析出来（见 errors）")); suspect += 1
            continue
        title = c.get("resolved_title") or ""
        if not title:
            rows.append((name, handle, "—", "? 取不到频道名，无法核对")); suspect += 1
        else:
            # 只做一个很弱的提示：去掉空格和大小写后互相包含就算「像」。
            # 判不准很正常（如 "Dwarkesh Podcast" vs "Dwarkesh Patel"），所以措辞是「请自行确认」，
            # 而不是替用户下结论 —— 真正的判断只能由知道自己想订哪个频道的人来做。
            a = re.sub(r"\W", "", name).lower()
            b = re.sub(r"\W", "", title).lower()
            looks = a in b or b in a
            rows.append((name, handle, title, "✓ 看起来一致" if looks else "⚠ 对不上，请确认"))
            suspect += not looks
    # 中文/全角字符在终端里占两列，len() 按 1 算会把表格排歪，得按显示宽度对齐
    def _w(t):
        return sum(2 if unicodedata.east_asian_width(c) in "WF" else 1 for c in str(t))

    def _pad(t, width):
        return str(t) + " " * max(0, width - _w(t))

    H = ("配置里的名字", "handle", "YouTube 上的频道真名")
    w1 = max([_w(H[0])] + [_w(r[0]) for r in rows])
    w2 = max([_w(H[1])] + [_w(r[1]) for r in rows])
    w3 = max([_w(H[2])] + [_w(r[2]) for r in rows])
    print("\n核对频道配置（config/sources.json 的 youtube_channels[]）：", file=sys.stderr)
    print(f"  {_pad(H[0], w1)}  {_pad(H[1], w2)}  {_pad(H[2], w3)}  结论", file=sys.stderr)
    print(f"  {'-'*w1}  {'-'*w2}  {'-'*w3}  ----", file=sys.stderr)
    for r in rows:
        print(f"  {_pad(r[0], w1)}  {_pad(r[1], w2)}  {_pad(r[2], w3)}  {r[3]}", file=sys.stderr)
    checked = sum(1 for r in rows if not r[3].startswith("·"))
    if suspect:
        print(f"\n  ⚠ 检查了 {checked} 个，其中 {suspect} 个需要你亲自确认。对不上就改 config 里的 handle"
              f"（从频道页地址栏直接抄 @xxx 最稳），然后重跑 --resolve。", file=sys.stderr)
    else:
        print(f"\n  ✓ 检查了 {checked} 个，看起来都对上了。"
              f"（自动比对只是弱提示，最终以你自己认得的频道为准。）", file=sys.stderr)


def main():
    ap = argparse.ArgumentParser(description="订阅 YouTube 频道，抓当天新视频 + 字幕")
    ap.add_argument("--max", type=int, default=2, help="每个频道最多取几个新视频（默认 2）")
    ap.add_argument("--lookback-hours", type=float, default=None,
                    help="只保留发布时间在 N 小时内的视频（默认读 config 的 lookbackHours；0/负数=不过滤）")
    ap.add_argument("--no-transcript", action="store_true", help="跳过字幕，只取标题+简介")
    ap.add_argument("--resolve", action="store_true",
                    help="核对频道配置：解析 handle→channel_id 并取回频道真名(resolved_title)，"
                         "不抓视频、不取字幕、不受时间预算约束")
    ap.add_argument("--include-shorts", action="store_true",
                    help="连 Shorts 一起收（默认丢弃：多数没简介也没字幕，只会占满清单）")
    ap.add_argument("--deadline-seconds", type=float, default=None,
                    help=f"每日出刊路径的整体时间预算，超了就不再取字幕"
                         f"（默认 {DEADLINE_SECONDS:.0f}s；--resolve 不受它约束）")
    args = ap.parse_args()
    if args.deadline_seconds is not None:
        globals()["DEADLINE_SECONDS"] = args.deadline_seconds
    if args.include_shorts:
        globals()["INCLUDE_SHORTS"] = True

    try:
        with open(CONFIG_PATH, encoding="utf-8") as f:
            cfg = json.load(f)
    except (OSError, json.JSONDecodeError) as e:
        print(json.dumps({"error": f"读配置失败：{e}", "channels": []}, ensure_ascii=False))
        sys.exit(1)

    channels = cfg.get("youtube_channels") or []
    lookback = args.lookback_hours if args.lookback_hours is not None else cfg.get("lookbackHours")
    max_age = lookback if (lookback and lookback > 0) else None
    cutoff = (datetime.datetime.now(datetime.timezone.utc) - datetime.timedelta(hours=max_age)) if max_age else None

    cache = _load_cache()
    out = {
        "generatedAt": datetime.datetime.now().isoformat(timespec="seconds"),
        "lookbackHours": max_age,
        # 这几个字段要如实反映本次运行：--resolve 既不取字幕、也不受时间预算约束，
        # 照抄 DEADLINE_SECONDS / not no_transcript 会让读日志的人以为它受了约束。
        "mode": "resolve" if args.resolve else "fetch",
        "transcripts": (not args.no_transcript) and not args.resolve,
        "proxy": bool(os.environ.get("YOUTUBE_PROXY")),
        "deadlineSeconds": None if args.resolve else DEADLINE_SECONDS,
        "includeShorts": INCLUDE_SHORTS,
        "skippedShorts": 0,
        "channels": [],
        "errors": [],
    }

    for ch in channels:
        # youtube_channels[] 的第一项是纯文档块（只有 _comment/_how/… 这些下划线键，没有 name），
        # 它是说明不是频道——跳过，否则会多报一条「既没配 channel_id 也没配 handle/url」的假错误。
        if not ch.get("name"):
            continue
        if not ch.get("enabled", True):
            continue
        name = ch["name"]
        # 预算检查必须在 resolve 之前：resolve 自己就是一次最长 25s 的网络请求，
        # 放在它后面的话，6 个频道全卡在 resolve 上时这道闸完全不起作用。
        #
        # 但 --resolve 不套这道闸：它是人工核对配置用的命令，不在每日出刊的关键路径上，
        # 那个预算是为「别被 generate_brief 的 subprocess 超时杀掉」设的，与它无关。
        # 而且 --resolve 每个频道要两次真实请求（频道页 + feed），最容易撞闸 —— 一撞闸就会
        # 输出「未抓取」，用户很可能误读成「这个频道没配对」，恰好毁掉它唯一的用途。
        if not args.resolve and _past_deadline():
            out["errors"].append(
                f"{name}: 已超出 {DEADLINE_SECONDS:.0f}s 时间预算，本次**未抓取**（这是超时，"
                f"不是频道配置有问题）。今天这个频道会缺；想单独核对它请跑 --resolve。")
            continue
        cid, err = resolve_channel_id(ch, cache, refresh=args.resolve)
        if not cid:
            out["errors"].append(f"{name}: {err}")
            continue
        if args.resolve:
            # 只解析 channel_id 是不够的：handle 打错但恰好是另一个真实频道时，解析会静默成功。
            # 所以这里多花一次 feed 请求把频道真名取回来 —— `resolved_title` 正是用户用来
            # 核对「我配的是不是这个频道」的唯一依据（README / 部署指南 / sources.json 都这么教）。
            # 只在手动跑 --resolve 时发生，日常出刊路径不受影响。
            entry = {"name": name, "channel_id": cid, "videos": [],
                     "url": f"https://www.youtube.com/channel/{cid}"}
            try:
                # max_items=0：只要 feed 头部的频道名，不解析任何视频
                entry["resolved_title"] = parse_channel_feed(fetch(FEED_URL.format(cid=cid)), 0)[0]
            except Exception as e:                          # noqa: BLE001
                entry["resolved_title"] = ""
                out["errors"].append(
                    f"{name}: channel_id 解析到 {cid}，但取 feed 核对频道名失败 "
                    f"({type(e).__name__})，**无法确认这是不是你要的频道**")
            out["channels"].append(entry)
            continue

        try:
            xml = fetch(FEED_URL.format(cid=cid))
        except Exception as e:                              # noqa: BLE001 — 单频道失败不拖垮其它频道
            out["errors"].append(f"{name}: 取 feed 失败 {type(e).__name__}: {e}")
            continue

        resolved_title, videos, n_shorts = parse_channel_feed(xml, args.max, cutoff)
        out["skippedShorts"] += n_shorts
        if not videos:
            # 把「全是 Shorts 被滤掉了」和「真没更新」分开说，否则这个频道为什么空着无从排查
            if n_shorts:
                out["errors"].append(f"{name}: 窗口内只有 {n_shorts} 条 Shorts，已按默认设置滤掉"
                                     f"（要收 Shorts 加 --include-shorts）")
            else:
                out["errors"].append(f"{name}: 近 {max_age}h 内无更新（已跳过）" if max_age
                                     else f"{name}: 无内容")

        for v in videos:
            if args.no_transcript or not v.get("video_id") or _past_deadline():
                v["transcript"], v["transcript_status"] = "", "skipped"
                continue
            v["transcript"], v["transcript_status"] = fetch_transcript(v["video_id"])

        blocked = sum(1 for v in videos if v.get("transcript_status") == "blocked")
        if blocked:
            out["errors"].append(
                f"{name}: {blocked}/{len(videos)} 个视频的字幕被 YouTube 挡住（机房 IP 常被限流）；"
                f"这些条目只带标题+简介。设 YOUTUBE_PROXY=住宅代理 可解。")

        out["channels"].append({
            "name": name,
            "channel_id": cid,
            "resolved_title": resolved_title,               # 用它核对 handle 配得对不对
            "url": f"https://www.youtube.com/channel/{cid}",
            "videos": videos,
        })

    # 单一收口：所有 errors 在离开脚本前擦掉凭据（见 _scrub 的注释）
    out["errors"] = [_scrub(e) for e in out["errors"]]
    if args.resolve:
        _print_resolve_table(out, channels)
    out["elapsedSeconds"] = round(time.monotonic() - _STARTED, 1)
    out["hitDeadline"] = False if args.resolve else _past_deadline()
    _save_cache(cache)
    json.dump(out, sys.stdout, ensure_ascii=False, indent=2)
    print()


if __name__ == "__main__":
    main()
