#!/usr/bin/env bash
# 游戏辅助工具统一启动器：一条命令启动任意工具。
# 自动准备 big_deal 环境，无需记忆各 quick.sh 路径，也无需手动 conda activate。
#
# 用法:
#   bash tools/run.sh                     # 交互式菜单选择工具（默认模式）
#   bash tools/run.sh ants                # 直接启动指定工具（默认模式）
#   bash tools/run.sh snacks --rounds 3   # 工具名后的参数原样透传给对应 quick.sh
#   bash tools/run.sh list                # 列出全部工具
#   bash tools/run.sh -h|--help           # 显示帮助
#
# 说明: 不带额外参数时走各工具的默认模式；工具名之后的参数会原样转发给
#       tools/<工具名>/quick.sh（例如 snacks 的 --rounds N）。
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"

# 名称 | 说明（顺序即菜单顺序）
TOOLS=(
  "pickup|接客（自动判断环形岛/停车场）"
  "ring|环形岛接客（旧实现）"
  "parking|停车场接客（旧实现）"
  "slots|色块入槽"
  "spool|线卷三消"
  "lines|线条解放"
  "dogs|狗狗三消"
  "ants|搬砖大战"
  "sand|沙画收集"
  "screws|螺丝三消"
  "dock|螺丝接驳位解锁"
  "snacks|零食/饮料自动购买"
  "panda_browse|熊猫乐园浏览任务"
  "find-diff|找不同差异检测"
)

list_tools() {
  local entry name desc
  for entry in "${TOOLS[@]}"; do
    name="${entry%%|*}"
    desc="${entry#*|}"
    printf '  %-14s %s\n' "$name" "$desc"
  done
}

usage() {
  sed -n '2,13p' "$0"
  echo
  echo "可用工具:"
  list_tools
}

# 确保处于 big_deal 环境，便于各 quick.sh 通过 python_env.sh 解析解释器。
ensure_env() {
  case "$(basename "${CONDA_PREFIX:-${VIRTUAL_ENV:-}}")" in
    big_deal) return 0 ;;
  esac

  if command -v conda >/dev/null 2>&1; then
    local base
    base="$(conda info --base 2>/dev/null || true)"
    if [[ -n "$base" && -f "$base/etc/profile.d/conda.sh" ]]; then
      # shellcheck source=/dev/null
      source "$base/etc/profile.d/conda.sh"
      if conda activate big_deal >/dev/null 2>&1 && [[ -x "${CONDA_PREFIX:-}/bin/python" ]]; then
        return 0
      fi
    fi
  fi

  local cand
  for cand in "$HOME/miniconda3/envs/big_deal" "$HOME/anaconda3/envs/big_deal"; do
    if [[ -x "$cand/bin/python" ]]; then
      export CONDA_PREFIX="$cand"
      export PATH="$cand/bin:$PATH"
      return 0
    fi
  done

  echo "✗ 未找到 big_deal 环境。请先 conda activate big_deal，或设置对应的 XXX_PYTHON 覆盖变量。" >&2
  return 1
}

run_tool() {
  local name="$1" script extra_count=$(( $# - 1 ))
  shift
  script="$ROOT/tools/$name/quick.sh"
  if [[ ! -f "$script" ]]; then
    echo "✗ 未知工具: $name（用 'bash tools/run.sh list' 查看全部工具）" >&2
    return 2
  fi
  ensure_env || return 1
  if (( extra_count > 0 )); then
    echo "▶ 启动 $name（参数: $*）"
  else
    echo "▶ 启动 $name（默认模式）"
  fi
  exec bash "$script" "$@"
}

interactive_menu() {
  local i entry name desc choice idx
  local -a parts=() extra=()
  echo "选择要启动的工具（默认模式，也可输入 '工具名 参数'）："
  for i in "${!TOOLS[@]}"; do
    entry="${TOOLS[$i]}"
    name="${entry%%|*}"
    desc="${entry#*|}"
    printf '  %2d) %-14s %s\n' "$((i + 1))" "$name" "$desc"
  done
  echo "   0) 退出"
  printf '输入序号或工具名: '
  read -r choice || { echo; return 0; }

  case "$choice" in
    ''|0|q|Q|exit|quit) echo "已退出"; return 0 ;;
  esac

  read -r -a parts <<< "$choice"
  if [[ "${parts[0]}" =~ ^[0-9]+$ ]]; then
    idx=$((parts[0] - 1))
    if (( idx < 0 || idx >= ${#TOOLS[@]} )); then
      echo "✗ 无效序号: ${parts[0]}" >&2
      return 2
    fi
    name="${TOOLS[$idx]%%|*}"
  else
    name="${parts[0]}"
  fi
  if (( ${#parts[@]} > 1 )); then
    extra=("${parts[@]:1}")
  fi
  run_tool "$name" "${extra[@]}"
}

case "${1:-}" in
  -h|--help) usage; exit 0 ;;
  list|ls) echo "可用工具:"; list_tools; exit 0 ;;
  '') interactive_menu; exit $? ;;
  *) name="$1"; shift; run_tool "$name" "$@"; exit $? ;;
esac
