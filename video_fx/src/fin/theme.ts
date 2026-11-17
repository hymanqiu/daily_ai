// 财经视频 · 审美规范的代码化（唯一来源）。
// 手册见 .claude/skills/finance-video/reference/aesthetic.md；scripts/fin_video.py lint 会校验分镜表不越界。
// 任何积木都只能从这里取颜色 / 字体 / 缓动 / 版心，禁止在积木里写死别的色值。
import {Easing, interpolate} from 'remotion';

export const W = 1920;
export const H = 1080;
export const FPS = 30;

// ── 配色：黑 / 金 / 红，三色之外只有中性灰 ──
export const C = {
  bg: '#0A0A0B',          // 底：近黑
  panel: '#131315',       // 面板
  panelHi: '#1B1B1E',
  line: '#2B2B2F',        // 网格 / 分隔
  lineSoft: '#1E1E21',
  gold: '#E3B857',        // 主角 / 上涨 / 重点
  goldHi: '#F6DE9C',
  goldDeep: '#A87B24',
  red: '#D8303F',         // 警示 / 下跌 / 冲突 / 回流
  redDeep: '#8E1622',
  text: '#F3EFE6',        // 暖白
  mute: '#9B968B',        // 次要文字
  dim: '#5F5B53',         // 更弱的标注
  grey: '#3A3A3F',        // 非主角的数据条
  greyHi: '#55555B',
  greyLo: '#2A2A2E',      // 灰色渐变的暗端
  white: '#FFFFFF',       // 只用于高光细线 / 流动光点
  onGold: '#3A2C08',      // 金色底上的小字
  land: '#26262B',        // 地球：陆地
  sphere: '#1C1C20',      // 地球：球面亮部
  sphereLo: '#0B0B0D',    // 地球：球面暗部
} as const;

/** 带透明度的主题色：rgba(C.bg, 0.8)。积木里不许直接写色值，要透明度就用它。 */
export const rgba = (hex: string, a: number) => {
  const n = parseInt(hex.slice(1), 16);
  return `rgba(${(n >> 16) & 255},${(n >> 8) & 255},${n & 255},${a})`;
};
export const SHADOW = '#000000';

export const GOLD_GRAD = ['#F6DE9C', '#E3B857', '#A87B24'] as const;

// ── 字体：标题宋体（厚重）、正文黑体、数字 Oswald（等高数字）──
export const F = {
  serif: '"Noto Serif SC", "Songti SC", serif',
  sans: '"Noto Sans SC", "PingFang SC", sans-serif',
  num: '"Oswald", "Noto Sans SC", sans-serif',
} as const;

// ── 版心（1920×1080 设计稿）──
export const SAFE = {
  x: 104,                 // 左右边距
  headerY: 62,            // 眉标基线区
  titleY: 104,            // 积木标题顶
  contentY: 232,          // 内容区顶（有标题时）
  contentBottom: 880,     // 内容区底
  sourceY: 902,           // 来源行
  captionY: 944,          // 字幕区顶
  captionH: 96,
} as const;
export const CONTENT = {x: SAFE.x, y: SAFE.contentY, w: W - SAFE.x * 2, h: SAFE.contentBottom - SAFE.contentY};

// ── 动效：只用缓出，不回弹过头；禁止震屏 / 闪白（见手册「特效禁忌」）──
export const EASE_OUT = Easing.bezier(0.16, 1, 0.3, 1);       // 入场
export const EASE_IO = Easing.bezier(0.65, 0, 0.35, 1);       // 镜头运动
export const clamp = {extrapolateLeft: 'clamp', extrapolateRight: 'clamp'} as const;

/** f 在 [from, to] 帧内从 a 缓出到 b */
export const ease = (f: number, from: number, to: number, a = 0, b = 1) =>
  interpolate(f, [from, Math.max(from + 1, to)], [a, b], {...clamp, easing: EASE_OUT});
export const easeIO = (f: number, from: number, to: number, a = 0, b = 1) =>
  interpolate(f, [from, Math.max(from + 1, to)], [a, b], {...clamp, easing: EASE_IO});
export const lin = (f: number, from: number, to: number, a = 0, b = 1) =>
  interpolate(f, [from, Math.max(from + 1, to)], [a, b], clamp);
export const lerp = (a: number, b: number, t: number) => a + (b - a) * t;
export const STAGGER = 4;       // 逐项入场的帧间隔
export const MIN_FONT = 24;     // 最小字号（1080 画布）：再小在手机上读不出来；tests/test_fin_video.py 会扫积木里的字号

// ── 数字格式 ──
export const fmt = (v: number, decimals = 0) =>
  v.toLocaleString('en-US', {minimumFractionDigits: decimals, maximumFractionDigits: decimals});
