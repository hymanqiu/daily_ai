# -*- coding: utf-8 -*-
"""审核「我的判断」的填表入口：scripts/set_take.py + .github/workflows/review.yml。

核心不变量：
  1. 只改 my_take，digest 其他字段一个字不动；
  2. 不选「批准」就不会对外显示，也不会误撤回已批准的；
  3. 表单输入只经 env 进脚本，绝不出现在任何工作流 run 的文本里。
全部离线，不联网、不需要密钥，只在临时目录里写文件。
"""

# ── 路径自举 ──
import os, sys, tempfile
_HERE = os.path.dirname(os.path.abspath(__file__))
_ROOT = os.path.dirname(_HERE)
sys.path.insert(0, os.path.join(_ROOT, "scripts"))
os.chdir(_ROOT)
_TMP = os.path.join(tempfile.gettempdir(), "daily_ai_tests")
os.makedirs(_TMP, exist_ok=True)
os.environ["YOUTUBE_CACHE_PATH"] = os.path.join(_TMP, "yt_cache_test.json")
import io, re, json, copy, glob, shutil, datetime, subprocess

import digest_take as DT
import set_take as ST
import generate_brief as G

ok = fail = 0
def check(name, cond, extra=""):
    global ok, fail
    if cond: ok += 1; print(f"  ✓ {name}")
    else:    fail += 1; print(f"  ✗ {name}  {extra}")

def raises(fn, needle=""):
    try: fn()
    except ST.TakeError as e: return needle in str(e)
    return False

BASE_PATH = os.path.join(_ROOT, "data", "digest_2026-10-01.json")
BASE_RAW = io.open(BASE_PATH, encoding="utf-8").read()
BASE = json.loads(BASE_RAW)
ZH, EN = "AI 起草的中文判断。", "The AI-drafted take."
NOW = datetime.datetime(2026, 10, 2, 18, 30, 0, tzinfo=datetime.timezone.utc)

def digest(take="draft"):
    d = copy.deepcopy(BASE); d.pop("my_take", None)
    if take == "draft":    d["my_take"] = {"zh": ZH, "en": EN, "approved": False}
    elif take == "approved": d["my_take"] = {"zh": ZH, "en": EN, "approved": True, "approved_at": "2026-10-01T20:00:00Z"}
    elif take is not None: d["my_take"] = take
    return d

# ── 1. 留空 = 保留草稿；三种操作 ────────────────────────────────
print("1. 留空保留草稿 · 三种操作")
t, notes, changed = ST.apply_take(digest(), "", "", "save")
check("save + 全留空：文字与状态都不变、文件无需改写", (t["zh"], t["en"], t["approved"]) == (ZH, EN, False) and not changed and not notes)
t, notes, changed = ST.apply_take(digest(), "", "", "approve", now=NOW)
check("approve + 全留空：原样批准草稿", (t["zh"], t["en"]) == (ZH, EN) and t["approved"] is True and changed)
check("approve 记下 approved_at（UTC）", t.get("approved_at") == "2026-10-02T18:30:00Z")
check("原样批准不留 ai_draft（文字没改过）", "ai_draft" not in t)
t, _, _ = ST.apply_take(digest(), "我自己的判断。", "My own take.", "save")
check("save + 改文字：存下文字但仍是草稿（不对外）", t["zh"] == "我自己的判断。" and t["en"] == "My own take." and t["approved"] is False)
check("第一次改写时留档 AI 原稿", t.get("ai_draft") == {"zh": ZH, "en": EN})
d2 = digest(); d2["my_take"] = t
t2, _, _ = ST.apply_take(d2, "再改一版。", "Second edit.", "save")
check("再次改写不覆盖 ai_draft（留的始终是 AI 原稿）", t2["ai_draft"] == {"zh": ZH, "en": EN})

t, _, changed = ST.apply_take(digest("approved"), "改个错字。", "Fix a typo.", "save")
check("对已批准的判断 save：改了文字但**不会**被撤回", t["approved"] is True and t["zh"] == "改个错字。" and changed)
check("已批准再改：approved_at 保持、且不把人写的东西当 AI 原稿留档",
      t.get("approved_at") == "2026-10-01T20:00:00Z" and "ai_draft" not in t)
