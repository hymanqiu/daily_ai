import React from 'react';
import {AbsoluteFill, Easing, Img, interpolate, spring, staticFile, useCurrentFrame, useVideoConfig} from 'remotion';

// 竖屏精修版（scripts/build_short.py）第 1 段：钩子卡。原来是 ffmpeg 模糊底 + ASS 大字（缩放 + 淡入）。
// 这里换成：大数字从 0 数上去并弹出、下面一道强调色横线扫开、大字逐字升起，整段慢慢放大。
// 版式和 ASS 版一致（画面框中线 BOX_MID、数字 220 号、大字 88 号；没有数字时大字 110 号居中）。ASS 的字号是行高，
// 字面只有约 0.72 倍，所以这里的 CSS 字号都乘了 ASS_K，两版字一样大，
// 品牌小字 / 标题 / 字幕仍由 ASS 叠在上面，这里只出「模糊底 + 钩子卡文字」。

export type HookCardProps = {
  bg: string | null;     // public 目录里的底图文件名（build_short.card_bg）；null = 纯色底
  number: string;        // hook.number，如「10天」「1.2万」「$50亿」；空串 = 没有数字
  big: string;           // hook.big
  durSec: number;        // 这一段的时长（秒）
  font?: string;         // 同 SUB_FONT
};

export const HOOK_W = 1080, HOOK_H = 1920;
const FPS = 30;
export const BOX_Y = 520;                // 画面框顶（scripts/build_short.py 的 BOX_Y）
export const BOX_MID = BOX_Y + 810 / 2;
export const SIDE = 64;
export const ACCENT = '#FFD54A';
export const ASS_K = 0.72;
export const hookFrames = (durSec: number) => Math.max(1, Math.ceil(durSec * FPS - 1e-6));

// 「10天」→ {pre:'', value:10, decimals:0, post:'天'}；拆不出数字就整串原样显示，不数
const splitNumber = (s: string) => {
  const m = s.match(/^(\D*?)(\d+(?:\.\d+)?)(.*)$/);
  if (!m) return null;
  return {pre: m[1], value: parseFloat(m[2]), decimals: (m[2].split('.')[1] || '').length, post: m[3]};
};

export const Background: React.FC<{bg: string | null}> = ({bg}) => {
  const frame = useCurrentFrame();
  const {durationInFrames} = useVideoConfig();
  if (!bg) return <AbsoluteFill style={{backgroundColor: '#101418'}} />;
  return (
    <AbsoluteFill style={{backgroundColor: '#000', overflow: 'hidden'}}>
      <Img
        src={staticFile(bg)}
        style={{
          width: '100%', height: '100%', objectFit: 'cover',
          filter: 'blur(40px) saturate(0.4) brightness(0.36)',
          // 模糊边缘会透出黑边：放大 1.2 倍铺满；整段从 1.26 慢慢退到 1.2（底在动，字才不像贴图）
          scale: interpolate(frame, [0, durationInFrames], [1.26, 1.2]),
        }}
      />
    </AbsoluteFill>
  );
};

const CountUp: React.FC<{text: string; font: string}> = ({text, font}) => {
  const frame = useCurrentFrame();
  const {fps} = useVideoConfig();
  const n = splitNumber(text);
  const t = interpolate(frame, [2, 0.7 * fps], [0, 1], {
    extrapolateLeft: 'clamp', extrapolateRight: 'clamp', easing: Easing.out(Easing.cubic)});
  // 数完那一刻起显示原文本身（数字都核对过，不能被重新格式化：「007」不能变「7」）
  const shown = n && t < 1 ? `${n.pre}${(n.value * t).toFixed(n.decimals)}${n.post}` : text;
  const pop = spring({frame, fps, config: {damping: 11, stiffness: 160, mass: 0.7}});
  return (
    <div
      style={{
        fontFamily: font, fontWeight: 800, fontSize: Math.round(220 * ASS_K), lineHeight: 1, color: ACCENT,
        fontVariantNumeric: 'tabular-nums', letterSpacing: -3,
        textShadow: `0 0 ${interpolate(frame, [0.5 * fps, 0.9 * fps, 1.6 * fps], [0, 44, 18], {
          extrapolateLeft: 'clamp', extrapolateRight: 'clamp'})}px rgba(255, 213, 74, 0.55)`,
        scale: interpolate(pop, [0, 1], [0.55, 1]),
        opacity: interpolate(frame, [0, 6], [0, 1], {extrapolateRight: 'clamp'}),
      }}
    >
      {shown}
    </div>
  );
};

