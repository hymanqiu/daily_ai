# AI内参日报 · daily_ai

把 **follow-builders feed**（顶尖 AI builder 的 X 动态 / AI 播客整集 / 工程博客）与 **订阅简报**
（AINews、Latent Space、Peter Yang、AI Valley —— 直接从 RSS/网页抓，**不靠 Gmail，可退订**）这两路信息，
每天合并、**按专题归类、通俗改写**成一份杂志风日报，并配一段 **单人讲述** 的口播音频，收进可永久回看的归档网站。

> 仿照 `startup_idea/daily-stock`（每日美股简报）的产品形态与「锁死设计、只换数据」哲学，
> 把题材从「美股」换成「AI 圈每日要闻」，把双人对话播客换成 **单人讲述**。

## 这是什么

```
两路素材                              编排者(Claude)                 产物
─────────                            ─────────────                 ─────
follow-builders feed  ┐                                       ┌→ 杂志风日报网页 中/英双语(site/)
 (X / 播客 / 博客)     ├─→ 归类 + 通俗改写 → digest JSON ──────┤   digest_<日期>.html / .en.html
订阅简报(RSS/网页直取)  ┘     (prompts/remix-digest.md)         └→ 单人口播 mp3(site/audio/)
 (AINews/Latent/PeterYang/Valley)  + 英文翻译(prompts/translate-digest.md)
                                   + 单人口播稿(prompts/narrate-podcast.md)
```

> **中英双语网页**：每期日报网页同时出中文版 `digest_<日期>.html` 和英文版 `digest_<日期>.en.html`
> （两页顶部可一键互切），并各有一份归档索引 `index.html` / `index.en.html`。英文版由「翻译步骤」
> 为网页可见字段补内联 `_en` 字段而来；口播/微信仍是中文（口播是中文单人音频，英文页不展示播放器）。

**关于信息源（可退订邮件）**：源 2 默认由 `scripts/fetch_newsletters.py` 直接从公开 RSS/网页抓取
（AINews、Latent Space、Peter Yang 走 RSS；AI Valley 走网页），所以你可以**退订这些邮件、邮箱只留我这一份**。
唯一例外是 **Every**（every.to 付费墙、无公开 feed）——它的旗舰 AI 内容「AI & I」播客已由 source 1 覆盖；
若想要 Every 简报全文，保留它的邮件、由 Gmail 连接器补这一个源即可。

**两种运行方式**：
- **交互版（默认，零密钥）**：像 follow-builders skill 那样由 Claude 驱动，你说一句「来一期 AI 日报」或
  `/daily-ai` 即可，音频本机用 macOS `say` 零成本合成。适合随时手动出一期、质量最高。
- **Option B · 无人值守（像 daily-stock）**：GitHub Actions 每天定时自动跑（不依赖精确触发时刻，触发即跑）——
  `generate_brief.py` 用 OpenAI 按同一套 `prompts/` 规则归类改写、部署 Vercel、Resend 发邮件。关机也跑。
  口播音频/视频暂停中（评估质量后再开），当前只出文字版日报。
  需要 OpenAI / Resend / Vercel 密钥（复用你 daily-stock 的即可）。详见 `部署指南.md` 的 **2C**。

## 文件说明

