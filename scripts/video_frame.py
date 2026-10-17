#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""新闻视频的画幅：各步共用的一组常量（抓画面 / 节拍 / 划亮片段 / 合成 / 草稿导出都从这里取，别各写一份）。

  成片 2560×1440、30fps（2026-10-17 起；原 1920×1080。1080p 传 YouTube 会被压得很糊，1440p 起 YouTube 用 VP9，清晰得多）。
  卡片模板（templates/video_card.html）和 ASS 字幕的字号 / 边距仍按 1920×1080 设计，渲染时按 SCALE 等比放大：
  卡片用 Playwright 的 device_scale_factor=SCALE 截图，字幕的像素数用 px() 换算。
"""

DESIGN_W, DESIGN_H = 1920, 1080          # 模板 / 字幕的设计稿尺寸（CSS 像素）
W, H = 2560, 1440                        # 成片像素
FPS = 30
SCALE = W / DESIGN_W                     # 设计稿 → 成片的放大倍数（4/3）


def px(n):
    """设计稿上的像素数 → 成片像素数（取整）。"""
    return int(round(n * SCALE))
