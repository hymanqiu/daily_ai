# 一手 AI 日报 · daily_ai

把 **follow-builders feed**（顶尖 AI builder 的 X 动态 / AI 播客整集 / 工程博客）、**订阅简报**
（AINews、Latent Space、Peter Yang、AI Valley，加上 OpenAI / Anthropic / DeepMind / Hugging Face 官方博客、Import AI 与几档播客的 show notes —— 直接从 RSS/网页抓，**不靠 Gmail，可退订**）与
**YouTube 频道订阅**（官方 Atom feed，免 key）这三路信息，
每天合并、**按专题归类、通俗改写**成一份杂志风日报，并配一段 **单人讲述** 的口播音频，收进可永久回看的归档网站。

> 仿照 `startup_idea/daily-stock`（每日美股简报）的产品形态与「锁死设计、只换数据」哲学，
> 把题材从「美股」换成「AI 圈每日要闻」，把双人对话播客换成 **单人讲述**。

## 这是什么

```
三路素材                              编排者(Claude)                 产物
─────────                            ─────────────                 ─────
follow-builders feed  ┐                                       ┌→ 杂志风日报网页 中/英双语(site/)
 (X / 播客 / 博客)     │                                       │   digest_<日期>.html / .en.html
订阅简报(RSS/网页直取)  ├─→ 归类 + 通俗改写 → digest JSON ──────┤   (含「📺 今日频道更新」清单)
 (AINews/官方博客/播客/简报)  (prompts/remix-digest.md)   └→ 新闻视频 mp4(output/video/，发布后出片)
YouTube 频道订阅       ┘     + 英文翻译(prompts/translate-digest.md)
 (Atom feed + best-effort 字幕)    + 分镜表(prompts/build-shotlist.md)
```

> **中英双语网页**：每期日报网页同时出中文版 `digest_<日期>.html` 和英文版 `digest_<日期>.en.html`
> （两页顶部可一键互切），并各有一份归档索引 `index.html` / `index.en.html`。英文版由「翻译步骤」
> 为网页可见字段补内联 `_en` 字段而来；口播/微信仍是中文（口播是中文单人音频，英文页不展示播放器）。

**关于信息源（可退订邮件）**：源 2 默认由 `scripts/fetch_newsletters.py` 直接从公开 RSS/网页抓取
（AINews、Latent Space、Peter Yang、OpenAI News、Hugging Face、DeepMind、Mistral / Google AI / NVIDIA / YC 官方博客、Lenny's、Import AI、Microsoft Blog、播客走 RSS；AI Valley 走 beehiiv 网页；Anthropic 三个站、Meta AI、DeepSeek 没有 RSS、走 `html_index` 抓索引页；Techmeme 的科技商业头条走 `techmeme_river` 读全天列表页），所以你可以**退订这些邮件、邮箱只留我这一份**。
唯一例外是 **Every**（every.to 付费墙、无公开 feed）——它的旗舰 AI 内容「AI & I」播客已由 source 1 覆盖；
若想要 Every 简报全文，保留它的邮件、由 Gmail 连接器补这一个源即可。

**两种运行方式**：
- **交互版（默认，零密钥）**：像 follow-builders skill 那样由 Claude 驱动，你说一句「来一期 AI 日报」或
  `/daily-ai` 即可，音频本机用 macOS `say` 零成本合成。适合随时手动出一期、质量最高。
- **Option B · 无人值守（像 daily-stock）**：GitHub Actions 每天定时自动跑（不依赖精确触发时刻，触发即跑）——
  `generate_brief.py` 用 OpenAI 按同一套 `prompts/` 规则归类改写、部署 Vercel、Resend 发邮件。关机也跑。
  口播稿/音频/视频暂停中（评估质量后再开；口播稿默认不再生成，`DAILY_AI_NARRATION=1` 可恢复），当前只出文字版日报。
  需要 OpenAI / Resend / Vercel 密钥（复用你 daily-stock 的即可）。详见 `部署指南.md` 的 **2C**。

## 文件说明

