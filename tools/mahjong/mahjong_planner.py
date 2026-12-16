#!/usr/bin/env python3
"""麻将消除 · 本地棋盘模拟与批量规划。

提供两种策略：
- build_plan：贪心（原策略），每步取首个可消对，遇滑动即停。
- search_max_clear：Beam Search，精确模拟滑动推动，最大化全局消除牌数；
  黄底牌降优先级（无可消对时才消），不可预测的黄底连锁留给重新识别。

黄底牌 id 集合由模板底色分析得出（BGR≈(70,224,253)），需人工复核。
"""
import copy

from mahjong_logic import (adjacent_pairs, slide_moves, has_space,
                           safe_click_endpoint)
from mahjong_simulator import (apply_move, clone_grid, is_yellow, empty_count,
                               grid_signature)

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

def _moves_from(grid):
    """枚举当前盘面所有可消对，转成统一 mv 格式（click/slide）。

    点击对只保留存在「无歧义点击端」的：若两端都有多个同牌目标，点击会
    弹出手动确认框，工具无法自动处理，故跳过该对（可能仍有滑动可用）。
    click_at 记录应点击的那端，供 executor 使用。
    """
    out = []
    for a, b, t in adjacent_pairs(grid):
        endpoint = safe_click_endpoint(grid, a, b, t)
        if endpoint is None:
            continue
        out.append({"type": "click", "a": a, "b": b, "template": t,
                    "click_at": endpoint})
    for s in slide_moves(grid):
        out.append({"type": "slide", **s})
    return out


def _score(grid, eliminated):
    """beam 打分：已消除数为主，剩余可消对与空格数为辅（打破平局、保留潜力）。"""
    potential = len(adjacent_pairs(grid)) + len(slide_moves(grid))
    return (eliminated, potential, empty_count(grid))


def _is_cleared(grid):
    return all(c["empty"] for row in grid for c in row)


def search_max_clear(board, beam_width=16):
    """Beam Search：找全局消除牌数最多的操作序列。

    不设步数上限，扩展直到「无任何可消对」或「盘面全清」为止。
    Beam 中只扩展普通牌的可消对（精确模拟滑动推动）。黄底牌降优先级：
    当最优分支再无普通可消对时，才追加一步黄底消除作为收尾——黄底随机连锁
    无法模拟，追加后立即停手交由上层重新识别。

    每步按 (已消除数, 剩余潜力, 空格数) 排序保留 beam_width 个盘面。

    返回 {'moves': [...], 'eliminated': N, 'reason': ..., 'grid': 最终盘面}。
    """
    from mahjong_logic import load_grid
    grid, _, _ = load_grid(board)
    # beam 状态：(盘面, 已执行动作序列, 累计消除数[仅普通牌])
    beam = [(grid, [], 0)]
    reason = "stall"

    while beam:
        successors = []
        for g, seq, elim in beam:
            normal = [m for m in _moves_from(g)
                      if not is_yellow(m["template"])]
            for mv in normal:
                ng, _, _ = apply_move(g, mv)
                successors.append((ng, seq + [mv], elim + 2))
        if not successors:
            break
        # 同一盘面去重：保留消除数最高的路径
        dedup = {}
        for ng, nseq, nelim in successors:
            key = _grid_key(ng)
            if key not in dedup or nelim > dedup[key][2]:
                dedup[key] = (ng, nseq, nelim)
        successors = list(dedup.values())
        successors.sort(key=lambda s: _score(s[0], s[2]), reverse=True)
        beam = successors[:beam_width]
        if _is_cleared(beam[0][0]):
            reason = "cleared"
            break

    if not beam:
        return {"moves": [], "eliminated": 0, "reason": "stall", "grid": grid}

    # 取消除数最多的分支（平局时 beam 已按 _score 排序，beam[0] 潜力最高）
    best_grid, best_seq, best_elim = max(beam, key=lambda s: (s[2], _score(s[0], s[2])))

    # 收尾：若最优盘面无普通可消对、但有黄底可消对，追加一步黄底消除
    remaining = [m for m in _moves_from(best_grid)
                 if not is_yellow(m["template"])]
    if not remaining:
        yellow = [m for m in _moves_from(best_grid)
                  if is_yellow(m["template"])]
        if yellow:
            mv = yellow[0]
            best_seq = best_seq + [mv]
            best_elim += 2
            best_grid, _, _ = apply_move(best_grid, mv)
            reason = "yellow"

    return {"moves": best_seq, "eliminated": best_elim,
            "reason": reason, "grid": best_grid}


