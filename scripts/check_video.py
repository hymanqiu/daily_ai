#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
一手 AI 日报 · 视频质检（合成之后、上传 YouTube 之前，news-video.yml 自动跑）
══════════════════════════════════════════════════════════════════════════
日报改成自动发布后没人每天看片，这一步替作者看一遍，有问题才发邮件：

  错误（拦下 YouTube / Shorts 上传）：没有配音 / 成片文件，配音几乎无声，成片和配音时长对不上。
  警告（照常上传，只提醒）：
    · 没用上豆包播客大模型（回退成逐句合成，或 provider 不是预期的那个）、配音后处理失败 / 跳过；
    · 串音（男声串成女声）句子多，或有串音句重配失败；
    · 语速异常（字 / 秒不在正常范围）、配音中间有长段静音；
    · 缺画面、太多镜头退成标题卡、字幕没烧进去、片长异常、分镜表自带的 warnings；
    · 内容核对（OPENAI_API_KEY 在时）：模型对照日报原文看旁白，只报确定的问题——日报里没有的事实 / 数字 / 人名、
      和日报矛盾、句子残缺或乱码、出现第一人称「我」等。
    · 画面（2026-11-17 起，scripts/visual_qc.py，一遍解码）：黑屏（连续 0.3 秒以上全黑）、闪帧（单帧亮度突变 / 整帧发白）。
      「画面静止」（连续 3 秒完全不动）先只记在 qc.visual.notes 和 Step Summary 里、不进提醒——还没在真片上校准过，
      不想让作者每天收到误报。镜头之间是淡入淡出的，所以不查「切镜空帧」。
      另外每秒截一帧拼成检查表 output/video/<date>/qc/sheet_NN.jpg（随成片产物一起留，机器查不出的文字重叠 / 出界靠它看）。

配音之前 fix_narration.py 已经对照日报核过旁白、删掉了能删的句子（narration_fix.reviewed）→ 这里不再重复跑内容核对，
只把它删了哪几句（qc.fixed，✂️）、删不了留着的（警告）带进来。
结果写回分镜表 qc 字段、Step Summary；GITHUB_OUTPUT：qc_block=1（有错误）、qc_problems=<条数>。
有问题就给作者发一封邮件（AUTHOR_EMAIL，没设用 TO_EMAIL 第一个地址）。退出码恒为 0：拦不拦上传由工作流按 qc_block 决定。

用法：
  python scripts/check_video.py data/video_2026-10-24.json
  python scripts/check_video.py data/video_2026-10-24.json --no-llm --no-email    # 本地只跑技术检查
  python scripts/check_video.py data/video_2026-10-24.json --no-visual            # 不看画面（也可设 VIDEO_VISUAL_QC=0）