t, _, _ = ST.apply_take(digest("approved"), "", "", "unapprove")
check("unapprove：改回草稿并清掉 approved_at，文字保留", t["approved"] is False and "approved_at" not in t and t["zh"] == ZH)
t, _, changed = ST.apply_take(digest("approved"), "", "", "approve", now=NOW)
check("对已批准的再 approve：幂等（approved_at 不被刷新、文件无需改写）", t["approved_at"] == "2026-10-01T20:00:00Z" and not changed)
for bad in ("true", 1, "yes", None):
    t, _, _ = ST.apply_take(digest({"zh": ZH, "en": EN, "approved": bad}), "", "", "save")
    check(f"approved={bad!r}（非布尔 true）+ save → 仍按未审核处理并归一成 False", t["approved"] is False)

# ── 2. 批准门控与渲染门控对得上 ─────────────────────────────────
print("2. 批准门控")
d = digest(); d["my_take"], _, _ = ST.apply_take(d, "", "", "save")
check("save 之后 digest_take 仍不放行", DT.approved_take(d, "zh") == "" and not DT.is_approved(d))
d = digest(); d["my_take"], _, _ = ST.apply_take(d, "", "", "approve", now=NOW)
check("approve 之后 digest_take 放行中英文", DT.approved_take(d, "zh") == ZH and DT.approved_take(d, "en") == EN)
d["my_take"], _, _ = ST.apply_take(d, "", "", "unapprove")
check("unapprove 之后 digest_take 不再放行", DT.approved_take(d, "zh") == "")
check("action 留空 → 按 save（最安全的默认）", ST.parse_action("") == "save" and ST.parse_action("  ") == "save")
check("action 接受表单里的中文选项", ST.parse_action("批准并发布") == "approve" and ST.parse_action("撤回（改回草稿）") == "unapprove"
      and ST.parse_action("只保存（审核状态不变）") == "save")
check("未知 action → 报错（不猜）", raises(lambda: ST.parse_action("publish"), "action") and raises(lambda: ST.parse_action("true"), "action"))

# ── 3. 中英一致性与空值 ─────────────────────────────────────────
print("3. 中英一致性 · 空值")
t, notes, _ = ST.apply_take(digest(), "我把中文改了。", "", "approve", now=NOW)
check("改了中文却没填英文：英文被清空（不让没看过的 AI 英文署名）", t["en"] == "" and t["approved"] is True)
check("…并明确告警两条：英文已清空 / 英文页不显示", len(notes) == 2 and any("清空" in n for n in notes) and any("英文为空" in n for n in notes), notes)
check("…AI 原稿（含被清掉的英文）有留档", t["ai_draft"] == {"zh": ZH, "en": EN})
t, notes, _ = ST.apply_take(digest("approved"), "给已发布的判断改个错字。", "", "save")
check("已批准的判断只改中文：英文是你批准过的 → 保留，不把英文页的判断弄没", t["en"] == EN and t["approved"] is True)
check("…但提醒核对中英文是否仍一致", len(notes) == 1 and "请确认" in notes[0], notes)
edited = digest({"zh": "我写的中文。", "en": "My own English.", "approved": False, "ai_draft": {"zh": ZH, "en": EN}})
t, notes, _ = ST.apply_take(edited, "中文再改一版。", "", "approve", now=NOW)
check("亲手改过的英文（有 ai_draft 留档）：只改中文时保留英文并提醒", t["en"] == "My own English." and any("请确认" in n for n in notes))
cleared = digest({"zh": "我写的中文。", "en": "", "approved": False, "ai_draft": {"zh": ZH, "en": EN}})
t, notes, _ = ST.apply_take(cleared, "中文再改一版。", "", "save")
check("英文早已清空的草稿再改中文：英文仍为空、草稿状态不重复告警", t["en"] == "" and not notes)
t, notes, _ = ST.apply_take(digest(), ZH + "  ", "", "approve", now=NOW)
check("重新填了一遍相同的中文（仅空白不同）：不算改动，英文保留", t["en"] == EN and not notes)
t, notes, _ = ST.apply_take(digest(), "", "Only English edited.", "approve", now=NOW)
check("只改英文：中文保留", t["zh"] == ZH and t["en"] == "Only English edited." and not notes)
check("批准但中文为空 → 报错，不静默批准空判断",
      raises(lambda: ST.apply_take(digest({"zh": "", "en": EN, "approved": False}), "", "", "approve"), "中文判断为空"))
