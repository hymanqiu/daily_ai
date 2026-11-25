# -*- coding: utf-8 -*-
"""新闻视频第五步 · 接发布流程：news-video.yml 的闸门与顺序、review.yml 的触发、编辑台的勾选、
YouTube 元数据（品牌 / unlisted / 章节 / 来源链接 / 合成声音声明）、分镜脚本的 --require-published。
全部离线，不联网、不需要密钥。
"""

import os, sys, io, re, json, copy, tempfile, subprocess, contextlib
_HERE = os.path.dirname(os.path.abspath(__file__))
_ROOT = os.path.dirname(_HERE)
sys.path.insert(0, os.path.join(_ROOT, "scripts"))
os.chdir(_ROOT)

import desk_issues as DI
import publish_youtube as Y
import brand

ok = fail = 0
def check(name, cond, extra=""):
    global ok, fail
    if cond: ok += 1; print(f"  ✓ {name}")
    else:    fail += 1; print(f"  ✗ {name}  {extra}")

WF = io.open(".github/workflows/news-video.yml", encoding="utf-8").read()
RV = io.open(".github/workflows/review.yml", encoding="utf-8").read()
DAILY = io.open(".github/workflows/daily-ai.yml", encoding="utf-8").read()

print("1. news-video.yml：五步顺序、闸门、非阻断、产物")
names = re.findall(r"^      - name: (.+)$", WF, re.M)
check("五步按顺序", [n[:1] for n in names if n[:1] in "①②③④⑤"] == ["①", "②", "③", "④", "⑤"], names)
_bili = next((i for i, n in enumerate(names) if n.startswith("投 B站")), -1)
_yt = next((i for i, n in enumerate(names) if n.startswith("⑤")), -1)
_commit = next((i for i, n in enumerate(names) if n.startswith("把分镜表")), -1)
check("投 B站在 YouTube 之后、提交回仓库之前（video.bilibili 记录要一起提交）", -1 < _yt < _bili < _commit, (_yt, _bili, _commit))
_bsec = WF.split("- name: 投 B站")[1].split("\n      - name:")[0] if "- name: 投 B站" in WF else ""
check("投 B站：质检拦下不投、非阻断、cookie 只经 secrets 进 env",
      "qc_block != '1'" in _bsec and "continue-on-error: true" in _bsec and "secrets.BILIBILI_COOKIES" in _bsec
      and "${{ secrets.BILIBILI_COOKIES }}" not in _bsec.split("run:")[1], _bsec[:300])
check("投 B站：没配 cookie 不装 biliup；版本钉死、只装原生扩展", 'if [ -n "$BILIBILI_COOKIES" ]' in _bsec and "--no-deps biliup==" in _bsec)
_sh = WF.split("\n  shorts:")[1] if "\n  shorts:" in WF else ""
_snames = re.findall(r"^      - name: (.+)$", _sh, re.M)
_ip = next((i for i, n in enumerate(_snames) if n.startswith("竖屏 + 文案发到手机")), -1)
_is = next((i for i, n in enumerate(_snames) if n.startswith("传 Shorts")), -1)
_ic = next((i for i, n in enumerate(_snames) if n.startswith("把 Shorts 记录提交回仓库")), -1)
check("手机发布包在 shorts job：Shorts 之后（复用干净横屏）、提交之前（phone_pack 记录要一起提交）", -1 < _is < _ip < _ic, (_is, _ip, _ic))
_iq = next((i for i, n in enumerate(_snames) if n.startswith("出竖屏精修版")), -1)
check("精修版在 shorts job：Shorts 之前（2026-11-05 起 Shorts 传精修版）、手机发布包之前（手机发布包要发它）", -1 < _iq < _is < _ip, (_iq, _is, _ip))
_qsec = _sh.split("- name: 出竖屏精修版")[1].split("\n      - name:")[0] if _iq >= 0 else ""
check("精修版：非阻断、--record 写回分镜表、密钥只经 secrets 进 env", "continue-on-error: true" in _qsec and "--record" in _qsec
      and "secrets.OPENAI_API_KEY" in _qsec and "secrets." not in _qsec.split("run:")[1], _qsec[:300])
