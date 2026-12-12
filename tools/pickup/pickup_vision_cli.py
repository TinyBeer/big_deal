#!/usr/bin/env python3
"""接客工具视觉识别入口：--once 输出标注图 + JSON 摘要。"""
import argparse
import json
import os
import sys

import cv2

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.dirname(HERE))  # tools/
from common.screen import grab  # noqa: E402
import pickup_vision as pv  # noqa: E402
import profiles as pf  # noqa: E402
import game_detect  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--profile", choices=("auto", "ring", "parking", "dock"), default="auto",
                    help="默认 auto：工具自行判断游戏类型")
    ap.add_argument("--image")
    ap.add_argument("--device")
    ap.add_argument("--output")
    args = ap.parse_args()

    img = cv2.imread(args.image) if args.image else grab(args.device)
    if img is None:
        print("抓图失败")
        return
    detected = None
    if args.profile == "auto":
        detected, info = game_detect.detect(img)
        print("自动识别游戏: %s (%s)" % (detected, game_detect.describe(info)), flush=True)
        if detected is None:
            print("无法判断游戏类型，请用 --profile ring|parking|dock 指定", flush=True)
            return
        args.profile = detected
    cfg = pf.get(args.profile)
    res = pv.analyze(img, cfg)
    summary = {
        "profile": args.profile,
        "cars": len(res["cars"]),
        "colors": {c: sum(1 for x in res["cars"] if x["color"] == c)
                   for c in sorted(set(x["color"] for x in res["cars"]))},
        "exitable": sum(1 for c in res["cars"] if c["can_exit"]),
        "shapes": {s: sum(1 for x in res["cars"] if x.get("shape") == s)
                   for s in sorted(set(x.get("shape", "?") for x in res["cars"]))},
        "capacities": {str(k): sum(1 for x in res["cars"] if x.get("capacity") == k)
                       for k in sorted(set(x.get("capacity", 0) for x in res["cars"]))},
        "dock_colors": res["target"]["colors"],
        "empty_slots": len(res["empty_slots"]),
        "unlock_slots": len(res["unlock_slots"]),
        "obstacles": len(res["obstacles"]),
        "arrows": res["arrows"],
        "tilt": res["tilt"],
        "is_game": res["is_game"],
    }
    if args.profile == "dock":
        summary["unlock_buttons"] = len(res["unlock_slots"])
        summary["popup"] = res["popup"]
    print(json.dumps(summary, ensure_ascii=False))
    output = args.output or os.path.join(
        ROOT, "outputs", "pickup", args.profile,
        args.profile + "_annotated.png")
    os.makedirs(os.path.dirname(os.path.abspath(output)), exist_ok=True)
    cv2.imwrite(output, pv.annotate(img, res, cfg))
    print("saved", output)


if __name__ == "__main__":
    main()
