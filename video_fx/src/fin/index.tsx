// 财经视频的独立入口：scripts/fin_video.py render 用它（src/fin/index.tsx），和日报新闻视频的 src/index.tsx 分开打包——
// 日报那边的「原文划亮」片段不用为这里的字体、地图数据多花打包时间。
// --props 传整份分镜表、--public-dir 指到这期的工程目录（实拍 / 配音都在里面）。
import React from 'react';
import {Composition, registerRoot} from 'remotion';
import {FinVideo, FinVideoProps, totalFrames} from './FinVideo';
import {FPS, H, W} from './theme';

// 默认 props 只是 Studio 里的占位（npx remotion studio src/fin/index.tsx），数字是示意、不代表任何真实数据。
const preview: FinVideoProps = {storyboard: {
  meta: {title: '积木预览', slug: 'preview', date: '2026-01-01', brand: 'PREVIEW'},
  scenes: [
    {id: 's01', block: 'title', dur: 4, props: {eyebrow: '积木预览', lines: ['财经视频', '**积木库**'], sub: '示意数据，仅用于预览动效'}},
    {id: 's02', block: 'bigNumber', dur: 4, kicker: '示意', props: {label: '示意数字', value: 1234, suffix: '亿'}},
  ],
}};

const Root: React.FC = () => (
  <Composition
    id="FinVideo"
    component={FinVideo}
    width={W}
    height={H}
    fps={FPS}
    durationInFrames={totalFrames(preview.storyboard)}
    defaultProps={preview}
    calculateMetadata={({props}) => ({durationInFrames: totalFrames(props.storyboard),
                                      width: props.storyboard.width || W, height: props.storyboard.height || H})}
  />
);

registerRoot(Root);
