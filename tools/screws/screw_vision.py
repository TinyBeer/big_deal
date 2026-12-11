#!/usr/bin/env python3
"""螺丝三消识别：标注未被遮挡的彩色螺丝与顶部收集箱。

识别规则（基准分辨率 1080x2400，其他分辨率按比例换算）：
  1. 螺丝：棋盘区域内 Hough 圆检测；被上层板件盖住的螺丝会整体褪色，
     用圆内高饱和像素的占比筛掉，只保留颜色鲜艳的螺丝。
  2. 颜色：取圆内鲜艳像素的色相中位数分类；棕色亮度明显低于其他颜色，
     单独判定。
  3. 箱子：顶部区域内按高饱和连通域定位；箱身色相给出颜色，
     浅绿且高亮者标记为未解锁。
"""
import argparse
import json
import os
import sys

import cv2
import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))  # tools/
from common.screen import grab  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
OUT_DIR = os.path.join(ROOT, "outputs", "screws")
TEMPLATE_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "templates")
CLEAR_POPUP_TEMPLATE = os.path.join(TEMPLATE_DIR, "clear_slots_title.png")

BOARD_BAND = (0.26, 0.78)
BOX_BAND = (0.10, 0.235)
BASE_WIDTH = 1080

MIN_SAT = 130
MIN_VAL = 60
MIN_VIVID_RATIO = 0.55
MAX_PALE_RATIO = 0.035
BROWN_MAX_VAL = 170
BROWN_BOX_MAX_VAL = 110
GRAY_SAT_MAX = 60
GRAY_VAL_RANGE = (100, 190)
GRAY_DARK_MIN = 0.30
SLOT_FILLED_SAT = 60
SLOT_FILLED_DARK = 0.45

COLOR_BINS = (
    (7, "red"), (15, "orange"), (36, "yellow"), (80, "green"),
    (105, "cyan"), (130, "blue"), (160, "purple"), (181, "pink"),
)
COLOR_ZH = {
    "red": "红", "orange": "橙", "yellow": "黄", "green": "绿", "cyan": "青",
    "blue": "蓝", "purple": "紫", "pink": "粉", "brown": "棕", "gray": "灰",
}


def _scale(img):
    return img.shape[1] / float(BASE_WIDTH)


def _color_name(hue, val):
    if val < BROWN_MAX_VAL and hue < 30:
        return "brown"
    for upper, name in COLOR_BINS:
        if hue < upper:
            return name
    return "pink"


def _color_bgr(name, hue):
    if name == "brown":
        return (48, 96, 160)
    if name == "gray":
        return (110, 110, 110)
    rgb = cv2.cvtColor(np.uint8([[[int(hue), 210, 255]]]), cv2.COLOR_HSV2BGR)
    return tuple(int(v) for v in rgb[0, 0])


