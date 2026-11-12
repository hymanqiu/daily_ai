# -*- coding: utf-8 -*-
"""自动发布 + 视频质检 + Shorts（2026-10-25）：check_video 的技术检查 / 内容核对解析 / 邮件，publish_shorts 的选件与元数据，
竖屏品牌，以及三个工作流里的接线。

全部离线：探测函数和模型调用都是注入的假函数；不需要 ffmpeg、不联网、不需要密钥。
"""

import os, sys, json, copy
_HERE = os.path.dirname(os.path.abspath(__file__))
_ROOT = os.path.dirname(_HERE)
sys.path.insert(0, os.path.join(_ROOT, "scripts"))
os.chdir(_ROOT)

import check_video as C
import publish_shorts as PS
import build_vertical_video as VV
import types
sys.modules.setdefault("resend", types.ModuleType("resend"))   # CI 的测试环境没装 resend；notify_failure 导入时就要它
import notify_failure as NF

ok = fail = 0
def check(name, cond, extra=""):
    global ok, fail
    if cond: ok += 1; print(f"  ✓ {name}")
    else:    fail += 1; print(f"  ✗ {name}  {extra}")

SL = {
    "date": "2026-10-24", "narration_chars": 470, "warnings": [],
    "stories": [{"id": f"s{i}", "title": f"第{i}件", "url": f"https://e.com/{i}"} for i in range(1, 6)],
    "audio": {"file": "/x/narration.mp3", "duration_sec": 100.0, "provider": "doubao2", "voice_fixed": [6]},
    "video": {"file": "/x/v.mp4", "duration_sec": 100.0, "intro_sec": 0.0, "missing_images": 0, "subtitles_burned": True,
              "youtube": {"url": "https://youtu.be/abc"}},
    "shots": [{"id": 1, "kind": "hook", "image_kind": "card"}, {"id": 2, "kind": "screenshot", "story": "s1", "image_kind": "page"}],
}
OK = dict(probe=lambda p: 100.0, volume=lambda p: -20.0, silences=lambda p, t=None: [], exists=lambda p: True, voice_scan=lambda p: [])

e, w = C.tech_checks(SL, **OK)
check("正常一期：没有错误也没有警告", e == [] and w == [], (e, w))

s = copy.deepcopy(SL); s["audio"].update(provider="doubao", fallback="RuntimeError: 第 3 轮没有返回")
e, w = C.tech_checks(s, **OK)
check("豆包播客大模型回退 → 警告且写明原因", e == [] and any("回退" in x and "第 3 轮" in x for x in w), w)

s = copy.deepcopy(SL); s["audio"]["provider"] = "openai"
check("provider 不是预期的 → 警告", any("openai" in x for x in C.tech_checks(s, **OK)[1]))

s = copy.deepcopy(SL); s["audio"].update(voice_unfixed=[4], voice_fixed=[1, 2, 3, 5], polish_error="ValueError: x")
w = C.tech_checks(s, **OK)[1]
check("串音没修好 / 重配太多 / 后处理失败都提醒", sum(("第 4 句" in x) or ("4 句串音" in x) or ("后处理" in x) for x in w) == 3, w)

POD = copy.deepcopy(SL); POD["audio"]["provider"] = "doubao_podcast"
w = C.tech_checks(POD, **dict(OK, voice_scan=lambda p: [(98.0, 99.4, 282), (125.0, 126.0, 304)]))[1]
check("播客大模型：成品配音里还剩女声片段 → 警告并列出时间（10-26 的 OpenAI）", any("2 处像女声" in x and "98s" in x and "125s" in x for x in w), w)
w = C.tech_checks(SL, **dict(OK, voice_scan=lambda p: [(47.0, 47.6, 270)]))[1]
check("单人引擎 doubao2：不扫「像女声」（10-28～10-30 每天 3～5 处误报）", not any("像女声" in x for x in w), w)
fb = copy.deepcopy(SL); fb["audio"].update(provider="doubao_podcast", fallback="RuntimeError: 2.0 额度用完")
w = C.tech_checks(fb, **dict(OK, voice_scan=lambda p: [(47.0, 47.6, 270)]))[1]
check("doubao2 失败回退播客大模型：照样扫", any("1 处像女声" in x for x in w), w)
check("扫不了（缺 numpy / ffmpeg）→ 不报", not any("像女声" in x for x in C.tech_checks(SL, **dict(OK, voice_scan=lambda p: None))[1]))
check("几乎无声 → 错误（拦上传）", any("没有声音" in x for x in C.tech_checks(SL, **dict(OK, volume=lambda p: -70.0))[0]))
check("长静音 → 警告", any("长静音" in x and "1:05" in x for x in C.tech_checks(SL, **dict(OK, silences=lambda p, t=None: [(65.0, 6.0)]))[1]))
check("成片和配音差 >5 秒 → 错误", any("对不上" in x for x in C.tech_checks(SL, **dict(OK, probe=lambda p: 120.0))[0]))
check("没有成片 → 错误", any("mp4" in x for x in C.tech_checks(SL, **dict(OK, exists=lambda p: not p.endswith(".mp4")))[0]))

