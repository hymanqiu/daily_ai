#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
AI 每日观察 · 微信公众号分发（审核后触发）
══════════════════════════════════════════════════════════════════════════
读 build_wechat.py 生成的 site/wechat/<slug>/pack.json，二选一：
  · 认证号（已配 WECHAT_APPID/APPSECRET）：调 API 把当天图文「建成草稿」，
    你在公众号 App/后台 → 草稿箱 → 核对 → 发布。（仍保留人工那一下，防自动发错）
  · 个人订阅号（未配密钥，默认）：打印手动排版指引（个人主体无发布类 API 权限）。

⚠️ 认证号 API 须知：
  - 公众号后台需把【调用方公网 IP】加入 IP 白名单，否则取不到 access_token。
    GitHub Actions 出口 IP 不固定 → 建议在你本机（白名单 IP）跑此脚本。
  - 微信正文外链会被清洗成不可点，所以图文里的 url 是灰色可长按文字；真正可点的
    「阅读原文」(content_source_url) 指向归档站永久页。

环境变量（认证号）：WECHAT_APPID / WECHAT_APPSECRET，可选 WECHAT_AUTHOR
用法：
  python scripts/publish_wechat.py data/digest_2026-06-23.json            # 看指引/建草稿
  python scripts/publish_wechat.py data/digest_2026-06-23.json --dry-run  # 只打印将执行的动作
  WECHAT_DIR=site/wechat/2026-06-23 python scripts/publish_wechat.py      # 直接指定素材目录