_ia = next((i for i, n in enumerate(_snames) if n.startswith("精修版没出成")), -1)
check("精修版没出成 → 在手机发布包之后才让运行失败（先改发试水版）", -1 < _ip < _ia, (_ip, _ia))
_psec = _sh.split("- name: 竖屏 + 文案发到手机")[1].split("\n      - name:")[0] if _ip >= 0 else ""
check("手机发布包：非阻断、Telegram 只经 secrets 进 env", "continue-on-error: true" in _psec and "secrets.TELEGRAM_BOT_TOKEN" in _psec
      and "secrets.TELEGRAM" not in _psec.split("run:")[1], _psec[:200])
_ib = next((i for i, n in enumerate(_snames) if n.startswith("投 B站竖屏")), -1)
check("B站竖屏在 shorts job：手机发布包之后、提交之前（bilibili_shorts 记录要一起提交）", -1 < _ip < _ib < _ic, (_ip, _ib, _ic))
_bs = _sh.split("- name: 投 B站竖屏")[1].split("\n      - name:")[0] if _ib >= 0 else ""
check("B站竖屏：非阻断、cookie 只经 secrets、没配 cookie 不装 biliup、和横屏共用 AI 声明变量",
      "continue-on-error: true" in _bs and "secrets.BILIBILI_COOKIES" in _bs and 'if [ -n "$BILIBILI_COOKIES" ]' in _bs
      and "vars.BILIBILI_COPYRIGHT" in _bs and "vars.BILIBILI_EXTRA_FIELDS" in _bs, _bs[:200])
check("B站竖屏没投成会标红", "steps.bili_shorts.outputs.bili_shorts_ok != '1' && steps.bili_shorts.outputs.bili_shorts_ok != 'skipped'" in _sh)
check("手机发布包没发成会标红：phone_ok 不是 1 也不是 skipped",
      "steps.phone.outputs.phone_ok != '1' && steps.phone.outputs.phone_ok != 'skipped'" in _sh)
check("B站投稿失败会标红：bili_ok 不是 1 也不是 skipped",
      "steps.bili.outputs.bili_ok != '1' && steps.bili.outputs.bili_ok != 'skipped'" in WF)
check("① 只给已发布期次（--require-published），日期经 env", "--require-published" in WF and 'VIDEO_DATE: ${{ inputs.date }}' in WF and '--date "$VIDEO_DATE"' in WF)
check("②③④ 都看 shotlist_ok", WF.count("if: steps.shotlist.outputs.shotlist_ok == '1'") >= 4)
check("⑤ 上传只在全自动成片出了片时跑、非阻断", "if: steps.video.outputs.video_ok == '1'" in WF.split("⑤")[1][:200] and WF.index("continue-on-error: true", WF.index("⑤")) > 0)
check("④ 合成只在「日播」模式跑；默认模式是日播", "startsWith(inputs.mode, '日播')" in WF and "default: '日播（" in WF)
check("⑥ 播客步骤只在成片出了之后跑、非阻断，并提交 mp3 / 订阅源 / 索引后部署",
      "build_podcast_feed.py" in WF and "if: steps.video.outputs.video_ok == '1'" in WF.split("⑥")[1][:260]
      and "site/ site.manifest.json data/podcast_episodes.json" in WF and "vercel deploy --prod" in WF)
check("素材包作为 Actions 产物 news-pack-<日期>，含截图 / 片头 / 配音", "name: news-pack-${{ steps.shotlist.outputs.date }}" in WF
      and all(x in WF for x in ("output/video/*/shot_*.png", "output/video/*/story_*.png", "output/video/*/intro.png", "output/video/*/narration.mp3")))
fx_step = WF.split("原文划亮片段（")[1].split("- name:")[0] if "原文划亮片段（" in WF else ""
check("原文划亮片段：配音之后、素材包之前；两种模式都跑；失败不阻断",
      fx_step and WF.index("③ 按句配音") < WF.index("原文划亮片段（") < WF.index("素材包留作") and "inputs.mode" not in fx_step
      and "continue-on-error: true" in fx_step and "npm ci --prefix video_fx" in fx_step and "scripts/fx_clips.py" in fx_step)