s = copy.deepcopy(SL); s["narration_chars"] = 1200
check("语速异常（12 字 / 秒）→ 警告", any("语速" in x for x in C.tech_checks(s, **OK)[1]))

s = copy.deepcopy(SL); s["shots"] += [{"id": i, "kind": "screenshot", "image_kind": "card"} for i in range(3, 8)]
check("素材镜头大量退成标题卡 → 警告（hook 卡不算）", any("标题卡" in x and "1," not in x for x in C.tech_checks(s, **OK)[1]))

found, note = C.content_review(SL, {}, llm=lambda p, label="": '{"issues": [{"story": "s2", "problem": "数字和原文不符", "quote": "30 亿"}]}')
check("内容核对：解析模型的问题列表", found and "s2" in found[0] and "30 亿" in found[0] and not note, found)
def boom(p, label=""): raise TimeoutError("slow")
found, note = C.content_review(SL, {}, llm=boom)
check("内容核对：模型挂了不算内容问题，只给说明", found == [] and "没跑成" in note)
check("内容核对提示词带上旁白和日报原文", "【视频旁白】" in C.review_prompt(SL, {}) and "【日报原文】" in C.review_prompt(SL, {}))

subj, body = C.render_email(SL, ["配音几乎没有声音"], ["x"], "https://run")
check("有错误的提醒：主题写明已拦下上传", "拦下上传" in subj and "配音几乎没有声音" in body)
subj, _ = C.render_email(SL, [], ["a", "b"], "https://run")
check("只有警告：主题写处数", "2 处" in subj)

# Shorts
_sc = copy.deepcopy(SL)
for _s, _t in zip(_sc["stories"], ["Blacksmith获6600万美元融资", "Claude Code扩展遭植入后门", "FrontierCode新版评测最高分45%",
                                   "OpenAI融资未达300亿美元目标一半", "谷歌 Genie 4 世界模型开启研究预览"]):
    _s["title"] = _t
check("选件：按选题分挑够分的，最多 limit 件（小公司融资 / 小众评测不发）", PS.stories_to_post(_sc, 2) == ["s4", "s2"], PS.stories_to_post(_sc, 2))
check("选件：limit 放宽也只发够分的", PS.stories_to_post(_sc, 4) == ["s4", "s2", "s5"], PS.stories_to_post(_sc, 4))
check("选件：都不够分 → 保底 1 件（日报第一件）", PS.stories_to_post(SL, 4) == ["s1"], PS.stories_to_post(SL, 4))
s = copy.deepcopy(_sc); s["video"]["shorts"] = {"s4": {"id": "a"}}
check("选件：已传过的跳过（重跑不重传）", PS.stories_to_post(s, 2) == ["s2"])
digest = {"themes": [{"items": [{"url": "https://e.com/1", "title": "OpenAI 发布新模型", "summary": "第一句。第二句！第三句。"}]}]}
os.environ["SITE_BASE_URL"] = "https://site.test"
t, d, tags = PS.shorts_metadata(SL, digest, "s1")
check("Shorts 标题 = 日报标题 + #Shorts", t == "OpenAI 发布新模型 #Shorts", t)
t2, _, _ = PS.shorts_metadata(SL, digest, "s1", "OpenAI 新模型价格砍半")
check("有精修版：标题用精修版的抖音标题（更抓人）", t2 == "OpenAI 新模型价格砍半 #Shorts", t2)
_wf = open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".github", "workflows", "news-video.yml"), encoding="utf-8").read()
check("工作流：先出精修版（含第 2 条），再传 Shorts（才能用上精修版），再发手机包",
      _wf.index("name: 出竖屏精修版") < _wf.index("name: 出第 2 条") < _wf.index("name: 传 Shorts")
      < _wf.index("name: 竖屏 + 文案发到手机"))
check("Shorts 简介：摘要前两句 + 原文 + 整期 + 日播链接", "第一句。第二句！" in d and "第三句" not in d and "https://e.com/1" in d
      and "digest_2026-10-24.html" in d and "youtu.be/abc" in d, d)
