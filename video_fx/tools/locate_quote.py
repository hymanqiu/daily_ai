#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
动效 demo · 截图 + 原文定位：打开来源页 → 截 1920 宽整页图 → 找到要划亮的那句原文，输出它在图上的矩形。

产物（给 Remotion 用）：
  public/<name>.png          整页截图（最高 MAX_H 像素）
  public/<name>.json         {image, width, height, url, quote, rect:{x,y,width,height}, lines:[rect...]}
rect 是整句的外接框，lines 是按行拆开的框（划亮按行走，跨行时不会把行间空白一起刷绿）。

用法：
  python video_fx/tools/locate_quote.py https://openai.com/index/sophos "52%" --name sophos
  --quote 只要是页面上原样出现的一段文字即可（先精确匹配，找不到再忽略大小写/空白）。
"""

import os
import sys
import json
import argparse

HERE = os.path.dirname(os.path.abspath(__file__))
PUBLIC = os.path.join(os.path.dirname(HERE), "public")
W = 1920
MAX_H = 1080 * 4
UA = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/125.0 Safari/537.36"
HIDE_CSS = ("[id*='cookie' i],[class*='cookie' i],[id*='consent' i],[class*='consent' i],"
            "[aria-label*='cookie' i],[id*='gdpr' i],[class*='gdpr' i]{display:none!important}")

# 在页面里找原文：遍历文本节点，用 Range 拿到逐行的矩形（getClientRects 每行一个）
FIND_JS = r"""
(quote) => {
  const norm = s => s.replace(/\s+/g, ' ').toLowerCase();
  const walker = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
  const nodes = []; let text = '';
  while (walker.nextNode()) {
    const n = walker.currentNode;
    const st = getComputedStyle(n.parentElement || document.body);
    if (st.display === 'none' || st.visibility === 'hidden') continue;
    nodes.push({n, start: text.length}); text += n.data;
  }
  let at = text.indexOf(quote), len = quote.length;
  if (at < 0) {           // 宽松匹配：忽略大小写，空白归一（逐字符映射回原文位置）
    const map = []; let flat = '';
    for (let i = 0; i < text.length; i++) {
      const c = text[i];
      if (/\s/.test(c)) { if (flat.endsWith(' ')) continue; flat += ' '; } else flat += c.toLowerCase();
      map.push(i);
    }
    const j = flat.indexOf(norm(quote));
    if (j < 0) return null;
    at = map[j]; len = map[j + norm(quote).length - 1] - at + 1;
  }
  const locate = off => { for (let k = nodes.length - 1; k >= 0; k--) if (nodes[k].start <= off) return [nodes[k].n, off - nodes[k].start]; };
  const [sn, so] = locate(at), [en, eo] = locate(at + len - 1);
  const r = document.createRange(); r.setStart(sn, so); r.setEnd(en, eo + 1);
  const sy = window.scrollY, sx = window.scrollX;
  const lines = [...r.getClientRects()].filter(b => b.width > 2 && b.height > 2)
    .map(b => ({x: b.left + sx, y: b.top + sy, width: b.width, height: b.height}));
  // 同一行可能被拆成多个框（加粗/链接），按行合并
  const merged = [];
  for (const b of lines.sort((a, c) => a.y - c.y || a.x - c.x)) {
    const last = merged[merged.length - 1];
    if (last && Math.abs(last.y - b.y) < b.height / 2) {
      const x2 = Math.max(last.x + last.width, b.x + b.width), y2 = Math.max(last.y + last.height, b.y + b.height);
      last.x = Math.min(last.x, b.x); last.y = Math.min(last.y, b.y); last.width = x2 - last.x; last.height = y2 - last.y;
    } else merged.push({...b});
  }
  return merged;
}
"""


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("url")
    ap.add_argument("quote")
    ap.add_argument("--name", required=True)
    ap.add_argument("--pad", type=int, default=6, help="划亮框左右留白（像素）")
    ap.add_argument("--pad-y", type=int, default=2, help="划亮框上下留白（像素；太大相邻行会叠色）")
    args = ap.parse_args()

    from playwright.sync_api import sync_playwright
    os.makedirs(PUBLIC, exist_ok=True)
    img = os.path.join(PUBLIC, f"{args.name}.png")
    with sync_playwright() as p:
        b = p.chromium.launch()
        page = b.new_page(viewport={"width": W, "height": 1080}, user_agent=UA, device_scale_factor=1)
        page.goto(args.url, wait_until="networkidle", timeout=60000)
        page.add_style_tag(content=HIDE_CSS)
        page.wait_for_timeout(800)
        title = page.title()
        lines = page.evaluate(FIND_JS, args.quote)
        if not lines:
            sys.exit(f"页面「{title}」里找不到原文：{args.quote!r}")
        page_h = page.evaluate("document.documentElement.scrollHeight")
        # 截图窗口：以原文为中心取最多 MAX_H 高的一段
        top = min(min(l["y"] for l in lines), page_h)
        y0 = max(0, min(top - MAX_H // 2, page_h - MAX_H))
        h = min(MAX_H, page_h - y0)
        page.screenshot(path=img, full_page=True, clip={"x": 0, "y": y0, "width": W, "height": h})
        b.close()

    pad, py = args.pad, args.pad_y
    lines = [{"x": l["x"] - pad, "y": l["y"] - y0 - py, "width": l["width"] + 2 * pad, "height": l["height"] + 2 * py}
             for l in lines]
    x1 = min(l["x"] for l in lines); y1 = min(l["y"] for l in lines)
    x2 = max(l["x"] + l["width"] for l in lines); y2 = max(l["y"] + l["height"] for l in lines)
    out = {"image": f"{args.name}.png", "width": W, "height": h, "url": args.url, "title": title,
           "quote": args.quote, "rect": {"x": x1, "y": y1, "width": x2 - x1, "height": y2 - y1}, "lines": lines}
    with open(os.path.join(PUBLIC, f"{args.name}.json"), "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, indent=2)
    print(f"✓ {title} → {img}  ({W}×{h})，原文 {len(lines)} 行，框 {out['rect']}")


if __name__ == "__main__":
    main()
