#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
NeuronX · 品牌图生成（字标 logo，HTML → PNG）
══════════════════════════════════════════════════════════════════════════
主品牌 NeuronX 沿用原有的黑白风格：黑底、粗体白字。唯一的颜色是一根金色短横——
它是「一手」的「一」，也是栏目「一手 AI 日报」的记号，把品牌和栏目连在一起。
纯字标、不依赖插画，缩到 32px 的头像也认得出；也没有任何生成工具的水印。

产出（assets/brand/）：
  icon_dark_512.png / icon_light_512.png   方形头像「nX」两个配色（X / YouTube / 公众号头像）
  icon_180.png                             站点 favicon（深色版）
  x_banner_1500x500.png                    X 个人主页横幅
  og_default_1200x630.png                  默认分享卡（首页 / 订阅页被分享时显示；没有当日封面的日报页也用它）
  og_weekly_1200x630.png                   周刊分享卡（周刊页被分享时显示；周刊没有每日封面）
  wordmark_1200x360.png                    横版字标（邮件页眉、文档）

需要 playwright + chromium（与 build_wechat 的封面渲染同一套依赖）；字体走 Google Fonts，需联网。
文案取自 scripts/brand.py；改配色改下面的常量后重跑即可。

用法：
  python scripts/build_brand_assets.py                 # 全部重出
  python scripts/build_brand_assets.py --out /tmp/x    # 换输出目录
"""

import os
import sys
import argparse

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE)
from brand import BRAND_ZH, PRODUCT_ZH, TAGLINE_ZH, BLURB_ZH, WEEKLY_ZH, WEEKLY_BLURB_ZH, DOMAIN  # noqa: E402

BLACK, WHITE, GOLD, GREY = "#000000", "#ffffff", "#c9973a", "#9a958c"
FONTS = ("https://fonts.googleapis.com/css2?family=Archivo:wdth,wght@87,900&family=Noto+Sans+SC:wght@500;700;900"
         "&family=Spline+Sans+Mono:wght@500;700&display=swap")


def page(w, h, bg, body):
    return f"""<!DOCTYPE html><html><head><meta charset="utf-8"><link rel="stylesheet" href="{FONTS}">
