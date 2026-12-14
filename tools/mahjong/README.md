# 麻将消除 · 视觉识别与自动消除

自动检测棋盘矩形并投影定位网格，逐格裁剪后与模板库做逐像素 RMS 比对；
再在本地模拟棋盘上批量规划消除操作，连续执行直到遇到黄底牌才重新识别。
基准分辨率 1080×2400，坐标实时检测、不硬编码。

规则详见 `RULES.md`。

## 启动

统一入口（自动准备 `big_deal` 环境）：

```bash
bash tools/run.sh mahjong                           # 默认：自动批量消除
bash tools/run.sh mahjong --dry-run                 # 试运行，只打印计划不点击
bash tools/run.sh mahjong --max-moves 20            # 限制总操作数
bash tools/run.sh mahjong --batch-size 8            # 单批规划步数
bash tools/run.sh mahjong --once                    # 只识别并标注，不操作
bash tools/run.sh mahjong --once --image shot.png   # 用本地截图识别
```

- 默认走自动模式（`--auto` 是兼容旧用法的空操作）；`--once` 才进入识别标注。
- 两者模板默认都指向 `tools/mahjong/templates/`（已人工复核、随代码提交的正式库）。
  `outputs/mahjong/templates_candidate/` 只是生成候选模板的暂存区（gitignore），不参与运行。
- 复用 `common/shell_runtime.sh` 的环境/设备探测，产物统一写 `outputs/mahjong/`（已 gitignore）。

## 三模块架构（识别 / 规划 / 执行验证）

职责分离，各模块可独立运行；`mahjong_auto.py` 只做编排（不含算法）：

1. **识别建棋盘** `mahjong_vision.py` — `analyze()` 抓图识别，输出棋盘（每格 template/empty/hint）。
   CLI：`--once` 输出 `mahjong_board.json`。
2. **规划** `mahjong_planner.py` — `build_plan(board)` 读棋盘，本地模拟生成带像素坐标的执行计划。
   CLI：`python mahjong_planner.py board.json --output plan.json`。
3. **执行+验证** `mahjong_executor.py` — `run(plan)` 消费计划，逐个执行手势，
   每步后抓图识别验证目标格是否变空；失败即停并上报，由协调器重新识别。
   CLI：`python mahjong_executor.py plan.json [--dry-run]`。

协调器循环：识别 → 规划 → 执行验证 → （遇黄底/滑动/验证失败/无可消对）重新识别。
验证机制能发现「模拟棋盘与真实盘面偏差」导致的无效操作，避免盲目连续执行。

## 消除规则（已实机验证）

- **点击消除**：同行/列两张同牌，中间无其他牌（紧邻或隔若干空格）→ 点任意一个消除。
- **滑动消除**：游戏支持上下左右四方向，距离可任意格。两张同牌位于相邻两行（列不同）时横向滑到对方列、
  或位于相邻两列（行不同）时纵向滑到对方行，与目标相邻即可消除；前提是**滑动方向上有空位**（可隔牌）。
  斜对角一格是特例。
- **青底** = 提示高亮，非牌面属性，识别时忽略底色并标记 `hint=True`。
- **黄底** = 特殊牌（花/灯笼/鸟/日出，消除后随机再消一对），按独立模板类处理。
- 终局「时间不足 / 增加60秒」等弹窗：检测到即停手，避免误操作。

## 批量规划模式

`mahjong_planner.plan_batch()` 在本地模拟棋盘上连续找可消对，生成操作序列：
- 遇**黄底牌**（`YELLOW_TEMPLATES`）时停下重新识别——随机消一对无法在本地预测。
- 遇**滑动消除**也停本批重识别——滑动推动链条的结果依赖空格分布，难以精确模拟。
- 模拟无棋可走（stall）也重识别；连续两轮无棋才停止。
- `--batch-size` 限制单批步数，到点重识别校准，避免模拟误差累积。
- 黄底模板 id（底色 BGR≈(70,224,253)）：`t15/t23/t38/t40/t44`，需人工复核；模板库扩充后需重新确认。

## 模板标定（必须人工复核）

按根目录 `AGENTS.md`，模板不可仅凭自动聚类直接启用。

1. 初始生成：`tools/mahjong/build_templates.py`（产物在 `outputs/mahjong/templates_candidate/`：
   `tNN.png`、`templates.json`、`review_sheet.png`、`board_labels.png`）。
2. 新关卡出现未识别牌种时增量补充：
   `PYTHONPATH=tools/mahjong:tools python tools/mahjong/add_templates.py --images a.png b.png`
   （读取同名 `*_board.json` 的未识别格，过滤空格后聚类，编号接续；反复「识别→补充」到无新增）。
3. 人工查看 `review_sheet.png` / `review_new_sheet.png` 确认聚类正确，填写 `templates.json` 牌名，
   再决定是否把候选模板迁移到 `tools/mahjong/templates/` 作为正式库。

## 文件

- `mahjong_vision.py` — 棋盘/网格检测、模板比对、标注、弹窗检测、JSON 输出
- `mahjong_logic.py` — 可消除对判定（点击/滑动）、方向空格约束
- `mahjong_planner.py` — 本地棋盘模拟与批量规划
- `mahjong_executor.py` — 执行手势并逐步抓图验证结果
- `mahjong_auto.py` — 协调器（串联三模块，默认自动流程）
- `build_templates.py` / `add_templates.py` — 模板生成与增量补充
- `quick.sh` — 统一入口
- `RULES.md` — 规则探索记录

## 常用参数

通用：`--device`、`--templates`、`--threshold`（默认 38）。
`mahjong_vision.py --once --image`：本地截图识别标注。
`mahjong_auto.py`（协调器）：`--max-moves`（总操作数）、`--batch-size`（单批步数）、
`--after-delay`（每步后等待秒数）、`--dry-run`。
`mahjong_executor.py`：`--after-delay`、`--dry-run`。

## 规划验证

满盘规划 18 步（15 点击 + 2 同列隔空 + 1 滑动）经用户实机核对全部正确，
含模拟器推演的连锁步骤，批量规划可靠。
