#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
一手 AI · 品牌图生成（字标 logo，HTML → PNG）
══════════════════════════════════════════════════════════════════════════
品牌是「一手 AI」：一手信源 + 亲手落地。logo 用纯字标——「一」是金色的一横，「手」是正文色，
不依赖任何插画，缩到 32px 的头像也认得出。用和站点同一套字体与配色（Noto Serif SC / 墨黑 / 纸色 / 金），
所以头像、站点、封面看起来是一家。

产出（assets/brand/）：
  icon_dark_512.png / icon_light_512.png   方形头像两个配色（X / YouTube / 公众号头像）
  icon_180.png                             站点 favicon（取深色版）
  x_banner_1500x500.png                    X 个人主页横幅
  og_default_1200x630.png                  默认分享卡（首页 / 订阅页被分享时显示）
  wordmark_1200x360.png                    横版字标（邮件页眉、文档）

需要 playwright + chromium（与 build_wechat 的封面渲染同一套依赖）；字体走 Google Fonts，需联网。
改文案或配色：改下面的常量后重跑即可。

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
from brand import BRAND_ZH, TAGLINE_ZH, BLURB_ZH, BRAND_EN  # noqa: E402

INK, PAPER, GOLD, NAVY, MUTED = "#14110f", "#f7f4ee", "#c9973a", "#1c2b3a", "#8a8378"
FONTS = ("https://fonts.googleapis.com/css2?family=Noto+Serif+SC:wght@700;900&family=Noto+Sans+SC:wght@400;500;700"
         "&family=Spline+Sans+Mono:wght@500;700&display=swap")


def page(w, h, bg, body, extra_css=""):
    return f"""<!DOCTYPE html><html><head><meta charset="utf-8"><link rel="stylesheet" href="{FONTS}">
<style>*{{box-sizing:border-box;margin:0;padding:0}}html,body{{width:{w}px;height:{h}px;background:{bg};overflow:hidden}}
.serif{{font-family:'Noto Serif SC',serif;font-weight:900}} .sans{{font-family:'Noto Sans SC',sans-serif}}
.mono{{font-family:'Spline Sans Mono',monospace;font-weight:700;letter-spacing:.28em;text-transform:uppercase}}
.mark{{display:flex;align-items:center;justify-content:center}}
.bar{{background:{GOLD};border-radius:999px;flex:none}}{extra_css}</style></head><body>{body}</body></html>"""


def mark(size, fg):
    """字标本体：一根金色横条（一）+「手」。size = 「手」的字号。"""
    return (f'<div class="mark" style="gap:{size * 0.07:.0f}px;">'
            f'<div class="bar" style="width:{size * 0.78:.0f}px;height:{size * 0.13:.0f}px;"></div>'
            f'<div class="serif" style="font-size:{size}px;line-height:1;color:{fg};">手</div></div>')


def icon(fg, bg, sub):
    body = (f'<div style="width:512px;height:512px;display:flex;flex-direction:column;align-items:center;justify-content:center;">'
            f'<div style="margin-top:-10px;">{mark(230, fg)}</div>'
            f'<div class="mono" style="font-size:34px;color:{sub};margin-top:30px;padding-left:.28em;">AI</div></div>')
    return page(512, 512, bg, body)


def banner():
    body = (f'<div style="width:1500px;height:500px;display:flex;align-items:center;padding:0 110px;gap:70px;">'
            f'<div style="display:flex;align-items:flex-end;gap:22px;flex:none;">{mark(190, PAPER)}'
            f'<span class="mono" style="font-size:54px;color:{GOLD};letter-spacing:.2em;padding-bottom:18px;">AI</span></div>'
            f'<div style="border-left:3px solid {GOLD};padding-left:44px;">'
            f'<div class="serif" style="font-size:58px;color:{PAPER};line-height:1.25;">{TAGLINE_ZH}</div>'
            f'<div class="sans" style="font-size:25px;color:#cfc8ba;line-height:1.7;margin-top:16px;max-width:760px;">{BLURB_ZH}</div>'
            f'</div></div>')
    return page(1500, 500, INK, body)


def og():
    body = (f'<div style="width:1200px;height:630px;padding:76px 90px;display:flex;flex-direction:column;justify-content:space-between;">'
            f'<div class="mono" style="font-size:24px;color:{GOLD};">{BRAND_EN}</div>'
            f'<div><div style="display:flex;align-items:flex-end;gap:24px;justify-content:flex-start;">{mark(200, PAPER)}'
            f'<span class="mono" style="font-size:62px;color:{GOLD};letter-spacing:.2em;padding-bottom:20px;">AI</span></div>'
            f'<div class="serif" style="font-size:54px;color:{PAPER};margin-top:30px;">{TAGLINE_ZH}</div></div>'
            f'<div class="sans" style="font-size:28px;color:#cfc8ba;">{BLURB_ZH}</div></div>')
    return page(1200, 630, INK, body)


def wordmark():
    body = (f'<div style="width:1200px;height:360px;display:flex;align-items:center;justify-content:center;gap:40px;">'
            f'{mark(200, INK)}'
            f'<div><div class="mono" style="font-size:64px;color:{INK};letter-spacing:.2em;">AI</div>'
            f'<div class="sans" style="font-size:30px;color:{MUTED};margin-top:14px;font-weight:500;">{TAGLINE_ZH}</div></div></div>')
    return page(1200, 360, PAPER, body)


ASSETS = [
    ("icon_dark_512.png", 512, 512, lambda: icon(PAPER, INK, GOLD)),
    ("icon_light_512.png", 512, 512, lambda: icon(INK, PAPER, GOLD)),
    ("x_banner_1500x500.png", 1500, 500, banner),
    ("og_default_1200x630.png", 1200, 630, og),
    ("wordmark_1200x360.png", 1200, 360, wordmark),
]


def main():
    ap = argparse.ArgumentParser(description="生成一手 AI 的品牌图")
    ap.add_argument("--out", default=os.path.join(ROOT, "assets", "brand"), help="输出目录")
    args = ap.parse_args()
    from playwright.sync_api import sync_playwright
    os.makedirs(args.out, exist_ok=True)
    with sync_playwright() as p:
        b = p.chromium.launch()
        for name, w, h, make in ASSETS:
            pg = b.new_page(viewport={"width": w, "height": h}, device_scale_factor=1)
            pg.set_content(make(), wait_until="networkidle")
            pg.evaluate("document.fonts.ready")
            pg.wait_for_timeout(400)
            pg.screenshot(path=os.path.join(args.out, name), clip={"x": 0, "y": 0, "width": w, "height": h})
            pg.close()
            print(f"✓ {name}")
        # favicon：同一张深色头像，用设备像素比缩到 180
        pg = b.new_page(viewport={"width": 512, "height": 512}, device_scale_factor=180 / 512)
        pg.set_content(icon(PAPER, INK, GOLD), wait_until="networkidle")
        pg.evaluate("document.fonts.ready")
        pg.wait_for_timeout(400)
        pg.screenshot(path=os.path.join(args.out, "icon_180.png"))
        pg.close()
        b.close()
        print("✓ icon_180.png")
    return 0


if __name__ == "__main__":
    sys.exit(main())
