import React from 'react';
import {AbsoluteFill, Easing, Img, interpolate, staticFile, useCurrentFrame, useVideoConfig} from 'remotion';

// 日报新闻视频的图表片段（scripts/chart_clips.py 渲成 chart_NN.mp4，放在截图镜头的第一段，之后接回这条新闻的截图）。
// 三种：compare（几个数放在一起比）/ timeline（按时间排的几件事）/ graph（谁和谁是什么关系）。
// 数据全部来自分镜表里校验过的 chart 字段——每个数字、日期、名字都在日报原文里逐字出现过（build_shotlist.validate_chart），
// 这里只负责画：不改写数字、不补数、不排序（顺序是模型按原文给的）。
// NeuronX 黑白风，和 templates/video_card.html 的叠层一致：模糊压暗的来源截图做底，左侧一道白色竖线的黑底面板；
// 主角用白、其余用灰，不加别的颜色。底部 260px 留给字幕，右上角留给「来源 · host」角标（都由 ASS 叠）。
// 按 1920×1080 排版，整体等比放大到成片画幅（props 的 width / height；不能用 --scale：4/3 倍算出来的高度不是整数，编码会拒绝）。
// 只用缓出，不回弹；不用随机数。

type CompareItem = {label: string; value: string; num: number};
type TimelineItem = {date: string; label: string};
type Edge = {from: string; to: string; label?: string};
export type NewsChartProps = {
  type: 'compare' | 'timeline' | 'graph';
  title?: string;
  items?: (CompareItem | TimelineItem)[];
  highlight?: string;          // compare：哪一项是主角（label）；不给就是第一项
  nodes?: string[];
  edges?: Edge[];
  bg: string | null;           // public 目录里的底图文件名；null = 纯黑
  durSec: number;
  font?: string;
  width?: number;              // 成片画幅（scripts/video_frame.py，2560×1440）；不给就是 1920×1080
  height?: number;
};

export const CHART_W = 1920, CHART_H = 1080;
const FPS = 30;
export const chartFrames = (durSec: number) => Math.max(1, Math.ceil(durSec * FPS - 1e-6));
const PRE = 3;                 // 内容提前几帧起跑（这一段开头还叠着 0.25 秒的淡入）
const WHITE = '#FFFFFF', TEXT = '#E6E6E6', GREY = '#8C8C8C', DIM = '#6F6F6F';
const PANEL = {x: 96, y: 96, w: 1728, h: 724};
const clamp = {extrapolateLeft: 'clamp', extrapolateRight: 'clamp'} as const;
const EASE = Easing.bezier(0.16, 1, 0.3, 1);
const ease = (f: number, a: number, b: number) => interpolate(f, [a, Math.max(a + 1, b)], [0, 1], {...clamp, easing: EASE});
// 字面宽度（px）：中日韩 1em，其余约 0.6em
const textW = (s: string, size: number) => Array.from(s).reduce((w, ch) => w + (/[⺀-￿]/.test(ch) ? size : size * 0.6), 0);

const Background: React.FC<{bg: string | null}> = ({bg}) => {
  const frame = useCurrentFrame();
  const {durationInFrames} = useVideoConfig();
  if (!bg) return <AbsoluteFill style={{backgroundColor: '#000'}} />;
  return (
    <AbsoluteFill style={{backgroundColor: '#000', overflow: 'hidden'}}>
      <Img src={staticFile(bg)} style={{width: '100%', height: '100%', objectFit: 'cover', objectPosition: '50% 20%',
        filter: 'blur(22px) brightness(0.42)', scale: interpolate(frame, [0, durationInFrames], [1.12, 1.08])}} />
    </AbsoluteFill>
  );
};