def detect_screws(img):
    """返回未被遮挡的螺丝列表，按位置从上到下、从左到右排序。"""
    h, w = img.shape[:2]
    s = _scale(img)
    y0, y1 = int(BOARD_BAND[0] * h), int(BOARD_BAND[1] * h)
    roi = img[y0:y1]
    gray = cv2.medianBlur(cv2.cvtColor(roi, cv2.COLOR_BGR2GRAY), 5)
    raw = []
    # 普通螺丝半径 ~31px；棕色/+字螺丝可达 ~37px，分两段避免互相干扰
    for rmin, rmax in ((17, 32), (33, 40)):
        circles = cv2.HoughCircles(
            gray, cv2.HOUGH_GRADIENT, dp=1, minDist=36 * s,
            param1=110, param2=22,
            minRadius=max(8, int(round(rmin * s))),
            maxRadius=int(round(rmax * s)))
        if circles is not None:
            raw.extend(np.round(circles[0]).astype(int))
    if not raw:
        return []

    hsv = cv2.cvtColor(img, cv2.COLOR_BGR2HSV)
    screws = []
    for x, y, r in raw:
        x, y, r = int(x), int(y + y0), int(r)
        pad = r + 4
        if x - pad < 0 or y - pad < 0 or x + pad >= w or y + pad >= h:
            continue
        patch = hsv[y - pad:y + pad + 1, x - pad:x + pad + 1]
        yy, xx = np.mgrid[-pad:pad + 1, -pad:pad + 1]
        rr = np.sqrt(xx ** 2 + yy ** 2)
        fill = patch[(rr >= r * 0.35) & (rr <= r - 5)]
        if fill.size == 0:
            continue
        sat, val = float(np.median(fill[:, 1])), float(np.median(fill[:, 2]))
        vivid = fill[(fill[:, 1] >= MIN_SAT) & (fill[:, 2] >= MIN_VAL)]
        core = patch[rr <= r * 0.55]
        dark = ((core[:, 2] < val - 40) & (core[:, 1] < 80)).mean()
        low_sat = (fill[:, 1] < GRAY_SAT_MAX).mean()
        is_gray = (sat < MIN_SAT and GRAY_VAL_RANGE[0] <= val <= GRAY_VAL_RANGE[1]
                   and low_sat >= 0.8 and dark >= GRAY_DARK_MIN)
        if not is_gray and (sat < MIN_SAT or val < MIN_VAL or
                            len(vivid) / float(len(fill)) < MIN_VIVID_RATIO):
            continue
        inner = patch[rr <= r]
        pale = ((inner[:, 1] < 100) & (inner[:, 2] > 180)).mean()
        if pale > MAX_PALE_RATIO:
            continue
        if is_gray:
            hue = 0
            color = "gray"
        else:
            hue = int(round(float(np.median(vivid[:, 0]))))
            color = _color_name(hue, val)
        # 同一颗螺丝会在两段半径里重复检出，先去重会先保留板边伪圆，
        # 伪圆随后被质量过滤丢掉，真正干净的圆反而被误当作重复项跳过。
        if any(abs(x - prev["x"]) < 18 * s and abs(y - prev["y"]) < 18 * s
               for prev in screws):
            continue
        screws.append({
            "x": x, "y": y, "r": r,
            "color": color, "color_zh": COLOR_ZH[color], "hue": hue,
            "saturation": int(round(sat)), "brightness": int(round(val)),
        })
    screws.sort(key=lambda item: (item["y"], item["x"]))
    for i, screw in enumerate(screws, 1):
        screw["id"] = i
    return screws


def detect_box_slots(img, box):
    """统计箱子面板内的槽位：返回 (capacity, filled, empty)。

    面板里每个槽位都是一个圆：空槽为纯灰圆点（低饱和、无十字），
    已放入的螺丝则是高饱和彩色圆或带暗色十字的灰/棕圆。
    """
    h, w = img.shape[:2]
    s = _scale(img)
    x, y, bw, bh = box["x"], box["y"], box["w"], box["h"]
    bh = min(bh, int(bw * 1.18))
    px0, py0 = x + int(bw * 0.08), y + int(bh * 0.08)
    px1, py1 = x + int(bw * 0.92), y + int(bh * 0.72)
    if px1 <= px0 or py1 <= py0 or py1 > h or px1 > w:
        return 0, 0, 0
    patch = img[py0:py1, px0:px1]
    gray = cv2.medianBlur(cv2.cvtColor(patch, cv2.COLOR_BGR2GRAY), 5)
    circles = cv2.HoughCircles(
        gray, cv2.HOUGH_GRADIENT, dp=1, minDist=28 * s,
        param1=100, param2=16,
        minRadius=max(8, int(round(15 * s))), maxRadius=int(round(36 * s)))
    capacity = filled = 0
    if circles is not None:
        hsv = cv2.cvtColor(img, cv2.COLOR_BGR2HSV)
        for c in np.round(circles[0]).astype(int):
            cx, cy, r = int(c[0]), int(c[1]), int(c[2])
            gx, gy = px0 + cx, py0 + cy
            pad = r + 2
            if gx - pad < 0 or gy - pad < 0 or gx + pad >= w or gy + pad >= h:
                continue
            sub = hsv[gy - pad:gy + pad + 1, gx - pad:gx + pad + 1]
            yy, xx = np.mgrid[-pad:pad + 1, -pad:pad + 1]
            rr = np.sqrt(xx ** 2 + yy ** 2)
            inner = sub[rr <= r - 2]
            if inner.size == 0:
                continue
            sat = float(np.median(inner[:, 1]))
            val = float(np.median(inner[:, 2]))
            core = sub[rr <= r * 0.45]
            dark = float((core[:, 2] < val - 35).mean())
            capacity += 1
            if sat >= SLOT_FILLED_SAT or dark >= SLOT_FILLED_DARK:
                filled += 1
    return capacity, filled, capacity - filled


