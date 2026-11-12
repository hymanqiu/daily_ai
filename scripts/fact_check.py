# -*- coding: utf-8 -*-
"""
发布前事实核对（v2 流水线的一步：逐条写作之后、汇编前后各一次）
══════════════════════════════════════════════════════════════════════════
日报改成自动发布后，没人每晚审稿了。v2 原有的闸门都是「代码规则」（链接只能来自素材、数字按字面找），
挡不住「依据里没有的说法」和「和原文矛盾的说法」。这一步让模型逐句对照依据下判定，代码按判定处理：

  逐条（prompts/fact-check.md）：依据 = 抓到的原文 + 素材片段；标题 T、正文 S1..Sn 每句一个判定
      ok / unsupported / contradicted / opinion_as_fact / advice
  汇编后（prompts/fact-check-digest.md）：依据 = 当天全部条目；核对头条、副标题、速读、专题导语与解读、关注清单
      （关键词释义是通用知识，不核）

防止核对的模型自己编（和「链接必须出现在素材里」同一个思路）：
  · 判 ok / contradicted 必须附原文片段 evidence，代码逐字（忽略空白和大小写）去依据里找；
  · 找不到的 contradicted 降为 unsupported（说它错却拿不出原文，至少说明依据里没有这句）；
  · 找不到的 ok 记为「没证据的 ok」，不处罚这句，只计数；
  · 问过的句子模型没给判定（漏了、判定词不认识）→ 这次核对算失败（等于没核对过，不能当通过）。

处理（FACT_CHECK=on 时）：
  1. 有问题的条目先带着「核对意见」重写一次（只给依据里的事实），重写稿再核对一遍；
  2. 还有问题：删掉有问题的句子；标题有问题、或删完正文太短 → 整条拿掉；
  3. 汇编后的部分有问题：带着意见重新汇编一次，还有问题就删句（头条有问题换成第一条新闻的标题）；
  4. ok 句里的数字，只有**证据片段里也有这个数**（含万 / 亿 ↔ million / billion 换算）才从「请核对数字」里划掉
     （单位换算的误报）。证据里没有这个数的照旧留给作者核对——2026-11-12 之前是「这句有证据就整句的数字全划掉」，
     开 on 之后「请核对数字」再没出现过，等于把数字核对关了。
  FACT_CHECK=shadow：只核对、只记录，什么都不改（上线前先看几天误报多不多）。off：整步跳过。

拦不拦（只在 on 模式）：拿掉 ≥ BLOCK_DROPPED 条、拿掉后不足 3 条、或拿掉的是当天最重要的那条 → report["block"]，
出刊停在草稿并发审核提醒。核对本身出错（接口挂了、输出解析不了、漏判）→ 那条原样保留、记进 errors，on 模式下同样
停在草稿（2026-11-12 起；之前是不拦）：自动发布后核对是唯一的闸门，没核对过的稿子不能自己发出去。日报照样生成，
只是等作者看一眼再发，不算断更。汇编部分核对出错同理（block_on_digest_error）。

结果写进 digest["pipeline"]["fact_check"]，审核提醒 / 「请核对数字」邮件和监控面板都读它。

英文版另有一道纯代码检查 en_number_mismatches()：英文里出现、中文里换算不出来的数字，列出来提醒（不拦）。

环境变量：
  FACT_CHECK=off|shadow|on       代码默认 off；daily-ai.yml 默认 shadow（仓库变量 FACT_CHECK 可改）
  FACT_CHECK_MODEL               核对用的模型，默认同写作模型。建议换一个，免得「自己查自己」放过同样的错
"""

import os
import re
import sys
import json
from concurrent.futures import ThreadPoolExecutor

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
PROMPTS = os.path.join(ROOT, "prompts")

