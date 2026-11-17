---
name: finance-video
description: 财经解说视频全流程 —— 用代码直接出画面（Remotion 积木库），不经过剪辑软件：定题 → 取真实数据（带来源和日期）→ 找真实画面 → 写分镜表 → 配音 / 时间轴 → 规范校验 → 渲染 → 逐秒质检 → 按反馈改。用户说「做一期财经视频 / 做个解说视频 / 用积木出片 / 改一下第 N 个画面 / 拆解一下这个博主的视频 / 加一块新积木」时触发。
---

# 财经视频 · 编排手册

你是这条流水线的编导兼剪辑。**人只做三件事：定题、改稿、看成片**；其余（取数、找画面、写分镜、出片、质检、按意见改）都是你的。
画面不是在剪辑软件里拖出来的，是你写的数据驱动 Remotion 逐帧算出来的——所以数字精确、边缘清晰、改一处重渲即可。

三份手册，动手前按需读：

- `reference/aesthetic.md` —— **审美手册（硬性标准）**。写分镜、加积木、改动效之前必读。
- `reference/blocks.md` —— **积木目录**：每块积木讲什么、要什么数据、什么时候用。
- `reference/benchmark.md` —— **对标拆解法**：调风格之前先拆头部博主的片子，逐项比对再改。

## 文件在哪

```
video_fx/src/fin/                       积木库（Remotion）：theme.ts 审美的代码化 · blocks/ 积木 · FinVideo.tsx 主合成
scripts/fin_data.py                     取真实数据 → 数据信封（来源 + 日期；取不到写「未取得」）
scripts/fin_footage.py                  真实画面素材库：检索 / 下载 / 拆镜头 / 登记出处
scripts/fin_video.py                    时间轴（配音 + 字幕）· 规范校验 · 渲染
scripts/fin_qc.py                       成片质检：逐秒截图 + 黑屏 / 闪帧 / 静止
data/finvideo/<slug>/storyboard.json    分镜表（一期视频的全部内容；入库）
data/finvideo/<slug>/data/*.json        这期用到的数据（入库，带出处）
output/finvideo/<slug>/                 工程目录（不入库）：配音、素材镜头、成片 mp4、qc/
```

样片：`data/finvideo/ai-money-loop/`（12 个场景、约 68 秒，用到了 11 块积木）。新做一期时照它的结构写。

## 流程

### 1 · 定题（人）
和用户确认：一句话选题、核心判断、时长（默认 60–90 秒）、有没有必须出现的数据或画面。选题和判断是人的，不替他定。

### 2 · 取数
```bash
python scripts/fin_data.py prices NVDA --start 2022-11-01 --interval 1wk --out data/finvideo/<slug>/data/nvda_price.json
python scripts/fin_data.py race NVDA MSFT AAPL --start 2023-01-01 --out data/finvideo/<slug>/data/race.json
python scripts/fin_data.py fred DGS10 --start 2020-01-01 --out data/finvideo/<slug>/data/us10y.json
python scripts/fin_data.py sec 0001045810 Revenues --out data/finvideo/<slug>/data/nvda_revenue.json
```
- 接口取不到的事实（交易金额、公告、原话）用搜索查，**打开原始页面核对后**手写成数据信封（照 `data/finvideo/ai-money-loop/data/deals.json`），
  `verification` 如实写：`api`（接口直取）/ `primary-page`（打开过原始页面）/ `search-excerpt`（只看到搜索摘要）。
- **查不到就写「未取得」**（`source.status`），绝不估一个数填上。积木会在画面上如实标出来。
- 同一个数两处来源不一致：写进信封的 `caveats`，画面上用区间或不用这个数。

### 3 · 找真实画面
```bash
python scripts/fin_footage.py search "semiconductor factory" --slug <slug>          # Wikimedia Commons，授权清楚
python scripts/fin_footage.py add <文件 / 直链 / 网页地址> --slug <slug> --id tsmc_fab --source-url <出处> --license "CC BY-SA 4.0" --credit "作者 / 来源"
python scripts/fin_footage.py split tsmc_fab --slug <slug>                          # 拆成 2.5–8 秒的独立镜头
python scripts/fin_footage.py list --slug <slug> --storyboard data/finvideo/<slug>/storyboard.json
```
- 目标：**一半以上的时长有真实画面**（整屏实拍的 `footage` 积木，或图表背后垫着实拍）。
- **同一个镜头全片只用一次**（校验会拦）。
- 版权：优先授权清楚的来源；其它来源能不能用由用户决定，出处如实登记。下不到就告诉用户缺什么，**不用 AI 生成的假画面顶替**。

