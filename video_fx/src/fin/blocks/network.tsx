// 关系类积木：relationGraph（人物 / 公司关系网）/ moneyFlow（资金流向，桑基）/ timeline（时间线）
import React, {useMemo} from 'react';
import {useCurrentFrame} from 'remotion';
import {C, CONTENT, F, STAGGER, ease, easeIO, fmt, lin} from '../theme';
import {Stage, textW} from '../primitives';
import {BlockProps} from '../types';

type Tone = 'gold' | 'red' | 'grey';
const toneColor = (t?: Tone) => (t === 'red' ? C.red : t === 'grey' ? C.greyHi : C.gold);

// ───────────────────────── relationGraph ─────────────────────────
type GNode = {id: string; label: string; sub?: string; x?: number; y?: number; role?: 'core' | 'normal'};
// pre: 上一个场景已经讲过的线——开场就在、压暗、不带标签（同一张网分两个场景讲时用）
type GEdge = {from: string; to: string; label?: string; amount?: string; tone?: Tone; curve?: number; dashed?: boolean; pre?: boolean};

const quad = (p0: number[], c: number[], p1: number[], t: number) => [
  (1 - t) * (1 - t) * p0[0] + 2 * (1 - t) * t * c[0] + t * t * p1[0],
  (1 - t) * (1 - t) * p0[1] + 2 * (1 - t) * t * c[1] + t * t * p1[1],
];