"""

import os
import re
import sys
import json
import html
import shutil
import argparse
import datetime
import subprocess
import usage_log  # 用量记账（token / 配音 / 邮件），见 usage_log.py

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE)
from brand import PRODUCT_ZH  # noqa: E402

DATA = os.environ.get("DAILY_AI_DATA_DIR") or os.path.join(ROOT, "data")
EXPECTED_PROVIDER = (os.environ.get("TTS_PROVIDER") or "doubao2").lower()   # 2026-10-27 起日播默认豆包 2.0
if EXPECTED_PROVIDER == "podcast":                  # build_video_audio 把 podcast 当 doubao_podcast 的别名
    EXPECTED_PROVIDER = "doubao_podcast"
CPS_RANGE = (3.0, 7.0)              # 豆包实测约 4.7 字 / 秒；出了这个范围多半是配音缺句或拖长
SILENCE_DB, SILENCE_SEC = -40, 4.0  # 配音中间超过 4 秒低于 -40 dB 算长静音（新闻间停顿只有 0.8 秒）
MEAN_DB_MIN = -45                   # 整条平均音量低于它 = 基本没声音
MULTI_VOICE = {"doubao_podcast"}   # 会串成另一位主持人的引擎（双人播客模型）；单人引擎不做「像女声」扫描
VOICE_FIXED_MAX = 3                 # 串音重配超过这么多句提醒听一下
CARD_MAX = 3                        # 素材镜头退成标题卡超过这么多
DUR_RANGE = (60, 15 * 60)
NON_BROLL = {"hook", "chapter", "outro", "take", "intro"}   # 这些本来就是卡片
VISUAL_QC = os.environ.get("VIDEO_VISUAL_QC", "1") != "0"   # 画面质检总开关
VISUAL_FREEZE_SEC = 3.0             # 连续这么久完全不动才记一笔（卡片有 5% 慢推、长截图滚到底只停 1 秒，正常都到不了）
VISUAL_MAX_ITEMS = 6                # 同一类问题最多列几条，剩下的只报数量


def _abs(p):
    return p if not p or os.path.isabs(p) else os.path.join(ROOT, p)


def _ffmpeg_stderr(args):
    if not shutil.which("ffmpeg"):
        return None
    try:
        return subprocess.run(["ffmpeg", "-hide_banner", "-nostats"] + args + ["-f", "null", "-"],
                              capture_output=True, text=True, timeout=300).stderr or ""
    except Exception:
        return None


def mean_volume(path):
    err = _ffmpeg_stderr(["-i", path, "-af", "volumedetect"])
    m = re.search(r"mean_volume:\s*(-?[\d.]+|-inf) dB", err or "")
    if not m:
        return None
    return float("-inf") if m.group(1) == "-inf" else float(m.group(1))


def long_silences(path, total=None):
    """配音中间的长静音 [(start, dur)]；开头 / 结尾那段不算。"""
    err = _ffmpeg_stderr(["-i", path, "-af", f"silencedetect=n={SILENCE_DB}dB:d={SILENCE_SEC}"])
    out = []
    for e, d in re.findall(r"silence_end: ([\d.]+) \| silence_duration: ([\d.]+)", err or ""):
        e, d = float(e), float(d)
        if e - d > 0.5 and (total is None or e < total - 0.5):
            out.append((round(e - d, 1), round(d, 1)))
    return out


def final_voice_spans(path):
    """成品配音里还剩的女声片段（重配之后再扫一遍整条，见 build_video_audio.switch_spans）。缺 numpy / ffmpeg → None。"""
    try:
        import build_video_audio as A
        frames = A.frame_pitches(A.decode_pcm(path))
        return A.switch_spans(frames, A.base_pitch(frames))
    except Exception:  # noqa: BLE001  检查不了就不报
        return None


def tech_checks(sl, probe=None, volume=mean_volume, silences=long_silences, exists=os.path.exists, voice_scan=final_voice_spans):
    """(errors, warnings)：都是给人看的中文句子。probe / volume / silences / exists 只给测试注入。"""
    if probe is None:
        import build_news_video as V
        probe = V.probe
    errors, warns = [], []
    audio, video = sl.get("audio") or {}, sl.get("video") or {}

    # 配音
    a_path = _abs(audio.get("file") or "")
    if not audio or not (a_path and exists(a_path)):
        errors.append("没有配音文件（第 ③ 步没出声音）")
    else:
        prov = (audio.get("provider") or "").lower()
        if audio.get("fallback"):
            warns.append(f"豆包播客大模型失败，回退成了 {prov or '别的引擎'} 逐句合成（{audio['fallback'][:120]}）——声音和语气会不一样")
        elif prov and prov != EXPECTED_PROVIDER:
            warns.append(f"配音引擎是 {prov}，不是预期的 {EXPECTED_PROVIDER}")
        if audio.get("polish_error"):
            warns.append(f"配音后处理（串音检查 / 新闻间停顿）失败：{audio['polish_error'][:120]}")
        if audio.get("polish_skipped"):
            warns.append(f"配音后处理跳过了（{audio['polish_skipped']}），串音没检查")
        if audio.get("voice_unfixed"):
            warns.append(f"第 {', '.join(map(str, audio['voice_unfixed']))} 句串了音色（像换了个人），重配也没成功，听一下")
        # 重配之后成品里还剩的女声（豆包播客大模型念英文词时常串成女声，10-26 的「OpenAI」）。只查播客大模型：
        # 单人引擎（doubao2 刘飞 2.0 等）没有第二位主持人可串，语调一扬就超过阈值——10-28 / 10-29 各 3 处、10-30 有 5 处，全是误报
        left = voice_scan(a_path) if voice_scan and prov in MULTI_VOICE else None
        if left:
            warns.append(f"配音里还有 {len(left)} 处像女声（" + "、".join(f"{a:.0f}s" for a, _, _ in left[:6]) + "），听一下")
        if len(audio.get("voice_fixed") or []) > VOICE_FIXED_MAX:
            warns.append(f"有 {len(audio['voice_fixed'])} 句串音后重配过（第 {', '.join(map(str, audio['voice_fixed']))} 句），听一下接缝")
        dur = float(audio.get("duration_sec") or 0)
        chars = int(sl.get("narration_chars") or sum(len(s.get("narration") or "") for s in sl.get("shots") or []))
        if dur and chars:
            cps = chars / dur
            if not CPS_RANGE[0] <= cps <= CPS_RANGE[1]:
                warns.append(f"语速异常：{chars} 字 / {dur:.0f} 秒 = {cps:.1f} 字每秒（正常 {CPS_RANGE[0]}~{CPS_RANGE[1]}），可能缺句或拖长")
        mv = volume(a_path)
        if mv is not None and mv < MEAN_DB_MIN:
            errors.append(f"配音几乎没有声音（平均音量 {mv} dB）")
        else:
            gaps = silences(a_path, dur or None)
            if gaps:
                warns.append("配音中间有长静音：" + "、".join(f"{int(s // 60)}:{int(s % 60):02d} 起 {d} 秒" for s, d in gaps[:5]))

    # 成片
    v_path = _abs(video.get("file") or "")
    if not (v_path and exists(v_path)):
        errors.append("没有成片 mp4（第 ④ 步没出片）")
    else:
        vd = probe(v_path) or float(video.get("duration_sec") or 0)
        ad = float(audio.get("duration_sec") or 0) + float(video.get("intro_sec") or 0)
        if vd and ad and abs(vd - ad) > 5:
            errors.append(f"成片 {vd:.0f} 秒，和配音 {ad:.0f} 秒对不上（画面和声音会错位）")
        if vd and not DUR_RANGE[0] <= vd <= DUR_RANGE[1]:
            warns.append(f"片长 {vd:.0f} 秒，不在正常范围（{DUR_RANGE[0]}~{DUR_RANGE[1]} 秒）")
        if video.get("missing_images"):
            warns.append(f"{video['missing_images']} 个镜头没有画面")
        if video.get("subtitles_burned") is False:
            warns.append("字幕没烧进画面（ffmpeg 没有 libass）")
    cards = [s.get("id") for s in sl.get("shots") or []
             if s.get("kind") not in NON_BROLL and s.get("image_kind") == "card"]
    if len(cards) > CARD_MAX:
        warns.append(f"{len(cards)} 个素材镜头没抓到网页 / 推文，退成了标题卡（镜头 {', '.join(map(str, cards))}）")
    for w in sl.get("warnings") or []:
        warns.append(f"分镜表提示：{w}")
    return errors, warns


# ─────────────────────────────────────────────────────────
# 画面（visual_qc.py）
# ─────────────────────────────────────────────────────────
def _clip_items(items, limit=VISUAL_MAX_ITEMS):
    return items[:limit] + ([f"……同类还有 {len(items) - limit} 处"] if len(items) > limit else [])


def visual_checks(sl, v_path, sheets=True, qc=None):
    """看一遍成片画面。返回 {"hard": [...], "notes": [...], "sheets": 张数, "dir": 检查表目录}：
    hard 进提醒（黑屏 / 闪帧）；notes 只记录（画面静止）。检查不了（没有 ffmpeg / 解码失败）→ notes 里说明一句，不抛错。
    镜头之间是淡入淡出（build_news_video.FADE），第一帧天然是黑的，所以不查切镜空帧；镜内的硬切点不用传：
    硬切是亮度台阶、不是单帧尖峰，闪帧检测不会误报。qc：visual_qc 模块的替身，只给测试注入。"""
    out = {"hard": [], "notes": [], "sheets": 0, "dir": ""}
    if not shutil.which("ffmpeg"):
        out["notes"].append("没有 ffmpeg，没看画面")
        return out
    try:
        if qc is None:
            import visual_qc as qc
        intro = float((sl.get("video") or {}).get("intro_sec") or 0)
        cuts = [intro + float(s["start"]) for s in sl.get("shots") or [] if s.get("start") is not None]
        hard, soft = qc.findings(qc.analyze(v_path, freeze_sec=VISUAL_FREEZE_SEC, with_content=False), cuts)
        out["hard"], out["notes"] = _clip_items(hard), _clip_items(soft)
        if sheets:
            out["dir"] = os.path.join(os.path.dirname(os.path.abspath(v_path)), "qc")
            os.makedirs(out["dir"], exist_ok=True)
            out["sheets"] = len(qc.make_sheets(v_path, out["dir"]))
    except Exception as e:  # noqa: BLE001  画面质检自己出问题不能拦住别的检查
        out["notes"].append(f"画面质检没跑完（{type(e).__name__}: {str(e)[-120:].strip()}）")
    return out


# ─────────────────────────────────────────────────────────
# 内容核对（模型对照日报看旁白）
# ─────────────────────────────────────────────────────────
def review_prompt(sl, digest):
    items = {it.get("url"): it for t in digest.get("themes") or [] if isinstance(t, dict)
             for it in t.get("items") or [] if isinstance(it, dict)}
    blocks = []
    for st in sl.get("stories") or []:
        it = items.get(st.get("url")) or {}
        narr = "".join(s.get("narration") or "" for s in sl.get("shots") or [] if s.get("story") == st.get("id"))
        blocks.append(f"## {st.get('id')}\n【日报原文】{it.get('title') or st.get('title')}：{it.get('summary') or ''}\n【视频旁白】{narr}")
    other = "".join(s.get("narration") or "" for s in sl.get("shots") or [] if not s.get("story"))
    return f"""你是新闻视频的终审编辑。下面每件事给出日报原文（已经人工 / 流水线核过的事实来源）和视频旁白。
