# 螺丝三消（tools/screws）

当前阶段：识别标注 + 自动解锁箱子 + 自动收集/释放挡板。产物统一放在 `outputs/screws/`：

- `annotated.png`：螺丝与箱子彩色标注图（每轮覆盖）
- `detection.json`：`--once` 时的坐标、颜色、解锁状态等结构化结果
- `regression/`：保留有代表性的实机截图用于回测（如大号棕色螺丝、灰箱等场景），不再每次清理

## 用法

```bash
tools/screws/quick.sh                              # 默认：解锁 → 收集/释放循环
tools/screws/quick.sh --dry-run --no-notify        # 只识别并演示第一步，不点击
tools/screws/quick.sh --image shot.png --dry-run   # 本地截图调试首步
tools/screws/quick.sh --skip-unlock --dry-run      # 跳过解锁，调试收集/释放
tools/screws/quick.sh --unlock-only                # 只解锁箱子，不点螺丝
tools/screws/quick.sh --unlock-only --max-unlock 1 # 只测一次解锁+广告返回
tools/screws/quick.sh --once                       # 只识别标注（螺丝+箱子）
tools/screws/quick.sh --device <serial>
SCREWS_PYTHON=/path/to/python tools/screws/quick.sh
```

默认使用 `big_deal` 环境（`$HOME/miniconda3/envs/big_deal`），可用 `SCREWS_PYTHON` 覆盖。

## 自动解锁

识别浅绿色高亮的未解锁箱 → 点箱中心 → 进广告后等 `ad_wait` 秒 → **点一次「点击立即返回」控件**，若没回到对局再按返回键（最多 `max_back` 次）→ 回到对局后确认待解锁箱数量减少。点击只尝试一次，避免反复点同一节点导致永不回退。未减少视为失败，连续 `max_fails` 次停止。遇到安全验证页会暂停并停止，不做点击。

对局中长时间无操作自动跳广告时，走快速返回分支：**不等广告倒计时**，直接找返回控件或按返回键回到游戏。该分支与解锁广告分开，避免提前返回导致解锁失败。

| 参数 | 默认 | 说明 |
| --- | --- | --- |
| `--max-unlock` | 4 | 本轮最多解锁几个箱子 |
| `--max-seconds` | 600 | 总超时 |
| `--ad-wait` | 16 | 进入广告页后先等多久 |
| `--ad-timeout` | 50 | 等广告结束总超时 |
| `--max-back` | 5 | 点击返回控件无效后，最多按几次返回键 |
| `--state-timeout` | 12 | 点击后等待状态变化 |
| `--max-fails` | 3 | 连续失败上限 |
| `--notify` / `--no-notify` | 开启 | 结束后状态栏通知 |

## 收集与释放

每轮识别后优先处理待解锁箱（可用 `--skip-unlock` 跳过）。没有待解锁箱时：

- **收集**：目标色 = 已解锁箱子的颜色（可用 `--targets` 覆盖）。从识别出的未遮挡螺丝中挑同色候选，一次识别最多点 `--batch-size` 颗，批内间隔 `--batch-gap`；**每批每种颜色最多取一颗，批次内不出现重复颜色**，每组内按从上到下、从左到右选第一颗。
- **释放**：没有目标色候选时，从其余未遮挡螺丝里选 1 颗点击，等画面稳定后重新识别；最多尝试 `--max-release` 次。
- 点击后螺丝仍在原位的会加入短期黑名单（`--recent-seconds` / 30s），避免重复点击。
- 达到 `--max-clicks`、`--max-seconds` 或没有可点击螺丝时停止。
- 弹窗检测优先级最高：每轮开头、解锁点击前检查（批量点击为保持速度不逐颗检查）。控件树查「清空孔位」/安全验证；游戏画布弹窗用 `templates/clear_slots_title.png` 匹配蓝底白字标题（该游戏 canvas 无控件文本）。命中「清空孔位」（暂存孔位已满）立即结束任务，不做任何点击。

| 参数 | 默认 | 说明 |
| --- | --- | --- |
| `--targets` | 箱色自动 | 手动指定目标颜色，空格分隔 |
| `--batch-size` | 4 | 一轮最多收集几颗（默认 4，与盒子数一致；0=不限） |
| `--batch-gap` | 0.15 | 批内点击间隔（默认 0.15s，批内不检查弹窗以保证速度） |
| `--wait` / `--max-wait` | 0.35 / 1.8 | 点击后等待画面稳定 |
| `--click-gap` | 0.2 | 每轮之间的额外间隔 |
| `--recent-seconds` | 4.0 | 多久内不重复点击同一位置 |
| `--max-clicks` | 200 | 本轮最多点击几颗螺丝 |
| `--max-release` | 20 | 最多尝试几次释放挡板 |
| `--skip-unlock` | off | 跳过解锁，直接测试收集/释放 |
| `--unlock-only` | off | 只解锁箱子，不点螺丝 |

## 识别规则

- 棋盘区域（`y ∈ 0.26H~0.78H`）内分两段 Hough 圆检测（17~32px 普通螺丝 + 33~40px 大号棕色螺丝，结果去重）；被上层板件盖住的螺丝会褪色，按圆内高饱和像素占比（≥0.55）与中位饱和度（≥130）剔除。板件白边压住圆的一部分时，圆内会出现浅色像素，占比 >0.035 也剔除。
- 螺丝颜色取圆内鲜艳像素的色相中位数；棕色用亮度单独判定。灰色螺丝（低饱和圆 + 中心暗色十字）单独识别，靠“低饱和占比 ≥0.8 且暗色十字像素 ≥0.3”与板边、UI 图标区分。
- 顶部区域（`y ∈ 0.10H~0.235H`）按连通域定位箱子：取箱身**底部色块**判色（中部白色内面板会把橙色箱带偏）。箱体棕色用更低亮度阈值（V<110）区分：橙色箱底部偏暗（V≈144）仍判 `orange`，深棕箱（V≈80）判 `brown`；浅绿高亮箱记为未解锁（`locked: true`）；低饱和的深灰箱身单独识别为 `gray`。
- 坐标基于原图分辨率，换算只依赖宽度（基准 1080）。

## JSON 结构

```json
{
  "width": 1080, "height": 2400,
  "screws": [{"id": 1, "x": 760, "y": 840, "r": 31,
              "color": "yellow", "color_zh": "黄", "hue": 27}],
  "boxes": [{"id": 1, "x": 41, "y": 276, "w": 216, "h": 245,
             "color": "blue", "color_zh": "蓝", "locked": false}],
  "counts": {"screws": 34, "boxes": 4, "locked_boxes": 2}
}
```
