#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
财经视频 · 主流程：分镜表 → 时间轴（配音 / 字幕）→ 规范校验 → Remotion 渲染
══════════════════════════════════════════════════════════════════════════
AI 直接写代码出画面，不经过剪辑软件：一期视频 = 一份分镜表 data/finvideo/<slug>/storyboard.json，
每个场景选一块积木（video_fx/src/fin/）、填它的数据，画面由 Remotion 逐帧算出来。

  目录     data/finvideo/<slug>/storyboard.json     分镜表（入库）
           data/finvideo/<slug>/data/*.json         数据信封（scripts/fin_data.py 取的，带来源和日期；入库）
           output/finvideo/<slug>/                  工程目录（不入库）：narration.mp3、bgm.mp3、footage/、props.json、<slug>.mp4、qc/
  timeline 逐场景配音（scripts/tts.py，TTS_PROVIDER 选引擎）→ 场景时长 = 配音时长 + 气口；按标点切字幕并配时间。
           没配引擎或 --voice off：按语速估时长，只出字幕、不出人声（试片用）。
  lint     审美手册里的硬性标准，过不了就不渲染：
             · 配色：分镜表里不许出现任何颜色值（颜色只在 video_fx/src/fin/theme.ts：黑 / 金 / 红）
             · 特效：不许出现震屏 / 闪白 / 故障风之类的字段
             · 节奏：每个画面 ≤ 6.5 秒（lineChart 带 focus、globeZoom、barRace 自带一次画面变化，放宽到 9 秒），不短于 2 秒
             · 来源：图表 / 关系 / 时间线 / 引语必须带来源；来源必须有日期，或如实标「未取得」
             · 实拍：同一个镜头全片只用一次
             · 文字：字幕 / 标题不超出版心
           警告（不拦）：实拍占比不到一半、数据「未取得」、来源只看过搜索摘要没打开原始页面、连续两个场景用同一块积木、
                         全片（8 个场景以上）用的积木不到 5 种。
  render   把数据引用（{"$data": "nvda_price", "pick": "points"}）换成真数据，写 props.json，调 Remotion 出 mp4（音轨一起合好）。

用法：
  python scripts/fin_video.py timeline data/finvideo/<slug>/storyboard.json            # 配音 + 时间轴（写回分镜表）
  python scripts/fin_video.py timeline data/finvideo/<slug>/storyboard.json --voice off
  python scripts/fin_video.py lint data/finvideo/<slug>/storyboard.json
  python scripts/fin_video.py render data/finvideo/<slug>/storyboard.json --scale 1 --only s03,s04
  python scripts/fin_video.py all data/finvideo/<slug>/storyboard.json                 # timeline → lint → render
  --out 指定成片路径（默认 output/finvideo/<slug>/<slug>.mp4；--only 试渲时文件名带 _part）。
环境变量：FIN_OUTPUT_DIR（默认 output/finvideo）、FIN_BROWSER（无头浏览器路径；默认让 Remotion 自己找）、
         FIN_BGM（配乐文件，默认 assets/bgm 下第一个 mp3；设 0 不加）、FIN_CPS（估时长用的语速，默认 4.7 字 / 秒）。
"""

import os
import re
import sys
import json
import glob
import math
import shutil
import argparse
import subprocess

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
FX_DIR = os.path.join(ROOT, "video_fx")
OUT_BASE = os.path.abspath(os.environ.get("FIN_OUTPUT_DIR") or os.path.join(ROOT, "output", "finvideo"))
FPS = 30
CPS = float(os.environ.get("FIN_CPS") or 4.7)          # 豆包解说男声实测约 4.7 字 / 秒
GAP = 0.35                                              # 每个场景配音后的气口（秒）
MIN_SCENE, MAX_SCENE, MAX_SCENE_BEAT = 2.0, 6.5, 9.0
# 渲染并发：Remotion 默认只用一半的核。Actions 的运行机上 218 秒的片子渲了 26 分钟（2026-11-25），所以默认用满全部核。
RENDER_CONCURRENCY = os.environ.get("FIN_RENDER_CONCURRENCY", "100%")
RENDER_CRF = os.environ.get("FIN_RENDER_CRF", "18")
GEN_WORKERS = 4                                         # AI 画面同时生成几张
GEN_CREDIT = "AI 生成示意"                               # 和 gen_visual.CREDIT 一致（测试会比对）
GEN_SUBJECT_MAX = 120
GEN_DIM = 0.72                                          # AI 画面垫底时的亮度（实拍默认 0.34）
GEN_MAX_SHARE = 0.4                                     # AI 生成的画面最多占全片这么多时长（超了给警告）
IDEAL = (4.0, 6.0)
CAPTION_MAX_W = 1700                                    # 字幕一行的最大宽度（设计稿像素，46px 字 + 2px 字距）
MISSING = "未取得"

# 积木规则表：必填字段、是否必须带来源、是否自带一次画面变化、文字预算（字段 → 最多几个全宽字）
BLOCKS = {
    "title":         {"need": ["lines"], "source": False, "text": {"lines[]": 12, "eyebrow": 16, "sub": 34}},
    "bigNumber":     {"need": ["label", "value"], "source": True, "text": {"label": 26, "note": 40}},
    "lineChart":     {"need": ["title", "points"], "source": True, "beat": lambda p: bool(p.get("focus")), "text": {"title": 26, "markers[].label": 12}},
    "barRace":       {"need": ["title", "frames"], "source": True, "beat": lambda p: True, "text": {"title": 26}},
    "barCompare":    {"need": ["title", "items"], "source": True, "text": {"title": 26, "items[].label": 8, "items[].sub": 16}},
    "relationGraph": {"need": ["title", "nodes", "edges"], "source": True, "text": {"title": 26, "nodes[].label": 9, "edges[].label": 12}},
    "moneyFlow":     {"need": ["title", "nodes", "links"], "source": True, "text": {"title": 26, "nodes[].label": 9}},
    "globeZoom":     {"need": ["title", "to"], "source": False, "beat": lambda p: True, "text": {"title": 26}},
    "timeline":      {"need": ["title", "items"], "source": True, "text": {"title": 26, "items[].label": 22, "items[].sub": 30}},
    "quote":         {"need": ["text", "who"], "source": True, "text": {"text": 60}},
    "footage":       {"need": ["headline"], "source": False, "footage": True, "text": {"headline": 22, "sub": 34}},
    "outro":         {"need": ["title"], "source": False, "text": {"title": 16, "points[]": 26}},
    "points":        {"need": ["title", "points"], "source": False, "text": {"title": 16, "points[]": 22}},
}
FORBIDDEN_KEYS = {"shake", "flash", "glitch", "strobe", "whiteflash", "transition", "rgbsplit", "zoomblur"}
COLOR_RE = re.compile(r"#[0-9a-fA-F]{3,8}\b|rgba?\(|hsla?\(")


# ─────────────────────────────────────────────────────────
# 读写 / 路径
# ─────────────────────────────────────────────────────────
def load(path):
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def save(path, obj):
    with open(path, "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, indent=1)
        f.write("\n")


def work_dir(sb):
    d = os.path.join(OUT_BASE, sb["meta"]["slug"])
    os.makedirs(d, exist_ok=True)
    return d


def text_w(s, size=46, spacing=2):
    """和 video_fx/src/fin/primitives.tsx 的 textW 同一个估法：全宽字 = 字号，拉丁 / 数字 ≈ 0.56em。"""
    s = s.replace("**", "")
    return sum((size if ord(ch) >= 0x2E80 else size * 0.3 if ch == " " else size * 0.56) + spacing for ch in s)


def full_width_len(s):
    return sum(1 if ord(ch) >= 0x2E80 else 0.56 for ch in str(s).replace("**", ""))


# ─────────────────────────────────────────────────────────
# 时间轴：配音 → 场景时长 → 字幕
# ─────────────────────────────────────────────────────────
def spoken(text):
    return (text or "").replace("**", "").strip()


def _number_beats(num, is_year):
    """一个数字念出来大约几拍：年份逐位念；其它按「几百几十几」念（非零位 + 位名 + 中间的零）。"""
    if is_year:
        return len(num)
    nz = sum(1 for d in num if d != "0")
    inner_zero = 1 if "0" in num.strip("0") else 0
    return max(1, nz + nz - (1 if num[-1] != "0" else 0) + inner_zero)


def estimate_sec(text):
    """没有配音时按语速估时长：中文一字一拍；英文单词约每 2.5 个字母一拍（OpenAI ≈ 2.4 拍）；数字按中文读法算。"""
    t = re.sub(r"[\s，。？！；：、,.?!;:「」“”《》（）()…—-]", " ", spoken(text))
    n = (len(re.findall(r"[\u2e80-\uffff]", t)) + sum(max(1.0, len(w) / 2.5) for w in re.findall(r"[A-Za-z]+", t))
         + sum(_number_beats(m.group(1), bool(m.group(2)) and len(m.group(1)) == 4) for m in re.finditer(r"(\d+)(\s*年)?", t)))
    pauses = len(re.findall(r"[，。？！；：,?!;:]", spoken(text)))
    return n / CPS + pauses * 0.12


def _bare_len(s):
    """不算标点的字数（判断一句字幕是不是太短）。"""
    return full_width_len(re.sub(r"[，。？！；：、,.?!;:]", "", s))


def split_cues(text, dur, lead=0.08):
    """按标点切成一句一句，时间按字数比例分；太短的并到前一句。text 里的 **词** 标记原样保留（字幕里标金）。"""
    parts = [p.strip() for p in re.split(r"(?<=[，。？！；：,?!;:])", (text or "").strip()) if p.strip()]
    merged = []
    for p in parts:
        prev_done = bool(merged) and merged[-1][-1] in "。？！?!" and _bare_len(merged[-1]) >= 4   # 上一句已经说完：短句另起，不往回并
        if merged and not prev_done and (_bare_len(p) < 4 or _bare_len(merged[-1]) < 4):
            merged[-1] += p
        else:
            merged.append(p)
    weights = [max(1.0, full_width_len(p)) for p in merged]
    total = sum(weights) or 1.0
    cues, t = [], lead
    span = max(0.2, dur - lead)
    for p, w in zip(merged, weights):
        d = span * w / total
        cues.append({"t": round(t, 3), "d": round(d, 3), "text": re.sub(r"[，。；：,;:]$", "", p)})
        t += d
    return cues


def ffprobe_dur(path):
    r = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", path],
                       capture_output=True, text=True)
    return float(r.stdout.strip() or 0)


def synth_scene(text, out_path):
    """调仓库统一的 TTS 接口；返回时长（秒）。"""
    sys.path.insert(0, HERE)
    import tts                                            # noqa: E402  延迟导入：--voice off 时不需要它
    info = tts.synthesize(spoken(text), out_path)
    return float(info.get("duration_sec") or ffprobe_dur(out_path))


def build_timeline(sb, voice="auto", synth=synth_scene, log=print):
    """写回每个场景的 dur / cues；有人声时把逐场景音频按场景时长对齐、拼成 narration.mp3。返回是否出了人声。"""
    wd = work_dir(sb)
    use_voice = voice == "on" or (voice == "auto" and bool(os.environ.get("TTS_PROVIDER")))
    clips = []
    for s in sb["scenes"]:
        text = s.get("narration") or ""
        if not text:
            s["dur"] = float(s.get("dur") or 4.0)
            s["cues"] = []
            clips.append(None)
            continue
        if use_voice:
            clip = os.path.join(wd, "voice", f"{s['id']}.mp3")
            os.makedirs(os.path.dirname(clip), exist_ok=True)
            speech = synth(text, clip)
            clips.append(clip)
        else:
            speech = estimate_sec(text)
            clips.append(None)
        s["dur"] = round(max(MIN_SCENE, speech + GAP, float(s.get("minDur") or 0)), 2)
        s["cues"] = split_cues(text, speech)
    audio = sb.setdefault("audio", {})
    if use_voice:
        concat_voice(sb, clips, os.path.join(wd, "narration.mp3"))
        audio["narration"] = "narration.mp3"
    else:
        audio.pop("narration", None)
        log("[fin_video] 没有配音引擎（TTS_PROVIDER 未设或 --voice off）：时长按语速估算，只出字幕、不出人声")
    return use_voice


def concat_voice(sb, clips, out):
    """每个场景的配音补静音到场景时长再首尾相接，保证画面和声音逐场景对齐。"""
    wd = os.path.dirname(out)
    parts = []
    for s, clip in zip(sb["scenes"], clips):
        p = os.path.join(wd, "voice", f"{s['id']}.wav")
        os.makedirs(os.path.dirname(p), exist_ok=True)
        dur = round(s["dur"] * FPS) / FPS
        src = ["-i", clip] if clip else ["-f", "lavfi", "-i", "anullsrc=r=44100:cl=mono"]
        subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", *src, "-af", "apad", "-t", f"{dur:.4f}",
                        "-ar", "44100", "-ac", "1", p], check=True)
        parts.append(p)
    lst = os.path.join(wd, "voice", "concat.txt")
    with open(lst, "w", encoding="utf-8") as f:
        f.writelines(f"file '{p}'\n" for p in parts)
    subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", "-f", "concat", "-safe", "0", "-i", lst,
                    "-c:a", "libmp3lame", "-b:a", "160k", out], check=True)


# ─────────────────────────────────────────────────────────
# 数据引用
# ─────────────────────────────────────────────────────────
def resolve_data(sb, sb_path):
    """把 props 里的 {"$data": id, "pick": 字段} 换成数据信封里的真数据；场景没写来源时用信封的来源。返回新分镜表（不改原件）。"""
    data_dir = os.path.join(os.path.dirname(os.path.abspath(sb_path)), "data")
    cache = {}

    def env(id_):
        if id_ not in cache:
            cache[id_] = load(os.path.join(data_dir, id_ + ".json"))
        return cache[id_]

    def walk(node, scene):
        if isinstance(node, dict):
            if "$data" in node:
                e = env(node["$data"])
                if scene.get("source") is None:
                    scene["source"] = {**e["source"], "verification": e.get("verification")}
                val = e.get(node.get("pick") or "points")
                if node.get("from"):                     # 只取某个时间点之后的数据
                    val = [x for x in val if x["t"] >= node["from"]]
                return val
            return {k: walk(v, scene) for k, v in node.items()}
        if isinstance(node, list):
            return [walk(v, scene) for v in node]
        return node

    out = json.loads(json.dumps(sb))
    for s in out["scenes"]:
        s["props"] = walk(s.get("props") or {}, s)
    return out


def resolve_footage(sb, gen=None, log=print):
    """footage.shotId → 素材库里的文件 / 出处（output/finvideo/<slug>/footage/library.json，scripts/fin_footage.py 维护）。
    footage.gen = {"subject", "kind"?} → AI 生成的示意画面（scripts/gen_visual.py；同一段描述只生成一次）：生成出来就填上 src，
    署名固定为「AI 生成示意」、记 ai = true；生成不出来（没密钥 / 接口报错）就把这个场景的 footage 去掉，照旧用代码画的暗纹底。"""
    wd = work_dir(sb)
    lib_path = os.path.join(wd, "footage", "library.json")
    shots = {s["id"]: s for s in (load(lib_path).get("shots") or [])} if os.path.exists(lib_path) else {}
    # AI 画面先并行生成好（一张二十来秒，一期十来张；一张张来要三四分钟），下面再逐个场景填
    todo = [s for s in sb["scenes"] if (s.get("footage") or {}).get("gen") and not s["footage"].get("src") and not s["footage"].get("shotId")]
    made = {}
    if todo:
        import gen_visual as GV
        from concurrent.futures import ThreadPoolExecutor

        def one(s):
            g = s["footage"]["gen"]
            try:
                return s["id"], (gen or GV.generate)(g.get("subject"), os.path.join(wd, "footage", "gen"), g.get("kind") or "image", log=log)
            except ValueError:
                raise
            except Exception as e:  # noqa: BLE001  一张出问题不拖累别的
                log(f"  [AI 画面] 场景 {s['id']} 生成出错（{str(e)[:120]}）")
                return s["id"], None
        with ThreadPoolExecutor(max_workers=GEN_WORKERS) as pool:
            made = dict(pool.map(one, todo))
    for s in sb["scenes"]:
        f = s.get("footage")
        if f and f.get("gen") and not f.get("src") and not f.get("shotId"):
            import gen_visual as GV
            r = made.get(s["id"])
            if not r:
                log(f"  [AI 画面] 场景 {s['id']} 没有生成出画面 → 用暗纹底")
                if BLOCKS.get(s.get("block"), {}).get("footage"):
                    raise SystemExit(f"场景 {s['id']}：footage 积木的 AI 画面没生成出来（换一块积木，或先把画面生成好）")
                s["footage"] = None
                continue
            f.update(src=os.path.relpath(r["file"], wd), credit=GV.CREDIT, ai=True)
            f.setdefault("dim", GEN_DIM)            # 生成的画面本来就是暗调，按实拍那样压到三成多就看不见了
        if f and f.get("shotId") and not f.get("src"):
            shot = shots.get(f["shotId"])
            if not shot:
                raise SystemExit(f"场景 {s['id']}：素材库里没有镜头 {f['shotId']}")
            f["src"] = shot["file"]
            f.setdefault("credit", shot.get("credit") or "")
    return sb


# ─────────────────────────────────────────────────────────
# 规范校验（审美手册的硬性标准）
# ─────────────────────────────────────────────────────────
def _texts(props, spec):
    """按 'items[].label' 这种路径取出文字。"""
    path = spec.split(".")

    def go(node, i):
        if node is None:
            return []
        if i == len(path):
            return [node] if isinstance(node, str) else []
        key = path[i]
        if key.endswith("[]"):
            arr = node.get(key[:-2]) if isinstance(node, dict) else None
            return [t for x in (arr or []) for t in go(x, i + 1)]
        return go(node.get(key) if isinstance(node, dict) else None, i + 1)
    return go(props, 0)


def _walk_keys(node):
    if isinstance(node, dict):
        for k, v in node.items():
            yield k, v
            yield from _walk_keys(v)
    elif isinstance(node, list):
        for v in node:
            yield from _walk_keys(v)


def lint(sb):
    """返回 (errors, warnings)。sb 要先过 resolve_data（来源已经补齐）。"""
    errors, warnings = [], []
    seen_shots, total, with_footage, ai_sec, prev_block = {}, 0.0, 0.0, 0.0, None
    for s in sb.get("scenes") or []:
        sid, block, props = s.get("id", "?"), s.get("block"), s.get("props") or {}
        rule = BLOCKS.get(block)
        if not rule:
            errors.append(f"{sid}：未知积木 {block!r}（可用：{', '.join(BLOCKS)}）")
            continue
        for k in rule["need"]:
            if props.get(k) in (None, "", []):
                errors.append(f"{sid}：{block} 缺必填字段 {k}")
        # 配色 / 特效
        for k, v in _walk_keys({"props": props, "kicker": s.get("kicker")}):
            if k.lower() in FORBIDDEN_KEYS:
                errors.append(f"{sid}：出现禁用特效字段 {k!r}（手册：不用震屏 / 闪白 / 故障风）")
            if isinstance(v, str) and COLOR_RE.search(v):
                errors.append(f"{sid}：分镜表里不许写颜色（{v[:24]!r}）；颜色只在 theme.ts，用 tone: gold / red / grey")
        # 节奏
        dur = float(s.get("dur") or 0)
        beat = rule.get("beat")
        cap = MAX_SCENE_BEAT if beat and beat(props) else MAX_SCENE
        if dur > cap:
            errors.append(f"{sid}：这个画面 {dur:.1f} 秒，超过 {cap:g} 秒不切换（把旁白拆成两个场景）")
        elif dur < MIN_SCENE:
            errors.append(f"{sid}：这个画面只有 {dur:.1f} 秒，短于 {MIN_SCENE:g} 秒")
        elif not (IDEAL[0] - 1.0 <= dur <= cap):
            warnings.append(f"{sid}：{dur:.1f} 秒，偏离 4～6 秒的节奏")
        # 来源
        src = s.get("source")
        if rule["source"]:
            if not src or not src.get("name"):
                errors.append(f"{sid}：{block} 必须带数据来源（source.name + asOf；查不到就写 status: {MISSING}）")
            elif src.get("status") == MISSING:
                warnings.append(f"{sid}：数据{MISSING}（{src['name']}）——画面上会如实标出")
            else:
                if not src.get("asOf"):
                    errors.append(f"{sid}：来源没有日期（source.asOf）")
                if src.get("verification") not in ("api", "primary-page"):
                    warnings.append(f"{sid}：来源只到「{src.get('verification') or '未注明'}」级别，发布前要打开原始页面核对（{src.get('url') or src['name']}）")
        # 数据里的空值 / 未取得
        if block in ("lineChart",) and len(props.get("points") or []) < 2 and (src or {}).get("status") != MISSING:
            errors.append(f"{sid}：lineChart 的数据不足两个点")
        # 实拍：同一个镜头只用一次
        f = s.get("footage")
        if rule.get("footage") and not (f and (f.get("src") or f.get("shotId") or f.get("gen"))):
            errors.append(f"{sid}：footage 积木必须指定实拍镜头")
        is_ai = bool(f and (f.get("gen") or f.get("ai")))
        if is_ai:                                           # AI 生成的示意画面：必须署名、只写主体、不算实拍
            g = f.get("gen") or {}
            if f.get("gen") is not None:
                subject = " ".join(str(g.get("subject") or "").split())
                if not subject:
                    errors.append(f"{sid}：footage.gen 要写 subject（画面主体）")
                elif len(subject) > GEN_SUBJECT_MAX:
                    errors.append(f"{sid}：footage.gen.subject 太长（{len(subject)} 字 > {GEN_SUBJECT_MAX}）：只写画面主体，不写情节")
                if g.get("kind") not in (None, "image", "video"):
                    errors.append(f"{sid}：footage.gen.kind 只能是 image 或 video")
            if f.get("src") and GEN_CREDIT not in (f.get("credit") or ""):
                errors.append(f"{sid}：AI 生成的画面必须署「{GEN_CREDIT}」")
            if block == "quote":
                errors.append(f"{sid}：引语下面不垫 AI 生成的画面（容易被当成说话人的现场）")
            ai_sec += dur
        if f and (f.get("src") or f.get("shotId") or f.get("gen")):
            key = f.get("shotId") or (f.get("src"), f.get("startSec") or 0) if not f.get("gen") else ("gen", " ".join(str((f.get("gen") or {}).get("subject") or "").split()))
            if key in seen_shots:
                errors.append(f"{sid}：镜头 {key} 已经在 {seen_shots[key]} 用过（同一个镜头全片只用一次）")
            seen_shots[key] = sid
            if not is_ai:
                with_footage += dur
        total += dur
        # 文字预算
        for path, limit in (rule.get("text") or {}).items():
            for t in _texts(props, path):
                longest = max(full_width_len(line) for line in t.split("\n"))
                if longest > limit:
                    errors.append(f"{sid}：{path} 太长（{longest:.0f} 字 > {limit}）：{t[:20]}…")
        for c in s.get("cues") or []:
            if text_w(c["text"]) > CAPTION_MAX_W:
                errors.append(f"{sid}：字幕超出版心：{c['text'][:18]}…（把这句旁白用逗号断开）")
            if c["t"] + c["d"] > dur + 0.05:
                errors.append(f"{sid}：字幕时间超出场景（{c['text'][:12]}…）")
        if block == prev_block and block not in ("relationGraph", "footage"):
            warnings.append(f"{sid}：和上一个场景用了同一块积木 {block}，画面容易重复")
        prev_block = block
    kinds = {s.get("block") for s in sb.get("scenes") or []}
    if len(sb.get("scenes") or []) >= 8 and len(kinds) < 5:
        warnings.append(f"全片只用了 {len(kinds)} 种积木（手册：至少 5 种，画面才不重样）")
    if total and ai_sec / total > GEN_MAX_SHARE:
        warnings.append(f"AI 生成的画面占 {ai_sec / total:.0%}，超过 {GEN_MAX_SHARE:.0%}（它只是找不到实拍时的补位，多了全片就假）")
    if total and with_footage / total < 0.5:
        warnings.append(f"实拍画面占比 {with_footage / total:.0%}，不到一半（手册：一半以上用真实新闻 / 发布会 / 工厂实拍）")
    return errors, warnings


# ─────────────────────────────────────────────────────────
# 渲染
# ─────────────────────────────────────────────────────────
def find_browser():
    b = os.environ.get("FIN_BROWSER")
    if b:
        return b
    for p in ("/opt/pw-browsers/chromium_headless_shell",):
        if os.path.exists(p):
            return p
    return None


def pick_bgm():
    v = os.environ.get("FIN_BGM")
    if v == "0":
        return None
    if v:
        return v
    files = sorted(glob.glob(os.path.join(ROOT, "assets", "bgm", "*.mp3")))
    return files[0] if files else None


def render(sb, sb_path, scale=1.0, only=None, out=None, run=subprocess.run):
    wd = work_dir(sb)
    full = resolve_footage(resolve_data(sb, sb_path))
    if only:
        full["scenes"] = [s for s in full["scenes"] if s["id"] in only]
        full.get("audio", {}).pop("narration", None)     # 抽场景试渲时人声对不上，去掉
    # Remotion 会把 --public-dir 整个复制进渲染包：只放这次用得到的文件（配音、配乐、用到的镜头），别把成片和素材原片也带进去
    pub = os.path.join(wd, "public")
    shutil.rmtree(pub, ignore_errors=True)
    os.makedirs(pub)
    bgm = pick_bgm()
    if bgm and not only:
        shutil.copyfile(bgm, os.path.join(pub, "bgm.mp3"))
        full.setdefault("audio", {})["bgm"] = "bgm.mp3"
    used = [(full.get("audio") or {}).get("narration")] + [(s.get("footage") or {}).get("src") for s in full["scenes"]]
    for rel in filter(None, used):
        src = os.path.join(wd, rel)
        if not os.path.exists(src):
            raise SystemExit(f"找不到素材文件：{src}")
        os.makedirs(os.path.dirname(os.path.join(pub, rel)), exist_ok=True)
        shutil.copyfile(src, os.path.join(pub, rel))
    props = os.path.join(wd, "props.json")
    save(props, {"storyboard": full})
    out = out or os.path.join(wd, (sb["meta"]["slug"] + ("_part" if only else "")) + ".mp4")
    cmd = ["npx", "--no-install", "remotion", "render", "src/fin/index.tsx", "FinVideo", out, f"--props={props}",
           f"--public-dir={pub}", "--codec=h264", "--pixel-format=yuv420p", f"--crf={RENDER_CRF}", f"--scale={scale:g}", "--log=error"]
    if RENDER_CONCURRENCY:
        cmd.append(f"--concurrency={RENDER_CONCURRENCY}")
    browser = find_browser()
    if browser:
        cmd.append(f"--browser-executable={browser}")
    r = run(cmd, cwd=FX_DIR)
    if r.returncode != 0:
        raise SystemExit("Remotion 渲染失败")
    return out


def total_sec(sb):
    return sum(max(1, round(float(s["dur"]) * FPS)) for s in sb["scenes"]) / FPS


def report(errors, warnings):
    for w in warnings:
        print(f"  ⚠ {w}")
    for e in errors:
        print(f"  ✗ {e}")
    print(f"[fin_video] 规范校验：{len(errors)} 个错误，{len(warnings)} 个警告")


def main(argv=None):
    ap = argparse.ArgumentParser(description="财经视频：时间轴 / 规范校验 / 渲染")
    ap.add_argument("cmd", choices=["timeline", "lint", "render", "all"])
    ap.add_argument("storyboard")
    ap.add_argument("--voice", choices=["auto", "on", "off"], default="auto")
    ap.add_argument("--scale", type=float, default=1.0, help="1 = 1920×1080；1.3334 ≈ 2560×1440")
    ap.add_argument("--only", help="只渲染这些场景（逗号分隔的 id），试片用")
    ap.add_argument("--out")
    a = ap.parse_args(argv)
    sb = load(a.storyboard)
    if a.cmd in ("timeline", "all"):
        build_timeline(sb, a.voice)
        save(a.storyboard, sb)
        print(f"[fin_video] 时间轴：{len(sb['scenes'])} 个场景，共 {total_sec(sb):.1f} 秒")
    if a.cmd in ("lint", "all", "render"):
        errors, warnings = lint(resolve_data(sb, a.storyboard))
        report(errors, warnings)
        if errors:
            return 1
    if a.cmd in ("render", "all"):
        out = render(sb, a.storyboard, a.scale, set(a.only.split(",")) if a.only else None, a.out)
        print(f"[fin_video] 成片：{out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
