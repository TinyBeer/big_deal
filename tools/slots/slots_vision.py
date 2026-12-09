#!/usr/bin/env python3
"""色块入槽辅助 · 视觉识别模块。

抓图 -> 识别底部第一排色块、中部槽位占用颜色、解锁按钮、复活弹窗
-> 输出标注图 + JSON 摘要。坐标以 1080x2400 为基准，按比例适配。

当前游戏（京东 Manto 小游戏）为 canvas 渲染，控件树内没有游戏文字，
因此所有游戏内元素均用颜色连通域 / 模板匹配识别。
"""
import argparse
import json
import os
import sys

import cv2
import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))  # tools/
from common.screen import grab  # noqa: E402

# 颜色池：马赛克拼图实机标定 + 关卡106 新增蓝（见 palette.json / palette_calibrate.py）。
# 14 色 + 橙粉 + 浅蓝/宝蓝：白/青/深灰/中灰/浅蓝灰/浅紫/黑/橙红/玫红/蓝/粉/黄/紫/绿 + 橙粉 + 浅蓝/宝蓝。
# HSV(H) 基准：红~8 玫红~176 黄~29 绿~53 青~88 浅蓝~102 蓝~108 宝蓝~118 紫~134 粉~166。
# 相近色分辨要点：
#   - 浅蓝(#30A8F0 H102) vs 标准蓝(#3286FF H108) vs 宝蓝(#2430F0 H118)：
#     色相仅差 6~16，按 H<=105 / 106~112 / >=113 分三档；
#   - 玫红(H176 S210) vs 橙红(H8 S196)：色相跨 0 边界，用 H>=170 独立；
#   - 粉(H166 S126) vs 玫红(H176 S210)：靠饱和度 + 色相细分区分；
#   - 浅紫(H130 S59) vs 浅蓝灰(H106 S43) vs 中灰(H107 S24)：低饱和区按色相 + 亮度分档；
#   - 绿三档：深绿(H61 V142) / 绿(H54 V229) / 青绿(H75 V221)，靠亮度 + 色相细分；
#   - 紫三档：深紫(H136 V172) / 紫(H133 S147 V243) / 艳紫(H136 S205 V239)，靠亮度 + 饱和度细分。
COLORS = {
    "red":     ((0, 10),    (0, 0, 235)),
    "crimson": ((170, 179), (30, 0, 220)),   # 玫红 H176 S210（跨 0 边界）
    "brown":   ((170, 179), (70, 75, 140)),
    "yellow":  ((26, 38),   (40, 215, 245)),
    "green":   ((39, 78),   (60, 215, 75)),   # 细分见 hue_name: green_dark/green_cyan
    "cyan":    ((79, 99),   (225, 215, 70)),
    "blue":    ((100, 124), (235, 100, 45)),
    "purple":  ((125, 149), (185, 70, 235)),
    "lavender": ((123, 147), (150, 130, 225)),  # 浅紫 H130 S59
    "pink":    ((150, 167), (170, 70, 235)),
}
UNKNOWN = "unknown"
# 灰阶三档：浅蓝灰 / 中灰 / 深灰（S<75，按 V 亮度区分，详见 hue_name）。
GRAYS = ("gray_light", "gray", "gray_dark")
DRAW = {
    "red": (60, 60, 235), "crimson": (60, 30, 235), "brown": (70, 75, 140),
    "yellow": (40, 215, 245), "green": (60, 215, 75), "cyan": (225, 215, 70),
    "green_dark": (30, 140, 50), "green_cyan": (120, 220, 180),
    "blue": (235, 100, 45), "blue_light": (240, 168, 48),
    "blue_royal": (242, 48, 36), "purple": (185, 70, 235),
    "purple_dark": (95, 40, 150), "purple_bright": (200, 90, 235),
    "lavender": (190, 160, 220), "pink": (170, 70, 235),
    "black": (90, 90, 90), "white": (235, 235, 235),
    "gray_light": (200, 205, 215), "gray": (160, 160, 160),
    "gray_dark": (105, 100, 115),
    "peach": (120, 170, 255), "unknown": (150, 150, 150),
}
CN = {"red": "红", "crimson": "玫红", "brown": "深红", "yellow": "黄",
      "green": "绿", "green_dark": "深绿", "green_cyan": "青绿",
      "cyan": "青", "blue": "蓝", "blue_light": "浅蓝", "blue_royal": "宝蓝",
      "purple": "紫",
      "purple_dark": "深紫", "purple_bright": "艳紫",
      "lavender": "浅紫", "pink": "粉", "black": "黑", "white": "白",
      "gray_light": "浅灰", "gray": "灰", "gray_dark": "深灰",
      "peach": "橙粉", "unknown": "未知"}

