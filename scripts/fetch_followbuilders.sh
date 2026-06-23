#!/usr/bin/env bash
# ════════════════════════════════════════════════════════════════════════
# 拉取 follow-builders 中央 feed（X 动态 + AI 播客 + 博客），输出 JSON 到 stdout。
# 这是「源 1」：复用 follow-builders skill 已经做好的去中心抓取，无需任何密钥。
#
# 用法：
#   bash scripts/fetch_followbuilders.sh                 # 打到 stdout
#   bash scripts/fetch_followbuilders.sh > data/fb_$(date +%F).json
#
# 它本质上只是跑 follow-builders skill 里的 prepare-digest.js（已封装好抓取逻辑）。
# 输出结构：{ status, stats, podcasts[], x[], blogs[], prompts{} }
# ════════════════════════════════════════════════════════════════════════
set -euo pipefail

# 允许用环境变量覆盖 skill 路径（默认装在用户 skills 目录）
FB_DIR="${FOLLOW_BUILDERS_DIR:-$HOME/.claude/skills/follow-builders}"
PREP="$FB_DIR/scripts/prepare-digest.js"

if [[ ! -f "$PREP" ]]; then
  echo "找不到 follow-builders 的 prepare-digest.js：$PREP" >&2
  echo "请确认已安装 follow-builders skill，或设置 FOLLOW_BUILDERS_DIR 指向其目录。" >&2
  exit 1
fi

if ! command -v node >/dev/null 2>&1; then
  echo "需要 node 运行 prepare-digest.js，但未找到 node。" >&2
  exit 1
fi

cd "$FB_DIR/scripts"
node prepare-digest.js
