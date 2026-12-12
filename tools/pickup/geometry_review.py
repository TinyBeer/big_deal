#!/usr/bin/env python3
"""接客工具「几何可开出」人工复核 + 回测。

只做几何判断：车辆足迹占用图 + 分层射线（exit_scan），不套用外形 special、
颜色池、接驳区撞色等策略。

用法：
  geometry_review.py annotate --image <path> [--profile auto|ring|parking|dock]
                              [--output <path>] [--json <path>]
  geometry_review.py record --image <path> --exitable <id,id,...|none> [--note <text>]
  geometry_review.py regress [--limit <n>]

产物统一在 outputs/pickup/review/：
  <parent>_<stem>_geom.png    标注图（编号车，绿=可开出，红=被挡，连线指向阻挡车）
  <parent>_<stem>_geom.json   当次每车几何数据（复核时以它为 id 依据）
  ground_truth.json           人工复核结果，回测时按颜色+中心位置匹配当前检测
"""
import argparse
import datetime
import json
import os
import sys

import cv2
import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.dirname(HERE))

import game_detect  # noqa: E402
import pickup_vision as pv  # noqa: E402
import profiles as pf  # noqa: E402

REVIEW_DIR = os.path.join(ROOT, "outputs", "pickup", "review")
GT_PATH = os.path.join(REVIEW_DIR, "ground_truth.json")
MATCH_DIST = 45.0


def rel(path):
    return os.path.relpath(os.path.abspath(path), ROOT)


def stem_of(image):
    parent = os.path.basename(os.path.dirname(os.path.abspath(image)))
    stem = os.path.splitext(os.path.basename(image))[0]
    return "%s_%s" % (parent, stem)


def side_paths(image, output=None, json_path=None):
    base = os.path.join(REVIEW_DIR, stem_of(image))
    return (output or base + "_geom.png", json_path or base + "_geom.json")


def resolve_profile(img, profile):
    if profile != "auto":
        return profile
    detected, _ = game_detect.detect(img)
    if detected is None:
        raise RuntimeError("无法识别玩法，请用 --profile ring|parking|dock 指定")
    return detected


def geometry(img, profile):
    """返回 (cfg, records, obstacles, garages)：仅射线几何，不做外形/颜色覆盖。"""
    cfg = pf.get(profile)
    res = pv.analyze(img, cfg)
    cars = res["cars"]
    obstacles = res["obstacles"]
    garages = res.get("garages", [])
    occ = pv.build_occupancy(cars, img.shape, cfg["board"], obstacles, garages)
    records = []
    for i, c in enumerate(cars):
        if pv.hazard_overlap(c, occ, img.shape, cfg["board"]) > 150:
            ok, tier, clear, blocker = False, len(pv.EXIT_RAY_TIERS)-1, 0, 599
        else:
            ok, tier, clear, blocker = pv.exit_scan(
                c, i, occ, img.shape, cfg["board"], cars)
        # exit_scan 的 blocker 是 occupancy 值-1：0..n-1 为车辆，>=500 为灰?障碍
        blocked_by_obs = blocker is not None and blocker >= 500
        records.append({
            "id": i + 1,
            "bx": int(c["bx"]), "by": int(c["by"]),
            "bw": int(c["bw"]), "bh": int(c["bh"]),
            "x": int(c["x"]), "y": int(c["y"]),
            "color": c["color"],
            "dir": c.get("dir", "?"),
            "vec": [round(float(v), 3) for v in c.get("vec", (0.0, -1.0))],
            "geom_exit": bool(ok),
            "tier": int(tier),
            "clear": int(clear),
            "blocker": None if blocked_by_obs else (
                (blocker + 1) if blocker is not None else None),
            "blocked_by_obstacle": bool(blocked_by_obs),
            "tool_can_exit": bool(c.get("can_exit")),
            "shape": c.get("shape"),
            "from_arrow": bool(c.get("from_arrow")),
        })
    return cfg, records, obstacles, garages


