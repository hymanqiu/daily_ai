---
name: daily-ai
description: 一手 AI 日报 —— 把 follow-builders feed（顶尖 builder 的 X 动态 / AI 播客 / 工程博客）、订阅简报（AINews、Latent Space、Peter Yang、AI Valley，直接从 RSS/网页抓取；Every 走 Gmail）与 YouTube 频道订阅（官方 Atom feed + best-effort 字幕）三路素材合并，按专题归类、通俗改写成一份杂志风日报（网页出中英双语两版）。口播音频当前暂停（用户明确要求时才做）。用户说「来一期 AI 日报 / 今天 AI 圈有什么 / 跑 daily-ai / /ai每日」时触发。
---

# 一手 AI 日报 · 编排手册（/daily-ai）

你是这个项目的编排者。每次触发时，按下面的步骤把**三路素材**做成**一份专题日报（中英双语网页）**（口播当前暂停，见 Step 4），
收进归档网站。设计理念沿用 daily-stock：**锁死设计与规则，只换当日内容**；脚本负责确定性的渲染/合成，
你负责「读素材 → 归类 → 通俗改写 → 译成英文」这件只有 LLM 能做好的事。

项目根目录：本 skill 所在仓库（含 `scripts/`、`prompts/`、`data/`、`site/`）。下面命令都在项目根运行。

---

## Step 0 · 定位与日期
- 确认项目根（含 `scripts/build_site.py`）。今天日期用环境里的当前日期，记作 `<DATE>`（如 `2026-06-23`）。
- 产物文件：`data/digest_<DATE>.json`。

## Step 1 · 取「源 1」：follow-builders feed
```bash
bash scripts/fetch_followbuilders.sh > data/fb_<DATE>.json
```
- 输出 JSON 含 `x[]`（builder 推文）、`podcasts[]`（最多 1 集整集转写）、`blogs[]`、`stats`。
- 若 `stats.totalTweets` 与 `podcastEpisodes` 都为 0，源 1 今天没货，**继续走源 2**别中断。

## Step 2 · 取「源 2」：订阅简报（首选直取，不靠 Gmail）
**首选**：直接从公开 RSS/网页抓最新一期——这样用户可以退订邮件、邮箱不爆。
```bash
python scripts/fetch_newsletters.py --max 2 > data/news_<DATE>.json
```
输出 `newsletters[]`，每个源含 `items[{title, url, published, content}]`。已配置可直取的源（见 `config/sources.json` 的 `web_newsletters`）：
- **AINews**（`news.smol.ai/rss.xml`，信息密度最高，优先挖）— 现已是 Latent Space 的一个栏目
- **Latent Space**（`latent.space/feed`，深度访谈/评论）
- **Peter Yang**（`peteryang.substack.com/feed`，Behind the Craft）— 最新一篇可能是付费预览，所以 `--max 2` 多取一篇免费的
- **AI Valley**（`theaivalley.com` 网页直抓，无 RSS）— content 开头有少量导航文字，忽略即可

读每个源的 `content` 提炼它今天讲的几件事 + **各自的原始链接**（优先用正文里指向的原始 url）。
某个源 `items` 为空或进了 `errors`，就跳过并在汇报里说明，**不要编内容**。

> **新鲜度过滤（防隔夜内容）**：脚本默认按 `config/sources.json` 的 `lookbackHours`（约 30h）过滤掉过旧条目。
> 所以某源返回空 + `errors` 里标「近 N h 内无更新」≠ 源坏了，而是它今天确实没发新内容——直接跳过即可，别去翻旧文硬凑。
> **若你隔了几天没出刊、想补抓**：加大窗口 `python scripts/fetch_newsletters.py --max 2 --lookback-hours 168`（放宽到 7 天）。

> **Every**（`hello@every.to`）是付费墙、无公开 feed，脚本抓不到正文——它的旗舰 AI 内容「AI & I」播客已由
> source 1 覆盖。若用户想要 Every 简报全文：用 **Gmail 连接器**补这一个源
> （`search_threads from:hello@every.to newer_than:2d` → `get_thread` FULL_CONTENT）。
> 同理，若某个直取源临时失败，也可用 Gmail 按 `config/sources.json` 的 `gmail_newsletters` 回退。

## Step 2.5 · 取「源 3」：订阅的 YouTube 频道
```bash
python scripts/fetch_youtube.py --max 2
```
输出 `channels[]`，每个频道含 `name`、`resolved_title`、`videos[{title, url, published, description, transcript, transcript_status}]`。
频道清单见 `config/sources.json` 的 `youtube_channels[]`（写 handle 即可，脚本自动解析 channel_id 并缓存）。
**Shorts 默认丢弃**（多数没简介也没字幕，只会占满清单）；输出的 `skippedShorts` 是本次滤掉的条数。
要连 Shorts 一起收就加 `--include-shorts`。