VERDICTS = ("ok", "unsupported", "contradicted", "opinion_as_fact", "advice")
PROBLEMS = set(VERDICTS) - {"ok"}
MIN_BODY = 30                 # 删句后正文少于这么多字（去标签）→ 整条拿掉（与 parse_item 的下限一致）
BLOCK_DROPPED = 2             # on 模式下拿掉这么多条 → 停在草稿
MIN_EVIDENCE = 6              # evidence 太短（「发布」两个字）不算证据
SOURCE_CHARS = 15000          # 喂给核对的依据上限（原文 6000 + 素材片段 9000）
SENT_RE = re.compile(r"(?<=[。！？!?])|(?<=[.;；])(?=\s)")


def mode():
    m = (os.environ.get("FACT_CHECK") or "off").strip().lower()
    return m if m in ("off", "shadow", "on") else "off"


def load_prompt(name):
    with open(os.path.join(PROMPTS, name), encoding="utf-8") as f:
        return f.read()


def plain(s):
    return " ".join(re.sub(r"<[^>]+>", "", str(s or "")).split())


def split_sentences(text):
    """零宽切分：各段拼回去与原文逐字相同（带 <span> 的正文也一样）。"""
    return [p for p in SENT_RE.split(text or "") if p and p.strip()]


def _norm(s):
    s = re.sub(r"<[^>]+>", "", str(s or "")).lower()
    s = s.replace("“", '"').replace("”", '"').replace("‘", "'").replace("’", "'").replace("—", "-").replace("–", "-")
    return re.sub(r"\s+", "", s)


def evidence_ok(evidence, source):
    e = _norm(evidence)
    return len(e) >= MIN_EVIDENCE and e in _norm(source)


def _seal(s):
    return re.sub(r"<(/?)(依据|待核对|条目|核对意见)", "<​\\1\\2", s or "")


def _extract_json(text):
    t = re.sub(r"^```(?:json)?|```$", "", (text or "").strip(), flags=re.M).strip()
    m = re.search(r"\{.*\}", t, re.S)
    if not m:
        raise ValueError("核对输出里找不到 JSON 对象")
    return json.loads(m.group(0))


def parse_verdicts(obj, refs, source):
    """模型输出 → {ref: 判定}。只认我们问过的 ref；证据逐字校验。缺的 ref 不在返回里，由 require_all() 当失败处理。"""
    if not isinstance(obj, dict) or not isinstance(obj.get("verdicts"), list):
        raise ValueError("核对输出缺 verdicts")
    out = {}
    for v in obj["verdicts"]:
        if not isinstance(v, dict) or v.get("ref") not in refs or v["ref"] in out:
            continue
        verdict = str(v.get("verdict") or "").strip()
        if verdict not in VERDICTS:
            continue
        ev = " ".join(str(v.get("evidence") or "").split())
        has_ev = evidence_ok(ev, source)
        if verdict == "contradicted" and not has_ev:
            verdict = "unsupported"          # 说它错却拿不出原文：至少依据里没有
        out[v["ref"]] = {"verdict": verdict, "evidence": ev[:200] if has_ev else "", "evidence_ok": has_ev,
                         "problem": " ".join(str(v.get("problem") or "").split())[:200],
                         "fix": " ".join(str(v.get("fix") or "").split())[:400]}
    return out


def require_all(verdicts, refs):
    """问过的每一句都要有判定；缺了就抛错（调用方按「核对失败」处理），不能把没核对的句子当通过。"""
    missing = [r for r in refs if r not in verdicts]
    if missing:
        raise ValueError(f"核对漏判 {len(missing)} 句：{'、'.join(missing[:6])}")
    return verdicts


# ─────────────────────────────────────────────────────────
# 逐条
# ─────────────────────────────────────────────────────────
def item_source(cand, snippet):
    primary = (cand.get("primary_text") or "").strip()
    head = f"（原文：{cand.get('primary_final_url', '')}）\n{primary}\n\n" if primary else "（没有抓到原文）\n\n"
    return (head + f"（素材片段）\n{snippet or ''}")[:SOURCE_CHARS]


def item_refs(item):
    sents = split_sentences(item["summary"])
    return [("T", item["title"])] + [(f"S{i + 1}", s) for i, s in enumerate(sents)], sents


