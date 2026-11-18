import React from 'react';
import {Composition, registerRoot} from 'remotion';
import {DEFAULT_H, DEFAULT_W, Evidence, ScreenshotEvidence, ScreenshotEvidenceProps, framesFor} from './ScreenshotEvidence';
import biohub from '../public/biohub.json';
import {HOOK_H, HOOK_W, HookCard, HookCardProps, hookFrames} from './HookCard';
import {SHORT_H, SHORT_W, ShortCard, ShortCardProps, shortCardFrames} from './ShortCard';
import {CHART_H, CHART_W, NewsChart, NewsChartProps, chartFrames} from './NewsChart';

// 默认 props = 本地 demo（public/biohub.*，tools/locate_quote.py 生成）。
// 流水线里 scripts/fx_clips.py 用 --props 传入真实镜头的 evidence / durSec（fadeIn / fadeOut 恒为 false）和画幅 width / height
// （scripts/video_frame.py，2560×1440；calculateMetadata 据此定输出尺寸），并用 --public-dir 指到只放了要用截图的临时目录，
// evidence.image 就是那里的 shot_NN.png。
const demo: ScreenshotEvidenceProps = {evidence: biohub as Evidence, durSec: 7, fadeIn: true, fadeOut: true, showSource: true};

// 竖屏精修版钩子卡：scripts/build_short.py 用 --props 传 bg / number / big / durSec，--public-dir 里只放底图
const hookDemo: HookCardProps = {bg: 'biohub.png', number: '10天', big: 'Arca金融智能体', durSec: 3};

// 竖屏精修版的数字卡 / 引语卡：scripts/build_short.py 用 --props 传 kind / bg / number / labelLines / quoteLines / durSec
const shortCardDemo: ShortCardProps = {kind: 'number', bg: 'biohub.png', number: '5000人', labelLines: ['一周内下载了带后门的扩展'], durSec: 3};

// 新闻视频的图表片段：scripts/chart_clips.py 用 --props 传 type / title / items / nodes / edges / bg / durSec，--scale 放大到成片画幅
const chartDemo: NewsChartProps = {type: 'compare', title: '示意：两轮融资规模', bg: 'biohub.png', durSec: 5,
  items: [{label: '本轮', value: '50 亿美元', num: 50}, {label: '上一轮', value: '35 亿美元', num: 35}]};

const Root: React.FC = () => (
  <>
  <Composition
    id="HookCard"
    component={HookCard}
    width={HOOK_W}
    height={HOOK_H}
    fps={30}
    durationInFrames={hookFrames(hookDemo.durSec)}
    defaultProps={hookDemo}
    calculateMetadata={({props}) => ({durationInFrames: hookFrames(props.durSec)})}
  />
  <Composition
    id="ShortCard"
    component={ShortCard}
    width={SHORT_W}
    height={SHORT_H}
    fps={30}
    durationInFrames={shortCardFrames(shortCardDemo.durSec)}
    defaultProps={shortCardDemo}
    calculateMetadata={({props}) => ({durationInFrames: shortCardFrames(props.durSec)})}
  />
  <Composition
    id="NewsChart"
    component={NewsChart}
    width={CHART_W}
    height={CHART_H}
    fps={30}
    durationInFrames={chartFrames(chartDemo.durSec)}
    defaultProps={chartDemo}
    calculateMetadata={({props}) => ({durationInFrames: chartFrames(props.durSec),
                                      width: props.width || CHART_W, height: props.height || CHART_H})}
  />
  <Composition
    id="ScreenshotEvidence"
    component={ScreenshotEvidence}
    width={DEFAULT_W}
    height={DEFAULT_H}
    fps={30}
    durationInFrames={framesFor(demo.durSec)}
    defaultProps={demo}
    calculateMetadata={({props}) => ({durationInFrames: framesFor(props.durSec),
                                      width: props.width || DEFAULT_W, height: props.height || DEFAULT_H})}
  />
  </>
);

registerRoot(Root);
