import React from 'react';
import {AbsoluteFill, Easing, Img, interpolate, staticFile, useCurrentFrame, useVideoConfig} from 'remotion';

// 截图镜头：整页 → 推近到原文 → 逐行划亮 → 其余淡化。
// 动效取自 stock-long-video：推近（paper_push_v1，此处改为「推向原文」而非居中推）、
// 划亮（evidence_highlight_v1 的颜色与从左到右 clip）、淡化（evidence_focus_v1 的白色半透明叠层）。
// 坐标全部是截图像素（capture_shots.py / tools/locate_quote.py 输出），推近时与截图同一个父容器变换，不会错位。

export type Rect = {x: number; y: number; width: number; height: number};
export type Evidence = {
  image: string; width: number; height: number; url: string; quote: string; rect: Rect; lines: Rect[];
  theme?: 'light' | 'dark';   // 原文所在页面白底还是黑底（截图用深色模式，不少站点是黑底）
};

// 白底沿用 stock-long-video 已验收的样式（绿色正片叠底 + 白色淡化）；黑底上正片叠底看不见、白色淡化会把页面刷灰，
// 改成半透明绿底常规叠加 + 黑色淡化。
const THEMES = {
  light: {mark: 'rgba(183, 215, 88, 0.6)', blend: 'multiply', dim: '#FFFFFF'},
  dark: {mark: 'rgba(183, 215, 88, 0.30)', blend: 'normal', dim: '#000000'},
} as const;
export type Cue = {start: number; end: number};
export type Timing = {fadeIn: Cue | null; push: Cue; highlight: Cue; focus: Cue; fadeOut: Cue | null};
export type ScreenshotEvidenceProps = {
  evidence: Evidence;
  durSec: number;       // 本段时长（秒）；由 scripts/fx_clips.py 按镜头窗口给
  fadeIn: boolean;      // 流水线里恒为 false（成片拼接时由 ffmpeg 加、草稿里交给作者）；demo 用 true
  fadeOut: boolean;
  showSource: boolean;  // 来源角标：成片里由 ASS 字幕统一叠，这里默认不画，免得重复
  maxScale?: number;
  width?: number;       // 画幅（scripts/video_frame.py：2560×1440）；不传按 1920×1080（demo）
  height?: number;
};

export const DEFAULT_W = 1920, DEFAULT_H = 1080;
const FPS = 30;
const FADE = 0.25;           // 与 build_news_video.py 的 FADE 一致
const BASE = 4.6;            // 下列节拍按 4.6 秒设计；段更短时整体等比压缩
const ease = Easing.bezier(0.4, 0, 0.2, 1);

// 向上取整：片段不短于这一段（scripts/fx_clips.py 的 frames_for 必须同一算法）
export const framesFor = (durSec: number) => Math.max(1, Math.ceil(durSec * FPS - 1e-6));

/** 由段长推出节拍（帧）。推近 0.2→1.7s，划亮 1.8→3.2s，淡化 3.0→4.0s；之后停留到段尾。 */
export const timingFor = (durSec: number, fadeIn: boolean, fadeOut: boolean): Timing => {
  const n = framesFor(durSec);
  const k = Math.min(1, durSec / BASE);
  const f = (sec: number) => Math.round(sec * k * FPS);
  const cue = (a: number, b: number): Cue => {
    const start = Math.max(0, Math.min(f(a), n - 2)), end = Math.max(start + 1, Math.min(f(b), n - 1));
    return {start, end};
  };
  const fade = Math.max(1, Math.round(FADE * FPS));
  return {
    fadeIn: fadeIn ? {start: 0, end: Math.min(fade, n - 1)} : null,
    push: cue(0.2, 1.7),
    highlight: cue(1.8, 3.2),
    focus: cue(3.0, 4.0),
    fadeOut: fadeOut ? {start: Math.max(0, n - 1 - fade), end: n - 1} : null,
  };
};

const ramp = (frame: number, cue: Cue, from = 0, to = 1) =>
  interpolate(frame, [cue.start, cue.end], [from, to], {extrapolateLeft: 'clamp', extrapolateRight: 'clamp', easing: ease});

/** 推近终点的比例：原文占画面宽度约 75%，最多放大 maxScale 倍（maxScale 按截图像素算，截图比画幅窄时先补到铺满宽）。 */
const targetScale = (ev: Evidence, maxScale: number, W: number) =>
  Math.max(W / ev.width, Math.min(maxScale * (W / ev.width), (W * 0.75) / ev.rect.width));

const clamp = (v: number, lo: number, hi: number) => (lo > hi ? (lo + hi) / 2 : Math.min(Math.max(v, lo), hi));

/** 某帧的镜头：比例 + 截图上对准画面中心的点。起点整页铺满宽度、纵向对准原文；终点对准原文中心。
 *  任何比例下都不让截图露出边（原文贴边时宁可不居中）。 */
