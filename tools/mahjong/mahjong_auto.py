#!/usr/bin/env python3
"""麻将消除 · 协调器。

串联三个独立模块，不实现具体算法：
  1) 识别建棋盘  mahjong_vision.analyze()
  2) 规划        mahjong_planner.build_optimal_plan()（默认，beam search 全局最优）
                 或 build_plan()（--strategy greedy 贪心回退）
  3) 执行+验证   mahjong_executor.run()

循环：识别 -> 规划 -> 执行验证 -> 根据停止原因决定是否重新识别。
规划不限步数，探索到无解或全清；黄底随机连锁后必须重新识别。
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
from common.notify import add_notify_args, send_notify  # noqa: E402
from mahjong_vision import (load_templates, analyze_stable,
                            detect_dialog)  # noqa: E402
from mahjong_planner import build_plan, build_optimal_plan  # noqa: E402
from mahjong_executor import run as execute_plan  # noqa: E402


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--device")
    ap.add_argument("--templates", default=os.path.join(HERE, "templates"))
    ap.add_argument("--max-moves", type=int, default=0,
                    help="总操作数上限，0=不限（默认）")
    ap.add_argument("--batch-size", type=int, default=8,
                    help="greedy 策略单批步数")
    ap.add_argument("--strategy", choices=("optimal", "greedy"), default="optimal",
                    help="规划策略：optimal=beam search 全局最优（默认）；greedy=贪心")
    ap.add_argument("--beam-width", type=int, default=16,
                    help="optimal 策略的 beam 宽度（默认16，越大越优越慢）")
    ap.add_argument("--after-delay", type=float, default=0.8)
    ap.add_argument("--checkpoint-every", type=int, default=10,
                    help="每N步对比实机盘面与模拟预期，不一致则重新规划（默认10，0=关闭）")
    ap.add_argument("--stable-retries", type=int, default=4,
                    help="识别到无法识别的块时等待画面稳定的重试次数（默认4）")
    ap.add_argument("--stable-gap", type=float, default=0.15,
                    help="稳定重试的间隔秒数（默认0.15）")
    ap.add_argument("--dry-run", action="store_true")
    add_notify_args(ap, "mahjong", "麻将消除")
    args = ap.parse_args()

    tpls = load_templates(args.templates)
    done = 0
    rounds = 0
    stall_rounds = 0
    fail_streak = 0
    MAX_FAIL_STREAK = 3  # 连续验证失败且盘面不变时停手，避免无限重试
    last_plan_sig = None  # 连续相同计划检测（短计划无检查点时的无效滑动保护）
    same_plan_streak = 0
    MAX_SAME_PLAN = 3
    pending_board = None  # drift 后复用的实机盘面，避免重复抓图
    while args.max_moves == 0 or done < args.max_moves:
        # --- 模块1：识别建棋盘 ---
        if pending_board is not None:
            board = pending_board
            pending_board = None
        else:
            img = grab(args.device, check=True)
            if detect_dialog(img):
                print("检测到终局弹窗，停手")
                break
            # 识别时若遇动画窗口出现 unknown，短暂等待重试
            try:
                board, img, retried = analyze_stable(
                    lambda: grab(args.device, check=True), tpls,
                    retries=args.stable_retries, gap=args.stable_gap,
                    first_img=img)
            except RuntimeError as e:
                # 无棋盘边框（非关卡界面）等：优雅停手而非崩溃
                print("画面不是可识别的关卡界面（%s），停手" % e)
                break
            if retried:
                print("  （识别时等待画面稳定后重试）")
            if detect_dialog(img):
                print("检测到终局弹窗，停手")
                break
        unknown = [(x["c"], x["r"]) for x in board["cells"]
                   if x["template"] is None and not x["empty"]]
        if unknown:
            high = [x for x in board["cells"]
                    if x["template"] is None and not x["empty"] and x["score"] > 85]
            if len(high) >= len(unknown) / 2:
                print("棋盘被引导浮层/道具气泡遮挡（高分块%s），停手。"
                      "请手动关闭浮层后重试。" %
                      [(x["c"], x["r"], round(x["score"])) for x in high[:6]])
            else:
                print("检测到无法识别的块（重试%d次仍存在），停止:" %
                      args.stable_retries, unknown)
            break

        # --- 模块2：规划 ---
        if args.strategy == "optimal":
            plan = build_optimal_plan(board, beam_width=args.beam_width,
                                      checkpoint_every=args.checkpoint_every)
        else:
            plan = build_plan(board, max_steps=args.batch_size)
        if not plan["moves"]:
            stall_rounds += 1
            print("本轮无可消除对（连续%d次）" % stall_rounds)
            if stall_rounds >= 2:
                break
            continue
        stall_rounds = 0
        # 连续相同计划检测：若规划出的动作序列与上轮完全一致，说明上轮执行
        # 未改变盘面（如无效滑动，且短计划无检查点校验），累计到阈值即停手。
        plan_sig = tuple(
            (m["type"], tuple(m.get("a", m.get("src", ()))),
             tuple(m.get("b", m.get("dst", ()))), m.get("dir"))
            for m in plan["moves"])
        if plan_sig == last_plan_sig:
            same_plan_streak += 1
            if same_plan_streak >= MAX_SAME_PLAN:
                print("连续%d轮规划出相同动作、盘面未变化，停手排查" % same_plan_streak)
                break
        else:
            same_plan_streak = 0
        last_plan_sig = plan_sig
        rounds += 1
        extra = " 预计消除%d张" % plan["eliminated"] if "eliminated" in plan else ""
        print("--- 第%d轮：识别%d格 -> 规划%d步(%s)%s ---" % (
            rounds, len(board["cells"]), plan["count"], plan["reason"], extra))

        # --- 模块3：执行+验证 ---
        if args.max_moves:
            remaining = args.max_moves - done
            if remaining <= 0:
                break
            plan = dict(plan)
            plan["moves"] = plan["moves"][:remaining]
            plan["count"] = len(plan["moves"])
        executed, last_result, reason = execute_plan(
            plan, tpls, args.device, args.after_delay, args.dry_run,
            args.stable_retries, args.stable_gap)
        done += executed
        if args.dry_run:
            break
        if reason == "dialog":
            print("终局弹窗，停手")
            break
        if reason == "drift":
            # 模拟器预测与实际盘面偏离：用刚识别到的实际盘面重新规划
            fail_streak = 0
            print("模拟漂移 -> 用实机盘面重新规划（已完成%d步）" % done)
            pending_board = last_result
            continue
        if reason == "unknown":
            print("检查点存在无法识别的块，停手排查")
            break
        if reason == "verify_failed":
            fail_streak += 1
            print("执行停止: verify_failed（连续%d次）-> 重新识别" % fail_streak)
            if fail_streak >= MAX_FAIL_STREAK:
                print("连续验证失败，盘面未变化，停手排查（避免死循环）")
                break
            continue
        fail_streak = 0
    message = "消除 %d 张，识别 %d 轮" % (done * 2, rounds)
    print("完成，操作数:", done, "识别轮数:", rounds)
    if args.notify and not args.dry_run:
        send_notify(message, args, "麻将消除", tool_slug="mahjong")


if __name__ == "__main__":
    main()
