#!/usr/bin/env python3
"""麻将消除 · 协调器。

串联三个独立模块，不实现具体算法：
  1) 识别建棋盘  mahjong_vision.analyze()
  2) 规划        mahjong_planner.build_plan()
  3) 执行+验证   mahjong_executor.run()

循环：识别 -> 规划 -> 执行验证 -> 根据停止原因决定是否重新识别。
无法识别的块、终局弹窗立即停手。
"""
import argparse
import os
import sys

import cv2

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, "..", ".."))
sys.path.insert(0, os.path.dirname(HERE))
sys.path.insert(0, HERE)
from common.screen import grab  # noqa: E402
from mahjong_vision import load_templates, analyze, detect_dialog  # noqa: E402
from mahjong_planner import build_plan  # noqa: E402
from mahjong_executor import run as execute_plan  # noqa: E402


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--device")
    ap.add_argument("--templates", default=os.path.join(HERE, "templates"))
    ap.add_argument("--max-moves", type=int, default=40)
    ap.add_argument("--batch-size", type=int, default=8)
    ap.add_argument("--after-delay", type=float, default=0.8)
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()

    tpls = load_templates(args.templates)
    done = 0
    rounds = 0
    stall_rounds = 0
    while done < args.max_moves:
        # --- 模块1：识别建棋盘 ---
        img = grab(args.device, check=True)
        if detect_dialog(img):
            print("检测到终局弹窗，停手")
            break
        board = analyze(img, tpls)
        unknown = [(x["c"], x["r"]) for x in board["cells"]
                   if x["template"] is None and not x["empty"]]
        if unknown:
            print("检测到无法识别的块，立即停止:", unknown)
            break

        # --- 模块2：规划 ---
        plan = build_plan(board, max_steps=args.batch_size)
        if not plan["moves"]:
            stall_rounds += 1
            print("本轮无可消除对（连续%d次）" % stall_rounds)
            if stall_rounds >= 2:
                break
            continue
        stall_rounds = 0
        rounds += 1
        print("--- 第%d轮：识别%d格 -> 规划%d步(%s) ---" % (
            rounds, len(board["cells"]), plan["count"], plan["reason"]))

        # --- 模块3：执行+验证 ---
        executed, _, reason = execute_plan(plan, tpls, args.device,
                                           args.after_delay, args.dry_run)
        done += executed
        if args.dry_run:
            break
        if reason in ("dialog", "verify_failed"):
            print("执行停止:", reason, "-> 重新识别")
            continue
    print("完成，操作数:", done, "识别轮数:", rounds)


if __name__ == "__main__":
    main()
