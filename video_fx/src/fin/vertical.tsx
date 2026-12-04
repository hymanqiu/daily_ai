// 竖屏积木版（1080×1920）：日报竖屏精修版的另一种画法——每个画面由代码逐帧画，配色、字体、动效规矩和横屏积木库一致。
// 分镜由 scripts/short_blocks.py 出（旁白、配音、时间一个字不动）；这里只管渲染。
// 版面：上方品牌条 → 中间内容区（y 240～1300）→ 字幕（y 1370 起，右侧给平台按钮留 150px）→ 底部进度线。
import React from 'react';
import {AbsoluteFill, Audio, Img, OffthreadVideo, Series, Sequence, staticFile, useCurrentFrame, useVideoConfig} from 'remotion';
import {C, F, FPS, SHADOW, ease, fmt, lin, rgba} from './theme';
import {ensureFonts} from './fonts';
import {rich} from './primitives';

export const VW = 1080, VH = 1920;
const SIDE = 72;                 // 左右边距
const TOP = 240, BOTTOM = 1300;  // 内容区
const SUB_Y = 1370, SAFE_R = 150;
const PRE_ROLL = 10;             // 内容提前起跑的帧数：切进来第一帧就有内容

export type VCue = {t: number; d: number; text: string; en?: string; who?: string};
export type VFootage = {src: string; credit?: string; ai?: boolean};
export type VScene = {
  id: string;
  kind: 'hook' | 'number' | 'points' | 'keyword' | 'quote' | 'footage' | 'end' | 'clip';
  dur: number;
  props: Record<string, any>;
  footage?: VFootage | null;
  cues?: VCue[];
  clip?: VClip | null;     // kind=clip：一段真实视频，sound=true 时放原声
  audio?: string | null;   // 这个场景的旁白音频（public 目录里的相对路径）
};
export type VClip = {src: string; sound?: boolean; credit?: string};
export type ShortBoard = {meta: {title: string; brand: string; date?: string; tag?: string; headline?: string; footer?: string}; scenes: VScene[]};
export type FinShortProps = {board: ShortBoard};

export const vFrames = (s: VScene) => Math.max(1, Math.round(s.dur * FPS));
export const vTotal = (b: ShortBoard) => b.scenes.reduce((n, s) => n + vFrames(s), 0);

const isImage = (src: string) => /\.(png|jpe?g|webp)$/i.test(src);

/** 一行文字自下而上揭开 */
const Rise: React.FC<{at: number; children: React.ReactNode; dy?: number}> = ({at, children, dy = 40}) => {
  const frame = useCurrentFrame();
  const p = ease(frame, at, at + 18);
  return <div style={{opacity: Math.min(1, p * 1.5), transform: `translateY(${(1 - p) * dy}px)`}}>{children}</div>;
};