**只有 `transcript_status == "ok"` 时 `transcript` 才是真字幕**，这时才能做真正的内容总结。
其余取值（`none` 没字幕 / `blocked` 被 YouTube 限流 / `error`）意味着你手上**只有标题和简介**：
这时只能写「<频道> 发了一期讲 X 的视频」这种能从标题/简介直接读出的事实，
**绝不能顺着标题推演视频里讲了什么**（见 `prompts/remix-digest.md` 铁律 F）。拿不准就不收录。

> 同样受 `lookbackHours` 新鲜度窗口约束；某频道今天没更新会进 `errors` 标「近 N h 内无更新」，跳过即可。
> 补抓加 `--lookback-hours 168`；只要标题+简介不要字幕加 `--no-transcript`（快很多）。

## Step 3 · 归类 + 改写 → 写 `data/digest_<DATE>.json`
严格按 **`prompts/remix-digest.md`** 执行：
- 通读三路素材，**去重、按专题动态归类**成 3~6 个专题（视频内容并进专题，不单列）；
- 每条 `item` 必须有真实 `url`（无链接不收）；只用素材里的事实，不臆造；
- 最重要的 2 个专题各写一段 `analysis`（🔍 深度解读）；
- 填 `tldr`、`keywords`(3)、`watchlist`；`podcast.script` 先留 `""`；
- 若源 3 有更新，填 `video_updates`（`{channel, title, url, published, has_transcript}` 列表，
  直接抄 `fetch_youtube.py` 的元数据，**别改写标题**）——它渲染成日报末尾的「📺 今日频道更新」清单。
- 用 Write 工具把 JSON 写到 `data/digest_<DATE>.json`（schema 见 `build_site.py` 顶部 DIGEST_SCHEMA）。

## Step 3.5 · 翻译成英文（网页双语版）
严格按 **`prompts/translate-digest.md`** 执行：把上一步 digest 里的**网页可见字段**翻成地道英文，
作为内联 `_en` 兄弟字段（`headline_en` / `subhead_en` / `tldr_en` / `sources_note_en` /
`themes[].{title_en,lead_en,analysis_en}` / `items[].{title_en,summary_en,tag_en}` /
`keywords[].{term_en,desc_en}` / `watchlist_en`）用 Edit/Write 补回**同一个** `data/digest_<DATE>.json`。
- 只翻译、不新增或删改事实；专有名词（Anthropic/Claude/OpenAI…）保持原样；保留 `hl`/`hl-d`/`term` 高亮标签。
- 数组（themes/items/keywords/watchlist）保持原顺序与数量，只在每个元素内加 `_en`（watchlist 在顶层加等长的 `watchlist_en`）。
- `source`/`url`/`emoji` 与 `podcast`/`wechat` **不翻译**（单人口播是中文音频，英文页不展示）。
- `build_site.py` 检测到 `headline_en` 即另出英文页 `digest_<DATE>.en.html`；没补 `_en` 就只出中文页（向后兼容）。

## Step 3.6 · 起草「我的判断」（my_take，人审核后才署名）
按 **`prompts/draft-my-take.md`** 起草 2~3 句第一人称判断（中英各一），写进同一个 digest JSON：
```json
"my_take": { "zh": "…", "en": "…", "approved": false }
```
- 只依据 digest 已有事实；是判断不是预测/建议。**`approved` 必须写 `false`**——这是草稿，用户亲自改完确认后才设 `true`
  （`scripts/digest_take.py` 门控：不是布尔 `true` 就不会出现在网页/邮件/微信/X 里）。
- 交互版里把草稿念给用户听，**用户说「用这版 / 改成…」后**才把 `approved` 改成 `true`，不要替用户批准。
- 之后 `build_x_thread.py` 会据此出 `data/x_thread_<DATE>.md`（默认中文 thread），供用户手动发 X。

## Step 4 · 口播稿 —— 当前暂停（默认跳过）
**默认不写口播稿、不合成音频**：与无人值守版一致（`generate_brief.py` 默认不生成，`DAILY_AI_NARRATION=1` 才开）。
`podcast.script` 保持 `""`，下游网页/邮件/微信对空稿都会优雅降级（无播放器、无音频按钮）。
**只有用户明确说「出口播 / 配音 / 出视频」时**才做：按 **`prompts/narrate-podcast.md`** 把 digest 改写成
4500~7000 字的单人深度讲述（不是对话；按空行分段，供分段合成与字幕），填进 `podcast.script`，
再执行 Step 5 里标注「仅在用户要求口播时」的命令。别自作主张补做。