只找**确定的**问题，宁缺毋滥：
1. 旁白里的事实、数字、日期、人名 / 公司 / 产品名在日报原文里找不到，或和原文矛盾；
2. 把「计划 / 据称 / 预计」说成了已经发生，或丢掉了原文里的关键限定，导致误导；
3. 句子残缺、乱码、重复、明显不通顺；
4. 主播用第一人称发表个人看法（「我觉得」「我们认为」），或主观站队的评论；「我们明天见」这类固定开场 / 收尾问候不算。
措辞不同但意思一致、合理的通俗解释、点明信息出处（「据某官方博客」「某网站介绍」「某人发推」）都不算问题。

{chr(10).join(blocks)}

## 开场 / 收尾旁白
{other}

只输出 JSON：{{"issues": [{{"story": "s1", "problem": "一句话说清问题", "quote": "旁白里出问题的原句"}}]}}；没有问题输出 {{"issues": []}}。"""


def content_review(sl, digest, llm=None):
    """返回警告句子列表；模型调用失败只返回一条说明，不算内容问题。"""
    import build_shotlist as BS
    llm = llm or BS.call_llm
    try:
        raw = llm(review_prompt(sl, digest), label="video-qc")
        issues = (BS.extract_json(raw) or {}).get("issues") or []
    except Exception as e:
        return [], f"内容核对没跑成（{type(e).__name__}: {str(e)[:120]}）"
    out = []
    for x in issues:
        if isinstance(x, dict) and x.get("problem"):
            q = f"——「{str(x.get('quote'))[:60]}」" if x.get("quote") else ""
            out.append(f"内容 {x.get('story') or ''}：{x['problem']}{q}".replace("内容 ：", "内容："))
    return out, ""


# ─────────────────────────────────────────────────────────
# 提醒
# ─────────────────────────────────────────────────────────
def render_email(sl, errors, warns, run_url, fixed=()):
    date = sl.get("date") or ""
    subject = (f"[视频有问题，已拦下上传] {PRODUCT_ZH} · {date}" if errors
               else f"[视频质检提醒] {PRODUCT_ZH} · {date} · {len(warns)} 处要看一眼")
    li = lambda xs, color: "".join(f'<li style="margin:4px 0;color:{color};">{html.escape(x)}</li>' for x in xs)
    body = f"""<!DOCTYPE html>