<style>*{{box-sizing:border-box;margin:0;padding:0}}html,body{{width:{w}px;height:{h}px;background:{bg};overflow:hidden}}
.wm{{font-family:'Archivo',sans-serif;font-weight:900;font-stretch:87%;letter-spacing:-.02em;line-height:1}}
.cn{{font-family:'Noto Sans SC',sans-serif}}
.mono{{font-family:'Spline Sans Mono',monospace;font-weight:700;letter-spacing:.3em;text-transform:uppercase}}
.bar{{background:{GOLD};border-radius:999px;flex:none}}</style></head><body>{body}</body></html>"""


def wordmark_html(size, fg):
    """NeuronX 字标：X 前不加空格，保持一个词。"""
    return f'<div class="wm" style="font-size:{size}px;color:{fg};">{BRAND_ZH}</div>'


def column_html(size, fg, text=None):
    """栏目行：金色短横 + 栏目名（默认「一手 AI 日报 · 口号」，取自 brand.py；周刊卡传自己的文字）。"""
    text = text or f"{PRODUCT_ZH} · {TAGLINE_ZH}"
    return (f'<div style="display:flex;align-items:center;gap:{size * 0.5:.0f}px;">'
            f'<div class="bar" style="width:{size * 1.8:.0f}px;height:{max(4, size * 0.2):.0f}px;"></div>'
            f'<div class="cn" style="font-size:{size}px;font-weight:700;color:{fg};letter-spacing:.06em;">{text}</div></div>')


def icon(fg, bg):
    body = (f'<div style="width:512px;height:512px;display:flex;flex-direction:column;align-items:center;justify-content:center;">'
            f'<div class="wm" style="font-size:300px;color:{fg};letter-spacing:-.05em;margin-top:-20px;">nX</div>'
            f'<div class="bar" style="width:150px;height:22px;margin-top:22px;"></div></div>')
    return page(512, 512, bg, body)


def banner():
    body = (f'<div style="width:1500px;height:500px;display:flex;flex-direction:column;justify-content:center;padding:0 0 0 420px;">'
            f'{wordmark_html(170, WHITE)}<div style="margin-top:30px;">{column_html(34, WHITE)}</div>'
            f'<div class="cn" style="font-size:24px;font-weight:500;color:{GREY};margin-top:20px;">{BLURB_ZH}</div></div>')
    return page(1500, 500, BLACK, body)


def og():
    body = (f'<div style="width:1200px;height:630px;padding:80px 90px;display:flex;flex-direction:column;justify-content:space-between;">'
            f'<div class="mono" style="font-size:22px;color:{GREY};">{DOMAIN}</div>'
            f'<div>{wordmark_html(190, WHITE)}<div style="margin-top:34px;">{column_html(40, WHITE)}</div></div>'
            f'<div class="cn" style="font-size:25px;font-weight:500;color:{GREY};white-space:nowrap;">{BLURB_ZH}</div></div>')
    return page(1200, 630, BLACK, body)


def og_weekly():
    """周刊分享卡：同一套黑底白字，栏目行换成「一手 AI 周刊」，下面一句话讲清周刊是什么。"""
    body = (f'<div style="width:1200px;height:630px;padding:80px 90px;display:flex;flex-direction:column;justify-content:space-between;">'
            f'<div class="mono" style="font-size:22px;color:{GREY};">{DOMAIN}</div>'
            f'<div>{wordmark_html(190, WHITE)}<div style="margin-top:34px;">{column_html(46, WHITE, f"{WEEKLY_ZH} · 每周一期")}</div></div>'
            f'<div class="cn" style="font-size:27px;font-weight:500;color:{GREY};">{WEEKLY_BLURB_ZH}</div></div>')
    return page(1200, 630, BLACK, body)


def wordmark():
    body = (f'<div style="width:1200px;height:360px;display:flex;flex-direction:column;align-items:center;justify-content:center;">'
            f'{wordmark_html(170, WHITE)}<div style="margin-top:26px;">{column_html(32, WHITE)}</div></div>')
    return page(1200, 360, BLACK, body)


ASSETS = [
    ("icon_dark_512.png", 512, 512, lambda: icon(WHITE, BLACK)),
    ("icon_light_512.png", 512, 512, lambda: icon(BLACK, WHITE)),
    ("x_banner_1500x500.png", 1500, 500, banner),
    ("og_default_1200x630.png", 1200, 630, og),
    ("og_weekly_1200x630.png", 1200, 630, og_weekly),
    ("wordmark_1200x360.png", 1200, 360, wordmark),
]


def main():
    ap = argparse.ArgumentParser(description="生成 NeuronX 的品牌图")
    ap.add_argument("--out", default=os.path.join(ROOT, "assets", "brand"), help="输出目录")
    args = ap.parse_args()
    from playwright.sync_api import sync_playwright
    os.makedirs(args.out, exist_ok=True)

    def shot(b, html, w, h, path, dsf=1):
        pg = b.new_page(viewport={"width": w, "height": h}, device_scale_factor=dsf)
        pg.set_content(html, wait_until="networkidle")
        pg.evaluate("document.fonts.ready")
        pg.wait_for_timeout(400)
        pg.screenshot(path=path)
        pg.close()

    with sync_playwright() as p:
        b = p.chromium.launch()
        for name, w, h, make in ASSETS:
            shot(b, make(), w, h, os.path.join(args.out, name))
            print(f"✓ {name}")
        shot(b, icon(WHITE, BLACK), 512, 512, os.path.join(args.out, "icon_180.png"), dsf=180 / 512)   # favicon：深色头像缩到 180
        print("✓ icon_180.png")
        b.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