| 路径 | 作用 |
|------|------|
| `.claude/skills/daily-ai/SKILL.md` | **从这里开始** —— `/daily-ai` 编排手册（Claude 按它跑六步） |
| `prompts/remix-digest.md` | 核心提示：三路素材 → 按专题归类、通俗改写成 digest JSON（含数据诚实铁律） |
| `prompts/narrate-podcast.md` | **单人讲述**口播稿提示（非双人对话，通俗易懂） |
| `prompts/translate-digest.md` | **英文翻译提示**：把 digest 网页可见字段译成地道英文，补内联 `_en` 字段（网页中英双语用） |
| `prompts/select-stories.md` / `write-story.md` / `assemble-digest.md` | **内容流水线 v2 的三段提示**：选题（挑 6~12 条、打分、找一手链接、避开近 10 期已报道）→ 逐条写作（带原文正文，禁止套话）→ 汇编（分专题、写解读、速读）。完整路径：`prompts/select-stories.md`、`prompts/write-story.md`、`prompts/assemble-digest.md` |
| `prompts/weekly-roundup.md` | 周刊提示：怎么从一周的条目里找跨天线索、挑回头读的、写下周看点；编辑部不表态，署名观点只属于作者 |
| `prompts/draft-my-take.md` | 起草「我的判断」（2~3 句第一人称观点，中英各一，**草稿**；人审核后才对外）|
| `prompts/build-shotlist.md` | **新闻视频分镜表**：digest → 镜头数跟着事实走（通常 15~35 个）（冷开场 / 章节卡 / 来源截图 / 数字卡 / 引语卡；第三人称新闻播报，不放作者判断，换下一件新闻说过渡语），讲 3~5 件事；**质量优先、不凑字数**，只管上限：旁白超过 2900 字提示（配音实测约 4.7 字/秒 → 超 10 分钟），低于 600（空稿）或高于 3500 才打回；同一镜里没有新事实的复述句只提示。冷开场：第一镜 `hook` 只报头条（1~2 句，不预告其余几件、不报件数），配头条大数字 + 其余几件的目录条；顶层 `cover_title`（≤14 字）做封面 / 缩略图标题；画面每 ≈5 秒换一次（`scripts/video_beats.py`） |
| `prompts/quality-checklist.md` | 发布前质检清单（防幻觉 / 防风格漂移） |
| `scripts/fetch_followbuilders.sh` | 取「源 1」：封装 follow-builders 的 `prepare-digest.js`，零密钥 |
| `scripts/add_host_episode.py` | **主持单集（作者自己的声音）**：录音 → 单声道 mp3 → `site/audio/host_<date>.mp3`，以 `kind: host` 登记进同一个 `podcast.xml`（与日播互不挤占，最多 200 期）。命令行版；编辑台「播客」视图（`scripts/desk_podcast.py`）是上传 + 试听 + 直接推到 main 的版本 |
| `scripts/fetch_newsletters.py` | 取「源 2」：直接从 RSS/网页抓订阅简报与官方博客（AINews、Latent Space、OpenAI/Anthropic/DeepMind/Hugging Face 官方、Import AI、播客 show notes、AI Valley、Techmeme 头条），无需 Gmail、可退订；`rss` / `beehiiv_web` / `html_index` / `techmeme_river` 四种取法 |
| `scripts/fetch_youtube.py` | 取「源 3」：**订阅 YouTube 频道**，官方 Atom feed 抓当天新视频（免费无 key）+ best-effort 取字幕。频道清单见 `config/sources.json` 的 `youtube_channels[]` |
| `scripts/build_site.py` | 结构化 digest JSON → 杂志风单日页（中文 `.html` + 英文 `.en.html`）+ 中英历史归档索引 + **站内订阅页** `subscribe.html`（视觉规范唯一真源） |
| `scripts/build_audio.py` | 取 digest 的口播稿 → **单一音色** mp3（**分段合成**，回填时长 + `segments` 供视频字幕）|
| `scripts/build_podcast_video.py` | digest（音频 + `segments`）→ **单人讲述视频**（NeuronX 黑底 + 标题 + 波形 + 烧录字幕，1920×1080）→ `output/<date>.mp4`，供 YouTube/B站 |
| `scripts/publish_youtube.py` | **自动上传 YouTube**（Data API v3，OAuth refresh token）：标题/简介/标签取自 digest；`--auth` 一次性拿 token。没配凭证则跳过 |
| `scripts/tts.py` | 可插拔单人 TTS（`macos` 本机零成本 / `openai` / `doubao` 占位）；`synthesize_segments` 分段合成带时序 |
| `scripts/build_wechat.py` | digest JSON → **微信公众号图文**（全内联样式，可直接粘进秀米/135/公众号编辑器）+ **两张封面图**（宽 2.35:1 / 方 1:1，Playwright 截图）+ 导语 + `pack.json` |
| `scripts/publish_wechat.py` | 读 `pack.json`：认证号调 API 建草稿 / 个人号打印手动排版指引（封面、阅读原文、摘要都给好）|
| `scripts/build_x_thread.py` | digest → **X thread 草稿**（默认中文 `data/x_thread_<date>.md`；`--lang en/both` 或 `X_THREAD_LANG` 另出英文 `.en.md`；逐条标加权字数，**手动发布**、不调 X API）|
| `scripts/build_shotlist.py` | digest → **新闻视频分镜表** `data/video_<date>.json`（按 `prompts/build-shotlist.md`）。校验闸门：url 必须真实出自 digest，数字 / 引语必须出自该条原文（否则降级成截图镜头），旁白里出现「我」整篇打回（复用作者改过的稿只提示），章节旁白没过渡语按位置补「首先 / 接下来 / 最后」，开场里预告其余几件 / 报件数的句子整句删掉，开场大数字必须出自 digest 原文（否则去掉、开场卡改放封面标题），`cover_title` 超过 20 字回退 headline，结构或篇幅不对整篇打回重试一次；另给每镜生成朗读版 `tts_text`（缩写拆字母）。新分镜 `take_approved` 恒为 true（视频不放作者判断，2026-10-19 起）；只有旧分镜（第一镜是判断卡）判断未审核时下游不出片 |
| `scripts/capture_shots.py` | 分镜表 → **每镜一张画面** `output/video/<date>/shot_NN.png`（回填 `image` / `image_kind` / `image_h`）。截图镜：推文走官方嵌入页截图套黑底外框、网页整页截图（最高 3 屏，吸顶导航放回文档流，cookie 只拒绝不接受，遇人机验证页不绕过）→ 抓不到回退 og:image → 再回退标题卡；判断 / 开场 / 收尾渲染 `templates/video_card.html` 的黑底卡片（开场卡 = 头条大数字 + 其余几件的目录条）；另渲染封面 `intro.png`（`cover_title` 大字，给 YouTube 缩略图，默认不进视频时间轴）；**章节 / 数字 / 引语**用本件事的真实画面（网页截图 / 推文 / 文章配图）做底、再叠一张**透明文字层**（`shot_NN_overlay.png`，草稿里单独一条轨道，可删可挪），任一步失败回退黑底整卡。另收每件事的**配图**（文章大图、推文及上级 / 被引用推文的媒体、同一件事其它出处的 og:image）→ `story_<id>_mK.png`，最多 3 张，纯解析网页、不调模型。`--cards-only` 不联网只渲染卡片，`--only 3,7` 重抓指定镜头。网页截图镜头顺手取页面句子，按 `scripts/evidence.py` 挑一句原文写进 `evidence`（供合成时「原文划亮」） |
| `scripts/build_video_audio.py` | 分镜表 → **按句配音 + 时间轴** `output/video/<date>/narration.mp3`，回填每镜 `start/dur` 和逐句 `cues`（字幕用 narration 原句，朗读用 `tts_text`）。**默认 `doubao2`（豆包语音合成 2.0 · 刘飞 2.0，2026-10-27 起）**：单人模型逐句合成，不会串音，失败整期回退播客大模型；`doubao_podcast` 把所有句子当「轮」一次送播客大模型、按轮号对回精确时间戳，缺轮回退逐句合成；其它引擎逐句合成后用 ffmpeg 补句间 / 镜间静音再拼接，总时长按 ffprobe 重标定；`doubao_podcast` 配完再过一遍：逐句测音高，念成另一位（女声）主播的句子单独重配、拼回原位（记在 `audio.voice_fixed`，要 numpy），换下一件新闻前插 0.8 秒停顿 |
| `scripts/build_news_video.py` | 前三步产物 → **成片** `output/video/<date>/<date>.mp4`（+ `.srt` / `.ass`）。时间线：（冷开场，默认没有片头；分镜表里有 `intro_image` 才在最前加 2.5s 标题卡）每镜窗口到下一镜 start → 片尾停 1.5s；每镜按 ≈5 秒切成多段（`scripts/video_beats.py`：主画面 → 配图轮流 → 推近 / 拉远交替，长截图分段滚动），章节 / 数字 / 引语叠透明文字层，镜头首尾淡入淡出；非满屏画面（推文 / og / 配图 / 视频片段）用画面本身模糊放大压暗做底；逐句字幕烧录 + 来源角标 + 右下角品牌角标；成片 2560×1440（`scripts/video_frame.py`），每段按成片参数编码并烧字幕、拼接只复制流（一遍编码）。带 `evidence` 的网页截图镜头，第一段换成原文划亮片段 `fx_NN.mp4`（`scripts/fx_clips.py`；有且最新就复用，缺了且装有 Node 依赖就补渲），裁到段长、加首尾淡入淡出后进 concat；拿不到片段（没依赖 / `VIDEO_FX=0` / 渲染失败）回退下滚。旧分镜（带判断卡）判断未审核（`take_approved` 不是 true）拒绝出片，`--allow-draft` 仅本机试片 |**背景音乐**：`assets/bgm/` 下第一个 mp3 循环铺底（授权留底见 `assets/bgm/LICENSES.md`），音量 `BGM_VOLUME`（默认 0.07，比旁白低约 20 dB），旁白出声时再自动压低，片尾淡出；`BGM_FILE=0` 关掉，横屏 / 竖屏共用。
| `scripts/video_beats.py` | **画面节拍**（合成脚本与草稿导出共用，纯确定性、不调模型）：镜头窗口 → ≤5 秒一段的画面段列表。≤5.75 秒一段、更长按 ≈5 秒切且每段不短于 2 秒；判断 / 开场 / 收尾卡不拆；第 1 段主画面，之后轮流换这件事的配图（每张只用一次），没有配图时推近 / 拉远交替，长截图按主画面段数均分整页滚动；叠层贯穿本镜各段，淡入淡出只在镜头首尾 |
| `scripts/evidence.py` | **原文划亮的挑句**（纯确定性、不调模型）：网页截图范围内的正文句子 → 与这件事的英文摘要 `summary_en` 比对过门槛，且必须和本镜旁白对得上（旁白里的数字——中文「18亿」换算成 1.8 billion 再比——或夹的英文词，对不上就不划亮）→ 按稀有度加权排序，旁白数字 / 英文词对上的优先、标题数字次之 → 输出原句、逐行坐标与黑白底。原文一定是页面上原样存在的句子 |
| `scripts/fx_clips.py` | **原文划亮片段**（成片与草稿共用）：带 evidence 的截图镜头第一段 → Remotion 渲染 → `fx_NN.mp4`（成片画幅 2560×1440 / 30fps / tv 色域、不带淡入淡出、帧数向上取整不短于段长）+ `fx_NN.json`（输入指纹 key 与帧数）。截图 / 原句坐标 / 段长 / 组件源码任一变了才重渲，否则复用；一次只打一个 Remotion 包，只放要用的截图；失败只跳过不阻断。CI 在配音之后跑，片段随素材包下载 |
| `video_fx/` | **Remotion 动效工程**（Node，`npm ci --prefix video_fx`）：`ScreenshotEvidence` 组合 = 截图推近到原文 → 逐行划亮 → 其余淡化，动效取自 `stock-long-video` 的推近 / 证据高亮 / 证据淡化组件。`npm run preview --prefix video_fx` 开 Studio 看 demo；`video_fx/tools/locate_quote.py` 可给任意网页 + 原句单独出一份 demo 素材 |
| `templates/video_card_anim.js` | **文字层入场动效**（2026-11-17 起）：章节 / 数字 / 引语的文字层进场时，数字从 0 数上去、文字块滑入、标签和来源依次出现（约 1 秒，只用缓出）。`capture_shots.py` 在 `VIDEO_CARD_ANIM=1` 时用**同一份卡片模板**逐帧截出这 1 秒（`anim_NN_000.png`…，截帧时才把这个文件注入页面——模板本身不带脚本），分镜表记 `overlay_anim`；`build_news_video.py` 在这一镜第一段先放这些帧、再接静态文字层（最后一帧和静态层逐像素相同，不会跳）。帧不进素材包；帧不在 / 截帧失败 / 接入失败都退回静态文字层。CI 默认开，仓库变量 `VIDEO_CARD_ANIM=0` 关 |
| `video_fx/src/ShortCard.tsx` | **竖屏数字卡 / 引语卡动画**（2026-11-18 起，`SHORT_FX_CARDS=1`）：数字从 0 数上去并弹出、强调色横线扫开、说明逐行升起；引语左边一道强调色竖线往下长、引语逐行升起；硬切进来的第一帧就有字。版式对齐原来的 ASS 版（位置、字号一致，折行由 `build_short.py` 用同一个算法算好传过去），标题 / 字幕 / 品牌小字仍由 ASS 叠。一条竖屏里的几张卡共用一个 Remotion 包；哪一张渲不出来，那一张回到 ffmpeg 底 + ASS 字。和钩子卡一样：本机默认关，CI 默认开，仓库变量 `SHORT_FX_CARDS=0` 关。下载不了 Remotion 自带浏览器的环境设 `VIDEO_FX_BROWSER=<浏览器路径>` |
| `scripts/chart_clips.py` + `video_fx/src/NewsChart.tsx` | **新闻视频的图表**（2026-11-18 起，默认开，仓库变量 `VIDEO_CHARTS=0` 关）：模型可以在截图镜头上加一个 `chart` 字段——`compare`（几个同单位的数放在一起比）、`timeline`（带日期的几件事）、`graph`（谁和谁是什么关系），全片最多 2 个。`build_shotlist.py` 逐项校验：每个数字、日期、名字都必须在这条新闻的标题 / 摘要里逐字出现，对比的几个数单位必须相同；有一处不合格就去掉图表、镜头照旧是截图镜头。配音之后 `chart_clips.py` 用 Remotion 把图表渲成 `chart_NN.mp4`（黑白风，底图是这一镜的来源截图），合成时放在这一镜的第一段，之后回到截图；渲不出来 / 接不上都照旧放截图。校验保证不了「这几个数该不该比」，头几期要看一眼成片里的图表 |
| `scripts/visual_qc.py` | **成片画面质检（通用）**：一遍解码查黑屏（连续 0.3 秒全黑）、闪帧（单帧亮度突变 / 整帧发白）、画面静止，并把每秒一帧拼成检查表 `qc/sheet_NN.jpg`（机器查不出的文字重叠 / 出界靠它看）。`check_video.py` 对横屏成片跑一遍：黑屏 / 闪帧进质检提醒（不拦上传），「连续 3 秒不动」先只记在 `qc.visual.notes` 和 Step Summary；`build_short.py` 出竖屏后也跑一遍，结果记在 `short.json` 的 `visual_qc`。检查表各留成 Actions 产物 `news-qc-<日期>` / `news-qc-short-<日期>`（1 天）。开关：`VIDEO_VISUAL_QC=0` / `--no-visual`、`SHORT_VISUAL_QC=0`。财经视频的 `fin_qc.py` 用的也是它 |
| `scripts/fin_*.py` + `video_fx/src/fin/` | **财经视频（积木式，代码直接出画面）**：`fin_data.py` 取真实数据（带来源和日期，取不到写「未取得」）→ `fin_footage.py` 真实画面素材库（检索 / 下载 / 拆镜头，同一镜头只用一次）→ `fin_video.py` 时间轴 + 审美规范校验 + Remotion 渲染 → `fin_qc.py` 逐秒截图 + 黑屏 / 闪帧 / 静止质检。积木库 12 块（标题、大数字、折线、赛跑图、柱状对比、关系网、资金流向、地球推近、时间线、引语、实拍、片尾），配色 / 字体 / 缓动只在 `video_fx/src/fin/theme.ts`。编排手册与审美手册见 `.claude/skills/finance-video/`，样片分镜 `data/finvideo/ai-money-loop/`；下文「财经视频」一节有用法 |
| `scripts/build_capcut_draft.py` | 前三步产物 → **CapCut / 剪映草稿 + 素材包**（方案 2：你在剪辑软件里换画面、套模板、导出）。视频轨（有片头图才放片头卡）+ 每镜一张图（长截图按宽铺满、位置关键帧从页顶滚到页底；卡片推近 5%）+ 音频轨旁白 + 文本轨逐句字幕；素材复制进草稿文件夹；另出 `subtitles.srt` 与 `broll_<date>.md`（每镜时间段、旁白、换画面建议、AI 提示词）。带 `evidence` 的截图镜头，第一段放原文划亮**视频素材** `fx_NN.mp4`（素材包里有就用；缺了且本机装有 `video_fx` 依赖就补渲，`--no-fx-render` 不补渲），B-roll 清单注明划的是哪句。`--install` 直接装进 CapCut / 剪映草稿目录（主文件 `draft_info.json`，兼容旧版再写一份 `draft_content.json`；CapCut 9.5 与剪映实测可开）。**已有同名草稿绝不覆盖**（自动加 `_2` 后缀）；`export_draft()` 供编辑台调用 |
| `scripts/build_vertical_video.py` | **竖屏试水版**（小红书 / 抖音，本机手动；编辑台「视频」标签的「竖屏」区块一键出 + 发布文案）：素材包 → 不烧字幕的横屏（缓存 `vertical/clean.mp4`）→ 1080×1920：顶部品牌 + 当前这件事的标题、中间横屏画面裁 4:3 放大到 1080×810（素材镜居中裁、文字卡靠左裁）、画面外铺模糊压暗底、下面逐句大字幕 + 来源角标，四周给平台界面留空；章节镜不放章节卡，改放这件事的第一张素材。`--story s1` 只截一件事、`--story all` 每件各一条、不填出整期；单件开头的串场话（「接下来，」「再来看 X。」）按配音原轨的停顿切掉。用法见部署指南 5.2 |
| `scripts/pull_videos.py` | **本机自动拉成片和素材包**：最近 3 期已传 YouTube、本机还没有的成片 mp4（产物 `news-video-<日期>`）和素材包（`news-pack-<日期>`）下到 `output/video/<日期>/`（复用编辑台的 `desk_issues.download_video` / `download_pack`）；CI 重跑过的（线上成片 / 分镜表和本机 `.video.json` / `.pack.json` 记的版本对不上）自动重下，旧成片留作 `<日期>_旧版.mp4`；每期各最多试 3 次（`.desk/video_pull.json`）。本机 LaunchAgent `com.chen.dailyai-video-pull` 每小时跑一次；`--date` 拉指定一期，`--no-pack` 只拉成片 |
| `scripts/build_podcast_feed.py` | **日播播客源**：旁白 `narration.mp3` → 单声道 64 kbps mp3（约 3~5 MB / 最长约 10 分钟）→ `site/audio/daily_<date>.mp3`，登记进 `data/podcast_episodes.json`（同一天重跑只替换），重写 `site/podcast.xml`（RSS 2.0 + iTunes 标签，最近 60 期，旧 mp3 自动清掉），并回填 digest 的 `podcast.audio / duration_hms`（网页出播放器）。不调模型。在 Apple Podcasts / 小宇宙 / Overcast 里「通过 URL 添加」`<站点>/podcast.xml` 订阅 |
| `scripts/build_xhs.py` | digest → **小红书素材包**：`data/xhs_<date>.md`（标题 ≤20 字 / 正文 / 话题 / 发布清单）+ `output/xhs/<date>/` 下 3:4 图文卡 PNG（封面、每专题一张、我的判断、收尾）；**只在本机跑、手动发布**，不进 Actions、不调接口；未审核的判断不进正文和卡片，卡片文字被截断 / 溢出会告警 |
| `scripts/brand.py` | **品牌名唯一真源**（主品牌 NeuronX / 栏目 一手 AI 日报 / 域名 neuronxlab.com；2026-10-26 起没有口号）：网页、邮件、微信、封面、品牌图都从这里取 |
| `scripts/build_brand_assets.py` | 生成 `assets/brand/` 下的字标 logo、favicon、X 横幅、默认分享卡（HTML → PNG，需 playwright） |
| `scripts/fact_check.py` · `prompts/fact-check.md` · `prompts/fact-check-digest.md` | **发布前事实核对**（v2 的一步）：逐句对照原文 / 素材判定，证据要逐字抄、代码校验；`FACT_CHECK=on`（2026-10-30 起默认）重写 / 删句 / 拿掉、拿掉太多停在草稿，`shadow` 只记录；英文版数字换算比对。见部署指南「发布前事实核对」 |
| `scripts/fact_check_backtest.py` | 事实核对**回测**：对历史期次重新抓原文、跑核对（只读，不改任何期次），出一份报告看误报 |
| `scripts/pipeline_v2.py` | **内容流水线 v2**：选题 → 读原文 → 逐条写作 → 汇编。选题漏填一手链接时从素材里补；读完原文再定稿（同分读全原文的优先）。条目链接只能来自素材或抓取结果；汇编阶段改不了条目正文；流程说明句自动删除；数字找不到出处的列给作者核对。任何一段失败由 `generate_brief.py` 回落 v1 |
| `scripts/fetch_article.py` | **读原文**：把一手链接抓成正文（静态抓取用标准库）。网页取 `<article>`/`<main>`；推文走 oEmbed；t.co 短链展开；YouTube/PDF 不抓；静态正文不足 400 字或被挡（403 / 5xx）时用 playwright 渲染一次（付费墙站点除外，`FETCH_RENDER=0` 关）。结果缓存在 `data/raw/articles/` |
| `scripts/issue_status.py` | **草稿闸门**（唯一真源）：`status` 不是 `published` 就按草稿处理——不进归档 / RSS、页面 noindex、不发读者邮件；旧期次没有该字段 = 已发布 |
| `scripts/publish_issue.py` | 发布某一期：`status` 草稿 → 已发布并记 `published_at`，其余字段不动；幂等（已发布不重复、不重发邮件） |
| `scripts/notify_review.py` | 给**作者**发审核提醒：预览链接 + 判断草稿 + 表单入口（`AUTHOR_EMAIL`，没设用 `TO_EMAIL` 第一个）。2026-10-25 起只在没自动发布时发（`AUTO_PUBLISH=0`，或 v2 回落 v1，主题写明原因） |
| `scripts/voice_ab.py` · `.github/workflows/voice-ab.yml` | **配音串音对比实验**（手动跑）：最近带英文的句子按 A 男声原文 / B 男声英文名拆开 / C 男声英文名加引号 / D 女声原文各配几遍（`only` 只跑部分方案；C 就是线上朗读稿，2026-10-27 起英文名加引号），用串音检测数句数和秒数，结果在 Step Summary、音频在产物 |
| `scripts/fix_narration.py` | **配音前修旁白**（`news-video.yml`，分镜表之后、配音之前）：模型对照日报核旁白，确认的复述句、和原文对不上的句子直接删掉（只删不写），删不了的留给质检提醒；作者改过的稿不动；记在分镜表 `narration_fix`。`NARRATION_FIX=on/report/off`。见部署指南「配音前修旁白」 |
| `scripts/check_video.py` | **视频质检**（合成后、上传前，`news-video.yml` 自动跑）：配音引擎是否用上 / 回退、串音（只查播客大模型）、语速、静音、缺画面、音画时长；配音前没核过旁白时再让模型对照日报核一遍；有问题发邮件，严重问题拦下 YouTube / Shorts。见部署指南「视频质检」 |
| `scripts/story_score.py` | **竖屏选题打分**（2026-11-04 起）：YouTube Shorts / B站竖屏 / 国内精修版共用；大公司 + 钱 / 安全 / 冲突 + 数字加分，小公司常规融资、小众评测扣分；纯规则、可复现。`python scripts/story_score.py data/video_<date>.json` 看每件分数 |
| `scripts/publish_youtube.py` | **YouTube 横屏**：标题只写主标题（2026-11-05 起不带日期）；**一周最多传 `YOUTUBE_LONG_PER_WEEK`（默认 3）条**，选题分 ≥ 7 的日子优先、周末补齐，不传那天 `yt_ok=held`、Shorts 照常 |
| `scripts/publish_shorts.py` | **YouTube Shorts**：素材包 → 每件事一条竖屏（`--brand neuronx`）→ 按选题分（`story_score.py`）挑够分的最多 `SHORTS_MAX`（默认 2）件上传（有精修版就传精修版、用它的标题，2026-11-05 起），记录写回 `video.shorts`，重跑不重传 |
| `scripts/digest_take.py` | **「我的判断」审核门控**（唯一真源）：`my_take.approved` 不是布尔 `true` 就绝不渲染——AI 起草、人审核后才署名；文字归一与长度校验也在这里 |
| `scripts/set_take.py` | **审核「我的判断」**：只改 digest 的 `my_take`（留空保留草稿 / 只保存 / 批准 / 撤回），其余字段不动；`--show` 只看状态。填表工作流背后的脚本，本机也能跑 |
| `scripts/safe_url.py` | **链接协议白名单**（唯一真源）：digest 里的 `url` 进 `href` 之前只放行 `http(s)://`，其余（`javascript:` / `data:` 等）当作没有链接；网页、邮件与微信图文都走这里 |
| `scripts/generate_brief.py` | **Option B 无人值守**：取三路素材（**三路都按 `lookbackHours` 过滤旧内容**）→ OpenAI 按 prompts 归类改写 + 翻译网页英文版 + 起草「我的判断」（口播稿默认关，`DAILY_AI_NARRATION=1` 开启）（`DAILY_AI_TRANSLATE=0` 可关；失败降级仅中文）。`--dry-run` 可不花钱自测 |
| `scripts/admin.py` | **本地后台**：`python scripts/admin.py` 起个只监听 `127.0.0.1` 的网页。首页是**编辑台**（改稿、预览、发布，见 `desk_issues.py`）；`/sources` 是**订阅频道后台**：图形化增删/启停订阅频道、改专题与 `lookbackHours`，保存时先备份再写回 `config/sources.json`（可选一键 git 提交 / push 到当前分支；**默认拒绝直接 push 到 `main`/`master`**，可用 `--protected-branches` 调整）。「只有 admin 能用」靠两层：只监听本机 + 管理员密码登录。第一次用先 `python scripts/admin.py --set-password` |
| `scripts/desk_issues.py` | **本地编辑台的后端**：一律以 `origin/main` 为准（不读写工作区、不切分支）——读某一期、把你的改动存成「相对线上版本的一组修改」放在本机 `.desk/`（不入库）、用 `build_site.render_page` 出预览、推送时在 `origin/main` 顶端叠一个只含这一期 JSON 和改稿记录（`data/edits/edits_<日期>.json`）的提交，再用 `gh` 触发 `review.yml` 重建 / 发布。只能改白名单里的字段；速览 / 正文 / 深度解读里的 `<span>` 等行内标签没配对时那一处不保存（推送前服务端再查一遍）；预览用的副本会带上 `data-desk` 定位标记（`annotate_preview`，只在预览里，正式页面和推送的 JSON 里没有）；线上版本在你动手后变了会报冲突、不推送。编辑台自己不改 `status`、不发邮件 |
| `scripts/desk_translate.py` | **编辑台的「翻译成英文」**：把「中文改了、英文没改」的地方交给模型翻译（规则与每日出刊同源：`prompts/translate-digest.md` 的翻译铁律；同时给模型原中文和原英文，只改变了的地方），译文只填进英文栏、不自动推送。密钥取本机环境变量或仓库根目录的 `.env`（`OPENAI_API_KEY`），不进日志、不回给页面 |
| `scripts/desk_page.py` | 编辑台的页面（`admin.py` 的首页）：左边按字段改稿（中 / 英切换对照；顶部有吸顶的状态条和分段目录，带警告 / 改动 / 没保存的数量），右边实时预览（聚焦输入框预览跟着滚并描边，点预览里的文字跳到对应输入框；手机上顶栏收成一行），可切到 X thread / **小红书**（标题 / 正文 / 话题一键复制，卡片图按需生成、可复制 / 下载 / 打包）；改动自动存本机；「推送改动」「发布这期」都要确认 |
| `scripts/desk_auth.py` | **后台 / 编辑台的登录层**：管理员密码（只存加盐 PBKDF2 哈希到 `config/.admin_auth.json`，权限 600、不入库）、会话 cookie（HttpOnly + SameSite=Strict，12 小时过期，后台重启即失效）、来源检查（Host 必须是本机、写请求的 Origin 必须是后台自己且为 JSON——别的网页没法借你的浏览器调后台接口）、连续输错 5 次锁 60 秒 |
| `scripts/publish_x.py` | **把 X thread 发出去**：与手动版 thread 内容一致，用 X API v2 逐条回复串成一串。默认只演练；草稿 / 缺 `SITE_BASE_URL` / 超字数拒绝；同一期同一语言只发一次，中途失败可从断点续发；需 `tweepy` 与四个 X 密钥 |
| `scripts/build_weekly.py` | **周刊**：把一周已发布的日报合成一期草稿（跨天线索 / 最值得回头读 / 本周的判断原文照录 / 下周看什么）。数据 `data/weekly/<ISO 周>.json`，页面 `digests/digest_<周日日期>_weekly.html`，复用日报的建站、草稿闸门、邮件、发布；条目与链接由脚本注入，数字找不到出处的列给作者核对 |
| `scripts/send_buttondown.py` | **发给订阅者**：把已发布的一期交给 Buttondown 群发（`check` 只检查 / `list` 按状态列订阅者 / `draft` 建草稿 / `send` 群发）；草稿期次不发。正文复用 `send_email` 的渲染，Buttondown 负责信纸与退订链接 |
| `scripts/send_email.py` | **Option B**：Resend 发「速读 + 专题 + 全文链接 + 音频」读者邮件；草稿期次拒发（`ALLOW_DRAFT_EMAIL=1` 放行） |
| `scripts/notify_author.py` | **发给作者的提醒**（失败告警、审核提醒、请核对数字 / 核对改动、视频质检、监控告警）：先发 Telegram（`TELEGRAM_BOT_TOKEN` + `TELEGRAM_CHAT_ID`），没配或出错再发邮件 |
| `scripts/daily_report.py` · `.github/workflows/daily-report.yml` | **每日汇总**（Telegram）：出刊 / 发布 / 日播 / 播客 / YouTube / Shorts / B站横屏 / B站竖屏 / 手机发布包 哪些 ✅ 哪些 ❌，附出问题那次运行的链接、请核对数字、当天用量；新闻视频跑完发完整版，出刊 / 发布失败或停在草稿马上发 |
| `.github/workflows/send-telegram.yml` · `docs/工作流.png` | **发文件到作者的 Telegram**（手动）：把 `docs/` 下的文件原图发过去（本机没有 Telegram 密钥）。`docs/工作流.png` 是当前每日工作流图，源文件 `docs/工作流.html`（浏览器打开 / Playwright 截图重出） |
| `scripts/notify_failure.py` | **Option B**：流水线任一步失败时发告警邮件，避免静默断更（`if: failure()` 触发，尽力而为）|
| `scripts/collect_metrics.py` · `scripts/metrics_branch.sh` · `.github/workflows/metrics.yml` · `config/metrics.json` | **监控面板（一期）**：每天汇总用量（tokens / 配音 / 发信，填了单价就估花费）、信息源（来了多少、用上多少、几天没更新）、工作流成功率、内容质量、Buttondown 订阅、仓库与 Actions 产物容量，算告警（新告警才发邮件）；数据推到单独的 `metrics` 分支（不部署）。见部署指南「监控面板」 |
| `scripts/build_distribute.py` | **分发包**（本机）：一期的横屏 / 竖屏（硬链接）+ B站 / 视频号 / 抖音 / 小红书各一份按平台上限截好的标题、简介、话题 → `output/distribute/<date>/`，拖进一键分发工具或手动发。每小时 `pull_videos.py`、编辑台出完竖屏、「视频」页按钮都会更新；B站横屏 / 竖屏的文案（`bilibili_post` / `bilibili_short_post`）自动投稿也用这一份。见部署指南 5.3 |
| `scripts/publish_bilibili.py` | **B站横屏投稿**（news-video.yml，YouTube 之后）：biliup 的 `stream_gears`，扫码登录的 cookie 存 Secret `BILIBILI_COOKIES`（`--login` 一次性扫码）；带 AI 创作声明（`BILIBILI_COPYRIGHT=3` + `BILIBILI_EXTRA_FIELDS`，投稿后网页上改不了）、「4:3 安全」封面、默认审核过就公开（`BILIBILI_DELAY_HOURS`）；从 biliup 日志里认出 bvid 记进分镜表 `video.bilibili`。见部署指南「自动投 B站」 |
| `scripts/publish_bilibili_shorts.py` | **B站竖屏**（shorts job）：每期按选题分挑最多 2 件 NeuronX 竖屏（`BILIBILI_SHORTS_MAX`），按北京时间 `BILIBILI_SHORTS_TIMES`（默认 08:00,12:30）定时公开，共用横屏的 cookie 和 AI 声明；投上的件记进 `video.bilibili_shorts` |
| `scripts/build_short.py` · `prompts/build-short.md` | **竖屏精修版**（shorts job，2026-10-31 起）：国内三平台每天一条（选题分最高的那件；抖音 / 视频号够分时第 2 条，`--extra`）——单独写 40 秒短稿（第一句点主角、结尾不提问；数字 / 英文名必须出自原始材料，不合格打回重写一次）、逐句配音、原生竖屏画面（另出 3:4 封面，只进 Actions 产物）；小红书 AI晨读 版、抖音 / 视频号 NeuronX 版；记进 `video.short`。见部署指南「竖屏精修版」 |
| `.github/workflows/short-redo.yml` | **竖屏重出**（2026-11-17 起，填表）：用某一期留下的素材包（1 天内）按现在的代码重写第 1、2 条竖屏（`SHORT_REWRITE=1`）、重发手机发布包；不动横屏 / YouTube / 播客 / B站 |
| `.github/workflows/short-take.yml` | **竖屏加观点**（2026-11-16 起，填表、手机可用）：选第几条、第几个观点候选（或自己写一句）→ 用记下的同一份短稿在最后加一句观点重渲两个品牌 → `send_phone_pack.py --final` 发最终版到 Telegram；记进 `video.short.take`。见部署指南「多家出处 + 你的观点」 |
| `scripts/send_phone_pack.py` | **手机发布包**（shorts job）：精修版发到作者 Telegram——AI晨读 版视频、NeuronX 版视频、一条文案（状态行 + 小红书 / 抖音 / 视频号三段），有抖音 / 视频号第 2 条（2026-11-04 起，够分才有）就多一条 NeuronX 版视频、文案里多两段；最后小红书图文卡（一组图 + 文案）；标题点一下复制、每段下面「发完记一笔」链接（`DESK_URL`）；不发封面和固定提醒；精修版没出成改发试水版；发一步记一步（`video.phone_pack`） |
| `scripts/platform_stats.py` · `scripts/auto_stats.py` | **各平台发布数据**（编辑台「数据」→「各平台」）：六个平台每天一行（YouTube 自动填、国内三个平台靠截图收件箱、B站 / X 手填），近 14 天对比配同期订阅变化，存 `data/platform_stats.json`（推到 main，两台设备同时改有冲突检测）；`auto_stats.py` 在 metrics.yml 里每天按 YouTube id 自动填 YouTube 一行，涨粉按每晚的订阅数快照相减（要 `YOUTUBE_API_KEY`），手填的不覆盖；B站不带登录一律 412，2026-10-31 起改手填（`AUTO_STATS_BILIBILI=1` 才请求） |
| `scripts/stats_inbox.py` · `stats-inbox.yml` | **各平台截图收件箱**（2026-11-04 起，每 4 小时）：作者每周把小红书 / 抖音 / 视频号「作品数据」截图发到 Telegram 机器人 → 识图抄数 → 按标题对回期次 → `data/platform_posts.json`（每条作品）+ `data/platform_stats.json`（每天 × 平台，手填不覆盖）→ 回一条对上了几条。只认 `TELEGRAM_CHAT_ID` |
| `scripts/weekly_review.py` | **各平台周报**（metrics.yml，每周一 Telegram）：上周各平台条数 / 播放（比上周）/ 互动率 / 涨粉 + 同期邮件订阅变化，标出最好的平台和数据不全的平台；同一周不重复发；末尾提醒发截图 |
| `scripts/source_stats.py` | 每期按源统计：解析喂给模型的素材，记下每个源来了几条、被日报用上几条 → `digest["source_stats"]` |
| `scripts/desk_theme.py` | 本地后台三个页面（编辑台 / 数据 / 订阅频道）共用的配色和左侧导航条（浅色「报社编辑部」风格），页面里放占位符、加载时替换 |
| `scripts/desk_metrics.py` | 编辑台「数据」页（`/metrics`）：读 `origin/metrics` 上的快照画出来，只读 |
| `scripts/usage_log.py` · `scripts/commit_usage.sh` | **用量记账**：每次调模型（tokens）、配音（字数 / 秒）、发邮件各记一行到 `data/usage/<日期>/<运行标识>.jsonl`；各工作流最后一步 `if: always()` 补提交。Actions 里默认记，本机设 `DAILY_AI_USAGE=1` 才记。给监控面板用 |
| `assets/neuronx_banner.png` / `neuronx_icon.png` | **NeuronX 品牌资源**（黑白极简横幅 + icon）。icon 缩成 `neuronx_icon_180/512.png` 当站点 favicon |
| `assets/neuron_accent.png` | 从横幅裁出的神经元配图，黑白封面右侧点缀（黑底无缝融合）|
| `templates/cover_branded.html` | **NeuronX 黑白封面模板**：标题为主角 + 日期 + NeuronX 报头 + 神经元配图 + FIRST-HAND SIGNAL · LESS ANXIETY（`build_wechat.py` 截成 wide/square）|
| `templates/card_wechat.html` | 备用封面卡片（无 `assets/neuron_accent.png` 时回退用）|
| `templates/card_xhs.html` | 小红书 3:4 图文卡模板（黑白 NeuronX 风格，`build_xhs.py` 截图用）|
| `.github/workflows/review.yml` | **审核与发布的填表入口**（Actions 页面 / GitHub 手机 App）：改「我的判断」+ 选「发布这期」→ `set_take.py` / `publish_issue.py` 改 JSON → 重建网页 / 微信图文 / X thread 并部署；只在本次刚发布时发读者邮件 |
| `.github/workflows/weekly.yml` | 周刊：周一早上自动生成上一周的周刊并直接发布（`AUTO_PUBLISH=0` 时只生成草稿并提醒）；手动 `publish` 发布（归档 / RSS / 邮件 / 订阅者），`republish` 只重建 |
| `.github/workflows/post-x.yml` | 手动：演练 / 真发某一期的 X thread（中文或英文），发完把每条 id 记回 digest |
| `.github/workflows/subscribers.yml` | 手动：检查 Buttondown 接口 / 给某一期建草稿 / 补发给订阅者 |
| `.github/workflows/email-only.yml` | 手动：只发邮件（给作者那一份），不动网站 |
| `.github/workflows/republish.yml` | 备用入口：已在 GitHub 上手改过 digest JSON 时，**不重新生成**，只重建网页 / 微信图文 / X thread 并部署 |
| `.github/workflows/daily-ai.yml` | **Option B**：每天自动生成并**自动发布**（2026-10-25 起：日报+微信素材+部署 → 触发 review.yml 发布 + 出日播；`AUTO_PUBLISH=0` 或 v2 回落 v1 时停在草稿、给作者发审核提醒；失败告警；当天已有日报则跳过，`force` 可重生成；准点靠 cron-job.org 外部触发；口播音频暂停；日播由 `news-video.yml` 在发布后出：旁白 mp3 进播客订阅源 + 视频传 YouTube）|
| `vercel.json` | 静态站托管配置（根设为 `site/`；整站允许收录，仅 `/wechat/` 复制页带 noindex）|
| `templates/template_digest.html` | 标杆样例 —— 双击即可看「一份合格日报长什么样」（由渲染器产出，勿手改 CSS） |
| `config/sources.json` | 三路源定义（含 `youtube_channels[]` 频道清单）+ 专题候选 + 口播配置 |
| `site/` | 归档网站（`index.html` 历史索引 + `digests/` 永久页 + `audio/` 口播） |
| `tests/` | **源 3 的离线测试**（154 项，不联网、不需要密钥）。`python tests/run_all.py` 一键跑完 |
| `data/` | 每日产物：`digest_<date>.json`、`fb_<date>.json`（原始 feed）、`youtube_channel_ids.json`（handle→频道 ID 缓存，随 CI 提交，避免每天重复联网解析） |
| `部署指南.md` | 定时自动化、换 TTS 引擎、推送 Telegram、部署 Vercel/Pages |