<html lang="zh"><head><meta charset="UTF-8"></head>
<body style="margin:0;background:#f7f4ee;padding:24px 12px;font-family:Arial,Helvetica,sans-serif;color:#14110f;">
  <table role="presentation" width="100%" cellpadding="0" cellspacing="0" style="max-width:600px;margin:0 auto;background:#ffffff;border:1px solid #d8d0c2;border-left:5px solid {'#c0392b' if errors else '#b8862f'};border-radius:12px;">
    <tr><td style="padding:26px 30px;font-size:14px;line-height:1.7;">
      <h1 style="font-family:Georgia,serif;font-size:20px;margin:0 0 10px;">{html.escape(date)} 的日播视频质检</h1>
      {'<p><b>错误（YouTube / Shorts 没有上传）：</b></p><ul style="padding-left:18px;">' + li(errors, '#c0392b') + '</ul>' if errors else ''}
      {'<p><b>要看一眼（已照常上传）：</b></p><ul style="padding-left:18px;">' + li(warns, '#33302b') + '</ul>' if warns else ''}
      {'<p><b>配音前已自动删掉（不用管，知道一下）：</b></p><ul style="padding-left:18px;">' + li(fixed, '#6f675c') + '</ul>' if fixed else ''}
      <p style="color:#6f675c;font-size:12px;">修好后到 Actions → 新闻视频 → Run workflow 填这一期的日期重跑；已经传过的 Shorts 不会重复上传。</p>
      <a href="{html.escape(run_url)}" style="display:inline-block;padding:10px 20px;background:#1c2b3a;color:#ffffff;font-weight:bold;text-decoration:none;border-radius:8px;">查看运行日志 &rarr;</a>
    </td></tr>
  </table>