### 4 · 写分镜表
一个场景 = 一句旁白 + 一块积木 + 它的数据。照 `reference/blocks.md` 选积木，写法见样片。要点：
- 旁白一句只讲一件事，**念出来 4–6 秒**（约 19–28 个字）。超了就拆成两个场景，不要硬塞。
- 图表数据用引用，不手抄：`"points": {"$data": "nvda_price", "pick": "points"}`，来源会自动带上。
- 字幕里要强调的词用 `**词**`（金色）。一句里最多两处。
- 分镜表里**不写颜色、不写特效**；要区分主次用 `tone: gold / red / grey`。
- 相邻两个场景别用同一块积木（同一张关系网分两步讲除外）。

### 5 · 时间轴 → 校验 → 渲染
```bash
python scripts/fin_video.py timeline data/finvideo/<slug>/storyboard.json     # 配音（TTS_PROVIDER）+ 场景时长 + 字幕；没配引擎则只出字幕
python scripts/fin_video.py lint     data/finvideo/<slug>/storyboard.json     # 审美手册的硬性标准，有错误不许渲染
python scripts/fin_video.py render   data/finvideo/<slug>/storyboard.json --scale 0.5          # 先出半尺寸小样（快）
python scripts/fin_video.py render   data/finvideo/<slug>/storyboard.json --only s03,s04 --scale 0.5   # 只重渲改过的场景
```
首次用要 `npm ci --prefix video_fx`。校验报错就改分镜表，**不要改校验规则来放行**。

### 6 · 质检（必做，交片前）
```bash
python scripts/fin_qc.py data/finvideo/<slug>/storyboard.json
```
1. 机器项（黑屏 / 闪帧 / 静止 / 时长）必须清零或逐条解释。
2. **逐张打开** `output/finvideo/<slug>/qc/sheet_NN.jpg`（逐秒截图）和 `scene_<id>.jpg`（每个场景的收尾画面）看：
   文字有没有互相压住、出界、压到字幕；数字和数据文件对不对得上；有没有哪一秒画面是空的。
3. 发现问题 → 改分镜表或积木 → 重渲那几个场景 → 再看。**看过截图才能说「质检通过」**。

### 7 · 出正片 + 交付
```bash
python scripts/fin_video.py render data/finvideo/<slug>/storyboard.json --scale 1          # 1920×1080；--scale 1.3334 ≈ 2560×1440
python scripts/fin_qc.py data/finvideo/<slug>/storyboard.json
```
交付时告诉用户：成片路径、时长、实拍占比、所有「未取得」和只到搜索摘要级别的来源（要他知道哪些数发布前还得核）。

### 8 · 按意见改
用户说「第 4 个画面的线太细」「把关系图里甲骨文去掉」「结尾太平」——直接改分镜表或积木，重渲受影响的场景，再跑质检。
一期片子改二十版是常态。改的是**这一期**就动分镜表；改的是**以后每一期**（风格、节奏、规范）就动积木库和审美手册，并在手册末尾的修订记录里记一行。

## 加一块新积木

每期新题材都可能需要新画法（K 线、热力图、组织架构、对比分屏、产业链……）。目标是积木库越做越厚、各期画面不重样。

1. 先看 `reference/blocks.md` 有没有能改造的；没有就在 `video_fx/src/fin/blocks/` 写新组件。
2. 只从 `theme.ts` 取颜色 / 字体 / 缓动 / 版心；数字用 `F.num` + `tabular-nums`；入场用 `ease()`，镜头运动用 `easeIO()`。
3. 在 `FinVideo.tsx` 的 `BLOCKS` 和 `scripts/fin_video.py` 的 `BLOCKS`（必填字段、要不要来源、文字预算）各登记一行，`types.ts` 的 `BlockName` 加名字。
4. 写一个只含这块积木的小分镜试渲，逐帧看入场、收尾、最长文字、最多条目时的样子。
5. 在 `reference/blocks.md` 补一节。`npx tsc --noEmit`（在 `video_fx/` 里）和 `python tests/run_all.py` 要过。
