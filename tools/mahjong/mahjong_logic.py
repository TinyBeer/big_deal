#!/usr/bin/env python3
"""麻将消除 · 可消除对判定与操作规划。

输入视觉模块的 board JSON（template / empty / hint），输出可执行操作：
  - 点击消除：相邻同牌（横/竖相邻）
  - 滑动消除：两张同牌呈斜对角相邻（行差1且列差1），滑动一张一格对齐另一张

实机验证的滑动案例：三萬 (6,4) 左滑一格到 (5,4)，与 (5,3) 的三萬对齐消除，
源、中间、目标三格一起清空。判定只依赖模板 id 相同。
"""
import json
from collections import defaultdict


def load_grid(board):
    """返回 (grid, xs, ys)：grid[r][c] = cell dict。"""
    rows = max(c["r"] for c in board["cells"]) + 1
    cols = max(c["c"] for c in board["cells"]) + 1
    grid = [[None] * cols for _ in range(rows)]
    for c in board["cells"]:
        grid[c["r"]][c["c"]] = c
    return grid, board["xs"], board["ys"]


def targets_of(grid, pos, template):
    """点击 pos 时同行/同列中间无阻挡的同牌目标坐标列表。

    游戏规则：若某牌同时有多个可消目标，点击会弹出手动确认框；
    只有唯一目标时点击才会直接消除该目标。
    """
    """点击 pos 时同行/同列中间无阻挡的同牌目标坐标列表。"""
    c, r = pos
    hits = []
    for dc in (-1, 1):
        cc = c + dc
        while 0 <= cc < len(grid[0]):
            cell = grid[r][cc]
            if not cell["empty"]:
                if cell["template"] == template:
                    hits.append((cc, r))
                break
            cc += dc
    for dr in (-1, 1):
        rr = r + dr
        while 0 <= rr < len(grid):
            cell = grid[rr][c]
            if not cell["empty"]:
                if cell["template"] == template:
                    hits.append((c, rr))
                break
            rr += dr
    return hits


def safe_click_endpoint(grid, a, b, template):
    """为点击对 (a,b) 选一个无歧义的点击端。

    安全条件：点击该端时唯一目标恰好是配对另一端——既避免手动确认框，
    也保证消除的正是规划中的这一对。
    返回可安全点击的位置 (c,r)；两端都不满足则返回 None。
    """
    for endpoint, other in ((a, b), (b, a)):
        hits = targets_of(grid, endpoint, template)
        if len(hits) == 1 and hits[0] == other:
            return endpoint
    return None


def slide_click_target(grid, mv):
    """滑动落点存在多个同牌可消目标时，返回需补点的目标牌坐标，否则 None。

    手势终点（落点）为 src + dir×steps。落点处若能同时消多张同牌，游戏会进入
    手动选择，需在滑动结束后点击目标牌消除歧义。判定按滑动后的盘面（源牌与
    经过路径已变空）统计目标；宁可多算（多补一次点落在空格无害），漏判会卡住。
    """
    dirs = {"left": (-1, 0), "right": (1, 0), "up": (0, -1), "down": (0, 1)}
    dc, dr = dirs[mv["dir"]]
    steps = max(1, int(mv.get("steps", 1)))
    sc, sr = mv["src"]
    land = (sc + dc * steps, sr + dr * steps)
    tpl = mv.get("template") or grid[sr][sc]["template"]
    # 滑动后源牌与其经过的路径都变空，按该盘面判定落点的可消目标，
    # 避免把源牌原位误算成歧义目标（否则几乎每个滑动都会被标记）。
    after = [row[:] for row in grid]
    for i in range(steps):
        c, r = sc + dc * i, sr + dr * i
        if 0 <= r < len(grid) and 0 <= c < len(grid[0]):
            after[r][c] = dict(grid[r][c], empty=True, template=None)
        else:
            break
    if len(targets_of(after, land, tpl)) > 1:
        return mv["dst"]
    return None