const Compare: React.FC<{items: CompareItem[]; highlight?: string; font: string; top: number}> = ({items, highlight, font, top}) => {
  const frame = useCurrentFrame() + PRE;
  const hi = highlight && items.some((i) => i.label === highlight) ? highlight : items[0].label;
  const max = Math.max(...items.map((i) => i.num), 1e-9);
  const rowH = Math.min(118, (PANEL.h - top - 40) / items.length);
  const y0 = top + Math.max(0, (PANEL.h - top - 40 - rowH * items.length) / 2);      // 行数少时整块垂直居中，不挤在上半边
  const labelW = Math.min(520, Math.max(...items.map((i) => textW(i.label, 40))) + 12);
  const valueW = Math.max(...items.map((i) => textW(i.value, 52))) + 28;
  const barMax = PANEL.w - 56 - 48 - labelW - 28 - valueW;
  return (
    <>
      {items.map((it, i) => {
        const p = ease(frame, 6 + i * 4, 30 + i * 4), on = it.label === hi;
        const w = Math.max(6, (it.num / max) * barMax * p);
        const y = y0 + i * rowH + (rowH - 64) / 2;
        return (
          <React.Fragment key={i}>
            <div style={{position: 'absolute', left: 56, top: y, width: labelW, height: 64, display: 'flex', alignItems: 'center', justifyContent: 'flex-end',
              fontFamily: font, fontWeight: on ? 900 : 700, fontSize: 40, color: on ? WHITE : TEXT, whiteSpace: 'nowrap', opacity: ease(frame, 2 + i * 4, 16 + i * 4)}}>{it.label}</div>
            <div style={{position: 'absolute', left: 56 + labelW + 28, top: y + 6, width: w, height: 52, backgroundColor: on ? WHITE : GREY}} />
            <div style={{position: 'absolute', left: 56 + labelW + 28 + w + 22, top: y, height: 64, display: 'flex', alignItems: 'center',
              fontFamily: font, fontWeight: 800, fontSize: 52, color: on ? WHITE : TEXT, whiteSpace: 'nowrap', opacity: ease(frame, 14 + i * 4, 30 + i * 4)}}>{it.value}</div>
          </React.Fragment>
        );
      })}
    </>
  );
};

const Timeline: React.FC<{items: TimelineItem[]; font: string; top: number}> = ({items, font, top}) => {
  const frame = useCurrentFrame() + PRE;
  const n = items.length, padX = 200;
  const step = n > 1 ? (PANEL.w - padX * 2) / (n - 1) : 0;
  const cy = top + (PANEL.h - top - 30) / 2;
  const lineEnd = 22 + n * 9;
  const lp = interpolate(frame, [4, lineEnd], [0, 1], clamp);
  const cardW = Math.min(400, Math.max(260, step * 1.7 || 400));
  return (
    <>
      <div style={{position: 'absolute', left: 56, top: cy - 1.5, width: PANEL.w - 112, height: 3, backgroundColor: DIM, opacity: 0.6}} />
      <div style={{position: 'absolute', left: 56, top: cy - 1.5, width: (PANEL.w - 112) * lp, height: 3, backgroundColor: WHITE}} />
      {items.map((it, i) => {
        const x = n > 1 ? padX + i * step : PANEL.w / 2;
        const at = 4 + ((x - 56) / (PANEL.w - 112)) * (lineEnd - 4);
        const p = ease(frame, at, at + 14), up = i % 2 === 0;
        return (
          <React.Fragment key={i}>
            <div style={{position: 'absolute', left: x - 11, top: cy - 11, width: 22, height: 22, borderRadius: 11, backgroundColor: '#000',
              border: `4px solid ${WHITE}`, boxSizing: 'border-box', scale: p, opacity: p}} />
            <div style={{position: 'absolute', left: x - 1, top: up ? cy - 11 - 40 * p : cy + 11, width: 2, height: 40 * p, backgroundColor: WHITE, opacity: 0.8}} />
            <div style={{position: 'absolute', left: x - cardW / 2, width: cardW, textAlign: 'center', opacity: p,
              ...(up ? {bottom: PANEL.h - (cy - 60) + (1 - p) * 12} : {top: cy + 60 + (1 - p) * 12})}}>
              <div style={{fontFamily: font, fontWeight: 900, fontSize: 46, color: WHITE, lineHeight: 1.2, whiteSpace: 'nowrap'}}>{it.date}</div>
              <div style={{fontFamily: font, fontWeight: 700, fontSize: 32, color: TEXT, lineHeight: 1.35, marginTop: 6}}>{it.label}</div>
            </div>
          </React.Fragment>
        );
      })}
    </>
  );
};