t, notes, _ = ST.apply_take(digest({"zh": ZH, "en": "", "approved": False}), "", "", "approve", now=NOW)
check("批准但英文为空 → 放行并告警（英文页不显示）", t["approved"] is True and any("英文为空" in n for n in notes))
t, notes, _ = ST.apply_take(digest({"zh": ZH, "en": "", "approved": False}), "", "", "save")
check("草稿状态下英文为空不告警（还没对外）", not notes)
check("空白折叠：换行/多空格/全角空格 → 单个空格", ST.apply_take(digest(), " 第一句。\n\n 第二句。　第三句。 ", "a\t b\n c", "save")[0]["zh"]
      == "第一句。 第二句。 第三句。")
t, _, _ = ST.apply_take(digest(), "正​常‮文字﻿", "ok", "save")
check("去掉零宽空格 / 双向控制符 / BOM", t["zh"] == "正常文字")

# ── 4. 长度上限 ─────────────────────────────────────────────────
print("4. 长度上限（digest_take.TAKE_MAX_CHARS）")
L = DT.TAKE_MAX_CHARS
check("zh 刚好等于上限 → 通过", ST.apply_take(digest(), "长" * L, "ok", "save")[0]["zh"] == "长" * L)
check("zh 超过上限 → 报错", raises(lambda: ST.apply_take(digest(), "长" * (L + 1), "ok", "save"), "过长"))
check("en 超过上限 → 报错", raises(lambda: ST.apply_take(digest(), "", "x" * (L + 1), "approve"), "en 过长"))
check("现有文字已超长时原样批准 → 报错（不批准一个渲染不出来的判断）",
      raises(lambda: ST.apply_take(digest({"zh": "长" * (L + 1), "en": EN, "approved": False}), "", "", "approve"), "过长"))
check("起草与审核用同一个校验：parse_take 也按 text_problem",
      G.parse_take({"zh": "长" * (L + 1), "en": "b"}) is None and G.parse_take({"zh": "长" * L, "en": "b"}) is not None)
check("text_problem：空 / 超长 / 合格", DT.text_problem("") and DT.text_problem("x" * (L + 1)) and DT.text_problem("好") == "")

# ── 5. 没有 my_take / 形态不对 ──────────────────────────────────
print("5. 没有 my_take / 形态不对")
check("没有 my_take 且什么都没填 → 清晰报错", raises(lambda: ST.apply_take(digest(None), "", "", "approve"), "没有 my_take"))
check("没有 my_take 且只填了 en → 报错（至少要 zh）", raises(lambda: ST.apply_take(digest(None), "", "English", "approve"), "至少填写 zh"))
t, notes, changed = ST.apply_take(digest(None), "新建的判断。", "A new take.", "approve", now=NOW)
check("没有 my_take 但填了 zh+en → 新建", t == {"zh": "新建的判断。", "en": "A new take.", "approved": True, "approved_at": "2026-10-02T18:30:00Z"} and changed and not notes)
t, _, _ = ST.apply_take(digest(None), "新建的判断。", "A new take.", "save")
check("新建 + save → 草稿", t == {"zh": "新建的判断。", "en": "A new take.", "approved": False})
for weird in ("一段字符串", ["a"], 42):
    t, _, _ = ST.apply_take(digest(weird), "修好它。", "Fix it.", "save")
    check(f"my_take 形态不对（{type(weird).__name__}）→ 填了文字就重建、不抛异常", t == {"zh": "修好它。", "en": "Fix it.", "approved": False})
check("apply_take 不改传入的 digest", (lambda d: (ST.apply_take(d, "x。", "y", "approve"), d["my_take"] == {"zh": ZH, "en": EN, "approved": False})[1])(digest()))

# ── 6. 日期与定位 ───────────────────────────────────────────────
print("6. 日期校验与定位 digest")
DD = os.path.join(_TMP, "set_take_data"); shutil.rmtree(DD, ignore_errors=True); os.makedirs(DD)
for name in ("digest_2026-09-30.json", "digest_2026-10-01.json"):
    json.dump(digest(), io.open(os.path.join(DD, name), "w", encoding="utf-8"), ensure_ascii=False, indent=2)