early = WF.split("带时间轴的分镜表先推回仓库（")[1].split("- name:")[0] if "带时间轴的分镜表先推回仓库（" in WF else ""
check("素材包上传后马上先推带时间轴的分镜表（竖屏 / pull_videos 不用等合成 + YouTube）：在 ④ 之前、只提交这一期的分镜表、非阻断",
      early and WF.index("素材包留作") < WF.index("带时间轴的分镜表先推回仓库（") < WF.index("④ 合成成片")
      and "if: steps.shotlist.outputs.shotlist_ok == '1'" in early and "continue-on-error: true" in early
      and "inputs.mode" not in early and 'git add -- "$f"' in early and 'f="data/video_${VIDEO_DATE}.json"' in early
      and "site/" not in early and "digest_" not in early
      and "VIDEO_DATE: ${{ steps.shotlist.outputs.date }}" in early and "${{" not in early.split("run: |")[1])
check("先推那次：pull --rebase 后再推、冲突时 rebase --abort（别把仓库留给末尾那次提交时还在 rebase 中途）、重试 3 次",
      early and "git pull --rebase --autostash" in early and "git push" in early and "git rebase --abort" in early
      and "for i in 1 2 3" in early and "::warning::" in early)
final = WF.split("把分镜表 / 视频记录 / 播客提交回仓库")[1].split("- name:")[0]
check("末尾那次提交照旧在：再提交一次分镜表（补 video / youtube 字段），也是 pull --rebase 后再推",
      'git add "data/video_*.json"' in final and "git pull --rebase --autostash && git push" in final
      and WF.index("带时间轴的分镜表先推回仓库（") < WF.index("把分镜表 / 视频记录 / 播客提交回仓库"))
check("工作流顶部注释写明素材包上传后竖屏就能出", "素材包一上传，带时间轴的分镜表就先推回 main" in WF.split("\non:")[0])
GUIDE = io.open("部署指南.md", encoding="utf-8").read()
g52 = GUIDE.split("### 5.2 竖屏")[1].split("\n### ")[0]
check("部署指南 5.2 写明素材包上传后不久竖屏就能出（不等合成 / YouTube）", "不用等合成" in g52 and "素材包" in g52)
check("素材包带上划亮片段与指纹", "output/video/*/fx_*.mp4" in WF and "output/video/*/fx_*.json" in WF)
check("mode 选项与编辑台的 PACK_MODE 一致", f"'{DI.PACK_MODE}'" in WF)
check("YouTube 默认 unlisted", "YOUTUBE_PRIVACY: ${{ vars.YOUTUBE_PRIVACY || 'unlisted' }}" in WF)
check("配音默认豆包 2.0（刘飞 2.0），配音、质检、竖屏精修版（含抖音 / 视频号第 2 条）读同一个变量",
      WF.count(" TTS_PROVIDER: ${{ vars.VIDEO_TTS_PROVIDER || 'doubao2' }}") == 2
      and WF.count("SHORT_TTS_PROVIDER: ${{ vars.VIDEO_TTS_PROVIDER || 'doubao2' }}") == 2 and "vars.TTS_PROVIDER" not in WF)
check("装了 Chromium / ffmpeg / 中文字体", "playwright install" in WF and "fonts-noto-cjk" in WF and "apt-get install -y -qq ffmpeg" in WF)
check("pip 装了 playwright（requirements.txt 里没有它；漏了第一步就挂）", re.search(r"pip install[^\n]*\bplaywright\b", WF) is not None)
check("成片留 Actions 产物、只提交分镜表与 digest", "upload-artifact" in WF and 'git add "data/video_*.json"' in WF and "output/video" not in WF.split("git add")[-1].split("git commit")[0])
check("失败告警用 video 类型", "notify_failure.py video" in WF and "if: failure()" in WF)
check("并发组，不取消排队", "group: news-video" in WF and "cancel-in-progress: false" in WF)
check("不写死日期 / 密钥", "secrets." in WF and "sk-" not in WF)

print("1b. 2026-10-16 加固（经得起每天跑）：超时 60、各步计时、产物 7 天、YouTube 上传失败标红")
check("job 限时 60 分钟", "timeout-minutes: 60" in WF and "timeout-minutes: 40" not in WF)
check("合成前后各有一步打印耗时（date +%s）：前一步在 ④ 之前、后一步紧跟 ④ 且失败 / 超时也跑",
      WF.index("⏱ 合成前") < WF.index("④ 合成成片") < WF.index("⏱ 合成后") and WF.count("date +%s") >= 8
      and "if: always() && steps.video.outcome != 'skipped'" in WF.split("⏱ 合成后")[1][:200] and "T_PRE_VIDEO" in WF)