const quad = (p0: number[], c: number[], p1: number[], t: number) => [
  (1 - t) * (1 - t) * p0[0] + 2 * (1 - t) * t * c[0] + t * t * p1[0],
  (1 - t) * (1 - t) * p0[1] + 2 * (1 - t) * t * c[1] + t * t * p1[1]];

const Graph: React.FC<{nodes: string[]; edges: Edge[]; font: string; top: number}> = ({nodes, edges, font, top}) => {
  const frame = useCurrentFrame() + PRE;
  const W = PANEL.w, H = PANEL.h - top;
  const cx = W / 2, cy = H / 2, n = nodes.length;
  // 节点位置：2 个左右排，更多的排在一个椭圆上（第一个在正上方）
  const pos: Record<string, {x: number; y: number; w: number; h: number}> = {};
  nodes.forEach((name, i) => {
    const w = Math.max(150, textW(name, 38) + 56), h = 84;
    if (n === 2) pos[name] = {x: cx + (i ? 1 : -1) * W * 0.3, y: cy, w, h};
    else {
      const a = -Math.PI / 2 + (i / n) * Math.PI * 2;
      pos[name] = {x: cx + Math.cos(a) * W * 0.34, y: cy + Math.sin(a) * (H / 2 - 62), w, h};
    }
  });
  // 线从节点边框出发（按方向取矩形边界），成对的反向线自动分开弯
  const border = (b: {x: number; y: number; w: number; h: number}, ux: number, uy: number, pad: number) => {
    const k = Math.min((b.w / 2 + pad) / Math.max(Math.abs(ux), 1e-6), (b.h / 2 + pad) / Math.max(Math.abs(uy), 1e-6));
    return [b.x + ux * k, b.y + uy * k];
  };
  const gap = Math.min(16, 60 / Math.max(edges.length, 1));
  const placed: {x: number; y: number; w: number; h: number}[] = [];
  const geo = edges.map((e) => {
    const a = pos[e.from], b = pos[e.to];
    const dx = b.x - a.x, dy = b.y - a.y, len = Math.hypot(dx, dy) || 1, ux = dx / len, uy = dy / len;
    const p0 = border(a, ux, uy, 10), p1 = border(b, -ux, -uy, 22);
    const c = [(p0[0] + p1[0]) / 2 - uy * len * 0.14, (p0[1] + p1[1]) / 2 + ux * len * 0.14];
    let box: {x: number; y: number; w: number; h: number} | null = null;
    if (e.label) {
      const w = textW(e.label, 30) + 32, h = 50;
      const hit = (r: {x: number; y: number; w: number; h: number}) =>
        placed.some((o) => r.x < o.x + o.w + 8 && o.x < r.x + r.w + 8 && r.y < o.y + o.h + 8 && o.y < r.y + r.h + 8)
        || Object.values(pos).some((q) => r.x < q.x + q.w / 2 + 8 && q.x - q.w / 2 - 8 < r.x + r.w && r.y < q.y + q.h / 2 + 8 && q.y - q.h / 2 - 8 < r.y + r.h);
      for (const t of [0.5, 0.62, 0.38, 0.72, 0.28]) {            // 标签沿线找一个不压别的标签和节点的位置
        const m = quad(p0, c, p1, t), cand = {x: m[0] - w / 2, y: m[1] - h / 2, w, h};
        if (!box) box = cand;
        if (!hit(cand)) { box = cand; break; }
      }
      placed.push(box!);
    }
    return {p0, p1, c, box};
  });
  return (
    <div style={{position: 'absolute', left: 0, top, width: W, height: H}}>
      <svg width={W} height={H} style={{position: 'absolute', left: 0, top: 0, overflow: 'visible'}}>
        {edges.map((e, i) => {
          const g = geo[i], at = 16 + i * gap, p = ease(frame, at, at + 18);
          if (p <= 0) return null;
          const pts: number[][] = [];
          for (let s = 0; s <= 24; s++) pts.push(quad(g.p0, g.c, g.p1, (s / 24) * p));
          const tip = pts[pts.length - 1], prev = pts[pts.length - 2];
          const ang = (Math.atan2(tip[1] - prev[1], tip[0] - prev[0]) * 180) / Math.PI;
          return (
            <g key={i}>
              <path d={'M' + pts.map((q) => q.join(',')).join('L')} fill="none" stroke={WHITE} strokeWidth={3.5} strokeLinecap="round" opacity={0.9} />
              <path d="M0,0 L-18,-9 L-18,9 Z" fill={WHITE} transform={`translate(${tip[0]},${tip[1]}) rotate(${ang})`} />
            </g>
          );
        })}
      </svg>
      {edges.map((e, i) => {
        const g = geo[i];
        if (!g.box || !e.label) return null;
        const at = 16 + i * gap + 12, p = ease(frame, at, at + 14);
        return (
          <div key={i} style={{position: 'absolute', left: g.box.x, top: g.box.y + (1 - p) * 8, width: g.box.w, height: g.box.h, opacity: p,
            backgroundColor: '#000', border: `1.5px solid ${GREY}`, boxSizing: 'border-box', display: 'flex', alignItems: 'center', justifyContent: 'center',
            fontFamily: font, fontWeight: 700, fontSize: 30, color: WHITE, whiteSpace: 'nowrap'}}>{e.label}</div>
        );
      })}
      {nodes.map((name, i) => {
        const q = pos[name], p = ease(frame, 2 + i * 3, 16 + i * 3);
        return (
          <div key={name} style={{position: 'absolute', left: q.x - q.w / 2, top: q.y - q.h / 2, width: q.w, height: q.h, opacity: p, scale: 0.9 + 0.1 * p,
            backgroundColor: i === 0 ? WHITE : '#111', border: `2.5px solid ${WHITE}`, boxSizing: 'border-box', borderRadius: 10,
            display: 'flex', alignItems: 'center', justifyContent: 'center',
            fontFamily: font, fontWeight: 900, fontSize: 38, color: i === 0 ? '#000' : WHITE, whiteSpace: 'nowrap'}}>{name}</div>
        );
      })}
    </div>
  );
};

