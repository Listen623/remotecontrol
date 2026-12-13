#!/usr/bin/env bash
# review-guard.sh — 审查前后工作区快照校验
#
# 用途：审查跑在只读子代理（mode: plan）里，快照是第二道保险——
#       plan 模式若被绕过、或本技能被单独调用时没有隔离，靠「审查前后工作区指纹一致」
#       把「审查期间没改代码」变成机械可验证的事实。
#
# 用法：
#   bash scripts/review-guard.sh snapshot <TASK_DIR>   # 审查开始前
#   bash scripts/review-guard.sh check    <TASK_DIR>   # 审查结束后
#
# 退出码：
#   0  工作区未变动，本次审查可信
#   1  审查期间工作区被改动，本次审查作废
#   2  用法或环境错误（不在 git 仓库 / 缺少快照）
#
# 指纹 = git status --porcelain + git diff HEAD 的 sha256，排除 .workbuddy/（流程自身产物）。
set -u

MODE="${1:-}"
TASK_DIR="${2:-}"

usage() {
  echo "用法：review-guard.sh snapshot|check <TASK_DIR>"
  exit 2
}

[ -n "$MODE" ] && [ -n "$TASK_DIR" ] || usage
REPO=$(git rev-parse --show-toplevel 2>/dev/null) || { echo "ERROR: 不在 git 仓库内"; exit 2; }
STATE="$TASK_DIR/review-guard.sha"

# 排除 .workbuddy/：那是流程自身的产物目录（技能、记忆、任务目录），不是被审对象。
# 必须用 pathspec 排除，不能靠 grep 过滤输出 —— git diff HEAD 的输出里只有 hunk 内容，
# 不含文件路径行，grep 一个字符都拦不住；.workbuddy/ 入库后改一次技能就会让指纹变化。
EXCLUDES=(':(exclude).workbuddy')

fingerprint() {
  {
    git -C "$REPO" status --porcelain -- . "${EXCLUDES[@]}" 2>/dev/null || true
    git -C "$REPO" diff HEAD -- . "${EXCLUDES[@]}" 2>/dev/null || true
  } | sha256sum | cut -d' ' -f1
}

case "$MODE" in
  snapshot)
    mkdir -p "$TASK_DIR" || { echo "ERROR: 无法创建 $TASK_DIR"; exit 2; }
    fingerprint > "$STATE"
    echo "snapshot: $(cat "$STATE")"
    ;;
  check)
    [ -f "$STATE" ] || { echo "ERROR: 缺少快照 $STATE（先跑 snapshot）"; exit 2; }
    now=$(fingerprint)
    was=$(cat "$STATE")
    if [ "$now" = "$was" ]; then
      echo "OK: 审查期间工作区未变动"
      exit 0
    fi
    echo "CHANGED: 审查期间工作区被改动，本次审查作废"
    echo "  before=$was"
    echo "  after =$now"
    git -C "$REPO" status --porcelain -- . "${EXCLUDES[@]}" | head -20
    exit 1
    ;;
  *)
    usage
    ;;
esac