/** 背景：有画面就垫画面（压暗、暖色罩、缓慢推近），没有就用暗纹底 */
const VBackdrop: React.FC<{footage?: VFootage | null; durFrames: number; dim?: number}> = ({footage, durFrames, dim = 0.5}) => {
  const frame = useCurrentFrame();
  const drift = 1.08 - 0.06 * Math.min(1, frame / Math.max(1, durFrames));
  if (footage?.src) {
    const media: React.CSSProperties = {width: '100%', height: '100%', objectFit: 'cover', transform: `scale(${drift})`,
      filter: `saturate(0.6) brightness(${footage.ai ? Math.max(dim, 0.72) : dim}) contrast(1.06)`};
    return (
      <AbsoluteFill style={{background: C.bg, overflow: 'hidden'}}>
        {isImage(footage.src) ? <Img src={staticFile(footage.src)} style={media} /> : <OffthreadVideo src={staticFile(footage.src)} muted style={media} />}
        <AbsoluteFill style={{background: rgba(C.gold, 0.1), mixBlendMode: 'color'}} />
        <AbsoluteFill style={{background: `linear-gradient(180deg, ${rgba(C.bg, 0.72)} 0%, ${rgba(C.bg, 0.3)} 30%, ${rgba(C.bg, 0.45)} 62%, ${rgba(C.bg, 0.94)} 100%)`}} />
      </AbsoluteFill>
    );
  }
  const gy = 34 + 5 * Math.sin(frame / 90);
  return (
    <AbsoluteFill style={{background: C.bg, overflow: 'hidden'}}>
      <AbsoluteFill style={{background: `radial-gradient(90% 46% at 50% ${gy}%, ${rgba(C.gold, 0.13)} 0%, ${rgba(C.gold, 0)} 70%)`}} />
      <AbsoluteFill style={{
        backgroundImage: `linear-gradient(${C.lineSoft} 1px, transparent 1px), linear-gradient(90deg, ${C.lineSoft} 1px, transparent 1px)`,
        backgroundSize: '108px 108px', backgroundPosition: `0px ${-frame * 0.3}px`, opacity: 0.5,
        maskImage: 'radial-gradient(90% 60% at 50% 40%, #000 0%, transparent 100%)',
        WebkitMaskImage: 'radial-gradient(90% 60% at 50% 40%, #000 0%, transparent 100%)'}} />
    </AbsoluteFill>
  );
};

const Area: React.FC<{children: React.ReactNode; justify?: 'center' | 'flex-start' | 'flex-end'}> = ({children, justify = 'center'}) => (
  <div style={{position: 'absolute', left: SIDE, width: VW - SIDE * 2, top: TOP, height: BOTTOM - TOP, display: 'flex', flexDirection: 'column', justifyContent: justify}}>
    {children}
  </div>
);

const goldText: React.CSSProperties = {
  backgroundImage: `linear-gradient(180deg, ${C.goldHi} 8%, ${C.gold} 48%, ${C.goldDeep} 96%)`,
  WebkitBackgroundClip: 'text', backgroundClip: 'text', color: 'transparent',
};

/** 数字拆成「前缀 / 数值 / 单位」；没有数字就原样当大字 */
const splitNumber = (text: string) => {
  const m = /^(\D*?)(\d[\d,]*(?:\.\d+)?)(.*)$/.exec((text || '').trim());
  if (!m) return null;
  const raw = m[2].replace(/,/g, '');
  return {pre: m[1], value: parseFloat(raw), dec: (raw.split('.')[1] || '').length, comma: m[2].includes(','), post: m[3]};
};

const Eyebrow: React.FC<{text?: string}> = ({text}) => {
  const frame = useCurrentFrame();
  return (
    <div style={{display: 'flex', alignItems: 'center', gap: 18, marginBottom: 30}}>
      <div style={{height: 5, width: 110 * ease(frame, 0, 20), background: C.gold}} />
      {text ? <div style={{fontFamily: F.sans, fontWeight: 700, fontSize: 30, letterSpacing: 6, color: C.gold, opacity: ease(frame, 4, 20)}}>{text}</div> : null}
    </div>
  );
};

/** 大数字：still = 第 0 帧就是完整数字（开场用，不许停在数到一半的数上） */
const BigNum: React.FC<{text: string; durFrames: number; still?: boolean}> = ({text, durFrames, still}) => {
  const frame = useCurrentFrame();
  const n = splitNumber(text);
  if (!n) return <div style={{fontFamily: F.serif, fontWeight: 900, fontSize: 150, lineHeight: 1.1, ...goldText}}>{text}</div>;
  const end = Math.min(60, Math.round(durFrames * 0.5));
  const v = still ? n.value : n.value * ease(frame, 4, end);
  const shown = n.comma ? fmt(v, n.dec) : v.toFixed(n.dec);
  const len = (n.pre + shown + n.post).length;
  const size = len <= 4 ? 380 : len <= 6 ? 300 : len <= 8 ? 230 : 180;
  return (
    <div style={{display: 'flex', alignItems: 'baseline', flexWrap: 'wrap'}}>
      {n.pre ? <span style={{fontFamily: F.num, fontWeight: 500, fontSize: size * 0.5, color: C.gold, marginRight: 10}}>{n.pre}</span> : null}
      <span style={{fontFamily: F.num, fontWeight: 600, fontSize: size, lineHeight: 1.05, letterSpacing: -4, fontVariantNumeric: 'tabular-nums', ...goldText}}>{shown}</span>
      {n.post ? <span style={{fontFamily: F.serif, fontWeight: 900, fontSize: Math.max(72, size * 0.34), color: C.gold, marginLeft: 14}}>{n.post.trim()}</span> : null}
    </div>
  );
};

