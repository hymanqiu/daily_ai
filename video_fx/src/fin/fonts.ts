// 字体随 npm 包打进渲染包（@fontsource，离线可用，CI 与本机一致）。
// 中文字体按 unicode-range 分片懒加载，所以渲染前要用全片文字把用到的分片先拉下来，否则前几帧会闪回退字体。
import '@fontsource/noto-serif-sc/700.css';
import '@fontsource/noto-serif-sc/900.css';
import '@fontsource/noto-sans-sc/400.css';
import '@fontsource/noto-sans-sc/500.css';
import '@fontsource/noto-sans-sc/700.css';
import '@fontsource/noto-sans-sc/900.css';
import '@fontsource/oswald/400.css';
import '@fontsource/oswald/500.css';
import '@fontsource/oswald/600.css';
import {continueRender, delayRender} from 'remotion';

const FACES = [
  '700 40px "Noto Serif SC"', '900 40px "Noto Serif SC"',
  '400 40px "Noto Sans SC"', '500 40px "Noto Sans SC"', '700 40px "Noto Sans SC"', '900 40px "Noto Sans SC"',
  '400 40px "Oswald"', '500 40px "Oswald"', '600 40px "Oswald"',
];

const loaded = new Set<string>();

/** 用这段文字把所有字重需要的分片加载完再出帧。同一段文字只等一次。 */
export const ensureFonts = (text: string) => {
  if (typeof document === 'undefined' || loaded.has(text)) return;
  loaded.add(text);
  const sample = Array.from(new Set(Array.from(text + '0123456789.,%$¥+-×·：，。「」'))).join('');
  const handle = delayRender('fin-fonts');
  Promise.all(FACES.map((f) => document.fonts.load(f, sample)))
    .then(() => document.fonts.ready)
    .then(() => continueRender(handle))
    .catch(() => continueRender(handle));
};