check("Shorts 标签含 Shorts 和公司名", "Shorts" in tags and "OpenAI" in tags, tags)

# 竖屏品牌
check("竖屏品牌：neuronx 顶部写 NeuronX、文件后缀 _shorts", "NeuronX" in VV.BRANDS["neuronx"][0] and VV.BRANDS["neuronx"][1] == "_shorts")
check("竖屏品牌：小红书版不变", VV.BRANDS["xhs"][1] == "_vertical" and VV.ACCOUNT_ZH in VV.BRANDS["xhs"][0])

check("发布失败告警：有自己的主题", "发布时出错" in NF.message("publish", "data/digest_2026-10-24.json", "u")[0])

# 工作流接线
daily = open(".github/workflows/daily-ai.yml", encoding="utf-8").read()
review = open(".github/workflows/review.yml", encoding="utf-8").read()
video = open(".github/workflows/news-video.yml", encoding="utf-8").read()
check("daily：自动发布触发 review.yml（发布 + 日播）", "gh workflow run review.yml" in daily and "发布这期（进归档、发邮件、出 X thread）" in daily
      and "actions: write" in daily)
check("daily：AUTO_PUBLISH=0 或回落 v1 才发审核提醒", "(vars.AUTO_PUBLISH || '1') == '0' || steps.gen.outputs.pipeline_used != 'v2'" in daily)
check("daily：自动发布用的选项和 review.yml 一致", all(o in review for o in ("只保存（审核状态不变）", "发布后出日播（旁白 mp3 进播客订阅源 + 合成视频传 YouTube）")))
check("review：失败告警", "notify_failure.py publish" in review)
check("news-video：质检在上传前、qc_block 拦上传", video.index("check_video.py") < video.index("publish_youtube.py")
      and "steps.qc.outputs.qc_block != '1'" in video)
check("news-video：shorts job 在横屏传上后跑", "needs.video.outputs.yt_ok == '1'" in video and "publish_shorts.py" in video)

# 重跑不重传：分镜表重建（复用 / 重新生成）留住上传记录
import tempfile
import build_shotlist as BS
z = {"shots": []}
_t = os.path.join(tempfile.mkdtemp(), "v.json")
json.dump({"video": {"youtube": {"id": "y1"}, "shorts": {"s1": {"id": "a"}}, "file": "x.mp4"}}, open(_t, "w"))
BS.carry_uploads(z, _t)
check("重新生成的分镜表带上旧的 youtube / shorts 记录（不带成片字段）", z.get("video") == {"youtube": {"id": "y1"}, "shorts": {"s1": {"id": "a"}}}, z)
z2 = {"shots": []}
json.dump({"video": {"bilibili": {"bvid": "BV1"}, "bilibili_shorts": {"s2": {"bvid": "BV2"}}, "file": "x.mp4"}}, open(_t, "w"))
BS.carry_uploads(z2, _t)
check("B站横屏 / 竖屏记录也带上（11-12 重跑时丢了、各重投一遍）",
      z2.get("video") == {"bilibili": {"bvid": "BV1"}, "bilibili_shorts": {"s2": {"bvid": "BV2"}}}, z2)
BS.carry_uploads(z, "/nonexistent.json")
check("没有旧分镜表 → 不动", z["video"]["youtube"]["id"] == "y1")

# 请核对数字：自动发布时够多才发
import notify_review as NR
_d = {"date": "2026-10-23", "pipeline": {"check_numbers": [{"title": "A", "numbers": ["3"]}, {"title": "B", "numbers": []}]}}
check("数字核对：只算有数字的条目", len(NR.number_checks(_d)) == 1)
_s, _b = NR.render_numbers(_d, "https://site")
check("数字核对邮件：说明已照常发布、列出数字", "请核对数字" in _s and "照常自动发布" in _b and ">3<" in _b)
check("数字核对：周刊主题用周刊名", "周刊" in NR.render_numbers(dict(_d, edition="weekly", week_label="W43"), "")[0])
weekly_wf = open(".github/workflows/weekly.yml", encoding="utf-8").read()
check("daily / weekly：自动发布时跑 --numbers", "notify_review.py --numbers" in daily and "notify_review.py --numbers" in weekly_wf)
import glob as _g, re, io
bare = [f for f in _g.glob(".github/workflows/*.yml") if re.search(r"vars\.AUTO_PUBLISH (?:!=|==)", io.open(f, encoding="utf-8").read())]
check("AUTO_PUBLISH 没设时按「自动发布」处理：表达式一律写成 (vars.AUTO_PUBLISH || '1')（null != '0' 在 GitHub 里会判成相等，10-26 因此没自动发布）", not bare, bare)
check("weekly：自动发布 + 失败告警", "(vars.AUTO_PUBLISH || '1') != '0'" in weekly_wf and "notify_failure.py publish" in weekly_wf)
check("daily：已发布的期次 force 重跑不再触发发布", '"published"' in daily and "不再触发发布和日播" in daily)

