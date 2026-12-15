#!/usr/bin/env python3
"""麻将消除 · 精确盘面模拟器。

按实机确认的规则模拟一次操作后的真实盘面，供搜索规划使用：
- 点击消除：同行/列两张同牌（中间无阻挡），两牌变空。
- 滑动消除：消除的只有源牌与目标同牌**两张**（黄底除外）；
  源牌沿方向滑动 steps 格，路径上被推动的连续牌块整体移动 steps 格，
  停在滑动终点方向（推箱子式， RULES.md 南上滑案例已验证）。
- 黄底牌：消除后随机再消一对且可连锁，无法准确模拟；
  标记 yellow=True，调用方遇到后必须重新识别。

grid 结构：list[list[dict]]，cell 含 c/r/template/empty/hint 等字段。
"""
from copy import deepcopy

# 黄底特殊牌 id（底色 BGR≈(70,224,253)，消除后随机消一对）
YELLOW_TEMPLATES = {"t15", "t23", "t38", "t44"}

DIRS = {"left": (-1, 0), "right": (1, 0), "up": (0, -1), "down": (0, 1)}


def is_yellow(template):
    return template in YELLOW_TEMPLATES


def clone_grid(grid):
    return deepcopy(grid)


def _in_bounds(grid, c, r):
    return 0 <= r < len(grid) and 0 <= c < len(grid[0])


def _clear(cell):
    out = dict(cell)
    out["empty"] = True
    out["template"] = None
    out["hint"] = False
    out["score"] = 0.0
    return out


def _move(grid, fr, to):
    """把牌从 fr 移到 to（目标须为空），原地清空。越界或目标非空则不动。"""
    fc, frr = fr
    tc, trr = to
    if not (0 <= trr < len(grid) and 0 <= tc < len(grid[0])):
        return False
    if not grid[trr][tc]["empty"]:
        return False
    cell = dict(grid[frr][fc])
    cell["c"], cell["r"] = tc, trr
    grid[trr][tc] = cell
    grid[frr][fc] = _clear(grid[frr][fc])
    return True


def grid_of(board):
    """从 board json 构建 grid[r][c]。"""
    rows = max(c["r"] for c in board["cells"]) + 1
    cols = max(c["c"] for c in board["cells"]) + 1
    grid = [[None] * cols for _ in range(rows)]
    for c in board["cells"]:
        grid[c["r"]][c["c"]] = c
    return grid


def simulate_click(grid, a, b):
    """模拟点击消除：a、b=(c,r)。返回新 grid。"""
    g = clone_grid(grid)
    g[a[1]][a[0]] = _clear(g[a[1]][a[0]])
    g[b[1]][b[0]] = _clear(g[b[1]][b[0]])
    return g


def simulate_slide(grid, mv):
    """模拟滑动消除。mv 来自 logic.slide_moves()：
    {src:(c,r), dst:(c,r), dir, steps, template}。

    返回新 grid。消除源牌与目标牌两张；被推动的牌块整体移动 steps 格。
    """
    g = clone_grid(grid)
    sc, sr = mv["src"]
    tc, tr = mv["dst"]
    dc, dr = DIRS[mv["dir"]]
    steps = max(1, int(mv.get("steps", 1)))

    front = (sc + dc, sr + dr)
    push = _in_bounds(g, *front) and not g[front[1]][front[0]]["empty"]
    if push:
        # 推动型：收集从源起沿方向的连续牌块（含源），整体移动 steps 格
        chain = []
        c, r = sc, sr
        while _in_bounds(g, c, r) and not g[r][c]["empty"]:
            chain.append((c, r))
            c += dc
            r += dr
        for cc, rr in reversed(chain):
            _move(g, (cc, rr), (cc + dc * steps, rr + dr * steps))
    else:
        # 滑入空类型：路径全空，源直接滑入落点
        _move(g, (sc, sr), (sc + dc * steps, sr + dr * steps))

    # 消除源牌（现位于落点）与目标牌
    lc, lr = sc + dc * steps, sr + dr * steps
    g[lr][lc] = _clear(g[lr][lc])
    g[tr][tc] = _clear(g[tr][tc])
    return g


def apply_move(grid, mv):
    """统一入口：click 或 slide，返回 (新grid, 用到的 template, 是否黄底)。

    click 的 mv 结构：{a:(c,r), b:(c,r), template}
    """
    if mv["type"] == "click":
        tpl = mv.get("template") or grid[mv["a"][1]][mv["a"][0]]["template"]
        return simulate_click(grid, mv["a"], mv["b"]), tpl, is_yellow(tpl)
    tpl = mv.get("template") or grid[mv["src"][1]][mv["src"][0]]["template"]
    return simulate_slide(grid, mv), tpl, is_yellow(tpl)


def grid_signature(grid):
    """盘面签名：每格用 template 或 '.'（空格）表示，忽略 hint/score。

    用于对比「模拟预期盘面」与「实机识别盘面」是否一致。
    """
    return tuple(
        "." if c["empty"] or not c["template"] else c["template"]
        for row in grid for c in row
    )


def signature_diff(exp, act):
    """两个签名不同的格子列表 [(index, expected, actual)]。"""
    return [(i, e, a) for i, (e, a) in enumerate(zip(exp, act)) if e != a]


def grid_diff(g1, g2):
    """返回两盘面差异 [(c,r,before,after)]，用于标定对比。"""
    out = []
    for r in range(len(g1)):
        for c in range(len(g1[0])):
            a, b = g1[r][c], g2[r][c]
            ta = a.get("template") if not a.get("empty") else "."
            tb = b.get("template") if not b.get("empty") else "."
            if ta != tb:
                out.append((c, r, ta, tb))
    return out


def empty_count(grid):
    return sum(1 for row in grid for cell in row if cell["empty"])


if __name__ == "__main__":
    import argparse
    import json

    ap = argparse.ArgumentParser()
    ap.add_argument("board")
    ap.add_argument("--verbose", action="store_true")
    args = ap.parse_args()
    board = json.load(open(args.board, encoding="utf-8"))
    grid = grid_of(board)
    print("grid %dx%d, 空格 %d" % (len(grid), len(grid[0]), empty_count(grid)))
    if args.verbose:
        for mv_type, mv in []:
            pass
