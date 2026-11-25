// 文字类积木：title（开场）/ bigNumber（大数字）/ points（要点）/ quote（引语）/ footage（实拍 + 下三分之一标题）/ outro（收尾）
import React from 'react';
import {useCurrentFrame} from 'remotion';
import {C, F, H, SAFE, SHADOW, W, ease, fmt, lin, rgba} from '../theme';
import {rich} from '../primitives';
import {BlockProps} from '../types';

/** 一行文字自下而上揭开 */
const Reveal: React.FC<{at: number; children: React.ReactNode; style?: React.CSSProperties; dist?: number}> = ({at, children, style, dist = 1}) => {
  const frame = useCurrentFrame();
  const p = ease(frame, at, at + 20);
  return (
    <div style={{overflow: 'hidden', paddingBottom: '0.12em', ...style}}>
      <div style={{transform: `translateY(${(1 - p) * 100 * dist}%)`, opacity: Math.min(1, p * 1.6)}}>{children}</div>
    </div>
  );
};

// ── title：开场钩子 ──
export const TitleCard: React.FC<BlockProps<{eyebrow?: string; lines: string[]; sub?: string}>> = ({eyebrow, lines, sub, durFrames}) => {
  const frame = useCurrentFrame();
  const push = 1 + 0.025 * (frame / Math.max(1, durFrames));
  const rule = ease(frame, 0, 22);
  const size = lines.some((l) => l.replace(/\*/g, '').length > 9) ? 112 : 140;
  return (
    <div style={{position: 'absolute', left: SAFE.x, right: SAFE.x, top: 0, height: SAFE.captionY, display: 'flex', flexDirection: 'column',
      justifyContent: 'center', transform: `scale(${push})`, transformOrigin: '0% 50%'}}>
      <div style={{display: 'flex', alignItems: 'center', gap: 20, marginBottom: 34}}>
        <div style={{height: 4, width: 150 * rule, background: C.gold}} />
        {eyebrow ? <div style={{fontFamily: F.sans, fontWeight: 700, fontSize: 28, letterSpacing: 8, color: C.gold, opacity: ease(frame, 6, 24)}}>{eyebrow}</div> : null}
      </div>
      {lines.map((l, i) => (
        <Reveal key={i} at={1 + i * 4}>
          <div style={{fontFamily: F.serif, fontWeight: 900, fontSize: size, lineHeight: 1.16, color: C.text, letterSpacing: 2}}>{rich(l)}</div>
        </Reveal>
      ))}
      {sub ? (
        <div style={{fontFamily: F.sans, fontWeight: 500, fontSize: 34, color: C.mute, marginTop: 36, letterSpacing: 2,
          opacity: ease(frame, 22 + lines.length * 7, 44 + lines.length * 7)}}>{sub}</div>
      ) : null}
    </div>
  );
};

// ── bigNumber：一个数字讲一件事 ──
export const BigNumber: React.FC<BlockProps<{
  label: string; value: number; from?: number; decimals?: number; prefix?: string; suffix?: string; note?: string; tone?: 'gold' | 'red';
  facts?: {label: string; value: string}[];
}>> = ({label, value, from = 0, decimals = 0, prefix = '', suffix = '', note, tone = 'gold', facts, durFrames}) => {
  const frame = useCurrentFrame();
  const countEnd = Math.min(70, Math.round(durFrames * 0.5));
  const v = from + (value - from) * ease(frame, 8, countEnd);
  const col = tone === 'red' ? [C.red, C.red, C.redDeep] : [C.goldHi, C.gold, C.goldDeep];
  const ticks = 48;
  // 只有一个数、没有小对照时放大一号把版面撑起来（数字太长就不放大，免得出界）
  const solo = !facts?.length && (prefix + fmt(value, decimals) + suffix).length <= 9;
  const numSize = solo ? 430 : 330;
  return (
    <div style={{position: 'absolute', left: SAFE.x, right: SAFE.x, top: 150, height: SAFE.contentBottom - 150, display: 'flex', flexDirection: 'column', justifyContent: 'center'}}>
      <Reveal at={0}><div style={{fontFamily: F.sans, fontWeight: 700, fontSize: solo ? 54 : 44, color: C.text, letterSpacing: 2}}>{rich(label)}</div></Reveal>
      <div style={{display: 'flex', alignItems: 'baseline', marginTop: 6, opacity: ease(frame, 0, 14)}}>
        {prefix ? <span style={{fontFamily: F.num, fontWeight: 500, fontSize: 150, color: col[1], marginRight: 12}}>{prefix}</span> : null}
        <span style={{fontFamily: F.num, fontWeight: 600, fontSize: numSize, lineHeight: 1.08, letterSpacing: -4, fontVariantNumeric: 'tabular-nums',
          backgroundImage: `linear-gradient(180deg, ${col[0]} 8%, ${col[1]} 48%, ${col[2]} 96%)`, WebkitBackgroundClip: 'text', backgroundClip: 'text', color: 'transparent'}}>
          {fmt(v, decimals)}
        </span>
        {suffix ? <span style={{fontFamily: F.serif, fontWeight: 900, fontSize: solo ? 140 : 110, color: col[1], marginLeft: 18}}>{suffix}</span> : null}
      </div>
      {/* 刻度尺：随数字走完 */}
      <div style={{display: 'flex', gap: 10, alignItems: 'flex-end', height: 26, marginTop: 4}}>
        {Array.from({length: ticks}).map((_, i) => {
          const on = lin(frame, 8 + (i / ticks) * (countEnd - 8), 12 + (i / ticks) * (countEnd - 8));
          return <div key={i} style={{width: 3, height: i % 6 === 0 ? 26 : 13, background: i % 6 === 0 ? col[1] : C.greyHi, opacity: on}} />;
        })}
      </div>
      {note ? <div style={{fontFamily: F.sans, fontWeight: 500, fontSize: 32, color: C.mute, marginTop: 26, opacity: ease(frame, countEnd - 14, countEnd + 8)}}>{rich(note)}</div> : null}
      {facts?.length ? (
        <div style={{display: 'flex', gap: 64, marginTop: 34}}>
          {facts.map((f, i) => (
            <div key={i} style={{opacity: ease(frame, countEnd + i * 5, countEnd + 18 + i * 5), borderLeft: `3px solid ${C.gold}`, paddingLeft: 18}}>
              <div style={{fontFamily: F.num, fontWeight: 500, fontSize: 50, color: C.text}}>{f.value}</div>
              <div style={{fontFamily: F.sans, fontWeight: 500, fontSize: 24, color: C.mute, marginTop: 2}}>{f.label}</div>
            </div>
          ))}
        </div>
      ) : null}
    </div>
  );
};

