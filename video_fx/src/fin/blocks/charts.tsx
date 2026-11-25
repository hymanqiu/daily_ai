// 图表类积木：lineChart（描线 + 事件标注 + 推近）/ barRace（动态赛跑）/ barCompare（柱状对比，支持双系列）
// 全部用代码逐帧算，数字就是数据本身，不经过任何视频模型。
import React, {useMemo} from 'react';
import {Easing, interpolate, useCurrentFrame} from 'remotion';
import {scaleLinear, scaleUtc} from 'd3-scale';
import {area as d3area, curveMonotoneX, line as d3line} from 'd3-shape';
import {C, CONTENT, F, STAGGER, clamp, ease, easeIO, fmt, lerp, lin} from '../theme';
import {Stage, parseT, textW} from '../primitives';
import {BlockProps} from '../types';

type Tone = 'gold' | 'red' | 'grey';
const toneColor = (t?: Tone) => (t === 'red' ? C.red : t === 'grey' ? C.greyHi : C.gold);

// ───────────────────────── lineChart ─────────────────────────
type Pt = {t: string; v: number};
export const LineChart: React.FC<BlockProps<{
  points: Pt[]; decimals?: number; prefix?: string; suffix?: string; tone?: Tone;
  markers?: {t: string; label: string; tone?: Tone}[];
  band?: {from: string; to: string; label?: string};
  focus?: {from: string; to: string};        // 描完后把横轴推近到这一段（一次画面变化）
}>> = ({points, decimals = 0, prefix = '', suffix = '', tone = 'gold', markers = [], band, focus, durFrames}) => {
  const frame = useCurrentFrame();
  const {w, h} = CONTENT;
  const m = {l: 104, r: 230, t: 64, b: 58};
  const pw = w - m.l - m.r, ph = h - m.t - m.b;
  const data = useMemo(() => points.map((p) => ({x: parseT(p.t), v: p.v, t: p.t})), [points]);
  const n = data.length;
  const col = toneColor(tone);

  // 时间：描线 → （可选）推近
  const focusAt = focus ? Math.round(durFrames * 0.6) : durFrames;
  const drawEnd = Math.max(30, Math.min(Math.round(durFrames * 0.62), focusAt - 8, 170));
  const drawP = (f: number) => interpolate(f, [10, drawEnd], [0, 1], {...clamp, easing: Easing.bezier(0.45, 0, 0.25, 1)});
  const p = drawP(frame);
  const z = focus ? easeIO(frame, focusAt, focusAt + 40) : 0;

  // 定义域：全程 ↔ 推近段
  const full: [number, number] = [data[0].x, data[n - 1].x];
  const foc: [number, number] = focus ? [parseT(focus.from), parseT(focus.to)] : full;
  const dom: [number, number] = [lerp(full[0], foc[0], z), lerp(full[1], foc[1], z)];
  const yFull = useMemo(() => scaleLinear().domain([0, Math.max(...data.map((d) => d.v))]).nice(5).domain() as [number, number], [data]);
  const yFoc = useMemo(() => {
    const vs = data.filter((d) => d.x >= foc[0] && d.x <= foc[1]).map((d) => d.v);
    if (!focus || !vs.length) return yFull;
    const lo = Math.min(...vs), hi = Math.max(...vs), pad = (hi - lo) * 0.18 || 1;
    return scaleLinear().domain([Math.max(0, lo - pad), hi + pad]).nice(5).domain() as [number, number];
  }, [data, focus, foc[0], foc[1], yFull]);
  const yDom: [number, number] = [lerp(yFull[0], yFoc[0], z), lerp(yFull[1], yFoc[1], z)];
  const sx = scaleLinear().domain(dom).range([0, pw]);
  const sy = scaleLinear().domain(yDom).range([ph, 0]);

  // 已描出的部分（最后一点在两个数据点之间插值 → 笔尖位置和读数都是真实数据）
  const idx = p * (n - 1), i0 = Math.floor(idx), fr = idx - i0;
  const head = i0 >= n - 1 ? data[n - 1] : {x: lerp(data[i0].x, data[i0 + 1].x, fr), v: lerp(data[i0].v, data[i0 + 1].v, fr), t: data[i0 + 1].t};
  const shown = [...data.slice(0, i0 + 1), ...(i0 < n - 1 && fr > 0 ? [head] : [])];
  const gen = d3line<{x: number; v: number}>().x((d) => sx(d.x)).y((d) => sy(d.v));
  const agen = d3area<{x: number; v: number}>().x((d) => sx(d.x)).y0(ph).y1((d) => sy(d.v));
  if (n <= 60) { gen.curve(curveMonotoneX); agen.curve(curveMonotoneX); }

  // 笔尖经过某个时间点的帧（事件标注在那一刻出现）
  const crossFrame = (x: number) => {
    const target = (x - full[0]) / (full[1] - full[0]);
    for (let f = 10; f <= drawEnd; f++) if (drawP(f) >= target) return f;
    return drawEnd;
  };
  const marks = useMemo(() => markers.map((mk) => {
    const x = parseT(mk.t);
    let near = data[0];
    for (const d of data) if (Math.abs(d.x - x) < Math.abs(near.x - x)) near = d;
    return {...mk, x, v: near.v, at: crossFrame(x)};
  }), [markers, data, drawEnd]);

  const yTicks = sy.ticks(5);
  const xs = scaleUtc().domain(dom.map((d) => new Date(d)) as [Date, Date]).range([0, pw]);
  const spanDays = (dom[1] - dom[0]) / 864e5;
  const xTicks = xs.ticks(spanDays > 900 ? 6 : 7);
  const xLabel = (d: Date) => spanDays > 900 ? String(d.getUTCFullYear())
    : d.getUTCMonth() === 0 ? String(d.getUTCFullYear()) : `${d.getUTCFullYear()}-${String(d.getUTCMonth() + 1).padStart(2, '0')}`;
  const hx = sx(head.x), hy = sy(head.v);
  const axisO = ease(frame, 0, 18);
  const pulse = 1 + 0.5 * ((frame % 40) / 40);

  return (
    <Stage {...CONTENT} overflow>
      <defs>
        <linearGradient id="lc-area" x1="0" y1="0" x2="0" y2="1">
          <stop offset="0%" stopColor={col} stopOpacity={0.34} />
          <stop offset="100%" stopColor={col} stopOpacity={0} />
        </linearGradient>
        <clipPath id="lc-clip"><rect x={0} y={-m.t} width={pw} height={ph + m.t} /></clipPath>
      </defs>
      <g transform={`translate(${m.l},${m.t})`}>
        {/* 网格 + 纵轴 */}
        <g opacity={axisO}>
          {yTicks.map((t) => (
            <g key={t} transform={`translate(0,${sy(t)})`}>
              <line x1={0} x2={pw} stroke={C.line} strokeWidth={1.5} strokeDasharray={t === yDom[0] ? undefined : '3 9'} />
              <text x={-18} y={9} textAnchor="end" fontFamily={F.num} fontSize={26} fill={C.mute}>{prefix}{fmt(t, t % 1 ? 1 : 0)}{suffix}</text>
            </g>
          ))}
          {xTicks.map((t) => {
            const x = xs(t);
            return x < 10 || x > pw - 10 ? null : (
              <text key={+t} x={x} y={ph + 42} textAnchor="middle" fontFamily={F.num} fontSize={26} fill={C.mute}>{xLabel(t)}</text>
            );
          })}
        </g>
        <g clipPath="url(#lc-clip)">
          {/* 区间高亮 */}
          {band ? (() => {
            const x0 = sx(parseT(band.from)), x1 = sx(parseT(band.to));
            const o = ease(frame, crossFrame(parseT(band.from)), crossFrame(parseT(band.from)) + 16);
            return (
              <g opacity={o}>
                <rect x={x0} y={0} width={Math.max(0, x1 - x0)} height={ph} fill={C.red} opacity={0.13} />
                <line x1={x0} x2={x0} y1={0} y2={ph} stroke={C.red} strokeWidth={1.5} opacity={0.7} />
                <line x1={x1} x2={x1} y1={0} y2={ph} stroke={C.red} strokeWidth={1.5} opacity={0.7} />
                {band.label ? <text x={x0 + 12} y={ph - 16} fontFamily={F.sans} fontWeight={700} fontSize={24} fill={C.red}>{band.label}</text> : null}
              </g>
            );
          })() : null}
          <path d={agen(shown) || ''} fill="url(#lc-area)" />
          <path d={gen(shown) || ''} fill="none" stroke={col} strokeWidth={5} strokeLinejoin="round" strokeLinecap="round" />
          {/* 事件标注：笔尖经过时出现 */}
          {marks.map((mk, i) => {
            const x = sx(mk.x), y = sy(mk.v), ly = -36 + (i % 2) * 40, c = toneColor(mk.tone);
            // 推近之后这个时间点不在画面里了：标签跟着淡出，不夹在边缘冒充当前区间的事件
            const inView = interpolate(x, [-40, 0, pw, pw + 40], [0, 1, 1, 0], clamp);
            const o = ease(frame, mk.at, mk.at + 14) * inView;
            const tw = textW(mk.label, 25) + 28;
            const lx = Math.min(Math.max(x - tw / 2, 0), pw - tw);
            return (
              <g key={i} opacity={o}>
                <line x1={x} x2={x} y1={ly + 34} y2={y - 12} stroke={c} strokeWidth={1.5} strokeDasharray="4 6" opacity={0.8} />
                <circle cx={x} cy={y} r={7} fill={C.bg} stroke={c} strokeWidth={3} />
                <g transform={`translate(${lx},${ly + (1 - o) * 10})`}>
                  <rect width={tw} height={38} fill={C.panel} stroke={c} strokeWidth={1.5} />
                  <text x={14} y={27} fontFamily={F.sans} fontWeight={700} fontSize={25} fill={C.text}>{mk.label}</text>
                </g>
              </g>
            );
          })}
        </g>
        {/* 笔尖 + 实时读数 */}
        <g opacity={ease(frame, 8, 16)}>
          <circle cx={hx} cy={hy} r={9 * pulse + 4} fill="none" stroke={col} strokeWidth={2} opacity={0.5 * (2 - pulse)} />
          <circle cx={hx} cy={hy} r={8} fill={col} />
          <g transform={`translate(${hx + 22},${Math.max(34, hy - 8)})`}>
            <text fontFamily={F.num} fontWeight={600} fontSize={62} fill={col} style={{fontVariantNumeric: 'tabular-nums'}}>{prefix}{fmt(head.v, decimals)}{suffix}</text>
            <text y={34} fontFamily={F.num} fontSize={24} fill={C.mute}>{head.t}</text>
          </g>
        </g>
      </g>
    </Stage>
  );
};

