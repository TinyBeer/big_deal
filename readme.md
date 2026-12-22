<div align="center">

# big_deal

一套基于 **AutoJS6** 的京东系 App 自动化任务集合，附带截图类游戏辅助工具。

![Python](https://img.shields.io/badge/Python-3.9%2B-3776AB?logo=python&logoColor=white)
![Platform](https://img.shields.io/badge/platform-Android-3DDC84?logo=android&logoColor=white)
![License](https://img.shields.io/badge/license-ISC-blue)

[项目简介](#项目简介) · [目录结构](#目录结构) · [快速开始](#快速开始) · [TODO](#todo) · [免责声明](#免责声明)

</div>

---

## 项目简介

仓库包含两部分能力：

- **AutoJS6 任务助手**：以 `main.js` 为入口，提供通用浏览领豆、京东互动游戏、京东金融（含金融互动游戏）等日常任务的图形化控制台。
- **游戏辅助工具（`tools/`）**：通过 adb 截屏 + 图像识别辅助游戏操作，目前包含「找不同」「线卷三消」「狗狗三消」「搬砖大战」「接客（环形岛/停车场/接驳位解锁）」「色块入槽」「沙画收集」「线条解放」「零食/饮料识别」「螺丝收集（识别阶段）」与「麻将消除（视觉识别阶段）」。

目前控制台提供：京东商城（通用浏览领豆、启动京东互动游戏）与京东金融（省钱中心、金融互动游戏）任务。其中「通用浏览领豆」统一处理五金城、京喜自营、看病买药、国补、京东校园等面板的浏览领京豆任务：先手动打开对应任务面板，再点此按钮自动识别面板并执行。探索记录见 `outputs/EXPLORATION_SUMMARY.md`。

## 目录结构

```
big_deal/
├── main.js               # AutoJS6 任务入口（图形化控制台）
├── modules/              # AutoJS6 任务模块，按 App 分类
│   ├── jd/               # 京东：jd_browse_common.js、互动游戏等
│   ├── jdjr/             # 京东金融：省钱中心、互动游戏等
│   └── lib/              # 通用：flow / wait / ui / screen / logger / storage
├── tools/                # 游戏辅助工具
│   ├── find-diff/        # 找不同：检测并标注差异点
│   ├── lines/            # 线条解放：找出所有当前可点击线条并标注
│   ├── spool/            # 线卷三消：识别并自动点击
│   ├── dogs/             # 狗狗三消：识别并自动点击
│   ├── ants/             # 搬砖大战：像素画前沿识别与自动投放
│   ├── pickup/           # 接客工具：--profile ring/parking/dock 共用视觉与流程
│   ├── slots/            # 色块入槽：第一排选色块、看广告解锁、自动点击
│   ├── sand/             # 沙画收集：看广告解锁槽位、批量选不重复色桶打通单关
│   ├── snacks/           # 零食/饮料识别标注 + 固定顺序自动点击（支持多轮）
│   ├── screws/           # 螺丝收集：识别未遮挡螺丝与收集箱 + 自动解锁箱子
│   ├── panda_browse/     # 熊猫乐园浏览任务自动化（固定停留后返回）
│   ├── mahjong/          # 麻将消除：棋盘网格检测 + 模板比对识别与标注
│   ├── common/           # 共用模块：notify.py 统一各工具的手机状态栏通知
│   └── requirements.txt  # 各工具共用的 Python 依赖
└── outputs/              # 工具运行产物，按工具名分子目录（已 gitignore）
```

## 快速开始

### AutoJS6 任务

1. 手机安装 [AutoJS6](https://github.com/SuperMonster003/AutoJs6) 并开启无障碍服务。
2. 登录京东 / 京东金融 App。
3. 将仓库导入 AutoJS6，运行 `main.js`，在主界面点击对应任务按钮。

#### 故障排查：脚本执行到一半静默停止

**现象**：任务跑到某一步（常见于点击后的 `sleep` 等待期）突然停止；UI 日志停在「等待浏览 Ns」之类，没有 `异常:` 行，但末尾仍有 `已关闭屏幕常亮` / `通用浏览领豆任务已完成` 这类收尾提示，看起来像"崩了但没报错"。

**根因**：AutoJS6 的脚本执行界面 `ScriptExecuteActivity` 被销毁（按返回键、上划清后台、切到别的 App 太久或系统内存回收），AutoJS 随即 `interrupt()` 脚本线程，正在 `sleep()` 的线程抛出 `ScriptInterruptedException`。该异常被 AutoJS 特殊处理、绕过 JS 的 `try/catch`，因此 `runTask` 打不出异常堆栈，只执行 finally，造成"静默停止"的假象——**不是进程被杀，也不是 OOM**。

**确认方法**（adb 已连接时，只在排查时只读抓取）：

```bash
adb logcat -d | grep -iE "ScriptInterruptedException|ScriptExecuteActivity|onDestroy"
```

若看到 `ScriptExecuteActivity: onDestroy` 紧跟着 `ScriptInterruptedException`（且堆栈指向 `ScriptRuntime.sleep`），即可确认是 Activity 被回收导致线程被中断。

**处理**：
1. 在 AutoJS6 设置里开启「前台服务 / 常驻通知」，把 AutoJS 加入电池优化白名单并锁定后台，避免执行界面被回收；
2. 脚本运行期间不要按返回键、不要上划清理后台、不要长时间切到别的 App；
3. 需要根治时，改用 AutoJS 的「定时任务」或「浮动按钮」直接执行独立脚本，不依赖 UI 控制台的 Activity 生命周期；
4. 内存紧张的设备上，减少 `logger.info()` 的 toast 刷屏（`info` 会 console + toast 双输出，且 `NotificationObserver` 会全程监听 toast）。

> 附带经验：判断"代码是否真的同步到手机"——改完后 `adb push` 到 `/sdcard/脚本/big_deal/`，再用 `adb shell grep -c "<新日志标记>"` 核对；只看 UI 日志可能跑的还是旧代码。

### 游戏辅助工具

各工具统一使用 `big_deal` conda 环境与依赖清单，安装一次即可（需 Python 3.9+、adb 已连接设备）。运行前先 `conda activate big_deal`（解释器路径随机器而异，由 `tools/common/python_env.sh` 解析；避免使用未装 cv2 的系统 `python3`）：

```bash
conda activate big_deal
python -m pip install -r tools/requirements.txt
```

**接客工具**：**默认自动判断游戏类型**（左上角按钮模板：ring 白底双竖线 / dock 蓝底双竖线 / parking 绿色齿轮；底部按钮与顶部队列兜底，不依赖会随游戏进程变化的接驳位状态），无需指定 `--profile`；环形岛 / 停车场 / 螺丝接驳位共用视觉与决策流程，统一按接驳区已有颜色选车（可开出、不撞色、批内不重色）。dock 玩法额外支持开局螺丝解锁按钮（看广告解锁，福利弹窗默认点 X；复活弹窗立即停手），解锁后继续自动接客；必要时可手动 `--profile ring|parking|dock`。回测可直接用截图：

```bash
tools/pickup/quick.sh --once --image outputs/pickup/ring/shot_live.png              # 自动识别为 ring
tools/pickup/quick.sh --once --image outputs/pickup/parking/parking_current.png     # 自动识别为 parking
tools/pickup/quick.sh --once --image outputs/pickup/dock/dock_regress_01.png        # 自动识别为 dock
tools/pickup/quick.sh --profile dock --image outputs/pickup/dock/dock_regress_01.png --dry-run
```

产物与历史回测图片都在 `outputs/pickup/<profile>/`。

抓图、标注图、调试 JSON 等所有运行产物与中间文件统一放在 `outputs/<工具名>/`（已 gitignore），不要写到仓库根目录、`tools/` 源码目录或 `/tmp`。以上环境、产物目录等仓库级约定的完整说明见根目录 `AGENTS.md`，它是所有 AI 编码助手与开发者共同遵守的单一事实来源。

**找不同**（手机停在关卡界面）：

```bash
tools/find-diff/quick.sh                   # 抓图 → 检测 → outputs/find-diff/mark.png
tools/find-diff/quick.sh -f 某张图.png      # 跳过抓图，处理本地图片
```

**线条解放**（手机停在关卡界面：自动检测网格并还原每条折线箭头，找出当前可点击的线条；编号与识别出的方向标注在箭头外侧，不遮挡箭头；编号只是标识，不代表点击顺序；**默认自动点击**）。识别会等画面稳定后进行，首轮锁定网格避免漂移，误点时游戏闪红的线条也计入遮挡；每轮识别时检查复活页与爱心，减少立即停手：

```bash
tools/lines/quick.sh                       # 默认：每轮全量识别 → 批量点击 → 循环到无可点击线或命中停止条件
tools/lines/quick.sh --once                # 只识别标注，不点击 → outputs/lines/lines_annotated.png + lines_free.json
tools/lines/quick.sh --image shot.png --dry-run  # 离线试运行：只打印要点击的坐标
tools/lines/quick.sh --max-clicks 3 --no-notify  # 限制点击步数 / 关闭状态栏通知
tools/lines/quick.sh --batch-size 8 --gap 0.30   # 每批最多 8 条、批内间隔 0.30s（默认）
tools/lines/quick.sh --click-log            # 可选：每次点击写入 outputs/lines/lines_clicks.jsonl（默认关闭）
```

停止条件：已无可点击线条、复活页、爱心减少、`--max-clicks`、`--max-seconds`。调试用参数还有 `--batch-wait`、`--dry-run`、`--once`、`--steps`（额外顺序规划，仅 `--once` 下有意义）。

**线卷三消**：

```bash
tools/spool/quick.sh                # 默认自动点击，输出 outputs/spool/spool_annotated.png
tools/spool/quick.sh --once         # 只识别一次
```

**狗狗三消**：

```bash
tools/dogs/quick.sh                 # 默认自动点击（--once 只标注）
tools/dogs/quick.sh --auto --batch-size 3 --batch-gap 0.35  # 每批最多 3 只可入大狗窝的不重复候选狗，依次点击
```

**接客玩法参数**（通过 `pickup` 的 `--profile` 选择；不传则由左上角按钮自动识别）：

```bash
# ring：环形岛接客，乘客在环形岛上旋转；一次一批不重色车
tools/pickup/quick.sh --profile ring --batch-size 3 --batch-gap 0.35
# parking：停车场接客，遇倾斜/8 方向关卡只解锁不自动打；--allow-rotary 可豁免
tools/pickup/quick.sh --profile parking --allow-rotary
# dock：螺丝接驳位解锁 + 接客；福利弹窗默认点 X，复活弹窗立即停手
tools/pickup/quick.sh --profile dock --max-unlock 3 --ad-wait 18
# 通用：续跑不解锁、不通知、限步数
tools/pickup/quick.sh --no-unlock --no-notify --max-clicks N
```

**色块入槽**（点底部第一排中颜色不在槽位的色块，全占用则随机点一个；看广告解锁左右槽位）：

```bash
tools/slots/quick.sh --once                                   # 只识别一次，输出 outputs/slots/slots_annotated.png
tools/slots/quick.sh --dry-run                                # 试运行，只演示第一步决策
tools/slots/quick.sh --no-unlock --no-notify --max-clicks 5    # 续跑：不解锁、不通知、限 5 步
tools/slots/quick.sh                                          # 默认：解锁 + 自动点击 + 通知
```

**沙画收集**（开局看广告解锁槽位到加号消失；每批选第一排中**颜色不重复**的桶依次点击；复活/通关弹窗立即停手）：

```bash
tools/sand/quick.sh --once                                    # 只识别一次，输出 outputs/sand/sand_annotated.png
tools/sand/quick.sh --dry-run                                 # 试运行，演示批量选桶但不真点
tools/sand/quick.sh --no-unlock --no-notify --max-clicks 6     # 续跑：不解锁、不通知、限 6 次点击
tools/sand/quick.sh --batch-size 3 --batch-gap 0.15            # 每批最多 3 个不重复色、点击间隔 0.15s
tools/sand/quick.sh                                           # 默认：解锁 + 批量自动点击 + 通知，打通单关即停
```

**零食/饮料识别**（本关专用：在商品最小外接矩形内用模板匹配标注棋盘上所有零食/饮料，并标出右上角退出按钮；顾客气泡里的同款图不算，被手势遮挡的商品也能识别）：

```bash
tools/snacks/quick.sh --once                                  # 只标注 → outputs/snacks/snacks_annotated.png
tools/snacks/quick.sh --once --image outputs/snacks/shot.png  # 处理本地截图
tools/snacks/quick.sh --dry-run                               # 打印点击顺序与轮数，不点击
tools/snacks/quick.sh --rounds 3                              # 完整流程重复 3 轮（默认 1 轮）
tools/snacks/quick.sh                                         # 默认：开局状态处理 + 10 步固定顺序点击 + 通知
```

启动时要求当前页面有游戏入口：入口页页签或「玩游戏领京豆」任务页卡片两个模板任一命中才继续，都没匹配到直接退出。之后每轮按固定顺序处理开局状态（入口 → 积分商店红叉 → 开始游戏 → 助力礼包 No thanks → 广告页返回），进入关卡后依次点击冰红茶、矿泉水、冰红茶、啤酒、矿泉水、啤酒、瓜子、花生、八宝粥、退出按钮；每步重新抓图定位，退出按钮点固定坐标，点后等 2s 再进入下一轮。

**螺丝收集 · 自动解锁与收集**（手机停在关卡界面，先解锁顶部绿色「解锁盒子」，再按箱色自动收集螺丝、无同色时点一颗释放挡板）：

```bash
tools/screws/quick.sh                          # 默认：解锁 → 收集/释放循环
tools/screws/quick.sh --dry-run --no-notify    # 只识别并演示第一步
tools/screws/quick.sh --skip-unlock --dry-run  # 跳过解锁，调试收集/释放
tools/screws/quick.sh --unlock-only            # 只解锁箱子
tools/screws/quick.sh --once                   # 只识别标注（螺丝+箱子）
```

标注图写入 `outputs/screws/annotated.png`。点解锁箱后进广告，等完自动返回对局并确认箱子减少；之后按已解锁箱颜色收集未遮挡螺丝，无同色候选时点一颗螺丝释放挡板。遇安全验证停手。

**熊猫乐园浏览任务**（手机停在「潮玩版」首页或任务中心）：

```bash
tools/panda_browse/quick.sh --dry-run           # 只识别可点击的「去浏览」，不点击
tools/panda_browse/quick.sh --once              # 只执行一个浏览任务
tools/panda_browse/quick.sh --dwell 15          # 每个任务固定停留 15s（默认 12s）
tools/panda_browse/quick.sh                     # 默认：完成所有待办浏览任务
```

自动打开任务面板，逐个点击「去浏览」，固定停留后返回；「要离开了吗？」确认弹窗会自动关闭。浮窗方案已弃用（各场馆浮窗形态不一）。

**麻将消除**（识别标注阶段，手机停在关卡界面；正式模板需人工复核后放入 `tools/mahjong/templates/`）：

```bash
bash tools/run.sh mahjong                              # 抓图识别并标注 → outputs/mahjong/
tools/mahjong/quick.sh --image shot.png                # 用本地截图识别
tools/mahjong/build_templates.py                       # 聚类生成候选模板到 outputs/mahjong/templates_candidate/
```

`build_templates.py` 只产出候选，须人工查看拼版后把确认的模板复制到 `tools/mahjong/templates/`，识别工具才能工作。详见 `tools/mahjong/README.md`。

弹窗处理：助力礼包自动点 × 关闭；**复活/通关弹窗最高优先级立即结束、不做任何操作**；解锁确认框自动点「使用」看广告；结算弹窗（挑战失败/成功）立即停止。完整参数见 `tools/pickup/quick.sh --help` / `tools/slots/quick.sh --help` / `tools/sand/quick.sh --help`。

完整参数与算法说明见各工具目录：

- `tools/find-diff/README.md` — 找不同
- `tools/lines/quick.sh --help` — 线条解放（网格识别、箭头判定、当前可点击集合与自动点击参数）
- `tools/spool/README.md` — 线卷三消
- `tools/dogs/README.md` — 狗狗三消
- `tools/pickup/` — 接客三玩法（视觉识别、解锁、决策与停手规则）
- `tools/slots/PLAN.md` — 色块入槽（方案、实机结论与识别参数）
- `tools/sand/PLAN.md` — 沙画收集（方案、关卡差异、批量选桶规则与终止弹窗模板）
- `tools/snacks/PLAN.md` — 零食/饮料识别标注、固定顺序自动点击与多轮参数（`--rounds`）
- `tools/screws/README.md` — 螺丝收集：未遮挡螺丝与收集箱的识别规则、标注与 JSON 结构
- `tools/panda_browse/PLAN.md` — 熊猫乐园浏览任务（方案、实机结论与固定停留策略）
- `tools/mahjong/README.md` — 麻将消除（棋盘网格检测、模板比对与标注、模板人工复核流程）
- `tools/common/notify.py` — 共用的手机状态栏通知模块（各工具统一调用，支持 `--no-notify` 关闭）
- `tools/README.md` — 工具总览与共用环境

## TODO

- [x] 按 App 不同将代码拆分开，把各 App 内通用的功能封装起来复用。
  （已按 `tools/<工具名>/` 拆分，通用能力收敛到 `tools/common/`：
  adb/screen/shell_runtime/ad_flow/notify/palette_calibrate_core 等；
  mahjong 采用识别、规划、执行验证三模块分离。）

## 免责声明

本项目仅供个人学习与技术研究使用。请遵守相关平台的用户协议与规则，合理使用；因使用本项目产生的任何后果由使用者自行承担。
