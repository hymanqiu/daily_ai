#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
事实核对 · 回测（只读）：对已经发出去的历史期次跑一遍发布前事实核对，看它会挑出什么、误报多不多
══════════════════════════════════════════════════════════════════════════
做法：读 data/digest_<日期>.json → 每条按它的链接（url + extra_urls）**重新抓**原文 → 用 fact_check 逐句核对，
再核对头条 / 速读 / 解读。不改任何期次、不提交、不发邮件；结果写成 Markdown + JSON 报告。

和线上的差别（看报告时心里有数）：
  · 当时喂给写作的素材（简报原文、推文全文、发推人）没有存档，这里只能用重新抓到的页面当依据——
    原文和线上一样抓（推文顺着里面的链接抓文章），但简报聚合页抓到的是今天的样子、推文只有 oEmbed 的短文本，
    所以「依据里没有」会比线上多报；
  · 网页可能改过或下线了：抓不到任何正文的条目标成「跳过」，不算进统计；
  · 所以报告只用来估计误报率、看判定方向对不对，不当成准确率。

用法：
  python scripts/fact_check_backtest.py --from 2026-10-12 --to 2026-10-25
  python scripts/fact_check_backtest.py --from 2026-10-24 --to 2026-10-25 --out /tmp/fc --no-digest
  环境变量：OPENAI_API_KEY（必需）、FACT_CHECK_MODEL / OPENAI_MODEL（核对用的模型）
