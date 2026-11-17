// globeZoom：镜头从地球平滑推到城市（可选从 A 地飞到 B 地并画出航线）。
// 地图数据 = world-atlas（Natural Earth，公有领域），d3-geo 正射投影逐帧计算，放大后边缘仍是矢量、不糊。
import React, {useMemo} from 'react';
import {AbsoluteFill, useCurrentFrame} from 'remotion';
import {geoGraticule10, geoInterpolate, geoOrthographic, geoPath} from 'd3-geo';
import {feature, mesh} from 'topojson-client';
import world from 'world-atlas/countries-50m.json';
import {C, F, H, SAFE, W, ease, easeIO, lerp, rgba} from '../theme';
import {BlockProps} from '../types';

type Place = {name: string; lon: number; lat: number; label?: string};

const topo = world as any;
const LAND = feature(topo, topo.objects.land);
const BORDERS = mesh(topo, topo.objects.countries, (a: any, b: any) => a !== b);
const COUNTRIES = (feature(topo, topo.objects.countries) as any).features as any[];
const GRATICULE = geoGraticule10();

const coord = (p: Place) => `${Math.abs(p.lat).toFixed(2)}°${p.lat >= 0 ? 'N' : 'S'}  ${Math.abs(p.lon).toFixed(2)}°${p.lon >= 0 ? 'E' : 'W'}`;

