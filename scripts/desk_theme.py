# -*- coding: utf-8 -*-
"""本地后台三个页面（编辑台 / 数据 / 订阅频道）共用的样式：配色和左侧导航条。

方向 A「报社编辑部」（2026-10-26 改版）：暖色纸感、宋体标题、金色强调，和网站 / 邮件同一套颜色。
三个页面各自的 HTML 里放占位符，模块加载时替换：
  /*DESK_THEME*/  → THEME_CSS（配色变量 + 导航条，含窄屏下导航条横排）
  <!--DESK_RAIL:xxx-->  → rail_html("xxx")（xxx = edit / metrics / sources，当前页高亮）
"""

THEME_CSS = r"""
  :root {
    --bg: #f4efe6; --panel: #fffdf8; --panel2: #f7f2e8; --line: #e3d9c8; --line2: #d4c7b0;
    --fg: #1f1b16; --muted: #7a7062; --accent: #b8862f; --accent-soft: #f6ead2; --on-accent: #ffffff;
    --ok: #2f8a5b; --ok-soft: #e3f2e9; --warn: #b8702f; --warn-soft: #fbecd9; --err: #b8443a; --err-soft: #f8e1dd;
    --rail: #1c2b3a; --rail-fg: #c9d3de;
    --serif: "Songti SC", "Noto Serif SC", "Source Han Serif SC", Georgia, serif;
    --shadow: 0 1px 2px rgba(60,40,10,.05), 0 4px 14px rgba(60,40,10,.05);
  }
  /* 左边的深色导航条：改稿 / 数据 / 订阅频道 / 退出 */
  .rail { background: var(--rail); display: flex; flex-direction: column; align-items: center; gap: 6px; padding: 14px 0; }
  .rail .logo { width: 36px; height: 36px; border-radius: 10px; background: var(--accent); color: var(--on-accent); display: grid; place-items: center;
    font: 700 16px/1 Georgia, serif; text-decoration: none; margin-bottom: 12px; }
  .rail .nav { width: 56px; padding: 8px 0 6px; border-radius: 10px; color: var(--rail-fg); text-align: center; font-family: inherit; font-size: 11px; line-height: 1.3; white-space: nowrap;
    text-decoration: none; background: none; border: 0; cursor: pointer; }
  .rail .nav svg { width: 20px; height: 20px; display: block; margin: 0 auto 3px; stroke: currentColor; fill: none; stroke-width: 1.7; stroke-linecap: round; stroke-linejoin: round; }
  .rail .nav:hover { color: #fff; } .rail .nav.on { background: rgba(255,255,255,.1); color: #fff; }
  .rail .grow { flex: 1; }
  @media (max-width: 900px) {
    /* 窄屏：导航条横过来放在最上面（不吸顶），省出竖向空间 */
    .rail { flex-direction: row; padding: 6px 10px; gap: 4px; overflow-x: auto; position: static; height: auto; }
    .rail .logo { width: 30px; height: 30px; margin: 0 6px 0 0; flex: none; }
    .rail .nav { width: auto; display: flex; align-items: center; gap: 5px; padding: 6px 10px; flex: none; }
    .rail .nav svg { margin: 0; width: 17px; height: 17px; }
  }
"""

_NAV = [
    ("edit", "/", "改稿", '<path d="M4 20h4L19 9l-4-4L4 16z"/><path d="M13 7l4 4"/>'),
    ("metrics", "/metrics", "数据", '<path d="M4 20V10M10 20V4M16 20v-7M22 20H2"/>'),
    ("sources", "/sources", "订阅频道", '<path d="M4 11a9 9 0 0 1 9 9M4 4a16 16 0 0 1 16 16"/><circle cx="5" cy="19" r="1.5"/>'),
]


def rail_html(active):
    cur = ' aria-current="page"'
    links = "\n".join(
        f'  <a class="nav{" on" if key == active else ""}" href="{href}"{cur if key == active else ""}>'
        f'<svg viewBox="0 0 24 24">{icon}</svg>{label}</a>' for key, href, label, icon in _NAV)
    return ('<nav class="rail" aria-label="页面">\n'
            '  <a class="logo" href="/" title="NeuronX 编辑台">N</a>\n'
            f'{links}\n'
            '  <span class="grow"></span>\n'
            '  <button class="nav" onclick="logout()"><svg viewBox="0 0 24 24"><path d="M15 4h4v16h-4M10 8l-4 4 4 4M6 12h10"/></svg>退出登录</button>\n'
            '</nav>')


def apply(html):
    """把页面里的占位符换成共用样式和导航条。"""
    import re
    html = html.replace("/*DESK_THEME*/", THEME_CSS)
    return re.sub(r"<!--DESK_RAIL:(\w+)-->", lambda m: rail_html(m.group(1)), html)
