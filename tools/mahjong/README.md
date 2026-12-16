# 麻将消除 · 视觉识别与自动消除

自动检测棋盘矩形并投影定位网格，逐格裁剪后与模板库做逐像素 RMS 比对；
再在本地模拟棋盘上批量规划消除操作，连续执行直到遇到黄底牌才重新识别。
基准分辨率 1080×2400，坐标实时检测、不硬编码。

规则详见 `RULES.md`。

## 启动

统一入口（自动准备 `big_deal` 环境）：

```bash
bash tools/run.sh mahjong                              # 默认：beam search 全局最优消除
bash tools/run.sh mahjong --dry-run                    # 试运行，只打印计划不点击
bash tools/run.sh mahjong --beam-width 24              # 加大 beam（默认16，越大越优越慢）
bash tools/run.sh mahjong --strategy greedy            # 回退旧贪心策略
bash tools/run.sh mahjong --max-moves 20               # 限制总操作数（默认0=不限）
bash tools/run.sh mahjong --once                       # 只识别并标注，不操作
bash tools/run.sh mahjong --once --image shot.png      # 用本地截图识别
```

- 默认走自动模式（`--auto` 是兼容旧用法的空操作）；`--once` 才进入识别标注。
- 两者模板默认都指向 `tools/mahjong/templates/`（已人工复核、随代码提交的正式库）。
  `outputs/mahjong/templates_candidate/` 只是生成候选模板的暂存区（gitignore），不参与运行。
- 复用 `common/shell_runtime.sh` 的环境/设备探测，产物统一写 `outputs/mahjong/`（已 gitignore）。

## 全局最优消除策略（默认）

默认 `--strategy optimal` 用 Beam Search 找**全局消除牌数最多**的操作序列，不设步数上限，
探索到「无任何可消对」或「盘面全清」为止：

- 精确模拟：`mahjong_simulator.py` 按实机规则模拟盘面——点击消2张；滑动只消源牌+目标牌2张，
  被推动的牌块整体移动 steps 格（推箱子式，已实机标定：点击/steps=2推动/steps=3滑入空 均 0 差异）。
- 搜索：每步枚举所有可消对，精确模拟后按 (已消除数, 剩余潜力, 空格数) 排序，
  保留 `--beam-width` 个最优盘面；同一盘面去重。允许「先滑动后点击」的延迟收益。
- 黄底降优先级：仅当盘面无任何普通可消对时才追加一步黄底消除，随后立即停手交由上层重新识别
  （黄底随机连锁不可模拟）。
- **点击歧义处理**：若某牌同行/同列有多个同牌目标，点击会弹出手动确认框。规划时对每个点击对
  自动选「唯一目标恰好是配对另一端」的安全点击端（`click_at`），两端都不满足则跳过该对；
  执行器点击 `click_at`，避免卡在确认框。
- **点击优先**：同行/同列的同牌对只用点击（中间无阻挡即消），不作为滑动候选；
  只有不同行且不同列的同牌对才需要滑动对齐。点击端自动选无歧义的一端。
- **滑动手势终点**：所有滑动（含任意 steps 的滑入空）手势统一止于**落点**（src + dir×steps）。
  实机标定：一筒 steps=7、五筒 steps=6、以及 steps=2/3/4 用落点手势均有效；
  "落点朝目标偏移"的斜向手势反而距离不到位。
- **滑动时长随距离增加**：150px（约一格多）内维持 400ms，超出部分每像素 +1ms，上限 1200ms
  （7 格约 950ms）。长距离拖动过快成功率低，放慢后更稳定；标定工具与执行器共用同一算法。
- **滑动落点歧义补点**：落点同时存在多个可消同牌目标时，滑动后等动画稳定再点一次目标牌
  消歧义；唯一目标不补点。点击消除的歧义仍由 `safe_click_endpoint` 在规划时规避。
- `--strategy greedy` 回退旧的贪心策略（每步取首个可消对，遇滑动即停）。
- **兜底校验**（`--checkpoint-every N`，默认10，0=关闭）：规划时记录每 N 步的预期盘面签名；
  执行到对应步数时抓图识别，与预期逐格对比。若发现漂移（模拟与实际不符），立即停手并用
  实机盘面重新规划——能发现「推动牌位置模拟偏差」的整体漂移。
  黄底消除是随机连锁，遇到后不再生成检查点，交由重新识别处理。
- **执行效率**：执行器**不每步抓图识别**——非检查点步骤只做手势 + 短等待；只在检查点
  （默认每10步）抓图 `analyze` 一次。相比每步识别，抓图/模板比对开销降到约 1/10。
  代价是终局弹窗最迟延迟到下一个检查点才被发现（≤10步）。
- **动画稳定重试**（`--stable-retries N` 默认4、`--stable-gap S` 默认0.15）：
  实机观察点击/滑动后动画窗口（约0.1s）内抓图会出现 unknown 或网格投影失败。
  `analyze_stable()` 在此情况自动等待重试，避免误判为「无法识别的块」而停手；
  重试耗尽仍异常/未知才真正停手报告。

物理规则详见 `RULES.md`；`mahjong_calibrate.py` 可对任意操作做「预测 vs 实机」标定。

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
