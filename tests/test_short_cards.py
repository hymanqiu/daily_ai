# -*- coding: utf-8 -*-
"""竖屏精修版的数字卡 / 引语卡 Remotion 动画（SHORT_FX_CARDS，video_fx/src/ShortCard.tsx）：
字画在片段里、ASS 不再叠；哪一张渲不出来，那一张回到 ffmpeg 底 + ASS 字；折行和 ASS 版一致。

全程离线、不起浏览器：Remotion / ffmpeg 都用替身。最后一段真渲染只在本机装了 video_fx 依赖并设了 VIDEO_FX_BROWSER 时跑。
"""
import os, sys, io, re, json, shutil, tempfile

_HERE = os.path.dirname(os.path.abspath(__file__))
_ROOT = os.path.dirname(_HERE)
sys.path.insert(0, os.path.join(_ROOT, "scripts"))
os.chdir(_ROOT)
os.environ["DAILY_AI_USAGE"] = "0"
_keep_browser = os.environ.get("VIDEO_FX_BROWSER")
for k in ("SHORT_FX_CARDS", "SHORT_FX_HOOK"):
    os.environ.pop(k, None)
TMP = tempfile.mkdtemp(prefix="daily_ai_short_cards_")

import build_short as BS, fx_clips as FX

ok = fail = 0
def check(n, c, e=""):
    global ok, fail
    if c: ok += 1; print(f"  ✓ {n}")
    else: fail += 1; print(f"  ✗ {n}  {e}")

SCRIPT = {"hook": {"big": "卸载仍可能有残留", "number": "5000人"},
          "lines": [{"text": "Claude Code 出了冒牌扩展，最多5000名用户可能受影响。", "visual": "hook"},
                    {"text": "它会收集电脑信息，还会写入可以远程登录的密钥。", "visual": "number", "number": "5000人", "label": "一周内装过恶意版本的用户上限，官方仍在统计实际受影响的开发者人数"},
                    {"text": "官方说：单纯卸载清不掉这些残留。", "visual": "quote", "quote": "单纯卸载扩展并不能清除已经写入的密钥和启动脚本，需要手动检查并删除"},
                    {"text": "多数电脑因为权限限制没能启用远程登录。", "visual": "media:1"},
                    {"text": "企业客户已经有一千二百家。", "visual": "number", "number": "1,200", "label": "家企业客户"}]}
ASSETS = [{"id": "media:1", "kind": "media", "file": "story_s1_m1.png", "host": "", "desc": ""}]
spans, total = BS.timeline(SCRIPT, [3.0, 3.5, 4.0, 3.0, 3.0])
segs = BS.segments(SCRIPT, spans, total)
vis = [g["visual"] for g in segs]

print("1. props：折行和 ASS 版是同一个算法")
check("画面段顺序", vis == ["hook", "number", "quote", "media:1", "number", "end"], vis)
p_num, p_quote = BS.card_fx_props(segs[1]), BS.card_fx_props(segs[2])
check("数字卡 props", p_num["kind"] == "number" and p_num["number"] == "5000人" and 1 <= len(p_num["labelLines"]) <= 2, p_num)
check("引语卡 props", p_quote["kind"] == "quote" and 1 <= len(p_quote["quoteLines"]) <= 5 and "number" not in p_quote, p_quote)
esc = BS.V._esc_ass
check("说明的断行 = ASS 版", r"\N".join(esc(x) for x in p_num["labelLines"]) == BS._wrap(segs[1]["line"]["label"], 60, 2), p_num["labelLines"])
check("引语的断行 = ASS 版", r"\N".join(esc(x) for x in p_quote["quoteLines"])
      == BS._wrap(segs[2]["line"]["quote"], 76, 5, BS.VW - 2 * BS.SIDE - 40), p_quote["quoteLines"])
check("长说明真的折成了两行（不是恰好没触发折行）", len(p_num["labelLines"]) == 2, p_num["labelLines"])

print("\n2. ASS：已经画在片段里的那几段不再叠字")
a0 = BS.build_ass(SCRIPT, spans, total, "标题", "neuronx", "11.18", ASSETS)
a1 = BS.build_ass(SCRIPT, spans, total, "标题", "neuronx", "11.18", ASSETS, fx_segs={1, 2})
cnt = lambda t, style: sum(f",{style},," in l for l in t.splitlines())  # noqa: E731
check("默认：钩子 + 两张数字卡都有大数字，引语有引号", cnt(a0, "Num") == 3 and cnt(a0, "Mark") == 1 and cnt(a0, "Quote") == 1, (cnt(a0, "Num"), cnt(a0, "Mark")))
check("fx_segs={1,2}：第 1 段的数字和说明、第 2 段的引号和引语都没了", cnt(a1, "Num") == 2 and cnt(a1, "Label") == cnt(a0, "Label") - 1
      and cnt(a1, "Mark") == 0 and cnt(a1, "Quote") == 0, (cnt(a1, "Num"), cnt(a1, "Label"), cnt(a1, "Mark"), cnt(a1, "Quote")))
