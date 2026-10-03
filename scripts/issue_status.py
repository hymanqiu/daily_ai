# -*- coding: utf-8 -*-
"""
期次状态（status）· 草稿闸门
══════════════════════════════════════════════════════════════════════════
每天自动生成的日报先是**草稿**：网页会渲染出来供作者预览（带 noindex、不进归档索引 / RSS / sitemap），
但不发邮件、不算正式发布。作者看过、改过之后在「审核与发布」表单里选「发布这期」，才进归档并发邮件。

digest JSON 里的形态：
  "status": "draft"          # generate_brief 写入；publish_issue.py 改成 "published" 并记 published_at

规则（唯一真源，build_site / send_email / publish_issue 都走这里）：
  - 没有 status 字段 = 功能上线前的旧期次，按已发布处理（向后兼容）；
  - "published" = 已发布；
  - 其余任何值（含 "draft"、拼错的、类型不对的）一律按草稿处理——宁严勿松，别把半成品发出去。
"""

STATUS_DRAFT = "draft"
STATUS_PUBLISHED = "published"


def status_of(digest):
    """'draft' | 'published'。缺字段 → published（旧期次）；不是 'published' 的其他值 → draft。"""
    s = (digest or {}).get("status", STATUS_PUBLISHED) if isinstance(digest, dict) else STATUS_PUBLISHED
    return STATUS_PUBLISHED if s == STATUS_PUBLISHED else STATUS_DRAFT


def is_draft(digest):
    return status_of(digest) == STATUS_DRAFT


def entry_is_published(entry):
    """site/manifest 里的条目（build_site.ingest 回填 status；旧条目没有该键 → 已发布）。"""
    return status_of(entry) == STATUS_PUBLISHED