for junk in ("digest_latest.json", "digest_2026-10-02.json.bak", "x_thread_2026-10-05.md", "fb_2026-12-31.json"):
    io.open(os.path.join(DD, junk), "w").write("{}")
check("date 留空 → 最新一期（忽略不合命名的文件）", os.path.basename(ST.resolve_digest(DD, "")) == "digest_2026-10-01.json")
check("date 指定 → 对应那期", os.path.basename(ST.resolve_digest(DD, " 2026-09-30 ")) == "digest_2026-09-30.json")
for bad in ("2026-10-1", "20261001", "2026/10/01", "2026-10-01.json", "../2026-10-01", "2026-10-01; rm -rf /",
            "$(whoami)", "`id`", "2026-10-01\nx", "２０２６-10-01", "latest"):
    check(f"非法日期 {bad!r} → 报格式错", raises(lambda b=bad: ST.resolve_digest(DD, b), "YYYY-MM-DD"))
for bad in ("2026-13-01", "2026-02-30", "9999-99-99", "0000-00-00"):
    check(f"格式对但不是真日期 {bad} → 报错", raises(lambda b=bad: ST.resolve_digest(DD, b), "真实存在"))
check("日期合法但没有这一期 → 报错并提示最新一期是哪天", raises(lambda: ST.resolve_digest(DD, "2026-08-01"), "现有最新一期是 2026-10-01"))
EMPTY = os.path.join(_TMP, "set_take_empty"); shutil.rmtree(EMPTY, ignore_errors=True); os.makedirs(EMPTY)
check("目录里一期都没有 → 清晰报错", raises(lambda: ST.resolve_digest(EMPTY, ""), "还没有任何 digest"))
check("目录不存在 → 清晰报错（不抛 OSError）", raises(lambda: ST.resolve_digest(os.path.join(_TMP, "nope_dir"), ""), "找不到 digest"))

# ── 7. 命令行：其他字段不动 / 格式一致 / 输出不含用户文字 ──────────
print("7. 命令行端到端（只走 env，模拟工作流）")
def run(env=None, *args, data=None):
    base = {k: v for k, v in os.environ.items() if not k.startswith(("TAKE_", "GITHUB_"))}
    return subprocess.run([sys.executable, "scripts/set_take.py", "--data-dir", data or DD, *args],
                          capture_output=True, text=True, env={**base, **(env or {})})
def fresh(take="draft", newline=False):
    """重置 10-01 那期：内容 = 真实 digest + 指定的 my_take；格式与 generate_brief 写出的一致。"""
    p = os.path.join(DD, "digest_2026-10-01.json")
    io.open(p, "w", encoding="utf-8").write(json.dumps(digest(take), ensure_ascii=False, indent=2) + ("\n" if newline else ""))
    return p
def load(p): return json.load(io.open(p, encoding="utf-8"))

check("真实 digest 往返无损（load→dump 与仓库里的文件逐字节相同，是「其他字段不动」的前提）",
      json.dumps(BASE, ensure_ascii=False, indent=2) == BASE_RAW.rstrip("\n"))
p = fresh(); before = io.open(p, encoding="utf-8").read()
OUT = os.path.join(_TMP, "set_take_gh_output.txt"); SUM = os.path.join(_TMP, "set_take_gh_summary.md")
for f in (OUT, SUM):
    if os.path.exists(f): os.remove(f)
NEW_ZH, NEW_EN = "我更关心权限，而不是跑分。", "I care more about permissions than benchmarks."
r = run({"TAKE_ZH": NEW_ZH, "TAKE_EN": NEW_EN, "TAKE_ACTION": "批准并发布", "TAKE_DATE": "",
         "GITHUB_OUTPUT": OUT, "GITHUB_STEP_SUMMARY": SUM})
after_raw = io.open(p, encoding="utf-8").read(); after = json.loads(after_raw)
check("退出码 0", r.returncode == 0, r.stderr)
check("my_take 已按输入改写并批准", after["my_take"]["zh"] == NEW_ZH and after["my_take"]["en"] == NEW_EN and after["my_take"]["approved"] is True)
check("其他字段原样：除 my_take 外逐键相等", {k: v for k, v in after.items() if k != "my_take"} == {k: v for k, v in load(BASE_PATH).items() if k != "my_take"})
check("键的顺序不变", list(after.keys()) == list(json.loads(before).keys()))
exp = json.loads(before); exp["my_take"] = after["my_take"]
check("写回格式与现有一致（ensure_ascii=False, indent=2）：除 my_take 外逐字节相同",
      after_raw == json.dumps(exp, ensure_ascii=False, indent=2) and "\\u" not in after_raw and NEW_ZH in after_raw)