// borders / country 默认关：底图是 Natural Earth，它的国界画法和中国标准地图不一致（藏南、阿克赛钦、台湾、南海等），
// 在国内平台发布带这套国界的地图有「问题地图」风险。默认只画陆地轮廓；确认发布地区后才打开。
export const GlobeZoom: React.FC<BlockProps<{to: Place; from?: Place; zoom?: number; country?: string; borders?: boolean}>> = ({to, from, zoom = 5.5, country, borders = false, durFrames: D}) => {
  const frame = useCurrentFrame();
  const cx = W / 2, cy = 560, R0 = 330;
  const travel = from ? easeIO(frame, D * 0.1, D * 0.6) : easeIO(frame, D * 0.06, D * 0.66);
  const zin = from ? easeIO(frame, D * 0.42, D * 0.76) : easeIO(frame, D * 0.14, D * 0.72);
  const settle = from ? D * 0.76 : D * 0.72;
  const drift = 1 + 0.05 * Math.max(0, (frame - settle) / Math.max(1, D - settle));
  const R = R0 * lerp(1, zoom, zin) * drift;
  const center = useMemo(() => (from ? geoInterpolate([from.lon, from.lat], [to.lon, to.lat]) : null), [from, to]);
  const [lon, lat] = center ? center(travel) : [to.lon - 75 * (1 - travel) - frame * 0.05 * (1 - travel), to.lat * travel + 12 * (1 - travel)];

  const projection = geoOrthographic().translate([cx, cy]).scale(R).rotate([-lon, -lat, 0]).clipAngle(90).precision(0.4);
  const path = geoPath(projection);
  const target = borders && country ? COUNTRIES.find((f) => f.properties?.name === country) : null;
  const route = center ? {type: 'LineString' as const, coordinates: Array.from({length: 65}, (_, i) => center((i / 64) * travel))} : null;
  const pt = projection([to.lon, to.lat]) || [cx, cy];
  const pf = from ? projection([from.lon, from.lat]) : null;
  const fromVisible = from ? geoPath(projection)({type: 'Point', coordinates: [from.lon, from.lat]}) !== null : false;
  const mo = ease(frame, settle - 14, settle + 6);            // 目的地标记
  const ring = (off: number) => ((frame + off) % 48) / 48;

  return (
    <AbsoluteFill>
      <svg width={W} height={H} viewBox={`0 0 ${W} ${H}`} style={{position: 'absolute', left: 0, top: 0}}>
        <defs>
          <radialGradient id="gl-sphere" cx="38%" cy="32%" r="80%">
            <stop offset="0%" stopColor={C.sphere} /><stop offset="100%" stopColor={C.sphereLo} />
          </radialGradient>
          <radialGradient id="gl-halo" cx="50%" cy="50%" r="50%">
            <stop offset="80%" stopColor={C.gold} stopOpacity={0} /><stop offset="90%" stopColor={C.gold} stopOpacity={0.2} />
            <stop offset="100%" stopColor={C.gold} stopOpacity={0} />
          </radialGradient>
        </defs>
        <g opacity={ease(frame, 0, 18)}>
          <circle cx={cx} cy={cy} r={R * 1.12} fill="url(#gl-halo)" />
          <circle cx={cx} cy={cy} r={R} fill="url(#gl-sphere)" stroke={C.gold} strokeOpacity={0.5} strokeWidth={1.5} />
          <path d={path(GRATICULE) || ''} fill="none" stroke={C.gold} strokeOpacity={0.09} strokeWidth={1} />
          <path d={path(LAND) || ''} fill={C.land} stroke={C.gold} strokeOpacity={0.55} strokeWidth={1.1} />
          {borders ? <path d={path(BORDERS) || ''} fill="none" stroke={C.mute} strokeOpacity={0.28} strokeWidth={0.8} /> : null}
          {target ? <path d={path(target) || ''} fill={C.gold} fillOpacity={0.22 * zin} stroke={C.gold} strokeWidth={1.6} strokeOpacity={zin} /> : null}
          {route ? <path d={path(route) || ''} fill="none" stroke={C.gold} strokeWidth={3.5} strokeLinecap="round" strokeDasharray="2 12" /> : null}
          {pf && fromVisible ? (
            <g opacity={1 - zin}>
              <circle cx={pf[0]} cy={pf[1]} r={7} fill={C.text} />
              <text x={pf[0] + 16} y={pf[1] - 14} fontFamily={F.sans} fontWeight={700} fontSize={28} fill={C.text}
                style={{paintOrder: 'stroke', stroke: C.bg, strokeWidth: 6}}>{from!.name}</text>
            </g>
          ) : null}
          <g opacity={mo}>
            {[0, 24].map((off) => (
              <circle key={off} cx={pt[0]} cy={pt[1]} r={12 + ring(off) * 58} fill="none" stroke={C.gold} strokeWidth={2.5} opacity={(1 - ring(off)) * 0.8} />
            ))}
            <circle cx={pt[0]} cy={pt[1]} r={11} fill={C.gold} stroke={C.bg} strokeWidth={3} />
            <line x1={pt[0] + 14} y1={pt[1] - 14} x2={pt[0] + 14 + 86 * mo} y2={pt[1] - 14 - 86 * mo} stroke={C.gold} strokeWidth={2} />
          </g>
        </g>
      </svg>
      {/* 顶部压暗，标题压在地图上也清楚 */}
      <AbsoluteFill style={{background: `linear-gradient(180deg, ${rgba(C.bg, 0.85)} 0%, ${rgba(C.bg, 0)} 30%, ${rgba(C.bg, 0)} 70%, ${rgba(C.bg, 0.8)} 100%)`}} />
      <div style={{position: 'absolute', left: Math.min(pt[0] + 104, W - SAFE.x - 520), top: Math.max(250, pt[1] - 230), opacity: mo,
        transform: `translateY(${(1 - mo) * 16}px)`, borderLeft: `4px solid ${C.gold}`, paddingLeft: 22, background: `linear-gradient(90deg, ${rgba(C.bg, 0.82)}, ${rgba(C.bg, 0)})`,
        paddingTop: 10, paddingBottom: 12, paddingRight: 60}}>
        <div style={{fontFamily: F.serif, fontWeight: 900, fontSize: 64, color: C.text, lineHeight: 1.2}}>{to.name}</div>
        {to.label ? <div style={{fontFamily: F.sans, fontWeight: 500, fontSize: 30, color: C.text, opacity: 0.85, marginTop: 4}}>{to.label}</div> : null}
        <div style={{fontFamily: F.num, fontWeight: 500, fontSize: 24, color: C.gold, letterSpacing: 3, marginTop: 8}}>{coord(to)}</div>
      </div>
    </AbsoluteFill>
  );
};
