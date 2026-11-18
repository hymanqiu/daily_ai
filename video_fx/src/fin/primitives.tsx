// 所有积木共用的基础件：背景（实拍 / 生成）、眉标 + 标题、来源行、字幕、进度线。
import React from 'react';
import {AbsoluteFill, Img, OffthreadVideo, staticFile, useCurrentFrame, useVideoConfig} from 'remotion';
import {C, F, H, SAFE, W, ease, lin} from './theme';
import {Cue, Footage, Source} from './types';

const isImage = (src: string) => /\.(png|jpe?g|webp)$/i.test(src);

/** 背景：有实拍就垫实拍（压暗 + 去饱和 + 暖色调，图表在上面仍然清晰），没有就用生成的暗纹底。全程缓慢推近，画面不静止。 */
export const Backdrop: React.FC<{footage?: Footage | null; full?: boolean; durFrames: number}> = ({footage, full, durFrames}) => {
  const frame = useCurrentFrame();
  const drift = 1.07 - 0.05 * Math.min(1, frame / Math.max(1, durFrames));
  if (footage?.src) {
    const dim = footage.dim ?? (full ? 0.78 : 0.34);
    const media: React.CSSProperties = {
      width: '100%', height: '100%', objectFit: 'cover', transform: `scale(${drift})`,
      filter: `saturate(${full ? 0.82 : 0.5}) brightness(${dim}) contrast(1.06)`,
    };
    return (
      <AbsoluteFill style={{background: C.bg, overflow: 'hidden'}}>
        {isImage(footage.src)
          ? <Img src={staticFile(footage.src)} style={media} />
          : <OffthreadVideo src={staticFile(footage.src)} muted startFrom={Math.round((footage.startSec || 0) * 30)} style={media} />}
        {/* 统一调色：暖色罩 + 四周压暗，实拍与图表落在同一个色调里 */}
        <AbsoluteFill style={{background: 'rgba(227,184,87,0.10)', mixBlendMode: 'color'}} />
        <AbsoluteFill style={{background: full
          ? 'linear-gradient(180deg, rgba(10,10,11,0.42) 0%, rgba(10,10,11,0) 26%, rgba(10,10,11,0) 52%, rgba(10,10,11,0.9) 100%)'
          : 'radial-gradient(120% 90% at 50% 45%, rgba(10,10,11,0.30) 0%, rgba(10,10,11,0.78) 100%)'}} />
      </AbsoluteFill>
    );
  }
  const gx = 50 + 6 * Math.sin(frame / 90);
  return (
    <AbsoluteFill style={{background: C.bg, overflow: 'hidden'}}>
      <AbsoluteFill style={{background: `radial-gradient(60% 55% at ${gx}% 38%, rgba(227,184,87,0.11) 0%, rgba(227,184,87,0) 70%)`}} />
      <AbsoluteFill style={{
        backgroundImage: `linear-gradient(${C.lineSoft} 1px, transparent 1px), linear-gradient(90deg, ${C.lineSoft} 1px, transparent 1px)`,
        backgroundSize: '96px 96px', backgroundPosition: `${-frame * 0.25}px 0px`, opacity: 0.55,
        maskImage: 'radial-gradient(90% 80% at 50% 45%, #000 0%, transparent 100%)',
        WebkitMaskImage: 'radial-gradient(90% 80% at 50% 45%, #000 0%, transparent 100%)',
      }} />
      <AbsoluteFill style={{background: 'radial-gradient(120% 100% at 50% 50%, rgba(0,0,0,0) 55%, rgba(0,0,0,0.6) 100%)'}} />
    </AbsoluteFill>
  );
};

/** 左上眉标 + 积木标题：金色小方块 → 眉标 → 标题自下而上揭开。 */
export const Header: React.FC<{kicker?: string; title?: string; sub?: string}> = ({kicker, title, sub}) => {
  const frame = useCurrentFrame();
  const k = ease(frame, 0, 14);
  const t = ease(frame, 0, 18);                            // 标题和画面同时进，切镜后不留空帧
  return (
    <>
      {kicker ? (
        <div style={{position: 'absolute', left: SAFE.x, top: SAFE.headerY - 14, display: 'flex', alignItems: 'center', gap: 14, opacity: k}}>
          <div style={{width: 12, height: 12, background: C.gold, transform: `scale(${k})`}} />
          <div style={{fontFamily: F.sans, fontWeight: 700, fontSize: 24, letterSpacing: 5, color: C.gold}}>{kicker}</div>
        </div>
      ) : null}
      {title ? (
        <div style={{position: 'absolute', left: SAFE.x, top: SAFE.titleY, right: SAFE.x, overflow: 'hidden', paddingBottom: 8}}>
          <div style={{fontFamily: F.serif, fontWeight: 900, fontSize: 58, lineHeight: 1.2, color: C.text,
            transform: `translateY(${(1 - t) * 70}px)`, opacity: t}}>{title}</div>
          {sub ? <div style={{fontFamily: F.sans, fontWeight: 500, fontSize: 26, color: C.mute, marginTop: 6, opacity: ease(frame, 12, 28)}}>{sub}</div> : null}
        </div>
      ) : null}
    </>
  );
};

