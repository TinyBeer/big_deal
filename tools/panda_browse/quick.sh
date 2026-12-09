#!/usr/bin/env bash
# 熊猫乐园浏览任务统一入口
#   tools/panda_browse/quick.sh --dry-run          # 只识别，不点击
#   tools/panda_browse/quick.sh --max-wait 25      # 单任务最长等待
#   tools/panda_browse/quick.sh --device <serial>
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
source "$ROOT/tools/common/shell_runtime.sh"
tool_init_env PANDA_PYTHON "$0" || exit 1
for a in "$@"; do
  case "$a" in
    -h|--help) tool_print_help 2 6 "$0"; exit 0 ;;
  esac
done
tool_ensure_outputs panda_browse
exec "$PY" "$TOOL_DIR/panda_auto.py" "$@"
