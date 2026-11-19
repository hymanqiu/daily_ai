# 积木目录

讲什么就拿哪块积木——不是所有内容都套同一个模板。现有 13 块，每期按题材新增（见 SKILL.md「加一块新积木」）。
代码在 `video_fx/src/fin/blocks/`，登记在 `FinVideo.tsx` 的 `BLOCKS` 和 `scripts/fin_video.py` 的 `BLOCKS`。

每个场景的公共字段：

```json
{"id": "s04", "block": "lineChart", "kicker": "03 · 股价",
 "narration": "旁白，**词** 在字幕里标金",
 "source": {"name": "…", "asOf": "2026-11-16", "url": "…", "status": "ok", "verification": "api"},
 "footage": {"shotId": "tsmc_fab_003"},
 "props": { … 这块积木自己的数据 … }}
```
`dur` 和 `cues` 由 `fin_video.py timeline` 写入，不用手填。`props` 里引用数据文件：`{"$data": "nvda_price", "pick": "points", "from": "2024-01-01"}`
（`from` 可选，只取这个日期之后的数据；场景没写 `source` 时自动用数据文件的来源）。

## 讲什么 → 用哪块

| 要讲的 | 积木 | 自带画面变化 |
|---|---|---|
| 开场的问题 / 钩子 | `title` | |
| 一个数字说明一件事 | `bigNumber` | |
| 一个指标随时间的走势 | `lineChart` | `focus` 推近到某一段 ✓ |
| 多个对象的排名随时间变化 | `barRace` | ✓ |
| 几个对象之间比大小（可双系列） | `barCompare` | |
| 人物 / 公司之间的关系、谁投了谁 | `relationGraph` | |
| 钱从哪来、到哪去 | `moneyFlow` | |
| 事情发生在哪 / 从 A 地到 B 地 | `globeZoom` | ✓ |
| 事件的先后顺序 | `timeline` | |
| 有名有姓的原话 | `quote` | |
| 新闻 / 发布会 / 工厂的真实画面 | `footage` | |
| 并列的两三条要点 | `points` | |
| 结论 + 观察点 | `outro` | |

## 各积木的 props

**title** — `lines`（1–2 行，每行 ≤ 12 字，`**词**` 标金）、`eyebrow`、`sub`。不需要来源。

**bigNumber** — `label`、`value`（数字）、`prefix` / `suffix`、`decimals`、`from`（起始值，默认 0）、`note`、`tone`（gold | red）、
`facts`（最多 3 个 `{label, value}` 小对照）。数字滚到位，刻度尺同步走完。

**lineChart** — `title`、`points`（`[{t, v}]`，t 为 `YYYY-MM-DD`）、`prefix` / `suffix` / `decimals`、`tone`、
`markers`（`[{t, label, tone}]`，笔尖经过时出现）、`band`（`{from, to, label}` 红色区间）、`focus`（`{from, to}`，描完后横轴推近到这一段）。
笔尖旁的读数是当时的真实数据值。点数 ≤ 60 用平滑曲线，更密的用折线（不美化数据）。

**barRace** — `title`、`frames`（`[{t, values: {id: 数值}}]`，`fin_data.py race` 直接产出）、`labels`（id → 中文名）、
`highlight`（主角 id，金色）、`tones`（`{id: red}`）、`topN`（默认 7）、`prefix` / `suffix` / `decimals`。

**barCompare** — `title`、`items`（`[{label, value, value2?, sub?, tone?}]`）、`series`（双系列图例 `[旧, 新]`）、`prefix` / `suffix` / `decimals`。
`value: null` 会画红色虚线框并写「未取得」。单系列时默认灰色，主角给 `tone: "gold"`。

**relationGraph** — `title`、`nodes`（`[{id, label, sub?, role?: "core", x?, y?}]`，x / y 为内容区内 0–1 的位置，不给则自动排成一圈）、
`edges`（`[{from, to, amount?, label?, tone?, curve?, dashed?, pre?}]`）。
`dashed` = 未落地 / 媒体报道；`tone: red` = 回流；`pre` = 上个场景讲过的线（压暗、无标签），用来把一张网分两个场景讲。
标签自动避让。节点 ≤ 7、新出现的线 ≤ 6，再多就拆场景。

**moneyFlow** — `title`、`nodes`（`[{id, label, col, tone?}]`，`col` 是第几列）、`links`（`[{from, to, value}]`）、`prefix` / `suffix` / `decimals`。
每个节点的进出要平（进 = 出），否则说明数据没对上。成本 / 亏损给 `tone: red`。

**globeZoom** — `title`、`to`（`{name, lon, lat, label?}`）、`from`（可选，镜头从这里飞过去并画出航线）、`zoom`（默认 5.5）。
默认**只画陆地轮廓、不画国界**：底图是 Natural Earth，国界画法和中国标准地图不一致，在国内平台发布有「问题地图」风险。
确认只在境外平台发布时才用 `borders: true`（画国界）和 `country`（Natural Earth 英文名，金色高亮；只在 `borders` 打开时生效）。
不需要来源（地理位置），但 `label` 里的事实要经得起查。

**timeline** — `title`、`items`（`[{date, label, sub?, tone?}]`，3–5 个，上下交替）。

**quote** — `text`（中文，`\n` 分行）、`original`（原文）、`who`、`role`、`date`。必须带来源；原话核对过原始出处才用。

**footage** — `headline`、`sub`、`tag`（红色小标签，如「现场」）；`quiet: true` 不压标题（画面本身是带划亮的原文时用）。必须指定 `footage.shotId`。整屏实拍，只压一条下三分之一标题。

**outro** — `title`、`points`（≤ 3 条）、`cta`。

**points** — `title`（≤ 16 字）、`points`（2–3 条，每条 ≤ 22 字）。大字号纵向列表，逐条出；片子中间讲并列的做法 / 条件 / 要点用它，片尾的结论用 `outro`。不需要来源。

## 垫实拍

除了 `footage`，任何积木都可以在场景上写 `"footage": {"shotId": "…"}`：实拍压暗、降饱和后垫在图表背后，右下角自动署名。
图表类积木优先垫和内容相关的画面（讲芯片垫晶圆厂，讲央行垫发布会）。

## 垫 AI 生成的示意画面

找不到实拍时：`"footage": {"gen": {"subject": "数据中心的服务器机柜，俯拍"}}`（`kind` 默认 `image`；`video` 是实验，要 `FIN_GEN_VIDEO=1`）。
`subject` 只写**看得见的主体**（≤ 120 字），风格、禁项由 `scripts/gen_visual.py` 统一加：近黑底、金色点缀、无字、无标志、无可辨认的人。
渲染时生成（同一段描述只生成一次，缓存在 `output/finvideo/<slug>/footage/gen/`），右下角自动署「AI 生成示意」。
需要 `OPENAI_API_KEY`；没有密钥或生成失败，这个场景照旧用代码画的暗纹底，不影响出片。
规则（lint 拦）：必须署名、同一段描述只用一次、引语下面不垫、不算实拍；占全片超过四成给警告。先单独看效果：
`python scripts/gen_visual.py "芯片晶圆特写" --out /tmp/x`。

## 待补的积木（按题材陆续加）

K 线 + 成交量、热力图 / 板块地图、双轴对比、瀑布图（利润拆解）、饼 / 环形占比、组织架构 / 股权穿透、产业链上下游、
新闻标题划亮（仓库已有 `ScreenshotEvidence`，可包一层接进来）、分屏对比、地图着色（按国家 / 省份）、表格榜单。