// ───────────────────────── barRace ─────────────────────────
export const BarRace: React.FC<BlockProps<{
  frames: {t: string; values: Record<string, number>}[];
  labels?: Record<string, string>; highlight?: string; tones?: Record<string, Tone>;
  topN?: number; decimals?: number; prefix?: string; suffix?: string;
}>> = ({frames, labels = {}, highlight, tones = {}, topN = 7, decimals = 0, prefix = '', suffix = '', durFrames}) => {
  const frame = useCurrentFrame();
  const {w, h} = CONTENT;
  const K = frames.length;
  const ids = useMemo(() => Object.keys(frames[0].values), [frames]);
  const ranks = useMemo(() => frames.map((fr) => {
    const order = [...ids].sort((a, b) => (fr.values[b] ?? -Infinity) - (fr.values[a] ?? -Infinity));
    return Object.fromEntries(order.map((id, i) => [id, i]));
  }), [frames, ids]);

  const u = interpolate(frame, [14, durFrames - 30], [0, 1], {...clamp, easing: Easing.bezier(0.3, 0, 0.3, 1)});
  const k = u * (K - 1), k0 = Math.min(K - 2, Math.floor(k)), kf = k - k0;
  const sm = kf * kf * (3 - 2 * kf);                       // 名次交换用平滑插值
  const grow = ease(frame, 0, 22);                         // 切进来第一帧就有内容，不留空画面
  const rows = Math.min(topN, ids.length);
  const rowH = (h - 20) / rows, barH = Math.min(58, rowH * 0.62);
  const labelW = 250, valueW = 190, maxW = w - labelW - valueW;
  const cur = ids.map((id) => ({
    id, v: lerp(frames[k0].values[id] ?? 0, frames[k0 + 1].values[id] ?? 0, kf),
    r: lerp(ranks[k0][id], ranks[k0 + 1][id], sm),
  }));
  const vmax = Math.max(...cur.map((c) => c.v), 1e-9);
  const date = frames[Math.min(K - 1, Math.round(k))].t;

  return (
    <Stage {...CONTENT} overflow>
      <defs>
        <linearGradient id="br-gold" x1="0" x2="1"><stop offset="0%" stopColor={C.goldDeep} /><stop offset="100%" stopColor={C.goldHi} /></linearGradient>
        <linearGradient id="br-red" x1="0" x2="1"><stop offset="0%" stopColor={C.redDeep} /><stop offset="100%" stopColor={C.red} /></linearGradient>
        <linearGradient id="br-grey" x1="0" x2="1"><stop offset="0%" stopColor={C.greyLo} /><stop offset="100%" stopColor={C.greyHi} /></linearGradient>
      </defs>
      {/* 日期大字（压在最底层） */}
      <text x={w} y={h - 18} textAnchor="end" fontFamily={F.num} fontWeight={600} fontSize={170} fill={C.text} opacity={0.13 * grow}
        style={{fontVariantNumeric: 'tabular-nums'}}>{date}</text>
      <rect x={w - 520} y={h - 6} width={520} height={3} fill={C.line} />
      <rect x={w - 520} y={h - 6} width={520 * u} height={3} fill={C.gold} />
      {cur.map((c) => {
        const o = interpolate(c.r, [rows - 1, rows - 0.4], [1, 0], clamp);
        if (o <= 0) return null;
        const y = c.r * rowH + (rowH - barH) / 2;
        const tone: Tone = c.id === highlight ? 'gold' : tones[c.id] || 'grey';
        const bw = Math.max(4, (c.v / vmax) * maxW * grow);
        const hi = tone !== 'grey';
        return (
          <g key={c.id} transform={`translate(0,${y})`} opacity={o * grow}>
            <text x={labelW - 22} y={barH / 2 - 2} textAnchor="end" fontFamily={F.sans} fontWeight={hi ? 900 : 700} fontSize={34}
              fill={hi ? toneColor(tone) : C.text}>{labels[c.id] || c.id}</text>
            <text x={labelW - 22} y={barH / 2 + 28} textAnchor="end" fontFamily={F.num} fontSize={24} fill={C.dim} letterSpacing={2}>{c.id}</text>
            <rect x={labelW} y={0} width={bw} height={barH} fill={`url(#br-${tone})`} />
            <rect x={labelW + bw - 4} y={0} width={4} height={barH} fill={hi ? C.white : C.mute} opacity={hi ? 0.85 : 0.5} />
            <text x={labelW + bw + 18} y={barH / 2 + 15} fontFamily={F.num} fontWeight={600} fontSize={hi ? 48 : 40} fill={hi ? toneColor(tone) : C.text}
              style={{fontVariantNumeric: 'tabular-nums'}}>{prefix}{fmt(c.v, decimals)}{suffix}</text>
          </g>
        );
      })}
    </Stage>
  );
};