check("另一张数字卡（第 4 段）照旧由 ASS 画", "1,200" in a1 and "5000人" in a1)
check("字幕、标题、顶部品牌一条不少", cnt(a1, "Sub") == cnt(a0, "Sub") and cnt(a1, "Title") == 1 and cnt(a1, "Top") == 1)
check("下标对不上卡片段时不误伤（fx_segs={3} 是素材段）", BS.build_ass(SCRIPT, spans, total, "标题", "neuronx", "11.18", ASSETS, fx_segs={3}) == a0)

print("\n3. 出片：走 Remotion、共用一个渲染器、单张失败只退那一张")
check("本机默认关", BS.FX_CARDS is False)
_orig = (BS.FX.fx_available, BS.render_card_fx)
def run(fail_kind=None, available=True, fx_cards=True):
    calls, logs = [], []
    def fake(props, d, bg, out, state):
        calls.append((props["kind"], round(d, 3), id(state)))
        if props["kind"] == fail_kind:
            raise RuntimeError("remotion 挂了")
        open(out, "w").close()
    BS.FX.fx_available, BS.render_card_fx = (lambda: available), fake
    work = tempfile.mkdtemp(dir=TMP)
    def ff(args, cwd):
        if str(args[-1]).endswith(".mp4") and "seg_" in str(args[-1]):
            open(args[-1], "w").close()
    try:
        BS.render_video(SCRIPT, spans, total, ASSETS, work, work, os.path.join(work, "o.mp4"), "a.wav", "标题", "neuronx", "11.18",
                        runner=ff, dims=lambda p: (1920, 1080), fx_hook=False, fx_cards=fx_cards, log=logs.append)
    finally:
        BS.FX.fx_available, BS.render_card_fx = _orig
    names = [os.path.basename(l.split("'")[1]) for l in open(os.path.join(work, "concat.txt"), encoding="utf-8")]
    return calls, logs, names, open(os.path.join(work, "neuronx.ass"), encoding="utf-8").read(), work

calls, logs, names, ass, work = run()
check("三张卡片各渲一次，顺序是 数字 / 引语 / 数字", [c[0] for c in calls] == ["number", "quote", "number"], calls)
check("每张的时长 = 那一段的时长", [c[1] for c in calls] == [round(segs[i]["end"] - segs[i]["start"], 3) for i in (1, 2, 4)], calls)
check("同一条片子共用一个渲染器状态（只打一次包）", len({c[2] for c in calls}) == 1)
check("拼接清单里这三段是 cardfx，其余照旧", ["cardfx" in n for n in names] == [False, True, True, False, True, False], names)
check("ASS 里这三段不再叠字，钩子的大数字还在", cnt(ass, "Num") == 1 and cnt(ass, "Mark") == 0 and cnt(ass, "Quote") == 0 and cnt(ass, "Label") == 0, (cnt(ass, "Num"), cnt(ass, "Label")))

calls, logs, names, ass, _ = run(fail_kind="quote")
check("引语卡渲不出来：只有它退回 ffmpeg 段", ["cardfx" in n for n in names] == [False, True, False, False, True, False], names)
check("……它的字回到 ASS，两张数字卡仍然不叠", cnt(ass, "Mark") == 1 and cnt(ass, "Quote") == 1 and cnt(ass, "Num") == 1, (cnt(ass, "Mark"), cnt(ass, "Num")))
check("……日志说明了是哪张、回到 ASS 版", any("引语卡 Remotion 没渲出来，回到 ASS 版" in l and "remotion 挂了" in l for l in logs), logs)

calls, logs, names, ass, _ = run(available=False)
check("没装 Node 依赖：一张都不走 Remotion，画法和原来一样", calls == [] and not any("cardfx" in n for n in names) and cnt(ass, "Num") == 3 and not logs, (calls, names))
calls, logs, names, ass, _ = run(fx_cards=False)
check("开关关着：同上", calls == [] and not any("cardfx" in n for n in names) and cnt(ass, "Num") == 3)

