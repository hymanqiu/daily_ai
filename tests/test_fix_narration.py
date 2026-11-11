# -*- coding: utf-8 -*-
"""配音前修旁白（fix_narration.py）：模型确认的复述句才删、内容问题删对应那句、删不了的留着提醒、
作者改过的稿不动、report 模式只提醒、模型挂了不删、删完太短不删、重跑不重复删、成片质检接上。全部离线：模型是假的。"""

import os, sys, json, copy, tempfile
_HERE = os.path.dirname(os.path.abspath(__file__))
_ROOT = os.path.dirname(_HERE)
sys.path.insert(0, os.path.join(_ROOT, "scripts"))
os.chdir(_ROOT)

TMP = tempfile.mkdtemp(prefix="daily_ai_fix_narration_")
os.environ["DAILY_AI_DATA_DIR"] = TMP
os.environ.pop("NARRATION_FIX", None)
import fix_narration as F
import build_shotlist as BS
import check_video as C

ok = fail = 0
def check(name, cond, extra=""):
    global ok, fail
    if cond: ok += 1; print(f"  ✓ {name}")
    else:    fail += 1; print(f"  ✗ {name}  {extra}")

FILL = "这家公司同时公布了新的定价方案和上线时间表，开发者可以在控制台里申请试用资格。" * 10
SL = {"date": "2026-10-29", "narration_chars": 0, "warnings": ["第 3 镜疑似复述（没有新事实，删掉这句即可）：「这次开放的是公开预览版的改进版本。」", "别的提示"],
      "stories": [{"id": "s1", "title": "A", "url": "https://e.com/1"}, {"id": "s2", "title": "B", "url": "https://e.com/2"}],
      "shots": [
          {"id": 1, "kind": "hook", "narration": "Mistral 开放新版模型权重。官方称每任务少用 47% 词元。"},
          {"id": 2, "kind": "chapter", "story": "s1", "narration": "首先，Mistral Large 4 开放权重。这是公开预览版的改进版本。"},
          {"id": 3, "kind": "screenshot", "story": "s1", "narration": "Mistral 公开预览版本月上线。这次开放的是公开预览版的改进版本。" + FILL},
          {"id": 4, "kind": "screenshot", "story": "s2", "narration": "GitHub 每月合并 2.2 亿次拉取请求。"},
          {"id": 5, "kind": "screenshot", "story": "s2", "narration": "开发者数量同比增长 40%。平台上的仓库总数达到 9 亿个。" + FILL},
          {"id": 6, "kind": "outro", "narration": "全文和订阅入口在简介里。以上就是今天的一手 AI 日报，我们明天见。"}]}
SL["narration_chars"] = sum(BS.narration_len(s["narration"]) for s in SL["shots"])
BS.restated_sentences = lambda shots: [(i, x) for i, s in enumerate(shots, 1)
                                       for x in F.sentences(s["narration"]) if x.startswith("这次开放的是") or x.startswith("这是公开")]

def llm_of(obj, seen=None):
    def llm(prompt, label=""):
        if seen is not None:
            seen.append(prompt)
        return json.dumps(obj, ensure_ascii=False)
    return llm

print("1. 找句子 / 能不能删")
sh = SL["shots"]
check("模型引半句也能找到那一句", F.find_sentence(sh, "仓库总数达到 9 亿", "s2") == (4, 1))
check("引文太短（< 6 字）不认", F.find_sentence(sh, "9 亿个", "s2") is None)
check("找不到 → None", F.find_sentence(sh, "完全不存在的一句话内容", "s1") is None)
check("只有一句的镜头不删", "只剩这一句" in F.droppable(sh[3], 0))
check("两句的镜头已经要删一句 → 另一句不能再删（镜头不能删空）", F.droppable(sh[1], 1) == "" and "只剩这一句" in F.droppable(sh[1], 1, planned=1))
q = {"kind": "screenshot", "narration": "他说：“我们会开源。”随后公布了时间表。官方称下月上线。"}
check("引号里的句子不拆（「我们会开源。」后面紧跟 ”）", "引号" in F.droppable(q, 0) and "引号" in F.droppable(q, 1) and F.droppable(q, 2) == "", [F.droppable(q, j) for j in range(3)])
check("章节第一句（过渡语）不删、第二句能删", F.droppable(sh[1], 0) and F.droppable(sh[1], 1) == "")
check("结束语不动", F.droppable(sh[5], 0) == "结束语不动")