check("没有残留临时文件", not glob.glob(os.path.join(DD, "*.tmp")))
check("别的期次没被碰", load(os.path.join(DD, "digest_2026-09-30.json"))["my_take"] == {"zh": ZH, "en": EN, "approved": False})
out_txt = io.open(OUT, encoding="utf-8").read()
check("GITHUB_OUTPUT 给出路径 / 日期 / 操作 / 状态", "date=2026-10-01\n" in out_txt and "action=approve\n" in out_txt
      and "changed=true\n" in out_txt and "approved=true\n" in out_txt and re.search(r"^digest=.*digest_2026-10-01\.json$", out_txt, re.M))
check("GITHUB_OUTPUT 里没有用户文字（那是注入面）", NEW_ZH not in out_txt and NEW_EN not in out_txt and "权限" not in out_txt)
sum_txt = io.open(SUM, encoding="utf-8").read()
check("Job Summary 回显最终生效的中英文与状态", NEW_ZH in sum_txt and NEW_EN in sum_txt and "已审核" in sum_txt)

p = fresh(newline=True)
r = run({"TAKE_ACTION": "approve"})
check("原文件以换行结尾 → 写回后仍以换行结尾", r.returncode == 0 and io.open(p, encoding="utf-8").read().endswith("}\n"))
p = fresh(); before = io.open(p, encoding="utf-8").read(); os.remove(OUT)
r = run({"TAKE_ACTION": "", "GITHUB_OUTPUT": OUT})
check("全留空 + 默认操作：文件逐字节不变（等同只重发）", r.returncode == 0 and io.open(p, encoding="utf-8").read() == before
      and "changed=false" in io.open(OUT, encoding="utf-8").read(), r.stderr)

# 失败路径：文件不能被动到，退出码非 0，错误说人话
p = fresh(); before = io.open(p, encoding="utf-8").read()
for label, env, needle in (
    ("超长", {"TAKE_ZH": "长" * (L + 1), "TAKE_ACTION": "approve"}, "过长"),
    ("非法日期", {"TAKE_DATE": "2026-10-01; echo pwned", "TAKE_ACTION": "approve"}, "YYYY-MM-DD"),
    ("不存在的日期", {"TAKE_DATE": "2026-02-30", "TAKE_ACTION": "approve"}, "真实存在"),
    ("未知操作", {"TAKE_ACTION": "发布"}, "action"),
):
    r = run(env)
    check(f"{label} → 退出码非 0、错误清晰、文件没被动", r.returncode != 0 and needle in r.stderr and "Traceback" not in r.stderr
          and io.open(p, encoding="utf-8").read() == before, r.stderr[:200])
p = fresh({"zh": ZH, "en": EN, "approved": False}); d_no = load(p); d_no.pop("my_take"); json.dump(d_no, io.open(p, "w", encoding="utf-8"), ensure_ascii=False, indent=2)
r = run({"TAKE_ACTION": "approve"})
check("这一期没有 my_take 且没填文字 → 退出码非 0、清晰报错", r.returncode != 0 and "没有 my_take" in r.stderr and "my_take" not in load(p))
r = run({"TAKE_ACTION": "approve", "TAKE_ZH": "补一条。", "TAKE_EN": "Add one."})
check("…填了 zh+en → 新建，且追加在末尾、不打乱其他键", r.returncode == 0 and list(load(p).keys())[-1] == "my_take" and load(p)["my_take"]["approved"] is True)
io.open(os.path.join(DD, "digest_2026-10-01.json"), "w").write("{ broken json")
r = run({"TAKE_ACTION": "approve"})
check("digest 不是合法 JSON → 清晰报错、不抛堆栈", r.returncode != 0 and "不是合法 JSON" in r.stderr and "Traceback" not in r.stderr)

