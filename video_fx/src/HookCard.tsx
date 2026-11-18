import React from 'react';
import {AbsoluteFill, Easing, Img, interpolate, spring, staticFile, useCurrentFrame, useVideoConfig} from 'remotion';

// 竖屏精修版（scripts/build_short.py）第 1 段：钩子卡。原来是 ffmpeg 模糊底 + ASS 大字（缩放 + 淡入）。
// 这是整条片子的第 1 帧（平台可能拿它当封面，前 2 秒也是流失最重的地方），所以**第 1 帧就是完整的钩子卡**：
// 真实数字和整句大字都已经在画面上。动效是「落定」而不是「入场」（2026-11-18 起）：数字略大、回弹到位，光晕亮起，
// 下面一道强调色横线扫开，大字最后几个字刚落稳，整段慢慢放大。
// 不再从 0 数上去：那样第 1 帧会停在数到一半的数上，核对过的数字不能在一张可能当封面的静止画面里是错的
// （片子中间的数字卡 ShortCard 仍然数上去——那里不会被单独截成封面）。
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

// 数字的弹出提前这么多帧起跑：第 1 帧时弹簧正在回弹的最高点附近（约 106%），之后几帧落回 100%
const PRE = 8;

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

const NumberPop: React.FC<{text: string; font: string}> = ({text, font}) => {
  const frame = useCurrentFrame() + PRE;
  const {fps} = useVideoConfig();
  // 从第 1 帧起显示的就是原文本身（数字都核对过，不改写、不从 0 数）
  const pop = spring({frame, fps, config: {damping: 11, stiffness: 160, mass: 0.7}});
  return (
    <div
      style={{
        fontFamily: font, fontWeight: 800, fontSize: Math.round(220 * ASS_K), lineHeight: 1, color: ACCENT,
        fontVariantNumeric: 'tabular-nums', letterSpacing: -3,
        textShadow: `0 0 ${interpolate(frame, [0.5 * fps, 0.9 * fps, 1.6 * fps], [0, 44, 18], {
          extrapolateLeft: 'clamp', extrapolateRight: 'clamp'})}px rgba(255, 213, 74, 0.55)`,
        scale: interpolate(pop, [0, 1], [0.55, 1]),
      }}
    >
      {text}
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
        width: interpolate(frame, [0.1 * fps, 0.6 * fps], [0, 300], {
          extrapolateLeft: 'clamp', extrapolateRight: 'clamp', easing: Easing.bezier(0.16, 1, 0.3, 1)}),
      }}
    />
  );
};

const Rise: React.FC<{text: string; size: number; delay: number; font: string}> = ({text, size, delay, font}) => {
  const {fps} = useVideoConfig();
  // 中文逐字；连续的英文 / 数字算一个词一起升起，换行时也不会把「Anthropic」从中间断开
  const chars = text.match(/[A-Za-z0-9][A-Za-z0-9.,+%$&'-]*|\s+|./gsu) || [];
  const step = Math.min(2, Math.max(1, Math.round(18 / Math.max(chars.length, 1))));   // 字多就挤一点，全部在 ~0.6 秒内出完
  // 整句提前起跑：第 1 帧时最后一个字也已经升到九成以上（整句都读得出），只剩最后几个字还在落稳
  const frame = useCurrentFrame() + delay + (chars.length - 1) * step + 9;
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
              <NumberPop text={number} font={f} />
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
