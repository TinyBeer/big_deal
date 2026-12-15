#!/usr/bin/env python3
"""麻将消除 · 视觉识别（基准分辨率 1080x2400）。

流程：自动检测棋盘矩形 -> 投影定位 10x12 网格 -> 逐格裁剪 -> 与模板库
逐像素 RMS 比对分类 -> 输出类别矩阵与标注图。

模板库由 build_templates.py 从人工复核过的样本生成。牌的语义（万/条/筒/
字牌/花牌）只用于展示，消除判定一律以「模板 id 相同」为准。

坐标全部来自实时检测，不硬编码网格位置；基准分辨率缩放后仍可工作。
"""
import argparse
import json
import os
import sys
import time

import cv2
import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, "..", ".."))
sys.path.insert(0, os.path.dirname(HERE))  # tools/
from common.screen import grab  # noqa: E402

BASE_W, BASE_H = 1080, 2400
TEMPLATE_DIR = os.path.join(HERE, "templates")
HALF = 45          # 模板/裁剪半径，直径 90px
CLASS_THRESH = 38.0  # RMS 小于该值判为同牌；同牌渲染差异最大~36，异牌最小~49
FONT = cv2.FONT_HERSHEY_SIMPLEX


# ---------- 棋盘与网格检测 ----------

def detect_dialog(img):
    """检测终局弹窗：「时间不足/复活」(绿按钮+蓝紫横幅) 或「恭喜通关」(橙色横幅)。
    返回 True 表示终局弹窗，自动流程应停手。"""
    h, w = img.shape[:2]
    hsv = cv2.cvtColor(img, cv2.COLOR_BGR2HSV)
    # 复活/时间不足：中下部大绿色按钮
    roi = hsv[int(0.55 * h):int(0.72 * h), int(0.15 * w):int(0.85 * w)]
    green = cv2.inRange(roi, (35, 120, 100), (85, 255, 255))
    n, lab, stats, cen = cv2.connectedComponentsWithStats(green)
    for s in stats[1:]:
        bw, bh, area = int(s[2]), int(s[3]), int(s[4])
        if area > 0.02 * w * h and bw > 0.3 * w and 60 < bh < 0.15 * h:
            return True
    # 通关页：中上部「恭喜通关」橙红横幅（H≈18-32，高饱和高亮）。
    # 用橙色像素占比判定（横幅被文字分割，连通块不可靠）：通关页约2%，关卡页0%。
    roi2 = hsv[int(0.06 * h):int(0.16 * h), int(0.05 * w):int(0.95 * w)]
    orange = cv2.inRange(roi2, (18, 140, 140), (32, 255, 255))
    if float((orange > 0).mean()) > 0.01:
        return True
    return False


def white_mask(img):
    """牌面 + 米黄边框：低饱和、高亮区域。"""
    hsv = cv2.cvtColor(img, cv2.COLOR_BGR2HSV)
    return ((hsv[:, :, 1] < 90) & (hsv[:, :, 2] > 190)).astype(np.uint8) * 255


def segments(score, frac, minlen):
    idx = np.flatnonzero(score > frac)
    if len(idx) == 0:
        return []
    out = []
    s = p = int(idx[0])
    for v in idx[1:]:
        v = int(v)
        if v > p + 1:
            if p - s + 1 >= minlen:
                out.append((s, p))
            s = v
        p = v
    if p - s + 1 >= minlen:
        out.append((s, p))
    return out


def _fill_axis(centers, span, ref_step=None, count_hint=None):
    """按等差步长补齐缺失的行。空格整行会让投影漏检。

    检出的段中心可能跨多行（相邻差 = k×行距），因此不能只用相邻差的中位数：
    当差值超过 1.5×期望步长会被误过滤，退回列步长（列距≠行距）导致整行偏移。
    改为把每个差值除以最接近的整数倍 k，归并出真实步长。
    count_hint 给定行数（棋盘固定12行）时，优先用 (首末中心)/(跨度) 精算。
    """
    c = np.asarray(centers, float)
    expect = span / 11.0
    approx = ref_step or expect
    # 把每个跨行差值归一到「单格步长」：diff / round(diff/approx)
    steps = []
    for d in np.diff(c):
        k = max(1, int(round(d / approx)))
        if abs(d / k - approx) < 0.45 * approx:
            steps.append(d / k)
    if steps:
        step = float(np.median(steps))
    else:
        step = approx
    if count_hint:
        count = count_hint
        # 首末中心跨 (count-1) 个真实行距，用它校准起点与步长更稳
        if len(c) >= 2 and c[-1] > c[0]:
            k_span = max(1, int(round((c[-1] - c[0]) / step)))
            if k_span == count - 1:
                step = (c[-1] - c[0]) / (count - 1)
    else:
        count = min(12, max(10, int(round(span / step))))
    origin = float(c[0])
    return [origin + step * i for i in range(count)]