def adjacent_pairs(grid):
    """同行/同列两张同牌，中间无其他牌（紧邻或隔着空格），可点击消除。
    返回 [(a,b,t), ...]，a/b=(c,r)。"""
    out = []
    rows, cols = len(grid), len(grid[0])
    for r in range(rows):
        occ = [(c, grid[r][c]["template"]) for c in range(cols)
               if not grid[r][c]["empty"] and grid[r][c]["template"]]
        for i in range(len(occ)):
            for j in range(i + 1, len(occ)):
                c1, t1 = occ[i]
                c2, t2 = occ[j]
                if t1 == t2 and all(grid[r][k]["empty"] for k in range(c1 + 1, c2)):
                    out.append(((c1, r), (c2, r), t1))
    for c in range(cols):
        occ = [(r, grid[r][c]["template"]) for r in range(rows)
               if not grid[r][c]["empty"] and grid[r][c]["template"]]
        for i in range(len(occ)):
            for j in range(i + 1, len(occ)):
                r1, t1 = occ[i]
                r2, t2 = occ[j]
                if t1 == t2 and all(grid[k][c]["empty"] for k in range(r1 + 1, r2)):
                    out.append(((c, r1), (c, r2), t1))
    return out


def _solid_path(grid, sc, sr, dc, dr, steps):
    """源与落点之间（不含源、不含落点）是否全为牌、无空格。

    推动型滑动要求源前方有连续牌块可推；落点本身可以是空格
    （牌被推走后源占据该格），其可推动空间由 _space_in_dir 检查。
    若源与落点之间有空格，源只会滑入该空格、到不了落点，推动无效。
    """
    for i in range(1, steps):
        c, r = sc + dc * i, sr + dr * i
        if not (0 <= r < len(grid) and 0 <= c < len(grid[0])):
            return False
        if grid[r][c]["empty"]:
            return False
    return True


def _space_in_dir(grid, c, r, dc, dr, need=1):
    """从落点 (c,r) 沿方向的可推动容量 >= need。
    滑动 steps 格需推动落点处的连续牌块，直到遇到空格；牌块后方的连续
    空格数即为可推动格数（牌链必须连续贯通到空格，中途空格会截断链条）。
    """
    nc, nr = c, r  # 从落点自身开始（漏掉落点会把被牌隔断的远处空格误算进来）
    # 先跳过从落点开始的连续牌块（落点自身可能是牌也可能是空）
    while 0 <= nr < len(grid) and 0 <= nc < len(grid[0]):
        cell = grid[nr][nc]
        if cell and cell["empty"]:
            break
        nc += dc
        nr += dr
    # 数连续空格
    count = 0
    while 0 <= nr < len(grid) and 0 <= nc < len(grid[0]):
        cell = grid[nr][nc]
        if not (cell and cell["empty"]):
            break
        count += 1
        nc += dc
        nr += dr
        if count >= need:
            return True
    return False