check("装依赖 / ①②③ / 划亮各步末尾把时间戳记进 GITHUB_ENV",
      all(f'echo "T_{k}=$(date +%s)" >> "$GITHUB_ENV"' in WF for k in ("JOB", "DEPS", "1", "2", "3", "FX")))
check("六个产物（素材包、成片、竖屏精修版，加 2026-11-17 起的两份画面检查表、2026-11-19 起的积木版）都只留 1 天，注释写明原因（免费存储 500 MB、10-26 实测 811 MB；流量上限 2026-10-16 实测 503）",
      WF.count("retention-days: 1\n") + WF.count("retention-days: 1 ") == 6 and "retention-days: 3" not in WF and "retention-days: 30" not in WF and "retention-days: 7" not in WF
      and "500 MB" in WF and "811 MB" in WF and "503" in WF and "2026-10-16" in WF)
qc_arts = [WF.split(f"name: {n}-${{{{ {d} }}}}")[1].split("- name:")[0] for n, d in
           (("news-qc", "steps.shotlist.outputs.date"), ("news-qc-short", "needs.video.outputs.date"))]
check("画面检查表是单独的产物（不混进成片 / 精修版产物，本机拉片脚本按那两个的结构取文件）：只收 qc/*.jpg、没有文件不报错、失败不拦",
      all(".mp4" not in a and "qc/*.jpg" in a and "if-no-files-found: ignore" in a for a in qc_arts)
      and all("continue-on-error: true" in WF.split(f"name: {n}-${{{{")[0][-260:] for n in ("news-qc", "news-qc-short")))
vid_art = WF.split("name: news-video-${{ steps.shotlist.outputs.date }}")[1].split("- name:")[0]
check("日播成片产物每次都带 mp4 + .srt（本机自动拉）；这一步在 ⑤ 之后",
      "output/video/*/*.srt" in vid_art and vid_art.count("output/video/*/*.mp4") == 1 and "yt_ok" not in vid_art
      and WF.index("name: news-video-${{") > WF.index("⑤ 上传 YouTube"))
yt_fail = WF.split("YouTube 上传失败 → 让运行失败")[1].split("- name:")[0] if "YouTube 上传失败 → 让运行失败" in WF else ""
check("成片已出但 YouTube 上传失败 → 日播模式让运行失败；跳过不算；::error:: 指向 refresh token / 部署指南 §5",
      yt_fail and "startsWith(inputs.mode, '日播')" in yt_fail and "steps.video.outputs.video_ok == '1'" in yt_fail
      and "steps.yt.outputs.yt_ok != '1' && steps.yt.outputs.yt_ok != 'skipped'" in yt_fail
      and "::error::" in yt_fail and "exit 1" in yt_fail and "refresh token" in yt_fail and "部署指南 §5" in yt_fail)
check("这一步在提交 / 部署之后、失败告警之前（告警邮件才发得出去）",
      WF.index("git commit -m") < WF.index("YouTube 上传失败 → 让运行失败") < WF.index("失败告警（视频"))
check("「日播没出成片 → 让运行失败」那一步还在", "日播没出成片 → 让运行失败" in WF)
check("输出键统一叫 yt_ok（脚本写的和工作流看的是同一个）",
      "youtube_ok" not in io.open("scripts/publish_youtube.py", encoding="utf-8").read() and WF.count("steps.yt.outputs.yt_ok") >= 3)

print("2. review.yml：视频选项与发布后触发")
check("表单有 video 输入，默认不出视频", re.search(r"^      video:\n", RV, re.M) and "default: '不出视频'" in RV)
check("触发步骤只在选了出素材包且已发布时跑、非阻断、在发布与部署之后",
      "startsWith(inputs.video, '发布后出素材包') && steps.pub.outputs.status == 'published'" in RV
      and "gh workflow run news-video.yml" in RV and RV.index("gh workflow run news-video.yml") > RV.index("vercel deploy"))
check("有 actions: write 权限", "actions: write" in RV)
check("review.yml 仍不装 Chromium", "playwright" not in RV.lower())
check("表单选项与编辑台的 VIDEO_LABELS 一致", all(f"'{k}'" in RV for k in DI.VIDEO_LABELS))
check("review.yml 触发时传的 mode：素材包与日播各一步", f'-f "mode={DI.PACK_MODE}"' in RV and f'-f "mode={DI.DAILY_MODE}"' in RV)
check("news-video.yml 的 mode 选项含日播且默认日播", f"'{DI.DAILY_MODE}'" in WF and WF.split("default:")[2].lstrip().startswith(f"'{DI.DAILY_MODE}'"))