// ── hook：开场。第 0 帧就完整：数字是原文，大字在；只有横线和眉标是后到的 ──
const Hook: React.FC<{big: string; number?: string; eyebrow?: string; durFrames: number}> = ({big, number, eyebrow, durFrames}) => {
  const frame = useCurrentFrame();
  const push = 1 + 0.03 * (frame / Math.max(1, durFrames));
  const size = big.length <= 6 ? 150 : big.length <= 8 ? 116 : 96;
  return (
    <Area>
      <div style={{transform: `scale(${push})`, transformOrigin: '0% 50%'}}>
        <Eyebrow text={eyebrow} />
        {number ? <BigNum text={number} durFrames={durFrames} still /> : null}
        <div style={{fontFamily: F.serif, fontWeight: 900, fontSize: size, lineHeight: 1.18, color: C.text, letterSpacing: 2, marginTop: number ? 18 : 0, textWrap: 'balance' as any}}>{rich(big)}</div>
      </div>
    </Area>
  );
};

// ── number：一个数字讲一件事 ──
const NumberCard: React.FC<{number: string; label?: string; durFrames: number}> = ({number, label, durFrames}) => {
  const frame = useCurrentFrame();
  const ticks = 30, end = Math.min(60, Math.round(durFrames * 0.5));
  return (
    <Area>
      {label ? <Rise at={0}><div style={{fontFamily: F.sans, fontWeight: 700, fontSize: 56, lineHeight: 1.3, color: C.text, letterSpacing: 2, marginBottom: 10}}>{rich(label)}</div></Rise> : null}
      <BigNum text={number} durFrames={durFrames} />
      <div style={{display: 'flex', gap: 12, alignItems: 'flex-end', height: 30, marginTop: 14}}>
        {Array.from({length: ticks}).map((_, i) => (
          <div key={i} style={{width: 4, height: i % 5 === 0 ? 30 : 15, background: i % 5 === 0 ? C.gold : C.greyHi,
            opacity: lin(frame, 4 + (i / ticks) * (end - 4), 8 + (i / ticks) * (end - 4))}} />
        ))}
      </div>
    </Area>
  );
};

// ── points：并列的两三条，逐条出 ──
const Points: React.FC<{title: string; points: string[]; durFrames: number}> = ({title, points, durFrames}) => {
  const frame = useCurrentFrame();
  const step = Math.max(10, Math.min(24, Math.round((durFrames * 0.5) / Math.max(1, points.length))));
  return (
    <Area>
      <div style={{display: 'flex', alignItems: 'center', gap: 22, marginBottom: 44}}>
        <div style={{width: 7, height: 84 * ease(frame, 0, 18), background: C.gold}} />
        <Rise at={0}><div style={{fontFamily: F.serif, fontWeight: 900, fontSize: 84, lineHeight: 1.2, color: C.text, letterSpacing: 2}}>{rich(title)}</div></Rise>
      </div>
      {points.map((p, i) => {
        const o = ease(frame, i * step, 18 + i * step);
        return (
          <div key={i} style={{display: 'flex', alignItems: 'flex-start', gap: 32, padding: '34px 0', borderTop: `2px solid ${C.line}`, opacity: o, transform: `translateX(${(1 - o) * -40}px)`}}>
            <div style={{fontFamily: F.num, fontWeight: 600, fontSize: 92, lineHeight: 1, color: C.gold, width: 112, fontVariantNumeric: 'tabular-nums'}}>{String(i + 1).padStart(2, '0')}</div>
            <div style={{fontFamily: F.sans, fontWeight: 700, fontSize: 62, lineHeight: 1.32, color: C.text, flex: 1, textWrap: 'balance' as any}}>{rich(p)}</div>
          </div>
        );
      })}
    </Area>
  );
};