</body></html>"""
    return subject, body


def send_email(subject, body):
    """质检提醒：先 Telegram、不行再邮件（notify_author.py）。"""
    import notify_author
    via = notify_author.send(subject, body, to=[notify_author.author_address()], label="check_video")
    print(f"✓ 质检提醒已发（{via}）：{subject}" if via else "质检提醒没发出去。", file=sys.stderr if not via else sys.stdout)
    return bool(via)


def _gh(name, text):
    p = os.environ.get(name)
    if p:
        with open(p, "a", encoding="utf-8") as f:
            f.write(text)


def main():
    ap = argparse.ArgumentParser(description="视频质检：技术检查 + 内容核对，有问题发邮件")
    ap.add_argument("path", help="data/video_<date>.json")
    ap.add_argument("--no-llm", action="store_true", help="不跑内容核对")
    ap.add_argument("--no-email", action="store_true", help="不发邮件，只打印")
    ap.add_argument("--no-visual", action="store_true", help="不看画面（黑屏 / 闪帧 / 检查表）")
    args = ap.parse_args()
    with open(args.path, encoding="utf-8") as f:
        sl = json.load(f)
    errors, warns = tech_checks(sl)
    visual = None
    v_path = _abs((sl.get("video") or {}).get("file") or "")
    if VISUAL_QC and not args.no_visual and v_path and os.path.exists(v_path):
        visual = visual_checks(sl, v_path)
        warns += [f"画面：{x}" for x in visual["hard"]]
    note = ""
    nf = sl.get("narration_fix") if isinstance(sl.get("narration_fix"), dict) else {}
    fixed = [(f"第 {d.get('shot')} 镜把「{str(d.get('sentence'))[:50]}」删成「{str(d['now'])[:50]}」——{d.get('why')}" if d.get("now")
              else f"第 {d.get('shot')} 镜删了「{str(d.get('sentence'))[:50]}」——{d.get('why')}") for d in nf.get("dropped") or []]
    warns += [f"配音前核对：{k}" for k in nf.get("kept") or []]
    if nf.get("reviewed"):
        pass                       # 配音前已经对照日报核过旁白（fix_narration.py），之后旁白没变，不再花一次模型
    elif not args.no_llm and os.environ.get("OPENAI_API_KEY"):
        dp = os.path.join(DATA, f"digest_{sl.get('date', '')}.json")
        digest = json.load(open(dp, encoding="utf-8")) if os.path.exists(dp) else {}
        found, note = content_review(sl, digest)
        warns += found
    sl["qc"] = {"checked_at": datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds"),
                "errors": errors, "warnings": warns, **({"fixed": fixed} if fixed else {}), **({"note": note} if note else {}),
                **({"visual": {"notes": visual["notes"], "sheets": visual["sheets"]}} if visual else {})}
    with open(args.path, "w", encoding="utf-8") as f:
        json.dump(sl, f, ensure_ascii=False, indent=2)

    lines = ([f"❌ {x}" for x in errors] + [f"⚠️ {x}" for x in warns] + [f"✂️ {x}" for x in fixed]
             + ([f"ℹ️ {note}"] if note else [])
             + [f"👁 画面（只记录，不进提醒）：{x}" for x in (visual or {}).get("notes") or []]
             + ([f"🖼 逐秒截图检查表 {visual['sheets']} 张（在成片产物的 qc/ 里）"] if visual and visual["sheets"] else []))
    print("视频质检：" + ("全部通过 ✓" if not (errors or warns) else f"{len(errors)} 个错误、{len(warns)} 处警告"))
    for x in lines:
        print("  " + x)
    _gh("GITHUB_STEP_SUMMARY", "### 视频质检\n" + ("\n".join(f"- {x}" for x in lines) or "- 全部通过 ✓") + "\n")
    _gh("GITHUB_OUTPUT", f"qc_block={'1' if errors else '0'}\nqc_problems={len(errors) + len(warns)}\n")
    if (errors or warns) and not args.no_email:
        server, repo, run = (os.environ.get(k, "") for k in ("GITHUB_SERVER_URL", "GITHUB_REPOSITORY", "GITHUB_RUN_ID"))
        run_url = f"{server or 'https://github.com'}/{repo}/actions/runs/{run}" if repo and run else "https://github.com"
        send_email(*render_email(sl, errors, warns, run_url, fixed))


if __name__ == "__main__":
    main()
