#!/usr/bin/env bash
# 生成给 review agent 看的 diff 包
#
# 用法：scripts/make-diff.sh <输出目录> [base-ref]
#   base-ref 默认 HEAD（仓库无 commit 时自动退化为空树，视为全部新增）
#
# 产出（都在输出目录下）：
#   dev.diff        本次改动全文（已跟踪改动 + 未跟踪新文件）
#   dev.files.txt   改动文件清单
#   dev.meta.txt    行数与截断标记
#
# 退出码：0 有改动 / 3 无改动（编排器据此打回开发阶段）/ 2 参数错误

set -uo pipefail

OUT_DIR="${1:-}"
BASE="${2:-HEAD}"
PROJECT_ROOT="$(cd "$(dirname "$0")/.." && pwd)"
MAX_LINES="${DIFF_MAX_LINES:-4000}"

[ -n "$OUT_DIR" ] || { echo "usage: make-diff.sh <out-dir> [base-ref]" >&2; exit 2; }
mkdir -p "$OUT_DIR"
cd "$PROJECT_ROOT" || exit 2

if ! git rev-parse --verify "$BASE" > /dev/null 2>&1; then
  BASE="4b825dc642cb6eb9a060e54bf8d69288fbee4904"   # 空树
fi

TRACKED_DIFF="$OUT_DIR/dev.diff"
FILES_OUT="$OUT_DIR/dev.files.txt"

# 排除：流水线自身产物、构建产物、二进制
is_excluded() {
  case "$1" in
    .workbuddy/pipeline/*|.workbuddy/memory/*|android-app/build/*|android-app/app/build/*|android-app/.gradle/*) return 0 ;;
    *.apk|*.aar|*.jar|*.png|*.jpg|*.jpeg|*.webp|*.so|*.class) return 0 ;;
  esac
  return 1
}

# 1) 已跟踪文件的改动
git diff "$BASE" -- . \
  ':(exclude).workbuddy/pipeline' \
  ':(exclude).workbuddy/memory' \
  ':(exclude)android-app/build' \
  ':(exclude)android-app/app/build' \
  ':(exclude)android-app/.gradle' \
  ':(exclude)*.apk' ':(exclude)*.aar' ':(exclude)*.jar' \
  ':(exclude)*.png' ':(exclude)*.jpg' ':(exclude)*.webp' \
  > "$TRACKED_DIFF"

# 2) 未跟踪的新文件，逐个当"新增文件"输出（不碰 index）
git ls-files --others --exclude-standard -z \
  | while IFS= read -r -d '' f; do
      is_excluded "$f" && continue
      git diff --no-index --no-color -- /dev/null "$f" 2>/dev/null || true
    done >> "$TRACKED_DIFF"

# 3) 文件清单
{
  git diff --stat "$BASE" -- . \
    ':(exclude).workbuddy/pipeline' \
    ':(exclude)android-app/build' \
    ':(exclude)android-app/app/build' \
    ':(exclude)android-app/.gradle' 2>/dev/null
  git ls-files --others --exclude-standard | while IFS= read -r f; do
    is_excluded "$f" && continue
    echo " A  $f (新文件)"
  done
} > "$FILES_OUT"

LINES=$(wc -l < "$TRACKED_DIFF" | tr -d ' ')
{
  echo "base=$BASE"
  echo "lines=$LINES"
  echo "max=$MAX_LINES"
  if [ "$LINES" -gt "$MAX_LINES" ]; then
    echo "truncated=yes"
  else
    echo "truncated=no"
  fi
} > "$OUT_DIR/dev.meta.txt"

if [ "$LINES" -eq 0 ]; then
  echo "无改动：diff 为空，开发阶段没有产生任何代码变化"
  exit 3
fi

echo "diff 已生成：$TRACKED_DIFF（$LINES 行）"
if [ "$LINES" -gt "$MAX_LINES" ]; then
  echo "警告：超过 $MAX_LINES 行，审查需按 dev.files.txt 分批，不要只审开头"
fi
exit 0