def item_prompt(item, source):
    refs, _ = item_refs(item)
    lines = "\n".join(f"{r}：{plain(s)}" for r, s in refs)
    return (f"{load_prompt('fact-check.md')}\n\n========\n**只输出规则里的那个 JSON 对象**。\n\n"
            f"<依据>\n{_seal(source)}\n</依据>\n\n<待核对>\n{_seal(lines)}\n</待核对>\n")


def check_item(item, cand, snippet, llm):
    """→ {basis, verdicts, problems:[{ref, sentence, ...}]}；模型调用 / 解析失败抛异常，由调用方兜。"""
    source = item_source(cand, snippet)
    refs, _ = item_refs(item)
    v = require_all(parse_verdicts(_extract_json(llm(item_prompt(item, source), 3000, label=f"factcheck:{item['id']}")),
                                   {r for r, _ in refs}, source), [r for r, _ in refs])
    problems = [{"ref": r, "sentence": plain(s), **v[r]} for r, s in refs if r in v and v[r]["verdict"] in PROBLEMS]
    return {"basis": "primary" if (cand.get("primary_text") or "").strip() else "material",
            "verdicts": v, "problems": problems, "source": source}


def feedback_text(problems):
    return "\n".join(f"- {p['ref']}「{p['sentence'][:80]}」→ {p['verdict']}：{p['problem'] or '依据里找不到'}"
                     + (f"（可改成：{p['fix']}）" if p.get("fix") else "（删掉这句）") for p in problems)


def trim_item(item, problems):
    """删掉有问题的正文句子。返回新条目；标题有问题或删完太短返回 None。"""
    if any(p["ref"] == "T" for p in problems):
        return None
    bad = {int(p["ref"][1:]) - 1 for p in problems if p["ref"].startswith("S")}
    sents = split_sentences(item["summary"])
    kept = "".join(s for i, s in enumerate(sents) if i not in bad).strip()
    if len(plain(kept)) < MIN_BODY:
        return None
    return {**item, "summary": kept}


def explained_numbers(item, verdicts):
    """ok 句里、证据片段也写了的数字（标题算 T）：这些不必再请作者核对。
    只认证据里真有这个数的（含万 / 亿 ↔ million / billion 换算）——证据是「Company A raised」这种不带数的片段时，
    句子里的「95 亿」照旧留在待核对清单里。"""
    import pipeline_v2 as P
    refs, _ = item_refs(item)
    nums = set()
    for r, s in refs:
        v = verdicts.get(r)
        if not (v and v["verdict"] == "ok" and v["evidence_ok"]):
            continue
        ev = {x for _, x in _scaled_numbers(v["evidence"])}
        wanted = P.numbers_in(s)
        for key, x in _scaled_numbers(s):
            if key in wanted and any(abs(e - x) <= 1e-6 * max(1.0, abs(x)) for e in ev):
                nums.add(key)
    return nums


_ANY_NUM = re.compile(r"(\d[\d,]*(?:\.\d+)?)\s*(?:(万亿|千万|百万|万|亿|千)|(thousand|million|billion|trillion|bn|mn|tn|k|m|b|t)\b)?", re.I)


def _scaled_numbers(text):
    """→ [(数字的字面写法（去千分位，同 numbers_in）, 带上单位后的数值)]。中英文单位都认：「7.5 亿」「750 million」都是 7.5e8。
    两边都带单位比较，所以「15 亿」对不上「15 million」（en_number_mismatches 那种「裸数字相同就算」在这里不够严）。"""
    out = []
    for n, zh, en in _ANY_NUM.findall(plain(text)):
        key = n.replace(",", "").rstrip(".")
        try:
            x = float(key)
        except ValueError:
            continue
        out.append((key, x * (ZH_UNIT[zh] if zh else EN_UNIT[en.lower()] if en else 1)))
    return out


def _entry(item, res, action, final=None):
    return {"id": item["id"], "title": (final or item)["title"], "basis": res["basis"] if res else "",
            "action": action,
            "sentences": len(res["verdicts"]) if res else 0,
            "ok_without_evidence": sum(1 for v in (res or {}).get("verdicts", {}).values() if v["verdict"] == "ok" and not v["evidence_ok"]),
            "problems": [{k: p[k] for k in ("ref", "verdict", "sentence", "problem", "fix", "evidence")} for p in (res or {}).get("problems", [])]}


