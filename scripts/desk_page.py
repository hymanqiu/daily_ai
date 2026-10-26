# -*- coding: utf-8 -*-
"""本地编辑台的页面（scripts/admin.py 的首页）：左边导航条 + 目录与检查，中间按字段改稿，右边实时预览（2026-10-26 改成浅色「报社编辑部」风格）。

页面只管「收集修改 → 交给后台」：每次改动（停手约半秒后）把全部修改发给 /api/issue/draft，
后台存到本机并回一份预览。能改哪些字段、怎么套用、怎么推送，都在 scripts/desk_issues.py。
内联、无外部依赖。预览放在不能跑脚本的沙箱 iframe 里。
"""

DESK_HTML = r"""<!doctype html>
<html lang="zh">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>编辑台 · NeuronX</title>
<style>
  /* 配色：方向 A「报社编辑部」——暖色纸感、宋体标题、金色强调，和网站 / 邮件同一套颜色（2026-10-26 改版） */
  :root {
    --bg: #f4efe6; --panel: #fffdf8; --panel2: #f7f2e8; --line: #e3d9c8; --line2: #d4c7b0;
    --fg: #1f1b16; --muted: #7a7062; --accent: #b8862f; --accent-soft: #f6ead2; --on-accent: #ffffff;
    --ok: #2f8a5b; --ok-soft: #e3f2e9; --warn: #b8702f; --warn-soft: #fbecd9; --err: #b8443a; --err-soft: #f8e1dd;
    --rail: #1c2b3a; --rail-fg: #c9d3de;
    --serif: "Songti SC", "Noto Serif SC", "Source Han Serif SC", Georgia, serif;
    --shadow: 0 1px 2px rgba(60,40,10,.05), 0 4px 14px rgba(60,40,10,.05);
  }
  * { box-sizing: border-box; }
  html, body { height: 100%; }
  body { margin: 0; background: var(--bg); color: var(--fg); display: grid; grid-template-columns: 68px minmax(0, 1fr); height: 100vh;
    font: 14px/1.55 -apple-system, "PingFang SC", "Microsoft Yahei", Segoe UI, Roboto, sans-serif; }
  /* 左边的深色导航条：改稿 / 数据 / 订阅源 / 退出（原来挤在顶栏） */
  .rail { background: var(--rail); display: flex; flex-direction: column; align-items: center; gap: 6px; padding: 14px 0; }
  .rail .logo { width: 36px; height: 36px; border-radius: 10px; background: var(--accent); color: var(--on-accent); display: grid; place-items: center;
    font: 700 16px/1 Georgia, serif; text-decoration: none; margin-bottom: 12px; }
  .rail .nav { width: 56px; padding: 8px 0 6px; border-radius: 10px; color: var(--rail-fg); text-align: center; font: 11px/1.3 inherit;
    text-decoration: none; background: none; border: 0; cursor: pointer; }
  .rail .nav svg { width: 20px; height: 20px; display: block; margin: 0 auto 3px; stroke: currentColor; fill: none; stroke-width: 1.7; stroke-linecap: round; stroke-linejoin: round; }
  .rail .nav:hover { color: #fff; } .rail .nav.on { background: rgba(255,255,255,.1); color: #fff; }
  .rail .grow { flex: 1; }
  .app { display: flex; flex-direction: column; min-width: 0; min-height: 0; }
  header { flex: none; display: flex; gap: 10px; align-items: center; flex-wrap: wrap;
    padding: 10px 18px; border-bottom: 1px solid var(--line); background: var(--panel); }
  header h1 { display: none; }
  header .grow { flex: 1; }
  .issuebox { display: flex; align-items: center; gap: 4px; min-width: 0; }
  .issuebox .arrow { width: 30px; height: 30px; border-radius: 8px; border: 1px solid var(--line); background: var(--panel); color: var(--muted);
    cursor: pointer; font-size: 17px; line-height: 1; flex: none; }
  .issuebox .arrow:hover:not(:disabled) { border-color: var(--accent); color: var(--fg); } .issuebox .arrow:disabled { opacity: .35; cursor: default; }
  #issue { font: 600 15px/1.3 var(--serif); border-color: transparent; background: transparent; max-width: 460px; padding: 6px 8px; }
  #issue:hover { background: var(--panel2); }
  .pill { display: inline-flex; align-items: center; gap: 6px; padding: 3px 10px; border-radius: 999px; font-size: 12px; white-space: nowrap; }
  .pill i { width: 7px; height: 7px; border-radius: 50%; background: currentColor; }
  .pill.ok { background: var(--ok-soft); color: var(--ok); } .pill.warn { background: var(--warn-soft); color: var(--warn); }
  select, input[type=text], textarea { background: var(--panel2); border: 1px solid var(--line); color: var(--fg);
    border-radius: 10px; padding: 8px 11px; font: inherit; line-height: 1.7; }
  select { max-width: 340px; }
  input[type=text], textarea { width: 100%; }
  textarea { resize: vertical; overflow: hidden; }
  input:focus, select:focus, textarea:focus { outline: none; border-color: var(--accent); box-shadow: 0 0 0 3px var(--accent-soft); background: var(--panel); }
  .btn { background: var(--panel); color: var(--fg); border: 1px solid var(--line2); border-radius: 9px;
    padding: 7px 13px; cursor: pointer; font: inherit; text-decoration: none; white-space: nowrap; }
  .btn:hover:not(:disabled) { border-color: var(--accent); }
  .btn:disabled { opacity: .45; cursor: default; }
  .btn.small { padding: 3px 9px; font-size: 12px; }
  .btn.primary { background: var(--accent); color: var(--on-accent); border-color: var(--accent); font-weight: 600; }
  .btn.ghost { background: transparent; border-color: transparent; color: var(--muted); }
  .btn.ghost:hover:not(:disabled) { color: var(--fg); background: var(--panel2); border-color: transparent; }
  .btn.danger { color: var(--err); }
  .btn.on { border-color: var(--accent); color: var(--accent); }
  /* 分段切换（中 / 英、预览标签）：一个底槽里放几颗按钮，选中的那颗浮起来 */
  .seg { display: inline-flex; background: var(--panel2); border: 1px solid var(--line); border-radius: 10px; padding: 2px; gap: 2px; }
  .seg .btn { border: 0; background: transparent; color: var(--muted); padding: 5px 12px; border-radius: 8px; }
  .seg .btn.on { background: var(--panel); color: var(--fg); box-shadow: var(--shadow); font-weight: 600; }
  .seg .btn:hover:not(:disabled):not(.on) { color: var(--fg); }
  /* 三栏：目录与检查 / 改稿 / 预览 */
  main { flex: 1; min-height: 0; display: grid; grid-template-columns: 210px minmax(360px, 1fr) minmax(420px, 1.1fr); }
  #side { overflow: auto; border-right: 1px solid var(--line); padding: 14px 10px 40px; }
  #left { overflow: auto; padding: 16px 20px 60px; }
  #right { min-height: 0; border-left: 1px solid var(--line); display: flex; flex-direction: column; background: var(--panel2); }
  #ptabs { flex: none; display: flex; align-items: center; gap: 8px; padding: 9px 14px; border-bottom: 1px solid var(--line); background: var(--panel); }
  #views { flex: 1; min-height: 0; display: flex; }
  #pv { flex: 1; width: 100%; border: 0; background: #fff; }
  #xv { flex: 1; overflow: auto; padding: 18px 20px 60px; background: var(--panel2); color: var(--fg); }
  #xv h3 { margin: 0 0 6px; font-size: 15px; }
  #xv .tw { background: var(--panel); border: 1px solid var(--line); border-radius: 10px; padding: 10px 12px; margin: 0 0 12px; }
  #xv .tw .top { margin-bottom: 6px; }
  #xv .tw pre { margin: 0; white-space: pre-wrap; word-break: break-word; font: inherit; line-height: 1.6; }
  #xv .over { color: var(--err); }
  #xhsv { flex: 1; overflow: auto; padding: 18px 20px 60px; background: var(--panel2); color: var(--fg); }
  #xhsv h3 { margin: 0 0 6px; font-size: 15px; }
  #xhsv h4 { margin: 18px 0 8px; font-size: 14px; }
  #xhsv .tw { background: var(--panel); border: 1px solid var(--line); border-radius: 10px; padding: 10px 12px; margin: 0 0 12px; }
  #xhsv .tw .top { margin-bottom: 6px; display: flex; gap: 8px; align-items: center; flex-wrap: wrap; }
  #xhsv .tw .top .grow { flex: 1; }
  #xhsv .tw pre { margin: 0; white-space: pre-wrap; word-break: break-word; font: inherit; line-height: 1.6; }
  #xhsv .over { color: var(--err); }
  #xhsv .alts { margin-top: 10px; padding-top: 8px; border-top: 1px dashed var(--line); }
  #xhsv .alt { display: flex; gap: 8px; align-items: center; padding: 3px 0; }
  #xhsv .alt .grow { flex: 1; }
  #xhsv .cards { display: grid; grid-template-columns: repeat(auto-fill, minmax(150px, 1fr)); gap: 12px; }
  #xhsv .card { background: var(--panel); border: 1px solid var(--line); border-radius: 10px; padding: 8px; }
  #xhsv .card img { width: 100%; display: block; border-radius: 6px; background: #000; aspect-ratio: 3 / 4; }
  #xhsv .card .acts { display: flex; gap: 6px; margin-top: 6px; flex-wrap: wrap; align-items: center; font-size: 12px; color: var(--muted); }
  #xhsv a, #xv a, #links a, #vidv a { color: var(--accent); }
  #vidv { flex: 1; overflow: auto; padding: 18px 20px 60px; background: var(--panel2); color: var(--fg); }
  #vidv a.btn { color: var(--fg); text-decoration: none; } #vidv a.btn.primary { color: var(--on-accent); }   /* 别让链接色盖掉按钮字色 */
  #vidv h3 { margin: 0 0 6px; font-size: 15px; }
  #vidv .tw { background: var(--panel); border: 1px solid var(--line); border-radius: 10px; padding: 10px 12px; margin: 0 0 12px; }
  #vidv .row { display: flex; gap: 8px; align-items: center; flex-wrap: wrap; margin-top: 8px; }
  #vidv video { width: 100%; max-height: 420px; background: #000; border-radius: 8px; display: block; margin-top: 10px; }
  #vidv dl { display: grid; grid-template-columns: 6em 1fr; gap: 4px 10px; margin: 0; font-size: 13px; }
  #vidv dt { color: var(--muted); } #vidv dd { margin: 0; }
  #vidv .shot { display: grid; grid-template-columns: 176px 1fr; gap: 12px; background: var(--panel); border: 1px solid var(--line); border-radius: 10px; padding: 10px 12px; margin: 0 0 10px; }
  #vidv .shot.gone { opacity: .45; }
  #vidv .shot .thumb { width: 176px; aspect-ratio: 16 / 9; background: #000; border-radius: 6px; display: flex; align-items: center; justify-content: center; color: var(--muted); font-size: 12px; overflow: hidden; }
  #vidv .shot .thumb img { width: 100%; height: 100%; object-fit: cover; display: block; }
  #vidv .shot .head { display: flex; gap: 8px; align-items: center; flex-wrap: wrap; font-size: 12px; color: var(--muted); margin-bottom: 6px; }
  #vidv .shot .kind { background: var(--line); color: var(--fg); border-radius: 999px; padding: 1px 8px; font-weight: 600; }
  #vidv .shot textarea { width: 100%; min-height: 64px; resize: vertical; font: inherit; line-height: 1.6; background: var(--bg); color: var(--fg); border: 1px solid var(--line); border-radius: 6px; padding: 6px 8px; box-sizing: border-box; }
  #vidv .shot textarea.changed { border-color: var(--accent); }
  #vidv .shot .vp { display: flex; gap: 8px; align-items: flex-start; margin-top: 6px; font-size: 12px; color: var(--muted); }
  #vidv .shot .vp .tag { flex: none; background: var(--line); color: var(--fg); border-radius: 999px; padding: 1px 8px; font-weight: 600; }
  #podv { flex: 1; overflow: auto; padding: 18px 20px 60px; background: var(--panel2); color: var(--fg); }
  #podv a { color: var(--accent); }
  #podv h3 { margin: 0 0 6px; font-size: 15px; }
  #podv .tw { background: var(--panel); border: 1px solid var(--line); border-radius: 10px; padding: 10px 12px; margin: 0 0 12px; }
  #podv .row { display: flex; gap: 8px; align-items: center; flex-wrap: wrap; margin-top: 8px; }
  #podv label.f { display: block; margin: 0 0 10px; font-size: 12px; color: var(--muted); }
  #podv label.f input, #podv label.f textarea { display: block; margin-top: 4px; font: inherit; color: var(--fg); }
  #podv label.f textarea { min-height: 110px; overflow: auto; line-height: 1.6; }
  #podv label.f input[type=date] { background: var(--panel2); border: 1px solid var(--line); color: var(--fg); border-radius: 6px; padding: 6px 8px; }
  #podv audio { width: 100%; margin-top: 10px; display: block; }
  #podv dl { display: grid; grid-template-columns: 6em 1fr; gap: 4px 10px; margin: 0; font-size: 13px; }
  #podv dt { color: var(--muted); } #podv dd { margin: 0; }
  #vidv .shot .vp .txt { flex: 1; line-height: 1.5; word-break: break-all; }
  #vidv .shot .chars { font-size: 12px; color: var(--muted); } #vidv .shot .chars.over { color: var(--err); }
  #vidv .vrow { display: grid; grid-template-columns: 180px 1fr; gap: 12px; padding: 10px 0; border-top: 1px solid var(--line); }
  #vidv .vrow video, #vidv .vrow .ph { width: 180px; aspect-ratio: 9 / 16; max-height: none; margin: 0; background: #000; border-radius: 8px; }
  #vidv .vrow .ph { display: flex; align-items: center; justify-content: center; color: var(--muted); font-size: 12px; text-align: center; padding: 8px; box-sizing: border-box; }
  #vidv .vrow .cap { min-width: 0; }
  #vidv .vrow .cap .top { display: flex; gap: 8px; align-items: center; flex-wrap: wrap; margin-top: 8px; font-size: 12px; color: var(--muted); }
  #vidv .vrow .cap .top:first-child { margin-top: 0; }
  #vidv .vrow .cap pre { margin: 4px 0 0; white-space: pre-wrap; word-break: break-word; font: inherit; line-height: 1.6; background: var(--bg); border: 1px solid var(--line); border-radius: 6px; padding: 6px 8px; }
  #vidv .vprog { font-size: 13px; margin-top: 8px; } #vidv .vprog .log { color: var(--muted); font-size: 12px; white-space: pre-wrap; margin-top: 4px; }
  @media (max-width: 640px) { #vidv .vrow { grid-template-columns: 1fr; } #vidv .vrow video, #vidv .vrow .ph { width: 100%; max-width: 260px; } }
  #links { font-size: 12.5px; color: var(--muted); margin-top: 6px; }
  #links a { margin-right: 12px; }
  /* 左侧栏：保存状态、阻塞推送的问题、分段目录、检查。桌面上独立一栏不随表单滚走；窄屏下吸在顶栏下面 */
  #bar .row { display: flex; gap: 6px; align-items: center; flex-wrap: wrap; margin: 0 6px 12px; }
  #alerts { display: flex; gap: 6px; flex-wrap: wrap; }
  #alerts:empty { display: none; }
  .sidehd { margin: 14px 8px 6px; font-size: 11px; letter-spacing: .08em; color: var(--muted); font-weight: 600; }
  #toc { display: flex; flex-direction: column; gap: 2px; }
  #toc:empty { display: none; }
  #toc .chip { width: 100%; justify-content: flex-start; border: 0; border-radius: 8px; background: transparent; padding: 6px 8px; font-size: 13px; text-align: left; white-space: normal; line-height: 1.35; }
  #toc .chip .lb { flex: 1; min-width: 0; }
  #toc .chip:hover { background: var(--panel2); }
  #toc .chip.cur { background: var(--accent-soft); color: var(--fg); font-weight: 600; }
  #checks { display: flex; flex-direction: column; gap: 2px; }
  #checks .ck { display: flex; gap: 8px; align-items: center; padding: 5px 8px; font-size: 13px; border-radius: 8px; }
  #checks .ck .n { margin-left: auto; font-size: 12px; color: var(--muted); }
  #checks .ck.warn .n { color: var(--warn); font-weight: 600; }
  .chip { display: inline-flex; gap: 5px; align-items: center; padding: 2px 9px; border: 1px solid var(--line2);
    border-radius: 999px; background: var(--panel); color: var(--fg); font: inherit; font-size: 12px; cursor: pointer; white-space: nowrap; }
  .chip:hover { border-color: var(--accent); }
  .chip.cur { border-color: var(--accent); color: var(--accent); }
  .chip.off { opacity: .45; text-decoration: line-through; }
  .chip.err { border-color: var(--err); color: var(--err); } .chip.warn { border-color: var(--warn); color: var(--warn); }
  .chip.ok { border-color: var(--ok); color: var(--ok); }
  .bd { font-size: 11px; font-weight: 700; line-height: 16px; min-width: 16px; padding: 0 5px; border-radius: 8px; text-align: center; }
  .bd.warn { background: var(--warn); color: #fff; } .bd.err { background: var(--err); color: #fff; }
  .bd.edit { background: var(--accent); color: var(--on-accent); }
  #meta { border: 1px solid var(--line); border-radius: 14px; background: var(--panel); padding: 10px 14px; margin-bottom: 16px; box-shadow: var(--shadow); }
  #meta:not(:has(#boxes > *)):not(:has(#links > *)) { display: none; }
  #state { flex: 1 1 160px; min-width: 0; font-size: 13px; color: var(--muted); overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
  #state.ok { color: var(--ok); } #state.dirty { color: var(--warn); }
  #state.err { color: var(--err); white-space: normal; max-height: 4.5em; overflow: auto; }
  .box { margin-top: 8px; padding: 8px 10px; border-radius: 8px; font-size: 13px; background: var(--panel2); white-space: pre-line; }
  .box.warn { border-left: 3px solid var(--warn); } .box.err { border-left: 3px solid var(--err); } .box.ok { border-left: 3px solid var(--ok); }
  .box a { color: var(--accent); }
  section { background: var(--panel); border: 1px solid var(--line); border-radius: 14px; padding: 16px 18px 8px; margin-bottom: 16px; box-shadow: var(--shadow); }
  section > h2 { margin: 0 0 12px; font: 600 16px/1.35 var(--serif); }
  .card { background: var(--panel2); border: 1px solid var(--line); border-radius: 12px; padding: 12px 12px 4px; margin-bottom: 12px; }
  .card .card { background: var(--panel); }
  .card input[type=text], .card textarea { background: var(--panel); }
  .top { display: flex; align-items: center; justify-content: space-between; margin-bottom: 8px; font-size: 12.5px; color: var(--muted); }
  .f { margin-bottom: 10px; padding-left: 8px; border-left: 2px solid transparent; }
  .f.changed { border-left-color: var(--warn); }
  .f.bad { border-left-color: var(--err); }
  .f.bad input, .f.bad textarea { border-color: var(--err); }
  .ferr { color: var(--err); font-size: 12px; margin-top: 3px; }
  @keyframes flash { from { background: rgba(184,134,47,.22); } to { background: transparent; } }
  .f.flash, .card.flash, section.flash { animation: flash 1.3s ease-out; }
  .f label { display: flex; gap: 8px; align-items: center; font-size: 12px; color: var(--muted); margin-bottom: 4px; }
  .f .rv { display: none; } .f.changed .rv { display: inline-block; }
  .ref { font-size: 12px; color: var(--muted); margin-bottom: 4px; }
  .stale { color: var(--warn); }
  .pair { display: grid; grid-template-columns: 1fr 1fr; gap: 8px; }
  .trio { display: grid; grid-template-columns: 70px 1fr; gap: 8px; }
  .gone { display: flex; justify-content: space-between; align-items: center; gap: 8px; padding: 8px 10px; margin-bottom: 10px;
    border: 1px dashed var(--line); border-radius: 8px; color: var(--muted); font-size: 13px; }
  .gone s { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }
  .nums { font-size: 12px; color: var(--warn); margin: -4px 0 8px 10px; }
  .chk { display: flex; gap: 6px; align-items: center; font-size: 13px; margin: 0 0 10px 10px; }
  @media (min-width: 901px) and (max-width: 1280px) { main { grid-template-columns: 176px minmax(330px, 1fr) minmax(360px, 1fr); } }
  @media (max-width: 900px) {
    html, body { height: auto; } body { display: block; } .app { display: block; }
    /* 导航条在窄屏下横过来放在最上面（不吸顶），省出竖向空间 */
    .rail { flex-direction: row; padding: 6px 10px; gap: 4px; overflow-x: auto; }
    .rail .logo { width: 30px; height: 30px; margin: 0 6px 0 0; flex: none; }
    .rail .nav { width: auto; display: flex; align-items: center; gap: 5px; padding: 6px 10px; flex: none; }
    .rail .nav svg { margin: 0; width: 17px; height: 17px; }
    main { display: block; } #right { height: 80vh; border-left: 0; border-top: 1px solid var(--line); }
    header { position: sticky; top: 0; z-index: 20; flex-wrap: nowrap; overflow-x: auto; gap: 8px; padding: 8px 12px; }
    header > * { flex: none; order: 10; }
    header .grow { display: none; }
    header select { max-width: 48vw; }
    .issuebox { order: 1; } #issue { max-width: 52vw; }
    #side { position: sticky; top: var(--hdr-h, 52px); z-index: 10; overflow: visible; border-right: 0; border-bottom: 1px solid var(--line);
      background: var(--bg); padding: 8px 12px; }
    #bar .row { margin: 0 0 6px; }
    .sidehd, #checks { display: none; }
    #toc { flex-direction: row; overflow-x: auto; gap: 6px; }
    #toc .chip { width: auto; flex: none; max-width: 46vw; white-space: nowrap; border: 1px solid var(--line2); background: var(--panel); border-radius: 999px; }
    #toc .chip .lb { overflow: hidden; text-overflow: ellipsis; }
    #left { padding: 12px 12px 40px; }
    /* 常用的放前面：选期、发布 / 推送，再是语言和视图；订阅频道、退出登录等排最后 */
    header h1 { order: 0; }
    #badge { order: 2; } #btnPublish { order: 3; } #btnPush { order: 4; } #segLang { order: 5; }
    #btnSync { order: 6; } #btnDiscard { order: 7; }
    #left { overflow: visible; }
    .btn { min-height: 38px; } .btn.small { min-height: 34px; padding: 4px 12px; } .chip { min-height: 34px; }
    select, input[type=text], textarea { font-size: 16px; }
  }
  @media (max-width: 600px) { header h1 { display: none; } }
</style>
</head>
<body>
<nav class="rail" aria-label="页面">
  <a class="logo" href="/" title="NeuronX 编辑台">N</a>
  <a class="nav on" href="/" aria-current="page"><svg viewBox="0 0 24 24"><path d="M4 20h4L19 9l-4-4L4 16z"/><path d="M13 7l4 4"/></svg>改稿</a>
  <a class="nav" href="/metrics"><svg viewBox="0 0 24 24"><path d="M4 20V10M10 20V4M16 20v-7M22 20H2"/></svg>数据</a>
  <a class="nav" href="/sources"><svg viewBox="0 0 24 24"><path d="M4 11a9 9 0 0 1 9 9M4 4a16 16 0 0 1 16 16"/><circle cx="5" cy="19" r="1.5"/></svg>订阅频道</a>
  <span class="grow"></span>
  <button class="nav" onclick="logout()"><svg viewBox="0 0 24 24"><path d="M15 4h4v16h-4M10 8l-4 4 4 4M6 12h10"/></svg>退出登录</button>
</nav>
<div class="app">
<header id="hdr">
  <h1>编辑台</h1>
  <span class="issuebox">
    <button class="arrow" id="prevIssue" onclick="stepIssue(1)" title="上一期（更早的一期）">‹</button>
    <select id="issue" title="选一期" onchange="loadIssue(this.value)"></select>
    <button class="arrow" id="nextIssue" onclick="stepIssue(-1)" title="下一期（更新的一期）">›</button>
  </span>
  <span id="badge"></span>
  <button class="btn ghost" id="btnSync" onclick="boot(true)" title="从 GitHub 取最新版本">同步</button>
  <span class="grow"></span>
  <span class="seg" id="segLang">
    <button class="btn" id="lang_zh" onclick="setLang('zh')">中文</button><button class="btn" id="lang_en" onclick="setLang('en')">English</button>
  </span>
  <button class="btn ghost danger" id="btnDiscard" onclick="discard()" disabled>丢弃本机改动</button>
  <button class="btn" id="btnPush" onclick="push(false)" disabled>推送改动（不发布）</button>
  <label class="chk" id="videoOpt" hidden title="发布成功后另起工作流出日播：旁白 mp3 进播客订阅源，合成的视频传 YouTube（隐私取仓库变量 YOUTUBE_PRIVACY）。不勾就只发文字日报"><input type="checkbox" id="chkVideo" checked> 同时出日播</label>
  <button class="btn primary" id="btnPublish" onclick="push(true)" hidden>发布这期</button>
</header>
<main>
  <aside id="side">
    <div id="bar">
      <div class="row"><span id="state">载入中…</span><span id="alerts"></span></div>
      <div class="sidehd">这一期</div>
      <nav id="toc" aria-label="分段目录"></nav>
    </div>
    <div class="sidehd">检查</div>
    <div id="checks"></div>
  </aside>
  <div id="left">
    <div id="meta">
      <div id="links"></div>
      <div id="boxes"></div>
    </div>
    <div id="form"></div>
  </div>
  <div id="right">
    <div id="ptabs">
      <span class="seg" id="segView" title="右边显示什么">
        <button class="btn" id="view_web" onclick="setView('web')">网页</button><button class="btn" id="view_x" onclick="setView('x')">X thread</button><button class="btn" id="view_xhs" onclick="setView('xhs')">小红书</button><button class="btn" id="view_video" onclick="setView('video')">视频</button><button class="btn" id="view_pod" onclick="setView('pod')">播客</button>
      </span>
    </div>
    <div id="views"><iframe id="pv" title="预览" sandbox="allow-same-origin allow-popups allow-popups-to-escape-sandbox"></iframe><div id="xv" hidden></div><div id="xhsv" hidden><div id="xhs_t"></div><div id="xhs_i"></div></div><div id="vidv" hidden></div><div id="podv" hidden></div></div>
  </div>
</main>
</div>

<script>
const $ = (id) => document.getElementById(id);
let ISSUES = [], DATE = null, BASE = null, STATUS = '', LANG = 'zh';
let BLOB = '';            // 表单和预览所依据的线上版本；推送时带上，线上变了后台就拒绝
let STALE = false;        // 后台现在读到的线上版本已经不是 BLOB（别的窗口同步过）
let UNSAVED = false;      // 有改动还没成功存到本机
let P = {set: {}, remove: [], take: null};          // 相对线上版本的全部修改
let LAST = {changes: 0, notes: [], conflicts: [], errors: [], stale_en: 0};
let RESULT = null, WARNING = '', GH = true, ACTIONS = '';
let VIEW = 'web';         // 右边显示：网页预览 / X thread / 小红书 / 视频
let VIDEO = null, VBUSY = false, VMSG = '', VERR = '';   // 这期视频的状态（/api/video）、操作中、提示 / 错误
let VPOLL = null;          // 出竖屏时轮询进度的定时器
let VSET = {}, VREM = [], vtimer = null, VSAVING = false;  // 分镜板：本页上改过的旁白（镜头号 → 文字）、删掉的镜头号、保存去抖
let XIMG = null, XHS_BUSY = false, XERR = '';   // 小红书卡片图：{date, key, cards, warns}；出图中；出图失败的原因
let LINKS = {}, CAN_TRANSLATE = false, TRANSLATED = null;
let XSTATE = {}, XRESULT = null, XBUSY = false;   // 这一期两种语言的 X 发帖记录 / 最近一次触发的结果 / 触发中
let timer = null, busy = false, chain = Promise.resolve(), TRIGGERED_AT = 0;
let NUMS = {};            // 条目标题 → 流水线标出要核对的数字（目录里的警告数用）
let CUR = null;           // 正在改的字段（中文版路径）：预览里会给它描边
let PV_KEEP = null;       // 整页重载预览之前记下的位置，载入完回到同一处
let CURSEC = '';          // 左边现在读到哪一段（目录高亮）

function esc(s){
  return (s == null ? '' : String(s)).replace(/&/g,'&amp;').replace(/</g,'&lt;').replace(/>/g,'&gt;')
    .replace(/"/g,'&quot;').replace(/'/g,'&#39;');
}
const plain = (s) => String(s || '').replace(/<[^>]+>/g, '');
const norm = (s) => String(s || '').split(/\s+/).filter(Boolean).join(' ');

// 调后台接口：带 body = POST（必须是 JSON）；会话过期（401）→ 回登录页
async function api(path, body){
  const opt = body === undefined ? {} :
    {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(body)};
  const r = await fetch(path, opt);
  if (r.status === 401) { location.replace('/login'); throw new Error('登录已过期，请重新登录'); }
  return r.json();
}
async function logout(){
  try { await api('/api/logout', {}); } catch (e) {}
  location.replace('/login');
}

// ── 取值 ──
function baseVal(path){
  let n = BASE;
  for (const p of path.split('.')) { if (n == null) return ''; n = n[/^\d+$/.test(p) ? +p : p]; }
  return typeof n === 'string' ? n : (n == null ? '' : String(n));
}
const val = (path) => (path in P.set ? P.set[path] : baseVal(path));
const enPath = (path) => path.startsWith('watchlist.') ? path.replace('watchlist.', 'watchlist_en.') : path + '_en';
const removed = (path) => P.remove.includes(path);
function baseTake(){
  const t = (BASE && typeof BASE.my_take === 'object' && BASE.my_take) || {};
  return {zh: norm(t.zh), en: norm(t.en), approved: t.approved === true};
}
const curTake = () => P.take || baseTake();

// ── 表单 ──
// o.rows：多行；o.zhOnly：没有英文版的字段（链接 / 来源 / emoji），英文模式下不显示
function field(path, label, o = {}){
  if (LANG === 'en' && o.zhOnly) return '';
  const p = LANG === 'en' ? enPath(path) : path;
  const v = val(p);
  let ref = '';
  if (LANG === 'en') {
    const stale = (path in P.set) && !(p in P.set) ? ' <span class="stale">· 中文改过，英文还没改</span>' : '';
    ref = `<div class="ref">中文：${esc(plain(val(path))) || '（空）'}${stale}</div>`;
  }
  const input = o.rows
    ? `<textarea rows="${o.rows}" data-path="${p}">${esc(v)}</textarea>`
    : `<input type="text" data-path="${p}" value="${esc(v)}">`;
  return `<div class="f ${p in P.set ? 'changed' : ''}" data-anchor="${path}"><label>${esc(label)}${LANG === 'en' ? '（英文）' : ''}
    <button class="btn small rv" data-act="revert" data-path="${p}" title="改回线上的文字">还原</button></label>${ref}${input}</div>`;
}
function gone(path, what, title){
  return `<div class="gone"><s>已删除${what}：${esc(plain(title))}</s>
    <button class="btn small" data-act="restore" data-path="${path}">恢复</button></div>`;
}
const delBtn = (path, text) => `<button class="btn small danger" data-act="remove" data-path="${path}">${text}</button>`;

function render(){
  if (!BASE) { $('form').innerHTML = ''; return; }
  const nums = {};
  for (const c of ((BASE.pipeline || {}).check_numbers || [])) if (c && c.title) nums[c.title] = (c.numbers || []).join('、');
  NUMS = nums;
  const h = [];

  h.push(`<section id="sec-head" data-anchor="sec-head"><h2>标题与速览</h2>${field('headline', '大标题')}${field('subhead', '副标题')}${field('tldr', '速览', {rows: 5})}</section>`);

  const t = curTake(), bt = baseTake();
  const takeChanged = (k) => (P.take && P.take[k] !== bt[k]) ? 'changed' : '';
  h.push(`<section id="sec-take" data-anchor="sec-take"><h2>我的判断 <span class="ref">${bt.approved ? '线上：已批准，对外显示' : '线上：草稿，不对外显示'}</span></h2>
    <div class="f ${takeChanged('zh')}" data-anchor="take.zh"><label>中文</label><textarea rows="3" data-take="zh">${esc(t.zh)}</textarea></div>
    <div class="f ${takeChanged('en')}" data-anchor="take.en"><label>English</label><textarea rows="3" data-take="en">${esc(t.en)}</textarea></div>
    <label class="chk"><input type="checkbox" data-take="approved" ${t.approved ? 'checked' : ''}> 批准：以我的名义对外显示（不勾 = 读者看不到这段）</label></section>`);

  (BASE.themes || []).forEach((th, i) => {
    const tp = `themes.${i}`;
    if (removed(tp)) { h.push(`<div id="sec-t${i}" data-anchor="${tp}">${gone(tp, '专题', th.title)}</div>`); return; }
    const items = (th.items || []).map((it, j) => {
      const ip = `${tp}.items.${j}`;
      if (removed(ip)) return gone(ip, '条目', it.title);
      const warn = nums[it.title] ? `<div class="nums">⚠️ 请核对数字：${esc(nums[it.title])}</div>` : '';
      return `<div class="card" data-anchor="${ip}"><div class="top"><span>条目 ${j + 1}${/^https?:\/\//i.test(it.url || '') ? ` · <a href="${esc(it.url)}" target="_blank" rel="noopener" style="color:var(--accent)">原文</a>` : ''}</span>${delBtn(ip, '删除这条')}</div>
        ${warn}${field(ip + '.title', '标题')}${field(ip + '.summary', '正文', {rows: 4})}
        <div class="pair">${field(ip + '.tag', '标签')}${field(ip + '.source', '来源', {zhOnly: true})}</div>
        ${field(ip + '.url', '链接', {zhOnly: true})}</div>`;
    }).join('');
    h.push(`<section id="sec-t${i}" data-anchor="${tp}"><div class="top"><b style="color:var(--fg)">专题 ${i + 1}</b>${delBtn(tp, '删除整个专题')}</div>
      <div class="trio">${field(tp + '.emoji', 'emoji', {zhOnly: true}) || '<span></span>'}${field(tp + '.title', '专题标题')}</div>
      ${field(tp + '.lead', '导语', {rows: 2})}${items}${field(tp + '.analysis', '深度解读', {rows: 3})}</section>`);
  });

  const kws = (BASE.keywords || []).map((kw, i) => {
    const kp = `keywords.${i}`;
    if (removed(kp)) return gone(kp, '关键词', kw.term);
    return `<div class="card" data-anchor="${kp}"><div class="top"><span>关键词 ${i + 1}</span>${delBtn(kp, '删除')}</div>
      ${field(kp + '.term', '词')}${field(kp + '.desc', '解释', {rows: 2})}</div>`;
  }).join('');
  if (kws) h.push(`<section id="sec-kw" data-anchor="sec-kw"><h2>关键词</h2>${kws}</section>`);

  const wl = (BASE.watchlist || []).map((w, i) => {
    const wp = `watchlist.${i}`;
    if (removed(wp)) return gone(wp, '', w);
    if (LANG === 'en' && !(Array.isArray(BASE.watchlist_en) && i < BASE.watchlist_en.length))
      return `<div class="card"><div class="ref">中文：${esc(val(wp))} · 这一条没有英文版</div></div>`;
    return `<div class="card"><div class="top"><span>第 ${i + 1} 条</span>${delBtn(wp, '删除')}</div>${field(wp, '接下来看什么', {rows: 2})}</div>`;
  }).join('');
  if (wl) h.push(`<section id="sec-wl" data-anchor="sec-wl"><h2>观察清单</h2>${wl}</section>`);

  $('form').innerHTML = h.join('');
  document.querySelectorAll('#form textarea').forEach(grow);
  markFieldErrors();
  renderToc();
  spyLater();
}
function grow(el){ el.style.height = 'auto'; el.style.height = (el.scrollHeight + 2) + 'px'; }

function setField(path, value){
  if (value.trim() === baseVal(path).trim()) delete P.set[path]; else P.set[path] = value;
}
function readTake(){
  const q = (k) => document.querySelector(`[data-take="${k}"]`);
  const t = {zh: norm(q('zh').value), en: norm(q('en').value), approved: q('approved').checked};
  const b = baseTake();
  P.take = (t.zh === b.zh && t.en === b.en && t.approved === b.approved) ? null : t;
  for (const k of ['zh', 'en']) q(k).closest('.f').classList.toggle('changed', !!P.take && t[k] !== b[k]);
}
$('form').addEventListener('input', (e) => {
  const el = e.target;
  if (el.dataset.path) {
    setField(el.dataset.path, el.value);
    el.closest('.f').classList.toggle('changed', el.dataset.path in P.set);
  } else if (el.dataset.take) readTake();
  else return;
  if (el.tagName === 'TEXTAREA') grow(el);
  schedule();
});
$('form').addEventListener('click', (e) => {
  const b = e.target.closest('[data-act]');
  if (!b) return;
  const path = b.dataset.path;
  if (b.dataset.act === 'revert') delete P.set[path];
  else if (b.dataset.act === 'remove') { if (!removed(path)) P.remove.push(path); }
  else if (b.dataset.act === 'restore') P.remove = P.remove.filter((x) => x !== path);
  const a = formAnchor();
  render(); restoreFormAnchor(a);
  schedule(0);
});

// ── 导航：吸顶条、分段目录、表单 ↔ 预览联动 ──
const MOBILE = window.matchMedia('(max-width: 900px)');
const isMobile = () => MOBILE.matches;
// 窄屏下整页在滚、顶栏和目录条都吸顶；桌面下是改稿栏自己在滚（目录在旁边一栏，不占它的高度）
const viewTop = () => isMobile() ? $('hdr').offsetHeight + $('side').offsetHeight
                                 : $('left').getBoundingClientRect().top;
function setHdrVar(){ document.documentElement.style.setProperty('--hdr-h', $('hdr').offsetHeight + 'px'); }
function scrollFormTo(el, off = 10, smooth = true){
  const d = el.getBoundingClientRect().top - viewTop() - off;
  const opt = {top: d, behavior: smooth ? 'smooth' : 'auto'};
  if (isMobile()) window.scrollBy(opt); else $('left').scrollBy(opt);
}
const flash = (el) => { el.classList.remove('flash'); void el.offsetWidth; el.classList.add('flash'); setTimeout(() => el.classList.remove('flash'), 1400); };
// 重画表单（切语言 / 刷新 / 删除条目）前后，用「视野顶部的那个字段」定位，不跳回顶部
function formAnchor(){
  if (!BASE) return null;
  const top = viewTop();
  for (const el of $('form').querySelectorAll('.f[data-anchor]')) {
    const r = el.getBoundingClientRect();
    if (r.bottom > top + 4) return {id: el.dataset.anchor, off: r.top - top};
  }
  return null;
}
function restoreFormAnchor(a){
  if (!a) return;
  let id = a.id, el = null;
  // 这个字段在新的状态下不存在（比如英文版没有「链接」输入框）：退到它所在的卡片 / 专题
  for (;;) {
    el = $('form').querySelector(`[data-anchor="${id}"]`);
    if (el || !id.includes('.')) break;
    id = id.slice(0, id.lastIndexOf('.'));
  }
  if (!el) return;
  const d = el.getBoundingClientRect().top - viewTop() - (id === a.id ? a.off : 0);
  if (isMobile()) window.scrollBy(0, d); else $('left').scrollBy(0, d);
}
const basePathOf = (p) => p.startsWith('watchlist_en.') ? p.replace('watchlist_en.', 'watchlist.') : p.replace(/_en$/, '');
// 路径属于哪一段（目录用）
function secOf(path){
  const m = /^themes\.(\d+)(\.|$)/.exec(path);
  if (m) return 'sec-t' + m[1];
  if (/^keywords(\.|$)/.test(path)) return 'sec-kw';
  if (/^watchlist(_en)?(\.|$)/.test(path)) return 'sec-wl';
  return path === 'take' ? 'sec-take' : 'sec-head';
}
function renderToc(){
  if (!BASE) { setHtml($('toc'), ''); return; }
  const warn = {}, edit = {}, err = {};
  const inc = (o, k) => { o[k] = (o[k] || 0) + 1; };
  (BASE.themes || []).forEach((th, i) => (th.items || []).forEach((it, j) => {
    if (NUMS[it.title] && !removed(`themes.${i}`) && !removed(`themes.${i}.items.${j}`)) inc(warn, 'sec-t' + i);
  }));
  Object.keys(P.set).forEach((p) => inc(edit, secOf(p)));
  P.remove.forEach((p) => inc(edit, secOf(p)));
  if (P.take) inc(edit, 'sec-take');
  Object.keys(LAST.error_paths || {}).forEach((p) => inc(err, secOf(p)));
  // 目录用全名（专题名本身）：桌面上是竖排一栏，放得下；窄屏横排时 CSS 截断
  const chips = [{id: 'sec-head', label: '标题与速读'}, {id: 'sec-take', label: '我的判断'}];
  (BASE.themes || []).forEach((th, i) => chips.push({id: 'sec-t' + i, label: plain(th.title) || '专题' + (i + 1), tip: '专题' + (i + 1), off: removed(`themes.${i}`)}));
  if ((BASE.keywords || []).length) chips.push({id: 'sec-kw', label: '关键词'});
  if ((BASE.watchlist || []).length) chips.push({id: 'sec-wl', label: '观察清单'});
  setHtml($('toc'), chips.map((c) => {
    const tip = [c.tip, err[c.id] && `${err[c.id]} 处没保存`, warn[c.id] && `${warn[c.id]} 条有数字要核对`,
                 edit[c.id] && `${edit[c.id]} 处改动`, c.off && '已删除'].filter(Boolean).join(' · ');
    return `<button class="chip ${c.off ? 'off' : ''}" data-toc="${c.id}" title="${esc(tip || c.label)}"><span class="lb">${esc(c.label)}</span>`
      + (err[c.id] ? `<b class="bd err">${err[c.id]}</b>` : '') + (warn[c.id] ? `<b class="bd warn">${warn[c.id]}</b>` : '')
      + (edit[c.id] ? `<b class="bd edit">${edit[c.id]}</b>` : '') + '</button>';
  }).join(''));
  markCurChip();
  renderChecks();
}
// 左栏「检查」：流水线留下的质量信息（请核对数字、链接页面对不上正文、事实核对），只读；详情在 Actions 的 Summary
function renderChecks(){
  const p = (BASE && BASE.pipeline) || {}, fc = p.fact_check || null, rows = [];
  const nums = (p.check_numbers || []).length, weak = (p.weak_links || []).length;
  rows.push(['请核对数字', nums, (p.check_numbers || []).map((c) => `${plain(c.title)}：${(c.numbers || []).join('、')}`).join('\n')]);
  rows.push(['链接对不上', weak, (p.weak_links || []).map((w) => `${plain(w.title)} → ${w.url}`).join('\n')]);
  rows.push(['事实核对', fc ? `${fc.flagged || 0}` : '—', fc ? `${fc.mode} 模式：核对 ${fc.checked || 0} 条，有问题 ${fc.flagged || 0} 条，拿掉 ${fc.dropped || 0} 条` : '这一期没跑事实核对']);
  setHtml($('checks'), BASE && BASE.pipeline ? rows.map(([k, n, t]) =>
    `<div class="ck ${n && n !== '—' && n !== '0' ? 'warn' : ''}" title="${esc(t || '没有')}">${esc(k)}<span class="n">${esc(String(n))}</span></div>`).join('')
    : '<div class="ck" title="v1 流水线或老期次没有这些记录">没有质量记录<span class="n">—</span></div>');
}
// 阻塞推送 / 需要留意的事，常驻在吸顶条里（详细说明还在左栏最上面）
function renderAlerts(){
  const n = (a) => (a || []).length, al = [];
  if (STALE) al.push(['err', '线上已更新', '']);
  if (n(LAST.conflicts)) al.push(['err', `${n(LAST.conflicts)} 处冲突`, '']);
  if (n(LAST.errors)) al.push(['err', `${n(LAST.errors)} 处没保存`, Object.keys(LAST.error_paths || {})[0] || '']);
  if (LAST.stale_en) al.push(['warn', `${LAST.stale_en} 处英文没跟上`, '']);
  if (RESULT) al.push([RESULT.ok ? 'ok' : 'err', RESULT.ok ? '推送结果' : '推送有问题', '']);
  setHtml($('alerts'), al.map(([k, t, go]) => `<button class="chip ${k}" data-goto="${esc(go)}" title="点一下查看">${esc(t)}</button>`).join(''));
}
// 没存上的字段：在字段下面标红并说明原因
function markFieldErrors(){
  const ep = LAST.error_paths || {};
  document.querySelectorAll('#form .f').forEach((f) => {
    const inp = f.querySelector('input[data-path], textarea[data-path]');
    const msg = inp ? ep[inp.dataset.path] : '';
    f.classList.toggle('bad', !!msg);
    let e = f.querySelector('.ferr');
    if (msg) { if (!e) { e = document.createElement('div'); e.className = 'ferr'; f.appendChild(e); } e.textContent = msg; }
    else if (e) e.remove();
  });
}
function markCurChip(){
  let cur = null;
  $('toc').querySelectorAll('.chip').forEach((c) => { const on = c.dataset.toc === CURSEC; c.classList.toggle('cur', on); if (on) cur = c; });
  const t = $('toc');
  if (cur && isMobile() && (cur.offsetLeft < t.scrollLeft || cur.offsetLeft + cur.offsetWidth > t.scrollLeft + t.clientWidth))
    t.scrollLeft = Math.max(0, cur.offsetLeft - 24);
}
function spy(){
  const secs = [...$('form').children].filter((e) => /^sec-/.test(e.id)), line = viewTop() + 24;
  let cur = secs.length ? secs[0].id : '';
  for (const e of secs) { if (e.getBoundingClientRect().top <= line) cur = e.id; else break; }
  if (cur !== CURSEC) { CURSEC = cur; markCurChip(); }
}
let spyQueued = false;
const spyLater = () => { if (!spyQueued) { spyQueued = true; requestAnimationFrame(() => { spyQueued = false; spy(); }); } };
$('left').addEventListener('scroll', spyLater); window.addEventListener('scroll', spyLater);
window.addEventListener('resize', setHdrVar);
$('bar').addEventListener('click', (e) => {
  const t = e.target.closest('[data-toc]'), g = e.target.closest('[data-goto]');
  if (t) { const el = $(t.dataset.toc); if (el) { scrollFormTo(el, 8); flash(el); } }
  else if (g) {
    if (g.dataset.goto) jumpToError(g.dataset.goto);
    else scrollFormTo($('meta').hidden ? $('form') : $('meta'), 8);
  }
});

// 跳到某个输入框：滚到眼前、聚焦（手机上不聚焦，免得弹键盘）、闪一下
function focusInput(sel){
  const el = document.querySelector(sel);
  if (!el) return false;
  const box = el.closest('.f') || el;
  scrollFormTo(box, 56);
  if (!isMobile()) el.focus({preventScroll: true});
  flash(box);
  return true;
}
// base：预览里标记的路径（中文版路径）。当前是英文版就跳英文栏；这个字段在当前语言下没有输入框就落到它所在的卡片 / 专题
function gotoField(base){
  if (base === 'take') return focusInput(`#form textarea[data-take="${LANG === 'en' ? 'en' : 'zh'}"]`);
  const p = LANG === 'en' ? enPath(base) : base;
  if (focusInput(`#form input[data-path="${p}"], #form textarea[data-path="${p}"]`)) return true;
  let q = base;
  while (q.includes('.')) {
    q = q.slice(0, q.lastIndexOf('.'));
    const el = $('form').querySelector(`[data-anchor="${q}"]`);
    if (el) { scrollFormTo(el, 12); flash(el); return true; }
  }
  return false;
}
// 出错的字段可能在另一种语言里：先切过去再跳
function jumpToError(path){
  const en = /_en($|\.)/.test(path);
  if (en !== (LANG === 'en')) setLang(en ? 'en' : 'zh');
  focusInput(`#form input[data-path="${path}"], #form textarea[data-path="${path}"]`);
}
$('form').addEventListener('focusin', (e) => {
  const el = e.target;
  let base = null;
  if (el.dataset && el.dataset.path && el.tagName !== 'BUTTON') base = basePathOf(el.dataset.path);
  else if (el.dataset && el.dataset.take) base = 'take';
  if (!base) return;
  CUR = base; markPreview(true);
});

// ── 预览里的联动：给正在改的字段描边并滚到眼前；点预览里的文字 = 跳到对应输入框 ──
const PV_CSS = '[data-desk]:hover:not(:has([data-desk]:hover)){outline:1px dashed #b8862f;outline-offset:3px;cursor:pointer;border-radius:3px}'
  + '.desk-cur{outline:2px solid #b8862f!important;outline-offset:3px;border-radius:3px}';
const formFocused = () => !!document.activeElement && $('form').contains(document.activeElement)
  && /^(INPUT|TEXTAREA)$/.test(document.activeElement.tagName);
function markPreview(scroll){
  let doc;
  try { doc = $('pv').contentDocument; } catch (e) { return; }
  if (!doc || !doc.body) return;
  doc.querySelectorAll('.desk-cur').forEach((n) => n.classList.remove('desk-cur'));
  if (!CUR || VIEW !== 'web') return;
  const el = doc.querySelector(`[data-desk="${CUR}"]`);
  if (!el) return;
  el.classList.add('desk-cur');
  if (scroll && !isMobile()) revealIn(doc, el);
}
// 已经在视野里就不动；不在就滚到视野中间（太高的段落对齐到顶部）
function revealIn(doc, el){
  const se = doc.scrollingElement, vh = doc.defaultView.innerHeight, r = el.getBoundingClientRect();
  const tall = r.height > vh - 120;                        // 比视野还高的长段落：露出一部分就算在视野里，别反复拉回去
  if (tall ? (r.top < vh - 24 && r.bottom > 56) : (r.top >= 56 && r.bottom <= vh - 24)) return;
  const want = tall ? r.top - 72 : r.top - (vh - r.height) / 2;
  se.scrollTo({top: se.scrollTop + want, behavior: 'smooth'});
}
function pvAnchor(){
  try {
    const doc = $('pv').contentDocument;
    for (const el of doc.querySelectorAll('[data-desk]')) {
      const r = el.getBoundingClientRect();
      if (r.bottom > 24) return {p: el.dataset.desk, off: r.top, top: doc.scrollingElement.scrollTop};
    }
    return {p: '', off: 0, top: doc.scrollingElement.scrollTop};
  } catch (e) { return null; }
}
function onPreviewClick(e){
  if (VIEW !== 'web' || !e.target.closest) return;
  if (e.target.closest('a[href]')) return;                       // 原文链接照常打开
  if (e.view && e.view.getSelection && String(e.view.getSelection())) return;   // 正在选字，不跳
  const hit = e.target.closest('[data-desk]');
  if (hit) gotoField(hit.dataset.desk);
}

// ── 存本机草稿 + 预览 ──
function schedule(ms = 450){ UNSAVED = true; clearTimeout(timer); timer = setTimeout(() => sync(), ms); setState('保存中…'); }
// 排队执行：同一时间只有一个保存请求在路上，后台收到的顺序就是你改的顺序（否则慢的旧请求可能盖掉新的）。
// 返回 true = 页面上的改动全都存上了（有填得不合格、被跳过的字段也算没存全）。
function sync(o = {}){
  clearTimeout(timer); timer = null;
  const run = chain.then(() => doSync(o));
  chain = run.catch(() => {});
  return run;
}
async function doSync(o){
  if (!DATE) return false;
  const date = DATE;
  try {
    const j = await api('/api/issue/draft', {date, set: P.set, remove: P.remove, take: P.take,
                                             lang: LANG, accept_base: !!o.accept});
    if (date !== DATE) return false;         // 等回音的工夫已经换了一期：这份结果不属于现在的页面
    if (!j.ok) {
      setState('没有保存：' + j.error, 'err');
      $('btnDiscard').disabled = false;      // 存不上的时候，至少还能丢弃本机改动重来
      return false;
    }
    if (o.accept) { P = j.draft; render(); } // 「以我的为准」会丢掉线上已不存在的位置，表单跟着刷新
    LAST = j;
    STALE = j.blob !== BLOB;
    const clean = !(j.errors || []).length;
    UNSAVED = !clean || !!timer;
    markFieldErrors();
    showPreview(j.html, o.full, o.keep);
    renderX();
    renderXhs();
    renderMeta();
    return clean;
  } catch (e) { setState('请求出错：' + e, 'err'); return false; }
}
// 预览里只留 http(s) 的外链，其余一律去掉 href：内容来自外部素材，别让奇怪的协议能被点到；
// 「返回归档」之类的站内相对链接在编辑台里也没有对应页面。
function scrubLinks(doc){
  doc.querySelectorAll('[href]').forEach((a) => {
    if (a.tagName !== 'BASE' && !/^https?:\/\//i.test(a.getAttribute('href') || '')) a.removeAttribute('href');
  });
}
$('pv').addEventListener('load', () => {
  try {
    const doc = $('pv').contentDocument;
    scrubLinks(doc);
    if (!doc.getElementById('desk-style')) {
      const st = doc.createElement('style'); st.id = 'desk-style'; st.textContent = PV_CSS; doc.head.appendChild(st);
    }
    doc.addEventListener('click', onPreviewClick);          // srcdoc 每次载入都是新文档，不会重复挂
    if (PV_KEEP) {                                           // 整页重载（切语言等）：回到重载前看的那一处
      const a = PV_KEEP; PV_KEEP = null;
      const el = a.p && doc.querySelector(`[data-desk="${a.p}"]`), se = doc.scrollingElement;
      se.scrollTop = el ? se.scrollTop + el.getBoundingClientRect().top - a.off : a.top;
    }
    markPreview(false);
  } catch (e) {}
});
function showPreview(html, full, keep){
  const f = $('pv');
  try {
    const doc = f.contentDocument;
    if (!full && f.dataset.lang === LANG && doc && doc.body && doc.body.childElementCount) {
      // 只换正文，滚动位置不动（整页重载会跳回顶部）
      doc.body.innerHTML = new DOMParser().parseFromString(html, 'text/html').body.innerHTML;
      scrubLinks(doc);
      markPreview(formFocused());                            // 换了正文，描边要重新打；正在改的话顺便确保它在视野里
      return;
    }
  } catch (e) {}
  PV_KEEP = keep ? pvAnchor() : null;                        // 不要求保持位置就清掉，别把上一次的留到下一次载入
  f.dataset.lang = LANG; f.srcdoc = html;
}
// 右边的 X thread：按现在的内容（含你没推送的改动）现算，和发布后工作流写进仓库的那份是同一个函数
function renderX(){
  const x = LAST.x || {tweets: [], warns: []};
  const h = [`<div id="xpanel"></div><h3>X thread（${LANG === 'en' ? 'English' : '中文'}）</h3>
    <div class="ref" style="margin-bottom:12px">逐条复制去发，外链只在最后一条。「我的判断」批准了才会进 thread。
    ${x.cover ? `第 1 条配图：<a href="${esc(x.cover)}" target="_blank" rel="noopener">封面图</a>。` : ''}
    ${LINKS.x_file ? `发布后同样的内容也存在仓库里：<a href="${esc(LINKS.x_file)}" target="_blank" rel="noopener">x_thread 文件</a>。` : ''}</div>`];
  if ((x.warns || []).length) h.push(`<div class="box warn" style="margin:0 0 12px">${esc(x.warns.join('\n'))}</div>`);
  (x.tweets || []).forEach((t, i) => {
    h.push(`<div class="tw"><div class="top"><span class="${t.len > (x.limit || 280) ? 'over' : ''}">${i + 1}/${x.tweets.length} · ${t.len}/${x.limit || 280}</span>
      <button class="btn small" data-copy="${i}">复制</button></div><pre>${esc(t.text)}</pre></div>`);
  });
  $('xv').innerHTML = h.join('');
  renderXPanel();
}
// 发 X 的面板：这一期发过没有、演练 / 真发两个按钮。真发用的是线上（origin/main）的版本，不是这里还没推送的改动
function xCost(tweets){ return tweets.reduce((a, t) => a + (/https?:\/\//.test(t.text) ? 0.20 : 0.015), 0); }
function renderXPanel(){
  const el = $('xpanel'); if (!el) return;
  const st = XSTATE[LANG] || {}, name = LANG === 'en' ? '英文' : '中文';
  const tws = (LAST.x || {}).tweets || [];
  const stuck = busy || XBUSY || STALE || (LAST.conflicts || []).length > 0 || (LAST.errors || []).length > 0;
  const why = [];
  if (STATUS === 'draft') why.push('这一期还没发布，先「发布这期」');
  if (LAST.changes) why.push('本机有没推送的改动：发 X 用线上版本，先「推送改动」，约 2 分钟后同步再发');
  if (STALE) why.push('线上版本已更新，先点「同步」');
  if (st.posted) why.push(`${name} thread 已经发过了`);
  if (!tws.length) why.push(`没有${name} thread 可发`);
  const canPost = GH && !stuck && !why.length;
  const lines = [];
  if (st.posted) lines.push(`<div class="box ok">${name} thread 已发完（${st.count} 条${st.at ? ' · ' + esc(st.at) : ''}）：${st.urls.map((u, i) => `<a href="${esc(u)}" target="_blank" rel="noopener">${i + 1}</a>`).join(' · ')}</div>`);
  else if (st.partial) lines.push(`<div class="box warn">${name} thread 只发了 ${st.count}/${st.total} 条（${st.urls.map((u, i) => `<a href="${esc(u)}" target="_blank" rel="noopener">${i + 1}</a>`).join(' · ')}）。再点「真发」会从第 ${st.count + 1} 条接着发。</div>`);
  if (!GH) lines.push('<div class="box warn">gh 命令行没装或没登录：到 GitHub 的「发 X thread」表单手动运行。</div>');
  if (XRESULT && XRESULT.date === DATE && XRESULT.lang === LANG) lines.push(`<div class="box ${XRESULT.ok ? 'ok' : 'err'}">${esc(XRESULT.text)}${XRESULT.url ? `\n<a href="${esc(XRESULT.url)}" target="_blank" rel="noopener">在 GitHub 上看这次运行</a>` : ''}</div>`);
  el.innerHTML = `<div style="margin:0 0 14px">
    <button class="btn" data-xpost="dry-run" ${!GH || stuck ? 'disabled' : ''} title="只在 GitHub 上列出将发的每一条和费用，不发，不花钱">演练（不发出）</button>
    <button class="btn primary" data-xpost="post" ${canPost ? '' : 'disabled'}>真发到 X${tws.length ? `（约 $${xCost(tws).toFixed(2)}）` : ''}</button>
    ${!canPost && why.length ? `<div class="ref" style="margin-top:6px">真发不可用：${esc(why.join('；'))}</div>` : ''}
    ${lines.join('')}</div>`;
}
async function postX(mode){
  if (XBUSY || busy || !DATE) return;
  XBUSY = true; XRESULT = null; renderXPanel();
  const keep = [$('state').textContent, $('state').className];
  try {
    if (!(await sync())) return;                  // 先把手上的改动存完，再按最新状态判断能不能发
    renderXPanel();
    const tws = (LAST.x || {}).tweets || [], st = XSTATE[LANG] || {}, name = LANG === 'en' ? '英文' : '中文';
    if (mode === 'post') {
      if (STATUS === 'draft' || LAST.changes || STALE || st.posted || !tws.length) {
        XRESULT = {ok: false, text: '现在的状态已经不能真发了（见上方「真发不可用」），没有触发。', date: DATE, lang: LANG};
        return;
      }
      const lines = [`真发 ${DATE} 的${name} X thread？`, '',
        `· 共 ${tws.length} 条，估算费用约 $${xCost(tws).toFixed(2)}（按 X 按量计费；以账户实际扣费为准）`,
        '· 发的是线上（main）上的这一期，内容与右边一致；只有末条链接的域名以仓库里的 SITE_BASE_URL 为准',
        ...(st.partial ? [`· 上次发到 ${st.count}/${st.total} 条，这次从第 ${st.count + 1} 条接着发`] : []),
        '· 发出去就在 X 上公开了；删帖不退已扣的费用。'];
      if (!confirm(lines.join('\n'))) return;
    }
    setState(mode === 'post' ? '触发发 X…' : '触发演练…');
    try {
      const j = await api('/api/issue/post-x', {date: DATE, lang: LANG, mode, confirm: DATE, base_blob: BLOB});
      XRESULT = j.ok ? {ok: j.triggered, text: j.message, url: j.triggered ? j.actions_url : '', date: DATE, lang: LANG}
                     : {ok: false, text: j.error, date: DATE, lang: LANG};
    } catch (e) { XRESULT = {ok: false, text: '请求出错：' + e, date: DATE, lang: LANG}; }
    setState(keep[0], keep[1]);
  } finally { XBUSY = false; renderXPanel(); }
}
$('xv').addEventListener('click', async (e) => {
  const xp = e.target.closest('[data-xpost]');
  if (xp) { postX(xp.dataset.xpost); return; }
  const b = e.target.closest('[data-copy]');
  if (!b) return;
  try { await navigator.clipboard.writeText(LAST.x.tweets[+b.dataset.copy].text); b.textContent = '已复制'; }
  catch (err) { b.textContent = '复制失败，请手动选中'; }
  setTimeout(() => { b.textContent = '复制'; }, 1500);
});
function setView(v){
  VIEW = v;
  $('view_web').classList.toggle('on', v === 'web'); $('view_x').classList.toggle('on', v === 'x');
  $('view_xhs').classList.toggle('on', v === 'xhs'); $('view_video').classList.toggle('on', v === 'video');
  $('view_pod').classList.toggle('on', v === 'pod');
  $('pv').hidden = v !== 'web'; $('xv').hidden = v !== 'x'; $('xhsv').hidden = v !== 'xhs'; $('vidv').hidden = v !== 'video';
  $('podv').hidden = v !== 'pod';
  if (v === 'video') renderVideo();
  if (v === 'pod') loadPod();
  markPreview(false);
}

// ── 右边的小红书：文字按现在的内容（含你没推送的改动）现算，点按钮复制去发；图片点「生成图片」才出 ──
const xq = (name) => `/api/xhs/card?date=${encodeURIComponent(DATE)}&key=${XIMG.key}&name=${encodeURIComponent(name)}`;
function xhsTexts(){
  const x = LAST.xhs || {};
  const tags = (x.tags || []).map((t) => '#' + t).join(' ');
  return {title: x.title || '', body: x.body || '', tags, bodytags: (x.body || '') + '\n\n' + tags};
}
// 内容没变就不重绘：每次保存都会走到这里，重绘图片区会把整组卡片图重新下载一遍（还会闪一下）
const setHtml = (el, html) => { if (el._html !== html) { el._html = html; el.innerHTML = html; } };
// 标题备选：只来自日报已有的文字（大标题的分句、各专题名），不新增说法；一键复制其中一条
function titleAlts(x){
  const alts = (x.titles || []).map((t, i) => [t, i]).filter(([t]) => t.text !== x.title);
  if (!alts.length) return '';
  return `<div class="alts"><div class="ref">标题备选（点标题就是点击率，挑一条更像钩子的）：</div>` + alts.map(([t, i]) =>
    `<div class="alt"><span class="grow">${esc(t.text)}</span><span class="ref">${t.len} 字 · ${esc(t.from)}</span>
     <button class="btn small" data-xtitle="${i}">复制</button></div>`).join('') + '</div>';
}
function renderXhs(){
  const x = LAST.xhs;
  if (!x) { setHtml($('xhs_t'), ''); setHtml($('xhs_i'), ''); return; }
  const T = xhsTexts();
  const warns = [...(x.draft ? ['这一期还是草稿（没发布）：内容还没过你的眼，先审核、发布，再发小红书。'] : []),
                 ...(x.take_ok ? [] : ['「我的判断」还没批准（或为空 / 过长），所以正文和卡片里都没有。批准后这里会自动补上。']),
                 ...(x.warns || [])];
  const h = [`<h3>小红书${LANG === 'en' ? '（只出中文，不受 English 切换影响）' : ''}</h3>
    <div class="ref" style="margin-bottom:12px">在小红书 App 里：先传图（封面放第一张），再粘贴标题、正文，话题标签在正文末尾输入 # 逐个选。
    正文和卡片里不放链接 / 域名，订阅入口放在账号简介里。</div>`];
  if (warns.length) h.push(`<div class="box warn" style="margin:0 0 12px">${esc(warns.join('\n'))}</div>`);
  const over = (n, m) => n > m ? 'over' : '';
  h.push(`<div class="tw"><div class="top"><span class="${over(T.title.length, x.title_max)}">标题 ${T.title.length}/${x.title_max}</span><span class="grow"></span>
      <button class="btn small" data-xcopy="title">复制标题</button></div><pre>${esc(T.title)}</pre>${titleAlts(x)}</div>`);
  h.push(`<div class="tw"><div class="top"><span class="${over(T.bodytags.length, x.body_max)}">正文 ${T.body.length} 字（连话题共 ${T.bodytags.length}/${x.body_max}）</span><span class="grow"></span>
      <button class="btn small" data-xcopy="body">复制正文</button><button class="btn small" data-xcopy="bodytags">复制正文 + 话题</button></div><pre>${esc(T.body)}</pre></div>`);
  h.push(`<div class="tw"><div class="top"><span>话题标签 ${(x.tags || []).length} 个（发布时选 3~6 个）</span><span class="grow"></span>
      <button class="btn small" data-xcopy="tags">复制话题</button></div><pre>${esc(T.tags)}</pre></div>`);

  const g = ['<h4>图片（3:4，按顺序上传）</h4>'];     // 图片区单独成块，和文字区分开重绘
  const fresh = XIMG && XIMG.date === DATE && XIMG.key === x.key;
  const label = XHS_BUSY ? '出图中…（约 10 秒）' : (XIMG && XIMG.date === DATE ? '内容变了，重新生成图片' : '生成图片');
  if (XERR) g.push(`<div class="box err" style="margin:0 0 12px">${esc(XERR)}</div>`);
  if (!fresh) {
    g.push(`<div class="ref" style="margin-bottom:10px">${XIMG && XIMG.date === DATE ? '下面是上一版的图，已经和现在的内容对不上了。' : '图要起浏览器截图，点一下生成（内容不变再点是秒开）。'}</div>`);
  } else {
    if ((XIMG.warns || []).length) g.push(`<div class="box warn" style="margin:0 0 12px">${esc(XIMG.warns.join('\n'))}</div>`);
  }
  g.push(`<div style="margin-bottom:12px;display:flex;gap:8px;flex-wrap:wrap">
    <button class="btn ${fresh ? '' : 'primary'}" data-xact="render" ${XHS_BUSY || !(x.cards || []).length ? 'disabled' : ''}>${esc(fresh ? '重新生成图片' : label)}</button>
    ${fresh ? `<a class="btn" href="/api/xhs/zip?date=${encodeURIComponent(DATE)}&key=${XIMG.key}">下载全部（zip）</a>
    <button class="btn" data-xact="reveal">在访达里打开文件夹</button>` : ''}</div>`);
  if (XIMG && XIMG.date === DATE) {
    g.push('<div class="cards">' + XIMG.cards.map((n, i) => `<div class="card" style="${fresh ? '' : 'opacity:.4'}">
      <img src="${esc(xq(n))}" alt="${esc(n)}">
      <div class="acts"><span>${i + 1}/${XIMG.cards.length}</span><span class="grow" style="flex:1"></span>
      ${fresh ? `<button class="btn small" data-ximg="${i}">复制图片</button>
      <a class="btn small" href="${esc(xq(n))}" download="${esc(n)}">下载</a>` : ''}</div></div>`).join('') + '</div>');
  }
  setHtml($('xhs_t'), h.join(''));
  setHtml($('xhs_i'), g.join(''));
}
async function xhsRender(){
  if (XHS_BUSY || !DATE) return;
  XHS_BUSY = true; XERR = ''; renderXhs();
  try {
    if (!(await sync())) { XERR = '还有改动没能保存（见左边提示），先处理再出图。'; return; }
    const j = await api('/api/xhs/render', {date: DATE});
    if (!j.ok) { XERR = j.error; return; }
    XIMG = {date: DATE, key: j.key, cards: j.cards, warns: j.warns || []};
  } catch (e) { XERR = '出图出错：' + e; }
  finally { XHS_BUSY = false; renderXhs(); }
}
$('xhsv').addEventListener('click', async (e) => {
  const c = e.target.closest('[data-xcopy]'), im = e.target.closest('[data-ximg]'), a = e.target.closest('[data-xact]');
  const tt = e.target.closest('[data-xtitle]');
  const flash = (b, ok, text) => { const old = b.textContent; b.textContent = ok ? '已复制' : text; setTimeout(() => { b.textContent = old; }, 1500); };
  if (tt) {
    try { await navigator.clipboard.writeText(LAST.xhs.titles[+tt.dataset.xtitle].text); flash(tt, true); }
    catch (err) { flash(tt, false, '复制失败，请手动选中'); }
  } else if (c) {
    try { await navigator.clipboard.writeText(xhsTexts()[c.dataset.xcopy]); flash(c, true); }
    catch (err) { flash(c, false, '复制失败，请手动选中'); }
  } else if (im) {
    try {
      // 用页面上已经加载好的那张图画到 canvas 再转 PNG：不另外发请求（页面里所有请求都走 api()）
      const img = im.closest('.card').querySelector('img');
      if (!img.naturalWidth) throw new Error('图还没加载好');
      const cv = document.createElement('canvas'); cv.width = img.naturalWidth; cv.height = img.naturalHeight;
      cv.getContext('2d').drawImage(img, 0, 0);
      const blob = await new Promise((ok, no) => cv.toBlob((b) => b ? ok(b) : no(new Error('转换失败')), 'image/png'));
      await navigator.clipboard.write([new ClipboardItem({'image/png': blob})]); flash(im, true);
    } catch (err) { flash(im, false, '浏览器不支持，请点下载'); }
  } else if (a && a.dataset.xact === 'render') {
    xhsRender();
  } else if (a && a.dataset.xact === 'reveal') {
    try { const j = await api('/api/xhs/reveal', {date: DATE, key: XIMG.key}); if (!j.ok) { XERR = j.error; renderXhs(); } }
    catch (err) { XERR = '' + err; renderXhs(); }
  }
});

// ── 右边的视频：这期有没有成片（线上分镜表）、下载到本机、预览、补做 ──
function fmtDur(s){ s = Math.round(s || 0); return `${Math.floor(s / 60)} 分 ${String(s % 60).padStart(2, '0')} 秒`; }
function renderVideo(){
  if (VIEW !== 'video') return;
  const v = VIDEO;
  if (!v) { setHtml($('vidv'), '<div class="ref">载入中…</div>'); return; }
  const t = curTake();
  const h = [`<h3>新闻视频</h3>
    <div class="ref" style="margin-bottom:12px">做法：流水线出分镜、截图、配音、字幕，你在 CapCut / 剪映里换三五镜画面、套模板、导出。
    发布时勾「出素材包」，约 10 分钟后点下面的「下载素材包」，再「装进 CapCut / 剪映」。</div>`];
  if (VERR) h.push(`<div class="box err" style="margin:0 0 12px">${esc(VERR)}</div>`);
  if (VMSG) h.push(`<div class="box" style="margin:0 0 12px;white-space:pre-wrap">${esc(VMSG)}</div>`);
  h.push(renderBoard(v.board));
  const apps = v.apps || {};
  const dis = (c) => (c ? 'disabled' : '');
  const packState = v.pack_local ? '已下载到本机' : (v.pack_remote ? '线上已出，还没下载' : '还没出');
  const why = [];
  if (STATUS === 'draft') why.push('这一期还没发布：先审核、发布，发布时勾「出素材包」。');
  else if (!v.pack_remote) why.push(v.exists ? '分镜表已生成但没有素材包（或还在跑 / 失败了），可以补做一次。' : '这一期还没出过素材包，可以补做（约 10 分钟）。');
  h.push(`<div class="tw"><b>素材包</b> <span style="color:var(--muted);font-size:12px">· ${esc(packState)}${v.local_path || v.pack_local ? '' : ''}</span>
    ${why.length ? `<div class="ref" style="margin:6px 0">${esc(why.join(' '))}</div>` : ''}
    <div class="row">
      <button class="btn ${v.pack_remote && !v.pack_local ? 'primary' : ''}" data-vact="pack" ${dis(VBUSY || !v.pack_remote)}>${VBUSY ? '处理中…' : (v.pack_local ? '重新下载素材包' : '下载素材包')}</button>
      <button class="btn ${v.pack_local ? 'primary' : ''}" data-vact="install" data-app="capcut" ${dis(VBUSY || !v.pack_local || !apps.capcut)} title="${apps.capcut ? '' : '没找到 CapCut：先安装并打开一次'}">装进 CapCut</button>
      <button class="btn" data-vact="install" data-app="jianying" ${dis(VBUSY || !v.pack_local || !apps.jianying)} title="${apps.jianying ? '' : '没找到剪映：先安装并打开一次'}">装进剪映</button>
      <button class="btn" data-vact="reveal" ${dis(!v.pack_local)}>在访达里打开文件夹</button>
      <button class="btn" data-vact="make" ${dis(VBUSY || STATUS === 'draft')}>${v.pack_remote ? '重新出素材包' : '补做素材包'}</button>
      ${v.actions_url ? `<a class="btn" href="${esc(v.actions_url)}" target="_blank" rel="noopener">看 Actions 运行</a>` : ''}
    </div>
    <div class="ref" style="margin-top:8px">装进软件后，草稿列表里找「一手 AI 日报 ${esc(DATE || '')}」；已有同名草稿不会被覆盖（会自动加后缀）。
    换画面的建议在 output/video/${esc(DATE || '')}/capcut/broll_${esc(DATE || '')}.md。</div></div>`);
  h.push(`<div class="tw" id="vertBox">${renderVertical(v.vertical)}</div>`);
  if (v.rendered) {                       // 以前全自动合成过 mp4：照旧可下载 / 预览
    h.push(`<div class="tw"><b>全自动成片</b><dl style="margin-top:6px">
      <dt>时长</dt><dd>${v.duration_sec ? esc(fmtDur(v.duration_sec)) : '—'}</dd>
      <dt>大小</dt><dd>${v.size_mb ? esc(v.size_mb + ' MB') : '—'}</dd>
      <dt>YouTube</dt><dd>${v.youtube ? `<a href="${esc(v.youtube)}" target="_blank" rel="noopener">${esc(v.youtube)}</a>（${esc(v.privacy || '')}）` : '没传'}</dd>
      <dt>本机</dt><dd>${v.local ? esc(v.local_path) : '还没下载'}</dd></dl>
      <div class="row">
        ${v.local ? `<a class="btn" href="/api/video/file?date=${encodeURIComponent(DATE)}&kind=mp4&dl=1">下载 mp4</a>
          ${v.local_srt ? `<a class="btn" href="/api/video/file?date=${encodeURIComponent(DATE)}&kind=srt&dl=1">下载字幕 srt</a>` : ''}
          <button class="btn" data-vact="reveal-mp4" title="${esc(v.local_path)}">在访达里显示</button>`
        : `<button class="btn" data-vact="download" ${dis(VBUSY)}>下载成片</button>`}</div>
      ${v.local ? `<video controls preload="metadata" src="/api/video/file?date=${encodeURIComponent(DATE)}&kind=mp4"></video>` : ''}</div>`);
  }
  setHtml($('vidv'), h.join(''));
  pollVertical();
}
// 竖屏（小红书 / 抖音）：一键出这期每件事各一条竖屏；后台线程跑，这里每 3 秒取一次进度。每件事配发布文案，一键复制
function vjob(){ const vt = (VIDEO || {}).vertical; return vt && vt.job && vt.job.date === DATE ? vt.job : null; }
function vertProgress(vt){
  const j = vjob();
  if (!j) return '';
  if (j.state === 'running') return `<div class="vprog">⏳ ${esc(j.step)} · 已用 ${esc(fmtDur(j.elapsed_sec))}
    ${j.log && j.log.length ? `<div class="log">${esc(j.log.slice(-3).join('\n'))}</div>` : ''}</div>`;
  if (j.state === 'error') return `<div class="box err" style="margin:8px 0 0">出竖屏失败：${esc(j.error)}</div>`;
  return `<div class="vprog">✓ ${esc(j.step)}（用时 ${esc(fmtDur(j.elapsed_sec))}）</div>`;
}
function renderVertical(vt){
  if (!vt) return '<b>竖屏（小红书 / 抖音）</b><div class="ref">载入中…</div>';
  const running = !!(vjob() && vjob().state === 'running');
  const have = vt.stories.filter(s => s.file).length;
  const h = [`<div style="display:flex;gap:8px;align-items:center;flex-wrap:wrap"><b>竖屏（小红书 / 抖音）</b>
      <span style="color:var(--muted);font-size:12px">· 每件事一条 1080×1920，约 2 分钟${vt.stories.length ? ` · 本机已有 ${have}/${vt.stories.length} 条` : ''}</span></div>
    <div class="ref" style="margin:6px 0">发布时勾选「AI 合成内容」声明（配音是合成声音；抖音同理勾「内容由 AI 生成」）。
    优先发单件版：整期版结尾那句提到「简介里的订阅入口」，在这两个平台上不成立。文案里不放链接、域名、微信号。</div>`];
  if (!vt.ready) h.push(`<div class="ref">${esc(vt.reason || '这期还出不了竖屏')}</div>`);
  else {
    h.push(`<div class="row"><button class="btn primary" data-vact="vertical" ${VBUSY || running ? 'disabled' : ''}>${running ? '正在出竖屏…' : (have ? '重新出竖屏' : '出竖屏')}</button>
      <span class="ref">${vt.pack_local ? '' : '素材包不在本机，会先下载（Actions 里只留 1 天）。'}第一次要重渲不带字幕的横屏，约 7～14 分钟；之后每条一两分钟。可以关掉这页，出完回来看。</span></div>`);
  }
  h.push(`<div id="vertProg">${vertProgress(vt)}</div>`);
  if (vt.reason && vt.ready) h.push(`<div class="box warn" style="margin:8px 0 0">${esc(vt.reason)}</div>`);
  h.push('<div id="vertList" style="margin-top:8px">');
  for (const s of vt.stories) {
    const p = s.post || {};
    const src = `/api/video/vertical/file?date=${encodeURIComponent(DATE)}&name=${encodeURIComponent(s.file)}&v=${s.mtime}`;
    const media = s.file && !running ? `<video controls preload="metadata" playsinline src="${src}"></video>` : `<div class="ph">${running ? '出片中…' : '还没出'}</div>`;
    h.push(`<div class="vrow">${media}<div class="cap">
      <div class="top"><b style="color:var(--fg)">${esc(s.id)}</b><span>${esc(s.story_title)}</span><span class="grow" style="flex:1"></span>
        ${s.file ? `<span>${esc(s.size_mb + ' MB')}</span><button class="btn small" data-vact="reveal-vertical" data-name="${esc(s.file)}">在访达里显示</button>` : ''}</div>
      ${p.title !== undefined ? `
      ${(p.warns || []).length ? `<div class="box warn" style="margin:6px 0 0">${esc(p.warns.join('\n'))}</div>` : ''}
      <div class="top"><span>标题 · ${[...p.title].length} 字</span><span class="grow" style="flex:1"></span><button class="btn small" data-vpcopy="${esc(s.id)}" data-part="title">复制标题</button></div><pre>${esc(p.title)}</pre>
      <div class="top"><span>正文</span><span class="grow" style="flex:1"></span><button class="btn small" data-vpcopy="${esc(s.id)}" data-part="body">复制正文</button><button class="btn small" data-vpcopy="${esc(s.id)}" data-part="all">复制正文 + 话题</button></div><pre>${esc(p.body)}</pre>
      <div class="top"><span>话题</span><span class="grow" style="flex:1"></span><button class="btn small" data-vpcopy="${esc(s.id)}" data-part="tags">复制话题</button></div><pre>${esc(vtags(p))}</pre>` : ''}
    </div></div>`);
  }
  h.push('</div>');
  return h.join('');
}
function vtags(p){ return (p.tags || []).map(t => '#' + t).join(' '); }
function pollVertical(){
  clearTimeout(VPOLL); VPOLL = null;
  const j = vjob();
  if (VIEW !== 'video' || !j || j.state !== 'running') return;
  const date = DATE;
  VPOLL = setTimeout(async () => {
    try {
      const r = await api('/api/video/vertical?date=' + encodeURIComponent(date));
      if (r.ok && date === DATE && VIDEO) {
        VIDEO.vertical = r;
        const box = $('vertBox');
        if (box) setHtml(box, renderVertical(r));
      }
    } catch (e) {}
    pollVertical();
  }, 3000);
}
// 分镜板：每镜一段旁白（可改、可删），画面点「生成分镜画面」后出现；改动随「推送 / 发布」一起提交，CI 按改过的稿出片
const KIND_ZH = {take: '判断', hook: '开场', chapter: '章节', screenshot: '截图', number: '数字', quote: '引语', outro: '收尾'};
function renderBoard(b){
  if (!b) return '';
  if (!b.exists) {
    return `<div class="tw"><div>这一期还没有分镜稿（不再每天自动生成；要出新闻视频就点下面的「生成分镜」，约 20 秒）。</div>
      <div class="row"><button class="btn" data-vact="regen" ${VBUSY ? 'disabled' : ''}>${VBUSY ? '生成中…（约 20 秒）' : '生成分镜'}</button></div></div>`;
  }
  const notes = [];
  if (b.stale) notes.push('分镜是按旧内容写的（日报正文或判断之后改过）。可以照用，也可以「重新生成分镜」。');
  if (!b.take_approved) notes.push('这是旧格式的分镜（第一镜是「我的判断」）：视频不再放判断，点「重新生成分镜」换成新闻播报版。');
  const h = [`<div class="tw"><div class="top" style="display:flex;gap:8px;align-items:center;flex-wrap:wrap;margin-bottom:6px">
      <b>分镜稿</b><span style="color:var(--muted);font-size:12px">${b.shots.length} 镜 · 旁白 ${b.narration_chars} 字（不凑字数；超过 ${b.total_max} 会超 10 分钟）${b.changes ? ` · 本机改了 ${b.changes} 处，推送 / 发布时一起提交` : ''}</span>
      <span class="grow" style="flex:1"></span>
      <button class="btn small" data-vact="board" ${VBUSY ? 'disabled' : ''}>${b.board_images ? '重新生成画面' : '生成分镜画面（约 1 分钟）'}</button>
      ${b.shots.some(s => s.visual_prompt && s.broll && s.broll !== '保留' && !VREM.includes(s.id)) ? `<button class="btn small" data-vcopy="all">复制全部画面提示词</button>` : ''}
      <button class="btn small" data-vact="regen" ${VBUSY ? 'disabled' : ''}>重新生成分镜</button>
      ${b.changes ? `<button class="btn small danger" data-vact="vdiscard">丢弃分镜改动</button>` : ''}</div>
    ${notes.length ? `<div class="box warn" style="margin:0 0 8px">${esc(notes.join('\n'))}</div>` : ''}
    <div id="vErr">${(b.errors || []).length ? `<div class="box err" style="margin:0 0 8px">不合格，推送会被拒绝：\n${esc(b.errors.join('\n'))}</div>` : ''}</div>
    <div class="ref">每镜 ${b.shot_min}~${b.shot_max} 字最合适；改旁白只改文字，画面类型和来源不变；旁白是第三人称新闻播报，不写「我」。</div></div>`];
  for (const s of b.shots) {
    const gone = VREM.includes(s.id);
    const text = s.id in VSET ? VSET[s.id] : s.narration;
    h.push(`<div class="shot ${gone ? 'gone' : ''}" data-shot="${s.id}">
      <div class="thumb">${s.image ? `<img src="/api/video/shot?date=${encodeURIComponent(DATE)}&name=${esc(s.image)}" alt="">` : esc(KIND_ZH[s.kind] || s.kind)}</div>
      <div><div class="head"><span>${String(s.id).padStart(2, '0')}</span><span class="kind">${esc(KIND_ZH[s.kind] || s.kind)}</span>
        ${s.story ? `<span>${esc(s.story)}</span>` : ''}${s.label ? `<span>· ${esc(s.label)}</span>` : ''}<span class="grow" style="flex:1"></span>
        <span class="chars ${s.chars > b.shot_max ? 'over' : ''}">${s.chars} 字</span>
        ${['take', 'outro', 'hook'].includes(s.kind) ? '' : `<button class="btn small" data-vdel="${s.id}">${gone ? '恢复' : '删掉这镜'}</button>`}</div>
      <textarea data-vid="${s.id}" ${gone || s.kind === 'take' ? 'disabled' : ''} class="${s.id in VSET ? 'changed' : ''}">${esc(text)}</textarea>
      ${s.visual_prompt && s.broll && s.broll !== '保留' ? `<div class="vp"><span class="tag">${esc(s.broll)}</span><span class="txt">${esc(s.visual_prompt)}</span>
        <button class="btn small" data-vcopy="${s.id}">复制提示词</button></div>` : ''}</div></div>`);
  }
  return h.join('');
}
function scheduleBoard(){ clearTimeout(vtimer); vtimer = setTimeout(saveBoard, 600); }
async function saveBoard(){
  clearTimeout(vtimer); vtimer = null;
  if (VSAVING) { scheduleBoard(); return; }
  VSAVING = true;
  try {
    const j = await api('/api/video/draft', {date: DATE, set: VSET, remove: VREM});
    if (!j.ok) { VERR = j.error; const e = $('vErr'); if (e) e.innerHTML = `<div class="box err" style="margin:0 0 8px">${esc(j.error)}</div>`; return; }
    if (VIDEO) VIDEO.board = j.board;
    VSET = {}; VREM = j.board.removed || [];   // 已存到后台；删除状态以后台为准
    const e = $('vErr');
    if (e) e.innerHTML = (j.board.errors || []).length ? `<div class="box err" style="margin:0 0 8px">不合格，推送会被拒绝：\n${esc(j.board.errors.join('\n'))}</div>` : '';
    for (const s of j.board.shots) {
      const c = document.querySelector(`#vidv .shot[data-shot="${s.id}"] .chars`);
      if (c) { c.textContent = `${s.chars} 字`; c.classList.toggle('over', s.chars > j.board.shot_max); }
    }
  } catch (err) { VERR = '保存出错：' + err; }
  finally { VSAVING = false; }
}
$('vidv').addEventListener('input', (e) => {
  const t = e.target.closest('textarea[data-vid]');
  if (!t) return;
  VSET[+t.dataset.vid] = t.value; t.classList.add('changed');
  scheduleBoard();
});

async function refreshVideo(){
  try { const j = await api('/api/video?date=' + encodeURIComponent(DATE)); if (j.ok) VIDEO = j; } catch (e) {}
  renderVideo();
}
$('vidv').addEventListener('click', async (e) => {
  const a = e.target.closest('[data-vact]');
  if (!a || VBUSY) return;
  const act = a.dataset.vact;
  VERR = ''; VMSG = '';
  if (act === 'pack') {
    VBUSY = true; renderVideo();
    try { const j = await api('/api/video/pack', {date: DATE}); if (j.ok) { VIDEO = Object.assign(VIDEO, j); VMSG = j.message || ''; } else VERR = j.error; }
    catch (err) { VERR = '下载出错：' + err; }
    finally { VBUSY = false; renderVideo(); }
  } else if (act === 'install') {
    VBUSY = true; renderVideo();
    try { const j = await api('/api/video/install', {date: DATE, app: a.dataset.app}); if (j.ok) { VIDEO = Object.assign(VIDEO, j); VMSG = j.message || ''; } else VERR = j.error; }
    catch (err) { VERR = '装草稿出错：' + err; }
    finally { VBUSY = false; renderVideo(); }
  } else if (act === 'download') {
    VBUSY = true; renderVideo();
    try { const j = await api('/api/video/download', {date: DATE}); if (j.ok) { VIDEO = j; VMSG = j.message || ''; } else VERR = j.error; }
    catch (err) { VERR = '下载出错：' + err; }
    finally { VBUSY = false; renderVideo(); }
  } else if (act === 'make') {
    if (!confirm(`给 ${DATE} 这一期（重新）出素材包？\n\n· 会在 GitHub 上跑约 10 分钟：抓画面 + 配音\n· 用的是现在线上的分镜稿（你在分镜板里改过并推送的那版）\n· 不会上传 YouTube`)) return;
    VBUSY = true; renderVideo();
    try { const j = await api('/api/video/make', {date: DATE, confirm: DATE}); if (j.ok) VMSG = j.message; else VERR = j.error; }
    catch (err) { VERR = '触发出错：' + err; }
    finally { VBUSY = false; renderVideo(); }
  } else if (act === 'vertical') {
    VBUSY = true; renderVideo();
    try { const j = await api('/api/video/vertical', {date: DATE}); if (j.ok) VIDEO.vertical = j; else VERR = j.error; }
    catch (err) { VERR = '出竖屏出错：' + err; }
    finally { VBUSY = false; renderVideo(); }
  } else if (act === 'reveal-vertical') {
    try { const j = await api('/api/video/reveal', {date: DATE, kind: 'vertical', name: a.dataset.name}); if (!j.ok) { VERR = j.error; renderVideo(); } }
    catch (err) { VERR = '' + err; renderVideo(); }
  } else if (act === 'reveal' || act === 'reveal-mp4') {
    try { const j = await api('/api/video/reveal', act === 'reveal-mp4' ? {date: DATE, kind: 'mp4'} : {date: DATE}); if (!j.ok) { VERR = j.error; renderVideo(); } }
    catch (err) { VERR = '' + err; renderVideo(); }
  } else if (act === 'regen') {
    if (VIDEO && VIDEO.board && VIDEO.board.exists && !confirm('按现在的内容重新生成整份分镜？你改过的旁白会作废。')) return;
    VBUSY = true; renderVideo();
    try { const j = await api('/api/video/regenerate', {date: DATE}); if (j.ok) { VIDEO.board = j.board; VSET = {}; VREM = []; VMSG = '分镜已重新生成（还没推送）'; } else VERR = j.error; }
    catch (err) { VERR = '生成出错：' + err; }
    finally { VBUSY = false; renderVideo(); }
  } else if (act === 'board') {
    VBUSY = true; renderVideo();
    try { await saveBoard(); const j = await api('/api/video/board', {date: DATE}); if (j.ok) VIDEO.board = j.board; else VERR = j.error; }
    catch (err) { VERR = '抓画面出错：' + err; }
    finally { VBUSY = false; renderVideo(); }
  } else if (act === 'vdiscard') {
    if (!confirm('丢弃这一期在本机的分镜改动？线上版本不受影响。')) return;
    try { const j = await api('/api/video/discard', {date: DATE}); if (j.ok) { VIDEO.board = j.board; VSET = {}; VREM = []; } else VERR = j.error; }
    catch (err) { VERR = '' + err; }
    renderVideo();
  }
});
$('vidv').addEventListener('click', async (e) => {
  const c = e.target.closest('[data-vcopy]');
  if (!c) return;
  const shots = ((VIDEO || {}).board || {}).shots || [];
  const want = c.dataset.vcopy === 'all' ? shots.filter(s => s.visual_prompt && s.broll && s.broll !== '保留' && !VREM.includes(s.id))
                                         : shots.filter(s => String(s.id) === c.dataset.vcopy);
  const text = want.map((s, i) => (c.dataset.vcopy === 'all' ? `${i + 1}. [第 ${s.id} 镜 · ${s.broll}] ` : '') + s.visual_prompt).join('\n');
  const old = c.textContent;
  try { await navigator.clipboard.writeText(text); c.textContent = '已复制'; }
  catch (err) { c.textContent = '复制失败，请手动选中'; }
  setTimeout(() => { c.textContent = old; }, 1500);
});
$('vidv').addEventListener('click', async (e) => {
  const c = e.target.closest('[data-vpcopy]');
  if (!c) return;
  const s = (((VIDEO || {}).vertical || {}).stories || []).find(x => x.id === c.dataset.vpcopy);
  const p = (s && s.post) || {};
  const text = {title: p.title, body: p.body, tags: vtags(p), all: p.body + '\n\n' + vtags(p)}[c.dataset.part] || '';
  const old = c.textContent;
  try { await navigator.clipboard.writeText(text); c.textContent = '已复制'; }
  catch (err) { c.textContent = '复制失败，请手动选中'; }
  setTimeout(() => { c.textContent = old; }, 1500);
});
$('vidv').addEventListener('click', async (e) => {
  const d = e.target.closest('[data-vdel]');
  if (!d) return;
  const id = +d.dataset.vdel;
  VREM = VREM.includes(id) ? VREM.filter(x => x !== id) : [...VREM, id];
  await saveBoard();
  renderVideo();
});

// ── 右边的播客：每周自己录的主持单集。选日期 → 传录音（本机转 mp3）→ 试听 → 发布到订阅源 ──
let POD = null, PDATE = '', PM = {title: '', description: '', notes: ''}, PBUSY = '', PMSG = '', PERR = '', ptimer = null;
const todayStr = () => { const d = new Date(); return d.getFullYear() + '-' + String(d.getMonth() + 1).padStart(2, '0') + '-' + String(d.getDate()).padStart(2, '0'); };
async function loadPod(date){
  if (date) PDATE = date;
  if (!PDATE) PDATE = todayStr();
  PERR = ''; PMSG = '';
  try {
    const j = await api('/api/podcast?date=' + encodeURIComponent(PDATE));
    if (j.ok) { POD = j; PM = {title: j.meta.title, description: j.meta.description, notes: j.meta.notes}; } else PERR = j.error;
  } catch (e) { PERR = '' + e; }
  renderPod();
}
function savePodMeta(now){
  clearTimeout(ptimer);
  const send = () => api('/api/podcast/meta', Object.assign({date: PDATE}, PM)).then((j) => { if (!j.ok) { PERR = j.error; renderPod(); } }).catch(() => {});
  if (now) return send();
  ptimer = setTimeout(send, 500);
  return Promise.resolve();
}
function podReady(){ return !!(POD && POD.has_audio && norm(PM.title) && PBUSY === ''); }
function renderPod(){
  if (VIEW !== 'pod') return;
  if (!POD) { setHtml($('podv'), PERR ? `<div class="box err">${esc(PERR)}</div>` : '<div class="ref">载入中…</div>'); return; }
  const p = POD, h = [];
  h.push(`<h3>播客 · 主持单集</h3>
    <div class="ref" style="margin-bottom:12px">每周自己录一期点评，放进和 AI 日播同一个订阅源（Spotify / 小宇宙 / Apple Podcasts 都会收到）。
    流程：选日期 → 填标题 → 选录音（自动转 mp3）→ 试听 → 发布。同一天再发 = 替换。
    <b>别在每天日播跑的时候（欧洲时间约 18:30–19:00）发布</b>，两边会抢着改订阅源。</div>`);
  if (PERR) h.push(`<div class="box err" style="margin:0 0 12px;white-space:pre-wrap">${esc(PERR)}</div>`);
  if (PMSG) h.push(`<div class="box" style="margin:0 0 12px;white-space:pre-wrap">${esc(PMSG)}</div>`);
  if (p.published) h.push(`<div class="box" style="margin:0 0 12px">这一天已经发布过「${esc(p.published)}」。再发布会替换它。</div>`);
  const dis = PBUSY ? 'disabled' : '';
  h.push(`<div class="tw">
    <label class="f">日期（订阅源里按它排序，也决定文件名 host_日期.mp3）<input type="date" id="pdate" value="${esc(p.date)}" ${dis}></label>
    <label class="f">标题<input type="text" id="ptitle" value="${esc(PM.title)}" maxlength="200" placeholder="例如：本周 AI 三件大事" ${dis}></label>
    <label class="f">一句话简介<input type="text" id="pdesc" value="${esc(PM.description)}" maxlength="600" ${dis}></label>
    <label class="f">要点 / 文字稿（可选，写进节目简介，最多 3000 字）<textarea id="pnotes" maxlength="3000" ${dis}>${esc(PM.notes)}</textarea></label>
  </div>`);
  h.push(`<div class="tw"><b>录音</b>
    <div class="ref" style="margin:6px 0">支持 m4a / mp3 / wav / aac / flac 等，最大 400 MB。Mac 的语音备忘录导出的 m4a 直接传就行。重新选文件会替换这个日期的录音。</div>
    <input type="file" id="pfile" accept=".m4a,.mp3,.wav,.aac,.aif,.aiff,.flac,.ogg,.opus,.caf,audio/*" ${dis}>
    <div class="ref" id="pprog" style="margin-top:6px">${PBUSY === 'upload' ? '上传中 0%' : ''}</div>
    ${p.has_audio ? `<audio controls preload="metadata" src="/api/podcast/audio?date=${encodeURIComponent(p.date)}&v=${p.bytes}"></audio>
      <dl style="margin-top:10px"><dt>原文件</dt><dd>${esc(p.meta.file || '—')}</dd><dt>时长</dt><dd>${esc(p.duration_hms)}</dd>
      <dt>转码后</dt><dd>${(p.bytes / 1e6).toFixed(1)} MB（单声道 64 kbps）</dd></dl>` : '<div class="ref">还没有上传录音。</div>'}
  </div>`);
  h.push(`<div class="tw"><div class="row" style="margin-top:0">
      <button class="btn primary" id="ppub" ${podReady() ? '' : 'disabled'}>${PBUSY === 'publish' ? '发布中…（要推一个几 MB 的文件）' : '发布到播客订阅源'}</button>
      <a class="btn" href="${esc(p.feed_url)}" target="_blank" rel="noopener">打开订阅源</a></div>
    <div class="ref" style="margin-top:8px">发布 = 把 mp3、索引和订阅源推到 main，Vercel 随推送自动部署（约 1–2 分钟）。订阅地址：${esc(p.feed_url)}</div></div>`);
  if ((p.hosts || []).length) h.push(`<div class="tw"><b>已发布的主持单集</b><dl style="margin-top:6px">` +
    p.hosts.map((e) => `<dt>${esc(e.date)}</dt><dd>${esc(e.title)} · ${esc(e.duration_hms)}</dd>`).join('') + '</dl></div>');
  setHtml($('podv'), h.join(''));
}
function uploadPod(file){
  if (file.size > 400 * 1024 * 1024) { PERR = '文件太大了（上限 400 MB）。先导出成 m4a 再传。'; renderPod(); return; }
  PBUSY = 'upload'; PERR = ''; PMSG = ''; renderPod();
  const x = new XMLHttpRequest();
  x.open('POST', `/api/podcast/upload?date=${encodeURIComponent(PDATE)}&name=${encodeURIComponent(file.name)}`);
  x.setRequestHeader('Content-Type', 'application/octet-stream');
  x.setRequestHeader('X-Desk-Upload', '1');
  x.upload.onprogress = (e) => {
    const el = $('pprog');
    if (el && e.lengthComputable) el.textContent = e.loaded >= e.total ? '已上传，转码中…' : `上传中 ${Math.round(e.loaded / e.total * 100)}%`;
  };
  x.onload = () => {
    PBUSY = '';
    if (x.status === 401) { location.replace('/login'); return; }
    let j = {}; try { j = JSON.parse(x.responseText); } catch (e) {}
    if (x.status === 200 && j.ok) { POD = j; PMSG = '已上传并转成 mp3，先试听一下再发布。'; }
    else PERR = j.error || `上传失败（${x.status}）`;
    renderPod();
  };
  x.onerror = () => { PBUSY = ''; PERR = '上传失败：网络中断，或文件被后台拒绝了。'; renderPod(); };
  x.send(file);
}
$('podv').addEventListener('input', (e) => {
  const k = {ptitle: 'title', pdesc: 'description', pnotes: 'notes'}[e.target.id];
  if (!k) return;
  PM[k] = e.target.value;
  const b = $('ppub'); if (b) b.disabled = !podReady();
  savePodMeta(false);
});
$('podv').addEventListener('change', async (e) => {
  if (e.target.id === 'pdate') {
    if (!/^\d{4}-\d{2}-\d{2}$/.test(e.target.value)) return;
    await savePodMeta(true);
    loadPod(e.target.value);
  } else if (e.target.id === 'pfile' && e.target.files && e.target.files[0]) {
    uploadPod(e.target.files[0]);
  }
});
$('podv').addEventListener('click', async (e) => {
  if (e.target.id !== 'ppub' || !podReady()) return;
  if (!confirm(`发布主持单集？\n\n日期：${PDATE}\n标题：${PM.title}\n时长：${POD.duration_hms}\n\n· 会把 mp3、索引、订阅源推到 main，立刻对外\n· 订阅了的听众（Spotify / 小宇宙等）稍后会收到${POD.published ? '\n· 这一天已有一期，会被替换' : ''}`)) return;
  PBUSY = 'publish'; PERR = ''; PMSG = ''; renderPod();
  try {
    await savePodMeta(true);
    const j = await api('/api/podcast/publish', {date: PDATE, title: PM.title, confirm: PDATE});
    if (j.ok) PMSG = j.message; else PERR = j.error;
  } catch (err) { PERR = '发布出错：' + err; }
  PBUSY = '';
  try { const j = await api('/api/podcast?date=' + encodeURIComponent(PDATE)); if (j.ok) POD = j; } catch (err) {}
  renderPod();
});

// 把「中文改了、英文没改」的地方交给模型翻译，结果填进英文栏（算作你的改动，还没推送）
async function translateStale(){
  if (busy) return;
  busy = true; TRANSLATED = null;
  try {
    if (!(await sync())) return;
    renderMeta(); setState('翻译中…（约 10 秒）');
    const date = DATE, sent = {...P.set}, sentTake = curTake();
    const j = await api('/api/issue/translate', {date, set: P.set, remove: P.remove, take: P.take});
    if (date !== DATE) return;                                       // 等的工夫换了一期
    if (!j.ok) { TRANSLATED = {ok: false, text: '没有翻译：' + j.error}; return; }
    // 等翻译的十来秒里你要是又改了某一处中文（或亲手改了它的英文），那一处的译文就过时了：不采用，留着下次再点
    let n = 0;
    for (const [ep, text] of Object.entries(j.set || {})) {
      const zp = ep.startsWith('watchlist_en.') ? ep.replace('watchlist_en.', 'watchlist.') : ep.slice(0, -3);
      if (P.set[zp] === sent[zp] && !(ep in P.set)) { P.set[ep] = text; n++; }
    }
    const now = curTake();
    if (j.take_en && now.zh === sentTake.zh && now.en === sentTake.en) { P.take = {...now, en: j.take_en}; n++; }
    TRANSLATED = {ok: true, text: n
      ? `已把 ${n} 处译成英文，填进了英文栏（还没推送）。切到 English 看一遍，不合适可以直接改。`
        + ((j.missed || []).length ? `\n这几处没译出来，需要手动改：\n- ${j.missed.join('\n- ')}` : '')
      : '没有需要翻译的地方。'};
    const fa = formAnchor();
    render(); restoreFormAnchor(fa);
  } catch (e) { TRANSLATED = {ok: false, text: '翻译请求出错：' + e}; }
  finally { busy = false; await sync(); }
}

function setState(text, kind){ const el = $('state'); el.textContent = text; el.title = text; el.className = kind || ''; }
function renderMeta(){
  const n = LAST.changes || 0;
  $('badge').innerHTML = STATUS === 'draft' ? '<span class="pill warn" title="不在归档和 RSS 里，读者邮件也没发"><i></i>草稿</span>'
                                             : '<span class="pill ok"><i></i>已发布</span>';
  const bad = (LAST.errors || []).length;
  if (bad) setState(`有 ${bad} 处没能保存（见下方说明）` + (n ? `；另有 ${n} 处改动已自动保存，还没推送` : ''), 'err');
  else setState(n ? `本机有 ${n} 处改动，已自动保存，还没推送` : '与线上版本一致', n ? 'dirty' : 'ok');
  const lk = [];
  if (LINKS.page) lk.push(`<a href="${esc(LINKS.page)}" target="_blank" rel="noopener">${STATUS === 'draft' ? '线上预览页' : '线上正式页'}</a>`);
  if (LINKS.wechat) lk.push(`<a href="${esc(LINKS.wechat)}" target="_blank" rel="noopener">公众号版（复制去发微信）</a>`);
  $('links').innerHTML = lk.length ? '线上（推送约 2 分钟后才更新）：' + lk.join('') : '';
  const boxes = [];
  if (WARNING) boxes.push(`<div class="box warn">${esc(WARNING)}</div>`);
  if (!GH) boxes.push('<div class="box warn">gh 命令行没装或没登录：可以推送改动，但触发发布要到 GitHub 的「审核与发布」表单手动点。</div>');
  if (STALE) boxes.push('<div class="box err">这一期的线上版本已经更新（可能在别的窗口同步过）。点「同步」载入最新的，看过预览再推送。</div>');
  if ((LAST.errors || []).length) boxes.push(`<div class="box err">下面这些没有保存，改好后会自动重存：\n- ${esc(LAST.errors.join('\n- '))}</div>`);
  if ((LAST.conflicts || []).length) boxes.push(`<div class="box err">线上版本在你修改之后变了，预览暂时显示的是线上版本：\n- ${esc(LAST.conflicts.join('\n- '))}\n<button class="btn small" onclick="sync({accept:true, full:true, keep:true})">以我的修改为准</button></div>`);
  if ((LAST.notes || []).length) boxes.push(`<div class="box warn">${esc(LAST.notes.join('\n'))}</div>`);
  if (LAST.stale_en) boxes.push(`<div class="box warn">有 ${LAST.stale_en} 处中文改了、对应的英文没改：英文页会和中文页说的不一样。切到 English 可以逐条对照着改。\n`
    + (CAN_TRANSLATE ? `<button class="btn small" onclick="translateStale()" ${busy ? 'disabled' : ''}>翻译成英文</button>`
                     : '（要一键翻译：在仓库根目录的 .env 里配 OPENAI_API_KEY，然后重启后台）') + '</div>');
  if (TRANSLATED) boxes.push(`<div class="box ${TRANSLATED.ok ? 'ok' : 'err'}">${esc(TRANSLATED.text)}</div>`);
  if (RESULT) boxes.push(`<div class="box ${RESULT.ok ? 'ok' : 'err'}">${esc(RESULT.text)}${RESULT.url ? `\n<a href="${esc(RESULT.url)}" target="_blank" rel="noopener">在 GitHub 上看这次运行</a>` : ''}${RESULT.page ? ` · <a href="${esc(RESULT.page)}" target="_blank" rel="noopener">打开这一期的线上页面</a>` : ''}</div>`);
  $('boxes').innerHTML = boxes.join('');
  $('meta').hidden = !lk.length && !boxes.length;
  renderAlerts(); renderToc(); setHdrVar();
  const blocked = busy || STALE || (LAST.conflicts || []).length > 0 || (LAST.errors || []).length > 0;
  $('btnPublish').hidden = STATUS !== 'draft';
  $('btnPublish').disabled = blocked;
  $('videoOpt').hidden = STATUS !== 'draft';   // 出视频只跟着「发布这期」走
  $('btnPush').disabled = blocked || !n;
  $('btnPush').textContent = STATUS === 'draft' ? '推送改动（不发布）' : '更新线上';
  $('btnDiscard').disabled = busy || !n;
  renderXPanel();
}

// ── 期次 ──
function fillIssues(){
  $('issue').innerHTML = ISSUES.map((i) =>
    `<option value="${i.date}">${i.date} · ${i.status === 'draft' ? '草稿' : '已发布'}${i.local_changes ? ' · 本机有改动' : ''} — ${esc(i.headline.slice(0, 22))}</option>`).join('');
  if (DATE) $('issue').value = DATE;
  markArrows();
}
// 顶栏的 ‹ › ：列表是新的在前，‹ 往更早一期、› 往更新一期
function markArrows(){
  const i = $('issue').selectedIndex, n = $('issue').options.length;
  $('prevIssue').disabled = i < 0 || i >= n - 1; $('nextIssue').disabled = i <= 0;
}
function stepIssue(d){
  const sel = $('issue'), i = sel.selectedIndex + d;
  if (i < 0 || i >= sel.options.length) return;
  sel.selectedIndex = i; loadIssue(sel.value);
}
async function loadIssue(date){
  // 先把手上的改动存完；存不上就问一句，别悄悄丢掉
  if (timer || UNSAVED) {
    if (!(await sync()) && !confirm('有改动没能保存（见上方提示）。离开这一期的话，这些没保存的改动会丢失。仍要继续吗？')) {
      if (DATE) $('issue').value = DATE;
      return;
    }
  } else await chain;
  setState('载入中…');
  const j = await api('/api/issue?date=' + encodeURIComponent(date));
  if (!j.ok) { setState(j.error, 'err'); return; }
  const same = j.date === DATE, fa = same ? formAnchor() : null;
  DATE = j.date; $('issue').value = DATE; markArrows(); BASE = j.base; BLOB = j.blob; STALE = false; UNSAVED = false; STATUS = j.status; P = j.draft; LINKS = j.links || {}; XSTATE = j.x_state || {}; XRESULT = XRESULT && XRESULT.date === DATE ? XRESULT : null; TRANSLATED = null; RESULT = RESULT && RESULT.date === DATE ? RESULT : null;
  VIDEO = j.video || null; if (!same) { VMSG = ''; VERR = ''; VSET = {}; }
  VREM = (VIDEO && VIDEO.board && VIDEO.board.removed) || [];   // 删除状态以后台草稿为准
  renderVideo();
  $('issue').value = DATE;
  render();
  if (same) restoreFormAnchor(fa); else { $('left').scrollTop = 0; window.scrollTo(0, 0); CUR = null; }
  await sync({full: true, keep: same});
}
function setLang(l){
  const a = formAnchor();
  LANG = l;
  $('lang_zh').classList.toggle('on', l === 'zh'); $('lang_en').classList.toggle('on', l === 'en');
  if (!BASE) return;
  render(); restoreFormAnchor(a);
  sync({full: true, keep: true});
}

// ── 推送 / 发布 / 丢弃 ──
async function push(publish){
  if (busy) return;
  busy = true;                                   // 立刻占住：连点两下不会弹两次确认、发两次请求
  let sent = false;
  try {
    if (!(await sync())) return;                 // 推送前再存一次：以页面上现在的内容为准；没存全就不推
    if (STALE || (LAST.conflicts || []).length) return;
    const n = LAST.changes || 0, t = curTake();
    const video = publish && !!(document.getElementById('chkVideo') || {}).checked;
    const lines = publish
      ? [`发布 ${DATE} 这一期？`, '',
         n ? `· 本机 ${n} 处改动会推到 main` : '· 没有本机改动，按线上现在的内容发布',
         `· 我的判断：${t.approved ? '已批准，会署名显示' : '没批准，读者看不到'}`,
         ...(LAST.stale_en ? [`· 有 ${LAST.stale_en} 处中文改了、英文没改`] : []),
         ...(video ? ['· 发布后出新闻素材包（截图 + 配音 + 字幕，约 10 分钟）'] : []),
         '· 发布后进归档和 RSS，并给读者发邮件——发出去就收不回来。']
      : [`把 ${DATE} 的 ${n} 处改动推到 main？`, '', '· 线上页面会重建；不会发布、不会发邮件。'];
    if (Date.now() - TRIGGERED_AT < 180000)
      lines.push('', '注意：上一次触发的工作流可能还没跑完（约 2 分钟）。现在再推，两次运行可能互相冲突而失败，建议等它跑完。');
    if (!confirm(lines.join('\n'))) return;
    renderMeta(); setState(publish ? '推送并触发发布中…' : '推送中…');
    sent = true;
    try {
      // base_blob：你预览过的那个线上版本。后台取到最新后发现不是它，就拒绝推送
      const j = await api('/api/issue/push', {date: DATE, publish, video, confirm: DATE, base_blob: BLOB});
      if (j.ok && j.triggered) TRIGGERED_AT = Date.now();
      RESULT = j.ok ? {ok: j.triggered || !j.pushed && !publish, text: j.message + (j.notes || []).map((x) => '\n' + x).join(''), url: j.triggered ? j.actions_url : '', page: j.triggered ? j.page_url : '', date: DATE}
                    : {ok: false, text: j.error, date: DATE};
    } catch (e) { RESULT = {ok: false, text: '请求出错：' + e, date: DATE}; }
  } finally { busy = false; if (!sent) renderMeta(); }
  await boot(false, DATE);
}
async function discard(){
  if (!confirm(`丢弃 ${DATE} 在本机的全部改动？线上版本不受影响。`)) return;
  clearTimeout(timer); timer = null;
  await chain;
  P = {set: {}, remove: [], take: null}; UNSAVED = false;
  await api('/api/issue/discard', {date: DATE});
  await boot(false, DATE);
}

// sync=true：先从 GitHub 取最新版本
async function boot(sync, keep){
  setState(sync ? '同步中…' : '载入中…');
  if (sync) { RESULT = null; XRESULT = null; }                       // 手动同步 = 重新开始，上一次推送的结果提示不再留着
  $('btnSync').disabled = true;
  try {
    const j = await api('/api/issues' + (sync ? '?sync=1' : ''));
    if (!j.ok) { setState(j.error, 'err'); return; }
    ISSUES = j.issues; WARNING = j.warning || ''; GH = j.gh; ACTIONS = j.actions_url; CAN_TRANSLATE = !!j.translate;
    fillIssues();
    const date = keep || DATE || (ISSUES[0] || {}).date;
    if (date) await loadIssue(date); else setState('origin/main 上还没有任何一期', 'err');
    fillIssues();
  } catch (e) { setState('载入失败：' + e, 'err'); }
  finally { $('btnSync').disabled = false; }
}
window.addEventListener('beforeunload', (e) => { if (timer || UNSAVED) { e.preventDefault(); e.returnValue = ''; } });
setLang('zh');
setView('web');
boot(true);
</script>
</body>
</html>
"""