# 区域比例（1080x2400）：第一排 y≈1810~2000；槽位 y≈1610~1765
FIRST_ROW = (0.0, 0.754, 1.0, 0.834)
SLOTS = (0.0, 0.671, 1.0, 0.735)
UNLOCK_SEARCH = ((0.0, 0.594, 0.24, 0.668), (0.76, 0.594, 1.0, 0.668))
SLOT_CENTERS = (103, 310, 517, 724, 931)  # 1080 宽基准
FIRST_ROW_CENTERS = (145, 340, 535, 730, 925)  # 自适应失败时的回退：旧关卡 5 列中心
FIRST_ROW_Y = (1870, 1940)       # 第一排取色带（块中心附近，避开上下缝隙）
FIRST_ROW_BG_Y = (1790, 1820)    # 第一排上方空隙带，用于估计背景色


def _region_px(img, box):
    h, w = img.shape[:2]
    x0, y0, x1, y1 = box
    return (int(x0 * w), int(y0 * h), int(min(x1, 1.0) * w), int(min(y1, 1.0) * h))


def hue_name(h, s=255, v=255):
    """把像素 HSV 归入游戏调色板（14 色 + 橙粉 + 浅蓝/宝蓝，见 palette.json）。

    顺序很关键，先按明度/饱和分黑白灰阶，再按色相分彩色。相近色分辨：
    - 近黑 V<70：无论 S 多大（近黑实测 S 可达 180+）都归 black；
    - 白收紧到 S<20、V>210：第一排白块实测 S=0/V=221（非纯白 255），
      米色背景 S=31/V=197 不会误入；浅蓝灰(S≈43 V≈236)因 S>=20 也不会被抢走；
    - 低饱和 S<75：浅紫(H123~147 且 S>=25 且 V>180) 先从灰阶里独立，
      其余按 V 分浅蓝灰(>202)/中灰(>=140)/深灰；淡紫块被遮挡/描边后 S 可低至 34，
      不能用 S>=40 把它挤进 gray；
    - 玫红 H>=170 且 S>=150（跨 0 边界，与橙红 H8 区分）；H>=170 低饱和为深红；
    - 橙粉 H<=25 且 S<170 且很亮，先于红挑出，避免与高饱和橙红(S≈200)混淆；
    - 绿三档(H39~78)：V<180 为深绿(H61 V142)；H>=70 为青绿(H75 V221)；
      其余为标准绿(H54 V229)。三者色相/亮度都接近，必须分开否则决策误判同色；
    - 紫三档(H123~149)：V<210 为深紫(H136 V172)；S>=180 为艳紫(H136 S205 V239)；
      其余为标准紫(H133 S147 V243)。深紫/艳紫与槽内的标准紫同为 H133，不细分会被一起避开；
    - 蓝三档(H100~122)：浅蓝(#30A8F0 H102) / 标准蓝(#3286FF H108) / 宝蓝(#2430F0 H118)，
      H 仅差 6~16，按 H<=105 / 106~112 / >=113 分；宝蓝另要求 S>=170，
      避免被遮挡的灰蓝块(H113 S136)误入。
    """
    h, s, v = int(h) % 180, int(s), int(v)
    if v < 70:
        return "black"
    if s < 20 and v > 210:
        return "white"
    if s < 75:  # 低饱和：浅紫 + 灰阶三档
        if 123 <= h <= 147 and s >= 25 and v > 180:
            return "lavender"
        if v > 202:
            return "gray_light"
        if v >= 140:
            return "gray"
        return "gray_dark"
    if h <= 25 and s < 170 and v > 215:
        return "peach"
    if h >= 170:  # 玫红 / 深红（跨 0 边界）
        return "crimson" if s >= 150 else "brown"
    if h <= 10:
        return "brown" if (v < 195 and s < 160) else "red"
    if 11 <= h <= 25:
        return "red"
    if 26 <= h <= 38:
        return "yellow"
    if 39 <= h <= 78:
        if v < 180:
            return "green_dark"
        if h >= 70:
            return "green_cyan"
        return "green"
    if 79 <= h <= 99:
        return "cyan"
    if 100 <= h <= 122:
        if h <= 105:
            return "blue_light"        # 浅蓝 #30A8F0 H102 S204 V240
        if h >= 113 and s >= 170:
            return "blue_royal"        # 宝蓝 #2430F0 H118 S217 V240
        return "blue"                  # 标准蓝 #3286FF H108 / 深蓝 #195095 V149
    if 123 <= h <= 149:
        if v < 210:
            return "purple_dark"       # 深紫 H136 V172
        if s >= 180:
            return "purple_bright"     # 艳紫 H136 S205 V239
        return "purple"                # 标准紫 H133 S147 V243
    if 150 <= h <= 167:
        return "pink"
    return UNKNOWN