def run_items(items, cands, snippet_for, llm, run_mode, rewrite=None, workers=4, log=None):
    """逐条核对。→ (条目列表, 报告)。run_mode: shadow 只记录；on 按判定处理。"""
    log = log or (lambda m: print(m, file=sys.stderr))
    by_id = {c["id"]: c for c in cands}

    def one(item):
        cand = by_id.get(item["id"], {})
        snip = snippet_for(cand)
        try:
            res = check_item(item, cand, snip, llm)
        except Exception as e:  # noqa: BLE001  核对挂了：原样保留、记 error；on 模式下面会 block（停在草稿）
            return item, {"id": item["id"], "title": item["title"], "action": "error", "error": str(e)[:200], "problems": []}
        if not res["problems"]:
            final = item
            if run_mode == "on":
                final = {**item, "_unverified_numbers": sorted(set(item.get("_unverified_numbers", [])) - explained_numbers(item, res["verdicts"]))}
            return final, _entry(item, res, "ok")
        if run_mode != "on":
            return item, _entry(item, res, "flagged")
        # on：先重写一次，重写稿再核对
        cur, cur_res, action = item, res, "trimmed"
        if rewrite:
            try:
                new = rewrite(cand, feedback_text(res["problems"]))
                new_res = check_item(new, cand, snip, llm)
                if len(new_res["problems"]) < len(res["problems"]) or not new_res["problems"]:
                    cur, cur_res, action = new, new_res, "rewritten"
            except Exception as e:  # noqa: BLE001
                log(f"    · 重写「{item['title'][:20]}」失败，改为删句：{e}")
        if cur_res["problems"]:
            trimmed = trim_item(cur, cur_res["problems"])
            if trimmed is None:
                entry = _entry(item, res, "dropped")
                entry["problems_after"] = _entry(cur, cur_res, "")["problems"]
                return None, entry
            cur = trimmed
            action = "rewritten+trimmed" if action == "rewritten" else "trimmed"
        cur = {**cur, "_unverified_numbers": sorted(set(cur.get("_unverified_numbers", [])) - explained_numbers(cur, cur_res["verdicts"]))}
        entry = _entry(item, res, action, cur)
        entry["problems_after"] = [{k: p[k] for k in ("ref", "verdict", "sentence")} for p in cur_res["problems"]]
        return cur, entry

    with ThreadPoolExecutor(max_workers=workers) as ex:
        results = list(ex.map(one, items))
    kept = [it for it, _ in results if it is not None]
    entries = [e for _, e in results]
    top = max(items, key=lambda it: it.get("importance", 0)) if items else None
    dropped = [e for e in entries if e["action"] == "dropped"]
    report = {"mode": run_mode, "items": entries,
              "checked": sum(1 for e in entries if e["action"] != "error"),
              "flagged": sum(1 for e in entries if e["problems"]),
              "rewritten": sum(1 for e in entries if e["action"].startswith("rewritten")),
              "trimmed": sum(1 for e in entries if "trimmed" in e["action"]),
              "dropped": len(dropped), "errors": sum(1 for e in entries if e["action"] == "error"),
              "basis_material": sum(1 for e in entries if e.get("basis") == "material")}
    reasons = []
    if run_mode == "on" and len(dropped) >= BLOCK_DROPPED:
        reasons.append(f"核对拿掉了 {len(dropped)} 条")
    if run_mode == "on" and dropped and len(kept) < 3:
        reasons.append(f"核对后只剩 {len(kept)} 条")
    if run_mode == "on" and top and any(e["id"] == top["id"] for e in dropped):
        reasons.append(f"当天最重要的一条「{top['title'][:20]}」核对没过")
    if run_mode == "on" and report["errors"]:
        reasons.append(f"有 {report['errors']} 条没核对成（核对出错），没核对过的稿子不自动发布")
    report["block"] = bool(reasons)
    report["block_reason"] = "；".join(reasons)
    return kept, report