print("3. daily-ai.yml：旧口播步骤已移除，只留指引")
check("没有 build_audio / build_podcast_video / publish_youtube 步骤（注释里提到不算）",
      not re.search(r"run: python scripts/(build_audio|build_podcast_video|publish_youtube)", DAILY))
check("仍注明 DAILY_AI_NARRATION 与新闻视频去向", "DAILY_AI_NARRATION" in DAILY and "news-video.yml" in DAILY)
check("每日出刊生成分镜草稿（日播旁白可在发布前改），news-video 复用并在缺失时重新生成",
      "run: python scripts/build_shotlist.py" in DAILY and "--reuse" in WF)

print("4. 编辑台：review_inputs / trigger_review / push_issue 的 video 参数")
inp = DI.review_inputs("2026-10-07", True, video=True)
check("发布 + 出视频 → 选项正确", DI.VIDEO_LABELS[inp["video"]] is True and DI.PUBLISH_LABELS[inp["publish"]] == "publish")
check("不发布时即使勾了视频也不传 video 输入（走表单默认）", "video" not in DI.review_inputs("2026-10-07", False, video=True))
check("默认不传 video 输入（老调用、老测试不变）", "video" not in DI.review_inputs("2026-10-07", True))
ran = []
class R:
    returncode, stderr, stdout = 0, b"", b""
DI.trigger_review("2026-10-07", True, runner=lambda c, **k: (ran.append(c), R())[1], video=True)
check("gh 命令带 video 输入（勾选框 = 出日播）", any(a.startswith("video=发布后出日播") for a in ran[0]))
page = io.open("scripts/desk_page.py", encoding="utf-8").read()
check("编辑台有「同时出视频」勾选，跟着发布按钮显示，并随推送请求发出", 'id="chkVideo"' in page and "$('videoOpt').hidden = STATUS !== 'draft'" in page
      and "{date: DATE, publish, video, confirm: DATE, base_blob: BLOB}" in page)
admin = io.open("scripts/admin.py", encoding="utf-8").read()
check("后台把 video 传给 push_issue", 'payload.get("video") is True' in admin and "video=video" in admin)

print("5. YouTube 元数据")
digest = {"date": "2026-10-07", "headline": "开源追平<b>前沿</b>", "tldr": "一句速读。"}
video = {"date": "2026-10-07", "headline": "开源追平前沿", "take": "我更关心验证。", "take_approved": True,
         "video": {"intro_sec": 2.5},
         "stories": [{"id": "s1", "title": "OpenAI公开722篇稿", "url": "https://github.com/openai/math"},
                     {"id": "s2", "title": "Anthropic三档准入", "url": "javascript:alert(1)"}],
         "shots": [{"id": 1, "kind": "take", "start": 0.0}, {"id": 2, "kind": "chapter", "label": "数学走向验证", "start": 19.5},
                   {"id": 3, "kind": "chapter", "label": "安全三档", "start": 100.0}, {"id": 4, "kind": "outro", "start": 360.0}]}
title, desc, tags = Y.build_metadata(digest, video)
check("标题只说事（2026-11-05 起不带「｜栏目名 日期」），不含尖括号", title == "开源追平前沿" and "内参" not in title and "<" not in title, title)
check("简介第一行是栏目名 · 日期，接着是批准的判断", desc.startswith(f"{brand.PRODUCT_ZH} · 10月7日\n\n我的判断：我更关心验证。"), desc[:60])
check("章节：00:00 开场 + 片头偏移后的章节 + 明天看什么", "00:00 开场" in desc and "00:22 数学走向验证" in desc and "01:42 安全三档" in desc and "06:02 明天看什么" in desc)
check("来源链接只放 http(s)", "https://github.com/openai/math" in desc and "javascript:" not in desc)
check("合成声音说明 + 品牌名，没有口号", "合成声音" in desc and brand.PRODUCT_ZH in desc and "打破焦虑" not in desc)
check("标签含品牌与公司名（中文标题里也能抓到）", brand.BRAND_ZH in tags and "OpenAI" in tags and "Anthropic" in tags and "AI内参" not in tags)
check("请求体：unlisted 默认 + 合成媒体声明 + 非儿童", Y.PRIVACY == "unlisted" and Y.request_body("t", "d", [])["status"] == {"privacyStatus": "unlisted", "selfDeclaredMadeForKids": False, "containsSyntheticMedia": True})
t2, d2, _ = Y.build_metadata(digest, dict(video, take_approved=False))
check("判断未批准 → 简介不带判断、用速读", "我的判断" not in d2 and d2.startswith(f"{brand.PRODUCT_ZH} · 10月7日\n\n一句速读。"))
t3, d3, _ = Y.build_metadata(digest, None)
check("老用法（只有 digest）也能出标题", t3 == "开源追平前沿")