| 路径 | 作用 |
|------|------|
| `.claude/skills/daily-ai/SKILL.md` | **从这里开始** —— `/daily-ai` 编排手册（Claude 按它跑六步） |
| `prompts/remix-digest.md` | 核心提示：两路素材 → 按专题归类、通俗改写成 digest JSON（含数据诚实铁律） |
| `prompts/narrate-podcast.md` | **单人讲述**口播稿提示（非双人对话，通俗易懂） |
| `prompts/translate-digest.md` | **英文翻译提示**：把 digest 网页可见字段译成地道英文，补内联 `_en` 字段（网页中英双语用） |
| `prompts/quality-checklist.md` | 发布前质检清单（防幻觉 / 防风格漂移） |
| `scripts/fetch_followbuilders.sh` | 取「源 1」：封装 follow-builders 的 `prepare-digest.js`，零密钥 |
| `scripts/fetch_newsletters.py` | 取「源 2」：直接从 RSS/网页抓订阅简报（AINews/Latent/Peter Yang/AI Valley），无需 Gmail、可退订 |
| `scripts/build_site.py` | 结构化 digest JSON → 杂志风单日页（中文 `.html` + 英文 `.en.html`）+ 中英历史归档索引（视觉规范唯一真源） |
| `scripts/build_audio.py` | 取 digest 的口播稿 → **单一音色** mp3（**分段合成**，回填时长 + `segments` 供视频字幕）|
| `scripts/build_podcast_video.py` | digest（音频 + `segments`）→ **单人讲述视频**（NeuronX 黑底 + 标题 + 波形 + 烧录字幕，1920×1080）→ `output/<date>.mp4`，供 YouTube/B站 |
| `scripts/publish_youtube.py` | **自动上传 YouTube**（Data API v3，OAuth refresh token）：标题/简介/标签取自 digest；`--auth` 一次性拿 token。没配凭证则跳过 |
| `scripts/tts.py` | 可插拔单人 TTS（`macos` 本机零成本 / `openai` / `doubao` 占位）；`synthesize_segments` 分段合成带时序 |
| `scripts/build_wechat.py` | digest JSON → **微信公众号图文**（全内联样式，可直接粘进秀米/135/公众号编辑器）+ **两张封面图**（宽 2.35:1 / 方 1:1，Playwright 截图）+ 导语 + `pack.json` |
| `scripts/publish_wechat.py` | 读 `pack.json`：认证号调 API 建草稿 / 个人号打印手动排版指引（封面、阅读原文、摘要都给好）|
| `scripts/generate_brief.py` | **Option B 无人值守**：取两路素材（**两路都按 `lookbackHours` 过滤旧内容**）→ OpenAI 按 prompts 归类改写 + 写口播稿 + 翻译网页英文版（`DAILY_AI_TRANSLATE=0` 可关；失败降级仅中文）。`--dry-run` 可不花钱自测 |
| `scripts/admin.py` | **订阅频道后台（本地版）**：`python scripts/admin.py` 起个只监听 `127.0.0.1` 的网页，图形化增删/启停订阅频道、改专题与 `lookbackHours`，保存时先备份再写回 `config/sources.json`（可选一键 git 提交 / push 到当前分支；**默认拒绝直接 push 到 `main`/`master`**，可用 `--protected-branches` 调整）。「只有 admin 能用」靠仅本机可访问天然满足，无需登录 |
| `scripts/send_email.py` | **Option B**：Resend 发「速读 + 专题 + 全文链接 + 音频」邮件 |
| `scripts/notify_failure.py` | **Option B**：流水线任一步失败时发告警邮件，避免静默断更（`if: failure()` 触发，尽力而为）|
| `assets/neuronx_banner.png` / `neuronx_icon.png` | **NeuronX 品牌资源**（黑白极简横幅 + icon）。icon 缩成 `neuronx_icon_180/512.png` 当站点 favicon |
| `assets/neuron_accent.png` | 从横幅裁出的神经元配图，黑白封面右侧点缀（黑底无缝融合）|
| `templates/cover_branded.html` | **NeuronX 黑白封面模板**：标题为主角 + 日期 + NeuronX 报头 + 神经元配图 + THINK·BUILD·EVOLVE（`build_wechat.py` 截成 wide/square）|
| `templates/card_wechat.html` | 备用封面卡片（无 `assets/neuron_accent.png` 时回退用）|
| `.github/workflows/daily-ai.yml` | **Option B**：每天定时自动出刊（日报+微信素材+部署+邮件 + 失败告警；口播音频/视频暂停，评估质量中，步骤已注释、随时可恢复）|
| `vercel.json` | 静态站托管配置（根设为 `site/`，含 noindex 头）|
| `templates/template_digest.html` | 标杆样例 —— 双击即可看「一份合格日报长什么样」（由渲染器产出，勿手改 CSS） |
| `config/sources.json` | 两路源定义 + 专题候选 + 口播配置 |
| `site/` | 归档网站（`index.html` 历史索引 + `digests/` 永久页 + `audio/` 口播） |
| `data/` | 每日产物：`digest_<date>.json`、`fb_<date>.json`（原始 feed） |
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
- **加一个订阅源 / 管订阅频道** → 图形化：`python scripts/admin.py` 起本地后台（仅本机可访问），表单增删/启停订阅频道、改专题与新鲜度窗口；或直接手改 `config/sources.json`（RSS/网页源在顶层 `web_newsletters[]`，Gmail 源在 `sources.gmail_newsletters.senders`）
- **管要深度抓取的 YouTube 频道** → 后台「YouTube 频道（深度抓取）」分区，或改 `config/sources.json` 顶层 `youtube_channels[]`（`name/handle/url/channel_id/enabled/note`）。**这是「决定抓哪些」的唯一真源**；整集转写/深度提取由另一条 pipeline 读本数组、只处理 `enabled:true` 的频道完成（本仓库不含该抓取逻辑）
- **内容新鲜度窗口**（多旧的条目算「今天」）→ 改 `config/sources.json` 的 `lookbackHours`（默认 30h）；隔几天没跑想补抓，临时 `fetch_newsletters.py --lookback-hours 168`
- **换封面风格 / 品牌** → 换 `assets/neuronx_banner.png`+`neuronx_icon.png`（并重裁 `neuron_accent.png`）；调封面排版/字号改 `templates/cover_branded.html`
- **每天自动 / 推送 / 上线** → 见 `部署指南.md`

## 设计原则（与 daily-stock 一致）

1. **锁死设计，只换数据**：视觉写死在 `build_site.py`，每天产出一致，杜绝风格漂移。
2. **数据诚实 > 数据完整**：每条必带原始链接，没链接宁可不收；承认「素材没提」就是专业。
3. **解读 > 罗列**：区隔点在每个专题的 🔍 深度解读，把因果讲清，而非堆数字。

---
*仅供学习参考 · 公开信息梳理 · 不构成任何投资或决策建议 · 每条均附原始链接*