def block_on_digest_error(report, digest_report):
    """汇编部分（头条 / 速读 / 导语 / 关注清单）核对出错 → on 模式下同样停在草稿。就地改逐条那份报告并返回。"""
    if report.get("mode") == "on" and (digest_report or {}).get("action") == "error":
        why = "头条 / 速读 / 导语没核对成（核对出错）"
        report["block_reason"] = "；".join(x for x in (report.get("block_reason"), why) if x)
        report["block"] = True
    return report


# ─────────────────────────────────────────────────────────
# 汇编后：头条 / 副标题 / 速读 / 专题导语与解读 / 关注清单
# ─────────────────────────────────────────────────────────
def digest_refs(d):
    """→ [(ref, 句子, 定位)]。定位用来删句：("headline",) / ("tldr", i) / ("lead", t, i) / ("analysis", t, i) / ("watch", i)"""
    refs = [("H", d.get("headline", ""), ("headline",))]
    if d.get("subhead"):
        refs.append(("SH", d["subhead"], ("subhead",)))
    refs += [(f"D{i + 1}", s, ("tldr", i)) for i, s in enumerate(split_sentences(d.get("tldr", "")))]
    for t, th in enumerate(d.get("themes", [])):
        refs += [(f"L{t + 1}.{i + 1}", s, ("lead", t, i)) for i, s in enumerate(split_sentences(th.get("lead", "")))]
        refs += [(f"A{t + 1}.{i + 1}", s, ("analysis", t, i)) for i, s in enumerate(split_sentences(th.get("analysis", "")))]
    refs += [(f"W{i + 1}", w, ("watch", i)) for i, w in enumerate(d.get("watchlist", []))]
    # 关键词释义（「KV 缓存：推理时保存……」）本来就是通用知识、不是当天新闻，拿条目去核必然报「没依据」，所以不核
    return refs


def digest_source(d):
    return "\n\n".join(f"【{it['title']}】{plain(it['summary'])}" for th in d.get("themes", []) for it in th.get("items", []))


def check_digest_once(d, llm, label="factcheck:digest"):
    refs = digest_refs(d)
    source = digest_source(d)
    lines = "\n".join(f"{r}：{plain(s)}" for r, s, _ in refs)
    prompt = (f"{load_prompt('fact-check-digest.md')}\n\n========\n**只输出规则里的那个 JSON 对象**。\n\n"
              f"<条目>\n{_seal(source)}\n</条目>\n\n<待核对>\n{_seal(lines)}\n</待核对>\n")
    v = require_all(parse_verdicts(_extract_json(llm(prompt, 4000, label=label)), {r for r, _, _ in refs}, source),
                    [r for r, _, _ in refs])
    problems = [{"ref": r, "sentence": plain(s), "where": w, **v[r]} for r, s, w in refs if r in v and v[r]["verdict"] in PROBLEMS]
    return {"verdicts": v, "problems": problems}


def trim_digest(d, problems):
    d = json.loads(json.dumps(d, ensure_ascii=False))
    where = [p["where"] for p in problems]
    if ("headline",) in where:
        first = next((it for th in d["themes"] for it in th.get("items", [])), None)
        d["headline"] = first["title"] if first else d["headline"]
    if ("subhead",) in where:
        d["subhead"] = ""
    drop_sent = lambda text, idx: "".join(s for i, s in enumerate(split_sentences(text)) if i not in idx).strip()  # noqa: E731
    tl = {w[1] for w in where if w[0] == "tldr"}
    if tl:
        kept = drop_sent(d.get("tldr", ""), tl)
        d["tldr"] = kept or d["headline"]                  # 速读不能空
    for t, th in enumerate(d["themes"]):
        for field in ("lead", "analysis"):
            idx = {w[2] for w in where if w[0] == field and w[1] == t}
            if idx:
                th[field] = drop_sent(th.get(field, ""), idx)
    wi = {w[1] for w in where if w[0] == "watch"}
    d["watchlist"] = [x for i, x in enumerate(d.get("watchlist", [])) if i not in wi]
    return d


