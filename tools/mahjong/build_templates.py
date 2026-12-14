#!/usr/bin/env python3
"""从一张关卡截图聚类生成「候选模板」，供人工复核后再启用。

产物全部在 outputs/mahjong/templates_candidate/：
  - t00.png ...        每类的代表裁剪图（90x90）
  - templates.json     类号 -> 牌名（人工复核后填写；未填为空串）
  - classes.json       类号、数量、成员格坐标、代表格
  - review_sheet.png   类代表拼版，供人工核对牌面与命名
  - board_labels.png   逐格类号标注，供人工核对聚类是否正确

注意：聚类阈值是启发式的，可能把同一牌拆成两类或把不同牌并成一类。
必须人工看 review_sheet / board_labels 确认后，才能把候选模板复制到
tools/mahjong/templates/ 作为正式判定依据。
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
from mahjong_vision import detect_board, crop_cell, normalize_hint  # noqa: E402

OUT = os.path.join(ROOT, "outputs", "mahjong", "templates_candidate")
THRESH = 26.0


def rms(a, b):
    return float(np.sqrt(((a - b) ** 2).mean()))


def cluster(patches, thresh):
    classes = []
    for i, p in enumerate(patches):
        best, d = -1, 1e9
        for ci, (rep, members) in enumerate(classes):
            dd = rms(p, rep)
            if dd < d:
                d, best = dd, ci
        if best >= 0 and d < thresh:
            classes[best][1].append(i)
        else:
            classes.append((p, [i]))
    return classes


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--image", default=os.path.join(ROOT, "outputs", "explore", "explore_capture.png"))
    ap.add_argument("--device")
    ap.add_argument("--threshold", type=float, default=THRESH)
    ap.add_argument("--out", default=OUT)
    args = ap.parse_args()

    img = cv2.imread(args.image)
    if img is None:
        from common.screen import grab
        img = grab(args.device, check=True)
    xs, ys, bbox = detect_board(img)
    patches, positions = [], []
    for r, cy in enumerate(ys):
        for c, cx in enumerate(xs):
            patch, _ = normalize_hint(crop_cell(img, cx, cy))
            patches.append(patch)
            positions.append((c, r))
    classes = cluster([p.astype(np.float32) for p in patches], args.threshold)

    os.makedirs(args.out, exist_ok=True)
    meta, info = {}, []
    for ci, (rep, members) in enumerate(classes):
        tid = "t%02d" % ci
        rep_idx = members[0]
        cv2.imwrite(os.path.join(args.out, tid + ".png"), patches[rep_idx])
        meta[tid] = ""
        info.append({"id": tid, "count": len(members),
                     "representative": {"c": positions[rep_idx][0], "r": positions[rep_idx][1]},
                     "cells": [{"c": positions[i][0], "r": positions[i][1]} for i in members]})
    with open(os.path.join(args.out, "templates.json"), "w", encoding="utf-8") as f:
        json.dump(meta, f, ensure_ascii=False, indent=2)
    with open(os.path.join(args.out, "classes.json"), "w", encoding="utf-8") as f:
        json.dump({"board": list(bbox), "xs": [round(x, 1) for x in xs],
                   "ys": [round(y, 1) for y in ys], "classes": info}, f, ensure_ascii=False, indent=2)

    # 类代表拼版
    cols = 8
    rows = (len(classes) + cols - 1) // cols
    sheet = np.full((rows * 96, cols * 96, 3), 225, np.uint8)
    for ci, (rep, members) in enumerate(classes):
        thumb = cv2.resize(patches[members[0]], (88, 88), interpolation=cv2.INTER_AREA)
        y, x = (ci // cols) * 96, (ci % cols) * 96
        sheet[y:y + 88, x:x + 88] = thumb
        cv2.putText(sheet, "t%02d x%d" % (ci, len(members)), (x + 2, y + 94),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.42, (0, 0, 0), 1)
    cv2.imwrite(os.path.join(args.out, "review_sheet.png"), sheet)

    # 逐格类号标注
    label = [None] * len(patches)
    for ci, (rep, members) in enumerate(classes):
        for i in members:
            label[i] = ci
    ann = img.copy()
    for i, (c, r) in enumerate(positions):
        x, y = int(xs[c]), int(ys[r])
        cv2.putText(ann, "t%02d" % label[i], (x - 18, y + 6),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.45, (255, 0, 255), 2, cv2.LINE_AA)
    cv2.imwrite(os.path.join(args.out, "board_labels.png"), ann)

    print("候选模板数:", len(classes), "阈值:", args.threshold)
    print("输出目录:", args.out)
    print("请人工复核 review_sheet.png / board_labels.png，确认无误后：")
    print("  1. 在 templates.json 填写每个 tXX 的牌名（可选，仅用于标注展示）")
    print("  2. 将确认的 tXX.png 与 templates.json 复制到 tools/mahjong/templates/")


if __name__ == "__main__":
    main()
