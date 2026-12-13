#!/usr/bin/env bash
# feature-pipeline 确定性门禁
#
# 用法：scripts/gate.sh <stage> [task-dir]
#   stage: build | test | lint | verify
#   task-dir: 产物目录，默认 .workbuddy/pipeline/current
#
# 退出码：0 通过 / 1 失败 / 2 环境缺失（不能判定为通过）
# 每次执行都会在 task-dir 下留 <stage>.log 和 <stage>.status，
# agent 只应依据退出码和 .status 判断，不要自己"读日志觉得没问题"。

set -uo pipefail

STAGE="${1:-}"
TASK_DIR="${2:-.workbuddy/pipeline/current}"
PROJECT_ROOT="$(cd "$(dirname "$0")/.." && pwd)"
APP_DIR="$PROJECT_ROOT/android-app"

if [ -z "$STAGE" ]; then
  echo "usage: gate.sh <build|test|lint|verify> [task-dir]" >&2
  exit 2
fi

mkdir -p "$TASK_DIR"
LOG="$TASK_DIR/$STAGE.log"
STATUS="$TASK_DIR/$STAGE.status"

find_java() {
  if [ -n "${JAVA_HOME:-}" ] && [ -x "$JAVA_HOME/bin/java" ]; then return 0; fi
  local c
  for c in \
    "$HOME/.jdks/jbr-17.0.14" \
    "$HOME/.jdks"/* \
    "/d/software/Android Studio/jbr" \
    "/c/Program Files/Android/Android Studio/jbr" \
    "$LOCALAPPDATA/Programs/Android Studio/jbr" \
    "/c/Program Files/Eclipse Adoptium"/* \
    "/c/Program Files/Java"/* ; do
    if [ -x "$c/bin/java" ]; then export JAVA_HOME="$c"; return 0; fi
  done
  return 1
}

fail_env() {
  echo "ENV-MISSING: $1" | tee "$LOG"
  echo 2 > "$STATUS"
  exit 2
}

[ -x "$APP_DIR/gradlew" ] || fail_env "找不到 android-app/gradlew"
find_java || fail_env "找不到 JDK（JAVA_HOME 未设置且自动探测失败）"
export PATH="$JAVA_HOME/bin:$PATH"

run_gradle() {
  echo "== JAVA_HOME=$JAVA_HOME"
  echo "== gradle $*"
  ( cd "$APP_DIR" && ./gradlew "$@" --console=plain ) 2>&1
}

record() {
  local code=$1
  echo "$code" > "$STATUS"
  if [ "$code" -eq 0 ]; then
    echo "PASS: $STAGE"
    exit 0
  fi
  echo "FAIL: $STAGE (exit $code)"
  exit 1
}

case "$STAGE" in
  build)
    run_gradle assembleDebug > "$LOG" 2>&1
    code=$?
    record "$code"
    ;;
  test)
    # 没有测试用例时 Gradle 也返回 0，这里额外记录用例数
    run_gradle testDebugUnitTest > "$LOG" 2>&1
    code=$?
    if [ $code -eq 0 ]; then
      local_reports=$(find "$APP_DIR/app/build/test-results" -name '*.xml' 2>/dev/null | wc -l)
      echo "== 测试结果文件数: $local_reports" >> "$LOG"
    fi
    record $code
    ;;
  lint)
    run_gradle lintDebug > "$LOG" 2>&1
    code=$?
    record "$code"
    ;;
  verify)
    # 只校验 build 阶段的产物 + 真机安装；不重跑编译
    # 真机结果必须显式记录：skipped 不等于通过，交互效果仍需人确认
    local_apk="$APP_DIR/app/build/outputs/apk/debug/app-debug.apk"
    if [ ! -s "$local_apk" ]; then
      echo "APK 缺失或为空: $local_apk" > "$LOG"
      echo 1 > "$STATUS"
      echo "FAIL: verify（APK 缺失，请先跑 gate.sh build）"
      exit 1
    fi
    {
      echo "APK: $local_apk"
      echo "SIZE: $(wc -c < "$local_apk") bytes"
      echo "SHA1: $(sha1sum "$local_apk" | cut -d' ' -f1)"
    } > "$LOG" 2>&1

    if command -v aapt > /dev/null 2>&1; then
      aapt dump badging "$local_apk" 2>/dev/null | head -3 >> "$LOG" 2>&1
    fi

    if [ -n "${ADB_DEVICE:-}" ]; then
      echo "== LIVE-VERIFY: installDebug -> $ADB_DEVICE" >> "$LOG"
      ( cd "$APP_DIR" && ./gradlew installDebug --console=plain ) >> "$LOG" 2>&1
      rc=$?
      if [ "$rc" -ne 0 ]; then
        echo "LIVE-VERIFY: FAILED (installDebug 未成功，见上方输出)" >> "$LOG"
        echo 1 > "$STATUS"
        echo "FAIL: verify（真机安装失败，见 $LOG）"
        exit 1
      fi
      echo "LIVE-VERIFY: installed on $ADB_DEVICE（装上不等于效果对，交互仍需人确认）" >> "$LOG"
    else
      echo "LIVE-VERIFY: skipped (ADB_DEVICE 未设置，本次未做真机验证)" >> "$LOG"
    fi

    record 0
    ;;
  *)
    echo "unknown stage: $STAGE" >&2
    exit 2
    ;;
esac