// ── keyword：一句定性的话 ──
const Keyword: React.FC<{lines: string[]; eyebrow?: string; durFrames: number}> = ({lines, eyebrow, durFrames}) => {
  const frame = useCurrentFrame();
  const longest = Math.max(...lines.map((l) => l.replace(/\*/g, '').length));
  const size = longest <= 6 ? 150 : longest <= 8 ? 118 : 104;
  return (
    <Area>
      <div style={{transform: `scale(${1 + 0.03 * (frame / Math.max(1, durFrames))})`, transformOrigin: '0% 50%'}}>
        <Eyebrow text={eyebrow} />
        {lines.map((l, i) => (
          <Rise key={i} at={1 + i * 4}><div style={{fontFamily: F.serif, fontWeight: 900, fontSize: size, lineHeight: 1.2, color: C.text, letterSpacing: 2}}>{rich(l)}</div></Rise>
        ))}
      </div>
    </Area>
  );
};

// ── quote：引语 / 观点 ──
const Quote: React.FC<{text: string; who?: string}> = ({text, who}) => {
  const frame = useCurrentFrame();
  const size = text.length <= 16 ? 92 : text.length <= 28 ? 78 : 66;
  return (
    <Area>
      <div style={{fontFamily: F.serif, fontWeight: 900, fontSize: 260, lineHeight: 0.7, color: C.gold, opacity: ease(frame, 0, 16), height: 150}}>“</div>
      <Rise at={2}><div style={{fontFamily: F.serif, fontWeight: 900, fontSize: size, lineHeight: 1.36, color: C.text, letterSpacing: 1, textWrap: 'balance' as any}}>{rich(text)}</div></Rise>
      {who ? (
        <div style={{display: 'flex', alignItems: 'center', gap: 16, marginTop: 44, opacity: ease(frame, 18, 36)}}>
          <div style={{width: 56, height: 3, background: C.gold}} />
          <div style={{fontFamily: F.sans, fontWeight: 700, fontSize: 38, color: C.gold}}>{who}</div>
        </div>
      ) : null}
    </Area>
  );
};

// ── footage：真实画面（网页 / 配图 / 划亮片段）放在上半部的画框里，下面一行标题 ──
const FootageCard: React.FC<{footage: VFootage; headline?: string; durFrames: number}> = ({footage, headline, durFrames}) => {
  const frame = useCurrentFrame();
  const boxH = 810, boxY = 300;
  const drift = 1.06 - 0.05 * Math.min(1, frame / Math.max(1, durFrames));
  const media: React.CSSProperties = {width: '100%', height: '100%', objectFit: 'cover', objectPosition: '50% 0%', transform: `scale(${drift})`, transformOrigin: '50% 30%'};
  return (
    <>
      <div style={{position: 'absolute', left: 0, width: VW, top: boxY, height: boxH, overflow: 'hidden', borderTop: `3px solid ${C.gold}`, borderBottom: `3px solid ${C.gold}`,
        boxShadow: `0 30px 80px ${rgba(SHADOW, 0.6)}`}}>
        {isImage(footage.src) ? <Img src={staticFile(footage.src)} style={media} /> : <OffthreadVideo src={staticFile(footage.src)} muted style={media} />}
      </div>
      {footage.credit ? (
        <div style={{position: 'absolute', left: SIDE, top: boxY - 54, fontFamily: F.sans, fontWeight: 500, fontSize: 28, color: C.mute, letterSpacing: 1, opacity: ease(frame, 6, 22)}}>
          <span style={{color: C.gold, marginRight: 10}}>▍</span>来源 · {footage.credit}
        </div>
      ) : null}
      {headline ? (
        <div style={{position: 'absolute', left: SIDE, width: VW - SIDE - SAFE_R, top: boxY + boxH + 40}}>
          <Rise at={4}><div style={{fontFamily: F.serif, fontWeight: 900, fontSize: 68, lineHeight: 1.25, color: C.text, textWrap: 'balance' as any}}>{rich(headline)}</div></Rise>
        </div>
      ) : null}
    </>
  );
};