export const RelationGraph: React.FC<BlockProps<{nodes: GNode[]; edges: GEdge[]}>> = ({nodes, edges, durFrames}) => {
  const frame = useCurrentFrame();
  const {w, h} = CONTENT;
  const layout = useMemo(() => {
    const core = nodes.find((n) => n.role === 'core');
    const ring = nodes.filter((n) => n !== core);
    const pos: Record<string, {x: number; y: number; r: number; n: GNode}> = {};
    nodes.forEach((n) => {
      const r = n.role === 'core' ? 98 : 76;
      if (n.x !== undefined && n.y !== undefined) pos[n.id] = {x: n.x * w, y: n.y * h, r, n};
      else if (n === core) pos[n.id] = {x: w / 2, y: h / 2, r, n};
      else {
        const i = ring.indexOf(n), a = -Math.PI / 2 + (i / ring.length) * Math.PI * 2;
        pos[n.id] = {x: w / 2 + Math.cos(a) * w * 0.36, y: h / 2 + Math.sin(a) * h * 0.38, r, n};
      }
    });
    return pos;
  }, [nodes, w, h]);

  // 每条线的几何 + 标签位置：标签沿线依次试几个位置，挑第一个不压已放标签、不压节点的
  const geo = useMemo(() => {
    const placed: {x: number; y: number; w: number; h: number}[] = [];
    const hit = (b: {x: number; y: number; w: number; h: number}) =>
      placed.some((o) => b.x < o.x + o.w + 10 && o.x < b.x + b.w + 10 && b.y < o.y + o.h + 10 && o.y < b.y + b.h + 10)
      || Object.values(layout).some((q) => {
        const dx = Math.max(b.x - q.x, 0, q.x - (b.x + b.w)), dy = Math.max(b.y - q.y, 0, q.y - (b.y + b.h));
        return Math.hypot(dx, dy) < q.r + 8;
      });
    return edges.map((e) => {
      const a = layout[e.from], b = layout[e.to];
      if (!a || !b) return null;
      const dx = b.x - a.x, dy = b.y - a.y, len = Math.hypot(dx, dy) || 1;
      const ux = dx / len, uy = dy / len, nx = -uy, ny = ux;
      const bend = (e.curve ?? 0.16) * len;
      const p0 = [a.x + ux * (a.r + 8), a.y + uy * (a.r + 8)];
      const p1 = [b.x - ux * (b.r + 20), b.y - uy * (b.r + 20)];
      const c = [(p0[0] + p1[0]) / 2 + nx * bend, (p0[1] + p1[1]) / 2 + ny * bend];
      const amountW = e.amount ? textW(e.amount, 30) : 0, labelW = e.label ? textW(e.label, 24) : 0;
      const boxW = Math.max(amountW, labelW) + 28, boxH = (e.amount ? 38 : 0) + (e.label ? 32 : 0) + 12;
      let box = {x: 0, y: 0, w: boxW, h: boxH};
      if ((e.amount || e.label) && !e.pre) {
        const tries = [0.5, 0.62, 0.38, 0.72, 0.28, 0.82, 0.18];
        let best: typeof box | null = null;
        for (const t of tries) {
          const m = quad(p0, c, p1, t);
          const cand = {x: m[0] - boxW / 2, y: m[1] - boxH / 2, w: boxW, h: boxH};
          if (!best) best = cand;
          if (!hit(cand)) { best = cand; break; }
        }
        box = best!;
        placed.push(box);
      }
      return {p0, p1, c, box};
    });
  }, [edges, layout]);

  const e0 = 22;
  const fresh = edges.filter((e) => !e.pre);
  const gap = Math.min(24, (durFrames * 0.72 - e0) / Math.max(1, fresh.length));
  const drawLen = Math.max(12, Math.min(18, gap));
  const zoom = 1 + 0.03 * (frame / Math.max(1, durFrames));

  return (
    <Stage {...CONTENT} overflow>
      <g transform={`translate(${w / 2},${h / 2}) scale(${zoom}) translate(${-w / 2},${-h / 2})`}>
        {edges.map((e, i) => {
          const g = geo[i];
          if (!g) return null;
          const {p0, p1, c, box} = g;
          const at = e.pre ? -100 : e0 + fresh.indexOf(e) * gap;
          const p = e.pre ? 1 : easeIO(frame, at, at + drawLen);
          if (p <= 0) return null;
          const seg = 28, pts: number[][] = [];
          for (let s = 0; s <= seg; s++) pts.push(quad(p0, c, p1, (s / seg) * p));
          const tip = pts[pts.length - 1], prev = pts[pts.length - 2];
          const ang = (Math.atan2(tip[1] - prev[1], tip[0] - prev[0]) * 180) / Math.PI;
          const col = toneColor(e.tone);
          const lo = ease(frame, at + drawLen - 4, at + drawLen + 12);
          const boxW = box.w, boxH = box.h, lx = box.x, ly = box.y;
          return (
            <g key={i} opacity={e.pre ? 0.38 : 1}>
              <path d={'M' + pts.map((q) => q.join(',')).join('L')} fill="none" stroke={col} strokeWidth={e.tone === 'grey' ? 2.5 : 4}
                strokeDasharray={e.dashed ? '10 9' : undefined} strokeLinecap="round" opacity={0.92} />
              <path d="M0,0 L-18,-9 L-18,9 Z" fill={col} transform={`translate(${tip[0]},${tip[1]}) rotate(${ang})`} opacity={p > 0.12 ? 1 : 0} />
              {/* 钱在路上：线画完后有光点沿着方向流动 */}
              {p >= 1 && !e.pre ? [0, 0.5].map((off) => {
                const t = (((frame - at) / 54 + off) % 1 + 1) % 1, q = quad(p0, c, p1, t);
                return <circle key={off} cx={q[0]} cy={q[1]} r={5} fill={C.white} opacity={0.85 * Math.sin(t * Math.PI)} />;
              }) : null}
              {(e.amount || e.label) && !e.pre ? (
                <g transform={`translate(${lx},${ly + (1 - lo) * 8})`} opacity={lo}>
                  <rect width={boxW} height={boxH} fill={C.bg} stroke={col} strokeWidth={1.5} opacity={0.96} />
                  {e.amount ? <text x={boxW / 2} y={36} textAnchor="middle" fontFamily={F.num} fontWeight={600} fontSize={30} fill={col}>{e.amount}</text> : null}
                  {e.label ? <text x={boxW / 2} y={(e.amount ? 38 : 0) + 30} textAnchor="middle" fontFamily={F.sans} fontWeight={500} fontSize={24} fill={C.text}>{e.label}</text> : null}
                </g>
              ) : null}
            </g>
          );
        })}
        {nodes.map((n, i) => {
          const q = layout[n.id], at = i * STAGGER;
          const s = ease(frame, at, at + 18), core = n.role === 'core';
          const fs = n.label.length > 5 ? 26 : n.label.length > 3 ? 30 : 36;
          return (
            <g key={n.id} transform={`translate(${q.x},${q.y}) scale(${0.7 + 0.3 * s})`} opacity={s}>
              {core ? <circle r={q.r + 16} fill="none" stroke={C.gold} strokeWidth={1.5} opacity={0.35 + 0.2 * Math.sin(frame / 14)} /> : null}
              <circle r={q.r} fill={core ? C.gold : C.panel} stroke={core ? C.goldHi : C.gold} strokeWidth={core ? 0 : 2.5} />
              <text y={n.sub ? -2 : fs * 0.36} textAnchor="middle" fontFamily={F.sans} fontWeight={900} fontSize={core ? fs + 4 : fs} fill={core ? C.bg : C.text}>{n.label}</text>
              {n.sub ? <text y={30} textAnchor="middle" fontFamily={F.sans} fontWeight={500} fontSize={24} fill={core ? C.onGold : C.mute}>{n.sub}</text> : null}
            </g>
          );
        })}
      </g>
    </Stage>
  );
};

