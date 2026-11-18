import React from 'react';
import {AbsoluteFill, Easing, interpolate, spring, useCurrentFrame, useVideoConfig} from 'remotion';
import {ACCENT, ASS_K, BOX_MID, BOX_Y, Background, HOOK_H, HOOK_W, SIDE} from './HookCard';

// 竖屏精修版（scripts/build_short.py）的数字卡 / 引语卡。原来是 ffmpeg 模糊底 + ASS 字（数字弹一下、其余淡入）。
// 这里换成：数字从 0 数上去并弹出、下面一道强调色横线扫开、说明逐行升起；引语左边一道强调色竖线往下长、引语逐行升起。
// 版式和 ASS 版对齐（位置取自 build_ass：数字中心 BOX_MID-70、说明中心 BOX_MID+130；引号左上 (SIDE-10, BOX_Y+10)、
// 引语左中 (SIDE+20, BOX_MID+30)）。ASS 的字号是行高，字面约 0.72 倍，所以 CSS 字号都乘 ASS_K、行高用 ASS 字号。
// 折行由 Python 先算好传进来（labelLines / quoteLines，和 ASS 版同一个 VV.wrap），两版断行一致。
// 品牌小字 / 标题 / 字幕仍由 ASS 叠在上面，这里只出「模糊底 + 卡片文字」。
// 这一段是硬切进来的：内容提前 PRE 帧起跑，切进来的第一帧就有字（不是切到空底再淡入）。

export type ShortCardProps = {
  kind: 'number' | 'quote';
  bg: string | null;        // public 目录里的底图文件名；null = 纯色底
  number?: string;          // 数字卡：如「5000」「1.2万」「$50亿」
  labelLines?: string[];    // 数字卡：说明（已折好行，最多 2 行）
  quoteLines?: string[];    // 引语卡：引语（已折好行，最多 5 行）
  durSec: number;
  font?: string;            // 同 SUB_FONT
};

const FPS = 30;
const PRE = 4;
export const shortCardFrames = (durSec: number) => Math.max(1, Math.ceil(durSec * FPS - 1e-6));
const clamp = {extrapolateLeft: 'clamp', extrapolateRight: 'clamp'} as const;

// 「1,200家」→ {pre:'', value:1200, comma:true, decimals:0, post:'家'}；拆不出数字就整串原样显示，不数
const splitNumber = (s: string) => {
  const m = s.match(/^(\D*?)(\d[\d,]*(?:\.\d+)?)(.*)$/);
  if (!m) return null;
  return {pre: m[1], value: parseFloat(m[2].replace(/,/g, '')), comma: m[2].includes(','),
          decimals: (m[2].split('.')[1] || '').length, post: m[3]};
};
const fmt = (n: NonNullable<ReturnType<typeof splitNumber>>, v: number) => {
  let s = v.toFixed(n.decimals);
  if (n.comma) {
    const [a, b] = s.split('.');
    s = a.replace(/\B(?=(\d{3})+(?!\d))/g, ',') + (b ? '.' + b : '');
  }
  return n.pre + s + n.post;
};
// 字面宽度（em）：中日韩 1，其余约 0.62。数字太长时按这个把字号缩到放得下（ASS 版不折行，会冲出画面）
const emWidth = (s: string) => Array.from(s).reduce((w, ch) => w + (/[⺀-￿]/.test(ch) ? 1 : 0.62), 0);

const Rise: React.FC<{at: number; dy: number; children: React.ReactNode; style?: React.CSSProperties}> = ({at, dy, children, style}) => {
  const frame = useCurrentFrame() + PRE;
  const {fps} = useVideoConfig();
  const p = spring({frame: frame - at, fps, config: {damping: 200}, durationInFrames: 12});
  return <div style={{...style, opacity: p, translate: `0px ${interpolate(p, [0, 1], [dy, 0])}px`}}>{children}</div>;
};

