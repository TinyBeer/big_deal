#!/usr/bin/env python3
"""麻将消除 · 本地棋盘模拟与批量规划。

识别一次后，在本地模拟连续消除，直到遇到黄底牌（消除后随机消一对，
本地无法预测）或无棋可走，才需要重新识别。

黄底牌 id 集合由模板底色分析得出（BGR≈(70,224,253)），需人工复核。
"""
import copy

from mahjong_logic import adjacent_pairs, slide_moves, has_space

# 黄底特殊牌模板 id（底色 BGR≈(70,224,253)，消除后随机消一对）
YELLOW_TEMPLATES = {"t15", "t23", "t38", "t44"}


def clone_grid(grid):
    return copy.deepcopy(grid)


def clear_cell(cell):
    cell["empty"] = True
    cell["template"] = None
    cell["hint"] = False


def apply_click(grid, a, b):
    """点击消除：同行/列两同牌（中间无牌），两牌位置变空。"""
    grid[a[1]][a[0]] and clear_cell(grid[a[1]][a[0]])
    grid[b[1]][b[0]] and clear_cell(grid[b[1]][b[0]])


def apply_slide(grid, mv):
    """保守模拟：滑动会推动链条且结果依赖空格分布，本地难以精确预测。
    这里只清空源与目标两格，批量规划会在滑动后立即重识别校准。
    """
    src = mv["src"]
    dst = mv["dst"]
    clear_cell(grid[src[1]][src[0]])
    clear_cell(grid[dst[1]][dst[0]])
    return True

def is_yellow(template):
    return template in YELLOW_TEMPLATES


def plan_batch(grid, max_steps=50):
    """本地模拟连续消除，返回操作序列与停止原因。

    - 点击消除模拟准确，可连续批量执行。
    - 滑动消除结果依赖空格推动，本地难精确预测：执行一个滑动后即停止本批
      （reason='slide'），重新识别再继续。
    - 遇黄底牌（随机消一对）也停止本批重新识别。
    返回 {'moves': [...], 'reason': 'yellow'|'slide'|'stall'|'max', 'grid': 最终棋盘}
    """
    sim = clone_grid(grid)
    moves = []
    reason = "max"
    for _ in range(max_steps):
        slides = slide_moves(sim)
        clicks = adjacent_pairs(sim)
        if clicks:
            a, b, t = clicks[0]
            moves.append({"type": "click", "a": a, "b": b, "template": t})
            apply_click(sim, a, b)
            if is_yellow(t):
                reason = "yellow"
                break
            continue
        if slides:
            mv = slides[0]
            t = sim[mv["src"][1]][mv["src"][0]]["template"]
            moves.append({"type": "slide", **mv})
            apply_slide(sim, mv)
            reason = "slide"
            if is_yellow(t):
                reason = "yellow"
            break
        reason = "stall"
        break
    return {"moves": moves, "reason": reason, "grid": sim}

def build_plan(board, max_steps=50):
    """从棋盘生成完整执行计划：每步附像素坐标与手势终点。

    返回 {'reason', 'moves': [{'type','from':(x,y),'to':(x,y), ...}], 'geometry'}。
    executor 只消费此计划，不再依赖识别结果。
    """
    from mahjong_logic import load_grid
    grid, xs, ys = load_grid(board)
    bp = plan_batch(grid, max_steps)
    step_x = abs(xs[1] - xs[0]) if len(xs) > 1 else 100.0
    step_y = abs(ys[1] - ys[0]) if len(ys) > 1 else 104.0

    def px(pos):
        return (round(float(xs[pos[0]]), 1), round(float(ys[pos[1]]), 1))

    moves = []
    for m in bp["moves"]:
        out = {"type": m["type"], "template": m.get("template")}
        if m["type"] == "click":
            out["a"] = m["a"]
            out["b"] = m["b"]
            out["from"] = px(m["a"])
        else:
            out["src"] = m["src"]
            out["dst"] = m["dst"]
            out["dir"] = m["dir"]
            steps = max(1, int(m.get("steps", 1)))
            x, y = px(m["src"])
            vec = {"left": (-step_x, 0), "right": (step_x, 0),
                   "up": (0, -step_y), "down": (0, step_y)}[m["dir"]]
            out["from"] = (round(x, 1), round(y, 1))
            out["to"] = (round(x + vec[0] * steps, 1), round(y + vec[1] * steps, 1))
            out["steps"] = steps
        moves.append(out)
    return {"reason": bp["reason"], "count": len(moves), "moves": moves,
            "geometry": {"xs": [round(float(v), 1) for v in xs],
                         "ys": [round(float(v), 1) for v in ys],
                         "step_x": round(float(step_x), 1),
                         "step_y": round(float(step_y), 1)}}


if __name__ == "__main__":
    import argparse
    import json
    ap = argparse.ArgumentParser()
    ap.add_argument("board")
    ap.add_argument("--max-steps", type=int, default=50)
    ap.add_argument("--output", help="写计划到 JSON 文件（默认打印）")
    args = ap.parse_args()
    board = json.load(open(args.board, encoding="utf-8"))
    plan = build_plan(board, args.max_steps)
    text = json.dumps(plan, ensure_ascii=False, indent=2)
    if args.output:
        with open(args.output, "w", encoding="utf-8") as f:
            f.write(text)
        print("已保存计划:", args.output, "操作数:", plan["count"])
    else:
        print(text)