export const camera = (ev: Evidence, cue: Cue, frame: number, maxScale = 2, W = DEFAULT_W, H = DEFAULT_H) => {
  const p = ramp(frame, cue);
  const cx = ev.rect.x + ev.rect.width / 2, cy = ev.rect.y + ev.rect.height / 2;
  const base = W / ev.width;                       // 起点：截图铺满画幅宽度（截图与画幅同宽时就是 1）
  const scale = base + (targetScale(ev, maxScale, W) - base) * p;
  const hw = W / 2 / scale, hh = H / 2 / scale;
  const fx = clamp(ev.width / 2 + (cx - ev.width / 2) * p, hw, ev.width - hw);
  const fy = clamp(cy, hh, ev.height - hh);
  return {scale, fx, fy};
};

/** 逐行划亮：每行占用的时间按行宽分配，整句一气呵成从左到右。 */
const lineProgress = (lines: Rect[], cue: Cue, frame: number) => {
  const total = lines.reduce((s, l) => s + l.width, 0);
  const p = ramp(frame, cue) * total;
  let used = 0;
  return lines.map(l => {
    const v = Math.min(1, Math.max(0, (p - used) / l.width));
    used += l.width;
    return v;
  });
};

const host = (url: string) => {
  try { return new URL(url).host.replace(/^www\./, ''); } catch { return url; }
};

export const ScreenshotEvidence: React.FC<ScreenshotEvidenceProps> = ({
  evidence: ev, durSec, fadeIn, fadeOut, showSource, maxScale = 2, width, height,
}) => {
  const frame = useCurrentFrame();
  const {durationInFrames, width: cfgW, height: cfgH} = useVideoConfig();
  const W = width || cfgW || DEFAULT_W, H = height || cfgH || DEFAULT_H;
  if (!ev.lines.length || ev.lines.some(l => !(l.width > 0 && l.height > 0))) {
    throw new Error('evidence.lines 至少一行，且每行宽高都要大于 0');
  }
  const t = timingFor(durSec, fadeIn, fadeOut);
  if (t.fadeOut && t.fadeOut.end >= durationInFrames) throw new Error('淡出必须在段尾之前完成');
  const cam = camera(ev, t.push, frame, maxScale, W, H);
  const progress = lineProgress(ev.lines, t.highlight, frame);
  const dim = ramp(frame, t.focus, 0, 0.62);
  const opacity = Math.min(t.fadeIn ? ramp(frame, t.fadeIn) : 1, t.fadeOut ? 1 - ramp(frame, t.fadeOut) : 1);
  const look = THEMES[ev.theme === 'dark' ? 'dark' : 'light'];
  const maskId = 'quote-holes';
  const hole = 4;    // 淡化层留出的原文区域比划亮框再宽一点，边缘不发灰

  return (
    <AbsoluteFill style={{background: '#000000'}}>
      <AbsoluteFill style={{opacity}}>
        {/* 截图 + 划亮 + 淡化 共用一个变换父容器 */}
        <div style={{position: 'absolute', left: 0, top: 0, width: ev.width, height: ev.height, transformOrigin: '0 0',
          transform: `translate(${W / 2 - cam.fx * cam.scale}px, ${H / 2 - cam.fy * cam.scale}px) scale(${cam.scale})`}}>
          <Img src={staticFile(ev.image)} style={{position: 'absolute', left: 0, top: 0, width: ev.width, height: ev.height}} />
          {ev.lines.map((l, i) => (
            <div key={i} style={{position: 'absolute', left: l.x, top: l.y, width: l.width, height: l.height,
              backgroundColor: look.mark, mixBlendMode: look.blend, borderRadius: 2,
              clipPath: `inset(0 ${(1 - progress[i]) * 100}% 0 0)`}} />
          ))}
          <svg width={ev.width} height={ev.height} style={{position: 'absolute', left: 0, top: 0, opacity: dim}}>
            <defs>
              <mask id={maskId}>
                <rect width={ev.width} height={ev.height} fill="white" />
                {ev.lines.map((l, i) => (
                  <rect key={i} x={l.x - hole} y={l.y - hole} width={l.width + 2 * hole} height={l.height + 2 * hole}
                    rx={3} fill="black" />
                ))}
              </mask>
            </defs>
            <rect width={ev.width} height={ev.height} fill={look.dim} mask={`url(#${maskId})`} />
          </svg>
        </div>
        {/* 来源角标：在变换容器外，不随推近放大 */}
        {showSource && (
          <div style={{position: 'absolute', left: 48, bottom: 44, padding: '10px 18px', borderRadius: 8,
            background: 'rgba(11, 13, 16, 0.82)', color: '#E8EAED', fontSize: 26, letterSpacing: 0.5,
            fontFamily: '"PingFang SC", "Noto Sans CJK SC", "Microsoft YaHei", sans-serif'}}>
            来源 · {host(ev.url)}
          </div>
        )}
      </AbsoluteFill>
    </AbsoluteFill>
  );
};