print("5b. 横屏一周最多传 3 条：最强那件 ≥ 7 分才传，没满就在周末补齐")
_wd = tempfile.mkdtemp(prefix="daily_ai_week_")
def _vj(date, title, uploaded=False):
    v = {"date": date, "stories": [{"id": "s1", "title": title}]}
    if uploaded: v["video"] = {"youtube": {"id": "x"}}
    json.dump(v, open(os.path.join(_wd, f"video_{date}.json"), "w"), ensure_ascii=False)
    return v
STRONG, WEAK = "OpenAI融资未达300亿美元目标一半", "某小公司完成A轮融资"
check("周一强选题 → 传", Y.long_upload_decision(_vj("2026-11-02", STRONG), _wd)[0] is True)
_vj("2026-11-02", STRONG, True)
ok_, why_ = Y.long_upload_decision(_vj("2026-11-03", WEAK), _wd)
check("周二弱选题、本周还早 → 不传，原因写清楚", ok_ is False and "分" in why_, why_)
_vj("2026-11-04", STRONG, True); _vj("2026-11-05", STRONG, True)
ok_, why_ = Y.long_upload_decision(_vj("2026-11-06", STRONG), _wd)
check("本周已传 3 条 → 再强也不传", ok_ is False and "已传 3 条" in why_, why_)
_wd2 = tempfile.mkdtemp(prefix="daily_ai_week2_"); _wd, _keep = _wd2, _wd
check("周日、本周一条都还没传 → 弱选题也补上（保证每周有几条）", Y.long_upload_decision(_vj("2026-11-08", WEAK), _wd)[0] is True)
check("YOUTUBE_LONG_PER_WEEK=0 → 不限（每天传）", Y.long_upload_decision({"date": "2026-11-03", "stories": []}, _keep, per_week=0)[0] is True)
check("工作流：held 时 Shorts 照跑、不算上传失败", "needs.video.outputs.yt_ok == 'held'" in WF and "steps.yt.outputs.yt_ok != 'held'" in WF
      and "YOUTUBE_LONG_PER_WEEK: ${{ vars.YOUTUBE_LONG_PER_WEEK }}" in WF)

print("6. build_shotlist --require-published：草稿跳过、不调模型、写 GITHUB_OUTPUT")
tmp = tempfile.mkdtemp(prefix="daily_ai_wf_")
dp = os.path.join(tmp, "digest_2026-10-07.json")
d = json.load(io.open("data/digest_2026-10-07.json", encoding="utf-8")); d["status"] = "draft"
json.dump(d, io.open(dp, "w", encoding="utf-8"), ensure_ascii=False)
out = os.path.join(tmp, "gh_out.txt")
env = dict(os.environ, GITHUB_OUTPUT=out, DAILY_AI_DATA_DIR=tmp, OPENAI_API_KEY="")
r = subprocess.run([sys.executable, "scripts/build_shotlist.py", "--date", "2026-10-07", "--require-published"], capture_output=True, text=True, env=env, timeout=120)
got = io.open(out, encoding="utf-8").read() if os.path.exists(out) else ""
check("草稿 → exit 0、shotlist_ok=0、带日期", r.returncode == 0 and "shotlist_ok=0" in got and "date=2026-10-07" in got and "草稿" in r.stdout, r.stdout + r.stderr)
r = subprocess.run([sys.executable, "scripts/build_shotlist.py", "--date", "2099-01-01"], capture_output=True, text=True, env=env, timeout=120)
check("找不到那期 → 非零退出、人话", r.returncode != 0 and "找不到" in r.stderr)

