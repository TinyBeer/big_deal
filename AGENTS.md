# 仓库开发约定

本文件是本仓库约定的单一事实来源，适用于所有进入本仓库的 AI 编码助手（Claude Code、Cursor、Codex、Gemini CLI、CodeBuddy 等）与人类开发者。

## Python 环境

- `tools/` 下所有 Python 辅助工具（ring、parking、slots、sand、ants、dogs、spool、lines、snacks、screws、dock、panda_browse 等）统一使用 conda 环境 `big_deal`：
  - 环境名固定为 `big_deal`；解释器路径随机器而异，由 `tools/common/python_env.sh` 解析（显式覆盖变量 > 激活的 venv/conda > PATH）
  - 运行前先 `conda activate big_deal`；若无法激活，可显式设置对应覆盖变量（如 `RING_PYTHON` / `PARKING_PYTHON`）指向该环境的解释器，或用其绝对路径调用
  - 不要使用未安装项目依赖的解释器（系统 `python3` 通常缺少 cv2）；运行视觉脚本前先确认 `python -c "import cv2"` 可用
- 依赖清单为 `tools/requirements.txt`，安装一次即可（`python -m pip install -r tools/requirements.txt`）

## 运行产物与中间文件

- 所有运行产物与中间文件（原始抓图、标注图、dry-run 图、调试 JSON、实验对照图等）统一写入项目根目录 `outputs/<工具名>/` 对应子目录；该目录已在 `.gitignore` 中忽略，不提交到仓库
- 禁止把中间文件写在仓库根目录、`tools/<工具名>/` 源码目录或 `/tmp`（`/tmp` 是小容量 tmpfs，不适合放大图）
- 命名约定：
  - 原始抓图：`<工具名>_capture.png`，例如 `outputs/ring/ring_capture.png`、`outputs/parking/park_capture.png`
  - 标注结果：`<工具名>_annotated.png`；试运行图：`<工具名>_dryrun.png`；调试摘要：`<工具名>_debug.json`
  - 对照/实验产物：放对应工具目录，并在文件名中注明来源与用途，例如 `outputs/ring/ring_annotated_by_parking.png`
- 目录由 `tools/common/shell_runtime.sh` 的 `tool_ensure_outputs <工具名>` 创建；手动保存截图或调试数据时先 `mkdir -p outputs/<工具名>`
- adb 抓图的标准命令：`adb exec-out screencap -p > outputs/<工具名>/<工具名>_capture.png`

## 其他说明

- 各工具的用途、入口与参数见 `tools/README.md`，项目总览见根目录 `readme.md`
- 修改或新增约定时请更新本文件，各工具专属规则文件只做引用