// ── clip：实拍解说版式。视频放中间 4:3 画框（720p 源只放大 1.125 倍），同一段视频虚化后铺满上下；
//    sound=true 放原声（中文大字幕 + 英文原话小字），否则静音、配旁白。说话人用画框左下角的名牌标出来。
const CLIP_Y = 300, CLIP_H = 810, CLIP_SUB_Y = CLIP_Y + CLIP_H + 44;
const ClipScene: React.FC<{scene: VScene; durFrames: number}> = ({scene, durFrames}) => {
  const frame = useCurrentFrame();
  const clip = scene.clip!;
  const t = frame / FPS;
  const cue = (scene.cues || []).find((c) => t >= c.t && t < c.t + c.d);
  const who = cue?.who || scene.props?.speaker;
  const fadeIn = 4, fadeOut = 6;
  const vol = (f: number) => (clip.sound ? Math.min(1, f / fadeIn, (durFrames - f) / fadeOut) : 0);
  const drift = 1.0 + 0.035 * Math.min(1, frame / Math.max(1, durFrames));
  const label = scene.props?.label as string | undefined;
  return (
    <AbsoluteFill style={{background: C.bg, overflow: 'hidden'}}>
      <OffthreadVideo src={staticFile(clip.src)} muted style={{position: 'absolute', width: '100%', height: '100%', objectFit: 'cover',
        transform: 'scale(1.25)', filter: 'blur(36px) saturate(0.7) brightness(0.32)'}} />
      <AbsoluteFill style={{background: `linear-gradient(180deg, ${rgba(C.bg, 0.55)} 0%, ${rgba(C.bg, 0.1)} 30%, ${rgba(C.bg, 0.25)} 62%, ${rgba(C.bg, 0.85)} 100%)`}} />
      <div style={{position: 'absolute', left: 0, width: VW, top: CLIP_Y, height: CLIP_H, overflow: 'hidden',
        borderTop: `3px solid ${clip.sound ? C.gold : C.line}`, borderBottom: `3px solid ${clip.sound ? C.gold : C.line}`, boxShadow: `0 30px 80px ${rgba(SHADOW, 0.6)}`}}>
        <OffthreadVideo src={staticFile(clip.src)} volume={vol} muted={!clip.sound}
          style={{width: '100%', height: '100%', objectFit: 'cover', transform: `scale(${drift})`, transformOrigin: '50% 40%'}} />
        {clip.sound ? (
          <div style={{position: 'absolute', right: 24, top: 22, display: 'flex', alignItems: 'center', gap: 10, padding: '8px 16px',
            background: rgba(C.bg, 0.7), fontFamily: F.sans, fontWeight: 700, fontSize: 26, letterSpacing: 3, color: C.gold}}>
            <div style={{width: 12, height: 12, borderRadius: 6, background: C.red, opacity: 0.6 + 0.4 * Math.sin(frame / 5)}} />现场原声
          </div>
        ) : null}
      </div>
      {label ? (
        <div style={{position: 'absolute', left: SIDE, top: CLIP_Y - 62, display: 'flex', alignItems: 'center', gap: 14,
          fontFamily: F.sans, fontWeight: 700, fontSize: 30, letterSpacing: 4, color: C.gold}}>
          <div style={{width: 40, height: 4, background: C.gold}} />{label}
        </div>
      ) : null}
      {cue ? (
        <div style={{position: 'absolute', left: SIDE, right: SIDE, top: CLIP_SUB_Y - (who ? 16 : 0), textAlign: 'center'}}>
          {/* 说话人标在字幕上面而不是画面上：镜头常切到听的人，名牌压在画面上会张冠李戴 */}
          {who ? (
            <div style={{display: 'inline-flex', alignItems: 'center', gap: 12, marginBottom: 14, fontFamily: F.sans, fontWeight: 700, fontSize: 30, color: C.gold, letterSpacing: 1}}>
              <div style={{width: 6, height: 26, background: C.gold}} />{who.split('｜')[0]}
              {who.includes('｜') ? <span style={{fontWeight: 500, fontSize: 26, color: C.mute}}>{who.split('｜')[1]}</span> : null}
            </div>
          ) : null}
          <div style={{fontFamily: F.sans, fontWeight: 700, fontSize: 56, lineHeight: 1.38, color: C.text, letterSpacing: 1, textWrap: 'balance' as any,
            textShadow: `0 2px 12px ${rgba(SHADOW, 0.95)}`}}>{rich(cue.text)}</div>
          {cue.en ? <div style={{fontFamily: F.sans, fontWeight: 500, fontSize: 30, lineHeight: 1.35, color: C.mute, marginTop: 14, textWrap: 'balance' as any}}>{cue.en}</div> : null}
        </div>
      ) : null}
      {scene.audio ? <Audio src={staticFile(scene.audio)} /> : null}
    </AbsoluteFill>
  );
};

