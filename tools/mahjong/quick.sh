#!/usr/bin/env bash
# 麻将消除入口：默认自动批量消除；--once 只识别标注。
# 模板用 tools/mahjong/templates/（已人工复核的正式库）。
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
source "$ROOT/tools/common/shell_runtime.sh"
tool_init_env MAHJONG_PYTHON "$0" || exit 1
tool_ensure_outputs mahjong
tool_auto_device --device "$@"; set -- "${TOOL_ARGS[@]}"
TPL="$ROOT/tools/mahjong/templates"
if [[ " $* " == *" --once "* ]]; then
  tool_strip_flag --once "$@"; set -- "${STRIPPED_ARGS[@]}"
  echo "▶ 麻将消除 · 只识别标注"
  exec "$PY" "$TOOL_DIR/mahjong_vision.py" \
    --templates "$TPL" \
    --output "$ROOT/outputs/mahjong/mahjong_annotated.png" \
    --json "$ROOT/outputs/mahjong/mahjong_board.json" "$@"
fi
# 兼容旧用法：--auto 透传前先剔除（auto.py 无此参数）
tool_strip_flag --auto "$@"; set -- "${STRIPPED_ARGS[@]}"
echo "▶ 麻将消除 · 自动批量（识别一次连续出招，遇黄底牌重识别）"
exec "$PY" "$TOOL_DIR/mahjong_auto.py" --templates "$TPL" "$@"
