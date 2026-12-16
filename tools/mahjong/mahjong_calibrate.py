#!/usr/bin/env python3
"""麻将消除 · 模拟器标定工具。

验证 mahjong_simulator 的盘面预测是否与实机一致：
  1. 从截图/实时抓图识别盘面，选一个操作（点击或滑动）
  2. 用模拟器预测操作后的盘面（保存 predicted.png 与差异）
  3. 真实执行手势并抓图识别实际盘面
  4. 对比预测 vs 实际，输出差异格，供修正模拟规则

用法：
  # 只验证模拟器自洽（不操作手机，用已有 board json）
  python mahjong_calibrate.py board.json --mv '{"type":"slide","src":[2,2],"dst":[3,1],"dir":"up","steps":1,"template":"NAN"}' --no-execute

  # 实机标定：执行手势、抓图、对比
  python mahjong_calibrate.py board.json --mv '<json>' [--device SERIAL]

产物写入 outputs/mahjong/calibrate/：predicted.png / actual.png / report.json
"""
import argparse
import json
import os
import sys
import time

import cv2

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, "..", ".."))
sys.path.insert(0, os.path.dirname(HERE))
sys.path.insert(0, HERE)
from common.screen import grab  # noqa: E402
from common.adb import tap, swipe, swipe_duration  # noqa: E402
from mahjong_vision import load_templates, analyze, annotate, detect_dialog  # noqa: E402
from mahjong_simulator import grid_of, apply_move, grid_diff  # noqa: E402
from mahjong_logic import slide_click_target  # noqa: E402

OUT = os.path.join(ROOT, "outputs", "mahjong", "calibrate")


def to_grid_positions(mv):
    """把 mv 里的坐标统一成 (c,r) 元组。"""
    out = dict(mv)
    for key in ("a", "b", "src", "dst"):
        if key in out:
            out[key] = tuple(out[key])
    return out


def execute(mv, xs, ys, device, grid=None):
    step_x = abs(xs[1] - xs[0]) if len(xs) > 1 else 100.0
    step_y = abs(ys[1] - ys[0]) if len(ys) > 1 else 104.0
    if mv["type"] == "click":
        c, r = mv["a"]
        tap(int(round(xs[c])), int(round(ys[r])), serial=device)
    else:
        c, r = mv["src"]
        x, y = xs[c], ys[r]
        dc, dr = {"left": (-1, 0), "right": (1, 0),
                  "up": (0, -1), "down": (0, 1)}[mv["dir"]]
        steps = max(1, int(mv.get("steps", 1)))
        tx = x + dc * step_x * steps
        ty = y + dr * step_y * steps
        swipe(x, y, tx, ty, swipe_duration(x, y, tx, ty), serial=device)
        click_at = mv.get("click_at")
        if click_at is None and grid is not None:
            click_at = slide_click_target(grid, mv)
        if click_at:
            time.sleep(0.15)
            tap(xs[click_at[0]], ys[click_at[1]], serial=device)
            print("滑动后点击目标牌消歧义:", click_at)


def render(grid, xs, ys, tpls, template_names, path):
    """把 grid 渲染成标注图，便于肉眼核对。"""
    import numpy as np
    w, h = 1080, 2400
    img = np.full((h, w, 3), 30, np.uint8)
    from mahjong_vision import HALF
    for r, row in enumerate(grid):
        for c, cell in enumerate(row):
            if r >= len(ys) or c >= len(xs):
                continue
            x, y = int(xs[c]), int(ys[r])
            text = "." if cell["empty"] or not cell["template"] else \
                template_names.get(cell["template"], cell["template"])
            color = (120, 120, 120) if text == "." else (0, 255, 255)
            cv2.putText(img, text, (x - 30, y + 8), cv2.FONT_HERSHEY_SIMPLEX,
                        0.6, color, 2, cv2.LINE_AA)
    cv2.imwrite(path, img)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("board")
    ap.add_argument("--mv", required=True, help="操作 JSON")
    ap.add_argument("--device")
    ap.add_argument("--templates", default=os.path.join(HERE, "templates"))
    ap.add_argument("--image", help="用本地截图识别起始盘面（替代抓图）")
    ap.add_argument("--no-execute", action="store_true", help="只验证模拟自洽")
    ap.add_argument("--delay", type=float, default=1.0)
    args = ap.parse_args()

    os.makedirs(OUT, exist_ok=True)
    mv = to_grid_positions(json.loads(args.mv))
    tpls = load_templates(args.templates)
    template_names = {tid: name for tid, _, name, _ in tpls}

    board = json.load(open(args.board, encoding="utf-8"))
    grid = grid_of(board)
    xs, ys = board["xs"], board["ys"]

    predicted, tpl, yellow = apply_move(grid, mv)
    diff = grid_diff(grid, predicted)
    print("操作:", mv)
    print("黄底:", yellow, " 预测变化格数:", len(diff))
    for c, r, a, b in diff[:30]:
        print("  (%d,%d) %s -> %s" % (c, r, a, b))
    render(predicted, xs, ys, tpls, template_names, os.path.join(OUT, "predicted.png"))

    report = {"mv": mv, "yellow": yellow, "predicted_diff": diff}
    if args.no_execute:
        json.dump(report, open(os.path.join(OUT, "report.json"), "w"),
                  ensure_ascii=False, indent=2)
        print("已保存 predicted.png / report.json（未操作手机）")
        return

    img = cv2.imread(args.image) if args.image else grab(args.device, check=True)
    if detect_dialog(img):
        print("起始画面是终局弹窗，无法标定")
        return
    before = analyze(img, tpls)
    # 用实机识别的 before 覆盖（board json 可能来自旧图）
    grid = grid_of(before)
    predicted, tpl, yellow = apply_move(grid, mv)
    xs, ys = before["xs"], before["ys"]

    execute(mv, xs, ys, args.device, grid)
    time.sleep(args.delay)
    after_img = grab(args.device, check=True)
    cv2.imwrite(os.path.join(OUT, "actual.png"), after_img)
    after = analyze(after_img, tpls)
    actual_grid = grid_of(after)

    pred_diff = grid_diff(grid, predicted)
    actual_diff = grid_diff(grid, actual_grid)
    mismatch = []
    for c, r, _, pb in pred_diff:
        ab = actual_grid[r][c]["template"] if not actual_grid[r][c]["empty"] else "."
        if ab != pb:
            mismatch.append((c, r, pb, ab))
    print("实机变化格数:", len(actual_diff), " 预测与实际不符格数:", len(mismatch))
    for c, r, pb, ab in mismatch[:30]:
        print("  MISMATCH (%d,%d) 预测=%s 实际=%s" % (c, r, pb, ab))
    report.update({
        "actual_diff": actual_diff,
        "mismatch": mismatch,
        "before_board": before,
        "after_board": after,
    })
    json.dump(report, open(os.path.join(OUT, "report.json"), "w"),
              ensure_ascii=False, indent=2)
    render(predicted, xs, ys, tpls, template_names, os.path.join(OUT, "predicted.png"))
    print("已保存 predicted.png / actual.png / report.json")


if __name__ == "__main__":
    main()
