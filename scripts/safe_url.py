# -*- coding: utf-8 -*-
"""
链接协议白名单 · safe_url
══════════════════════════════════════════════════════════════════════════
digest 里的 url 是第三方素材经 LLM 改写后的产物，不能假定它一定是网页地址。esc() 只做 HTML 转义，
拦不住 `javascript:alert(1)` / `data:text/html,...` 这类「转义后照样能点」的链接——所以凡是把
digest 提供的 url 放进 href 的地方，先过这里。

规则（唯一真源，build_site / send_email / build_wechat 都走这里）：
  - 去掉首尾空白后以 http:// 或 https:// 开头（大小写不敏感）→ 原样返回（去掉首尾空白）；
  - 其余一律返回空串（javascript: / data: / vbscript: / 相对路径 / 缺协议 / 非字符串）。
    调用方把空串当「没有链接」处理，和 url 字段本来就为空时的表现一致。

用白名单而不是黑名单：浏览器解析 href 时会忽略协议名的大小写、前导空白和控制字符、协议名中间的
Tab/换行，黑名单要把这些变体逐个列全；白名单只认「开头就是 http(s)://」，变体自然全部落空。
"""

import re

_HTTP = re.compile(r"https?://", re.I)


def safe_url(u):
    """http(s) 链接原样返回（去首尾空白）；其余返回 ""。"""
    if not isinstance(u, str):
        return ""
    u = u.strip()
    return u if _HTTP.match(u) else ""
