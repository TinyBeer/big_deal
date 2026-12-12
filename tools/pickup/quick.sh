#!/usr/bin/env bash
# 接客工具统一入口（环形岛 / 停车场 / 螺丝接驳位共用一套视觉与流程）
#
# 用法（--profile 默认 auto，工具自行判断游戏类型）:
#   tools/pickup/quick.sh --once                                   # 自动识别 + 标注一次
#   tools/pickup/quick.sh --image a.png --dry-run                  # 离线截图 + 试运行
#   tools/pickup/quick.sh --device <serial>                        # 指定 adb 设备
#   tools/pickup/quick.sh --profile ring --batch-size 3 --no-unlock # 手动指定玩法
#   tools/pickup/quick.sh --profile dock --max-unlock 3              # 螺丝解锁关
#
# 输出: outputs/pickup/<profile>/<profile>_annotated.png / *_dryrun.png
#
# 解释器: 见 tools/common/python_env.sh（PICKUP_PYTHON > 当前环境 > PATH）
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
source "$ROOT/tools/common/shell_runtime.sh"
tool_init_env PICKUP_PYTHON "$0"

for a in "$@"; do
  case "$a" in
    -h|--help)
      HELP_END="$(awk 'NR>2 && /^set /{print NR-1; exit}' "$0")"
      tool_print_help 2 "${HELP_END:-18}" "$0"; exit 0 ;;
  esac
done

tool_ensure_outputs pickup
for p in ring parking dock; do mkdir -p "$ROOT/outputs/pickup/$p"; done
tool_auto_device --device "$@"; set -- "${TOOL_ARGS[@]}"

if [[ " $* " == *" --once "* ]]; then
  tool_strip_flag --once "$@"
  exec "$PY" "$TOOL_DIR/pickup_vision_cli.py" "${STRIPPED_ARGS[@]}"
fi

exec "$PY" "$TOOL_DIR/pickup_auto.py" "$@"