print("2. 模型确认的复述才删；内容问题删那一句")
s = copy.deepcopy(SL); seen = []
rec = F.run(s, {}, llm=llm_of({"issues": [{"story": "s2", "problem": "原文是 8 亿", "quote": "平台上的仓库总数达到 9 亿个"}],
                               "restated": ["R2"]}, seen))
check("prompt 里列出代码标的复述句（R1 / R2）", "R1（s1）：这是公开预览版的改进版本。" in seen[0] and "R2（s1）：这次开放的是" in seen[0], seen[0][-600:])
check("prompt 要求输出 restated", '"restated"' in seen[0])
check("R2 删了、R1（模型说会丢信息）没删", "这次开放的是" not in s["shots"][2]["narration"] and "这是公开预览版" in s["shots"][1]["narration"])
check("内容问题那一句删了，同镜其他句子还在", "9 亿" not in s["shots"][4]["narration"] and "40%" in s["shots"][4]["narration"])
check("记录：删了 2 句、写明原因、按镜头排序", [(d["shot"], d["why"]) for d in rec["dropped"]] == [(3, "复述（没有新事实）"), (5, "内容：原文是 8 亿")], rec)
check("朗读版跟着改", "9 亿" not in s["shots"][4]["tts_text"])
check("字数重算", s["narration_chars"] == sum(BS.narration_len(x["narration"]) for x in s["shots"]) < SL["narration_chars"])
check("核过了：疑似复述提示都拿掉，别的提示留着", s["warnings"] == ["别的提示"], s["warnings"])
check("reviewed = True", rec["reviewed"] and s["narration_fix"] is rec)

print("3. 删不了的留着提醒")
s = copy.deepcopy(SL)
rec = F.run(s, {}, llm=llm_of({"issues": [{"story": "s2", "problem": "数字不对", "quote": "GitHub 每月合并 2.2 亿次拉取请求"},
                                          {"story": "s1", "problem": "残句", "quote": "这一句根本不在旁白里出现过"}], "restated": []}))
check("唯一一句的镜头：不删、留着说明原因", any("只剩这一句" in k for k in rec["kept"]) and "2.2 亿" in s["shots"][3]["narration"], rec["kept"])
check("旁白里找不到的引文：不删、留着", any("没找到这句" in k for k in rec["kept"]), rec["kept"])
s = copy.deepcopy(SL)
many = [{"story": "s2", "problem": f"问题{i}", "quote": "开发者数量同比增长 40%"} for i in range(4)]
rec = F.run(s, {}, llm=llm_of({"issues": many, "restated": []}))
check(f"模型一次报 > {F.MAX_CONTENT_DROPS} 处：一句不删，全部留着提醒", not rec["dropped"] and len(rec["kept"]) == 5 and "看走眼" in rec["kept"][-1])

print("4. 作者改过 / report / 模型挂了 / 没 key / 删完太短")
ASK = {"issues": [{"story": "s2", "problem": "原文是 8 亿", "quote": "平台上的仓库总数达到 9 亿个"}], "restated": ["R2"]}
s = copy.deepcopy(SL); s["edited"] = True
rec = F.run(s, {}, llm=llm_of(ASK))
check("作者改过的稿：一个字不动，全部进提醒", s["shots"] == SL["shots"] and not rec["dropped"] and all("作者改过" in k for k in rec["kept"][:2]), rec)
s = copy.deepcopy(SL)
rec = F.run(s, {}, llm=llm_of(ASK), fix_mode="report")
check("report：只提醒不删", s["shots"] == SL["shots"] and len(rec["kept"]) == 2 and "report" in rec["kept"][0])
s = copy.deepcopy(SL)
def boom(p, label=""): raise RuntimeError("接口 500")
rec = F.run(s, {}, llm=boom)
check("模型挂了：不删、不算核过、复述提示原样留在分镜里", s == dict(SL, narration_fix=rec) and not rec["reviewed"] and "500" in rec["note"], rec)
s = copy.deepcopy(SL); os.environ.pop("OPENAI_API_KEY", None)
rec = F.run(s, {})
check("没有 OPENAI_API_KEY：不删、写明原因", not rec["reviewed"] and "OPENAI_API_KEY" in rec["note"] and s["shots"] == SL["shots"])
s = copy.deepcopy(SL)
for x in s["shots"]:
    x["narration"] = x["narration"].replace(FILL, "")
rec = F.run(s, {}, llm=llm_of(ASK))
check(f"删完低于 {BS.TOTAL_HARD_MIN} 字：一句不删", not rec["dropped"] and all("没删" in k for k in rec["kept"]), rec["kept"])

