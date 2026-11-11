#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
配音前修旁白（news-video.yml 第 ① 步之后、配音之前）：先查、能修的直接修，再去配音 / 合成 / 上传
══════════════════════════════════════════════════════════════════════════
以前内容核对在成片合成之后才跑（check_video.py），查出问题只能发提醒——视频已经照常上传了。
旁白是纯文字，配音之前改一句几乎不花钱，所以把「看稿」挪到这里，查到就删句：

  1. 代码标的「疑似复述」（build_shotlist.restated_sentences：没有新事实、用词大半是前面说过的）
     → 交给模型确认「删掉不丢信息」才删（代码规则约八成准，剩下的是用中文讲了个新事实，不让它误删）；
  2. 模型对照日报原文看旁白（和成片质检同一份 prompt）：事实 / 数字和原文对不上、把计划说成已发生、
     句子残缺、第一人称 → 删掉出问题的那一句；**只是其中一截有问题时，只删那一截**（2026-11-11 起）：
     模型给出「删掉问题部分后的句子」fix，代码核对它确实只是从原句里删字（逐字是原句的子序列、没加没改一个字）
     才用它换掉原句，核对不过就照旧删整句。11-10 的「据 Artificial Analysis 发布的信息，新版每百万输入词元收费 8 美元……」
     只有出处说错了（价格是 Anthropic 公布的、和日报一致），删整句把这件事的价格也删没了，那一镜只剩一句术语解释。

只删不写：删一句（或删掉一截）不会引入新错误，重写可能会。删不了的照旧留着、成片质检里提醒：
  · 那句是这一镜唯一的一句（删了这镜没声音），或是 hook / 章节镜头的第一句（开场 / 过渡语）；
  · 模型这次报的内容问题超过 MAX_CONTENT_DROPS 条（多半是它自己看走眼，别把稿子删空）；
  · 作者在编辑台改过的稿（edited）：作者的字不动，只提醒。
没有 OPENAI_API_KEY / 模型调用失败 → 什么都不删（复述只提醒，和以前一样），不拦后面的步骤。

结果写进分镜表 narration_fix：{checked_at, reviewed, dropped: [{shot, sentence, why[, now]}], kept: [给人看的句子], note}
（now = 删掉一截后留下的句子；没有 now 就是整句删掉）；
成片质检（check_video.py）看到 reviewed 就不再重复跑内容核对，把 dropped / kept 带进质检结果和提醒。
同一期重跑（--reuse 复用分镜）：已经删掉的句子不在了，不会重复删；之前删过的记录保留。

环境变量：NARRATION_FIX=on（默认）| report（只查、不删）| off（整步跳过）

用法：
  python scripts/fix_narration.py data/video_2026-10-29.json
  python scripts/fix_narration.py data/video_2026-10-29.json --dry-run      # 只打印会删哪几句，不写文件