def detect_color_blocks(img, roi, min_area=3000):
    """在指定 ROI 内按连通域找色块，支持高饱和彩色块与黑色块。

    黑色块 V<110、S<90，不能只靠高饱和掩码，否则整块会被漏掉。
    """
    x0, y0, x1, y1 = _region_px(img, roi)
    hsv = cv2.cvtColor(img[y0:y1, x0:x1], cv2.COLOR_BGR2HSV)
    sat, val = hsv[:, :, 1], hsv[:, :, 2]
    mask = (((sat > 90) & (val > 90)) | ((val < 110) & (sat < 90))).astype(np.uint8)
    mask = cv2.morphologyEx(mask, cv2.MORPH_CLOSE,
                            cv2.getStructuringElement(cv2.MORPH_RECT, (9, 9)))
    n, lab, stats, cents = cv2.connectedComponentsWithStats(mask)
    blocks = []
    for i in range(1, n):
        x, y, w, h, area = stats[i]
        if area < min_area or not (110 < w < 250) or not (80 < h < 200):
            continue
        ys, xs = np.where(lab == i)
        if xs.size < 200:
            continue
        pixels = hsv[ys, xs]
        good = ((pixels[:, 1] > 80) & (pixels[:, 2] > 80)) | \
               ((pixels[:, 2] < 110) & (pixels[:, 1] < 90))
        if good.sum() < 100:
            continue
        color = hue_name(float(np.median(pixels[good, 0])),
                         float(np.median(pixels[good, 1])),
                         float(np.median(pixels[good, 2])))
        blocks.append({
            "x": int(round(cents[i][0] + x0)),
            "y": int(round(cents[i][1] + y0)),
            "bx": int(x + x0), "by": int(y + y0),
            "bw": int(w), "bh": int(h), "area": int(area),
            "color": color,
        })
    return blocks