def run_digest(d, llm, run_mode, reassemble=None, log=None):
    """→ (digest, 报告)。核对出错时原样返回、记 error。"""
    log = log or (lambda m: print(m, file=sys.stderr))
    pub = lambda ps: [{k: p[k] for k in ("ref", "verdict", "sentence", "problem", "fix")} for p in ps]  # noqa: E731
    try:
        res = check_digest_once(d, llm)
    except Exception as e:  # noqa: BLE001
        return d, {"action": "error", "error": str(e)[:200], "problems": []}
    rep = {"action": "ok" if not res["problems"] else "flagged", "sentences": len(res["verdicts"]), "problems": pub(res["problems"])}
    if not res["problems"] or run_mode != "on":
        return d, rep
    cur, cur_res = d, res
    if reassemble:
        try:
            new = reassemble(feedback_text(res["problems"]))
            new_res = check_digest_once(new, llm, label="factcheck:digest-2")
            if len(new_res["problems"]) < len(res["problems"]):
                cur, cur_res, rep["action"] = new, new_res, "reassembled"
        except Exception as e:  # noqa: BLE001
            log(f"    · 带意见重新汇编失败，改为删句：{e}")
    if cur_res["problems"]:
        cur = trim_digest(cur, cur_res["problems"])
        rep["action"] = (rep["action"] + "+trimmed") if rep["action"] == "reassembled" else "trimmed"
        rep["problems_after"] = pub(cur_res["problems"])
    return cur, rep


# ─────────────────────────────────────────────────────────
# 英文版：数字对不上（纯代码，不调模型）
# ─────────────────────────────────────────────────────────
ZH_UNIT = {"万": 1e4, "亿": 1e8, "千": 1e3, "百万": 1e6, "千万": 1e7, "万亿": 1e12}
EN_UNIT = {"thousand": 1e3, "k": 1e3, "million": 1e6, "m": 1e6, "mn": 1e6, "billion": 1e9, "b": 1e9, "bn": 1e9,
           "trillion": 1e12, "t": 1e12, "tn": 1e12}
_ZH_NUM = re.compile(r"(\d[\d,]*(?:\.\d+)?)\s*(万亿|千万|百万|万|亿|千)?")
_EN_NUM = re.compile(r"(\d[\d,]*(?:\.\d+)?)\s*(thousand|million|billion|trillion|bn|mn|tn|k|m|b|t)?\b", re.I)


def _values(text, pat, units):
    vals = set()
    for n, u in pat.findall(plain(text)):
        try:
            x = float(n.replace(",", ""))
        except ValueError:
            continue
        vals.add(x)
        if u:
            vals.add(x * units[u.lower()] if u.lower() in units else x)
    return vals


def en_number_mismatches(zh, en):
    """英文里出现、中文里（含万 / 亿换算）找不到的数字。单个数字（1~9）不查。"""
    zv = _values(zh, _ZH_NUM, ZH_UNIT)
    out = []
    for n, u in _EN_NUM.findall(plain(en)):
        try:
            x = float(n.replace(",", ""))
        except ValueError:
            continue
        if x < 10 and not u:
            continue
        y = x * EN_UNIT.get((u or "").lower(), 1)
        if not any(abs(v - c) <= 1e-6 * max(1.0, abs(c)) for v in zv for c in (x, y)):
            out.append((n + (" " + u if u else "")).strip())
    return out


def check_translation(d):
    """→ [{where, numbers}]：标题 / 副标题 / 速读 / 每条标题和正文。"""
    pairs = [("头条", d.get("headline"), d.get("headline_en")), ("副标题", d.get("subhead"), d.get("subhead_en")),
             ("速读", d.get("tldr"), d.get("tldr_en"))]
    for th in d.get("themes", []):
        for it in th.get("items", []):
            pairs.append((it.get("title", "")[:24], f"{it.get('title', '')} {it.get('summary', '')}",
                          f"{it.get('title_en', '')} {it.get('summary_en', '')}"))
    out = []
    for where, zh, en in pairs:
        if zh and en:
            bad = en_number_mismatches(zh, en)
            if bad:
                out.append({"where": where, "numbers": bad})
    return out