print("7. notify_failure：video 类型有专属文案")
import types
sys.modules.setdefault("resend", types.ModuleType("resend"))
import notify_failure as NF
subj, body = NF.message("video", "data/digest_2026-10-07.json", "https://example.com/run")
check("主题 / 正文指向这一期与重跑入口", "2026-10-07" in subj and "新闻视频" in subj and "Run workflow" in body and "https://example.com/run" in body)
check("正文列出「成片已出但 YouTube 上传失败」这一常见原因（refresh token 被撤销 / 失效、重新授权、产物里留着 mp4）",
      "refresh token" in body and "撤销" in body and "--auth" in body and "部署指南" in body and "手动传" in body)

print("8. publish_youtube：三种结局写 GITHUB_OUTPUT yt_ok=1|skipped|0；失败把异常前 300 字打到 stderr")
tmp8 = tempfile.mkdtemp(prefix="daily_ai_yt_")
mp4 = os.path.join(tmp8, "2026-10-07.mp4"); io.open(mp4, "wb").write(b"\x00" * 16)
vj = os.path.join(tmp8, "video_2026-10-07.json")
json.dump({"date": "2026-10-07", "headline": "开源追平前沿", "shots": [], "stories": [], "video": {"file": mp4}},
          io.open(vj, "w", encoding="utf-8"), ensure_ascii=False)
dj = os.path.join(tmp8, "digest_2026-10-07.json")
json.dump({"date": "2026-10-07", "headline": "开源追平前沿", "status": "published"}, io.open(dj, "w", encoding="utf-8"), ensure_ascii=False)
Y.DATA = tmp8     # digest 从临时目录找，别碰仓库
_per_week = Y.LONG_PER_WEEK; Y.LONG_PER_WEEK = 0   # 这一节测上传本身：周限额关掉（限额在 5b 和本节末尾单测）

def run_yt(upload=None, creds=False, path=vj):
    """进程内跑 main()（不联网：upload 换成假的）。返回 (GITHUB_OUTPUT 内容, stderr)。"""
    out = os.path.join(tmp8, "gh_out.txt")
    if os.path.exists(out): os.remove(out)
    keys = ("YOUTUBE_CLIENT_ID", "YOUTUBE_CLIENT_SECRET", "YOUTUBE_REFRESH_TOKEN", "GITHUB_OUTPUT")
    saved = {k: os.environ.get(k) for k in keys}
    for k in keys[:3]:
        if creds: os.environ[k] = "x"
        else: os.environ.pop(k, None)
    os.environ["GITHUB_OUTPUT"] = out
    orig_upload, orig_argv = Y.upload, sys.argv
    if upload is not None: Y.upload = upload
    err, so = io.StringIO(), io.StringIO()
    try:
        sys.argv = ["publish_youtube.py", path]
        with contextlib.redirect_stderr(err), contextlib.redirect_stdout(so):
            Y.main()
    finally:
        Y.upload, sys.argv = orig_upload, orig_argv
        for k, v in saved.items():
            if v is None: os.environ.pop(k, None)
            else: os.environ[k] = v
    return (io.open(out, encoding="utf-8").read() if os.path.exists(out) else ""), err.getvalue()