## Step 5 · 渲染网页（+ 可选微信版；口播音频/视频仅在用户要求时）
```bash
# 仅在用户要求口播时（需先完成 Step 4 的口播稿）：
# python scripts/build_audio.py data/digest_<DATE>.json          # 分段单人 TTS → site/audio/，回填时长 + segments
python scripts/build_wechat.py data/digest_<DATE>.json          # 可选：微信图文 + 两张封面（先于建站，供 og:image）
python scripts/build_site.py  data/digest_<DATE>.json          # 渲染中/英单日页 + 重建中英归档索引（设了 SITE_BASE_URL 还出 RSS/sitemap/robots）
python scripts/build_x_thread.py data/digest_<DATE>.json        # 可选：X thread 草稿（默认中文；--lang both 另出英文）→ data/x_thread_<DATE>.md（手动发布）
# python scripts/build_podcast_video.py data/digest_<DATE>.json  # 仅在用户要求时：NeuronX 单人视频（需 ffmpeg）→ output/
```
- **双语网页**：`build_site.py` 若在 digest 里看到 `_en` 字段，会同时产出中文页 `digest_<DATE>.html`
  与英文页 `digest_<DATE>.en.html`（两页顶部可互相切换），并生成中/英两个归档索引 `index.html` /
  `index.en.html`。英文页不含口播播放器/文字稿（那是中文音频）。没做 Step 3.5 就只出中文页。
- 默认 TTS 是本机 `macos`（音色 `Tingting`，零成本）。想换：`TTS_PROVIDER=openai TTS_VOICE=onyx …`。
- 若 `build_audio` 报「静音」→ 按提示换 `TTS_VOICE=Tingting/Meijia/Sinji`。
- 若本机非 macOS 且无云密钥：跳过音频，仍 `build_site`（页面无播放器），并在汇报里说明。
- **微信版**（用户说「出个微信版 / 公众号版」时）：`build_wechat.py` 产出全内联样式图文 + NeuronX 黑白封面（宽/方两张）+ 导语 + `pack.json`。需 Playwright 截封面；没有就加 `--no-cover`。发布看 `publish_wechat.py`。
- **视频版**（用户说「出个视频」时）：`build_podcast_video.py` 读 `podcast.segments`（build_audio 已回填）出 1920×1080 单人讲述视频（NeuronX 黑底 + 标题 + 波形 + 烧录字幕），写到 `output/<DATE>.mp4`，作为成片供 YouTube/B站。需 **ffmpeg**（无 libass 时自动不烧字幕、仍出 `.srt`）。视频不进 `site/`（体积大）。

## Step 6 · 自检 + 汇报（+ 可选推送）
- 对照 **`prompts/quality-checklist.md`** 逐项核对。
- 给用户汇报：今日 `headline` + `tldr` + 各专题标题 + 本地页面路径（若用户要求并做了口播，再附音频时长）
  `site/digests/digest_<DATE>.html`（中文）与 `site/digests/digest_<DATE>.en.html`（英文，均可 `open` 打开）。
- **可选推送**（用户要的话）：复用 follow-builders 已配置的 Telegram bot（`~/.follow-builders/.env` 的
  `TELEGRAM_BOT_TOKEN` + `config.json` 的 `delivery.chatId`）发「速读 + 链接」。注意：永久链接与音频要在
  站点部署到 Vercel/Pages 后对外才可用（见 `部署指南.md`）。

---

## 配置变更（对话即可，无需用户改文件）
- 「换个口播音色 / 用 OpenAI 配音」→ 改 `config/sources.json` 的 `podcast.tts_*`，跑时带对应环境变量。
- 「专题分得细一点 / 多讲讲融资」→ 调 `prompts/remix-digest.md` 的归类与侧重。
- 「口播再口语一点 / 短一点」→ 调 `prompts/narrate-podcast.md`。
- 「加个发件人源」→ 往 `config/sources.json` 的 `gmail_newsletters.senders` 加一条。
- 「每天自动跑」→ 见 `部署指南.md` 的定时方案（本机 crontab 触发 Claude，或迁到能持续在线的 agent）。

## 绝对规则
- 只用三路素材里真实出现的内容；每条都带可点的原始链接；没有就不收。
- 没取到字幕的 YouTube 视频**只能**依据标题与简介写，绝不顺着标题推演视频内容（铁律 F）。
- 口播**单人讲述**，不是双人对话；自然收尾，**不要**念「不构成投资建议」之类的声明
  （这是资讯梳理、像新闻；与 `prompts/quality-checklist.md` 一致）。
- 不给投资/决策建议，只做客观陈述 + 通俗解读。