"""

import os
import sys
import json
import glob
import argparse
import datetime
from concurrent.futures import ThreadPoolExecutor

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE)
import fact_check as FC  # noqa: E402
import fetch_article  # noqa: E402

DATA = os.environ.get("DAILY_AI_DATA_DIR") or os.path.join(ROOT, "data")
VERDICT_ZH = {"unsupported": "依据里没有", "contradicted": "和依据矛盾", "opinion_as_fact": "看法写成事实", "advice": "给了建议"}


def digests(date_from, date_to, data_dir=DATA):
    out = []
    for p in sorted(glob.glob(os.path.join(data_dir, "digest_*.json"))):
        day = os.path.basename(p)[7:17]
        if date_from <= day <= date_to and os.path.basename(p) == f"digest_{day}.json":     # 只要日报，不要周刊 / 特刊
            with open(p, encoding="utf-8") as f:
                out.append(json.load(f))
    return out


def sources_for(item, fetch):
    """→ (候选 dict, 素材替身)。原文和线上一样走 pipeline_v2.enrich_one（推文顺着里面的链接抓文章、聚合页不算原文）；
    所有链接抓到的页面正文（含推文本身、聚合页）拼成「素材片段」的替身。"""
    import pipeline_v2 as P
    urls = [item.get("url")] + [e.get("url") for e in (item.get("extra_urls") or []) if isinstance(e, dict)]
    urls = [u for u in urls if u]
    seen = {}
    def fetch_once(u):
        if u not in seen:
            seen[u] = fetch(u)
        return seen[u]
    cand = P.enrich_one({"id": item["_id"], "primary_url": urls[0] if urls else "", "source_urls": urls}, fetch_once)
    texts = [f"（{u}）\n{(r.get('text') or '').strip()[:4000]}" for u, r in seen.items()
             if (r.get("text") or "").strip() and (r.get("final_url") or u) != cand.get("primary_final_url")]
    return cand, "\n\n".join(texts)


def backtest(ds, llm, fetch=None, do_digest=True, workers=4, log=print):
    fetch = fetch or fetch_article.fetch_text
    report = []
    for d in ds:
        items = [dict(it, _id=f"i{n}", id=f"i{n}") for n, it in enumerate(it for th in d.get("themes", []) for it in th.get("items", []))]

        def one(it):
            cand, snip = sources_for(it, fetch)
            if not cand.get("primary_text") and not snip:
                return {"title": it["title"], "url": it.get("url"), "action": "skipped", "problems": []}
            try:
                res = FC.check_item(it, cand, snip, llm)
            except Exception as e:  # noqa: BLE001
                return {"title": it["title"], "url": it.get("url"), "action": "error", "error": str(e)[:200], "problems": []}
            v = res["verdicts"]
            return {"title": it["title"], "url": it.get("url"), "basis": res["basis"], "primary_kind": cand.get("primary_kind", "none"),
                    "action": "flagged" if res["problems"] else "ok",
                    "sentences": len(v), "ok_without_evidence": sum(1 for x in v.values() if x["verdict"] == "ok" and not x["evidence_ok"]),
                    "problems": [{k: p[k] for k in ("ref", "verdict", "sentence", "problem", "fix", "evidence")} for p in res["problems"]]}
        with ThreadPoolExecutor(max_workers=workers) as ex:
            rows = list(ex.map(one, items))
        dg = None
        if do_digest:
            _, dg = FC.run_digest(d, llm, "shadow", log=log)
        report.append({"date": d.get("date"), "headline": d.get("headline"), "items": rows, "digest": dg})
        n_bad = sum(1 for r in rows if r["problems"])
        log(f"  {d.get('date')}：{len(rows)} 条，{n_bad} 条有问题，跳过 {sum(1 for r in rows if r['action'] == 'skipped')}"
            + (f"；汇编部分 {len((dg or {}).get('problems') or [])} 处" if dg else ""))
    return report


def summary(report):
    rows = [r for d in report for r in d["items"]]
    checked = [r for r in rows if r["action"] in ("ok", "flagged")]
    probs = [p for r in checked for p in r["problems"]]
    by = {}
    for p in probs:
        by[p["verdict"]] = by.get(p["verdict"], 0) + 1
    return {"issues": len(report), "items": len(rows), "checked": len(checked),
            "skipped": sum(1 for r in rows if r["action"] == "skipped"), "errors": sum(1 for r in rows if r["action"] == "error"),
            "flagged_items": sum(1 for r in checked if r["problems"]), "sentences": sum(r.get("sentences", 0) for r in checked),
            "problem_sentences": len(probs), "by_verdict": by, "title_problems": sum(1 for p in probs if p["ref"] == "T"),
            "basis_material": sum(1 for r in checked if r.get("basis") == "material"),
            # 推文的 oEmbed 只有前 ~280 字，当时写作用的推文全文 / 简报转述没存档 → 推文类条目的「依据里没有」大多是回测假象，分开数
            "by_kind": {k: {"checked": sum(1 for r in checked if r.get("primary_kind") == k),
                            "flagged": sum(1 for r in checked if r.get("primary_kind") == k and r["problems"])}
                        for k in sorted({r.get("primary_kind", "none") for r in checked})},
            "digest_problems": sum(len((d.get("digest") or {}).get("problems") or []) for d in report)}


def to_markdown(report, s, model):
    L = [f"# 事实核对回测 · {report[0]['date'] if report else ''} ~ {report[-1]['date'] if report else ''}", "",
         f"核对模型：`{model}` · 生成于 {datetime.datetime.now():%Y-%m-%d %H:%M}", "",
         "> 依据是**现在重新抓到的页面**，不是当时的素材（素材没存档），所以「依据里没有」会多报。"
         "每一处请判断：是核对判对了（正文确实有问题），还是误报（依据缺失 / 判得太严）。", "",
         "## 汇总", "",
         f"- {s['issues']} 期、{s['items']} 条：核对 {s['checked']} 条，跳过 {s['skipped']} 条（一个链接都抓不到正文），出错 {s['errors']} 条",
         f"- 有问题的条目 {s['flagged_items']} / {s['checked']}；有问题的句子 {s['problem_sentences']} / {s['sentences']}；其中标题 {s['title_problems']} 处",
         "- 按判定：" + ("、".join(f"{VERDICT_ZH.get(k, k)} {v}" for k, v in sorted(s["by_verdict"].items(), key=lambda x: -x[1])) or "无"),
         f"- 没抓到文章正文、只能靠其他页面的条目：{s['basis_material']} 条",
         "- 按原文类型（有问题 / 核对）：" + "、".join(f"{ {'article': '文章', 'tweet': '推文', 'none': '没有原文'}.get(k, k)} {v['flagged']}/{v['checked']}"
                                            for k, v in s.get("by_kind", {}).items())
         + "。**推文类的问题大多是回测假象**：oEmbed 只给前 ~280 字，当时的推文全文和简报转述没存档；文章类的才有参考价值",
         f"- 头条 / 速读 / 解读：{s['digest_problems']} 处", ""]
    for d in report:
        bad = [r for r in d["items"] if r["problems"] or r["action"] in ("error", "skipped")]
        dprobs = (d.get("digest") or {}).get("problems") or []
        if not bad and not dprobs:
            continue
        L += [f"## {d['date']} · {d.get('headline') or ''}", ""]
        for r in bad:
            tag = {"skipped": "（跳过：抓不到正文）", "error": f"（出错：{r.get('error', '')}）"}.get(r["action"], "")
            kind = {"tweet": "（原文是推文，依据不全）", "none": "（没有原文）"}.get(r.get("primary_kind"), "")
            L.append(f"### {r['title']} {tag}{kind}")
            if r.get("url"):
                L.append(f"<{r['url']}>")
            for p in r["problems"]:
                L += ["", f"- **{p['ref']} · {VERDICT_ZH.get(p['verdict'], p['verdict'])}**：{p['sentence']}"]
                if p.get("problem"):
                    L.append(f"  - 理由：{p['problem']}")
                if p.get("evidence"):
                    L.append(f"  - 原文：「{p['evidence']}」")
                if p.get("fix"):
                    L.append(f"  - 建议改成：{p['fix']}")
                L.append("  - 你的判断：☐ 判对了　☐ 误报")
            L.append("")
        if dprobs:
            L += ["### 头条 / 速读 / 解读", ""]
            for p in dprobs:
                L += [f"- **{p['ref']} · {VERDICT_ZH.get(p['verdict'], p['verdict'])}**：{p['sentence']}",
                      f"  - 理由：{p.get('problem') or ''}", "  - 你的判断：☐ 判对了　☐ 误报"]
            L.append("")
    return "\n".join(L) + "\n"


def main(argv=None):
    ap = argparse.ArgumentParser(description="事实核对回测（只读）")
    ap.add_argument("--from", dest="date_from", required=True, help="起始日期 YYYY-MM-DD")
    ap.add_argument("--to", dest="date_to", required=True, help="结束日期 YYYY-MM-DD（含）")
    ap.add_argument("--out", default=os.path.join(ROOT, "output", "fact_check_backtest"), help="报告目录（默认 output/fact_check_backtest/，不进仓库）")
    ap.add_argument("--no-digest", action="store_true", help="只核对条目，不核对头条 / 速读 / 解读")
    args = ap.parse_args(argv)
    if not os.environ.get("OPENAI_API_KEY"):
        print("需要 OPENAI_API_KEY（本机：set -a; source .env; set +a）", file=sys.stderr)
        return 1
    import generate_brief as G
    model = os.environ.get("FACT_CHECK_MODEL") or G.MODEL
    llm = lambda p, mt=None, label="?": G.call_openai(p, mt, label=label, model=model)  # noqa: E731
    ds = digests(args.date_from, args.date_to)
    if not ds:
        print(f"{args.date_from} ~ {args.date_to} 没有日报", file=sys.stderr)
        return 1
    print(f"回测 {len(ds)} 期（{model}）…")
    report = backtest(ds, llm, do_digest=not args.no_digest)
    s = summary(report)
    os.makedirs(args.out, exist_ok=True)
    stem = os.path.join(args.out, f"{args.date_from}_{args.date_to}")
    with open(stem + ".json", "w", encoding="utf-8") as f:
        json.dump({"summary": s, "model": model, "report": report}, f, ensure_ascii=False, indent=1)
    with open(stem + ".md", "w", encoding="utf-8") as f:
        f.write(to_markdown(report, s, model))
    print(f"✓ 报告：{stem}.md")
    print(json.dumps(s, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