def slide_moves(grid):
    """滑动消除候选（实机校准）：
    两张同牌，源牌横向或纵向滑动到与目标同一列/行，形成可点击消除
    （紧邻或中间全空）。分两种可行机制：

    A) 推动型：源与目标相邻行/列（差1），源滑到目标列/行后与目标紧邻；
       路径上是连续牌块，其后连续空位 >= steps 才能推动。
    B) 滑入空类型：源滑入连续空格（路径全空），落到目标列/行后与目标
       同列/同行且中间全空；steps <= 连续空格数。

    返回 [{'src','dst','template','dir','steps'}]。
    """
    out = []
    rows, cols = len(grid), len(grid[0])
    by = {}
    for row in grid:
        for cell in row:
            if cell and not cell["empty"] and cell["template"]:
                by.setdefault(cell["template"], []).append((cell["c"], cell["r"]))
    for t, ps in by.items():
        for i, a in enumerate(ps):
            for b in ps[i + 1:]:
                ac, ar = a
                bc, br = b
                # 同行/同列的同牌对：中间无阻挡时点击直接消除，中间有牌时
                # 滑动也无法对齐（本就同行/同列），故一律不作为滑动候选。
                # 只有不同行且不同列的同牌对才需要滑动对齐后消除。
                if ar == br or ac == bc:
                    continue
                for src, dst in ((a, b), (b, a)):
                    sc, sr = src
                    tc, tr = dst
                    # ---- 横向滑动：滑到目标列 tc ----
                    if ac != bc:
                        dc = 1 if tc > sc else -1
                        steps = abs(tc - sc)
                        lc = sc + dc * steps
                        nxt = grid[sr][sc + dc] if 0 <= sc + dc < cols else None
                        front_is_tile = nxt is not None and not nxt["empty"]
                        # A) 推动型：源正前方是牌（有牌可推，空则源只会滑入空格）。
                        #    落点 (lc,sr)=(tc,sr) 与目标 (tc,tr) 同列，中间须全空才消除。
                        #    不要求源与目标行差1——隔行也能滑到目标列后消除。
                        if front_is_tile:
                            land_is_tile = not grid[sr][lc]["empty"]
                            # 落点是牌：要求源到落点连续牌块（中间空格会截断推动）；
                            # 落点是空：前方牌块整体滑入空格，中途空格不影响，无需连续。
                            path_ok = (not land_is_tile) or \
                                _solid_path(grid, sc, sr, dc, 0, steps)
                            if path_ok and \
                                    _space_in_dir(grid, lc, sr, dc, 0, need=steps) and \
                                    all(grid[k][tc]["empty"]
                                        for k in range(min(sr, tr) + 1, max(sr, tr))):
                                out.append({"src": src, "dst": dst, "template": t,
                                            "dir": "right" if dc > 0 else "left",
                                            "steps": steps, "via": "push"})
                        # B) 滑入空类型：源到落点路径全空，落点与目标同列且中间全空
                        elif _run_empty_h(grid, sc, sr, dc, steps) and \
                             all(grid[k][tc]["empty"]
                                 for k in range(min(sr, tr) + 1, max(sr, tr))):
                            out.append({"src": src, "dst": dst, "template": t,
                                        "dir": "right" if dc > 0 else "left",
                                        "steps": steps, "via": "empty"})
                    # ---- 纵向滑动：滑到目标行 tr ----
                    if ar != br:
                        dr = 1 if tr > sr else -1
                        steps = abs(tr - sr)
                        lr = sr + dr * steps
                        nxt_v = grid[sr + dr][sc] if 0 <= sr + dr < rows else None
                        front_is_tile_v = nxt_v is not None and not nxt_v["empty"]
                        # 推动型：落点 (sc,lr)=(sc,tr) 与目标 (tc,tr) 同行，中间须全空。
                        # 不要求源与目标列差1——隔列也能滑到目标行后消除（红中案例）。
                        if front_is_tile_v:
                            land_is_tile_v = not grid[lr][sc]["empty"]
                            path_ok_v = (not land_is_tile_v) or \
                                _solid_path(grid, sc, sr, 0, dr, steps)
                            if path_ok_v and \
                                    _space_in_dir(grid, sc, lr, 0, dr, need=steps) and \
                                    all(grid[tr][k]["empty"]
                                        for k in range(min(sc, tc) + 1, max(sc, tc))):
                                out.append({"src": src, "dst": dst, "template": t,
                                            "dir": "down" if dr > 0 else "up",
                                            "steps": steps, "via": "push"})
                        elif _run_empty_v(grid, sc, sr, dr, steps) and \
                             all(grid[tr][k]["empty"]
                                 for k in range(min(sc, tc) + 1, max(sc, tc))):
                            out.append({"src": src, "dst": dst, "template": t,
                                        "dir": "down" if dr > 0 else "up",
                                        "steps": steps, "via": "empty"})
    # 落点多目标歧义：标记需在滑动后补点的目标牌，供执行器消歧义
    for mv in out:
        click_at = slide_click_target(grid, mv)
        if click_at:
            mv["click_at"] = click_at
    return out


def _run_empty_h(grid, c, r, dc, steps):
    """横向 steps 格路径是否全为空（不含源）。"""
    return all(grid[r][c + dc * i]["empty"]
               for i in range(1, steps + 1)
               if 0 <= c + dc * i < len(grid[0]))


def _run_empty_v(grid, c, r, dr, steps):
    """纵向 steps 格路径是否全为空（不含源）。"""
    return all(grid[r + dr * i][c]["empty"]
               for i in range(1, steps + 1)
               if 0 <= r + dr * i < len(grid))


def has_space(grid):
    return any(cell["empty"] for row in grid for cell in row)


def plan_moves(board):
    """生成操作计划：优先点击相邻同牌，其次斜对角滑动消除。"""
    grid, xs, ys = load_grid(board)
    clicks = adjacent_pairs(grid)
    slides = slide_moves(grid) if has_space(grid) else []
    return {
        "clicks": [{"a": a, "b": b, "template": t} for a, b, t in clicks],
        "slides": slides,
        "space": has_space(grid),
        "grid_cols": len(grid[0]),
        "grid_rows": len(grid),
    }


if __name__ == "__main__":
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("board")
    args = ap.parse_args()
    with open(args.board, encoding="utf-8") as f:
        board = json.load(f)
    print(json.dumps(plan_moves(board), ensure_ascii=False, indent=2))