// ───────────────────────── barCompare ─────────────────────────
export const BarCompare: React.FC<BlockProps<{
  items: {label: string; value: number | null; value2?: number | null; sub?: string; tone?: Tone}[];
  series?: [string, string];                 // 双系列时的图例，如 ['2025 实际', '2026 指引']
  decimals?: number; prefix?: string; suffix?: string;
}>> = ({items, series, decimals = 0, prefix = '', suffix = '', durFrames}) => {
  const frame = useCurrentFrame();
  const {w, h} = CONTENT;
  const dual = items.some((it) => it.value2 !== undefined);
  const top = dual ? 86 : 70, bottom = 96, ph = h - top - bottom;
  const vmax = Math.max(...items.flatMap((it) => [it.value ?? 0, it.value2 ?? 0]), 1e-9);
  const slot = w / items.length;
  const bw = Math.min(dual ? 120 : 190, slot * (dual ? 0.3 : 0.5));
  const growEnd = Math.min(60, Math.round(durFrames * 0.45));

  const col = (v: number | null | undefined, x: number, at: number, tone: Tone) => {
    if (v === null || v === undefined) {
      // 查不到的数据不画柱子，如实写「未取得」
      return (
        <g opacity={ease(frame, at, at + 14)}>
          <rect x={x} y={top + ph - 120} width={bw} height={120} fill="none" stroke={C.red} strokeWidth={2} strokeDasharray="8 8" />
          <text x={x + bw / 2} y={top + ph - 52} textAnchor="middle" fontFamily={F.sans} fontWeight={700} fontSize={26} fill={C.red}>未取得</text>
        </g>
      );
    }
    const g = ease(frame, at, at + growEnd - 8);
    const bh = (v / vmax) * ph * g;
    const c = tone === 'grey' ? C.greyHi : toneColor(tone);
    return (
      <g>
        <rect x={x} y={top + ph - bh} width={bw} height={bh} fill={`url(#bc-${tone})`} />
        <rect x={x} y={top + ph - bh} width={bw} height={4} fill={tone === 'grey' ? C.mute : C.white} opacity={0.75} />
        <text x={x + bw / 2} y={top + ph - bh - 16} textAnchor="middle" fontFamily={F.num} fontWeight={600} fontSize={dual ? 40 : 54}
          fill={tone === 'grey' ? C.text : c} opacity={lin(frame, at, at + 8)} style={{fontVariantNumeric: 'tabular-nums'}}>{prefix}{fmt(v * g, decimals)}{suffix}</text>
      </g>
    );
  };

  return (
    <Stage {...CONTENT} overflow>
      <defs>
        <linearGradient id="bc-gold" x1="0" y1="0" x2="0" y2="1"><stop offset="0%" stopColor={C.goldHi} /><stop offset="100%" stopColor={C.goldDeep} /></linearGradient>
        <linearGradient id="bc-red" x1="0" y1="0" x2="0" y2="1"><stop offset="0%" stopColor={C.red} /><stop offset="100%" stopColor={C.redDeep} /></linearGradient>
        <linearGradient id="bc-grey" x1="0" y1="0" x2="0" y2="1"><stop offset="0%" stopColor={C.greyHi} /><stop offset="100%" stopColor={C.greyLo} /></linearGradient>
      </defs>
      {dual && series ? (
        <g opacity={ease(frame, 6, 22)} fontFamily={F.sans} fontWeight={500} fontSize={24} fill={C.mute}>
          <rect x={w - 430} y={6} width={22} height={22} fill="url(#bc-grey)" /><text x={w - 398} y={25}>{series[0]}</text>
          <rect x={w - 210} y={6} width={22} height={22} fill="url(#bc-gold)" /><text x={w - 178} y={25}>{series[1]}</text>
        </g>
      ) : null}
      <line x1={0} x2={w * ease(frame, 0, 24)} y1={top + ph} y2={top + ph} stroke={C.greyHi} strokeWidth={2} />
      {items.map((it, i) => {
        const cx = slot * (i + 0.5), at = i * STAGGER * 1.5;      // 从第 0 帧起长（原来第 8 帧才开始，切进来的头几帧只有一条基线）
        return (
          <g key={i}>
            {dual ? <>{col(it.value, cx - bw - 6, at, 'grey')}{col(it.value2, cx + 6, at + 6, it.tone || 'gold')}</>
              : col(it.value, cx - bw / 2, at, it.tone || 'grey')}
            <text x={cx} y={top + ph + 46} textAnchor="middle" fontFamily={F.sans} fontWeight={700} fontSize={32} fill={C.text} opacity={ease(frame, at, at + 14)}>{it.label}</text>
            {it.sub ? <text x={cx} y={top + ph + 80} textAnchor="middle" fontFamily={F.sans} fontWeight={500} fontSize={24} fill={C.mute} opacity={ease(frame, at + 4, at + 18)}>{it.sub}</text> : null}
          </g>
        );
      })}
    </Stage>
  );
};