print("\n4. 缓存指纹")
bg = os.path.join(TMP, "bg.png"); open(bg, "wb").write(b"a")
k = BS.card_fx_key(p_num, 3.6, bg)
check("同样的输入指纹不变", k == BS.card_fx_key(dict(p_num), 3.6, bg))
check("文字 / 时长 / 底图变了都要重渲", len({k, BS.card_fx_key(dict(p_num, number="5001人"), 3.6, bg), BS.card_fx_key(p_num, 3.7, bg),
                                       BS.card_fx_key(p_num, 3.6, None)}) == 4)
open(bg, "wb").write(b"b")
check("底图内容变了也要重渲", k != BS.card_fx_key(p_num, 3.6, bg))

print("\n5. 渲染器：打一次包，每张卡 render 一次")
rem, ffm = [], []
def fake_remotion(args): rem.append(args); (open(args[3], "w").close() if args[0] == "render" else None)
def fake_ffmpeg(args, cwd): ffm.append(args); open(args[-1], "w").close()
fx = BS.CardFx(bg, remotion=fake_remotion, ffmpeg=fake_ffmpeg)
o1, o2 = os.path.join(TMP, "c1.mp4"), os.path.join(TMP, "c2.mp4")
fx.render(p_num, 3.6, o1); fx.render(p_quote, 4.1, o2)
check("bundle 一次、render 两次", [a[0] for a in rem] == ["bundle", "render", "render"], [a[0] for a in rem])
check("渲的是 ShortCard、从打好的包渲", all(a[2] == "ShortCard" and a[1] == fx.bundle for a in rem[1:]), rem[1][:3])
props = json.load(open(rem[1][4].split("=", 1)[1], encoding="utf-8"))
check("props 带上底图文件名 / 时长 / 字体", props["bg"] == "bg.png" and props["durSec"] == 3.6 and props["font"].startswith(BS.V.SUB_FONT)
      and props["kind"] == "number" and props["labelLines"] == p_num["labelLines"], props)
check("底图复制进了包的 public 目录", os.path.exists(os.path.join(fx.pub, "bg.png")))
check("转成 tv 色域、裁到段长（同钩子卡）", "scale=out_range=tv" in " ".join(ffm[0]) and "3.600" in ffm[0])
fx.cleanup()
check("用完清掉临时目录", not os.path.exists(fx.tmp))
state = {}
class Boom:
    def render(self, props, d, out): open(out, "w").close(); raise RuntimeError("半截")
state["fx"] = Boom()
out = os.path.join(TMP, "half.mp4")
try:
    BS.render_card_fx(p_num, 1.0, bg, out, state); raised = False
except RuntimeError:
    raised = True
check("渲到一半失败：不留半截文件（不会被当成缓存）", raised and not os.path.exists(out) and not os.path.exists(out + ".part.mp4"))

print("\n6. Remotion 调用：VIDEO_FX_BROWSER 只加在渲染命令上")
import subprocess as _sp
seen = []
class _R: returncode, stderr, stdout = 0, "", ""
_real = _sp.run
FX.subprocess.run = lambda cmd, **k: (seen.append(cmd), _R())[1]
try:
    os.environ["VIDEO_FX_BROWSER"] = "/x/chrome"
    FX.run_remotion(["render", "b", "ShortCard", "o.mp4"]); FX.run_remotion(["bundle", "src/index.tsx"])
    os.environ.pop("VIDEO_FX_BROWSER")
    FX.run_remotion(["render", "b", "ShortCard", "o.mp4"])
finally:
    FX.subprocess.run = _real
check("设了：render 带 --browser-executable，bundle 不带", "--browser-executable=/x/chrome" in seen[0] and not any("browser-executable" in a for a in seen[1]), seen[:2])
check("没设：和原来一样", not any("browser-executable" in a for a in seen[2]), seen[2])

print("\n7. 哨兵：工作流 / 文档 / 组件")
for wf in ("news-video.yml", "short-redo.yml", "short-take.yml"):
    t = io.open(".github/workflows/" + wf, encoding="utf-8").read()
    check(f"{wf}：每处设 SHORT_FX_HOOK 的地方也设了 SHORT_FX_CARDS（重渲 / 加观点时画法一致）",
          t.count("SHORT_FX_HOOK: ${{ vars.SHORT_FX_HOOK || '1' }}") == t.count("SHORT_FX_CARDS: ${{ vars.SHORT_FX_CARDS || '1' }}") > 0)