// ───────────────────────── moneyFlow ─────────────────────────
type FNode = {id: string; label: string; col: number; tone?: Tone};
type FLink = {from: string; to: string; value: number};

export const MoneyFlow: React.FC<BlockProps<{nodes: FNode[]; links: FLink[]; decimals?: number; prefix?: string; suffix?: string}>> =
  ({nodes, links, decimals = 0, prefix = '', suffix = '', durFrames}) => {
    const frame = useCurrentFrame();
    const {w, h} = CONTENT;
    const L = useMemo(() => {
      const padL = 250, padR = 300, nodeW = 20, gap = 34;
      const cols = Math.max(...nodes.map((n) => n.col)) + 1;
      const val: Record<string, number> = {};
      nodes.forEach((n) => {
        const inn = links.filter((l) => l.to === n.id).reduce((s, l) => s + l.value, 0);
        const out = links.filter((l) => l.from === n.id).reduce((s, l) => s + l.value, 0);
        val[n.id] = Math.max(inn, out);
      });
      const byCol = Array.from({length: cols}, (_, c) => nodes.filter((n) => n.col === c));
      const scale = Math.min(...byCol.map((ns) => (h - 40 - gap * (ns.length - 1)) / ns.reduce((s, n) => s + val[n.id], 0)));
      const box: Record<string, {x: number; y: number; h: number; n: FNode}> = {};
      byCol.forEach((ns, c) => {
        const total = ns.reduce((s, n) => s + val[n.id] * scale, 0) + gap * (ns.length - 1);
        let y = (h - total) / 2;
        const x = padL + ((w - padL - padR - nodeW) * c) / Math.max(1, cols - 1);
        ns.forEach((n) => { box[n.id] = {x, y, h: val[n.id] * scale, n}; y += val[n.id] * scale + gap; });
      });
      // 每个节点上的出 / 入丝带按对端的纵向位置排序，避免交叉
      const outOff: Record<string, number> = {}, inOff: Record<string, number> = {};
      const ribbons = [...links]
        .sort((a, b) => box[a.from].y - box[b.from].y || box[a.to].y - box[b.to].y)
        .map((l) => ({l}));
      const sortedOut = [...links].sort((a, b) => box[a.to].y - box[b.to].y);
      const sortedIn = [...links].sort((a, b) => box[a.from].y - box[b.from].y);
      const sy: Map<FLink, number> = new Map(), ty: Map<FLink, number> = new Map();
      sortedOut.forEach((l) => { sy.set(l, box[l.from].y + (outOff[l.from] || 0)); outOff[l.from] = (outOff[l.from] || 0) + l.value * scale; });
      sortedIn.forEach((l) => { ty.set(l, box[l.to].y + (inOff[l.to] || 0)); inOff[l.to] = (inOff[l.to] || 0) + l.value * scale; });
      return {box, val, scale, nodeW, cols, ribbons, sy, ty, padL, padR};
    }, [nodes, links, w, h]);

    const sweepEnd = Math.min(Math.round(durFrames * 0.62), 150);
    const sweep = easeIO(frame, 2, sweepEnd);                   // 0→1：资金从左流到右
    const sweepX = L.padL - 10 + (w - L.padL - L.padR + 40) * sweep;
    const colAt = (c: number) => (c === 0 ? 0 : 2 + (sweepEnd - 2) * (L.cols > 1 ? c / (L.cols - 1) : 0) * 0.92);

    return (
      <Stage {...CONTENT} overflow>
        <defs>
          <clipPath id="mf-clip"><rect x={0} y={-20} width={Math.max(0, sweepX)} height={h + 40} /></clipPath>
          {L.ribbons.map(({l}, i) => (
            <linearGradient key={i} id={`mf-g${i}`} x1="0" x2="1">
              <stop offset="0%" stopColor={toneColor(L.box[l.from].n.tone)} stopOpacity={0.36} />
              <stop offset="100%" stopColor={toneColor(L.box[l.to].n.tone)} stopOpacity={0.36} />
            </linearGradient>
          ))}
        </defs>
        <g clipPath="url(#mf-clip)">
          {L.ribbons.map(({l}, i) => {
            const a = L.box[l.from], b = L.box[l.to], th = l.value * L.scale;
            const x0 = a.x + L.nodeW, x1 = b.x, mx = (x0 + x1) / 2, y0 = L.sy.get(l)!, y1 = L.ty.get(l)!;
            return <path key={i} fill={`url(#mf-g${i})`}
              d={`M${x0},${y0} C${mx},${y0} ${mx},${y1} ${x1},${y1} L${x1},${y1 + th} C${mx},${y1 + th} ${mx},${y0 + th} ${x0},${y0 + th} Z`} />;
          })}
        </g>
        {nodes.map((n) => {
          const b = L.box[n.id], at = colAt(n.col), o = ease(frame, at, at + 16), col = toneColor(n.tone);
          const first = n.col === 0, last = n.col === L.cols - 1;
          const tx = first ? b.x - 18 : b.x + L.nodeW + 16, anchor = first ? 'end' : 'start';
          const v = L.val[n.id] * ease(frame, at, at + 30);
          return (
            <g key={n.id} opacity={o}>
              <rect x={b.x} y={b.y} width={L.nodeW} height={b.h * o} fill={col} />
              <g>
                {!first && !last ? (
                  <rect x={tx - 10} y={b.y + b.h / 2 - 36} width={Math.max(textW(n.label, 28), textW(prefix + fmt(L.val[n.id], decimals) + suffix, 36)) + 22}
                    height={80} fill={C.bg} opacity={0.72} />
                ) : null}
                <text x={tx} y={b.y + b.h / 2 - 4} textAnchor={anchor} fontFamily={F.sans} fontWeight={700} fontSize={28} fill={C.text}>{n.label}</text>
                <text x={tx} y={b.y + b.h / 2 + 32} textAnchor={anchor} fontFamily={F.num} fontWeight={600} fontSize={36} fill={n.tone ? col : C.goldHi}
                  style={{fontVariantNumeric: 'tabular-nums'}}>{prefix}{fmt(v, decimals)}{suffix}</text>
              </g>
            </g>
          );
        })}
      </Stage>
    );
  };