def _badge(vis, x, y, text, color, radius=18):
    """编号徽章：绿=可开出，红=被挡；黄底黑字保证任意底色上可读。"""
    cv2.circle(vis, (x, y), radius + 2, (0, 0, 0), -1)
    cv2.circle(vis, (x, y), radius, color, -1)
    cv2.circle(vis, (x, y), radius, (255, 255, 255), 2)
    (tw, th), _ = cv2.getTextSize(str(text), cv2.FONT_HERSHEY_SIMPLEX, 0.7, 3)
    cv2.putText(vis, str(text), (x - tw // 2, y + th // 2),
                cv2.FONT_HERSHEY_SIMPLEX, 0.7, (255, 255, 255), 3, cv2.LINE_AA)


def draw(img, cfg, records, obstacles, garages, profile, image_path):
    vis = img.copy()
    h, w = vis.shape[:2]
    bx0, by0, bx1, by1 = pv.box_px(img.shape, cfg["board"])
    cv2.rectangle(vis, (bx0, by0), (bx1, by1), (255, 200, 0), 2)

    for g in garages:
        cv2.rectangle(vis, (g["bx"], g["by"]),
                      (g["bx"] + g["bw"], g["by"] + g["bh"]), (0, 215, 255), 3)
        cv2.putText(vis, "GARAGE", (g["bx"], max(0, g["by"] - 6)),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.5, (0, 215, 255), 2, cv2.LINE_AA)
    for o in obstacles:
        cv2.rectangle(vis, (o["bx"], o["by"]),
                      (o["bx"] + o["bw"], o["by"] + o["bh"]), (170, 170, 170), 2)
        cv2.putText(vis, "?", (o["bx"] + 4, o["by"] + 24),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.7, (170, 170, 170), 2)

    by_id = {r["id"]: r for r in records}
    for r in records:
        col = pf.DRAW.get(r["color"], (150, 150, 150))
        x1, y1 = r["bx"] + r["bw"], r["by"] + r["bh"]
        cv2.rectangle(vis, (r["bx"], r["by"]), (x1, y1), col, 2)
        ux, uy = r["vec"]
        ex, ey = int(r["x"] + ux * 34), int(r["y"] + uy * 34)
        cv2.arrowedLine(vis, (r["x"], r["y"]), (ex, ey), (255, 0, 255), 2,
                        tipLength=0.35)
        ux, uy = r["vec"]
        tx, ty = int(r["x"] - ux * 20), int(r["y"] - uy * 20)
        _badge(vis, max(18, min(w - 18, tx)), max(18, min(h - 18, ty)),
               r["id"], (40, 200, 60) if r["geom_exit"] else (50, 50, 225))

    for r in records:
        if r.get("blocked_by_obstacle"):
            cv2.putText(vis, "x?", (max(0, r["x"] - 10), min(h - 4, r["y"] + 34)),
                        cv2.FONT_HERSHEY_SIMPLEX, 0.5, (60, 60, 225), 2, cv2.LINE_AA)
            continue
        if r["blocker"] is None or r["blocker"] not in by_id:
            continue
        b = by_id[r["blocker"]]
        cv2.line(vis, (r["x"], r["y"]), (b["x"], b["y"]), (60, 60, 225), 1)
        cv2.putText(vis, "x#%d" % r["blocker"],
                    (max(0, r["x"] - 14), min(h - 4, r["y"] + 34)),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.5, (60, 60, 225), 2, cv2.LINE_AA)

    exit_n = sum(1 for r in records if r["geom_exit"])
    cv2.rectangle(vis, (0, 0), (w, 46), (30, 30, 30), -1)
    cv2.putText(vis, "%s | %s | cars=%d  GREEN=exit  RED=blocked  x#=blocker" % (
        profile, os.path.basename(image_path), len(records)),
        (12, 30), cv2.FONT_HERSHEY_SIMPLEX, 0.72, (255, 255, 255), 2, cv2.LINE_AA)
    cv2.putText(vis, "geom_exit=%d" % exit_n, (w - 210, 30),
                cv2.FONT_HERSHEY_SIMPLEX, 0.72, (120, 255, 120), 2, cv2.LINE_AA)
    return vis


def do_annotate(args):
    os.makedirs(REVIEW_DIR, exist_ok=True)
    img = cv2.imread(args.image)
    if img is None:
        raise RuntimeError("读取图片失败: %s" % args.image)
    profile = resolve_profile(img, args.profile)
    cfg, records, obstacles, garages = geometry(img, profile)
    out_png, out_json = side_paths(args.image, args.output, args.json)
    os.makedirs(os.path.dirname(os.path.abspath(out_png)), exist_ok=True)
    cv2.imwrite(out_png, draw(img, cfg, records, obstacles, garages,
                              profile, args.image))
    payload = {
        "image": rel(args.image),
        "profile": profile,
        "annotated": rel(out_png),
        "image_size": [img.shape[1], img.shape[0]],
        "cars": records,
        "obstacles": len(obstacles),
        "garages": len(garages),
        "exitable": [r["id"] for r in records if r["geom_exit"]],
        "blocked": [r["id"] for r in records if not r["geom_exit"]],
    }
    with open(out_json, "w", encoding="utf-8") as f:
        json.dump(payload, f, ensure_ascii=False, indent=2)
    print("profile=%s  cars=%d  garages=%d  geom_exit=%s" % (
        profile, len(records), len(garages), payload["exitable"]))
    print("%-4s %-9s %-10s %-11s %-7s %-7s %-6s %s" % (
        "id", "color", "dir", "pos", "geom", "tool", "补", "blocker"))
    for r in records:
        print("%-4d %-9s %-10s %-11s %-7s %-7s %-6s %s" % (
            r["id"], r["color"], r["dir"], "%d,%d" % (r["x"], r["y"]),
            "EXIT" if r["geom_exit"] else "BLOCK",
            "EXIT" if r["tool_can_exit"] else "BLOCK",
            "补" if r.get("from_arrow") else "-",
            "x?" if r.get("blocked_by_obstacle") else (
                "#%d" % r["blocker"] if r["blocker"] else "-")))
    print("annotated:", out_png)
    print("details  :", out_json)


def parse_ids(text):
    text = (text or "").strip().lower()
    if text in ("", "none", "0", "-"):
        return []
    return sorted({int(x) for x in text.replace("，", ",").split(",") if x.strip()})


def load_gt():
    if not os.path.exists(GT_PATH):
        return {"version": 1, "items": {}}
    with open(GT_PATH, encoding="utf-8") as f:
        return json.load(f)


def save_gt(gt):
    os.makedirs(REVIEW_DIR, exist_ok=True)
    with open(GT_PATH, "w", encoding="utf-8") as f:
        json.dump(gt, f, ensure_ascii=False, indent=2)
        f.write("\n")


def do_record(args):
    _, out_json = side_paths(args.image)
    if not os.path.exists(out_json):
        raise RuntimeError("请先 annotate 这张图: %s" % args.image)
    with open(out_json, encoding="utf-8") as f:
        snap = json.load(f)
    exitable = set(parse_ids(args.exitable))
    known = {r["id"] for r in snap["cars"]}
    unknown = exitable - known
    if unknown:
        raise RuntimeError("未知车编号: %s（有效 1..%d）" % (
            sorted(unknown), len(known)))
    cars = []
    for r in snap["cars"]:
        cars.append({
            "id": r["id"],
            "x": r["x"], "y": r["y"],
            "color": r["color"],
            "geom_exit_at_review": r["geom_exit"],
            "human_exit": r["id"] in exitable,
        })
    gt = load_gt()
    gt["items"][snap["image"]] = {
        "profile": snap["profile"],
        "annotated": snap["annotated"],
        "reviewed_at": datetime.datetime.now().isoformat(timespec="seconds"),
        "note": args.note or "",
        "human_exitable": sorted(exitable),
        "cars": cars,
    }
    save_gt(gt)
    tp = sum(1 for c in cars if c["human_exit"] and c["geom_exit_at_review"])
    fp = sum(1 for c in cars if c["human_exit"] and not c["geom_exit_at_review"])
    fn = sum(1 for c in cars if not c["human_exit"] and c["geom_exit_at_review"])
    print("recorded:", snap["image"])
    print("human exitable:", sorted(exitable))
    print("vs 当时工具几何: TP=%d FP=%d(工具漏) FN=%d(工具多判)" % (tp, fp, fn))
    print("ground truth:", GT_PATH)


def do_regress(args):
    gt = load_gt()
    items = list(gt["items"].items())
    if args.limit:
        items = items[:args.limit]
    if not items:
        print("还没有复核记录，请先 annotate + record")
        return
    tot = {"tp": 0, "fp": 0, "fn": 0, "tn": 0, "lost": 0}
    for key, item in items:
        image = os.path.join(ROOT, key)
        img = cv2.imread(image)
        if img is None:
            print("[MISS] %s 图片不存在" % key)
            tot["lost"] += len(item["cars"])
            continue
        _, records, _, _ = geometry(img, item["profile"])
        used = set()
        mism = []
        for gc in item["cars"]:
            cand = [(dist(gc, r), i) for i, r in enumerate(records)
                    if i not in used and r["color"] == gc["color"]
                    and dist(gc, r) <= MATCH_DIST]
            if not cand:
                mism.append("#%d %s 未匹配到车" % (gc["id"], gc["color"]))
                tot["lost"] += 1
                continue
            _, i = min(cand)
            used.add(i)
            pred = records[i]["geom_exit"]
            truth = gc["human_exit"]
            if pred and truth:
                tot["tp"] += 1
            elif pred and not truth:
                tot["fn"] += 1
                mism.append("#%d 工具判可开出，人工判被挡" % gc["id"])
            elif not pred and truth:
                tot["fp"] += 1
                mism.append("#%d 工具判被挡，人工判可开出" % gc["id"])
            else:
                tot["tn"] += 1
        print("[%s] %s  %s" % (
            "OK" if not mism else "DIFF", key,
            "; ".join(mism) if mism else "全部一致"))
    n = tot["tp"] + tot["fp"] + tot["fn"] + tot["tn"]
    acc = (tot["tp"] + tot["tn"]) / n if n else 0.0
    print("\n总计: 匹配=%d TP=%d FP(漏)=%d FN(多)=%d TN=%d 未匹配=%d 一致率=%.1f%%" % (
        n, tot["tp"], tot["fp"], tot["fn"], tot["tn"], tot["lost"], acc * 100))
    print("FP=工具判被挡但人工判可开出；FN=工具判可开出但人工判被挡")


def dist(a, b):
    return float(np.hypot(a["x"] - b["x"], a["y"] - b["y"]))


def main():
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)

    p1 = sub.add_parser("annotate", help="标注一张图（几何判断），生成编号图 + 数据 JSON")
    p1.add_argument("--image", required=True)
    p1.add_argument("--profile", default="auto",
                    choices=("auto", "ring", "parking", "dock"))
    p1.add_argument("--output")
    p1.add_argument("--json")
    p1.set_defaults(fn=do_annotate)

    p2 = sub.add_parser("record", help="记录人工复核结果")
    p2.add_argument("--image", required=True)
    p2.add_argument("--exitable", required=True,
                    help="人工判定可开出的车编号，逗号分隔；none 表示没有")
    p2.add_argument("--note", default="")
    p2.set_defaults(fn=do_record)

    p3 = sub.add_parser("regress", help="用当前代码回测全部已复核图片")
    p3.add_argument("--limit", type=int)
    p3.set_defaults(fn=do_regress)

    args = ap.parse_args()
    args.fn(args)


if __name__ == "__main__":
    main()
