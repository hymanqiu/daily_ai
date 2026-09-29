# 提示词 · 把中文 digest 翻译成英文（网页双语版）

> 这一步在中文 `data/digest_<date>.json` 已产出后执行，目标：为**网页可见字段**补一份
> 地道英文，作为内联 `_en` 兄弟字段回填进同一个 JSON。下游 `build_site.py` 用这些字段
> 渲染英文页 `digest_<date>.en.html`（中文页 `digest_<date>.html` 不变）。
>
> 两条生成路径都用本文件：
> - **交互版（Claude 直接做）**：读完中文 digest 后，按「二、要翻译的字段」用 Edit/Write
>   把 `_en` 字段就地补进 `data/digest_<date>.json`。
> - **无人值守（`generate_brief.py`）**：按「四、机器返回契约」让模型只返回一个镜像 JSON，
>   脚本再把它合并成内联 `_en` 字段。

## 一、翻译铁律（与中文版同源的诚实要求）

- **A. 只翻译，不新增、不删改事实。** 英文版承载与中文版**完全相同**的事实、数字、公司名、
  人名、产品名；不得补充中文版没有的信息，也不得省略。
- **B. 地道英文，不逐字硬译。** 面向英语读者写自然、通顺、专业但通俗的英文（news-brief 语气），
  不是机器直译；中文的口语连接词/语气词按英文习惯重组，别保留中式语序。
- **C. 专有名词保持原样。** 公司/产品/人名/模型名（Anthropic、Claude、Sonnet 5.5、OpenAI、
  DevDay 等）用其官方英文写法，不要音译或再创作；技术术语用英文通用叫法（token、agent、
  context window…）。
- **D. 保留行内高亮标签。** 中文里出现的 `<span class='hl'>…</span>`（绿色，看点/进展）、
  `<span class='hl-d'>…</span>`（红色，争议/风险）、`<span class='term'>…</span>`（关键词高亮）
  在英文里**照样保留**，只把标签内的文字翻成英文；除这三个标签外不要写任何其它 HTML。
- **E. 不加投资/决策建议。** 与中文版一致，只做客观陈述 + 通俗解读。

## 二、要翻译的字段（**只翻网页可见内容**）

| 中文字段 | 英文字段（内联 `_en`） | 说明 |
|---------|----------------------|------|
| `headline` | `headline_en` | 必填（`build_site.py` 以它为「有英文版」的判定锚点） |
| `subhead` | `subhead_en` | 中文有才翻 |
| `tldr` | `tldr_en` | 保留 hl / hl-d 高亮 |
| `sources_note` | `sources_note_en` | 来源串，把中文注解（如「AINews 专栏」）译成英文，源名保持原样 |
| `themes[].title` | `themes[].title_en` | |
| `themes[].lead` | `themes[].lead_en` | 中文有才翻 |
| `themes[].analysis` | `themes[].analysis_en` | 保留开头的 🔍 emoji，「深度解读」译成 `Analysis:` 之类 |
| `themes[].items[].title` | `…items[].title_en` | |
| `themes[].items[].summary` | `…items[].summary_en` | 保留 term 高亮 |
| `themes[].items[].tag` | `…items[].tag_en` | 中文有才翻（如「发布」→`Launch`） |
| `keywords[].term` | `keywords[].term_en` | 术语一般保持英文原词（如 token 不用译） |
| `keywords[].desc` | `keywords[].desc_en` | |
| `watchlist[]` | `watchlist_en[]` | 与 `watchlist` **等长、一一对应** |

**不翻译 / 不改动**（中英共用）：`date`、`edition`、`emoji`、`items[].source`、`items[].url`、
以及整个 `podcast`（单人口播是中文音频，英文页不展示）与 `wechat`。

## 三、交互版做法（Claude 直接补内联字段）

读完中文 digest 后，把上表每个中文字段旁边补一个 `_en` 字段，值为对应英文翻译，直接写回
`data/digest_<date>.json`。数组（themes / items / keywords / watchlist）保持**原有顺序和数量**，
只在每个元素内加 `_en` 键（watchlist 则在顶层加等长的 `watchlist_en` 数组）。

## 四、机器返回契约（`generate_brief.py` 用）

当被要求「只返回一个 JSON 对象」时，**严格**返回下面这个镜像结构（不含任何 JSON 以外的文字或
markdown 围栏），数组顺序与数量必须与输入 digest **完全一致**，脚本按下标对齐合并：

```json
{
  "headline_en": "…",
  "subhead_en": "…",
  "tldr_en": "…",
  "sources_note_en": "…",
  "themes_en": [
    {
      "title_en": "…",
      "lead_en": "…",
      "analysis_en": "…",
      "items_en": [
        { "title_en": "…", "summary_en": "…", "tag_en": "…" }
      ]
    }
  ],
  "keywords_en": [ { "term_en": "…", "desc_en": "…" } ],
  "watchlist_en": [ "…" ]
}
```

- `themes_en` 的第 i 个对应输入 `themes[i]`；其 `items_en` 的第 j 个对应 `themes[i].items[j]`。
- 某中文字段为空/不存在时，对应 `_en` 给空字符串 `""`（数组元素仍要占位，保证下标对齐）。
- `keywords_en`、`watchlist_en` 与输入等长、同序。
