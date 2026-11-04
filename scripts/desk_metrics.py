# -*- coding: utf-8 -*-
"""本地编辑台的「数据」页（/metrics）：读 metrics 分支上 collect_metrics.py 每天写的快照。

后台只做一件事：fetch origin metrics，再用 git show 读 metrics/latest.json 和 history.json（不碰工作区、不切分支）。
取不到最新的（离线）就用本机上次取到的，页面上写明。页面内联、无外部依赖。
"""

import os
import json

import desk_issues as DI
import platform_stats as PS

METRICS_BRANCH = "metrics"


def _show(path):
    rc, out, _ = DI._git("show", f"refs/remotes/{DI.REMOTE}/{METRICS_BRANCH}:{path}", check=False, timeout=30)
    if rc != 0:
        return None
    try:
        return json.loads(out)
    except ValueError:
        return None


def load(fetch=True):
    warning = ""
    if fetch:
        try:
            # 一次取两个分支：metrics（监控快照）+ main（各平台手填数据）；断网时只等一次超时
            rc, _, err = DI._git("fetch", "--quiet", DI.REMOTE, f"+refs/heads/{METRICS_BRANCH}:refs/remotes/{DI.REMOTE}/{METRICS_BRANCH}",
                                 f"+refs/heads/{DI.BRANCH}:refs/remotes/{DI.REMOTE}/{DI.BRANCH}", check=False, timeout=45,
                                 env=dict(os.environ, LC_ALL="C"))       # 报错用英文：下面要认「couldn't find remote ref」
            if rc != 0 and "couldn't find remote ref" in err:   # 还没有 metrics 分支（网络是通的）：main 照样取
                DI.fetch()
                warning = "没取到最新数据（远端还没有 metrics 分支），下面是本机上次取到的。"
            elif rc != 0:
                warning = "没取到最新数据（" + (err.strip().splitlines() or ["网络问题？"])[-1][:120] + "），下面是本机上次取到的。"
        except DI.DeskError as e:
            warning = f"没取到最新数据（{e}），下面是本机上次取到的。"
    latest = _show("metrics/latest.json")
    try:                                   # 各平台发布数据（手填，在 main 上）：和监控快照分开取，任一边没有都不拖垮另一边
        platform = PS.state(fetch=False)
    except DI.DeskError as e:
        platform = {"ok": False, "error": str(e)}
    if latest is None:
        return {"ok": False, "error": "还没有监控数据：到 GitHub Actions 手动跑一次「监控数据」工作流（metrics.yml），之后每天自动更新。",
                "warning": warning, "platform": platform}
    return {"ok": True, "latest": latest, "history": _show("metrics/history.json") or [], "warning": warning, "platform": platform}