# 工作流命令注入：用户文字里塞 ::set-output / ::error，stdout 不得有以 :: 开头的行
p = fresh()
evil = "::set-output name=digest::/etc/passwd\n::error::pwned"
r = run({"TAKE_ZH": evil, "TAKE_EN": "::add-mask::x", "TAKE_ACTION": "save", "GITHUB_ACTIONS": "true"})
check("用户文字里的 :: 命令不会出现在 stdout 行首", r.returncode == 0 and not [l for l in r.stdout.splitlines() if l.startswith("::")], r.stdout)
r = run({"TAKE_ACTION": "发布", "GITHUB_ACTIONS": "true"})
check("在 Actions 里出错时给一条 ::error 注解（内容是我们自己的文案）", r.returncode != 0
      and [l for l in r.stdout.splitlines() if l.startswith("::error title=")] and "发布" not in r.stdout)

# --show：只看不改
p = fresh(); before = io.open(p, encoding="utf-8").read(); os.remove(SUM)
r = run({"GITHUB_STEP_SUMMARY": SUM, "GITHUB_SERVER_URL": "https://github.com", "GITHUB_REPOSITORY": "o/r"}, "--show")
sum_txt = io.open(SUM, encoding="utf-8").read()
check("--show：不改文件、退出码 0", r.returncode == 0 and io.open(p, encoding="utf-8").read() == before)
check("--show：Summary 里有待审核的草稿与填表入口链接", "待你审核" in sum_txt and ZH in sum_txt and EN in sum_txt
      and "https://github.com/o/r/actions/workflows/review.yml" in sum_txt)
p_none = fresh(); d_none = load(p_none); d_none.pop("my_take"); json.dump(d_none, io.open(p_none, "w", encoding="utf-8"), ensure_ascii=False, indent=2); os.remove(SUM)
r = run({"GITHUB_STEP_SUMMARY": SUM, "GITHUB_SERVER_URL": "https://github.com", "GITHUB_REPOSITORY": "o/r"}, "--show")
sum_none = io.open(SUM, encoding="utf-8").read()
check("--show：这一期没有草稿时不说「留空 = 保留草稿」，而是提示至少填中文", r.returncode == 0 and "没有 my_take" in sum_none
      and "至少填写中文" in sum_none and "保留上面的草稿" not in sum_none)
fresh("approved"); os.remove(SUM)
r = run({"GITHUB_STEP_SUMMARY": SUM, "GITHUB_SERVER_URL": "https://github.com", "GITHUB_REPOSITORY": "o/r"}, "--show")
check("--show：已审核的不再喊你去审核", "待你审核" not in io.open(SUM, encoding="utf-8").read() and "已审核" in io.open(SUM, encoding="utf-8").read())

# ── 8. 同日重跑日报不覆盖已审核的判断 ───────────────────────────
print("8. 与 generate_brief.keep_approved_take 配合")
p = fresh(); run({"TAKE_ZH": NEW_ZH, "TAKE_EN": NEW_EN, "TAKE_ACTION": "approve"})
rerun = {"date": "2026-10-01", "my_take": {"zh": "重跑出的新草稿", "en": "new draft", "approved": False}}
check("经 set_take 批准的判断，同日重跑被整体保留（含 approved_at / ai_draft）",
      G.keep_approved_take(rerun, p) and rerun["my_take"] == load(p)["my_take"] and rerun["my_take"]["zh"] == NEW_ZH)
p = fresh(); run({"TAKE_ZH": NEW_ZH, "TAKE_EN": NEW_EN, "TAKE_ACTION": "save"})
rerun = {"date": "2026-10-01", "my_take": {"zh": "重跑出的新草稿", "en": "new draft", "approved": False}}
check("只保存、没批准的草稿：重跑仍会换成新草稿（与原有约定一致）", not G.keep_approved_take(rerun, p) and rerun["my_take"]["zh"] == "重跑出的新草稿")

# ── 9. 工作流 YAML ──────────────────────────────────────────────
print("9. 工作流：注入安全 / 复用重建步骤 / 并发")
WF = {os.path.basename(f): io.open(f, encoding="utf-8").read() for f in sorted(glob.glob(".github/workflows/*.yml"))}
ap = WF.get("review.yml", "")
check("review.yml 存在且只能手动触发", "workflow_dispatch" in ap and "schedule" not in ap and "pull_request" not in ap)