def board_frame_bbox(img):
    """用棋盘橙黄边框色定位整个棋盘矩形（不受内部空格/道具气泡影响）。
    边框 BGR≈(100,156,216)：R 高、G 中、B 低、R>G>B。
    """
    h, w = img.shape[:2]
    b, g, r = cv2.split(img)
    m = ((r > 170) & (g > 120) & (g < 200) & (b < 190) &
         (r > g) & (g > b)).astype(np.uint8) * 255
    band = np.zeros_like(m)
    y_lo, y_hi = int(0.18 * h), int(0.80 * h)
    band[y_lo:y_hi, :] = m[y_lo:y_hi, :]
    k = cv2.getStructuringElement(cv2.MORPH_RECT, (9, 9))
    closed = cv2.morphologyEx(band, cv2.MORPH_CLOSE, k)
    cnts, _ = cv2.findContours(closed, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    if not cnts:
        return None
    bx, by, bw, bh = max((cv2.boundingRect(c) for c in cnts),
                         key=lambda x: x[2] * x[3])
    if bw < 0.5 * w or bh < 0.3 * h:
        return None
    return bx, by, bw, bh


def detect_board(img):
    """返回 (xs, ys, bbox)。xs/ys 为每格中心的浮点坐标。"""
    h, w = img.shape[:2]
    mask = white_mask(img)
    box = board_frame_bbox(img)
    if box is None:
        raise RuntimeError("未检测到棋盘边框，请确认手机停在游戏关卡界面")
    bx, by, bw, bh = box

    roi = mask[by:by + bh, bx:bx + bw]
    # 棋盘固定 10 列 × 12 行。投影可能漏检（空格多的行/列），
    # 用 _fill_axis 按检出的段中心补到固定数量，step 跨行/列差值归并。
    col_segs = segments(roi.mean(axis=0) / 255.0, 0.01, 30)
    col_centers = [bx + (a + b) / 2.0 for a, b in col_segs]
    col_step_hint = bw / 10.0

    # 行投影：用列段区域做 edge，降低阈值以容忍稀疏盘面
    edge = np.zeros_like(roi)
    for a, b in col_segs:
        edge[:, a + 2:a + 12] = roi[:, a + 2:a + 12]
    edge_w = sum(min(12, b - a - 2) for a, b in col_segs if b - a > 12)
    row_segs = segments(edge.sum(axis=1) / float(max(1, edge_w)) / 255.0, 0.35, 25)
    row_centers = [by + (a + b) / 2.0 for a, b in row_segs]

    if len(col_centers) < 2 and len(row_centers) < 2:
        raise RuntimeError("行列投影均未检出网格")
    # 先各自补轴；行步长以列步长为兜底基准（格近似正方）
    xs = _fill_axis(col_centers, bw, col_step_hint, count_hint=10) \
        if len(col_centers) >= 1 else \
        [bx + col_step_hint * (i + 0.5) for i in range(10)]
    col_step_actual = xs[1] - xs[0]
    ys = _fill_axis(row_centers, bh, col_step_actual, count_hint=12) \
        if len(row_centers) >= 1 else []
    # 稀疏盘面时行投影只检出中下部若干段，_fill_axis 把首段当第0行外推，
    # 导致整条网格下移（如 ys首=1111 而正确=591）、裁到棋盘外的气泡/UI。
    # 校验：网格必须落在 bbox 内，且首中心应贴近 bbox 顶边（偏差<一个格距）。
    step_y_check = bh / 12.0
    if (not ys or min(ys) < by - HALF or max(ys) > by + bh + HALF or
            min(ys) - by > step_y_check * 1.5):
        # 基准分辨率(1080x2400)+此bbox的实测网格参数：首行中心 by+77.5、行距104。
        # 投影失效时用该基准网格，避免从误检的底部段外推越界或累积偏移。
        step_y = bh * 104.0 / 1303.0  # 随bbox高度等比缩放
        y0 = by + 77.5 * bh / 1303.0
        ys = [y0 + step_y * i for i in range(12)]
    # 同理校验列：网格须落在 bbox 内、首列贴近左边
    step_x_check = bw / 10.0
    if (not xs or min(xs) < bx - HALF or max(xs) > bx + bw + HALF or
            min(xs) - bx > step_x_check * 1.5):
        step_x = bw * 101.0 / 1056.0
        x0 = bx + 74.0 * bw / 1056.0
        xs = [x0 + step_x * i for i in range(10)]
    return xs, ys, (bx, by, bw, bh)


def crop_cell(img, cx, cy):
    x0, y0 = int(round(cx - HALF)), int(round(cy - HALF))
    return img[y0:y0 + 2 * HALF, x0:x0 + 2 * HALF]


def normalize_hint(patch):
    """青底是提示高亮而非牌面属性：整格青底时把底色换成普通白底再分类。
    返回 (归一化后的 patch, 是否检测到青底)。"""
    p = patch[3:6, 3:6].reshape(-1, 3).mean(axis=0)
    b, g, r = [int(v) for v in p]
    # 青底 g>r 且整体很亮；普通白底 g<r，据此区分
    if not (g > 230 and b > 210 and g - r > 8):
        return patch, False
    out = patch.copy()
    bch, gch, rch = out[:, :, 0], out[:, :, 1], out[:, :, 2]
    # 青底：浅绿背景（g 略高于 r、整体亮），墨迹是深色不会被选中
    mask = ((gch > 230) & (bch > 200) &
            (gch.astype(int) - rch.astype(int) > 15)).astype(np.uint8) * 255
    out[mask > 0] = (238, 249, 253)
    return out, True


# ---------- 模板库 ----------

def load_templates(template_dir=None):
    d = template_dir or TEMPLATE_DIR
    files = sorted(f for f in os.listdir(d) if f.startswith("t") and f.endswith(".png")
                   and f[1:-4].isdigit()) if os.path.isdir(d) else []
    names = {}
    meta_path = os.path.join(d, "templates.json")
    if os.path.exists(meta_path):
        with open(meta_path, encoding="utf-8") as f:
            names = json.load(f)
    tpls = []
    for fn in files:
        img = cv2.imread(os.path.join(d, fn), cv2.IMREAD_COLOR)
        if img is None:
            continue
        tid = os.path.splitext(fn)[0]
        tpls.append((tid, img.astype(np.float32), names.get(tid, ""), fn))
    if not tpls:
        raise RuntimeError("模板库为空：%s（先运行 build_templates.py 并人工复核）" % d)
    return tpls


def classify(patch, tpls, thresh=CLASS_THRESH):
    p = patch.astype(np.float32)
    best, score, bid = 1e9, 1e9, None
    for tid, tpl, _, _ in tpls:
        if tpl.shape != p.shape:
            continue
        d = float(np.sqrt(((p - tpl) ** 2).mean()))
        if d < best:
            best, bid = d, tid
    score = best
    if score >= thresh:
        return None, score
    return bid, score


# ---------- 主流程 ----------

def analyze(img, tpls, thresh=CLASS_THRESH):
    xs, ys, bbox = detect_board(img)
    h, w = img.shape[:2]
    if (not xs or not ys or min(xs) - HALF < 0 or max(xs) + HALF > w
            or min(ys) - HALF < 0 or max(ys) + HALF > h):
        raise RuntimeError("网格坐标越界（xs %.0f~%.0f ys %.0f~%.0f，图 %dx%d）" %
                           (min(xs), max(xs), min(ys), max(ys), w, h))
    cells = []
    matrix = []
    for r, cy in enumerate(ys):
        row = []
        for c, cx in enumerate(xs):
            raw = crop_cell(img, cx, cy)
            gray = cv2.cvtColor(raw, cv2.COLOR_BGR2GRAY)
            empty = float((gray > 175).mean()) < 0.40
            patch, hint = normalize_hint(raw)
            tid, score = (None, 0.0) if empty else classify(patch, tpls, thresh)
            row.append(tid)
            cells.append({"c": c, "r": r, "cx": round(cx, 1), "cy": round(cy, 1),
                          "template": tid, "score": round(score, 2),
                          "hint": hint, "empty": empty})
        matrix.append(row)
    return {"board": list(bbox), "xs": [round(x, 1) for x in xs],
            "ys": [round(y, 1) for y in ys], "matrix": matrix, "cells": cells}


def analyze_stable(grab_fn, tpls, retries=4, gap=0.15, threshold=CLASS_THRESH,
                   first_img=None):
    """抓图识别，若遇动画窗口（识别异常或出现 unknown）则等待后重试。

    实机观察：点击/滑动后动画进行中抓图会出现短暂 unknown 或网格投影失败
    （约 0.1s 归零）。本函数自动重试，避免因动画窗口误判为「无法识别的块」而停手。
    重试耗尽：若最后是异常则抛出；若仍 unknown 则返回该结果供上层判断。

    grab_fn(): 返回图像的可调用对象（封装设备参数）。
    first_img: 若已抓过首帧可传入，避免重复抓图。
    返回 (result, img, retried)：result 为 analyze 结果，img 为对应截图。
    """
    result = None
    last_error = None
    for i in range(retries + 1):
        img = first_img if (i == 0 and first_img is not None) else grab_fn()
        try:
            result = analyze(img, tpls, threshold)
            last_error = None
        except Exception as e:
            # 动画中网格检测可能失败，等待后重试
            last_error = e
            if i < retries:
                time.sleep(gap)
                continue
            raise
        unknown = [c for c in result["cells"]
                   if c["template"] is None and not c["empty"]]
        if not unknown:
            return result, img, i > 0
        if i < retries:
            time.sleep(gap)
    return result, img, True


def annotate(img, result, tpls):
    out = img.copy()
    label_map = {tid: name for tid, _, name, _ in tpls}
    for cell in result["cells"]:
        x, y = int(cell["cx"]), int(cell["cy"])
        tid = cell["template"]
        if cell.get("empty"):
            cv2.rectangle(out, (x - 14, y - 14), (x + 14, y + 14), (0, 255, 255), 2)
            continue
        text = (label_map.get(tid) or tid or "?")
        color = (0, 0, 255) if tid is None else (255, 0, 255)
        cv2.putText(out, str(text), (x - 26, y + 9), FONT, 0.8, color, 3, cv2.LINE_AA)
    bx, by, bw, bh = result["board"]
    cv2.rectangle(out, (bx, by), (bx + bw, by + bh), (0, 255, 255), 2)
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--image", help="用本地截图识别（不抓图）")
    ap.add_argument("--device")
    ap.add_argument("--output", default=os.path.join(ROOT, "outputs", "mahjong", "mahjong_annotated.png"))
    ap.add_argument("--json", default=os.path.join(ROOT, "outputs", "mahjong", "mahjong_board.json"))
    ap.add_argument("--templates", default=os.path.join(HERE, "templates"))
    ap.add_argument("--threshold", type=float, default=CLASS_THRESH)
    args = ap.parse_args()

    img = cv2.imread(args.image) if args.image else grab(args.device, check=True)
    if img is None:
        raise RuntimeError("无法读取截图")
    tpls = load_templates(args.templates)
    result = analyze(img, tpls, args.threshold)
    ann = annotate(img, result, tpls)
    for path in (args.output, args.json):
        os.makedirs(os.path.dirname(path), exist_ok=True)
    cv2.imwrite(args.output, ann)
    with open(args.json, "w", encoding="utf-8") as f:
        json.dump(result, f, ensure_ascii=False, indent=2)
    print("模板数:", len(tpls), "棋盘:", result["board"],
          "网格:", len(result["xs"]), "x", len(result["ys"]))
    print("已保存:", args.output, args.json)


if __name__ == "__main__":
    main()