/** 来源行：每张图表必须有；status 为「未取得」时用红色如实标出。 */
export const SourceTag: React.FC<{source?: Source | null; credit?: string}> = ({source, credit}) => {
  const frame = useCurrentFrame();
  const o = ease(frame, 14, 30);
  if (!source && !credit) return null;
  const missing = source?.status === '未取得';
  return (
    <div style={{position: 'absolute', left: SAFE.x, right: SAFE.x, top: SAFE.sourceY, display: 'flex', justifyContent: 'space-between',
      fontFamily: F.sans, fontSize: 24, fontWeight: 500, color: C.mute, opacity: o, letterSpacing: 0.5}}>
      <div>
        {source ? (
          <>
            <span style={{color: missing ? C.red : C.gold, marginRight: 10}}>▍</span>
            {missing ? <span style={{color: C.red}}>数据未取得 · {source.name}</span>
              : <>数据来源：{source.name}{source.asOf ? ` · 截至 ${source.asOf}` : ''}</>}
          </>
        ) : null}
      </div>
      <div style={{color: C.mute}}>{credit ? `画面：${credit}` : ''}</div>
    </div>
  );
};

/** 把 **词** 标成金色 */
export const rich = (text: string, color: string = C.gold) =>
  text.split(/(\*\*[^*]+\*\*)/g).filter(Boolean).map((s, i) =>
    s.startsWith('**') ? <span key={i} style={{color}}>{s.slice(2, -2)}</span> : <React.Fragment key={i}>{s}</React.Fragment>);

/** 逐句字幕（场景内相对时间）。白字细描边，不加底板。 */
export const Captions: React.FC<{cues?: Cue[]}> = ({cues}) => {
  const frame = useCurrentFrame();
  const {fps} = useVideoConfig();
  const t = frame / fps;
  const cue = (cues || []).find((c) => t >= c.t && t < c.t + c.d);
  if (!cue) return null;
  const local = (t - cue.t) * fps;
  const o = lin(local, 0, 4);
  return (
    <div style={{position: 'absolute', left: 0, right: 0, top: SAFE.captionY, height: SAFE.captionH, display: 'flex',
      alignItems: 'center', justifyContent: 'center', opacity: o}}>
      <div style={{fontFamily: F.sans, fontWeight: 700, fontSize: 46, color: C.text, letterSpacing: 2,
        textShadow: '0 2px 10px rgba(0,0,0,0.95), 0 0 2px rgba(0,0,0,1)', whiteSpace: 'nowrap'}}>{rich(cue.text)}</div>
    </div>
  );
};

/** 全片进度细线 + 右上角品牌字 */
export const Chrome: React.FC<{progress: number; brand?: string}> = ({progress, brand}) => (
  <>
    {brand ? (
      <div style={{position: 'absolute', right: SAFE.x, top: SAFE.headerY - 14, fontFamily: F.sans, fontWeight: 700, fontSize: 24,
        letterSpacing: 4, color: C.mute}}>{brand}</div>
    ) : null}
    <div style={{position: 'absolute', left: 0, bottom: 0, height: 4, width: W, background: 'rgba(255,255,255,0.06)'}} />
    <div style={{position: 'absolute', left: 0, bottom: 0, height: 4, width: W * progress, background: C.gold}} />
  </>
);

/** SVG 画布：坐标系 = 内容区像素 */
export const Stage: React.FC<{x: number; y: number; w: number; h: number; children: React.ReactNode; overflow?: boolean}> =
  ({x, y, w, h, children, overflow}) => (
    <svg width={w} height={h} viewBox={`0 0 ${w} ${h}`} style={{position: 'absolute', left: x, top: y, overflow: overflow ? 'visible' : 'hidden'}}>
      {children}
    </svg>
  );

export const FULL = {w: W, h: H};

/** 估算文字宽度（SVG 里排标签用）：中日韩全宽，拉丁 / 数字约 0.56em */
export const textW = (s: string, size: number) =>
  Array.from(s).reduce((w, ch) => w + (/[\u2e80-\uffff]/.test(ch) ? size : ch === ' ' ? size * 0.3 : size * 0.56), 0);

/** 'YYYY-MM-DD' / 'YYYY-MM' / 'YYYY' → 毫秒（UTC） */
export const parseT = (t: string) => {
  const [y, m = '1', d = '1'] = t.split('-');
  return Date.UTC(Number(y), Number(m) - 1, Number(d));
};