export const NewsChart: React.FC<NewsChartProps> = ({type, title, items, highlight, nodes, edges, bg, font, width}) => {
  const frame = useCurrentFrame() + PRE;
  const k = (width || CHART_W) / CHART_W;
  const f = font || 'Noto Sans CJK SC, PingFang SC, sans-serif';
  const top = title ? 150 : 40;
  const pin = ease(frame, 0, 12);
  return (
    <AbsoluteFill>
      <Background bg={bg} />
      <div style={{position: 'absolute', left: 0, top: 0, width: CHART_W, height: CHART_H, transformOrigin: '0 0', scale: String(k)}}>
      <div style={{position: 'absolute', left: PANEL.x, top: PANEL.y, width: PANEL.w, height: PANEL.h, backgroundColor: 'rgba(0,0,0,0.68)',
        borderLeft: `8px solid ${WHITE}`, borderRadius: 6, boxSizing: 'border-box', opacity: pin, translate: `${(1 - pin) * -32}px 0px`}}>
        {title ? (
          <div style={{position: 'absolute', left: 56, top: 44, right: 56, fontFamily: f, fontWeight: 900, fontSize: 54, lineHeight: 1.2, color: WHITE,
            whiteSpace: 'nowrap', overflow: 'hidden', opacity: ease(frame, 2, 16)}}>{title}</div>
        ) : null}
        {type === 'compare' ? <Compare items={(items || []) as CompareItem[]} highlight={highlight} font={f} top={top} />
          : type === 'timeline' ? <Timeline items={(items || []) as TimelineItem[]} font={f} top={top} />
          : <Graph nodes={nodes || []} edges={edges || []} font={f} top={top} />}
      </div>
      </div>
    </AbsoluteFill>
  );
};