# 所有工作流：inputs 表达式只允许出现在「KEY: ${{ inputs.x }}」这种 env 赋值行里。
ENV_LINE = re.compile(r"^\s+[A-Z][A-Z0-9_]*:\s*\$\{\{\s*inputs\.[a-z_]+(\s*\|\|\s*'[A-Za-z0-9_-]*')?\s*\}\}\s*(#.*)?$")   # 允许「|| '默认值'」（定时触发时没有 inputs）和行尾注释；仍然只能是 env 赋值行
INPUT_EXPR = re.compile(r"\$\{\{[^}]*\b(inputs|github\.event\.inputs)\b[^}]*\}\}")
for name, wf in WF.items():
    bad = [l.strip() for l in wf.splitlines() if INPUT_EXPR.search(l) and not ENV_LINE.match(l)]
    check(f"{name}: inputs 只经 env 进脚本，不出现在 run 文本里", not bad, bad)

def run_blocks(wf):
    """粗取每个 `run:` 的文本（单行或 | 块），用来断言 run 里没有表达式。不依赖 PyYAML。"""
    out, lines, i = [], wf.splitlines(), 0
    while i < len(lines):
        m = re.match(r"^(\s*)(?:- )?run:\s*(.*)$", lines[i])
        if m:
            indent, rest = len(m.group(1)), m.group(2)
            block = [rest]
            if rest.strip() in ("|", ">", "|-", ">-"):
                i += 1
                while i < len(lines) and (not lines[i].strip() or len(lines[i]) - len(lines[i].lstrip()) > indent):
                    block.append(lines[i]); i += 1
                i -= 1
            out.append("\n".join(block))
        i += 1
    return out
ap_runs = run_blocks(ap)
check("review.yml 的 run 取到了（解析器自检）", len(ap_runs) >= 6 and any("git commit" in b for b in ap_runs))
check("review.yml 的 run 文本里一个 ${{ }} 表达式都没有（全走 env）", not [b for b in ap_runs if "${{" in b], [b[:80] for b in ap_runs if "${{" in b])
check("四个表单输入都经 env 传给 set_take.py",
      all(f"TAKE_{k.upper()}: ${{{{ inputs.{k} }}}}" in ap for k in ("date", "zh", "en")) and "TAKE_ACTION: ${{ inputs.take_action }}" in ap and "run: python scripts/set_take.py\n" in ap)
check("提交步骤从脚本输出取路径与操作", "DIGEST: ${{ steps.take.outputs.digest }}" in ap and "ACTION: ${{ steps.take.outputs.action }}" in ap)

options = re.findall(r"^\s+- '([^']+)'\s*$", ap[ap.index("take_action:"):ap.index("publish:")], re.M)
check("表单的操作选项与脚本的 ACTION_LABELS 一一对应", sorted(options) == sorted(ST.ACTION_LABELS) and len(options) == 3, options)
default = re.search(r"default: '([^']+)'\s*\n\s+options:", ap)
check("表单默认操作是「只保存」（忘了选不会误发布）", default and ST.ACTION_LABELS.get(default.group(1)) == "save")
check("zh / en / date 都非必填、默认空（留空 = 保留 / 最新一期）", ap.count("required: false") == 3 and ap.count("default: ''") == 3)
check("发布字段默认「保持现状」，且选项与 publish_issue 的 PUBLISH_LABELS 一致",
      re.search(r"publish:\n(?:.*\n){1,4}?\s+default: '保持现状'", ap) is not None
      and sorted(re.findall(r"^\s+- '([^']+)'\s*$", ap[ap.index("publish:"):ap.index("date:")], re.M)) == sorted(__import__("publish_issue").PUBLISH_LABELS))

check("不重新生成内容、不装 Chromium；读者邮件只在本次刚发布时发", "generate_brief" not in ap and "playwright" not in ap.lower()
      and "if: steps.pub.outputs.published_now == 'true'" in ap and ap.index("published_now == 'true'") < ap.index("send_email.py"))
check("复用 republish 的重建步骤：微信（--keep-cover）/ 建站 / X thread", 'build_wechat.py "$DIGEST" --keep-cover' in ap
      and 'build_site.py "$DIGEST"' in ap and 'build_x_thread.py "$DIGEST"' in ap)
check("顺序：先改 JSON，再重建，再提交，最后部署",
      ap.index("set_take.py") < ap.index("build_wechat.py") < ap.index("build_site.py") < ap.index("build_x_thread.py")
      < ap.index("git commit") < ap.index("vercel deploy") < ap.index("send_email.py")
      and ap.index("set_take.py") < ap.index("publish_issue.py") < ap.index("build_wechat.py"))
