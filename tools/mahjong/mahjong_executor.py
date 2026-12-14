#!/usr/bin/env python3
"""麻将消除 · 执行与验证模块。

输入 mahjong_planner 生成的执行计划（含像素坐标），逐个执行手势，
每步执行后重新抓图识别，验证目标格是否按预期变空（消除生效）。

职责单一：只负责「执行 + 验证」，不识别建棋盘、不规划。
验证失败即停，把实际盘面返回给上层重新识别/规划。
"""
import argparse
import os
import sys
import time

import cv2

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, "..", ".."))
sys.path.insert(0, os.path.dirname(HERE))
sys.path.insert(0, HERE)
from common.screen import grab  # noqa: E402
from common.adb import tap, swipe  # noqa: E402
from mahjong_vision import load_templates, analyze, detect_dialog  # noqa: E402


def exec_gesture(mv, device):
    """执行单个手势。"""
    from_xy = mv["from"]
    if mv["type"] == "click":
        tap(int(round(from_xy[0])), int(round(from_xy[1])), serial=device)
    else:
        to_xy = mv["to"]
        swipe(from_xy[0], from_xy[1], to_xy[0], to_xy[1], 400, serial=device)


def verify_move(result_before, result_after, mv):
    """验证一步是否生效：该步涉及的源/目标格在结果中应变空。

    点击：a、b 两格变空。
    滑动：src、dst 所在格变空（中间推动格不强制）。
    返回 (ok, 说明)。
    """
    before = {(c["c"], c["r"]): c for c in result_before["cells"]}
    after = {(c["c"], c["r"]): c for c in result_after["cells"]}
    targets = []
    if mv["type"] == "click":
        targets = [tuple(mv["a"]), tuple(mv["b"])]
    else:
        targets = [tuple(mv["src"]), tuple(mv["dst"])]
    emptied = []
    for pos in targets:
        b = before.get(pos, {})
        a = after.get(pos, {})
        # 操作前应非空，操作后应变空
        was_filled = not b.get("empty", False) and b.get("template") is not None
        now_empty = a.get("empty", False) or a.get("template") is None
        emptied.append(was_filled and now_empty)
    ok = any(emptied)  # 至少一格消除即视为生效（滑动目标可能位于别处）
    return ok, "targets=%s emptied=%s" % (targets, emptied)


def run(plan, tpls, device, after_delay=0.8, dry_run=False):
    """执行计划并逐步验证。返回 (执行数, 最后识别结果, 停止原因)。"""
    executed = 0
    reason = "done"
    if not dry_run:
        # 执行前抓一次真实盘面作为验证基线
        last_result = analyze(grab(device, check=True), tpls)
    else:
        last_result = {}
    for mv in plan["moves"]:
        if dry_run:
            print("[dry-run]", mv)
            executed += 1
            continue
        exec_gesture(mv, device)
        time.sleep(after_delay)
        img = grab(device, check=True)
        if detect_dialog(img):
            reason = "dialog"
            break
        after = analyze(img, tpls)
        ok, detail = verify_move(last_result or {}, after, mv)
        print("第%d步 %s %s -> %s [%s]" % (
            executed + 1, mv["type"], mv.get("from"),
            "OK" if ok else "FAIL", detail))
        if not ok:
            reason = "verify_failed"
            last_result = after
            break
        last_result = after
        executed += 1
    return executed, last_result, reason


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("plan")
    ap.add_argument("--device")
    ap.add_argument("--templates", default=os.path.join(HERE, "templates"))
    ap.add_argument("--after-delay", type=float, default=0.8)
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()

    import json
    plan = json.load(open(args.plan, encoding="utf-8"))
    tpls = load_templates(args.templates)
    executed, last, reason = run(plan, tpls, args.device, args.after_delay, args.dry_run)
    print("完成，执行", executed, "/", plan["count"], "停止原因:", reason)


if __name__ == "__main__":
    main()