## 快速开始

```bash
# 0) 依赖：node（取 feed）、python3、macOS 的 say + ffmpeg（本机配音）。装 follow-builders skill。
#    可选：pip install -r requirements.txt（仅当你要用 openai 等云 TTS）

# 1) 在本项目目录里对 Claude Code 说：
#    「来一期今天的 AI 日报」  或  /daily-ai
#    —— Claude 会自动跑完取数→归类→写稿→配音→出网页六步。

# 2) 也可手动跑脚本（数据自己准备好 data/digest_<date>.json 后）：
python scripts/build_audio.py data/digest_2026-06-23.json
python scripts/build_site.py  data/digest_2026-06-23.json
open site/index.html

# 3) 出一份微信公众号版（图文 + 两张封面图）：
python scripts/build_wechat.py   data/digest_2026-06-23.json   # → site/wechat/<date>/
python scripts/publish_wechat.py data/digest_2026-06-23.json   # 看手动排版指引（或配认证号建草稿）
open site/wechat/2026-06-23/cover_wide.png
```

## 想调整？

- **专题怎么分 / 侧重哪类** → 改 `prompts/remix-digest.md`
- **口播多口语 / 多长 / 换音色** → 改 `prompts/narrate-podcast.md` 或 `config/sources.json` 的 `podcast.*`
- **版式 / 配色** → 改 `scripts/build_site.py` 的 `PAGE_CSS`（唯一真源）
- **加一个订阅源 / 管订阅频道** → 图形化：`python scripts/admin.py` 起本地后台（仅本机可访问，管理员密码登录；第一次先 `python scripts/admin.py --set-password`），打开 `/sources`，表单增删/启停订阅频道、改专题与新鲜度窗口；或直接手改 `config/sources.json`（RSS/网页源在顶层 `web_newsletters[]`，Gmail 源在 `sources.gmail_newsletters.senders`）
- **管要深度抓取的 YouTube 频道** → 后台「YouTube 频道（深度抓取）」分区，或改 `config/sources.json` 顶层 `youtube_channels[]`（`name/handle/url/channel_id/enabled/note`）。**这是「决定抓哪些」的唯一真源**；整集转写/深度提取由另一条 pipeline 读本数组、只处理 `enabled:true` 的频道完成（本仓库不含该抓取逻辑）
- **内容新鲜度窗口**（多旧的条目算「今天」）→ 改 `config/sources.json` 的 `lookbackHours`（默认 30h）；隔几天没跑想补抓，临时 `fetch_newsletters.py --lookback-hours 168`
- **换封面风格 / 品牌** → 换 `assets/neuronx_banner.png`+`neuronx_icon.png`（并重裁 `neuron_accent.png`）；调封面排版/字号改 `templates/cover_branded.html`
- **每天自动 / 推送 / 上线** → 见 `部署指南.md`