// ── quote：有名有姓有日期的原话 ──
export const QuoteCard: React.FC<BlockProps<{text: string; original?: string; who: string; role?: string; date?: string}>> = ({text, original, who, role, date}) => {
  const frame = useCurrentFrame();
  const lines = text.split('\n');
  return (
    <div style={{position: 'absolute', left: SAFE.x + 40, right: SAFE.x + 120, top: 150, height: SAFE.contentBottom - 150, display: 'flex', flexDirection: 'column', justifyContent: 'center'}}>
      <div style={{fontFamily: F.serif, fontWeight: 900, fontSize: 260, lineHeight: 0.6, color: C.gold, height: 110, opacity: ease(frame, 0, 16),
        transform: `translateY(${(1 - ease(frame, 0, 18)) * -30}px)`}}>“</div>
      {lines.map((l, i) => (
        <Reveal key={i} at={i * 9} dist={0.6}>
          <div style={{fontFamily: F.serif, fontWeight: 700, fontSize: lines.join('').length > 44 ? 58 : 70, lineHeight: 1.4, color: C.text}}>{rich(l)}</div>
        </Reveal>
      ))}
      {original ? <div style={{fontFamily: F.sans, fontWeight: 400, fontSize: 26, color: C.mute, marginTop: 22, fontStyle: 'italic',
        opacity: ease(frame, 20 + lines.length * 9, 40 + lines.length * 9)}}>{original}</div> : null}
      <div style={{display: 'flex', alignItems: 'center', gap: 20, marginTop: 44, opacity: ease(frame, 18 + lines.length * 9, 38 + lines.length * 9)}}>
        <div style={{width: 70 * ease(frame, 18 + lines.length * 9, 40 + lines.length * 9), height: 3, background: C.gold}} />
        <div style={{fontFamily: F.sans, fontWeight: 700, fontSize: 34, color: C.gold}}>{who}</div>
        <div style={{fontFamily: F.sans, fontWeight: 500, fontSize: 28, color: C.mute}}>{[role, date].filter(Boolean).join(' · ')}</div>
      </div>
    </div>
  );
};

// ── footage：整屏实拍 + 下三分之一标题（画面本身是主角，只压一条字）──
export const FootageCard: React.FC<BlockProps<{tag?: string; headline: string; sub?: string; quiet?: boolean}>> = ({tag, headline, sub, quiet}) => {
  const frame = useCurrentFrame();
  if (quiet) return null;      // 画面自己就在说话（原文划亮）：不压标题，来源由右下角的署名交代
  const bar = ease(frame, 6, 26);
  return (
    <div style={{position: 'absolute', left: SAFE.x, right: SAFE.x, bottom: H - SAFE.contentBottom}}>
      {tag ? (
        <div style={{display: 'inline-block', background: C.red, color: C.white, fontFamily: F.sans, fontWeight: 700, fontSize: 24, letterSpacing: 4,
          padding: '6px 16px', marginBottom: 16, opacity: ease(frame, 4, 16), transform: `translateX(${(1 - ease(frame, 4, 18)) * -24}px)`}}>{tag}</div>
      ) : null}
      <div style={{display: 'flex', gap: 24, alignItems: 'stretch'}}>
        <div style={{width: 6, background: C.gold, transform: `scaleY(${bar})`, transformOrigin: '50% 100%'}} />
        <div>
          <Reveal at={8}><div style={{fontFamily: F.serif, fontWeight: 900, fontSize: 68, lineHeight: 1.22, color: C.text, textShadow: `0 4px 24px ${rgba(SHADOW, 0.7)}`}}>{rich(headline)}</div></Reveal>
          {sub ? <div style={{fontFamily: F.sans, fontWeight: 500, fontSize: 30, color: C.text, opacity: 0.82 * ease(frame, 20, 38), marginTop: 6,
            textShadow: `0 2px 12px ${rgba(SHADOW, 0.8)}`}}>{sub}</div> : null}
        </div>
      </div>
    </div>
  );
};

