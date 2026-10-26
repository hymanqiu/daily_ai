#!/usr/bin/env bash
# 把这次运行的用量记录（data/usage/，见 scripts/usage_log.py）提交回仓库。
# 各工作流最后一步 if: always() 调它：邮件、告警多在主提交之后才发，不单独补一次就记不全。
# 没有新记录就什么也不做；推送失败只警告——用量记录丢一次不该让运行标红。
set -u
[ -d data/usage ] || { echo "没有用量记录。"; exit 0; }
git config user.name "github-actions[bot]"
git config user.email "github-actions[bot]@users.noreply.github.com"
git add data/usage/ 2>/dev/null || true
if git diff --cached --quiet; then echo "用量记录没有新增。"; exit 0; fi
git commit -q -m "用量记录：${GITHUB_WORKFLOW:-本机} #${GITHUB_RUN_ID:-}" || exit 0
for i in 1 2 3; do
  git pull -q --rebase --autostash && git push -q && { echo "用量记录已推送（第 $i 次）"; exit 0; }
  echo "推送冲突，重试…"; sleep 3
done
echo "::warning::用量记录没推上去（不影响本次运行）"
exit 0