"""

import os
import re
import sys
import json
import argparse
import copy
import datetime

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE)
import build_shotlist as BS  # noqa: E402

DATA = os.environ.get("DAILY_AI_DATA_DIR") or os.path.join(ROOT, "data")
SENT_RE = re.compile(r"(?<=[。！？!?])")
MAX_CONTENT_DROPS = 3              # 模型一次报的内容问题超过这么多 → 一句都不删（只提醒）
KEEP_FIRST = {"hook", "chapter"}   # 这些镜头的第一句不删：开场导语 / 换下一件新闻的过渡语
NO_TOUCH = {"outro"}               # 结束语整镜不动
CLOSERS = "”」』）)》】"             # 句号后面紧跟这些 = 这一句在引号 / 括号里，按句号切开会留半个引号


def mode():
    m = (os.environ.get("NARRATION_FIX") or "on").strip().lower()
    return m if m in ("on", "report", "off") else "on"


def sentences(text):
    return [x for x in (p.strip() for p in SENT_RE.split(text or "")) if x]


def _norm(s):
    return BS._norm(s).rstrip("。！？!?，,；;")


def find_sentence(shots, quote, story=None):
    """quote（模型引的原句，可能只引了半句）落在哪一镜的哪一句 → (镜头下标, 句下标) 或 None。
    先在这件事的镜头里找，再找全部；引文太短（< 6 字）不认，免得删错。"""
    q = _norm(quote)
    if len(q) < 6:
        return None
    order = [i for i, s in enumerate(shots) if story and s.get("story") == story]
    order += [i for i in range(len(shots)) if i not in order]
    for i in order:
        for j, sent in enumerate(sentences(shots[i].get("narration"))):
            n = _norm(sent)
            if q in n or (len(n) >= 6 and n in q):
                return i, j
    return None


def _paired(t):
    return all(t.count(a) == t.count(b) for a, b in ("“”", "「」", "『』", "（）", "()", "《》", "【】"))


SENT_END = "。！？!?"


def _subseq(short, long):
    """short 能不能只靠从 long 里删字得到（逐字按顺序都在 long 里）。"""
    it = iter(long)
    return all(c in it for c in short)


def trim_of(orig, fix):
    """模型给的「删掉问题部分后的句子」能不能用：只从原句删字（去空白后逐字是原句的子序列，没加没改一个字）、真的短了、
    还剩一句像样的话（≥ 6 字）、引号括号成对、原句开头是过渡语（「首先，」）的也还留着。→ 能用的句子或 None。
    删到句中为止没有句末标点的，补上原句的句末标点（逗号之类的尾巴去掉）。"""
    fixed = str(fix or "").strip()
    o = re.sub(r"\s+", "", orig or "")
    f = re.sub(r"\s+", "", fixed)
    if not f or len(f) >= len(o) or not _subseq(f, o) or BS.narration_len(f) < 6 or not _paired(f):
        return None
    if BS.TRANSITION_RE.match(o) and not BS.TRANSITION_RE.match(f):
        return None
    if f[-1] not in SENT_END:
        fixed = fixed.rstrip("，,、；;：: ") + (o[-1] if o[-1] in SENT_END else "。")
    return fixed


def droppable(shot, j, planned=0):
    """这一镜的第 j 句能不能删：不是唯一一句（算上这一镜已经要删的 planned 句）、不是 hook / 章节的第一句、
    不是结束语、不在引号 / 括号中间。→ "" 或原因。"""
    parts = sentences(shot.get("narration"))
    if shot.get("kind") in NO_TOUCH:
        return "结束语不动"
    if len(parts) - planned <= 1:
        return "这一镜只剩这一句，删了没声音"
    if j == 0 and shot.get("kind") in KEEP_FIRST:
        return "开场 / 过渡语不删"
    nxt = parts[j + 1] if j + 1 < len(parts) else ""
    if not _paired(parts[j]) or parts[j][0] in CLOSERS or (nxt and nxt[0] in CLOSERS):
        return "这句在引号 / 括号里，拆开会留半个引号"
    return ""


def drop(shot, j, now=None):
    """删掉第 j 句；给了 now（删掉一截后的句子）就用它换掉原句。→ 原句。"""
    parts = sentences(shot.get("narration"))
    gone = parts[j]
    if now:
        parts[j] = now
    else:
        parts.pop(j)
    shot["narration"] = "".join(parts)
    shot["tts_text"] = BS.tts_text(shot["narration"])
    return gone


def review_prompt(sl, digest, restated):
    """成片质检同一份内容核对 prompt，后面加上代码标的疑似复述句请模型确认；输出要求换成带 fix（删掉一截后的句子）的版本。"""
    import check_video as C
    base = C.review_prompt(sl, digest)
    head, sep, _ = base.rpartition("只输出 JSON：")
    if not sep:                                          # 成片质检的 prompt 改了格式：接在最后
        head = base + "\n\n"
    extra = ""
    if restated:
        rows = "\n".join(f"R{k}（{st or '—'}）：{sent}" for k, (_, st, sent) in enumerate(restated, 1))
        extra = f"""## 疑似复述（代码按用词标的，可能误判）
下面这些句子被标成「没有新事实、只是把前面说过的换个说法」。逐句判断：删掉它，观众会不会少知道任何事实、数字、限定或因果？
只有**确定删了不丢信息**的才列进 restated；句子里有前面没说过的事实、限定条件（只针对 / 不是 / 尚未）、术语解释、结果，就别列。
{rows}

"""
    return (head + extra + """每个问题再给一个 fix：**只删字**把问题去掉后的整句（不能加字、不能改字、不能调换顺序）——比如只有出处说错了，
就删掉「据某某发布的信息，」这一截、留下后面和日报一致的事实；整句都有问题、删不出一句通顺的话，fix 留空字符串。