// ── points：并列的两三条要点，逐条出（片子中间用；片尾的结论用 outro）──
export const PointsCard: React.FC<BlockProps<{title: string; points: string[]}>> = ({title, points, durFrames}) => {
  const frame = useCurrentFrame();
  const n = Math.max(1, points.length);
  const step = Math.max(10, Math.min(26, Math.round((durFrames * 0.5) / n)));     // 条数多、场景短就出得快一点，后半段留给读
  const size = points.some((p) => p.replace(/\*/g, '').length > 16) ? 56 : 64;
  return (
    <div style={{position: 'absolute', left: SAFE.x, right: SAFE.x, top: 150, height: SAFE.contentBottom - 150, display: 'flex', flexDirection: 'column', justifyContent: 'center'}}>
      <div style={{display: 'flex', alignItems: 'center', gap: 22, marginBottom: 40}}>
        <div style={{width: 6, height: 76 * ease(frame, 0, 18), background: C.gold}} />
        <Reveal at={0}><div style={{fontFamily: F.serif, fontWeight: 900, fontSize: 76, color: C.text, letterSpacing: 2}}>{rich(title)}</div></Reveal>
      </div>
      {points.map((p, i) => {
        const at = i * step;                 // 第一条和标题一起出：切进来的第一帧不能只有一个标题
        const o = ease(frame, at, at + 18);
        return (
          <div key={i} style={{display: 'flex', alignItems: 'center', gap: 40, padding: '26px 0', borderTop: `2px solid ${C.line}`,
            opacity: o, transform: `translateX(${(1 - o) * -36}px)`}}>
            <div style={{fontFamily: F.num, fontWeight: 600, fontSize: 84, lineHeight: 1, color: C.gold, width: 110, fontVariantNumeric: 'tabular-nums'}}>{String(i + 1).padStart(2, '0')}</div>
            <div style={{fontFamily: F.sans, fontWeight: 700, fontSize: size, lineHeight: 1.3, color: C.text, whiteSpace: 'nowrap'}}>{rich(p)}</div>
          </div>
        );
      })}
    </div>
  );
};

// ── outro：一句结论 + 要点 ──
export const Outro: React.FC<BlockProps<{title: string; points?: string[]; cta?: string}>> = ({title, points, cta}) => {
  const frame = useCurrentFrame();
  return (
    <div style={{position: 'absolute', left: 0, width: W, top: 0, height: SAFE.captionY, display: 'flex', flexDirection: 'column', alignItems: 'center', justifyContent: 'center'}}>
      <div style={{height: 4, width: 120 * ease(frame, 0, 20), background: C.gold, marginBottom: 36}} />
      <Reveal at={0}><div style={{fontFamily: F.serif, fontWeight: 900, fontSize: 92, color: C.text, letterSpacing: 3, textAlign: 'center'}}>{rich(title)}</div></Reveal>
      {points?.length ? (
        <div style={{display: 'flex', gap: 56, marginTop: 54}}>
          {points.map((p, i) => (
            <div key={i} style={{opacity: ease(frame, 24 + i * 8, 44 + i * 8), transform: `translateY(${(1 - ease(frame, 24 + i * 8, 44 + i * 8)) * 24}px)`,
              borderTop: `2px solid ${C.gold}`, paddingTop: 18, width: 500}}>
              <div style={{fontFamily: F.num, fontWeight: 500, fontSize: 30, color: C.gold, marginBottom: 6}}>{String(i + 1).padStart(2, '0')}</div>
              <div style={{fontFamily: F.sans, fontWeight: 500, fontSize: 32, lineHeight: 1.45, color: C.text, whiteSpace: 'nowrap'}}>{rich(p)}</div>
            </div>
          ))}
        </div>
      ) : null}
      {cta ? <div style={{fontFamily: F.sans, fontWeight: 500, fontSize: 28, color: C.mute, marginTop: 60, letterSpacing: 3, opacity: ease(frame, 50, 70)}}>{cta}</div> : null}
    </div>
  );
};