// ── end：结尾关注引导 ──
const End: React.FC<{brand: string; line?: string}> = ({brand, line}) => {
  const frame = useCurrentFrame();
  return (
    <Area>
      <div style={{display: 'flex', flexDirection: 'column', alignItems: 'center', textAlign: 'center'}}>
        <div style={{height: 5, width: 140 * ease(frame, 0, 20), background: C.gold, marginBottom: 44}} />
        <Rise at={0}><div style={{fontFamily: F.serif, fontWeight: 900, fontSize: 132, color: C.text, letterSpacing: 4}}>{brand}</div></Rise>
        {line ? <div style={{fontFamily: F.sans, fontWeight: 500, fontSize: 44, lineHeight: 1.5, color: C.mute, marginTop: 40, opacity: ease(frame, 14, 34)}}>{line}</div> : null}
      </div>
    </Area>
  );
};

const VCaptions: React.FC<{cues?: VCue[]}> = ({cues}) => {
  const frame = useCurrentFrame();
  const t = frame / FPS;
  const cue = (cues || []).find((c) => t >= c.t && t < c.t + c.d);
  if (!cue) return null;
  return (
    <div style={{position: 'absolute', left: SIDE, width: VW - SIDE - SAFE_R, top: SUB_Y, textAlign: 'left'}}>
      <div style={{fontFamily: F.sans, fontWeight: 700, fontSize: 58, lineHeight: 1.36, color: C.text, letterSpacing: 2,
        textShadow: `0 2px 12px ${rgba(SHADOW, 0.95)}, 0 0 2px ${rgba(SHADOW, 1)}`}}>{rich(cue.text)}</div>
    </div>
  );
};