## 订阅 YouTube 频道（源 3）

想每天跟踪某些 YouTube 频道的更新并总结进日报，编辑 `config/sources.json` 的 `youtube_channels[]`：

```jsonc
{ "name": "Anthropic", "handle": "@anthropic-ai", "enabled": true, "note": "Claude 官方" }
```

写 `handle` 就行（也可直接写 `channel_id` 跳过解析）。脚本会把 handle 解析成频道 ID 并缓存到
`data/youtube_channel_ids.json`，之后不再重复联网解析。

```bash
python scripts/fetch_youtube.py --resolve        # 只解析 handle，核对配对没配错
python scripts/fetch_youtube.py --max 2          # 抓当天新视频（+ 字幕）
python scripts/fetch_youtube.py --no-transcript  # 只要标题+简介，最快
```

**先核对一次**：`--resolve` 会额外取一次 feed 把频道真名取回来，看输出里每个频道的
`resolved_title` 是不是你要的那个频道。

这一步不能省。handle **不存在**时会在 `errors` 里报「没找到 channel_id」，一眼可见；
但 handle **打错却恰好是另一个真实频道**时（如 `@OpenAl` 之于 `@OpenAI`），解析会静默成功，
之后每天都抓错频道——`resolved_title` 是唯一能发现这种情况的地方。

