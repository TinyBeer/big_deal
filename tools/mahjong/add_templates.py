#!/usr/bin/env python3
"""从多张截图的未识别格中聚类出新模板，追加到候选模板库。

用法：
  python add_templates.py --images a.png b.png --templates outputs/mahjong/templates_candidate
未识别格指视觉模块判定 template=None 的格；聚类后编号接续现有 tNN。
新模板需人工复核 review_new_sheet.png 后才会用于正式判定。
"""
import argparse
import json
import os
import sys

import cv2
import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, "..", ".."))
sys.path.insert(0, os.path.dirname(HERE))
from mahjong_vision import detect_board, crop_cell, normalize_hint, classify, load_templates  # noqa: E402


def rms(a, b):
    return float(np.sqrt(((a - b) ** 2).mean()))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--images", nargs="+", required=True)
    ap.add_argument("--templates", default=os.path.join(ROOT, "outputs", "mahjong", "templates_candidate"))
    ap.add_argument("--threshold", type=float, default=26.0)
    args = ap.parse_args()

    tpls = load_templates(args.templates)
    meta_path = os.path.join(args.templates, "templates.json")
    meta = json.load(open(meta_path, encoding="utf-8")) if os.path.exists(meta_path) else {}

    patches, src = [], []
    for path in args.images:
        img = cv2.imread(path)
        if img is None:
            continue
        xs, ys, _ = detect_board(img)
        board_path = os.path.splitext(path)[0] + "_board.json"
        board = json.load(open(board_path, encoding="utf-8")) if os.path.exists(board_path) else None
        if board is None:
            print("跳过（无 board json）:", path)
            continue
        for cell in board["cells"]:
            if cell["template"] is not None:
                continue
            raw = crop_cell(img, xs[cell["c"]], ys[cell["r"]])
            gray = cv2.cvtColor(raw, cv2.COLOR_BGR2GRAY)
            if float((gray > 175).mean()) < 0.40:
                continue  # 空格，不是新牌
            p, _ = normalize_hint(raw)
            patches.append(p)
            src.append((os.path.basename(path), cell["c"], cell["r"]))

    print("未识别样本:", len(patches))
    new_classes = []
    for i, p in enumerate(patches):
        tid, score = classify(p, tpls, args.threshold)
        if tid is not None:
            continue  # 已被现有模板覆盖（可能是阈值边界）
        best, d = -1, 1e9
        for ci, (rep, members) in enumerate(new_classes):
            dd = rms(p, rep)
            if dd < d:
                d, best = dd, ci
        if best >= 0 and d < args.threshold:
            new_classes[best][1].append(i)
        else:
            new_classes.append((p, [i]))

    next_id = max([int(k[1:]) for k in meta if k.startswith("t") and k[1:].isdigit()] or [-1]) + 1
    added = []
    for ci, (rep, members) in enumerate(new_classes):
        tid = "t%02d" % (next_id + ci)
        cv2.imwrite(os.path.join(args.templates, tid + ".png"), patches[members[0]])
        meta[tid] = ""
        added.append((tid, len(members), [src[i] for i in members[:6]]))
    with open(meta_path, "w", encoding="utf-8") as f:
        json.dump(meta, f, ensure_ascii=False, indent=2)

    # 新模板拼版供复核
    if added:
        cols = 8
        rows = (len(added) + cols - 1) // cols
        sheet = np.full((rows * 96, cols * 96, 3), 225, np.uint8)
        for ci, (tid, n, _) in enumerate(added):
            img = cv2.imread(os.path.join(args.templates, tid + ".png"))
            thumb = cv2.resize(img, (88, 88), interpolation=cv2.INTER_AREA)
            y, x = (ci // cols) * 96, (ci % cols) * 96
            sheet[y:y + 88, x:x + 88] = thumb
            cv2.putText(sheet, "%s x%d" % (tid, n), (x + 2, y + 94),
                        cv2.FONT_HERSHEY_SIMPLEX, 0.42, (0, 0, 0), 1)
        cv2.imwrite(os.path.join(args.templates, "review_new_sheet.png"), sheet)

    print("新增模板:", len(added))
    for tid, n, cells in added:
        print(tid, "x%d" % n, cells)
    print("复核图:", os.path.join(args.templates, "review_new_sheet.png"))


if __name__ == "__main__":
    main()
