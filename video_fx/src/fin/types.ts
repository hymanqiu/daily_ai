// 分镜表（storyboard.json）的结构。scripts/fin_video.py 负责生成时间轴并做规范校验，这里只管渲染。

/** 数据来源：每张图表必须带；查不到的数据写 status: '未取得'（积木会把它原样标出来）。 */
export type Source = {name: string; asOf?: string; url?: string; status?: 'ok' | '未取得'};

/** 实拍画面：src 相对工程目录（--public-dir）；同一个镜头全片只用一次（lint 校验）。 */
export type Footage = {src: string; startSec?: number; credit?: string; dim?: number; shotId?: string};

/** 字幕：t / d 为相对本场景起点的秒数；**词** 高亮为金色。 */
export type Cue = {t: number; d: number; text: string};

export type BlockName =
  | 'title' | 'bigNumber' | 'lineChart' | 'barRace' | 'barCompare' | 'relationGraph'
  | 'moneyFlow' | 'globeZoom' | 'timeline' | 'quote' | 'footage' | 'outro' | 'points';

export type Scene = {
  id: string;
  block: BlockName;
  dur: number;                 // 秒（配音后由 fin_video.py 写入）
  kicker?: string;             // 左上眉标，如「02 · 股价」
  source?: Source | null;
  footage?: Footage | null;
  narration?: string;
  cues?: Cue[];
  props: Record<string, any>;
};

export type Storyboard = {
  meta: {title: string; slug: string; date: string; brand?: string};
  width?: number;
  height?: number;
  audio?: {narration?: string; bgm?: string; bgmVolume?: number};
  scenes: Scene[];
};

/** 每块积木拿到的参数：自己的 props + 场景帧数 + 是否垫了实拍 */
export type BlockProps<P = Record<string, any>> = P & {durFrames: number; hasFootage: boolean};
