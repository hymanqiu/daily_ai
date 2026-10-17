import React from 'react';
import {Composition, registerRoot} from 'remotion';
import {DEFAULT_H, DEFAULT_W, Evidence, ScreenshotEvidence, ScreenshotEvidenceProps, framesFor} from './ScreenshotEvidence';
import biohub from '../public/biohub.json';

// 默认 props = 本地 demo（public/biohub.*，tools/locate_quote.py 生成）。
// 流水线里 scripts/fx_clips.py 用 --props 传入真实镜头的 evidence / durSec（fadeIn / fadeOut 恒为 false）和画幅 width / height
// （scripts/video_frame.py，2560×1440；calculateMetadata 据此定输出尺寸），并用 --public-dir 指到只放了要用截图的临时目录，
// evidence.image 就是那里的 shot_NN.png。
const demo: ScreenshotEvidenceProps = {evidence: biohub as Evidence, durSec: 7, fadeIn: true, fadeOut: true, showSource: true};

const Root: React.FC = () => (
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
);

registerRoot(Root);