### 字幕取不到是正常的

频道更新（标题/链接/发布时间/简介）走 YouTube 官方 Atom feed，**几乎不会失败**。
字幕则是 best-effort：YouTube 会限流机房 IP，**GitHub Actions 上大概率取不到**。取不到时：

- 条目自动降级成「标题 + 简介」，并带 `transcript_status`（`blocked` / `none` / `error`）；
- `prompts/remix-digest.md` 的**铁律 F** 会要求模型**只能**依据标题和简介写「某频道发了一期讲 X 的视频」，
  **绝不允许**顺着标题编造视频内容——一个标题党标题 + 模型的想象 = 假新闻；
- 这类视频仍会出现在日报末尾的「📺 今日频道更新」清单里（标题 + 原链接），不会丢。

想要接近 100% 的字幕命中率，配一个住宅代理即可，代码无需改动：

```bash
gh secret set YOUTUBE_PROXY --body "http://user:pass@host:port"
```

代理密码不会外泄：脚本输出里只以布尔值 `"proxy": true` 表示配没配，且所有报错在离开脚本前
都会把 URL 里的 `user:pass` 擦成 `***`——因为这些报错会被原样拼进 prompt 发给 OpenAI。

### 改完怎么自测

```bash
python tests/run_all.py          # 2462 项，全离线，约十几秒
```