def detect_boxes(img):
    """返回顶部收集箱列表（含未解锁箱），按 x 从左到右排序。"""
    h, w = img.shape[:2]
    s = _scale(img)
    y0, y1 = int(BOX_BAND[0] * h), int(BOX_BAND[1] * h)
    roi = img[y0:y1]
    hsv = cv2.cvtColor(roi, cv2.COLOR_BGR2HSV)
    masks = [
        ((hsv[:, :, 1] > 80) & (hsv[:, :, 2] > 80), None),
        ((hsv[:, :, 1] < 40) & (hsv[:, :, 2] >= 60) &
         (hsv[:, :, 2] <= 170), "gray"),
    ]

    boxes = []
    for raw, forced in masks:
        mask = cv2.morphologyEx(raw.astype(np.uint8) * 255,
                                cv2.MORPH_CLOSE, np.ones((11, 11), np.uint8))
        count, _, stats, _ = cv2.connectedComponentsWithStats(mask)
        for i in range(1, count):
            x, y, bw, bh, area = (int(v) for v in stats[i])
            if area < 8000 * s * s:
                continue
            if not (120 * s < bw < 300 * s and 140 * s < bh < 330 * s):
                continue
            # 取箱身底部色块：顶部/中部常被白色内面板占据，会把橙色箱误判成棕色。
            # 连通域偶尔把箱子下方的图标并进来使 bh 虚高，按宽度推算高度兜底。
            box_h = min(bh, int(bw * 1.18))
            body = hsv[y + int(box_h * 0.76):y + box_h - 8,
                       x + int(bw * 0.25):x + int(bw * 0.75)]
            if body.size == 0:
                continue
            hue = int(round(float(np.median(body[:, :, 0]))))
            sat = float(np.median(body[:, :, 1]))
            val = float(np.median(body[:, :, 2]))
            if forced == "gray":
                locked = False
                color = "gray"
            else:
                locked = bool(val > 200 and sat < 180)
                # 箱体棕色阈值比螺丝更低：橙色箱底部偏暗(V约140)仍是橙色，
                # 只有很暗的棕箱(V约80)才判棕色
                box_val = val if val < BROWN_BOX_MAX_VAL else 255
                color = "green" if locked else _color_name(hue, box_val)
            box = {
                "x": x, "y": y + y0, "w": bw, "h": bh,
                "color": color, "color_zh": COLOR_ZH[color],
                "locked": locked,
            }
            capacity, filled, empty = detect_box_slots(img, box)
            box.update(capacity=capacity, filled=filled, empty=empty)
            boxes.append(box)
    # 灰色内面板会被灰箱检测当成独立箱子：丢掉被更大箱子包住的框
    unique = []
    for b in boxes:
        bx, by, bw, bh = b["x"], b["y"], b["w"], b["h"]
        contained = False
        for o in boxes:
            if o is b or o["w"] * o["h"] <= bw * bh:
                continue
            ox, oy, ow, oh = o["x"], o["y"], o["w"], o["h"]
            iw = max(0, min(bx + bw, ox + ow) - max(bx, ox))
            ih = max(0, min(by + bh, oy + oh) - max(by, oy))
            if iw * ih >= 0.7 * bw * bh:
                contained = True
                break
        if not contained:
            unique.append(b)
    unique.sort(key=lambda item: item["x"])
    for i, box in enumerate(unique, 1):
        box["id"] = i
    return unique


def find_clear_slots_popup(img, threshold=0.85):
    """画布绘制的「清空孔位」弹窗：匹配蓝底白字标题横幅。"""
    tpl = cv2.imread(CLEAR_POPUP_TEMPLATE)
    if tpl is None or img is None:
        return False
    s = _scale(img)
    if abs(s - 1.0) > 0.01:
        tpl = cv2.resize(tpl, None, fx=s, fy=s, interpolation=cv2.INTER_LINEAR)
    h, w = img.shape[:2]
    y0, y1 = int(0.20 * h), int(0.45 * h)
    band = img[y0:y1]
    if band.size == 0 or tpl.shape[0] > band.shape[0] or tpl.shape[1] > band.shape[1]:
        return False
    res = cv2.matchTemplate(band, tpl, cv2.TM_CCOEFF_NORMED)
    return float(res.max()) >= threshold