print("推送报错但提交已经在远端（2026-11-05 GitHub「fatal error in commit_refs」）→ 算推上了，自动发布照常")
import re as _re, subprocess as _sp, tempfile as _tf2
_loop = _re.search(r"(          for i in 1 2 3 4 5; do\n.*?\n          done\n)", daily, _re.S)
check("daily：推送循环里有「提交已在 origin/main 上」的检查，且只在 rebase 成功后查、冲突就 abort", bool(_loop)
      and "merge-base --is-ancestor HEAD origin/main" in _loop.group(1) and "git rebase --abort" in _loop.group(1))
if _loop:
    _w = _tf2.mkdtemp(prefix="daily_ai_push_")
    _r, _c = os.path.join(_w, "remote.git"), os.path.join(_w, "clone")
    _g = lambda *a, cwd=None: _sp.run(["git", *a], cwd=cwd, check=True, capture_output=True, text=True).stdout
    _g("init", "-q", "--bare", "-b", "main", _r); _g("clone", "-q", _r, _c)
    _g("-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "--allow-empty", "-m", "base", cwd=_c); _g("push", "-q", "origin", "main", cwd=_c)
    _g("-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "--allow-empty", "-m", "日报", cwd=_c)
    _gho = os.path.join(_w, "gho"); open(_gho, "w").close()
    _env = dict(os.environ, GITHUB_OUTPUT=_gho, GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@t", GIT_COMMITTER_NAME="t", GIT_COMMITTER_EMAIL="t@t")
    _base = _loop.group(1).replace("sleep $((i * 5))", "true")
    # GitHub 那次：ref 已经更新，回的却是 rejected → push 真推上、但退出码非 0
    _landed = _base.replace("if git push; then", "if { git push -q 2>/dev/null; false; }; then", 1)
    _p = _sp.run(["bash", "-c", _landed], cwd=_c, env=_env, capture_output=True, text=True)
    check("模拟：GitHub 报推送失败、提交其实已在远端 → pushed=true", "pushed=true" in open(_gho).read() and "已经在 origin/main 上" in _p.stdout,
          (_p.stdout[-300:], _p.stderr[-300:]))
    _g("-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "--allow-empty", "-m", "真没推上", cwd=_c)
    open(_gho, "w").close()
    _never = _base.replace("if git push; then", "if false; then", 1)
    _p = _sp.run(["bash", "-c", _never], cwd=_c, env=_env, capture_output=True, text=True)
    check("模拟：真没推上 → 不写 pushed（自动发布照旧拦下）", "pushed=true" not in open(_gho).read() and "推送失败（第 5 次）" in _p.stdout, (_p.stdout[-300:], _p.stderr[-300:]))

if _loop:
    # rebase 卡在冲突里：HEAD 指向远端的提交，不能误判成已推上
    _w2 = _tf2.mkdtemp(prefix="daily_ai_push2_")
    _r2, _a, _b = os.path.join(_w2, "r.git"), os.path.join(_w2, "a"), os.path.join(_w2, "b")
    _g("init", "-q", "--bare", "-b", "main", _r2); _g("clone", "-q", _r2, _a)
    open(os.path.join(_a, "f.txt"), "w").write("base\n"); _g("add", "f.txt", cwd=_a)
    _g("-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "-m", "base", cwd=_a); _g("push", "-q", "origin", "main", cwd=_a)
    _g("clone", "-q", _r2, _b)
    open(os.path.join(_b, "f.txt"), "w").write("别人改的\n"); _g("-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qam", "other", cwd=_b)
    _g("push", "-q", "origin", "main", cwd=_b)
    open(os.path.join(_a, "f.txt"), "w").write("日报改的\n"); _g("-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qam", "日报", cwd=_a)
    open(_gho, "w").close()
    _p = _sp.run(["bash", "-c", _base], cwd=_a, env=_env, capture_output=True, text=True)
    check("模拟：rebase 冲突 → 不误判成已推上、rebase 已退回", "pushed=true" not in open(_gho).read()
          and not os.path.isdir(os.path.join(_a, ".git", "rebase-merge")), (_p.stdout[-300:], _p.stderr[-300:]))

print(f"\n{ok} passed, {fail} failed")
sys.exit(1 if fail else 0)
