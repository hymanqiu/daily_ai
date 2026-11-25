// 财经视频主合成：分镜表（storyboard）→ 逐场景拼积木。镜头之间一律硬切，入场动效由积木自己负责（无震屏、无闪白）。
import React from 'react';
import {AbsoluteFill, Audio, Sequence, Series, interpolate, staticFile, useCurrentFrame, useVideoConfig} from 'remotion';
import {C, FPS, clamp} from './theme';
import {ensureFonts} from './fonts';
import {Backdrop, Captions, Chrome, Header, SourceTag} from './primitives';
import {BlockName, Scene, Storyboard} from './types';
import {BigNumber, FootageCard, Outro, PointsCard, QuoteCard, TitleCard} from './blocks/text';
import {BarCompare, BarRace, LineChart} from './blocks/charts';
import {MoneyFlow, RelationGraph, Timeline} from './blocks/network';
import {GlobeZoom} from './blocks/globe';

/** 积木注册表：加新积木 = 写组件 + 在这里登记一行 + 在 scripts/fin_video.py 的 BLOCKS 里登记规则。 */
export const BLOCKS: Record<BlockName, {component: React.FC<any>; header: boolean; fullBleed?: boolean}> = {
  title: {component: TitleCard, header: false},
  bigNumber: {component: BigNumber, header: false},
  lineChart: {component: LineChart, header: true},
  barRace: {component: BarRace, header: true},
  barCompare: {component: BarCompare, header: true},
  relationGraph: {component: RelationGraph, header: true},
  moneyFlow: {component: MoneyFlow, header: true},
  globeZoom: {component: GlobeZoom, header: true},
  timeline: {component: Timeline, header: true},
  quote: {component: QuoteCard, header: false},
  footage: {component: FootageCard, header: false, fullBleed: true},
  outro: {component: Outro, header: false},
  points: {component: PointsCard, header: false},
};

/** 场景内容相对切点提前起跑的帧数（见 SceneView） */
export const PRE_ROLL = 10;     // 6 → 10（2026-11-25）：两行标题、柱状图在第 6 帧时内容还太少，线上质检报了 3 处切镜空帧

export const sceneFrames = (s: Scene) => Math.max(1, Math.round(s.dur * FPS));
export const totalFrames = (sb: Storyboard) => sb.scenes.reduce((n, s) => n + sceneFrames(s), 0);

const SceneView: React.FC<{scene: Scene}> = ({scene}) => {
  const durFrames = sceneFrames(scene);
  const def = BLOCKS[scene.block];
  if (!def) throw new Error(`未知积木：${scene.block}（场景 ${scene.id}）`);
  const Block = def.component;
  const frame = useCurrentFrame();
  return (
    <AbsoluteFill style={{background: C.bg}}>
      <Backdrop footage={scene.footage} full={def.fullBleed} durFrames={durFrames} />
      {/* 整块积木全程缓慢推近 2%：入场动画走完之后画面也不会完全静止（质检的「画面静止」项） */}
      {/* 内容提前 PRE_ROLL 帧起跑：硬切进来的第一帧，入场已经走完大半（切在动作上），而不是切到空画面再淡入 */}
      <Sequence from={-PRE_ROLL} durationInFrames={durFrames + PRE_ROLL}>
        <AbsoluteFill style={{transform: `scale(${1 + 0.02 * (frame / durFrames)})`, transformOrigin: '50% 46%'}}>
          <Block {...scene.props} durFrames={durFrames} hasFootage={!!scene.footage?.src} />
        </AbsoluteFill>
        <Header kicker={scene.kicker} title={def.header ? scene.props.title : undefined} sub={def.header ? scene.props.sub : undefined} />
        <SourceTag source={scene.source} credit={scene.footage?.credit} />
      </Sequence>
      <Captions cues={scene.cues} />
    </AbsoluteFill>
  );
};

export type FinVideoProps = {storyboard: Storyboard};

export const FinVideo: React.FC<FinVideoProps> = ({storyboard}) => {
  const frame = useCurrentFrame();
  const {durationInFrames} = useVideoConfig();
  ensureFonts(JSON.stringify(storyboard));
  const a = storyboard.audio || {};
  const vol = a.bgmVolume ?? 0.1;
  return (
    <AbsoluteFill style={{background: C.bg}}>
      <Series>
        {storyboard.scenes.map((s) => (
          <Series.Sequence key={s.id} durationInFrames={sceneFrames(s)}>
            <SceneView scene={s} />
          </Series.Sequence>
        ))}
      </Series>
      <Chrome progress={frame / Math.max(1, durationInFrames - 1)} brand={storyboard.meta.brand} />
      {a.narration ? <Audio src={staticFile(a.narration)} /> : null}
      {a.bgm ? (
        <Audio src={staticFile(a.bgm)} loop
          volume={(f) => vol * interpolate(f, [0, 30, durationInFrames - 60, durationInFrames - 1], [0, 1, 1, 0], clamp)} />
      ) : null}
    </AbsoluteFill>
  );
};