每个 PR 和每次 push 到 `main` 时 CI 也会自动跑一遍（`.github/workflows/tests.yml`）。
它**不装任何依赖**——测试全程不联网、不需要密钥，`resend`/`openai`/`playwright` 没装也能过。

覆盖：Atom feed 解析、字幕轨选择（中文优先、人工字幕优先于自动生成）、新鲜度过滤、
字幕预算封顶、`has_transcript` 与实际喂入内容一致、无字幕条目必带铁律 F 警告、
HTML 转义、代理凭据擦洗、`baseUrl` host 白名单、旧 digest 向后兼容，
以及一组**文档漂移哨兵**——CLI 参数、输出字段、`transcript_status` 取值若与
docstring 对不上就会红（这套代码前后改了五轮，注释脱节是最常见的问题）。

测试不联网、不需要任何密钥，也不会碰 `data/youtube_channel_ids.json`
（缓存统一指向临时目录）。

### 成本与时间的两道闸

源 3 增加的几乎全是 **input** token（口播稿默认已停；开启后长度由 `PODCAST_MIN_CHARS` 写死，output 不变）。
默认配置下日均约 +800 token/天；为了防止「6 个频道同一天各发 2 条且字幕都取到」的高峰把
成本顶上去，有两道闸：

| 环境变量 | 默认 | 作用 |
|---|---|---|
| `YOUTUBE_PROXY` | 不设（直连）| 取字幕走的住宅代理 `http://user:pass@host:port`。不设就直连，取不到字幕自动降级。密码不会外泄（见上）|
| `YOUTUBE_TOTAL_TRANSCRIPT_BUDGET` | `24000` 字符 | 一期日报**所有**字幕加起来的上限（≈6000 token）。超出的视频退化成标题+简介，元数据照样进「今日频道更新」清单，不会丢 |
| `YOUTUBE_TRANSCRIPT_IN_PROMPT` | `4000` 字符 | 单集字幕喂进 prompt 的上限 |
| `YOUTUBE_DEADLINE_SECONDS` | `360` 秒 | 每日出刊路径的整体时间预算。超了就不再取字幕，保住已拿到的频道更新——否则最坏情况能跑 20 分钟以上，被上游 subprocess 超时 kill，当天频道更新会全丢。**`--resolve` 不受它约束**（那是人工核对命令，不在出刊路径上）|
| `YOUTUBE_INCLUDE_SHORTS` | 不设（**丢弃 Shorts**）| 设任意非空值就连 Shorts 一起收（也可用 `--include-shorts`）。默认丢弃的依据：实测 6 个频道近 15 条共 90 个条目里 20 条是 Shorts，其中 16 条简介为空（Dwarkesh Patel 独占 13 条）；没字幕又没简介，铁律 F 下模型什么都写不了，只会把「今日频道更新」占满。**代价**：像 Anthropic「Meet Claude Fable 5.1」那种带 695 字符简介的发布通告也会被滤掉 |
| `YOUTUBE_LANG_PREF` | `zh,zh-Hans,zh-CN,en,en-US` | 字幕语言优先级。同一语言下**人工字幕优先于自动生成**。想只要英文字幕就设成 `en,en-US` |
| `YOUTUBE_MIN_USEFUL_TRANSCRIPT` | `500` 字符 | 一段字幕至少多长才值得喂给模型。预算余额低于它时该条直接退化成标题+简介，避免塞进一段截断到没意义的「字幕」却宣称取到了 |
| `YOUTUBE_MAX_TRANSCRIPT_CHARS` | `8000` 字符 | 抓取阶段单集字幕的保存上限（`YOUTUBE_TRANSCRIPT_IN_PROMPT` 是再往下喂给模型时的上限）|
| `YOUTUBE_DESC_IN_PROMPT` | `2500` 字符 | 视频简介喂进 prompt 的上限。**2026-10-19 从 600 提到 1500**：长视频的简介是编辑写的摘要 + 完整章节表，而章节表普遍起始于第 600~1100 字符，600 恰好把最值钱的部分切掉（实测 30 条正片里 15 条带章节表，12 条被 600 切没，a16z 的 9 条全军覆没）。在字幕长期取不到的现状下，章节表是唯一能拿到的「整集讲了什么」。代价约 +8200 input token/月。**同日再从 1500 提到 2500**（与下面 `YOUTUBE_MAX_DESC_CHARS` 对齐，覆盖最长的那条章节表），再 +约 5800 token/月 |
| `YOUTUBE_MAX_DESC_CHARS` | `2500` 字符 | 抓取阶段视频简介的保存上限。**2026-10-19 从 1500 提到 2500**，与 `YOUTUBE_DESC_IN_PROMPT` 对齐：带章节表的长视频里章节表最远结束在第 1717 字符（YC「AI Safety Fact vs. Fiction」），1500 会把它切掉。2000 就够覆盖当前全部 17 条，2500 是留余量。**这两个上限必须一起改** —— 只抬抓取端，喂 prompt 时仍按旧值切，等于没改 |
| `DAILY_AI_VIDEO_DEDUPE_DAYS` | `3` 期 | 往回看几期来给视频去重：出现在这几期日报里（「今日频道更新」清单或专题正文）的链接，今天不再收。30h 的新鲜度窗口 × 24h 的出刊节奏必然重叠约 6 小时，发布在重叠区的视频否则会连着两天各登一次（实测 17 期里 32 个视频重复了 7 个）。看 3 期而不是 1 期是为了扛住「某天断更」。设 `0` 关闭 |
| `YOUTUBE_CACHE_PATH` | `data/youtube_channel_ids.json` | handle→频道 ID 缓存的位置。**给测试用的**：默认那个文件被 git 跟踪、且由 CI 提交回仓库，测试若直接往它写，`git add -A` 可能把测试造的假 ID 一并提交 |