def boom(*a, **k): raise RuntimeError("invalid_grant: Token has been expired or revoked. " + "x" * 1000)
got, err = run_yt(creds=False)
check("没配凭证 → yt_ok=skipped（不算失败）、stderr 给 --auth 指引", "yt_ok=skipped" in got and "yt_ok=0" not in got and "--auth" in err)
got, err = run_yt(upload=boom, creds=True)
check("上传抛异常 → yt_ok=0、异常前 300 字进 stderr（截断）", "yt_ok=0" in got and "invalid_grant" in err and "x" * 200 in err and "x" * 400 not in err)
check("invalid_grant → 提示 refresh token 被撤销 / 失效与重新授权命令", "refresh token" in err and "撤销" in err and "--auth" in err)
got, err = run_yt(upload=lambda *a, **k: None, creds=True)
check("上传没返回 id → 也算失败 yt_ok=0", "yt_ok=0" in got and "没有返回视频 id" in err)
got, err = run_yt(upload=lambda *a, **k: "vid123", creds=True)
check("上传成功 → yt_ok=1 + youtube_url / youtube_id", "yt_ok=1" in got and "youtube_url=https://youtu.be/vid123" in got and "youtube_id=vid123" in got and not err)
v2 = json.load(io.open(vj, encoding="utf-8")); d2 = json.load(io.open(dj, encoding="utf-8"))
check("成功后回写分镜表 video.youtube 与 digest.youtube", v2["video"]["youtube"]["id"] == "vid123" and d2["youtube"]["url"] == "https://youtu.be/vid123" and d2["youtube"]["privacy"] == "unlisted")
got, err = run_yt(upload=boom, creds=True)
check("这期已传过 → 不重传（重跑补 Shorts 时不多一条重复视频），yt_ok=1 + 原链接", "yt_ok=1" in got and "youtube_id=vid123" in got and not err)
v2["video"].pop("youtube"); json.dump(v2, io.open(vj, "w", encoding="utf-8"), ensure_ascii=False)
os.remove(mp4)
got, err = run_yt(upload=lambda *a, **k: "vid123", creds=True)
check("找不到 mp4 → yt_ok=0（成片那步过了却没文件 = 失败，不是跳过）", "yt_ok=0" in got and "找不到视频" in err)
got, err = run_yt(upload=lambda *a, **k: "vid123", creds=True, path=os.path.join(tmp8, "nope.json"))
check("找不到分镜表 → yt_ok=0", "yt_ok=0" in got and "找不到分镜表" in err)
io.open(vj, "w", encoding="utf-8").write("{not json")
got, err = run_yt(upload=lambda *a, **k: "vid123", creds=True)
check("分镜表读不了 → yt_ok=0（别让 yt_ok 空着）", "yt_ok=0" in got and "读分镜表" in err)
check("三种结局退出码都不抛（上面全是正常返回）；脚本不再写旧键 youtube_ok", "youtube_ok" not in got)
Y.LONG_PER_WEEK = _per_week
json.dump({"date": "2026-10-07", "headline": "开源追平前沿", "shots": [], "stories": [{"id": "s1", "title": "某小公司完成A轮融资"}],
           "video": {"file": mp4}}, io.open(vj, "w", encoding="utf-8"), ensure_ascii=False)
io.open(mp4, "wb").write(b"\x00" * 16)
got, err = run_yt(upload=boom, creds=True)
_v = json.load(io.open(vj, encoding="utf-8"))
check("周限额：弱选题、周三还早 → yt_ok=held、不上传、原因记进 video.youtube_held", "yt_ok=held" in got and not err
      and "分" in (_v["video"].get("youtube_held") or {}).get("reason", ""), (got, err, _v["video"]))

_nv = io.open(".github/workflows/news-video.yml", encoding="utf-8").read()
_rep = _nv[_nv.index("\n  report:\n"):]                        # 最后一个 job（不依赖 PyYAML：CI 是裸环境）
_run = _rep[_rep.index("run: |"):]
check("每日汇总：机器人触发的运行（GitHub 不发 workflow_run）由 report job 在 video + shorts 结束后补发；人手动触发的不重复",
      "needs: [video, shorts]" in _rep and "always()" in _rep and "github.actor == 'github-actions[bot]'" in _rep
      and "actions: write" in _rep and "gh workflow run daily-report.yml" in _run and "${{" not in _run, _rep[:400])
_dr = io.open(".github/workflows/daily-report.yml", encoding="utf-8").read()
check("daily-report 认补发带来的工作流路径 / 结果 / 链接（兜底在 shell 里）", "IN_EVENT_PATH: ${{ inputs.event_path }}" in _dr
      and 'EVENT_PATH="${EVENT_PATH:-$IN_EVENT_PATH}"' in _dr and 'EVENT_CONCLUSION="${EVENT_CONCLUSION:-$IN_CONCLUSION}"' in _dr
      and "IN_RUN_URL: ${{ inputs.run_url }}" in _dr)
import glob as _glob, re as _re
_bare = [(os.path.basename(f), m) for f in _glob.glob(os.path.join(".github", "workflows", "*.yml"))
         for m in _re.findall(r"(?<![(\w])vars\.\w+ [!=]= '[^']*'", io.open(f, encoding="utf-8").read())]
check("工作流里不直接拿没设默认值的仓库变量去比（null 会被转成数字，!= '0' 永远为假）", _bare == [], _bare)
check("积木版不再渲完又压一遍：直接按产物码率渲、上传渲出来的那条", "FIN_RENDER_CRF" in WF and "blocks-${VIDEO_DATE}.mp4" not in WF and "/daily-*.mp4" in WF)
check("积木版 job 默认开：变量没设也跑", "if: (vars.VIDEO_BLOCKS || '1') != '0' && needs.video.outputs.date != ''" in WF)
print(f"\n{ok} passed, {fail} failed")
sys.exit(1 if fail else 0)
