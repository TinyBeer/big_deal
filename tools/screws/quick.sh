#!/usr/bin/env bash
# 螺丝三消 · 统一入口
#
# 用法:
#   tools/screws/quick.sh                          # 默认自动解锁箱子
#   tools/screws/quick.sh --dry-run                # 只识别并演示第一步，不点击
#   tools/screws/quick.sh --image shot.png --dry-run
#   tools/screws/quick.sh --once                   # 只识别标注（螺丝+箱子）
#   tools/screws/quick.sh --device <serial>
#   SCREWS_PYTHON=/path/to/python tools/screws/quick.sh
#
# 产物: outputs/screws/annotated.png、detection.json
set -euo pipefail

# shellcheck source=../common/shell_runtime.sh
source "$(cd "$(dirname "$0")" && pwd)/../common/shell_runtime.sh"
if [[ -z "${SCREWS_PYTHON:-}" ]]; then
  if [[ "$(basename "${CONDA_PREFIX:-}")" == "big_deal" ]]; then
    export SCREWS_PYTHON="$CONDA_PREFIX/bin/python"
  elif [[ -x "$HOME/miniconda3/envs/big_deal/bin/python" ]]; then
    export SCREWS_PYTHON="$HOME/miniconda3/envs/big_deal/bin/python"
  fi
fi
tool_init_env SCREWS_PYTHON "$0"
tool_ensure_outputs
mkdir -p "$ROOT/outputs/screws"

tool_auto_device --device "$@"; set -- "${TOOL_ARGS[@]}"

for a in "$@"; do
  if [[ "$a" == "--once" ]]; then
    tool_strip_flag --once "$@"
    exec "$PY" "$TOOL_DIR/screw_vision.py" "${STRIPPED_ARGS[@]}"
  fi
done

exec "$PY" "$TOOL_DIR/screws_auto.py" "$@"