> **预算按 `youtube_channels[]` 的顺序消耗**：忙日里排在前面的频道先拿字幕，排最后的可能一直
> 拿不到。想让某个频道优先，把它在配置里往上挪。被跳过的视频元数据不受影响，照样进
> 「今日频道更新」清单。

## 财经视频（积木式）

和日报的新闻视频是两条独立的线：这条线**不截图、不走剪辑软件**，一期视频就是一份分镜表，画面由 Remotion 积木逐帧算出来。
对 Claude Code 说「做一期财经视频：<选题>」即可（skill：`.claude/skills/finance-video/`）；也可以手动跑：

```bash
npm ci --prefix video_fx                                                          # 首次
python scripts/fin_data.py prices NVDA --start 2022-11-01 --interval 1wk --out data/finvideo/<slug>/data/nvda_price.json
python scripts/fin_video.py timeline data/finvideo/<slug>/storyboard.json          # 配音（TTS_PROVIDER）+ 时间轴；没配引擎只出字幕
python scripts/fin_video.py lint     data/finvideo/<slug>/storyboard.json          # 审美手册的硬性标准，有错误不渲染
python scripts/fin_video.py render   data/finvideo/<slug>/storyboard.json --scale 0.5   # 小样；--scale 1 出 1080p 正片
python scripts/fin_qc.py             data/finvideo/<slug>/storyboard.json          # 逐秒截图 + 黑屏 / 闪帧 / 静止
```

- **硬性标准**（`fin_video.py lint` 拦截）：配色只有黑 / 金 / 红；不用震屏、闪白；每个画面 ≤ 6.5 秒；图表必须带来源和日期，
  查不到如实标「未取得」；同一个实拍镜头只用一次。详见 `.claude/skills/finance-video/reference/aesthetic.md`。
- **样片**：`data/finvideo/ai-money-loop/`（「AI 的钱，在转圈吗？」，12 个场景）。行情来自 Yahoo Finance 接口；
  交易金额、财报、引语目前只到「搜索摘要」核验级别（见各数据文件的 `verification` 和 `caveats`），正式发布前要逐条打开原始页面核对。
- 成片和素材在 `output/finvideo/<slug>/`（不入库）。

## 设计原则（与 daily-stock 一致）

1. **锁死设计，只换数据**：视觉写死在 `build_site.py`，每天产出一致，杜绝风格漂移。
2. **数据诚实 > 数据完整**：每条必带原始链接，没链接宁可不收；承认「素材没提」就是专业。
3. **解读 > 罗列**：区隔点在每个专题的 🔍 深度解读，把因果讲清，而非堆数字。

---
*仅供学习参考 · 公开信息梳理 · 不构成任何投资或决策建议 · 每条均附原始链接*
