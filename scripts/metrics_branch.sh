#!/usr/bin/env bash
# 监控数据放在单独的 metrics 分支（不进 main：每天一次的提交会让 Vercel 多部署、和出刊工作流抢推送）。
#   bash scripts/metrics_branch.sh prepare <目录>   把 metrics 分支检出到 <目录>（还没有这个分支就建一个空的孤立分支）
#   bash scripts/metrics_branch.sh publish <目录>   提交 <目录>/metrics/ 并推到 origin metrics
# Vercel 读的是**被推送的那个提交里**的 vercel.json：main 上的 git.deploymentEnabled.metrics=false 管不到这个孤立分支，
# 所以这个分支自己也放一份 {"git": {"deploymentEnabled": false}}（10-26 第一次推送时就被做了一次预览部署）。
set -euo pipefail
cmd="${1:?prepare|publish}"; dir="${2:?目录}"
case "$cmd" in
  prepare)
    if git fetch -q origin metrics 2>/dev/null; then
      git worktree add -q -B metrics "$dir" FETCH_HEAD
    else
      git worktree add -q --detach "$dir"
      git -C "$dir" checkout -q --orphan metrics
      git -C "$dir" rm -rfq . >/dev/null
      git -C "$dir" clean -fdq
      printf '# metrics\n\n监控数据（scripts/collect_metrics.py 每天写一次），编辑台 /metrics 页读这里。不要合进 main。\n' > "$dir/README.md"
    fi
    mkdir -p "$dir/metrics"
    printf '{ "git": { "deploymentEnabled": false } }\n' > "$dir/vercel.json"
    ;;
  publish)
    cd "$dir"
    git config user.name "github-actions[bot]"
    git config user.email "github-actions[bot]@users.noreply.github.com"
    git add -A README.md vercel.json metrics
    if git diff --cached --quiet; then echo "监控数据没有变化。"; exit 0; fi
    git commit -q -m "监控数据：$(date -u +%F)"
    git push -q origin metrics
    echo "监控数据已推到 metrics 分支。"
    ;;
  *) echo "用法：prepare|publish <目录>" >&2; exit 2 ;;
esac