def analyze(img):
    screws = detect_screws(img)
    boxes = detect_boxes(img)
    return {
        "width": img.shape[1], "height": img.shape[0],
        "screws": screws, "boxes": boxes,
        "counts": {
            "screws": len(screws),
            "boxes": len(boxes),
            "locked_boxes": sum(b["locked"] for b in boxes),
        },
    }


def annotate(img, result):
    vis = img.copy()
    for box in result["boxes"]:
        color = _color_bgr(box["color"], 85)
        x, y, w, h = box["x"], box["y"], box["w"], box["h"]
        cv2.rectangle(vis, (x, y), (x + w, y + h), color, 4)
        label = "B%d %s%s" % (box["id"], box["color"], " (locked)" if box["locked"] else "")
        cv2.putText(vis, label, (x + 4, y - 8), cv2.FONT_HERSHEY_SIMPLEX,
                    0.9, (0, 0, 0), 5, cv2.LINE_AA)
        cv2.putText(vis, label, (x + 4, y - 8), cv2.FONT_HERSHEY_SIMPLEX,
                    0.9, color, 2, cv2.LINE_AA)
    for screw in result["screws"]:
        x, y, r = screw["x"], screw["y"], screw["r"]
        color = _color_bgr(screw["color"], screw["hue"])
        cv2.circle(vis, (x, y), r + 4, color, 3)
        label = "S%d %s" % (screw["id"], screw["color"])
        cv2.putText(vis, label, (x - 32, y - r - 10), cv2.FONT_HERSHEY_SIMPLEX,
                    0.65, (0, 0, 0), 4, cv2.LINE_AA)
        cv2.putText(vis, label, (x - 32, y - r - 10), cv2.FONT_HERSHEY_SIMPLEX,
                    0.65, color, 2, cv2.LINE_AA)
    cv2.putText(vis, "screws=%d boxes=%d locked=%d" % (
        result["counts"]["screws"], result["counts"]["boxes"],
        result["counts"]["locked_boxes"]),
        (20, int(0.79 * img.shape[0])), cv2.FONT_HERSHEY_SIMPLEX,
        1.0, (0, 0, 255), 3, cv2.LINE_AA)
    return vis


def main():
    ap = argparse.ArgumentParser(description="识别未遮挡螺丝与收集箱")
    ap.add_argument("--image", help="本地截图，不传则实时抓图")
    ap.add_argument("--device", help="adb 设备序列号")
    ap.add_argument("--output", default=os.path.join(OUT_DIR, "annotated.png"))
    ap.add_argument("--json", default=os.path.join(OUT_DIR, "detection.json"))
    ap.add_argument("--shot", default=os.path.join(OUT_DIR, "screen.png"))
    args = ap.parse_args()

    if args.image:
        img = cv2.imread(args.image)
        if img is None:
            print("读取图片失败: %s" % args.image)
            return 1
    else:
        try:
            img = grab(args.device, check=True)
        except RuntimeError as exc:
            print("抓图失败: %s" % exc)
            return 1
        os.makedirs(os.path.dirname(args.shot), exist_ok=True)
        cv2.imwrite(args.shot, img)

    result = analyze(img)
    for path in (args.output, args.json):
        os.makedirs(os.path.dirname(path), exist_ok=True)
    cv2.imwrite(args.output, annotate(img, result))
    with open(args.json, "w", encoding="utf-8") as fp:
        json.dump(result, fp, ensure_ascii=False, indent=2)
    print(json.dumps({
        "counts": result["counts"],
        "screws": [(s["color"], s["x"], s["y"]) for s in result["screws"]],
        "boxes": [(b["color"], b["locked"], b["x"]) for b in result["boxes"]],
    }, ensure_ascii=False))
    print("saved", args.output, args.json)
    return 0


if __name__ == "__main__":
    sys.exit(main())