def _grid_key(grid):
    return tuple(
        "." if c["empty"] or not c["template"] else c["template"]
        for row in grid for c in row
    )


def build_optimal_plan(board, beam_width=16, checkpoint_every=10):
    """从搜索结果生成带像素坐标的执行计划（与 build_plan 同格式）。

    plan['checkpoints'] 记录每 checkpoint_every 步执行后的预期盘面签名，
    供执行器在对应步数对比实机识别结果，发现模拟漂移。
    """
    from mahjong_logic import load_grid
    grid, xs, ys = load_grid(board)
    result = search_max_clear(board, beam_width)
    step_x = abs(xs[1] - xs[0]) if len(xs) > 1 else 100.0
    step_y = abs(ys[1] - ys[0]) if len(ys) > 1 else 104.0

    def px(pos):
        return (round(float(xs[pos[0]]), 1), round(float(ys[pos[1]]), 1))

    moves = []
    for mv in result["moves"]:
        out = {"type": mv["type"], "template": mv.get("template")}
        if mv["type"] == "click":
            out["a"] = mv["a"]
            out["b"] = mv["b"]
            click_at = mv.get("click_at") or mv["a"]
            out["click_at"] = click_at
            out["from"] = px(click_at)
        else:
            out["src"] = mv["src"]
            out["dst"] = mv["dst"]
            out["dir"] = mv["dir"]
            out["via"] = mv.get("via", "push")
            steps = max(1, int(mv.get("steps", 1)))
            x, y = px(mv["src"])
            vec = {"left": (-step_x, 0), "right": (step_x, 0),
                   "up": (0, -step_y), "down": (0, step_y)}[mv["dir"]]
            # 所有滑动手势统一止于落点（src + dir×steps）——
            # 实机标定：超长 empty 滑动（一筒 steps=7）用落点手势有效；
            # 「落点朝目标偏移」的斜向手势反而距离不到位。
            out["to"] = (round(x + vec[0] * steps, 1),
                         round(y + vec[1] * steps, 1))
            out["from"] = (round(x, 1), round(y, 1))
            out["steps"] = steps
            if mv.get("click_at"):
                out["follow_click"] = px(mv["click_at"])
        moves.append(out)
    # 生成检查点：每 checkpoint_every 步执行后的预期盘面签名。
    # 黄底消除是随机连锁、无法精确模拟，遇到即停止生成后续检查点。
    checkpoints = {}
    if checkpoint_every and result["moves"]:
        sim = clone_grid(grid)
        for i, mv in enumerate(result["moves"], 1):
            sim, tpl, yellow = apply_move(sim, mv)
            if yellow:
                break
            if i % checkpoint_every == 0:
                checkpoints[i] = grid_signature(sim)

    return {"reason": result["reason"], "count": len(moves),
            "eliminated": result["eliminated"], "moves": moves,
            "checkpoints": checkpoints,
            "geometry": {"xs": [round(float(v), 1) for v in xs],
                         "ys": [round(float(v), 1) for v in ys],
                         "step_x": round(float(step_x), 1),
                         "step_y": round(float(step_y), 1)}}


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
            out["via"] = m.get("via", "push")
            steps = max(1, int(m.get("steps", 1)))
            x, y = px(m["src"])
            vec = {"left": (-step_x, 0), "right": (step_x, 0),
                   "up": (0, -step_y), "down": (0, step_y)}[m["dir"]]
            out["to"] = (round(x + vec[0] * steps, 1),
                         round(y + vec[1] * steps, 1))
            out["from"] = (round(x, 1), round(y, 1))
            out["steps"] = steps
            if m.get("click_at"):
                out["follow_click"] = px(m["click_at"])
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
    ap.add_argument("--strategy", choices=("optimal", "greedy"), default="optimal")
    ap.add_argument("--beam-width", type=int, default=16)
    ap.add_argument("--max-steps", type=int, default=50, help="greedy 策略步数上限")
    ap.add_argument("--output", help="写计划到 JSON 文件（默认打印）")
    args = ap.parse_args()
    board = json.load(open(args.board, encoding="utf-8"))
    if args.strategy == "optimal":
        plan = build_optimal_plan(board, beam_width=args.beam_width)
    else:
        plan = build_plan(board, args.max_steps)
    text = json.dumps(plan, ensure_ascii=False, indent=2)
    if args.output:
        with open(args.output, "w", encoding="utf-8") as f:
            f.write(text)
        print("已保存计划:", args.output, "操作数:", plan["count"])
    else:
        print(text)