// ───────────────────────── timeline ─────────────────────────
export const Timeline: React.FC<BlockProps<{items: {date: string; label: string; sub?: string; tone?: Tone}[]}>> = ({items, durFrames}) => {
  const frame = useCurrentFrame();
  const {x, y, w, h} = CONTENT;
  const n = items.length, pad = 190, step = (w - pad * 2) / Math.max(1, n - 1);     // pad ≥ 卡片半宽：首尾卡片不伸出版心
  const lineEnd = Math.min(Math.round(durFrames * 0.66), 40 + n * 22);
  const lp = lin(frame, 1, lineEnd);
  const cy = h * 0.5, cardW = Math.min(360, pad * 2 - 20, step * 1.7);
  return (
    <>
      <Stage x={x} y={y} w={w} h={h} overflow>
        <line x1={0} x2={w} y1={cy} y2={cy} stroke={C.line} strokeWidth={2} />
        <line x1={0} x2={w * lp} y1={cy} y2={cy} stroke={C.gold} strokeWidth={3} />
        {items.map((it, i) => {
          const px = pad + i * step, at = 1 + (px / w) * (lineEnd - 1), o = ease(frame, at, at + 16), up = i % 2 === 0;
          const col = toneColor(it.tone);
          return (
            <g key={i} opacity={o}>
              <line x1={px} x2={px} y1={cy} y2={cy + (up ? -46 : 46) * o} stroke={col} strokeWidth={2} />
              <circle cx={px} cy={cy} r={11 * o} fill={C.bg} stroke={col} strokeWidth={4} />
            </g>
          );
        })}
      </Stage>
      {items.map((it, i) => {
        const px = pad + i * step, at = 1 + (px / w) * (lineEnd - 1), o = ease(frame, at + 4, at + 22), up = i % 2 === 0;
        const col = toneColor(it.tone);
        return (
          <div key={i} style={{position: 'absolute', left: x + px - cardW / 2, width: cardW, textAlign: 'center', opacity: o,
            ...(up ? {bottom: 1080 - (y + cy) + 58 - (1 - o) * 14} : {top: y + cy + 58 - (1 - o) * 14})}}>
            <div style={{fontFamily: F.num, fontWeight: 600, fontSize: 46, color: col, letterSpacing: 1}}>{it.date}</div>
            <div style={{fontFamily: F.sans, fontWeight: 700, fontSize: 30, lineHeight: 1.35, color: C.text, marginTop: 4}}>{it.label}</div>
            {it.sub ? <div style={{fontFamily: F.sans, fontWeight: 500, fontSize: 24, lineHeight: 1.4, color: C.mute, marginTop: 4}}>{it.sub}</div> : null}
          </div>
        );
      })}
    </>
  );
};
