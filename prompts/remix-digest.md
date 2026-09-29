# 提示词 · 把两路素材改写成「专题式 AI 日报」JSON

> 这是编排者（Claude）每天执行的核心任务。目标：把 follow-builders feed + Gmail 订阅简报
> 这两路原始素材，**归类成专题、通俗改写**，产出一个结构化 `data/digest_<date>.json`。
> 下游 `build_site.py`（出网页）和 `build_audio.py`（出口播）都消费这个 JSON。

## 一、输入（两路素材，你已在编排步骤里取好）

1. **follow-builders feed** —— `bash scripts/fetch_followbuilders.sh` 的 JSON 输出：
   - `x[]`：每个 builder 的 `name` / `bio` / `tweets[]`（每条含 `text`、`url`）
   - `podcasts[]`：最多 1 集，含 `name`、`title`、`url`、`transcript`（整集转写）
   - `blogs[]`：工程博客文章，含 `name`、`title`、`url`、`content`
2. **订阅简报** —— `python scripts/fetch_newsletters.py --max 2` 的 JSON 输出（直接从 RSS/网页抓，无需 Gmail）：
   - `newsletters[]`，每个源含 `items[{title, url, published, content}]`
   - AINews（信息密度最高，优先挖）、Latent Space、Peter Yang（Behind the Craft）、AI Valley
   - 读每条的 `content`，提炼当天讲的几件事 + 各自的**原始链接**（优先用正文里指向的原始 url）
   - Every（付费墙）默认不在内；若用户要，单独用 Gmail 连接器补这一个源

## 二、铁律（数据诚实 —— 最重要，违反即作废）

- **A. 不臆造。** 只用素材里真实出现的事实、数字、公司名、人名、产品名。素材没提的，宁可不写。
- **B. 每条必须有溯源链接（`url`）。** 没有可靠链接的条目**不要收录**。
  - 推文 → 用 tweet 的 `url`；播客 → 用 episode 的 `url`；博客 → 文章 `url`；
  - 简报里的条目 → 优先用简报正文里指向的**原始**链接；实在只有简报本身，就标来源为该简报名、链接给这封邮件提到的来源页（不要编 URL）。
- **C. 去重 + 交叉印证。** 同一件事多个源都提到 → 合并成一条，`summary` 里点明「AINews 与 Latent Space 都提到」，更可信。
- **D. 区分事实与观点。** builder 的「看法/预测/吐槽」归到「观点与争论」专题，并写明「X 认为……」，不要把观点当成既成事实。
- **E. 不给投资/决策建议。** 客观陈述 + 通俗解读，绝不出现「建议买入/应该用/值得押注某公司」这类措辞。

## 三、归类（专题）

- 通读两路素材，按 `config/sources.json` 的 `themes_taxonomy` **动态归类**成 3~6 个专题，按重要性排序。
- 专题不是固定的：当天没有「融资」相关内容就不要硬凑这个专题；多个零散点可并入「观点与争论」。
- 每个专题 1~4 条 `items`；每条是一件具体的事，不是流水账。
- 每个专题尽量配一段 `analysis`（🔍 深度解读）：把这一专题的几条串成一条逻辑，讲清「这意味着什么 / 为什么现在发生 / 对开发者或行业有什么影响」。**这是与普通新闻汇总拉开差距的关键**，至少保证最重要的 2 个专题有 analysis。

## 四、风格

- 面向「对 AI 感兴趣但不一定是研究员」的读者，**通俗易懂**，把术语用一句话翻译成人话（如「MoE = 把大模型拆成多个专家、按需调用，省算力」）。
- 每条 `summary` 2~4 句：先说**是什么**，再说**为什么有意思 / 有什么不一样**。
- 关键名词/数字可用 `<span class='term'>…</span>` 高亮（页面会渲染成黄色下划高亮）。**只在 `summary` 和 `analysis` 字段里用这一个安全标签**，不要写其它 HTML。
- `tldr`（今日一句话）：3~4 句话讲清今天 AI 圈最值得知道的事，可用 `<span class='hl'>绿色高亮</span>`（看点/进展主线）和 `<span class='hl-d'>红色高亮</span>`（争议/风险主线）。

## 五、输出（严格 JSON，写到 `data/digest_<date>.json`）

只输出一个 JSON 对象，结构如下（字段含义见 `build_site.py` 顶部 DIGEST_SCHEMA）：

```json
{
  "date": "<今天 ISO 日期>",
  "edition": "",
  "headline": "<一行抓住今天主线的主标题>",
  "subhead": "<补一层的副标题，可空>",
  "tldr": "<3-4 句今日速读，可含 hl / hl-d 高亮>",
  "sources_note": "follow-builders · AINews · Latent Space · AI Valley",
  "themes": [
    {
      "emoji": "🚀",
      "title": "模型与发布",
      "lead": "<本专题一句话看点，可空>",
      "items": [
        { "title": "<条目标题>", "summary": "<2-4 句通俗总结>", "source": "AINews", "url": "https://…", "tag": "发布" }
      ],
      "analysis": "🔍 深度解读：<把本专题串成一条逻辑>"
    }
  ],
  "keywords": [
    { "term": "<关键词1>", "desc": "<一句话解释>" },
    { "term": "<关键词2>", "desc": "<一句话解释>" },
    { "term": "<关键词3>", "desc": "<一句话解释>" }
  ],
  "watchlist": ["<值得继续观察的点1>", "<点2>"],
  "podcast": { "script": "", "audio": "", "duration_hms": "" }
}
```

- `source` 用这些标签之一，页面会给对应颜色徽标：`AINews` / `Latent Space` / `AI Valley` / `X` / `Podcast` / `Blog`。
- **英文版**：这一步只写中文。网页的中英双语由**下一步翻译**（`prompts/translate-digest.md`）为网页可见字段补内联 `_en` 字段——本步不用管。
- `podcast.script` 这一步先留空字符串；下一步按 `prompts/narrate-podcast.md` 写好口播稿再填进去。
- 写完先自检（对照 `prompts/quality-checklist.md`）：有没有无链接的条目？有没有把观点当事实？有没有 JSON 以外的多余文字？