print("5. 重跑 / 命令行 / 复用分镜")
s = copy.deepcopy(SL)
F.run(s, {}, llm=llm_of(ASK))
rec = F.run(s, {}, llm=llm_of({"issues": [], "restated": []}))
check("同一期重跑：之前删过的记录留着、不重复删", len(rec["dropped"]) == 2 and s["shots"][4]["narration"].count("40%") == 1)
P = os.path.join(TMP, "video_2026-10-29.json")
json.dump(SL, open(P, "w"), ensure_ascii=False)
json.dump({"date": "2026-10-29", "themes": []}, open(os.path.join(TMP, "digest_2026-10-29.json"), "w"))
BS.call_llm = llm_of(ASK); os.environ["OPENAI_API_KEY"] = "x"
F.main([P, "--dry-run"])
check("--dry-run 不写文件", "narration_fix" not in json.load(open(P)))
F.main([P])
d = json.load(open(P))
check("写回分镜表", len(d["narration_fix"]["dropped"]) == 2 and "9 亿" not in d["shots"][4]["narration"])
os.environ["NARRATION_FIX"] = "off"
json.dump(SL, open(P, "w"), ensure_ascii=False)
F.main([P])
check("NARRATION_FIX=off：整步跳过", "narration_fix" not in json.load(open(P)))
os.environ.pop("NARRATION_FIX")
check("模式：默认 on、乱写当 on", F.mode() == "on")
src = open(os.path.join(_ROOT, "scripts", "build_shotlist.py"), encoding="utf-8").read()
check("--reuse 重新校验时带上 narration_fix 记录，但 reviewed 清掉（这次没核过，成片质检要自己核）",
      'new["narration_fix"] = dict(sl["narration_fix"], reviewed=False)' in src)
s2 = copy.deepcopy(SL)
F.run(s2, {}, llm=llm_of({"issues": [], "restated": [1, "r2"]}))
s3 = copy.deepcopy(SL)
rec3 = F.run(s3, {}, llm=llm_of({"issues": "没有问题", "restated": "R12"}))
check("模型把列表写成字符串：当没有（\"R12\" 不会被逐字拆成 R1 / R2 误删）", not rec3["dropped"] and rec3["reviewed"] and s3["shots"] == SL["shots"], rec3)
check("模型把 restated 写成数字 / 小写也认", "这次开放的是" not in s2["shots"][2]["narration"] and "这是公开预览版" not in s2["shots"][1]["narration"])
s2 = copy.deepcopy(SL)
F.run(s2, {}, llm=llm_of({"issues": [{"story": "s1", "problem": "x", "quote": "首先，Mistral Large 4 开放权重"}], "restated": ["R1"]}))
check("章节第一句 + 第二句都被标：第一句（过渡语）不删、第二句删，镜头不空", s2["shots"][1]["narration"] == "首先，Mistral Large 4 开放权重。",
      s2["shots"][1]["narration"])

print("6. 成片质检接上")
s = copy.deepcopy(SL)
F.run(s, {}, llm=llm_of({"issues": [{"story": "s2", "problem": "数字不对", "quote": "GitHub 每月合并 2.2 亿次拉取请求"},
                                    {"story": "s2", "problem": "原文是 8 亿", "quote": "平台上的仓库总数达到 9 亿个"}], "restated": []}))
s["audio"] = s["video"] = {}
P2 = os.path.join(TMP, "video_qc.json"); json.dump(s, open(P2, "w"), ensure_ascii=False)
called = []
C.content_review = lambda *a, **k: called.append(1) or ([], "")
sys.argv = ["check_video.py", P2, "--no-email"]
C.main()
q = json.load(open(P2))["qc"]
check("配音前核过了：成片质检不再跑一遍内容核对", not called)
check("删掉的进 qc.fixed（✂️）", len(q.get("fixed") or []) == 1 and "9 亿" in q["fixed"][0], q)
check("删不了的进警告（配音前核对：…）", any(w.startswith("配音前核对：") and "只剩这一句" in w for w in q["warnings"]), q["warnings"])
subj, body = C.render_email(s, [], ["x"], "https://e.com", q["fixed"])
check("提醒里单列「配音前已自动删掉」", "配音前已自动删掉" in body and "9 亿" in body)
wf = open(os.path.join(_ROOT, ".github", "workflows", "news-video.yml"), encoding="utf-8").read()
i_fix, i_cap, i_tts = wf.find("python scripts/fix_narration.py"), wf.find("python scripts/capture_shots.py"), wf.find("python scripts/build_video_audio.py")
check("工作流：分镜表之后、抓画面 / 配音之前跑；失败不阻断", 0 < i_fix < i_cap < i_tts and "NARRATION_FIX: ${{ vars.NARRATION_FIX || 'on' }}" in wf
      and "continue-on-error: true" in wf[wf.rfind("- name:", 0, i_fix):i_fix])