METRICS_HTML = r"""<!doctype html>
<html lang="zh">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>数据 · NeuronX</title>
<style>
  /* 配色和左侧导航条：三个后台页面共用，见 scripts/desk_theme.py */
/*DESK_THEME*/
  * { box-sizing: border-box; }
  body { margin: 0; background: var(--bg); color: var(--fg); display: grid; grid-template-columns: 68px minmax(0, 1fr); min-height: 100vh;
    font: 14px/1.55 -apple-system, "PingFang SC", "Microsoft Yahei", Segoe UI, Roboto, sans-serif; }
  @media (min-width: 901px) { .rail { position: sticky; top: 0; height: 100vh; } }   /* 窄屏下导航条横排、不撑满屏高（desk_theme） */
  .app { min-width: 0; }
  header { display: flex; gap: 10px; align-items: center; flex-wrap: wrap; padding: 12px 22px; border-bottom: 1px solid var(--line);
    background: var(--panel); position: sticky; top: 0; z-index: 2; }
  header h1 { margin: 0; font: 600 18px/1.3 var(--serif); } header .grow { flex: 1; } .muted { color: var(--muted); }
  .btn { background: var(--panel); color: var(--fg); border: 1px solid var(--line2); border-radius: 9px; padding: 6px 13px;
    cursor: pointer; font: inherit; text-decoration: none; }
  .btn:hover { border-color: var(--accent); }
  main { max-width: 1180px; margin: 0 auto; padding: 18px 22px 40px; }
  section { background: var(--panel); border: 1px solid var(--line); border-radius: 14px; padding: 16px 18px; margin: 0 0 16px; box-shadow: var(--shadow); }
  h2 { font: 600 16px/1.35 var(--serif); margin: 0 0 12px; } h3 { font-size: 13px; margin: 14px 0 6px; color: var(--muted); font-weight: 600; }
  .tiles { display: grid; grid-template-columns: repeat(auto-fill, minmax(170px, 1fr)); gap: 10px; }
  .tile { background: var(--panel2); border: 1px solid var(--line); border-radius: 12px; padding: 11px 13px; }
  .tile .v { font: 600 22px/1.3 var(--serif); } .tile .k { color: var(--muted); font-size: 12px; } .tile .s { color: var(--muted); font-size: 12px; }
  .bar { height: 6px; background: var(--line); border-radius: 3px; margin-top: 6px; overflow: hidden; }
  .bar i { display: block; height: 100%; background: var(--accent); } .bar i.warn { background: var(--warn); } .bar i.err { background: var(--err); }
  table { width: 100%; border-collapse: collapse; font-size: 13px; }
  th, td { text-align: left; padding: 5px 8px; border-bottom: 1px solid var(--line); vertical-align: top; }
  th { color: var(--muted); font-weight: 500; white-space: nowrap; } td.n, th.n { text-align: right; font-variant-numeric: tabular-nums; }
  .tbl { overflow-x: auto; }
  .alert { padding: 8px 12px; border-radius: 10px; margin: 0 0 6px; border: 1px solid var(--line); }
  .alert.error { border-color: var(--err); background: var(--err-soft); } .alert.warn { border-color: var(--warn); background: var(--warn-soft); } .alert.info { color: var(--muted); }
  .tag { display: inline-block; padding: 0 7px; border-radius: 10px; font-size: 12px; border: 1px solid var(--line); }
  .tag.ok { color: var(--ok); border-color: var(--ok); } .tag.warn { color: var(--warn); border-color: var(--warn); } .tag.err { color: var(--err); border-color: var(--err); }
  .chart { display: flex; gap: 8px; margin: 4px 0 6px; } .chart .plot { flex: 1; min-width: 0; } .chart svg { display: block; }
  .chart .axis { display: flex; flex-direction: column; justify-content: space-between; color: var(--muted); font-size: 11px;
    text-align: right; min-width: 34px; padding-bottom: 20px; }
  .chart .dates { display: flex; justify-content: space-between; color: var(--muted); font-size: 11px; margin-top: 4px; }
  a { color: var(--accent); }
  /* 标签：和编辑台预览上方那排一样的分段样式 */
  .tabs { display: inline-flex; gap: 2px; flex-wrap: wrap; margin: 0 0 16px; background: var(--panel2); border: 1px solid var(--line); border-radius: 10px; padding: 2px; }
  .tabbtn { background: transparent; color: var(--muted); border: 0; border-radius: 8px; padding: 6px 13px; cursor: pointer; font: inherit; }
  .tabbtn:hover { color: var(--fg); } .tabbtn.on { color: var(--fg); background: var(--panel); box-shadow: var(--shadow); font-weight: 600; }
  .badge { display: inline-block; min-width: 18px; padding: 0 5px; border-radius: 9px; background: var(--warn); color: #fff; font-size: 11px; font-weight: 600; text-align: center; }
  .pf { display: grid; grid-template-columns: repeat(auto-fill, minmax(250px, 1fr)); gap: 10px; margin: 8px 0 10px; }
  .pf .card { background: var(--panel2); border: 1px solid var(--line); border-radius: 12px; padding: 10px 12px; }
  .pf .card b { display: block; margin-bottom: 6px; } .pf .grid { display: grid; grid-template-columns: 1fr 1fr 1fr; gap: 6px; }
  .pf label { display: block; color: var(--muted); font-size: 12px; } .pf .card.has { border-color: var(--accent); }
  .pf .card.focus { box-shadow: 0 0 0 3px var(--accent); }
  .pf input, .pf textarea, .pfbar input { width: 100%; font: inherit; color: var(--fg); background: var(--panel); border: 1px solid var(--line2);
    border-radius: 7px; padding: 4px 7px; } .pf textarea { min-height: 38px; resize: vertical; margin-top: 6px; font-size: 12px; }
  .pfbar { display: flex; gap: 8px; align-items: center; flex-wrap: wrap; } .pfbar input { width: auto; }
  .two { display: grid; grid-template-columns: 1fr 1fr; gap: 14px; } @media (max-width: 820px) { .two { grid-template-columns: 1fr; } }
  @media (max-width: 900px) { body { display: block; } header { padding: 10px 14px; } main { padding: 14px 12px 30px; } }
</style>
</head>
<body>
<!--DESK_RAIL:metrics-->
<div class="app">
<header>
  <h1>数据</h1><span class="muted" id="meta"></span><span class="grow"></span>
  <button class="btn" onclick="boot()">刷新</button>
</header>
<main id="main"><p class="muted">读取中…</p></main>
</div>
<script>
const $ = (s) => document.querySelector(s);
const esc = (s) => String(s == null ? '' : s).replace(/[&<>"']/g, (c) => ({'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'}[c]));
const num = (n) => n == null ? '—' : Number(n).toLocaleString('en-US');
const kfmt = (n) => n == null ? '—' : n >= 1e6 ? (n / 1e6).toFixed(1) + 'M' : n >= 1e3 ? (n / 1e3).toFixed(1) + 'k' : String(n);
const pct = (r) => r == null ? '—' : Math.round(r * 100) + '%';
function tile(k, v, s, ratio, level) {
  const bar = ratio == null ? '' : `<div class="bar"><i class="${level || ''}" style="width:${Math.min(100, Math.round(ratio * 100))}%"></i></div>`;
  return `<div class="tile"><div class="k">${esc(k)}</div><div class="v">${v}</div>${s ? `<div class="s">${s}</div>` : ''}${bar}</div>`;
}
function bars(rows, key, opts) {             // 简单柱状图：rows=[{date, …}]，key 取值
  // 只有柱子在 SVG 里横向拉伸（固定像素高度）；刻度和日期用普通文字放在图外，宽屏上不会被拉扁
  opts = opts || {}; const W = 720, H = opts.h || 110;
  const vals = rows.map((r) => Number(typeof key === 'function' ? key(r) : r[key]) || 0);
  const max = Math.max(1, ...vals); const bw = W / Math.max(1, vals.length);
  let s = `<div class="chart"><div class="axis"><span>${kfmt(max)}</span><span>0</span></div><div class="plot">`
    + `<svg viewBox="0 0 ${W} ${H}" width="100%" height="${H}" preserveAspectRatio="none" role="img" aria-label="${esc(opts.label || '')}">`;
  vals.forEach((v, i) => {
    const h = Math.round(v / max * H); const x = i * bw;
    s += `<rect x="${x + 1}" y="${H - h}" width="${Math.max(1, bw - 2)}" height="${h}" fill="var(--accent)" opacity="${i === vals.length - 1 ? 1 : .55}"><title>${esc(rows[i].date)}：${num(v)}</title></rect>`;
  });
  s += `<line x1="0" y1="${H - .5}" x2="${W}" y2="${H - .5}" stroke="var(--line)" vector-effect="non-scaling-stroke"/></svg>`;
  s += `<div class="dates"><span>${esc((rows[0] || {}).date || '')}</span><span>${esc((rows[rows.length - 1] || {}).date || '')}</span></div></div></div>`;
  return s;
}
function table(head, rows) {
  return `<div class="tbl"><table><thead><tr>${head.map((h) => `<th class="${h[1] || ''}">${esc(h[0])}</th>`).join('')}</tr></thead><tbody>${rows.join('') || `<tr><td colspan="${head.length}" class="muted">没有数据</td></tr>`}</tbody></table></div>`;
}
const rateTag = (r) => r == null ? '<span class="muted">—</span>' : `<span class="tag ${r >= .95 ? 'ok' : r >= .8 ? 'warn' : 'err'}">${pct(r)}</span>`;

function render(j) {
  const L = j.latest || {}, H = j.history || [];
  $('#meta').textContent = L.date ? `${L.date} · 生成于 ${(L.generated_at || '').replace('T', ' ').slice(0, 16)} UTC` : '';
  const out = [], T = [];
  if (j.warning) out.push(`<div class="alert warn">${esc(j.warning)}</div>`);
  if (!j.ok && j.error) out.push(`<div class="alert warn">${esc(j.error)}</div>`);
  // 一类一个标签页；标签上的数字 = 这一类的告警条数（info 级不算）
  const TAB_OF = {stale: 'sources', srcerr: 'sources', rate: 'runs', lastfail: 'runs', repo_size: 'capacity', artifacts: 'capacity',
                  spike: 'usage', budget: 'usage', fcblock: 'quality', 'collect:github': 'capacity', 'collect:runs': 'runs', 'collect:buttondown': 'subs'};
  const badge = {};
  for (const a of (L.alerts || [])) {
    if (a.level === 'info') continue;
    const k = a.key || ''; const t = TAB_OF[k.split(':')[0]] || TAB_OF[k.split(':').slice(0, 2).join(':')];
    if (t) badge[t] = (badge[t] || 0) + 1;
  }
  const tab = (id, name, html) => T.push({id, name, html});
  PF.data = j.platform || null; PF.history = H;
  const hz = pfHash();
  if (hz.id === 'platform' && hz.date) { PF.date = hz.date; PF.msg = PF.err = ''; }   // 手机发布包「发完记一笔」：日期选好
  tab('platform', '各平台', '<div id="pfPane">' + platformHtml() + '</div>');
  // 告警
  const al = L.alerts || [];
  tab('alerts', '告警', `<section><h2>告警（${al.length}）</h2>${al.length ? al.map((a) => `<div class="alert ${esc(a.level)}">${esc(a.text)}</div>`).join('') : '<p class="muted">没有告警。</p>'}</section>`);
  // 花费与用量
  const U = L.usage || {}, M = U.month || {}, today = (U.daily || []).slice(-1)[0] || {};
  const em = (d, p) => ((d.emails || {})[p] || {}).sent || 0;
  const em30 = (p) => (U.daily || []).reduce((s, d) => s + em(d, p), 0);
  const cost = M.cost_usd == null ? '<span class="muted">未填单价</span>' : '$' + M.cost_usd;
  const ratio = M.projected_usd != null && M.budget_usd ? M.projected_usd / M.budget_usd : null;
  tab('usage', '花费与用量', `<section><h2>花费与用量</h2><div class="tiles">
    ${tile('本月花费（估）', cost, M.projected_usd != null ? `按现在速度月底 $${M.projected_usd} / 预算 $${M.budget_usd}` : `预算 $${esc(M.budget_usd)}；单价填在 config/metrics.json`, ratio, ratio > .8 ? 'warn' : '')}
    ${tile('本月模型调用', num(M.llm_calls), `${kfmt(M.tokens)} tokens`)}
    ${tile('今天 tokens', kfmt((today.input || 0) + (today.output || 0)), `${num(today.llm_calls)} 次调用 · 缓存 ${kfmt(today.cached)}`)}
    ${tile('本月配音', kfmt(M.tts_chars) + ' 字', `今天 ${num(today.tts_chars)} 字 · ${Math.round((today.tts_seconds || 0) / 60)} 分钟`)}
    ${tile('近 30 天发信', num(em30('resend') + em30('buttondown')), `Resend ${em30('resend')} 封（给你）· Buttondown ${em30('buttondown')} 次群发`)}
  </div>
  <h3>每天 tokens（近 30 天）</h3>${bars(U.daily || [], (d) => (d.input || 0) + (d.output || 0), {label: '每天 tokens'})}
  <div class="two"><div><h3>近 7 天 tokens 花在哪</h3>${table([['步骤'], ['tokens', 'n']], (U.by_label_7d || []).map((r) => `<tr><td>${esc(r.label)}</td><td class="n">${kfmt(r.tokens)}</td></tr>`))}</div>
  <div><h3>近 30 天按模型</h3>${table([['模型'], ['调用', 'n'], ['输入', 'n'], ['输出', 'n'], ['缓存', 'n']], Object.entries(U.by_model_30d || {}).map(([m, r]) => `<tr><td>${esc(m)}</td><td class="n">${num(r.calls)}</td><td class="n">${kfmt(r.input)}</td><td class="n">${kfmt(r.output)}</td><td class="n">${kfmt(r.cached)}</td></tr>`))}</div></div></section>`);
  // 稳定性
  tab('runs', '稳定性', `<section><h2>稳定性（GitHub Actions）</h2>${table([['工作流'], ['近 7 天', 'n'], ['近 30 天', 'n'], ['平均耗时', 'n'], ['最近一次'], ['最近一次失败']],
    (L.runs || []).map((r) => `<tr><td>${esc(r.name)}<div class="muted">${esc(r.workflow)}</div></td>
      <td class="n">${rateTag((r['7d'] || {}).success_rate)}<div class="muted">${num((r['7d'] || {}).runs)} 次</div></td>
      <td class="n">${rateTag((r['30d'] || {}).success_rate)}<div class="muted">${num((r['30d'] || {}).runs)} 次</div></td>
      <td class="n">${(r['30d'] || {}).avg_minutes == null ? '—' : r['30d'].avg_minutes + ' 分'}</td>
      <td>${r.last ? `<a href="${esc(r.last.url)}" target="_blank" rel="noopener">${esc(r.last.conclusion)}</a> <span class="muted">${esc((r.last.created_at || '').slice(0, 16).replace('T', ' '))}</span>` : '—'}</td>
      <td>${r.last_failure ? `<a href="${esc(r.last_failure.url)}" target="_blank" rel="noopener">${esc((r.last_failure.created_at || '').slice(0, 10))}</a> <span class="muted">${esc(r.last_failure.conclusion)}</span>` : '—'}</td></tr>`))}
    ${(L.errors || {}).runs ? `<p class="muted">${esc(L.errors.runs)}</p>` : ''}</section>`);
  // 内容源
  const S = L.sources || {};
  const srcRows = (S.sources || []).map((p) => `<tr><td>${p.stale ? '<span class="tag warn">停更</span> ' : ''}${esc(p.name)}</td><td>${esc(p.group)}</td>
    <td class="n">${num(p.days)}</td><td class="n">${num(p.entries)}</td><td class="n">${num(p.selected)}</td><td class="n">${pct(p.use_rate)}</td>
    <td>${esc(p.last_seen || '—')}</td><td class="n">${p.stale_days == null ? '—' : p.stale_days + ' 天'}</td></tr>`);
  tab('sources', '内容源', `<section><h2>内容源（近 30 天）</h2>
    ${S.tracked_since ? `<p class="muted">从 ${esc(S.tracked_since)} 开始统计（之前的期次没有按源记录）。「用上」= 日报条目的链接出现在这个源当天的内容里。</p>` : '<p class="muted">还没有按源统计的期次：下一期出刊后开始有数据（这之前只有下面的链接站点分布）。</p>'}
    ${table([['源'], ['类别'], ['有内容天数', 'n'], ['来了几条', 'n'], ['用上几条', 'n'], ['使用率', 'n'], ['最近一次'], ['没更新', 'n']], srcRows)}
    <div class="two"><div><h3>日报条目链到哪些站点</h3>${table([['站点'], ['条目', 'n']], (S.link_hosts_30d || []).map((h) => `<tr><td>${esc(h.host)}</td><td class="n">${num(h.items)}</td></tr>`))}</div>
    <div><h3>近 7 天抓取出错</h3>${(S.errors_7d || []).length ? (S.errors_7d || []).map((e) => `<div class="alert warn">${esc(e.date)}：${esc(e.error)}</div>`).join('') : '<p class="muted">没有。</p>'}</div></div></section>`);
  // 内容质量
  const Q = ((L.quality || {}).daily || []).slice().reverse();
  tab('quality', '内容质量', `<section><h2>内容质量（近 30 天）</h2>${table([['日期'], ['流水线'], ['条目', 'n'], ['请核对数字', 'n'], ['链接对不上', 'n'], ['事实核对'], ['视频'], ['质检']],
    Q.map((q) => `<tr><td>${esc(q.date)}${q.status === 'draft' ? ' <span class="tag warn">草稿</span>' : ''}</td><td>${q.pipeline === 'v2' ? 'v2' : '<span class="tag warn">v1</span>'}</td>
      <td class="n">${num(q.items)}</td><td class="n">${num(q.check_numbers)}</td><td class="n">${num(q.weak_links)}</td>
      <td>${q.fact_check ? `${esc(q.fact_check.mode)} · 有问题 ${q.fact_check.flagged} · 拿掉 ${q.fact_check.dropped}${q.fact_check.errors ? ` · 出错 ${q.fact_check.errors}` : ''}${q.fact_check.block ? ' <span class="tag err">停在草稿</span>' : ''}` : '<span class="muted">—</span>'}</td>
      <td>${q.youtube ? '<span class="tag ok">YouTube</span>' : q.video ? '成片' : '<span class="muted">—</span>'}${q.shorts ? ` · Shorts ${q.shorts}` : ''}</td>
      <td>${q.qc_errors ? `<span class="tag err">错误 ${q.qc_errors}</span>` : ''}${q.qc_warnings ? ` <span class="tag warn">警告 ${q.qc_warnings}</span>` : ''}${!q.qc_errors && !q.qc_warnings && q.video ? '<span class="tag ok">通过</span>' : ''}</td></tr>`))}</section>`);
  // 订阅与邮件
  const B = L.buttondown || null;
  const subsHist = H.filter((h) => h.subscribers != null);
  tab('subs', '订阅与邮件', `<section><h2>订阅与邮件（Buttondown）</h2>${B ? `<div class="tiles">${tile('订阅者', num(B.subscribers_regular), `未确认 ${num(B.subscribers_unactivated)}`)}</div>
    ${subsHist.length > 1 ? `<h3>订阅者趋势</h3>${bars(subsHist.slice(-60), 'subscribers', {h: 70})}` : ''}
    <h3>最近的邮件</h3>${table([['主题'], ['发送时间'], ['数据']], (B.emails || []).map((e) => `<tr><td>${esc(e.subject)}</td><td>${esc((e.publish_date || '').slice(0, 16).replace('T', ' '))}</td>
      <td>${e.analytics ? Object.entries(e.analytics).map(([k, v]) => `${esc(k)} ${num(v)}`).join(' · ') : '<span class="muted">没取到</span>'}</td></tr>`))}
    ${(L.errors || {}).buttondown ? `<p class="muted">${esc(L.errors.buttondown)}</p>` : ''}` : '<p class="muted">没有 Buttondown 数据（采集时没有 BUTTONDOWN_API_KEY）。</p>'}</section>`);
  // 容量
  const G = L.github || null;
  tab('capacity', '容量', `<section><h2>容量（GitHub）</h2>${G ? `<div class="tiles">
    ${tile('仓库大小', num(G.repo_size_mb) + ' MB', 'GitHub 建议 1 GB 以内', G.repo_size_mb / 1000, G.repo_size_mb > 1000 ? 'warn' : '')}
    ${tile('Actions 产物', num((G.artifacts || {}).mb) + ' MB', `${num((G.artifacts || {}).count)} 个 · 私有仓库免费 500 MB`, ((G.artifacts || {}).mb || 0) / 500, ((G.artifacts || {}).mb || 0) > 500 ? 'err' : ((G.artifacts || {}).mb || 0) > 400 ? 'warn' : '')}
    ${tile('Actions 缓存', num(G.cache_mb) + ' MB', '')}</div>
    <h3>最大的产物</h3>${table([['名字'], ['MB', 'n'], ['过期']], ((G.artifacts || {}).largest || []).map((a) => `<tr><td>${esc(a.name)}</td><td class="n">${num(a.mb)}</td><td>${esc((a.expires_at || '').slice(0, 16).replace('T', ' '))}</td></tr>`))}
    ${H.length > 1 ? `<h3>仓库大小趋势</h3>${bars(H.slice(-90), 'repo_size_mb', {h: 60})}` : ''}` : `<p class="muted">${esc((L.errors || {}).github || '没有数据')}</p>`}</section>`);
  tab('pending', '待接入', `<section><h2>还没接入（二期 / 三期）</h2><ul>${(L.pending || []).map((p) => `<li class="muted">${esc(p)}</li>`).join('')}</ul></section>`);
  badge.alerts = (L.alerts || []).filter((a) => a.level !== 'info').length;
  let cur = hz.id;
  if (!T.some((t) => t.id === cur)) { try { cur = localStorage.getItem('metricsTab') || ''; } catch (e) { cur = ''; } }
  if (!T.some((t) => t.id === cur)) cur = j.ok ? 'alerts' : 'platform';     // 还没有监控快照时先看各平台
  out.push(`<nav class="tabs" role="tablist">${T.map((t) => `<button class="tabbtn${t.id === cur ? ' on' : ''}" role="tab" aria-selected="${t.id === cur}" data-tab="${t.id}">${esc(t.name)}${badge[t.id] ? ` <span class="badge">${badge[t.id]}</span>` : ''}</button>`).join('')}</nav>`);
  out.push(T.map((t) => `<div class="pane" data-pane="${t.id}"${t.id === cur ? '' : ' hidden'}>${t.html}</div>`).join(''));
  $('#main').innerHTML = out.join('');
  document.querySelectorAll('.tabbtn').forEach((b) => b.onclick = () => showTab(b.dataset.tab));
  if (cur === 'platform') pfFocus(hz.p);
  if (hz.date || hz.p) history.replaceState(null, '', '#' + cur);   // 用过就收起来：点「刷新」不再跳回链接里的日期
}
// #platform:<日期>:<平台>（send_phone_pack.py 的「发完记一笔」链接）→ {id, date, p}；日期 / 平台格式不对就当没给
function pfHash() {
  let h = (location.hash || '').slice(1);
  try { h = decodeURIComponent(h); } catch (e) {}
  const [id, d, p] = h.split(':');
  return {id: id || '', date: /^\d{4}-\d{2}-\d{2}$/.test(d || '') ? d : '', p: /^[a-z]+$/.test(p || '') ? p : ''};
}
function pfFocus(p) {                            // 滚到这个平台的卡片、亮一下边框（不自动聚焦输入框：手机上会弹键盘挡住）
  const c = p && document.querySelector(`.pf .card[data-pf="${CSS.escape(p)}"]`);
  if (!c) return;
  c.classList.add('focus'); c.scrollIntoView({block: 'center'});
  const b = c.querySelector('b'); if (b && !b.querySelector('.pfday')) b.insertAdjacentHTML('beforeend', ` <span class="muted pfday" style="font-weight:400">· ${esc(PF.date)}</span>`);
}
function showTab(id) {
  document.querySelectorAll('.tabbtn').forEach((b) => { const on = b.dataset.tab === id; b.classList.toggle('on', on); b.setAttribute('aria-selected', on); });
  document.querySelectorAll('.pane').forEach((p) => { p.hidden = p.dataset.pane !== id; });
  history.replaceState(null, '', '#' + id);
  try { localStorage.setItem('metricsTab', id); } catch (e) {}
}
async function logout() {
  try { await fetch('/api/logout', {method: 'POST', headers: {'Content-Type': 'application/json'}, body: '{}'}); } catch (e) {}
  location.replace('/login');
}
// 各平台发布数据（手填 → data/platform_stats.json）：汇总对比 + 填一天 + 近 14 天明细
const PF = {data: null, history: [], date: '', busy: false, msg: '', err: '', drafts: {}};   // drafts：还没存上的输入（按日期），存失败 / 切日期都不丢
function pfYesterday() { const d = new Date(Date.now() - 864e5); return new Date(d - d.getTimezoneOffset() * 6e4).toISOString().slice(0, 10); }
function pfSubs(since, until) {                // 同期邮件订阅变化（监控快照每天一行；不分来源，只能对着时间看）
  const rows = (PF.history || []).filter((h) => h.subscribers != null && h.date >= since && h.date <= until);
  if (rows.length < 2) return '';
  const a = rows[0].subscribers, b = rows[rows.length - 1].subscribers, d = b - a;
  return `同期邮件订阅 <b>${d >= 0 ? '+' : ''}${num(d)}</b>（${esc(rows[0].date)} ${num(a)} → ${esc(rows[rows.length - 1].date)} ${num(b)}）。订阅不分平台来源，对着各平台的发布节奏看。`;
}
function platformHtml() {
  const P = PF.data;
  if (!P) return '<section><p class="muted">读取中…</p></section>';
  if (!P.ok) return `<section><p>${esc(P.error || '各平台数据没取到')}</p></section>`;
  PF.date = PF.date || pfYesterday();
  const S = P.summary || {}, rows = S.platforms || [];
  if (S.since && (PF.date < S.since || PF.date > P.today)) { PF.err = `${PF.date} 不在近 14 天里，只能填 ${S.since} ～ ${P.today}`; PF.date = pfYesterday(); }
  const head = [['平台'], ['发布天数', 'n'], ['条数', 'n'], ['播放', 'n'], ['每条播放', 'n'], ['互动率', 'n'], ['涨粉', 'n'], ['每条涨粉', 'n']];
  const sum = table(head, rows.filter((r) => r.days).map((r) => `<tr><td>${esc(r.name)}</td><td class="n">${num(r.days)}</td><td class="n">${num(r.posts)}</td>
    <td class="n">${kfmt(r.views)}</td><td class="n">${kfmt(r.views_per_post)}</td><td class="n">${r.engagement_rate == null ? '—' : (r.engagement_rate * 100).toFixed(1) + '%'}</td>
    <td class="n">${num(r.followers)}</td><td class="n">${r.followers_per_post == null ? '—' : r.followers_per_post}</td></tr>`));
  const saved = (P.entries || {})[PF.date] || {}, draft = PF.drafts[PF.date];
  const day = draft || saved;
  const v = (x) => x == null ? '' : esc(x);
  const cards = (P.platforms || []).map((p) => { const r = day[p.key] || {};
    const src = !draft && (saved[p.key] || {}).source;                 // 自动填（auto_stats.py）/ 截图识别（stats_inbox.py）：改过一次就变手填
    const auto = src === 'auto' || src === 'screenshot';
    return `<div class="card${saved[p.key] ? ' has' : ''}" data-pf="${esc(p.key)}"><b>${esc(p.name)}${auto ? ` <span class="muted" style="font-weight:400;font-size:12px">${src === 'screenshot' ? '截图识别' : '自动填'} · 改了就算手填</span>` : ''}</b><div class="grid">
      ${(P.fields || []).map((f) => `<div><label>${esc(f.name)}</label><input inputmode="decimal" data-f="${esc(f.key)}" value="${v(r[f.key])}" placeholder="—"></div>`).join('')}</div>
      <textarea data-f="links" placeholder="作品链接（一行一个，可空）">${esc((r.links || []).join('\n'))}</textarea></div>`; }).join('');
  const dates = Object.keys(P.entries || {}).sort().reverse();
  const detail = table([['日期']].concat((P.platforms || []).map((p) => [p.name, 'n'])), dates.map((d) => `<tr><td><a href="#platform" data-pfdate="${esc(d)}">${esc(d)}</a></td>${(P.platforms || []).map((p) => {
      const r = (P.entries[d] || {})[p.key]; return `<td class="n">${r ? `${kfmt(r.views)}<div class="muted">${r.followers == null ? '' : '+' + num(r.followers) + ' 粉'}</div>` : '<span class="muted">·</span>'}</td>`; }).join('')}</tr>`));
  return `<section><h2>各平台对比（近 ${num(S.days)} 天：${esc(S.since)} ～ ${esc(S.until)}）</h2>
    ${rows.some((r) => r.days) ? sum : '<p class="muted">还没有数据：在下面填第一天。攒够两周再看留哪几个平台。</p>'}
    <p class="muted">互动率 =（点赞 + 收藏 + 评论）÷ 播放，只算播放和互动数都填了的天。${pfSubs(S.since, S.until)}</p></section>
  <section><h2>填一天的数据</h2>
    <div class="pfbar"><span>日期</span><input type="date" id="pfDate" value="${esc(PF.date)}" min="${esc(S.since)}" max="${esc(P.today)}">
      <span class="muted">每个平台填当天发的那几条的合计（发布后约 24 小时看）。没看的格子空着别填 0；一个平台全空 = 删掉这一行。可写 1.2万 / 3k。</span></div>
    <div class="pf">${cards}</div>
    <div class="pfbar"><button class="btn" id="pfSave" ${PF.busy ? 'disabled' : ''}>${PF.busy ? '保存中…' : '保存这一天（推到 GitHub）'}</button>
      ${draft && !PF.busy ? '<span class="tag warn" title="点「刷新」会丢掉">有没存的改动</span>' : ''}
      ${PF.msg ? `<span class="muted">${esc(PF.msg)}</span>` : ''}${PF.err ? `<span class="tag err">${esc(PF.err)}</span>` : ''}</div>
    ${P.warning ? `<p class="muted">${esc(P.warning)}</p>` : ''}</section>
  <section><h2>近 14 天明细</h2><p class="muted">每格：播放 / 涨粉。点日期回到上面改那一天。</p>${detail}</section>`;
}
function pfRender() { const el = $('#pfPane'); if (el) el.innerHTML = platformHtml(); }
function pfCollect() {                         // 表单里现在的值 → {平台: {字段: 文本}}（链接按空白拆）
  const rows = {};
  document.querySelectorAll('.pf .card').forEach((c) => {
    const r = {}; c.querySelectorAll('[data-f]').forEach((i) => { r[i.dataset.f] = i.dataset.f === 'links' ? i.value.split(/\s+/).filter(Boolean) : i.value; });
    rows[c.dataset.pf] = r;
  });
  return rows;
}
function pfSame(r, s) {                         // 表单里的一行和已存的一行一样吗（数字按文本比，链接按列表比）
  for (const f of ((PF.data || {}).fields || [])) { if (String(r[f.key] == null ? '' : r[f.key]).trim() !== String(s[f.key] == null ? '' : s[f.key])) return false; }
  return (r.links || []).join('\n') === (s.links || []).join('\n');
}
document.addEventListener('input', (e) => { if (e.target.closest && e.target.closest('.pf .card')) PF.drafts[PF.date] = pfCollect(); });
document.addEventListener('change', (e) => { if (e.target.id === 'pfDate' && e.target.value) {
  const S = ((PF.data || {}).summary) || {};                   // 只能填近 14 天（页面只有这几天的数据，更早的会被当成「别处改过」）
  if (S.since && (e.target.value < S.since || e.target.value > PF.data.today)) { PF.err = `只能填 ${S.since} ～ ${PF.data.today}`; pfRender(); return; } PF.date = e.target.value; PF.msg = PF.err = ''; pfRender(); } });
document.addEventListener('click', async (e) => {
  const d = e.target.closest('[data-pfdate]');
  if (d) { e.preventDefault(); PF.date = d.dataset.pfdate; PF.msg = PF.err = ''; pfRender(); window.scrollTo(0, 0); return; }
  if (e.target.id !== 'pfSave' || PF.busy) return;
  const date = PF.date, all = pfCollect(), saved = ((PF.data || {}).entries || {})[date] || {};
  PF.drafts[date] = all;
  // 只交改过的平台，并带上打开时这一行的版本（updated_at）：手机和电脑同时开着时不会把对方刚存的数清掉
  const rows = {}, base = {};
  for (const [k, r] of Object.entries(all)) {
    if (pfSame(r, saved[k] || {})) continue;
    rows[k] = r; base[k] = (saved[k] || {}).updated_at || null;
  }
  if (!Object.keys(rows).length) { PF.msg = '没有改动。'; PF.err = ''; delete PF.drafts[date]; pfRender(); return; }
  PF.busy = true; PF.msg = PF.err = ''; pfRender();
  try {
    const r = await fetch('/api/metrics/platform', {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify({date, rows, base})});
    if (r.status === 401) { location.replace('/login'); return; }
    const j = await r.json();
    if (j.ok) { PF.data = j; PF.msg = j.message || '已保存'; delete PF.drafts[date]; } else PF.err = j.error || '没存上';
  } catch (err) { PF.err = '没存上：' + err.message; }
  PF.busy = false; pfRender();
});
async function boot() {
  PF.drafts = {}; PF.msg = PF.err = '';         // 「刷新」= 看最新的：丢掉没存的改动（冲突提示里让点的就是它）
  $('#main').innerHTML = '<p class="muted">读取中…（会先从 GitHub 取最新的 metrics 分支）</p>';
  try {
    const r = await fetch('/api/metrics');
    if (r.status === 401) { location.replace('/login?next=/metrics' + location.hash); return; }
    const j = await r.json();
    if (!j.ok && !(j.platform || {}).ok) { $('#main').innerHTML = `<section><p>${esc(j.error)}</p>${j.warning ? `<p class="muted">${esc(j.warning)}</p>` : ''}</section>`; return; }
    render(j);
  } catch (e) { $('#main').innerHTML = `<section><p>读取失败：${esc(e.message)}</p></section>`; }
}
window.addEventListener('hashchange', () => {
  const h = pfHash();
  if (!document.querySelector(`.pane[data-pane="${CSS.escape(h.id)}"]`)) return;
  if (h.id === 'platform' && h.date && PF.data) { PF.date = h.date; PF.msg = PF.err = ''; pfRender(); }
  showTab(h.id);
  if (h.id === 'platform') pfFocus(h.p);
});
boot();
</script>
</body>
</html>
"""

import desk_theme  # noqa: E402
METRICS_HTML = desk_theme.apply(METRICS_HTML)