"""

import os
import re
import sys
import json
import argparse
import datetime

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
SITE_DIR = os.path.abspath(os.environ.get("SITE_DIR", os.path.join(ROOT, "site")))
WX_API = "https://api.weixin.qq.com/cgi-bin"


def resolve_wechat_dir(digest_path):
    """定位 site/wechat/<slug>/：优先环境变量 WECHAT_DIR；否则从 digest 推 slug。"""
    if os.environ.get("WECHAT_DIR"):
        return os.environ["WECHAT_DIR"]
    if digest_path and os.path.exists(digest_path):
        with open(digest_path, encoding="utf-8") as f:
            d = json.load(f)
        slug = d["date"] + (f"_{d.get('edition')}" if d.get("edition") else "")
        return os.path.join(SITE_DIR, "wechat", slug)
    # 兜底：取最新一期
    base = os.path.join(SITE_DIR, "wechat")
    subs = sorted([s for s in os.listdir(base)
                   if re.match(r"^\d{4}-\d{2}-\d{2}", s)]) if os.path.isdir(base) else []
    if not subs:
        print("错误：找不到任何 site/wechat/<date>/，请先跑 build_wechat.py", file=sys.stderr)
        sys.exit(1)
    return os.path.join(base, subs[-1])


def load_pack(wechat_dir):
    path = os.path.join(wechat_dir, "pack.json")
    if not os.path.exists(path):
        print(f"错误：找不到 {path}\n请先运行：python scripts/build_wechat.py data/digest_<date>.json",
              file=sys.stderr)
        sys.exit(1)
    with open(path, encoding="utf-8") as f:
        return json.load(f)


def manual_guide(wechat_dir, pack):
    wx_html = os.path.join(wechat_dir, pack.get("wechat_html", ""))
    covers = pack.get("images") or {}
    print("未配置 WECHAT_APPID/APPSECRET → 走【手动排版】（个人订阅号无发布 API 权限）。\n")
    print("步骤：")
    print(f"  1. 浏览器打开微信图文：file://{os.path.abspath(wx_html)}")
    print("  2. 全选复制【渲染后的内容】（不是源码），粘进 公众号编辑器 / 秀米 / 135 排版；")
    print(f"  3. 设封面：{os.path.join(wechat_dir, covers.get('cover_wide') or 'cover_wide.png')}"
          f"（头条/分享大图）、{os.path.join(wechat_dir, covers.get('cover_square') or 'cover_square.png')}（方图）；")
    print(f"  4. 「阅读原文」填：{pack.get('permalink') or '（部署后的当天永久页 URL）'}；")
    print("  5. 核对 → 发布。\n")
    print("可用作公众号「摘要」的导语：")
    print("─" * 56)
    print(pack.get("intro", ""))
    print("─" * 56)
    print("（想用 API 自动建草稿？需把主体升级为个体工商户/企业并完成微信认证。）")


def get_token(client, appid, secret):
    r = client.get(f"{WX_API}/token",
                   params={"grant_type": "client_credential", "appid": appid, "secret": secret})
    r.raise_for_status()
    data = r.json()
    if "access_token" not in data:
        raise RuntimeError(f"获取 access_token 失败：{data}（多半是 IP 未加白名单）")
    return data["access_token"]


def add_thumb_material(client, token, path):
    """add_material(type=image)：返回封面用的 media_id。"""
    with open(path, "rb") as f:
        files = {"media": (os.path.basename(path), f, "image/png")}
        r = client.post(f"{WX_API}/material/add_material",
                        params={"access_token": token, "type": "image"}, files=files)
    r.raise_for_status()
    data = r.json()
    if "media_id" not in data:
        raise RuntimeError(f"add_material 失败：{data}")
    return data["media_id"]


def inner_body(html_text):
    """取微信图文 HTML 的 <body> 内层（含内联样式的 <section> 正文）。

    用非贪心 .*? 避免万一有多个 </body> 时吞过头；抽不到（理论上不会，本项目的图文必有 <body>）
    则告警并退回原文，提醒人工核查而非静默把整篇 doctype/head 发给微信。
    """
    m = re.search(r"<body[^>]*>(.*?)</body>", html_text, re.S)
    if not m:
        print("警告：未能从图文 HTML 抽出 <body> 内层，退回整篇（请核查 build_wechat 产物）。",
              file=sys.stderr)
        return html_text
    return m.group(1).strip()


def main():
    ap = argparse.ArgumentParser(description="微信公众号分发（认证号建草稿 / 个人号手动指引）")
    ap.add_argument("digest_path", nargs="?", help="data/digest_<date>.json（也可用 WECHAT_DIR 直接指目录）")
    ap.add_argument("--dry-run", action="store_true", help="只打印将执行的动作，不调用接口")
    args = ap.parse_args()

    wechat_dir = resolve_wechat_dir(args.digest_path)
    pack = load_pack(wechat_dir)

    appid = os.environ.get("WECHAT_APPID")
    secret = os.environ.get("WECHAT_APPSECRET")
    if not (appid and secret):
        manual_guide(wechat_dir, pack)
        return

    cover_name = (pack.get("images") or {}).get("cover_square") or "cover_square.png"
    cover_path = os.path.join(wechat_dir, cover_name)
    wx_html_path = os.path.join(wechat_dir, pack.get("wechat_html", ""))
    print(f"认证号 API 路径：上传封面 → 套用图文正文 → draft/add 建草稿。")
    if args.dry_run:
        print("[dry-run] 未实际调用微信接口。")
        return
    if not (pack.get("wechat_html") and os.path.exists(wx_html_path)):
        print(f"错误：找不到微信图文 {wx_html_path}（请先跑 build_wechat.py）", file=sys.stderr)
        sys.exit(1)
    if not os.path.exists(cover_path):
        print(f"错误：找不到封面 {cover_path}（请先跑 build_wechat.py 生成封面，或用 --no-cover 后手动补图）",
              file=sys.stderr)
        sys.exit(1)

    import httpx
    body_html = open(wx_html_path, encoding="utf-8").read()
    with httpx.Client(timeout=120) as client:
        token = get_token(client, appid, secret)
        thumb_id = add_thumb_material(client, token, cover_path)
        article = {
            "title": (pack.get("headline") or "AI 每日观察")[:64],
            "author": os.environ.get("WECHAT_AUTHOR", "AI 每日观察"),
            "digest": (pack.get("intro", "").split("\n")[0])[:120],
            "thumb_media_id": thumb_id,
            "content": inner_body(body_html),
            "content_source_url": pack.get("permalink", ""),
            "need_open_comment": 0,
            "only_fans_can_comment": 0,
        }
        # 微信要求 JSON 内中文为原文 UTF-8（非 \u 转义）
        r = client.post(f"{WX_API}/draft/add", params={"access_token": token},
                        content=json.dumps({"articles": [article]},
                                           ensure_ascii=False).encode("utf-8"))
        r.raise_for_status()
        data = r.json()
        if "media_id" not in data:
            print(f"建草稿失败：{data}", file=sys.stderr)
            sys.exit(1)
        print(f"草稿已创建 ✓ media_id={data['media_id']}")
        print("请打开公众号 App / 后台 → 草稿箱 → 核对 → 发布。")


if __name__ == "__main__":
    main()