const Sweep: React.FC = () => {
  const frame = useCurrentFrame();
  const {fps} = useVideoConfig();
  return (
    <div
      style={{
        height: 8, borderRadius: 4, backgroundColor: ACCENT, marginTop: 20,
        width: interpolate(frame, [0.35 * fps, 0.8 * fps], [0, 300], {
          extrapolateLeft: 'clamp', extrapolateRight: 'clamp', easing: Easing.bezier(0.16, 1, 0.3, 1)}),
      }}
    />
  );
};

const Rise: React.FC<{text: string; size: number; delay: number; font: string}> = ({text, size, delay, font}) => {
  const frame = useCurrentFrame();
  const {fps} = useVideoConfig();
  // 中文逐字；连续的英文 / 数字算一个词一起升起，换行时也不会把「Anthropic」从中间断开
  const chars = text.match(/[A-Za-z0-9][A-Za-z0-9.,+%$&'-]*|\s+|./gsu) || [];
  const step = Math.min(2, Math.max(1, Math.round(18 / Math.max(chars.length, 1))));   // 字多就挤一点，全部在 ~0.6 秒内出完
  return (
    <div style={{fontFamily: font, fontWeight: 700, fontSize: size, lineHeight: 1.25, color: '#FFFFFF',
                 textAlign: 'center', maxWidth: HOOK_W - 2 * SIDE}}>
      {chars.map((c, i) => {
        const p = spring({frame: frame - delay - i * step, fps, config: {damping: 200}, durationInFrames: 12});
        return (
          <span key={i} style={{display: 'inline-block', whiteSpace: 'pre', opacity: p,
                                translate: `0px ${interpolate(p, [0, 1], [size * 0.45, 0])}px`}}>
            {c}
          </span>
        );
      })}
    </div>
  );
};

export const HookCard: React.FC<HookCardProps> = ({bg, number, big, font}) => {
  const frame = useCurrentFrame();
  const {fps, durationInFrames} = useVideoConfig();
  const f = font || 'PingFang SC, Noto Sans CJK SC, sans-serif';
  return (
    <AbsoluteFill>
      <Background bg={bg} />
      <AbsoluteFill
        style={{
          alignItems: 'center', justifyContent: 'center',
          // 卡片停着不动容易被划走：和 ASS 版一样整段慢慢放大 6%（从字出完开始）
          scale: interpolate(frame, [0.6 * fps, Math.max(durationInFrames, 0.6 * fps + 1)], [1, 1.06], {
            extrapolateLeft: 'clamp', extrapolateRight: 'clamp'}),
        }}
      >
        <div style={{position: 'absolute', top: BOX_MID, left: 0, right: 0, translate: '0 -50%',
                     display: 'flex', flexDirection: 'column', alignItems: 'center'}}>
          {number ? (
            <>
              <CountUp text={number} font={f} />
              <Sweep />
              <div style={{height: 36}} />
              <Rise text={big} size={Math.round(88 * ASS_K)} delay={Math.round(0.2 * fps)} font={f} />
            </>
          ) : (
            <Rise text={big} size={Math.round(110 * ASS_K)} delay={2} font={f} />
          )}
        </div>
      </AbsoluteFill>
    </AbsoluteFill>
  );
};