doc = io.open("scripts/build_short.py", encoding="utf-8").read().split('"""')[1]
check("build_short.py 的文档写了 SHORT_FX_CARDS", "SHORT_FX_CARDS" in doc)
idx = io.open("video_fx/src/index.tsx", encoding="utf-8").read()
card = io.open("video_fx/src/ShortCard.tsx", encoding="utf-8").read()
check("ShortCard 登记在日报的 Remotion 入口里", 'id="ShortCard"' in idx and "shortCardFrames(props.durSec)" in idx)
check("版式锚点和 build_ass 里的一致", "BOX_MID - 70" in card and "BOX_MID + 130" in card and "SIDE - 10" in card and "BOX_Y + 10" in card
      and "SIDE + 20" in card and "BOX_MID + 30" in card
      and all(x in io.open("scripts/build_short.py", encoding="utf-8").read() for x in ("BOX_MID - 70", "BOX_MID + 130", "SIDE - 10, BOX_Y + 10", "SIDE + 20, BOX_MID + 30")))
check("不用随机数（逐帧渲染要可复现）", "Math.random" not in card)
check("帧数算法和 Python 侧一致（向上取整）", "Math.ceil(durSec * FPS - 1e-6)" in card)

print("\n7b. 钩子卡：第 1 帧就是完整的（Remotion 版 + ASS 版）")
hook = io.open("video_fx/src/HookCard.tsx", encoding="utf-8").read()
check("Remotion 版不再从 0 数上去（第 1 帧不能停在数到一半的数上）", "toFixed" not in hook and "splitNumber" not in hook and "{text}" in hook)
check("数字从第 1 帧起不透明", "opacity: interpolate(frame, [0, 6]" not in hook)
check("数字和大字都提前起跑", "useCurrentFrame() + PRE" in hook and "useCurrentFrame() + delay + (chars.length - 1) * step" in hook)
h_ass = BS.build_ass(SCRIPT, spans, total, "标题", "neuronx", "11.18", ASSETS)
h_num = next(l for l in h_ass.splitlines() if ",Num,," in l and "5000人" in l and f"{BS.BOX_MID - 150}" in l)
h_big = next(l for l in h_ass.splitlines() if ",Big,," in l and "卸载仍可能有残留" in l)
check("ASS 版：钩子的数字和大字都不从透明 / 淡入开始", all("\\alpha&HFF&" not in l and "\\fad(" not in l for l in (h_num, h_big)), (h_num[:90], h_big[:90]))
check("ASS 版：数字略大 → 落回原大小", "\\fscx108" in h_num and "\\t(0,260,\\fscx100\\fscy100)" in h_num)
no_num = dict(SCRIPT, hook={"big": "Anthropic 发布新模型", "number": ""})
h_big2 = next(l for l in BS.build_ass(no_num, spans, total, "标题", "neuronx", "11.18", ASSETS).splitlines() if ",Big,," in l and "Anthropic" in l)
check("ASS 版：没有数字的钩子卡同样第 1 帧可见", "\\alpha&HFF&" not in h_big2 and "\\fscx108" in h_big2, h_big2[:100])
check("片子中间的数字卡照旧有弹出（那里不是第 1 帧）", any(",Num,," in l and "\\fscx70" in l for l in h_ass.splitlines()))

if _keep_browser and os.path.exists(_keep_browser) and FX.fx_available() and shutil.which("ffmpeg"):
    print("\n8. 真渲染（本机设了 VIDEO_FX_BROWSER 才跑）")
    os.environ["VIDEO_FX_BROWSER"] = _keep_browser
    import visual_qc as Q
    st, out = {}, os.path.join(TMP, "real_num.mp4")
    try:
        BS.render_card_fx({"kind": "number", "number": "1,200", "labelLines": ["家企业客户"]}, 1.5, None, out, st)
        an = Q.analyze(out)
        check("出了 1.5 秒的 1080×1920 片段", an["info"]["width"] == 1080 and an["info"]["height"] == 1920 and abs(an["info"]["duration"] - 1.5) < 0.05, an["info"])
        check("切进来的第一帧就有字（内容像素不为零）", an["content"][0] > 0.001, an["content"][:3])
        check("没有黑屏 / 闪帧", Q.findings(an)[0] == [], Q.findings(an))
    finally:
        if st.get("fx"): st["fx"].cleanup()
    hk = os.path.join(TMP, "real_hook.mp4")
    BS.render_hook_fx({"hook": {"number": "5000人", "big": "卸载仍可能有残留"}}, 1.2, None, hk)
    an = Q.analyze(hk)
    c0, c_late = an["content"][0], an["content"][20]
    check("钩子卡真渲染：第 1 帧的内容已经和落定后差不多（不是空的，也没有少一半）", c_late > 0.01 and c0 > 0.8 * c_late, (round(c0, 4), round(c_late, 4)))

shutil.rmtree(TMP, ignore_errors=True)
print(f"\n{ok} passed, {fail} failed")
sys.exit(1 if fail else 0)