const VChrome: React.FC<{progress: number; brand: string; date?: string; tag?: string; title?: string; headline?: string; footer?: string}> = ({progress, brand, date, tag, title, headline, footer}) => (
  <>
    <div style={{position: 'absolute', left: SIDE, right: SIDE, top: 96, display: 'flex', justifyContent: 'space-between', alignItems: 'center',
      fontFamily: F.sans, fontWeight: 700, fontSize: 30, letterSpacing: 4, color: C.mute}}>
      <div><span style={{color: C.gold, marginRight: 12}}>■</span>{brand}{date ? ` · ${date}` : ''}</div>
      {tag ? <div style={{fontWeight: 500, fontSize: 26, letterSpacing: 2, color: C.dim}}>{tag}</div> : null}
    </div>
    {headline ? <div style={{position: 'absolute', left: SIDE, right: SIDE, top: 146, fontFamily: F.serif, fontWeight: 900, fontSize: 62, lineHeight: 1.2,
      color: C.text, letterSpacing: 2, whiteSpace: 'nowrap', overflow: 'hidden'}}>{rich(headline)}</div> : null}
    {footer ? <div style={{position: 'absolute', left: SIDE, right: SAFE_R, top: 1500, fontFamily: F.sans, fontWeight: 500, fontSize: 26, lineHeight: 1.5,
      color: C.dim, letterSpacing: 1}}>{footer}</div> : null}
    {title && !headline ? <div style={{position: 'absolute', left: SIDE, right: SIDE, top: 150, fontFamily: F.sans, fontWeight: 500, fontSize: 32, color: C.mute,
      whiteSpace: 'nowrap', overflow: 'hidden', textOverflow: 'ellipsis'}}>{title}</div> : null}
    <div style={{position: 'absolute', left: 0, bottom: 0, height: 6, width: VW * progress, background: C.gold}} />
  </>
);

const SceneView: React.FC<{scene: VScene; brand: string}> = ({scene, brand}) => {
  const durFrames = vFrames(scene);
  if (scene.kind === 'clip' && scene.clip) return <ClipScene scene={scene} durFrames={durFrames} />;
  const p = scene.props || {};
  const full = scene.kind === 'footage';
  let body: React.ReactNode = null;
  if (scene.kind === 'hook') body = <Hook big={p.big || ''} number={p.number} eyebrow={p.eyebrow} durFrames={durFrames} />;
  else if (scene.kind === 'number') body = <NumberCard number={p.number || ''} label={p.label} durFrames={durFrames} />;
  else if (scene.kind === 'points') body = <Points title={p.title || ''} points={p.points || []} durFrames={durFrames} />;
  else if (scene.kind === 'keyword') body = <Keyword lines={p.lines || []} eyebrow={p.eyebrow} durFrames={durFrames} />;
  else if (scene.kind === 'quote') body = <Quote text={p.text || ''} who={p.who} />;
  else if (scene.kind === 'footage' && scene.footage) body = <FootageCard footage={scene.footage} headline={p.headline} durFrames={durFrames} />;
  else if (scene.kind === 'end') body = <End brand={brand} line={p.line} />;
  return (
    <AbsoluteFill style={{background: C.bg}}>
      <VBackdrop footage={full ? null : scene.footage} durFrames={durFrames} />
      {/* 开场不提前（第 0 帧本来就完整）；其它场景内容提前 PRE_ROLL 帧起跑，切进来就在动作上 */}
      <Sequence from={scene.kind === 'hook' ? 0 : -PRE_ROLL} durationInFrames={durFrames + PRE_ROLL}>{body}</Sequence>
      {!full && scene.footage?.credit ? (
        <div style={{position: 'absolute', right: SAFE_R, top: BOTTOM + 6, fontFamily: F.sans, fontWeight: 500, fontSize: 26, color: C.mute}}>画面：{scene.footage.credit}</div>
      ) : null}
      <VCaptions cues={scene.cues} />
    </AbsoluteFill>
  );
};

export const FinShort: React.FC<FinShortProps> = ({board}) => {
  const frame = useCurrentFrame();
  const {durationInFrames} = useVideoConfig();
  ensureFonts(JSON.stringify(board));
  return (
    <AbsoluteFill style={{background: C.bg}}>
      <Series>
        {board.scenes.map((s) => (
          <Series.Sequence key={s.id} durationInFrames={vFrames(s)}>
            <SceneView scene={s} brand={board.meta.brand} />
          </Series.Sequence>
        ))}
      </Series>
      <VChrome progress={frame / Math.max(1, durationInFrames - 1)} brand={board.meta.brand} date={board.meta.date} tag={board.meta.tag} title={board.meta.title}
        headline={board.meta.headline} footer={board.meta.footer} />
    </AbsoluteFill>
  );
};