print("7. 只删一截（11-10：出处说错了、价格是对的，删整句把价格也删没了）")
AA = "据Artificial Analysis发布的信息，新版每百万输入词元收费8美元，输出词元收费40美元。"
KEEP = "新版每百万输入词元收费8美元，输出词元收费40美元。"
check("fix 只从原句删字 → 能用", F.trim_of(AA, KEEP) == KEEP)
check("fix 删到半截没句号 → 补上原句的句号", F.trim_of(AA, KEEP[:-1]) == KEEP)
check("fix 改了字（换了出处）→ 不能用", F.trim_of(AA, "据Anthropic发布的信息，" + KEEP) is None)
check("fix 调了顺序 → 不能用", F.trim_of(AA, "新版收费40美元，8美元输入。") is None)
check("fix 太短（< 6 字）/ 空 / 和原句一样 → 不能用", F.trim_of(AA, "收费8美元。") is None and F.trim_of(AA, "") is None and F.trim_of(AA, AA) is None)
check("原句开头是过渡语：fix 把过渡语也删了 → 不能用（换下一件新闻要说出来）",
      F.trim_of("首先，Mistral 开放权重，据说是最强的。", "Mistral 开放权重。") is None
      and F.trim_of("首先，Mistral 开放权重，据说是最强的。", "首先，Mistral 开放权重。") == "首先，Mistral 开放权重。")
s7 = copy.deepcopy(SL)
s7["shots"][3]["narration"] = AA + "词元是模型处理文字的基本单位。"
seen7 = []
rec7 = F.run(s7, {}, llm=llm_of({"issues": [{"story": "s2", "problem": "日报原文没提 Artificial Analysis", "quote": AA, "fix": KEEP}],
                                 "restated": []}, seen7))
check("prompt 要求每个问题给 fix（只删字）", '"fix"' in seen7[0] and "只删字" in seen7[0])
check("只删出处那一截：价格留着、后面的术语解释也留着", s7["shots"][3]["narration"] == KEEP + "词元是模型处理文字的基本单位。", s7["shots"][3]["narration"])
check("记录里有原句和删成什么", rec7["dropped"] == [{"shot": 4, "sentence": AA, "why": "内容：日报原文没提 Artificial Analysis", "now": KEEP}], rec7["dropped"])
s7 = copy.deepcopy(SL)
rec7 = F.run(s7, {}, llm=llm_of({"issues": [{"story": "s2", "problem": "数字不对", "quote": "GitHub 每月合并 2.2 亿次拉取请求",
                                             "fix": "GitHub 每月合并拉取请求。"}], "restated": []}))
check("这一镜只有这一句：整句删不了，但能删一截 → 删一截", s7["shots"][3]["narration"] == "GitHub 每月合并拉取请求。" and rec7["dropped"][0]["now"], s7["shots"][3])
s7 = copy.deepcopy(SL)
rec7 = F.run(s7, {}, llm=llm_of({"issues": [{"story": "s2", "problem": "原文是 8 亿", "quote": "平台上的仓库总数达到 9 亿个",
                                             "fix": "平台上的仓库总数达到 8 亿个。"}], "restated": []}))
check("fix 偷偷改了数字（9 → 8，不是只删字）→ 不用它，照旧整句删", "8 亿" not in s7["shots"][4]["narration"] and "9 亿" not in s7["shots"][4]["narration"]
      and "now" not in rec7["dropped"][0], (s7["shots"][4]["narration"][:40], rec7["dropped"]))
s7["audio"] = s7["video"] = {}
s7["narration_fix"]["dropped"].append({"shot": 4, "sentence": AA, "why": "出处不对", "now": KEEP})
P7 = os.path.join(TMP, "video_qc7.json"); json.dump(s7, open(P7, "w"), ensure_ascii=False)
sys.argv = ["check_video.py", P7, "--no-email"]
C.main()
q7 = json.load(open(P7))["qc"]
check("成片质检：删一截的写成「把「…」删成「…」」", any("删成「新版每百万" in x for x in q7.get("fixed") or []), q7.get("fixed"))

print(f"\n{ok} passed, {fail} failed")
sys.exit(1 if fail else 0)