def detect_first_row(img):
    """自适应定位第一排色块，兼容列数变化（4/5 列）与整行水平偏移。

    旧实现写死 5 列中心 x=145/340/535/730/925；关卡改为 4 列且整体右移约
    100px 后，所有采样窗都落在米色背景（S≈31/V≈197）上，like 占比 0 →
    整排漏检。先用第一排上方空隙带的背景色，在 y 带内按「与背景色的差异」
    做列投影，取宽度约 176px 的连续段作为色块列；颜色仍由原 like 掩码 +
    hue_name 判定。自适应失败时回退固定列，保留旧关卡行为。
    """
    h, w = img.shape[:2]
    sx, sy = w / 1080.0, h / 2400.0
    hsv = cv2.cvtColor(img, cv2.COLOR_BGR2HSV)
    y0, y1 = int(FIRST_ROW_Y[0] * sy), int(FIRST_ROW_Y[1] * sy)
    if y1 <= y0:
        return []
    band = hsv[y0:y1]

    # 背景取第一排上方空隙带的中位色；块像素 = 与背景色相差明显的像素。
    by0, by1 = int(FIRST_ROW_BG_Y[0] * sy), int(FIRST_ROW_BG_Y[1] * sy)
    bg = np.median(hsv[by0:by1].reshape(-1, 3), axis=0) if by1 > by0 else \
        np.median(band.reshape(-1, 3), axis=0)
    bh, bs, bv = (int(t) for t in bg)
    dh = np.abs(band[:, :, 0].astype(np.int16) - bh)
    dh = np.minimum(dh, 180 - dh)
    diff = ((dh > 12) | (np.abs(band[:, :, 1].astype(np.int16) - bs) > 18) |
            (np.abs(band[:, :, 2].astype(np.int16) - bv) > 18))
    idx = np.where(diff.mean(axis=0) > 0.5)[0]
    spans = []
    if idx.size:
        starts = idx[np.r_[True, np.diff(idx) > 1]]
        ends = idx[np.r_[np.diff(idx) > 1, True]]
        spans = [(int(a), int(b)) for a, b in zip(starts, ends)
                 if 120 * sx <= b - a + 1 <= 240 * sx]
    centers = [((a + b) // 2, (a, b)) for a, b in spans]
    if not centers:  # 回退：旧关卡的固定 5 列
        centers = [(int(round(cx * sx)), None) for cx in FIRST_ROW_CENTERS]

    blocks = []
    for cx, span in centers:
        xa, xb = max(0, cx - int(12 * sx)), min(w, cx + int(12 * sx))
        if xb <= xa:
            continue
        p = band[:, xa:xb]
        # 白块实测 S=0/V=221（非纯白 255）；浅灰紫块 S=58/V=205，被遮挡/描边
        # 后 S 可低至 34；米色背景缝隙 S=31/V=197，但色相 H=14。
        # 各分支覆盖：高饱和彩色 / 深色 / 白块 / 中低饱和彩色(灰紫 S40~90) /
        # 淡紫灰(H110~160 & S25~90 & V>170)。后者靠色相与米色背景区分：
        # 淡紫块命中 0.64~0.71，背景窗口仅 0.10，空槽 0.00。
        hh, s, v = p[:, :, 0], p[:, :, 1], p[:, :, 2]
        like = ((s > 70) | (v < 150) | ((s < 10) & (v > 210)) |
                ((s >= 40) & (s <= 90) & (v > 170)) |
                ((hh >= 110) & (hh <= 160) & (s >= 25) & (s <= 90) & (v > 170)))
        if float(like.mean()) < 0.60:
            continue
        px = p[like]
        if px.shape[0] < 50:
            continue
        color = hue_name(float(np.median(px[:, 0])),
                         float(np.median(px[:, 1])),
                         float(np.median(px[:, 2])))
        if span:
            bx, bw = span[0], span[1] - span[0] + 1
        else:
            bx, bw = max(0, int((cx - 88) * sx)), int(176 * sx)
        blocks.append({
            "x": cx, "y": int(round(1905 * sy)),
            "bx": bx, "by": int(1820 * sy),
            "bw": bw, "bh": int(160 * sy),
            "area": int(like.sum()), "color": color,
        })
    blocks.sort(key=lambda b: b["x"])
    return blocks


def detect_slots(img):
    """按固定槽位窗口判定占用，比连通域更稳（动画/白字分割也不漏）。

    空槽底色 S≈30 / H≈14；占用槽是高饱和色块，或被遮挡的淡紫块
    (H133 S34 V198)，窗口内命中像素占比 >> 20%。
    """
    x0, y0, x1, y1 = _region_px(img, SLOTS)
    hsv = cv2.cvtColor(img[y0:y1, x0:x1], cv2.COLOR_BGR2HSV)
    hue, sat, val = hsv[:, :, 0], hsv[:, :, 1], hsv[:, :, 2]
    mask = (((sat > 80) & (val > 80)) | ((val < 110) & (sat < 90)) |
            ((sat < 10) & (val > 210)) |
            ((hue >= 110) & (hue <= 160) & (sat >= 25) & (sat <= 90) & (val > 170)))
    scale = img.shape[1] / 1080.0
    half_w = int(92 * scale)
    slots = []
    for idx, cx in enumerate([c * scale for c in SLOT_CENTERS]):
        xa, xb = max(0, int(cx - half_w) - x0), min(mask.shape[1], int(cx + half_w) - x0)
        if xb <= xa:
            continue
        sub = mask[:, xa:xb]
        if float(sub.mean()) < 0.20:
            continue
        px = hsv[:, xa:xb][sub]
        if px.shape[0] < 100:
            continue
        color = hue_name(float(np.median(px[:, 0])),
                         float(np.median(px[:, 1])),
                         float(np.median(px[:, 2])))
        slots.append({
            "slot": idx,
            "x": int(round(cx)), "y": int(round((y0 + y1) / 2)),
            "bx": x0 + xa, "by": y0,
            "bw": xb - xa, "bh": y1 - y0,
            "area": int(sub.sum()),
            "color": color,
            "fill": round(float(sub.mean()), 3),
        })
    return slots


def detect_slot_colors(img):
    slots = detect_slots(img)
    return {"colors": sorted(set(b["color"] for b in slots)), "slots": slots}


def _template(name):
    return os.path.join(os.path.dirname(os.path.abspath(__file__)),
                        "templates", name)


def detect_unlock_buttons(img, template_path=None, threshold=0.85):
    """模板匹配左右两个「解锁」按钮，返回中心坐标列表。"""
    if template_path is None:
        template_path = _template("unlock.png")
    tpl = cv2.imread(template_path)
    if tpl is None:
        return []
    pts = []
    for box in UNLOCK_SEARCH:
        x0, y0, x1, y1 = _region_px(img, box)
        search = img[y0:y1, x0:x1]
        if tpl.shape[0] > search.shape[0] or tpl.shape[1] > search.shape[1]:
            continue
        res = cv2.matchTemplate(search, tpl, cv2.TM_CCOEFF_NORMED)
        _, maxv, _, maxloc = cv2.minMaxLoc(res)
        if maxv < threshold:
            continue
        pts.append((int(x0 + maxloc[0] + tpl.shape[1] / 2),
                    int(y0 + maxloc[1] + tpl.shape[0] / 2)))
    return pts


def detect_revive_dialog(img, template_path=None, threshold=0.80):
    """实拍的橙底黄字「复活」标题；用户定稿：命中立即停手。"""
    if template_path is None:
        template_path = _template("revive_banner.png")
    tpl = cv2.imread(template_path)
    if tpl is None:
        return False
    return float(cv2.matchTemplate(img, tpl, cv2.TM_CCOEFF_NORMED).max()) >= threshold


def detect_victory_dialog(img, template_path=None, threshold=0.80):
    """实拍的橙底黄字「挑战成功」标题；用户定稿：命中立即停手。"""
    if template_path is None:
        template_path = _template("victory_banner.png")
    tpl = cv2.imread(template_path)
    if tpl is None:
        return False
    return float(cv2.matchTemplate(img, tpl, cv2.TM_CCOEFF_NORMED).max()) >= threshold


def analyze(img):
    return {
        "first_row": detect_first_row(img),
        "slots": detect_slots(img),
        "slot_colors": detect_slot_colors(img)["colors"],
        "unlocks": detect_unlock_buttons(img),
        "revive": detect_revive_dialog(img),
        "victory": detect_victory_dialog(img),
    }


def annotate(img, result, pick=None):
    vis = img.copy()
    for b in result["first_row"]:
        col = DRAW.get(b["color"], (150, 150, 150))
        cv2.rectangle(vis, (b["bx"], b["by"]), (b["bx"] + b["bw"], b["by"] + b["bh"]),
                      col, 2)
        cv2.putText(vis, CN.get(b["color"], b["color"])[:1], (b["x"] - 12, b["y"] + 10),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.7, col, 2)
    for b in result["slots"]:
        col = DRAW.get(b["color"], (150, 150, 150))
        cv2.rectangle(vis, (b["bx"], b["by"]), (b["bx"] + b["bw"], b["by"] + b["bh"]),
                      col, 2)
        cv2.putText(vis, "槽%d:%s" % (b["slot"] + 1, CN.get(b["color"], b["color"])),
                    (b["bx"], b["by"] - 8), cv2.FONT_HERSHEY_SIMPLEX, 0.6, col, 2)
    for x, y in result["unlocks"]:
        cv2.rectangle(vis, (x - 92, y - 72), (x + 92, y + 72), (0, 165, 255), 3)
        cv2.putText(vis, "解锁", (x - 35, y + 10), cv2.FONT_HERSHEY_SIMPLEX,
                    0.8, (0, 165, 255), 2)
    if result.get("revive"):
        cv2.putText(vis, "REVIVE!", (420, 120), cv2.FONT_HERSHEY_SIMPLEX,
                    1.5, (0, 0, 255), 4)
    if result.get("victory"):
        cv2.putText(vis, "VICTORY!", (400, 120), cv2.FONT_HERSHEY_SIMPLEX,
                    1.5, (0, 200, 0), 4)
    picks = pick if isinstance(pick, list) else ([pick] if pick else [])
    for i, p in enumerate(picks, 1):
        cv2.rectangle(vis, (p["bx"] - 5, p["by"] - 5),
                      (p["bx"] + p["bw"] + 5, p["by"] + p["bh"] + 5),
                      (0, 255, 0), 5)
        cv2.putText(vis, str(i), (p["x"] - 10, p["y"] + 26),
                    cv2.FONT_HERSHEY_SIMPLEX, 1.6, (0, 255, 255), 4)
    return vis


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--once", action="store_true", help="兼容 quick.sh 入口标记")
    ap.add_argument("--image")
    ap.add_argument("--device")
    ap.add_argument("--output", default="outputs/slots/slots_annotated.png")
    args = ap.parse_args()

    img = cv2.imread(args.image) if args.image else grab(args.device)
    if img is None:
        print("抓图失败")
        return
    result = analyze(img)
    print(json.dumps({
        "first_row": [(CN.get(b["color"], b["color"]), b["x"], b["y"])
                      for b in result["first_row"]],
        "slot_colors": result["slot_colors"],
        "slots": [(b["slot"] + 1, CN.get(b["color"], b["color"])) for b in result["slots"]],
        "unlocks": result["unlocks"],
        "revive": result["revive"],
        "victory": result["victory"],
    }, ensure_ascii=False))
    os.makedirs(os.path.dirname(os.path.abspath(args.output)), exist_ok=True)
    cv2.imwrite(args.output, annotate(img, result))
    print("saved", args.output)


if __name__ == "__main__":
    main()