check("提交步骤沿用 republish 的写法（两行 git add + rebase 重试）", "git add data/digest_*.json site/ site.manifest.json\n" in ap
      and 'git add "data/x_thread_*.md" 2>/dev/null || true' in ap and "git pull --rebase --autostash && git push" in ap)
check("有写仓库权限；X thread / 部署 / 发给订阅者 / 订阅者失败告警 / 触发日播 / 触发素材包 / 提交用量记录七步非阻断", "contents: write" in ap and ap.count("continue-on-error: true") == 7)
check("提交信息只用脚本输出（路径 / 操作 / 状态），不含用户文字", 'git commit -m "审核：$DIGEST（my_take=$ACTION · $STATUS）"' in ap
      and "STATUS: ${{ steps.pub.outputs.status }}" in ap)
def group(wf):
    m = re.search(r"^concurrency:\n\s+group:\s*(\S+)\n\s+cancel-in-progress:\s*(\w+)", wf, re.M)
    return m.groups() if m else None
check("review 与 republish 同一并发组、排队不取消", group(ap) == ("take-publish", "false") and group(WF["republish.yml"]) == ("take-publish", "false"))
check("每日出刊不进这个组（否则排队中的出刊可能被后来的审核任务取消）", "take-publish" not in WF["daily-ai.yml"])
check("republish.yml 保留为手改 JSON 后的备用入口，并指向新入口", "workflow_dispatch" in WF["republish.yml"] and "review.yml" in WF["republish.yml"])
check("每日出刊把草稿写进 Job Summary（手机上先看草稿再填表）", "set_take.py --show" in WF["daily-ai.yml"]
      and "TAKE_DATE: ${{ steps.gen.outputs.date }}" in WF["daily-ai.yml"])
eo = WF["email-only.yml"]
check("email-only.yml 的 date 也改成经 env + 格式校验", "INPUT_DATE: ${{ inputs.date }}" in eo and eo.count("${{ inputs.date }}") == 1
      and "[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9])" in eo)

# ── 10. 文档 ────────────────────────────────────────────────────
print("10. 文档与入口说明")
guide = io.open("部署指南.md", encoding="utf-8").read()
sec = guide[guide.index("### 「我的判断」"):guide.index("### X thread")]
check("部署指南「我的判断」一节介绍填表入口", "review.yml" in sec and "手机" in sec and all(lbl in sec for lbl in ST.ACTION_LABELS))
check("旧入口 approve-take.yml 已不存在、文档里也不再提", not os.path.exists(".github/workflows/approve-take.yml")
      and "approve-take" not in guide and "approve-take" not in io.open("README.md", encoding="utf-8").read())
check("…并保留 republish 作为手改 JSON 后的备用入口", "republish.yml" in sec and "备用" in sec)
check("…说明留空规则与「改中文不填英文会清空英文」", "留空" in sec and "清空" in sec)
check("…说明已批准/亲手改过的英文会保留，以及隔天审核要填日期", "保留" in sec and "请填上日期" in sec)
check("…写的字数上限与 TAKE_MAX_CHARS 一致", f"上限 {DT.TAKE_MAX_CHARS} 字" in sec)
readme = io.open("README.md", encoding="utf-8").read()
check("README 文件表列出新脚本与新工作流", "`scripts/set_take.py`" in readme and "`.github/workflows/review.yml`" in readme)
check("README 的 republish 一行标明是备用入口", re.search(r"republish\.yml`[^\n]*备用", readme) is not None)
doc = ST.__doc__
check("set_take.py 的 docstring 列出全部操作与参数", all(a in doc for a in ST.ACTIONS)
      and all(f in doc for f in ("--action", "--zh", "--en", "--date", "--show", "--data-dir")))
flags = set(re.findall(r'ap\.add_argument\("(--[a-z-]+)"', io.open("scripts/set_take.py", encoding="utf-8").read()))
check("argparse 的每个参数都在 docstring 用法里", flags and all(f in doc for f in flags), flags)

shutil.rmtree(DD, ignore_errors=True)
print(f"\n{ok} passed, {fail} failed")
sys.exit(1 if fail else 0)