只输出 JSON：{"issues": [{"story": "s1", "problem": "一句话说清问题", "quote": "旁白里出问题的原句", "fix": "删掉问题部分后的句子或空"}], "restated": ["R1"]}；"""
            + "没有问题输出 {\"issues\": [], \"restated\": []}。")


def plan(sl, digest, llm):
    """查 → [(镜头下标, 句下标, 原因, 删掉一截后的句子或 None)] 要删 / 要删一截的、[给人看的句子] 删不了的、
    note（模型没跑成的说明）。纯函数（llm 注入）。"""
    shots = sl.get("shots") or []
    by_idx = {i: s for i, s in enumerate(shots)}
    restated = []                                        # (镜头下标, story, 句子)
    for idx, sent in BS.restated_sentences(shots):
        restated.append((idx - 1, by_idx[idx - 1].get("story"), sent))
    try:
        raw = llm(review_prompt(sl, digest, restated), label="narration-fix")
        obj = BS.extract_json(raw) or {}
    except Exception as e:  # noqa: BLE001  模型挂了：什么都不删，复述照旧只提醒
        return [], [], f"配音前内容核对没跑成（{type(e).__name__}: {str(e)[:120]}），旁白没改"   # 复述提示还在分镜 warnings 里
    lst = lambda v: v if isinstance(v, list) else []    # noqa: E731  模型偶尔把列表写成字符串（"R12" 逐字拆开会误中 R1 / R2）
    issues = [x for x in lst(obj.get("issues")) if isinstance(x, dict) and x.get("problem")]
    ok_r = {("R" + str(r).strip()) if str(r).strip().isdigit() else str(r).strip().upper() for r in lst(obj.get("restated"))}
    todo, kept, seen, planned = [], [], set(), {}

    def add(i, j, why, label, now=None):
        if (i, j) in seen:
            return
        if now:                                          # 只删一截：句子还在，不受「只剩这一句 / 开场过渡语」限制
            parts = sentences(shots[i].get("narration"))
            nxt = parts[j + 1] if j + 1 < len(parts) else ""
            reason = ("结束语不动" if shots[i].get("kind") in NO_TOUCH
                      else "这句在引号 / 括号里，拆开会留半个引号" if parts[j][0] in CLOSERS or (nxt and nxt[0] in CLOSERS) else "")
        else:
            reason = droppable(shots[i], j, planned.get(i, 0))
        if reason:
            kept.append(f"{label}（{reason}）")
            return
        seen.add((i, j))
        if not now:
            planned[i] = planned.get(i, 0) + 1
        todo.append((i, j, why, now))

    for k, (i, _, sent) in enumerate(restated, 1):
        if f"R{k}" not in ok_r:
            continue                                     # 模型说删了会丢信息 → 不删、也不再提醒（它是误报）
        j = next((j for j, x in enumerate(sentences(shots[i].get("narration"))) if x.strip() == sent.strip()), None)
        if j is not None:
            add(i, j, "复述（没有新事实）", f"复述：「{sent[:40]}」")
    if len(issues) > MAX_CONTENT_DROPS:
        kept += [f"内容 {x.get('story') or ''}：{x['problem']}" + (f"——「{str(x.get('quote'))[:60]}」" if x.get("quote") else "")
                 for x in issues]
        kept.append(f"模型这次报了 {len(issues)} 处内容问题（超过 {MAX_CONTENT_DROPS} 处多半是它看走眼），一句都没删，听一下")
    else:
        for x in issues:
            label = (f"内容 {x.get('story') or ''}：{x['problem']}".replace("内容 ：", "内容：")
                     + (f"——「{str(x.get('quote'))[:60]}」" if x.get("quote") else ""))
            at = find_sentence(shots, x.get("quote") or "", x.get("story"))
            if at is None:
                kept.append(label + "（旁白里没找到这句，没删）")
            else:
                orig = sentences(shots[at[0]].get("narration"))[at[1]]
                add(at[0], at[1], f"内容：{x['problem']}", label, trim_of(orig, x.get("fix")))
    return todo, kept, ""


def apply(sl, todo):
    """按 plan 删句 / 删一截（同一镜从后往前，句下标不乱）；重算字数。→ dropped 记录。"""
    shots = sl.get("shots") or []
    dropped = []
    for i, j, why, now in sorted(todo, key=lambda t: (t[0], -t[1])):
        gone = drop(shots[i], j, now)
        dropped.append(dict({"shot": shots[i].get("id", i + 1), "sentence": gone, "why": why}, **({"now": now} if now else {})))
    dropped.sort(key=lambda d: (d["shot"] if isinstance(d["shot"], int) else 0))
    if dropped:
        sl["narration_chars"] = sum(BS.narration_len(s.get("narration")) for s in shots)
    return dropped


def run(sl, digest, llm=None, fix_mode=None, now=None):
    """主流程（原地改 sl）。返回 narration_fix 记录。"""
    fix_mode = fix_mode or mode()
    stamp = (now or datetime.datetime.now(datetime.timezone.utc)).isoformat(timespec="seconds")
    prev = sl.get("narration_fix") if isinstance(sl.get("narration_fix"), dict) else {}
    rec = {"checked_at": stamp, "reviewed": False, "dropped": list(prev.get("dropped") or []), "kept": []}
    if llm is None:
        if not os.environ.get("OPENAI_API_KEY"):
            rec["note"] = "没有 OPENAI_API_KEY：配音前没核对，旁白没改（成片质检照旧只看技术项）"
            sl["narration_fix"] = rec
            return rec
        llm = BS.call_llm
    todo, kept, note = plan(sl, digest, llm)
    rec["reviewed"] = not note
    if note:
        rec["note"] = note
    if sl.get("edited") and todo:
        kept = [f"{why}——「{sentences(sl['shots'][i].get('narration'))[j][:40]}」（作者改过的稿，没动）"
                for i, j, why, _ in todo] + kept
        todo = []
    elif fix_mode == "report" and todo:
        kept = [f"{why}——「{sentences(sl['shots'][i].get('narration'))[j][:40]}」（NARRATION_FIX=report，只提醒）"
                for i, j, why, _ in todo] + kept
        todo = []
    if todo:
        # 只删句、不删镜头，分镜结构不会变；只有总字数可能掉到分镜下限以下（重跑 --reuse 会因此整期重新生成）→ 一句都不删
        trial = copy.deepcopy(sl)
        apply(trial, todo)
        if trial["narration_chars"] < BS.TOTAL_HARD_MIN:
            kept = [f"{why}（删完旁白只剩 {trial['narration_chars']} 字，低于 {BS.TOTAL_HARD_MIN}，没删）"
                    for _, _, why, _ in todo] + kept
            todo = []
    rec["dropped"] += apply(sl, todo)
    rec["kept"] = kept
    if rec["reviewed"]:
        # 代码标的复述句都过了模型这一关：删掉的、模型说删了会丢信息的（误报）都不用再提醒；删不了的已经在 kept 里
        sl["warnings"] = [w for w in sl.get("warnings") or [] if "疑似复述" not in w]
    sl["narration_fix"] = rec
    return rec


def _gh(name, text):
    p = os.environ.get(name)
    if p:
        with open(p, "a", encoding="utf-8") as f:
            f.write(text)


def main(argv=None):
    ap = argparse.ArgumentParser(description="配音前修旁白：删掉确认的复述句、和日报对不上的句子")
    ap.add_argument("path", help="data/video_<date>.json")
    ap.add_argument("--dry-run", action="store_true", help="只打印会删哪几句，不写文件")
    args = ap.parse_args(argv)
    if mode() == "off":
        print("配音前修旁白：NARRATION_FIX=off，跳过。")
        return 0
    with open(args.path, encoding="utf-8") as f:
        sl = json.load(f)
    dp = os.path.join(DATA, f"digest_{sl.get('date', '')}.json")
    try:
        digest = json.load(open(dp, encoding="utf-8"))
    except (OSError, ValueError):
        print(f"配音前修旁白：没读到 {dp}，跳过（旁白没改）。")
        return 0
    before = len((sl.get("narration_fix") or {}).get("dropped") or [])
    rec = run(sl, digest)
    new = rec["dropped"][before:]
    lines = [(f"✂️ 第 {d['shot']} 镜把「{d['sentence'][:50]}」删成「{d['now'][:50]}」——{d['why']}" if d.get("now")
              else f"✂️ 第 {d['shot']} 镜删了「{d['sentence'][:50]}」——{d['why']}") for d in new]
    lines += [f"⚠️ {k}" for k in rec["kept"]] + ([f"ℹ️ {rec['note']}"] if rec.get("note") else [])
    print("配音前修旁白：" + (f"删了 {len(new)} 句" if new else "没有要删的") + (f"，{len(rec['kept'])} 处留着" if rec["kept"] else ""))
    for x in lines:
        print("  " + x)
    if args.dry_run:
        return 0
    tmp = f"{args.path}.{os.getpid()}.tmp"                # 写到一半挂了也不能把分镜表写坏（后面几步全靠它）
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(sl, f, ensure_ascii=False, indent=2)
    os.replace(tmp, args.path)
    _gh("GITHUB_STEP_SUMMARY", "### 配音前修旁白\n" + ("\n".join(f"- {x}" for x in lines) or "- 没有要删的 ✓") + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
