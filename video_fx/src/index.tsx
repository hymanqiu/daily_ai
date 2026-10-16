import React from 'react';
import {Composition, registerRoot} from 'remotion';
import {Evidence, ScreenshotEvidence, ScreenshotEvidenceProps, framesFor} from './ScreenshotEvidence';
import biohub from '../public/biohub.json';

// 默认 props = 本地 demo（public/biohub.*，tools/locate_quote.py 生成）。
// 流水线里 scripts/fx_clips.py 用 --props 传入真实镜头的 evidence / durSec（fadeIn / fadeOut 恒为 false），
// 并用 --public-dir 指到只放了要用截图的临时目录，evidence.image 就是那里的 shot_NN.png。
const demo: ScreenshotEvidenceProps = {evidence: biohub as Evidence, durSec: 7, fadeIn: true, fadeOut: true, showSource: true};

const Root: React.FC = () => (
  <Composition
    id="ScreenshotEvidence"
    component={ScreenshotEvidence}
    width={1920}
    height={1080}
    fps={30}
    durationInFrames={framesFor(demo.durSec)}
    defaultProps={demo}
    calculateMetadata={({props}) => ({durationInFrames: framesFor(props.durSec)})}
  />
);

registerRoot(Root);
