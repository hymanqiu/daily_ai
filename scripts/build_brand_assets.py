#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
NeuronX · 品牌图生成（字标 logo，HTML → PNG）
══════════════════════════════════════════════════════════════════════════
黑白风格：黑底、粗体白字，栏目名「一手 AI 日报」做大字在上，小字 NeuronX 在下。唯一的颜色是一根金色短横——
它是「一手」的「一」，也是栏目的记号。报头不带口号和英文标语。
纯字标、不依赖插画，缩到 32px 的头像也认得出；也没有任何生成工具的水印。

产出（assets/brand/）：
  icon_dark_512.png / icon_light_512.png   方形头像「nX」两个配色（X / YouTube / 公众号头像）
  icon_180.png                             站点 favicon（深色版）
  x_banner_1500x500.png                    X 个人主页横幅
  youtube_banner_2048x1152.png             YouTube 频道横幅（内容居中、全在 1235×338 安全区里）
  og_default_1200x630.png                  默认分享卡（首页 / 订阅页被分享时显示；没有当日封面的日报页也用它）
  og_weekly_1200x630.png                   周刊分享卡（周刊页被分享时显示；周刊没有每日封面）
  wordmark_1200x360.png                    横版字标（邮件页眉、文档）
  podcast_cover_1400.png                   播客封面 1400×1400（Apple Podcasts 规格；拷到 site/podcast_cover.png，订阅源引用它）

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


def lockup_html(size, fg, title=None):
    """报头：栏目名「一手 AI 日报」做大字在上，下面一行金色短横 + 小字 NeuronX（不再带口号和英文标语）。"""
    title = title or PRODUCT_ZH
    sub = max(22, round(size * 0.3))
    return (f'<div class="cn" style="font-size:{size}px;font-weight:900;color:{fg};letter-spacing:-.01em;line-height:1.1;">{title}</div>'
            f'<div style="display:flex;align-items:center;gap:{sub * 0.5:.0f}px;margin-top:{size * 0.22:.0f}px;">'
            f'<div class="bar" style="width:{sub * 1.8:.0f}px;height:{max(4, sub * 0.2):.0f}px;"></div>'
            f'<div class="wm" style="font-size:{sub}px;color:{GREY};letter-spacing:.04em;">{BRAND_ZH}</div></div>')


def icon(fg, bg):
    body = (f'<div style="width:512px;height:512px;display:flex;flex-direction:column;align-items:center;justify-content:center;">'
            f'<div class="wm" style="font-size:300px;color:{fg};letter-spacing:-.05em;margin-top:-20px;">nX</div>'
            f'<div class="bar" style="width:150px;height:22px;margin-top:22px;"></div></div>')
    return page(512, 512, bg, body)


def banner():
    body = (f'<div style="width:1500px;height:500px;display:flex;flex-direction:column;justify-content:center;padding:0 0 0 420px;">'
            f'{lockup_html(120, WHITE)}'
            f'<div class="cn" style="font-size:24px;font-weight:500;color:{GREY};margin-top:28px;">{BLURB_ZH}</div></div>')
    return page(1500, 500, BLACK, body)


def youtube_banner():
    """YouTube 横幅 2048×1152：电视 / 电脑 / 手机裁得不一样，只有中间 1235×338 一定看得见，所以整块内容居中放在这个区域里。"""
    body = (f'<div style="width:2048px;height:1152px;display:flex;flex-direction:column;justify-content:center;align-items:center;">'
            f'<div>{lockup_html(130, WHITE)}'
            f'<div class="cn" style="font-size:44px;font-weight:500;color:{GREY};margin-top:34px;letter-spacing:.06em;white-space:nowrap;">{TAGLINE_ZH}</div></div></div>')
    return page(2048, 1152, BLACK, body)


def og():
    body = (f'<div style="width:1200px;height:630px;padding:80px 90px;display:flex;flex-direction:column;justify-content:space-between;">'
            f'<div class="mono" style="font-size:22px;color:{GREY};">{DOMAIN}</div>'
            f'<div>{lockup_html(150, WHITE)}</div>'
            f'<div class="cn" style="font-size:25px;font-weight:500;color:{GREY};white-space:nowrap;">{BLURB_ZH}</div></div>')
    return page(1200, 630, BLACK, body)


def og_weekly():
    """周刊分享卡：同一套黑底白字，栏目行换成「一手 AI 周刊」，下面一句话讲清周刊是什么。"""
    body = (f'<div style="width:1200px;height:630px;padding:80px 90px;display:flex;flex-direction:column;justify-content:space-between;">'
            f'<div class="mono" style="font-size:22px;color:{GREY};">{DOMAIN}</div>'
            f'<div>{lockup_html(150, WHITE, WEEKLY_ZH)}</div>'
            f'<div class="cn" style="font-size:27px;font-weight:500;color:{GREY};">{WEEKLY_BLURB_ZH}</div></div>')
    return page(1200, 630, BLACK, body)


def wordmark():
    body = (f'<div style="width:1200px;height:360px;display:flex;flex-direction:column;align-items:flex-start;justify-content:center;padding-left:120px;">'
            f'{lockup_html(110, WHITE)}</div>')
    return page(1200, 360, BLACK, body)


def podcast_cover():
    """播客封面 1400×1400：同一套黑底白字——上面「nX」头像字标 + 金色短横，中间栏目名「一手 AI 日报」+ NeuronX，
    下面一行口号。播客 App 里会缩到 60~300 像素，所以字都大、留白都宽，不放长句。"""
    body = (f'<div style="width:1400px;height:1400px;display:flex;flex-direction:column;align-items:center;justify-content:center;'
            f'text-align:center;padding:0 110px;">'
            f'<div class="wm" style="font-size:330px;color:{WHITE};letter-spacing:-.05em;line-height:.9;">nX</div>'
            f'<div class="bar" style="width:170px;height:26px;margin:34px 0 86px;"></div>'
            f'<div class="cn" style="font-size:168px;font-weight:900;color:{WHITE};letter-spacing:-.01em;line-height:1.1;white-space:nowrap;">{PRODUCT_ZH}</div>'
            f'<div style="display:flex;align-items:center;gap:26px;margin-top:38px;">'
            f'<div class="bar" style="width:92px;height:12px;"></div>'
            f'<div class="wm" style="font-size:52px;color:{GREY};letter-spacing:.04em;">{BRAND_ZH}</div></div>'
            f'<div class="cn" style="font-size:56px;font-weight:500;color:{GREY};letter-spacing:.12em;margin-top:96px;white-space:nowrap;">{TAGLINE_ZH}</div>'
            f'</div>')
    return page(1400, 1400, BLACK, body)


ASSETS = [
    ("icon_dark_512.png", 512, 512, lambda: icon(WHITE, BLACK)),
    ("icon_light_512.png", 512, 512, lambda: icon(BLACK, WHITE)),
    ("x_banner_1500x500.png", 1500, 500, banner),
    ("youtube_banner_2048x1152.png", 2048, 1152, youtube_banner),
    ("og_default_1200x630.png", 1200, 630, og),
    ("og_weekly_1200x630.png", 1200, 630, og_weekly),
    ("wordmark_1200x360.png", 1200, 360, wordmark),
    ("podcast_cover_1400.png", 1400, 1400, podcast_cover),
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
