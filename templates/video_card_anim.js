/* 新闻视频卡片（templates/video_card.html）的入场动效。
   模板本身不带任何脚本（卡片文字来自外部新闻，模板里一个 <script> 都没有是一条安全底线，tests/test_capture_shots.py 守着）；
   scripts/capture_shots.py 截入场帧时把这个文件注入页面，再逐帧调用 window.__seek(秒)。 */
/* 不注入 = 终态，就是原来的静态卡——版式只有模板那一份，动效放完的那一帧和静态卡逐像素相同，
   所以合成时「先放这几帧、再接静态卡」不会跳。只用缓出、不回弹；数字数到位的那一刻换回原文（核对过的数字不重新格式化）。
   想加 / 改某类卡片的动效：只改这里。__animSec 是整段时长（秒）。 */
(function () {
  var body = document.querySelector('.body');
  if (!body) return;
  var ease = function (t) { t = Math.min(1, Math.max(0, t)); return 1 - Math.pow(1 - t, 3); };
  var span = function (t, a, b) { return ease((t - a) / (b - a)); };
  var q = function (sel) { return body.querySelector(sel); };
  var all = function (sel) { return Array.prototype.slice.call(body.querySelectorAll(sel)); };
  var overlay = document.body.classList.contains('overlay');
  var numEl = q('.n'), numText = numEl ? numEl.textContent : '';
  var m = numText.match(/^(\D*?)(\d[\d,]*(?:\.\d+)?)(.*)$/);
  var num = m ? {pre: m[1], value: parseFloat(m[2].replace(/,/g, '')), comma: m[2].indexOf(',') >= 0,
                 dec: (m[2].split('.')[1] || '').length, post: m[3]} : null;
  var fmt = function (v) {
    var s = v.toFixed(num.dec);
    if (num.comma) { var parts = s.split('.'); parts[0] = parts[0].replace(/\B(?=(\d{3})+(?!\d))/g, ','); s = parts.join('.'); }
    return num.pre + s + num.post;
  };
  var rise = function (el, p, dy) { if (el) { el.style.opacity = p; el.style.transform = 'translateY(' + ((1 - p) * dy) + 'px)'; } };
  var touched = [body, numEl, q('.label'), q('.big'), q('.num'), q('.story'), q('.mark'), q('.src'), q('.kicker'), q('.bar'), q('.who'), q('.url')]
    .concat(all('.agenda span')).filter(Boolean);
  // 叠层的黑底框是按内容收缩的：数字在数的时候宽度一直变，框的右边缘会跟着抖。注入时内容还是终态，先量下来，动效期间锁住。
  var box = overlay ? body.getBoundingClientRect() : null;
  var PROPS = ['opacity', 'transform', 'transformOrigin', 'width', 'height', 'whiteSpace', 'overflow'];
  var DONE = 0.96;                                     // 所有分段动效最晚在这一刻走完；之后的帧就是静态卡
  window.__animSec = 1.0;
  window.__seek = function (t) {
    if (t >= DONE) {                                   // 终态：把动过的样式都清掉，回到模板原样（逐像素等于静态卡）
      touched.forEach(function (el) { PROPS.forEach(function (k) { el.style[k] = ''; }); });
      if (numEl) numEl.textContent = numText;
      return;
    }
    if (overlay) {                                     // 叠层的文字块：从左侧滑入
      var p0 = span(t, 0, 0.36);
      body.style.opacity = p0; body.style.transform = 'translateX(' + ((1 - p0) * -40) + 'px)';
      body.style.width = box.width + 'px'; body.style.height = box.height + 'px';
    }
    if (q('.kicker')) q('.kicker').style.opacity = span(t, 0, 0.3);
    if (q('.bar')) { q('.bar').style.width = (88 * span(t, 0.05, 0.45)) + 'px'; }
    if (numEl) {                                       // 大数字：从 0 数上去
      var pn = span(t, 0.12, 0.82);
      numEl.textContent = (num && pn < 1) ? fmt(num.value * pn) : numText;
      numEl.style.opacity = span(t, 0.05, 0.3);
      // 数到一半的数可能比终值宽几个像素（比例数字）：不许折行，免得单行截断把它变成省略号。
      // 只动 white-space：overflow 不能改，静态卡的上下裁切要保持原样，数到位的那一帧才和静态卡一致
      numEl.style.whiteSpace = pn < 1 ? 'nowrap' : '';
    }
    rise(q('.label'), span(t, 0.34, 0.74), 22);
    if (q('.num')) rise(q('.num'), span(t, 0.08, 0.42), 26);         // 章节序号
    if (q('.mark')) { var pm = span(t, 0.06, 0.4); q('.mark').style.opacity = pm; q('.mark').style.transformOrigin = '0 100%';
                      q('.mark').style.transform = 'scale(' + (0.7 + 0.3 * pm) + ')'; }
    rise(q('.big'), span(t, numEl ? 0.34 : 0.16, numEl ? 0.74 : 0.62), 26);
    rise(q('.story'), span(t, 0.36, 0.78), 16);
    rise(q('.who'), span(t, 0.5, 0.9), 12);
    rise(q('.url'), span(t, 0.5, 0.9), 12);
    all('.agenda span').forEach(function (el, i) { rise(el, span(t, 0.46 + i * 0.07, 0.8 + i * 0.07), 14); });
    if (q('.src')) q('.src').style.opacity = span(t, 0.56, 0.96);
  };
})();
