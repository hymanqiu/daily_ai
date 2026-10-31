# -*- coding: utf-8 -*-
"""
品牌名 · 唯一真源
══════════════════════════════════════════════════════════════════════════
主品牌是 **NeuronX**（域名 neuronxlab.com）：日报、工具、视频、咨询都在它名下。
「一手 AI 日报」是 NeuronX 的中文日报栏目名：一手信源（读原文再写）+ 亲手落地（作者在企业里真正做过）。
网页、邮件、微信图文、封面、品牌图都从这里取名字，要改名只改这一个文件。

  BRAND_ZH    主品牌                     NeuronX
  PRODUCT_ZH  日报栏目名                 一手 AI 日报
  FULL_ZH     对外完整写法               NeuronX · 一手 AI 日报
  BLURB_ZH    一句话介绍（订阅页、分享卡、横幅用）
  BRAND_EN / PRODUCT_EN / BLURB_EN   英文页用

2026-10-26 起不再有「口号」：原来的「一手信息，打破焦虑」整个去掉了（作者决定），网页 / 邮件 / 封面 / 横幅 / 描述里都只留名字。
  DOMAIN      站点域名（品牌图上印的）
"""

BRAND_ZH = "NeuronX"
PRODUCT_ZH = "一手 AI 日报"
FULL_ZH = BRAND_ZH + " · " + PRODUCT_ZH
WEEKLY_ZH = "一手 AI 周刊"            # 每周从日报合成的一期（edition=weekly）
WEEKLY_BLURB_ZH = "这一周真正变了什么，哪几件值得回头读，下周看什么。"      # 周刊分享卡 / 介绍用
# 抖音 / 视频号竖屏文案的结尾（2026-10-31：只有小红书用 AI晨读 人设，这两个平台用 NeuronX）
SHORT_OUTRO_ZH = f"每天替你读完英文一手信源，关注 {BRAND_ZH} 就行。"
BLURB_ZH = "AI 每天都在变，不必每条都追。我们替你读完英文一手信源，只留真正重要的几件事。"

BRAND_EN = "NeuronX"
PRODUCT_EN = "NeuronX AI Daily"
BLURB_EN = "AI moves fast; you don't have to chase all of it. We read the primary sources and keep the few things that matter."

DOMAIN = "neuronxlab.com"