const NumberCard: React.FC<{number: string; labelLines: string[]; font: string}> = ({number, labelLines, font}) => {
  const frame = useCurrentFrame() + PRE;
  const {fps} = useVideoConfig();
  const n = splitNumber(number);
  const t = interpolate(frame, [2, 0.7 * fps], [0, 1], {...clamp, easing: Easing.out(Easing.cubic)});
  // 数完那一刻起显示原文本身（数字都核对过，不能被重新格式化）
  const shown = n && t < 1 ? fmt(n, n.value * t) : number;
  const pop = spring({frame, fps, config: {damping: 11, stiffness: 160, mass: 0.7}});
  const size = Math.min(Math.round(220 * ASS_K), Math.floor((HOOK_W - 2 * SIDE) / Math.max(emWidth(number), 1)));
  const sweep = interpolate(frame, [0.3 * fps, 0.75 * fps], [0, 260], {...clamp, easing: Easing.bezier(0.16, 1, 0.3, 1)});
  return (
    <>
      <div style={{position: 'absolute', left: 0, right: 0, top: BOX_MID - 70, translate: '0 -50%', textAlign: 'center',
                   fontFamily: font, fontWeight: 800, fontSize: size, lineHeight: 1, color: ACCENT, whiteSpace: 'nowrap',
                   fontVariantNumeric: 'tabular-nums', letterSpacing: -3,
                   textShadow: `0 0 ${interpolate(frame, [0.5 * fps, 0.9 * fps, 1.6 * fps], [0, 40, 16], clamp)}px rgba(255, 213, 74, 0.5)`,
                   scale: interpolate(pop, [0, 1], [0.55, 1]), opacity: interpolate(frame, [0, 6], [0, 1], clamp)}}>
        {shown}
      </div>
      <div style={{position: 'absolute', left: (HOOK_W - sweep) / 2, top: BOX_MID + 36, width: sweep, height: 6, borderRadius: 3, backgroundColor: ACCENT}} />
      <div style={{position: 'absolute', left: SIDE, right: SIDE, top: BOX_MID + 130, translate: '0 -50%', textAlign: 'center',
                   fontFamily: font, fontWeight: 700, fontSize: Math.round(60 * ASS_K), lineHeight: '60px', color: '#DDDDDD'}}>
        {labelLines.map((l, i) => <Rise key={i} at={Math.round(0.25 * fps) + i * 4} dy={22}>{l}</Rise>)}
      </div>
    </>
  );
};

const QuoteCard: React.FC<{quoteLines: string[]; font: string}> = ({quoteLines, font}) => {
  const frame = useCurrentFrame() + PRE;
  const {fps} = useVideoConfig();
  const LINE = 76;
  const blockH = quoteLines.length * LINE;
  const mark = spring({frame, fps, config: {damping: 14, stiffness: 170, mass: 0.7}});
  const bar = interpolate(frame, [2, 0.2 * fps + quoteLines.length * 5 + 8], [0, 1], {...clamp, easing: Easing.bezier(0.16, 1, 0.3, 1)});
  return (
    <>
      <div style={{position: 'absolute', left: SIDE - 10, top: BOX_Y + 10, fontFamily: font, fontWeight: 700, fontSize: Math.round(200 * ASS_K),
                   lineHeight: '200px', color: ACCENT, transformOrigin: '0% 30%', scale: interpolate(mark, [0, 1], [0.5, 1]),
                   opacity: interpolate(frame, [0, 5], [0, 1], clamp)}}>“</div>
      <div style={{position: 'absolute', left: SIDE - 4, top: BOX_MID + 30 - blockH / 2 + 8, width: 6, height: (blockH - 16) * bar,
                   borderRadius: 3, backgroundColor: ACCENT}} />
      <div style={{position: 'absolute', left: SIDE + 20, width: HOOK_W - 2 * SIDE - 40, top: BOX_MID + 30, translate: '0 -50%',
                   fontFamily: font, fontWeight: 700, fontSize: Math.round(76 * ASS_K), lineHeight: `${LINE}px`, color: '#FFFFFF'}}>
        {quoteLines.map((l, i) => <Rise key={i} at={Math.round(0.1 * fps) + i * 5} dy={26} style={{whiteSpace: 'nowrap'}}>{l}</Rise>)}
      </div>
    </>
  );
};

export const ShortCard: React.FC<ShortCardProps> = ({kind, bg, number, labelLines, quoteLines, font}) => {
  const frame = useCurrentFrame();
  const {fps, durationInFrames} = useVideoConfig();
  const f = font || 'PingFang SC, Noto Sans CJK SC, sans-serif';
  return (
    <AbsoluteFill>
      <Background bg={bg} />
      <AbsoluteFill
        style={{
          // 卡片停着不动容易被划走：和 ASS 版一样整段慢慢放大（从字出完开始）。
          // 数字卡是居中的，绕画面框中心放大；引语卡是左对齐的，绕左边距放大（往右长）——绕中心放大会把它推向左边缘
          transformOrigin: `${kind === 'number' ? HOOK_W / 2 : SIDE}px ${BOX_MID}px`,
          scale: interpolate(frame, [0.6 * fps, Math.max(durationInFrames, 0.6 * fps + 1)], [1, 1.05], clamp),
        }}
      >
        {kind === 'number'
          ? <NumberCard number={number || ''} labelLines={labelLines || []} font={f} />
          : <QuoteCard quoteLines={quoteLines || []} font={f} />}
      </AbsoluteFill>
    </AbsoluteFill>
  );
};

export const SHORT_W = HOOK_W, SHORT_H = HOOK_H;
