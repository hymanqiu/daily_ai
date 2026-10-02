# -*- coding: utf-8 -*-
"""
「我的判断」（my_take）· 读取与审核门控
══════════════════════════════════════════════════════════════════════════
个人品牌的核心是「署名的观点」。日报全程自动生成，所以这段观点由 AI 起草、
**人审核后才对外署名**——未审核的草稿绝不进入网页 / 邮件 / 微信 / X。

digest JSON 里的形态：
  "my_take": {
    "zh": "2~3 句中文判断",
    "en": "2~3 sentences, English（英文页与英文 X thread 用）",
    "approved": false          # ← 草稿；审核通过（true）才会对外显示
  }
  审核入口是 scripts/set_take.py（Actions 里的「审核『我的判断』」表单，手机可用）；它还可能
  往这个对象里记 approved_at / ai_draft 两个元数据键，渲染方一律不读。

规则（唯一真源，build_site / build_wechat / send_email / build_x_thread 都走这里；
起草的 generate_brief 与审核的 set_take 也用这里的 normalize / text_problem 校验）：
  - approved 必须是布尔 true（字符串 "true" / 1 都不算，宁严勿松）；
  - 该语言文字为空 → 不显示（英文页只显示 en，不会拿中文顶替）；
  - 返回的是纯文本，渲染方各自负责转义。
"""

TAKE_MAX_CHARS = 600      # 防呆：一段「判断」不该是长文；超出则不渲染，避免误贴整篇进去


# 从手机粘贴来的文字常夹带看不见的字符：零宽空格 / BOM / 双向控制符（后者能让显示顺序与实际不符）
_INVISIBLE = dict.fromkeys([0x200B, 0xFEFF, *range(0x202A, 0x202F), *range(0x2066, 0x206A)])


def normalize(s):
    """文字归一：去掉不可见字符，空白（含换行）折叠成单个空格。"""
    return " ".join(str(s or "").translate(_INVISIBLE).split())


_clean = normalize


def text_problem(text):
    """一段已 normalize 的文字能否对外显示：返回问题描述，合格返回 ''。"""
    if not text:
        return "为空"
    if len(text) > TAKE_MAX_CHARS:
        return f"过长（{len(text)} 字 > 上限 {TAKE_MAX_CHARS}）"
    return ""


def raw_take(digest):
    """取原始 my_take 对象（可能不存在 / 形态不对 → 返回 {}）。"""
    t = (digest or {}).get("my_take")
    return t if isinstance(t, dict) else {}


def is_approved(digest):
    return raw_take(digest).get("approved") is True


def approved_take(digest, lang="zh"):
    """已审核通过的 my_take 文字（lang: 'zh' | 'en'）；未审核 / 为空 / 过长 → ''。"""
    t = raw_take(digest)
    if t.get("approved") is not True:
        return ""
    text = _clean(t.get("en" if lang == "en" else "zh"))
    return "" if text_problem(text) else text


def draft_take(digest, lang="zh"):
    """草稿文字（供 x_thread 草稿文件给作者过目；绝不用于对外渲染）。"""
    return _clean(raw_take(digest).get("en" if lang == "en" else "zh"))
