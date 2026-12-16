#!/usr/bin/env python3
"""麻将消除 · 执行模块。

输入 mahjong_planner 生成的执行计划（含像素坐标），逐个执行手势。
为提高效率，不每步抓图识别——仅在计划携带的检查点（默认每10步）抓图，
与模拟预期盘面逐格对比；不一致即停，把实际盘面返回上层重新规划。

职责单一：只负责「执行 + 检查点校验」，不识别建棋盘、不规划。
"""
import argparse
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, "..", ".."))
sys.path.insert(0, os.path.dirname(HERE))
sys.path.insert(0, HERE)
from common.screen import grab  # noqa: E402
from common.adb import tap, swipe, swipe_duration  # noqa: E402
from mahjong_vision import (load_templates, analyze_stable,
                            detect_dialog)  # noqa: E402
from mahjong_simulator import grid_of, grid_signature, signature_diff  # noqa: E402


def exec_gesture(mv, device):
    """执行单个手势。"""
    from_xy = mv["from"]
    if mv["type"] == "click":
        tap(int(round(from_xy[0])), int(round(from_xy[1])), serial=device)
    else:
        to_xy = mv["to"]
        duration = swipe_duration(from_xy[0], from_xy[1], to_xy[0], to_xy[1])
        print("  滑动时长 %dms" % duration)
        swipe(from_xy[0], from_xy[1], to_xy[0], to_xy[1], duration, serial=device)
        follow = mv.get("follow_click")
        if follow:
            time.sleep(0.15)  # 等滑动动画稳定，再点目标牌消歧义
            tap(follow[0], follow[1], serial=device)
            print("  滑动后点击目标牌消歧义 %s" % (follow,))


def run(plan, tpls, device, after_delay=0.8, dry_run=False,
        stable_retries=4, stable_gap=0.15):
    """执行计划。仅在检查点抓图识别并对比预期，其余步骤直接执行手势。

    取消每步识别以提高效率：每步只做手势 + after_delay 等待；
    到检查点（plan['checkpoints']，默认每10步）才抓图 analyze，
    与模拟预期逐格对比——不一致返回 drift，交由上层用实际盘面重新规划。
    这样既减少 8x 的抓图/识别开销，又保留整盘一致性校验。

    返回 (执行数, 最后识别结果, 停止原因)。
    """
    executed = 0
    reason = "done"
    last_result = {}
    checkpoints = plan.get("checkpoints") or {}
    checkpoint_steps = set(int(k) for k in checkpoints)

    for mv in plan["moves"]:
        if dry_run:
            print("[dry-run]", mv)
            executed += 1
            continue
        exec_gesture(mv, device)
        time.sleep(after_delay)
        executed += 1
        print("第%d步 %s %s" % (executed, mv["type"], mv.get("from")))

        # 仅在检查点抓图识别、对比实机与模拟预期
        if executed not in checkpoint_steps:
            continue
        img = grab(device, check=True)
        if detect_dialog(img):
            reason = "dialog"
            break
        # 动画窗口可能出现短暂 unknown，等待稳定后再对比
        after, img, retried = analyze_stable(
            lambda: grab(device, check=True), tpls,
            retries=stable_retries, gap=stable_gap, first_img=img)
        if retried:
            print("  （检查点等待画面稳定后重试）")
        if detect_dialog(img):
            reason = "dialog"
            break
        still_unknown = [(c["c"], c["r"]) for c in after["cells"]
                         if c["template"] is None and not c["empty"]]
        if still_unknown:
            print("  ⚠ 第%d步检查点重试%d次后仍有无法识别的块: %s" %
                  (executed, stable_retries, still_unknown[:10]))
            reason = "unknown"
            last_result = after
            break
        last_result = after
        expected = checkpoints.get(executed, checkpoints.get(str(executed)))
        actual = grid_signature(grid_of(after))
        diff = signature_diff(expected, actual)
        if diff:
            print("  ⚠ 第%d步兜底校验：实机与预期 %d 格不符，交由上层重新规划" %
                  (executed, len(diff)))
            for idx, e, a in diff[:10]:
                print("    格(%d,%d) 预期=%s 实际=%s" %
                      (idx % 10, idx // 10, e, a))
            reason = "drift"
            break
        else:
            print("  ✓ 第%d步兜底校验：实机与模拟一致" % executed)
    return executed, last_result, reason


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("plan")
    ap.add_argument("--device")
    ap.add_argument("--templates", default=os.path.join(HERE, "templates"))
    ap.add_argument("--after-delay", type=float, default=0.8)
    ap.add_argument("--stable-retries", type=int, default=4)
    ap.add_argument("--stable-gap", type=float, default=0.15)
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()

    import json
    plan = json.load(open(args.plan, encoding="utf-8"))
    tpls = load_templates(args.templates)
    executed, last, reason = run(plan, tpls, args.device, args.after_delay,
                                 args.dry_run, args.stable_retries, args.stable_gap)
    print("完成，执行", executed, "/", plan["count"], "停止原因:", reason)


if __name__ == "__main__":
    main()
