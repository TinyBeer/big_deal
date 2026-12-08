#!/usr/bin/env python3
"""环形岛接客辅助 · 视觉识别模块。

抓图 -> 按颜色连通域分离车辆 -> 识别每辆车(颜色/8 方向朝向/中心/可开出/点击点)
-> 识别接驳区已有车颜色 + 助力礼包弹窗 -> 输出标注图 + JSON 摘要。

坐标基于 1080x2400 竖屏，比例化以适配相近分辨率。
大部分识别逻辑与 parking_vision 一致；区域坐标按本游戏重新标定。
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
OUTPUT_DIR = os.path.join(ROOT, "outputs", "ring")

# ---------- 颜色定义（统一分类器，覆盖完整色相环） ----------
# 旧版每类颜色用固定 hue 区间 + sat>85，色带之间存在空洞（如 H=138 的紫色、
# H=119 的淡紫、H=38 的荧光绿），导致大量车辆漏检。这里改为一个统一分类器：
# 所有颜色（含低饱和的银灰/淡紫）共用同一套判定，棋盘与接驳区不再各算各的。
COLOR_NAMES = ("red", "brown", "orange", "yellow", "lime", "green", "cyan",
               "blue", "lavender", "purple", "magenta", "pink", "gray")
GRAY = "gray"          # 兼容旧代码里对 GRAY 的引用
OBSTACLE = "obstacle"  # 真障碍才用；车辆一律不用 unknown/obstacle
CAR_HUE = {"red": 3, "brown": 175, "orange": 20, "yellow": 30, "lime": 42,
           "green": 60, "cyan": 90, "blue": 105, "lavender": 115,
           "purple": 140, "magenta": 152, "pink": 165, "gray": 115,
           "unknown": 0, "obstacle": 0}

# 区域比例（1080x2400 图上重新标定）
# 棋盘左右两条白色虚线边框实测就在屏幕两侧（x≈4 / 1076），原来取 0.037/0.963
# 比真实边框内缩了 30 多像素：贴左/右边的车会被裁掉一截（实测一辆 70px 宽的车
# 只剩 43px），质心被拉向棋盘内侧，逻辑足迹跟着偏；而且边界一内缩，贴着边停
# 的车沿箭头方向离边界只剩几像素，`_edge_dist` 归零后直接算「已开出」。
BOARD = (0.004, 0.483, 0.996, 0.8925)  # 车辆棋盘 x0,y0,x1,y1 (y≈1160~2142)
DOCK  = (0.12, 0.345, 0.98, 0.425)     # 接驳区行 (y≈830~1020, 左边界避开 X2 图标)
GIFT_X_SEARCH = (0.70, 0.19, 0.99, 0.32)  # 助力礼包弹窗右上角 × 搜索区
TEMPLATE_DIR = os.path.join(os.path.dirname(__file__), "templates")
UNLOCK_ICON = os.path.join(TEMPLATE_DIR, "unlock_icon.png")
_TEMPLATE_CACHE = {}


def load_template(template_path=None, default_name=None):
    """模板只读一次并缓存；所有 detect_* 共用，避免每轮 cv2.imread。"""
    key = template_path or os.path.join(TEMPLATE_DIR, default_name)
    if key not in _TEMPLATE_CACHE:
        path = key if os.path.isfile(key) else os.path.join(TEMPLATE_DIR, key)
        _TEMPLATE_CACHE[key] = cv2.imread(path)
    return _TEMPLATE_CACHE[key]
# 播放图标中心相对整枚「解锁」按钮中心的偏移（1080x2400 基准）
UNLOCK_ICON_TO_BUTTON = (36, -49)

# 标注 BGR
DRAW = {
    "red": (60, 60, 235), "brown": (70, 75, 140), "orange": (40, 160, 245),
    "yellow": (40, 215, 245), "lime": (60, 235, 100), "green": (60, 215, 75),
    "cyan": (225, 215, 70), "blue": (235, 100, 45),
    "lavender": (225, 180, 235), "purple": (200, 60, 220),
    "magenta": (170, 70, 220), "pink": (170, 70, 235),
    "gray": (150, 150, 150), "unknown": (150, 150, 150),
    "obstacle": (90, 90, 90),
}
# cv2.putText 用的是 Hershey 字体，画不了 ↗↖ 这类 Unicode 箭头（会变"?"），
# 标注图上一律用 ASCII 缩写。
DIR_ARROW = {"left": "L", "right": "R", "up": "U", "down": "D",
             "up-left": "UL", "up-right": "UR", "down-left": "DL", "down-right": "DR"}

AXES_DEG = (0.0, 90.0, 26.565, 153.435)
TILT_AXES_DEG = (26.565, 153.435)
TILT_TOL_DEG = 8.0
DIAG_DIRS = ("up-left", "up-right", "down-left", "down-right")
DIR_VEC = {
    "right":      (1.0, 0.0),
    "down":       (0.0, 1.0),
    "left":       (-1.0, 0.0),
    "up":         (0.0, -1.0),
    "down-right": (np.cos(np.radians(26.565)), np.sin(np.radians(26.565))),
    "up-left":    (-np.cos(np.radians(26.565)), -np.sin(np.radians(26.565))),
    "down-left":  (-np.cos(np.radians(153.435)), np.sin(np.radians(153.435))),
    "up-right":   (np.cos(np.radians(153.435)), -np.sin(np.radians(153.435))),
}
DIR_PRIORITY = {"up": 0, "up-left": 1, "up-right": 1, "left": 2, "right": 2,
                "down": 3, "down-left": 4, "down-right": 4}


def classify_hsv(h, s=255, v=255):
    """统一车漆分类。返回 COLOR_NAMES 之一；不是车漆返回 None。

    色相全覆盖 0..179，并把低饱和的银灰/淡紫单独成类。阈值基于
    outputs/ring/ring_review_current.png 实机采样标定：
      red≈0/175, orange≈20, yellow≈30, lime≈38, cyan≈90, blue≈104,
      lavender≈113(S低), purple≈138, magenta≈150(S低), pink≈165, gray(S<30)
    """
    h = int(h) % 180
    s, v = float(s), float(v)
    if v < 70:
        return None
    if s < 30:
        return "gray" if v > 100 else None
    if h <= 10 or h >= 174:
        return "red" if (s >= 100 and v >= 150) else "brown"
    if h <= 27:
        return "orange"
    if h <= 35:
        return "yellow"
    if h <= 48:
        return "lime"
    if h <= 78:
        return "green"
    if h <= 98:
        return "cyan"
    if h <= 114:
        return "blue"
    if h <= 130:
        return "lavender" if s < 130 else "blue"
    if h <= 147:
        return "purple"
    if h <= 158:
        return "magenta"
    return "pink"


def hue_name(h, s=255, v=255):
    """兼容旧调用点：语义与 classify_hsv 一致。"""
    return classify_hsv(h, s, v)


def paint_color(pixels):
    """从一块车漆像素里判定颜色：以「亮面（顶面）」中位色为准。

    车身有顶面与侧面两层，侧面被压暗且色相往红端偏移 8~10：实测顶面 H≈29 的
    黄车整块取中位色只剩 H≈24，会被判成橙色，进而与接驳区橙色车撞色被错误
    过滤。因此优先只取 V 接近 255 的顶面像素；顶面像素太少（深红/深棕等暗色车）
    时退回全部车漆像素。

    低饱和车辆（银灰/淡紫/浅粉）走第二套阈值：棋盘背景 H≈112/S≈63/V≈220
    与淡紫车很接近，所以额外要求 V<235（车辆都比背景暗）。
    """
    if pixels is None or len(pixels) == 0:
        return None
    hi = pixels[(pixels[:, 1] > 70) & (pixels[:, 2] > 90)]
    if len(hi) >= 40:
        top = hi[(hi[:, 1] > 150) & (hi[:, 2] >= 232)]
        src = top if len(top) >= 60 else hi
        return classify_hsv(*np.median(src, axis=0))
    h, s, v = pixels[:, 0], pixels[:, 1], pixels[:, 2]
    lo = pixels[(s >= 30) & (s <= 110) & (v > 90) & (v < 235) &
                (((h >= 105) & (h <= 125) & (v < 205)) |
                 ((h < 105) | (h > 125)))]
    if len(lo) >= 40:
        return classify_hsv(*np.median(lo, axis=0))
    return None


def classify_region(pixels):
    """兼容旧调用点：语义与 paint_color 一致。"""
    return paint_color(pixels)


def _box_px(shape, box):
    h, w = shape[:2]
    x0, y0, x1, y1 = box
    return (int(x0*w), int(y0*h), int(x1*w), int(y1*h))


def _region_px(img, box):
    return _box_px(img.shape, box)


def is_game(img, threshold=0.75, dim_ratio=0.75):
    """用底部「刷新」按钮判断是否真的处于对局界面。

    与 dock 工具同思路：弹窗黑幕会让 TM_CCOEFF_NORMED 仍打高分，
    所以额外比较命中块与模板的平均亮度，明显偏暗就不算对局。
    广告落地页、结算页、助力礼包页都不会出现这枚按钮。
    """
    tpl = load_template(default_name="game_mark.png")
    if tpl is None or img is None:
        return False
    h, w = img.shape[:2]
    x0, y0, x1, y1 = 0, int(0.88 * h), int(0.5 * w), h
    search = img[y0:y1, x0:x1]
    if search.size == 0 or tpl.shape[0] > search.shape[0] or tpl.shape[1] > search.shape[1]:
        return False
    tpl_v = float(cv2.cvtColor(tpl, cv2.COLOR_BGR2HSV)[:, :, 2].mean())
    res = cv2.matchTemplate(search, tpl, cv2.TM_CCOEFF_NORMED)
    for y, x in zip(*np.where(res >= threshold)):
        bx, by = x + x0, y + y0
        patch = img[by:by + tpl.shape[0], bx:bx + tpl.shape[1]]
        if patch.shape[:2] != tpl.shape[:2]:
            continue
        if float(cv2.cvtColor(patch, cv2.COLOR_BGR2HSV)[:, :, 2].mean()) >= tpl_v * dim_ratio:
            return True
    return False


# ---------- 粘连车块切分（腐蚀找核 + 分水岭按标记划分） ----------
# 第12关这种密集关卡里，相邻车的车漆会连成一大块（实测 520x676 / 面积 11 万，
# 里面十几辆车）。旧代码用「尺寸或面积超限就整块丢掉」处理，那些车最后全靠
# cars_from_arrows 按箭头位置补，车框是编的 125x125，点上去很容易点到旁边的车。
# 现在改成切开：
#   ① 每辆车都有且只有一枚白箭头，箭头中心就在车顶正中，是最可靠的种子；
#   ② 没有箭头的车（箭头被遮挡/漏检）用「由小到大腐蚀直到断开」得到的核补种子。
# 切分本身是以「到最近种子的距离」为高程的分水岭划分——两枚箭头的分界线正好
# 落在它们的中垂线上，也就是两车车漆的接触缝，不会像 1px 射线那样穿针。
# 一辆车能有多大：实测最长的「巴士」车漆面积约 2 万（第12关 203x118 / 20230）。
# 只有明显超过这个数（24000）才认为这一块里还塞着第二辆没箭头的车。
SPLIT_CAR_AREA = 24000.0
SPLIT_MIN_AREA = 900      # 切出来区域的最小学车漆面积


def _fill_holes(mask):
    """填充被车漆完全包围的孔洞（白箭头、黑描边），让切分不被空心干扰。

    必须先在四周补一圈 0 再从角上泛洪：车块可能正好贴着裁剪框边缘，直接拿
    (0,0) 泛洪会把整块车漆当背景填掉（实测切出来的区域全是歪的）。
    """
    m = np.pad(mask, 1, mode="constant", constant_values=0)
    ff = m.copy()
    cv2.floodFill(ff, np.zeros((m.shape[0] + 2, m.shape[1] + 2), np.uint8), (0, 0), 2)
    holes = (ff != 2) & (m == 0)
    out = mask.copy()
    out[holes[1:-1, 1:-1]] = 1
    return out


def _erosion_cores(mask, max_k=41, min_area=120):
    """由小到大腐蚀掩码，返回第一组能把这块车漆断开的「核」中心。

    单辆车腐蚀只会越缩越小（始终一个核）；两辆车粘在一起，腐蚀到超过它们
    相接宽度的一半才会断成两个核。一直没断开（返回空）就说明这块里两辆车是
    沿长边整体贴死的，得改用距离变换找核。
    """
    last = []
    for k in range(9, max_k + 1, 2):
        er = cv2.erode(mask, np.ones((k, k), np.uint8))
        n, lab, stats, cents = cv2.connectedComponentsWithStats(er)
        cores = [(float(cents[i][0]), float(cents[i][1]))
                 for i in range(1, n) if stats[i][4] >= min_area]
        if len(cores) >= 2:
            return cores
        last = cores
    return []


def _dist_peaks(mask, min_val=15.0, r=22):
    """距离变换的局部极大核：车漆块的「最厚处」也就是每辆车的车身中心。

    腐蚀分不开的整片车漆（两车沿长边贴死）用这一招：并集的距离变换里每辆车
    各有一个极大，中间隔着鞍部。长条车身的极大是一段平台，平台整体算一个核，
    所以不会把一辆长车劈成两半。
    """
    dist = cv2.distanceTransform(mask, cv2.DIST_L2, 5)
    peak = ((dist >= cv2.dilate(dist, np.ones((2*r+1, 2*r+1), np.uint8)) - 1.0)
            & (dist >= min_val)).astype(np.uint8)
    if not peak.any():
        return []
    n, lab, stats, cents = cv2.connectedComponentsWithStats(peak)
    return [(float(cents[i][0]), float(cents[i][1])) for i in range(1, n)]


def _extra_seeds(region):
    """给「还是太大」的区域补种子：先腐蚀找核，腐蚀分不开再用距离变换极值。"""
    filled = _fill_holes(region)
    cores = _erosion_cores(filled)
    if len(cores) >= 2:
        return cores
    return _dist_peaks(filled)


def _split_by_seeds(mask, seeds):
    """以种子为标记把车漆分开（高程取「到最近种子的距离」的分水岭）。

    每辆车只有一枚箭头且位于车顶中央，所以相邻两车的分界线会落在两枚箭头的
    中垂线上，也就是它们车漆的接触缝；比按整车外接框硬切准得多。
    不做半径截断：车漆像素一律归最近的那枚箭头，这样不会留下「谁都没要」的
    碎片被当成一辆幽灵车。
    返回 [region_mask, ...]，每个 region 是 uint8 0/1 图。
    """
    ys, xs = np.where(mask > 0)
    if ys.size == 0 or not seeds:
        return []
    pts = np.column_stack([xs, ys]).astype(np.float32)
    sd = np.asarray(seeds, np.float32)
    if len(sd) > 1:
        d = np.linalg.norm(pts[:, None, :] - sd[None, :, :], axis=2)
    else:
        d = np.linalg.norm(pts - sd[0], axis=1)[:, None]
    owner = d.argmin(1)
    out = []
    for k in range(len(sd)):
        sel = owner == k
        if int(sel.sum()) < SPLIT_MIN_AREA:
            continue
        reg = np.zeros(mask.shape, np.uint8)
        reg[pts[sel, 1].astype(int), pts[sel, 0].astype(int)] = 1
        out.append(reg)
    return out


def _blob_seeds(comp, seeds, max_gap=32.0):
    """筛出真正落在这块车漆里的箭头（局部坐标），返回 [(x, y), ...]。

    箭头中心在车漆的「洞」里，不能用「有没有被填进 filled」判断归属：箭头白块
    有时会和车身侧面的白色高光连成一片、一路连到背景，洞就填不上，这枚箭头会
    被误判成「不属于这块」——实测第12关两块两车粘连因此没被切开。改成量
    「箭头中心到本块车漆的最近距离」：车漆就在箭头描边外侧两三像素，这个距离
    稳定在 20 上下；别的车上的箭头至少隔着一个车身。
    """
    filled = _fill_holes(comp)
    gap = cv2.distanceTransform((filled == 0).astype(np.uint8), cv2.DIST_L2, 5)
    h, w = filled.shape
    return [(float(x), float(y)) for x, y in seeds
            if 0 <= int(y) < h and 0 <= int(x) < w and gap[int(y), int(x)] <= max_gap]


def _split_blob(comp, seeds, rounds=3):
    """把一个粘连块切成一车一块，返回 [(region_mask, 种子位置 or None), ...]。

    主切分只认箭头：每辆车只有一枚箭头，箭头数就是车数，切出来的块天然一车
    一块。只有某块车漆明显超过一辆车（说明里面还塞着一辆箭头没检出的车）时，
    才对这块「腐蚀找核 → 还分不开就取距离变换极值」补种子重切，最多 rounds 轮。
    """
    filled = _fill_holes(comp)
    h, w = filled.shape
    seeds = [(float(x), float(y)) for x, y in _blob_seeds(comp, seeds)]
    if not seeds:
        return []
    regions = []
    for _ in range(rounds):
        regions = _split_by_seeds(filled, seeds)
        extra = []
        for reg in regions:
            if int(reg.sum()) <= SPLIT_CAR_AREA:
                continue
            for cx, cy in _extra_seeds(reg):
                if all((cx - sx) ** 2 + (cy - sy) ** 2 > 32 ** 2 for sx, sy in seeds):
                    extra.append((cx, cy))
        if not extra:
            break
        seeds = seeds + extra
    # 回配：每块车漆认领落在它里面的那枚种子（种子在箭头中心=车身中心）
    out = []
    for reg in regions:
        ys, xs = np.where(reg > 0)
        if xs.size == 0:
            continue
        cx, cy = xs.mean(), ys.mean()
        inside = [(sx, sy) for sx, sy in seeds
                  if 0 <= int(sy) < h and 0 <= int(sx) < w and reg[int(sy), int(sx)] > 0]
        inside.sort(key=lambda s: (s[0] - cx) ** 2 + (s[1] - cy) ** 2)
        out.append((reg, inside[0] if inside else None))
    return out


def _spans(ys, xs):
    """车漆在 4 条典型轴上的长宽（像素），键是轴的角度。

    车身方向只会是 8 个方向之一，投影到对应轴上的跨度就是这辆车的真实长/宽；
    比直接用 minAreaRect 稳——2.5D 渲染下车身光斑的长轴比箭头方向偏 13°，
    OBB 会把这个偏角算进长宽。
    """
    out = {}
    for deg in SPAN_AXES:
        th = np.radians(deg)
        ux, uy = np.cos(th), np.sin(th)
        along = xs * ux + ys * uy
        cross = -xs * uy + ys * ux
        out[deg] = (float(np.ptp(along)) + 2.0, float(np.ptp(cross)) + 2.0)
    return out


def _region_to_car(region, ox, oy, hsv_patch):
    """把一块车漆区域变成车辆字典；面积太小或判不出颜色就返回 None。

    region 是局部掩码，hsv_patch 必须是与它同尺寸的 HSV 裁剪块——传整块棋盘
    的 HSV 会按局部坐标取到棋盘左上角，颜色全被判成背景蓝。
    """
    ys, xs = np.where(region > 0)
    if xs.size < SPLIT_MIN_AREA:
        return None
    color = classify_region(hsv_patch[ys, xs])
    if color is None:
        return None
    obb = None
    if xs.size >= 200:
        (rcx, rcy), (rw, rh), rang = cv2.minAreaRect(
            np.column_stack([xs, ys]).astype(np.float32))
        if rw >= rh:
            L, W, la = rw, rh, rang % 180
        else:
            L, W, la = rh, rw, (rang + 90) % 180
        obb = {"cx": float(rcx) + ox, "cy": float(rcy) + oy,
               "L": float(L), "W": float(W), "angle": float(la)}
    return {
        "x": int(xs.mean()) + ox, "y": int(ys.mean()) + oy,
        "bx": int(xs.min()) + ox, "by": int(ys.min()) + oy,
        "bw": int(xs.max() - xs.min() + 1), "bh": int(ys.max() - ys.min() + 1),
        "color": color, "area": int(xs.size), "obb": obb,
        "spans": _spans(ys, xs),
    }


def detect_cars(img, hsv=None, arrows=None):
    """连通域找车漆块，颜色统一交给 classify_region；粘连块按箭头种子切开。

    不再逐颜色分掩码：那些固定 hue 区间之间有空洞，紫色/淡紫/荧光绿会被
    整类漏掉。现在先用一个覆盖全部车漆的掩码（高饱和 + 低饱和车辆专用阈值）
    找连通域，再对每块取中位色分类。低饱和车辆随后还会用箭头锚点补检。
    """
    x0, y0, x1, y1 = _region_px(img, BOARD)
    if hsv is None:
        hsv = cv2.cvtColor(img, cv2.COLOR_BGR2HSV)
    hsv = hsv[y0:y1, x0:x1]
    hue, sat, val = hsv[:, :, 0], hsv[:, :, 1], hsv[:, :, 2]
    # 连通域只找高饱和车漆。低饱和车辆（银灰/淡紫）与棋盘背景 HSV 很接近，
    # 混进掩码会把整块棋盘连成一个巨组件；这类车统一由后面的箭头锚点补检。
    hi = (sat > 70) & (val > 90)
    m = hi.astype(np.uint8)
    # 棋盘那圈白色虚线边框在这套阈值下是 S≈94/V≈206 的淡紫，会被算进掩码，
    # 一路把贴边的车串成一整圈（第12关实测 1071x983 的巨块就是它）。贴边裁掉。
    sx = img.shape[1] / 1080.0
    margin = max(5, int(round(8 * sx)))
    m[:margin, :] = 0
    m[-margin:, :] = 0
    m[:, :margin] = 0
    m[:, -margin:] = 0
    seed_pts = [(a["x"] - x0, a["y"] - y0) for a in (arrows or [])]
    n, lab, stats, cents = cv2.connectedComponentsWithStats(m)
    cars = []
    seen = set()
    for i in range(1, n):
        xx, yy, ww, hh, area = stats[i]
        if area < 1500 or ww < 38 or hh < 38:
            continue
        comp = (lab[yy:yy + hh, xx:xx + ww] == i).astype(np.uint8)
        local = [(px_ - xx, py_ - yy) for px_, py_ in seed_pts
                 if 0 <= px_ - xx < ww and 0 <= py_ - yy < hh]
        seeds = _blob_seeds(comp, local)
        if len(seeds) >= 2:
            # 粘连块：块里有几枚箭头就是几辆车，按箭头种子切开逐块建车。
            # 注意不能只看块的大小——第12关有两辆小车粘在一起的块只有
            # 138x154 / 面积 13901，比一辆大巴士还小，按尺寸根本判不出来。
            for reg, seed in _split_blob(comp, seeds):
                car = _region_to_car(reg, xx + x0, yy + y0,
                                     hsv[yy:yy + hh, xx:xx + ww])
                if car is None:
                    continue
                # 箭头就在车顶正中，比车漆质心更接近真实车身中心（车漆有 3D
                # 侧面，质心会往外偏十几像素）；能对上箭头就用车心=箭头中心。
                if seed is not None:
                    car["x"] = int(seed[0]) + xx + x0
                    car["y"] = int(seed[1]) + yy + y0
                elif car["area"] < 6000:
                    # 没有箭头、又小又扁的一块：是切分剩下的边角碎片，不是车
                    continue
                key = (car["x"] // 20, car["y"] // 20)
                if key in seen:
                    continue
                seen.add(key)
                car["split"] = True
                cars.append(car)
            continue
        car = _region_to_car(comp, xx + x0, yy + y0, hsv[yy:yy + hh, xx:xx + ww])
        if car is None:
            continue
        key = (car["x"] // 20, car["y"] // 20)
        if key in seen:
            continue
        seen.add(key)
        cars.append(car)
    return cars


# 箭头白块的宽高比分界。手绘箭头是「三角头 + 矩形杆」，minAreaRect 的主轴角
# 会被三角头带偏 10~22°：水平箭头实测 la 能到 158.2（偏 21.8°），竖直箭头到
# 101.6（偏 11.6°）。旧代码只按 la 偏离正交轴 10° 就判斜向，这些横/竖箭头全
# 被误标成 up-right，行车线跟着歪。改成用宽高比先定轴：
#   水平箭头 47x23~74x29 -> ar 2.0~3.14
#   竖直箭头 22x55~27x54 -> ar 0.38~0.52
#   斜箭头   37x30~52x40 -> ar 0.65~1.30（第11关整关斜停，就是 1.19~1.30）
# 中间那段只能留给斜向，所以阈值取 1.45 / 0.69，两边都留足余量。
AXIS_AR_HI = 1.45
AXIS_AR_LO = 0.69


def _span_diff(t, n):
    """沿轴 t 把白块切成头/尾两半，量它们横向展布 n 的差。

    三角头那半明显比矩形杆宽（水平箭头实测 22 vs 8，竖直 26 vs 9），所以
    差值既说明「这确实是箭头形状」，也给出三角头在哪一半（定 sign）。
    """
    mid = (float(t.min()) + float(t.max())) / 2.0
    lo, hi = n[t < mid], n[t >= mid]
    slo = float(np.ptp(lo)) if lo.size else 0.0
    shi = float(np.ptp(hi)) if hi.size else 0.0
    return abs(shi - slo), (1 if shi > slo else -1)


def _axis_dir(w, h, xs, ys, angle_deg):
    """箭头朝向：宽高比定轴（横/竖/斜），三角头重心定正负方向。

    返回 (方向名, 单位向量, 主轴角)。斜向只能靠 minAreaRect 角度：这类车整关
    斜停，白块近似方块（ar≈1.2），没有可借的横竖比；正交轴方向则一律锁死到
    0/90，不再用被三角头带偏的 la。
    """
    xs = np.asarray(xs, np.float64)
    ys = np.asarray(ys, np.float64)
    ar = float(w) / float(h)
    if ar >= AXIS_AR_HI:
        th, kind = 0.0, "H"
    elif ar <= AXIS_AR_LO:
        th, kind = float(np.pi / 2), "V"
    else:
        th, kind = float(np.radians(angle_deg)), "D"

    ct, st = float(np.cos(th)), float(np.sin(th))
    t = xs * ct + ys * st          # 沿轴坐标
    nrm = -xs * st + ys * ct       # 垂直轴坐标
    _, sign = _span_diff(t, nrm)
    ux, uy = ct * sign, st * sign

    if kind == "H":
        name = "right" if ux > 0 else "left"
    elif kind == "V":
        name = "down" if uy > 0 else "up"
    else:
        # 斜向保留旧的 8 方向判定（DIR_VEC 的斜向是 26.565°/153.435°）
        name, _ = _axis_dir_legacy(float(np.degrees(th)) % 180.0, sign)
    return name, (float(ux), float(uy)), float(np.degrees(th)) % 180.0


def _axis_dir_legacy(angle_deg, sign):
    """斜箭头专用：按 minAreaRect 角度归到 8 方向。"""
    th = np.radians(angle_deg)
    ux, uy = np.cos(th) * sign, np.sin(th) * sign
    dx, dy = ux, uy
    ax, ay = abs(dx), abs(dy)
    if ax >= ay:
        name = "right" if dx > 0 else "left"
    else:
        name = "down" if dy > 0 else "up"
    dev = min(abs(angle_deg - 0), abs(angle_deg - 90), abs(angle_deg - 180))
    if dev > 10:
        v = "right" if dx > 0 else "left"
        h = "down" if dy > 0 else "up"
        name = h + "-" + v
        if name not in DIR_VEC:
            name = v if ax >= ay else h
    return name, (float(dx), float(dy))


def detect_arrows(img, hsv=None):
    """全图检测白色箭头，返回中心、8 方向名、单位向量、主轴角度。

    棋盘四周那圈白色虚线（含四角的圆弧角标）也是高亮白块，会把角标当成
    箭头补出「幽灵车」（实测棋盘改成真实边界后，四个角各多出一辆 blue 车）。
    真箭头都长在车顶，离棋盘边界至少 40px，所以离边界不到 25px 的白块一律
    不算箭头。
    """
    if hsv is None:
        hsv = cv2.cvtColor(img, cv2.COLOR_BGR2HSV)
    white = ((hsv[:, :, 2] > 235) & (hsv[:, :, 1] < 50)).astype(np.uint8)
    x0, y0, x1, y1 = _region_px(img, BOARD)
    sx, sy = img.shape[1] / 1080.0, img.shape[0] / 2400.0
    margin_x, margin_y = int(25 * sx), int(25 * sy)
    m = cv2.morphologyEx(white[y0:y1, x0:x1], cv2.MORPH_CLOSE,
                         np.ones((3, 3), np.uint8))
    n, lab, stats, cents = cv2.connectedComponentsWithStats(m)
    arrows = []
    for i in range(1, n):
        x, y, w, h, area = stats[i]
        if not (200 < area < 2500 and 15 < w < 110 and 10 < h < 110):
            continue
        cx, cy = cents[i]
        if (cx < margin_x or cx > (x1 - x0) - margin_x or
                cy < margin_y or cy > (y1 - y0) - margin_y):
            continue
        ys, xs = np.where(lab == i)
        pts = np.column_stack([xs, ys]).astype(np.float32)
        (rcx, rcy), (rw, rh), rang = cv2.minAreaRect(pts)
        la = (rang if rw >= rh else rang + 90) % 180
        name, vec, la = _axis_dir(w, h, xs, ys, la)
        bg, paint = _ring_stats(hsv[y0:y1, x0:x1], lab, i, x, y, w, h)
        arrows.append({"x": float(cents[i][0]) + x0, "y": float(cents[i][1]) + y0,
                       "dir": name, "vec": vec, "axis": round(la, 2),
                       "w": int(w), "h": int(h),
                       "bg": bg, "paint": paint})
    return arrows


def _ring_stats(hsv, lab, idx, x, y, w, h):
    """箭头四周一圈的统计：露出棋盘底色的比例 + 环带主色（这枚箭头长在谁身上）。

    bg：真箭头嵌在车顶、四周都是车漆，这个值接近 0；车头白色饰板/尾翼贴着
    车身外轮廓，周围会露出大片浅蓝底色（实测 0.37）。

    paint：环带里非底色像素的中位色。用来确认箭头确实长在这辆车自己的车漆
    上——斜停布局里相邻两车的框会重叠十几像素，邻居的箭头完全可能落进本框，
    只靠「在框内 + bg 小」会把它抢过来，方向就会整体反过来。
    """
    pad = 12
    ly0, ly1 = max(0, y - pad), min(lab.shape[0], y + h + pad)
    lx0, lx1 = max(0, x - pad), min(lab.shape[1], x + w + pad)
    blob = (lab[ly0:ly1, lx0:lx1] == idx).astype(np.uint8)
    if not blob.any():
        return 0.0, None
    ring = (cv2.dilate(blob, np.ones((13, 13), np.uint8)) -
            cv2.dilate(blob, np.ones((5, 5), np.uint8)))
    total = int(ring.sum())
    if total <= 0:
        return 0.0, None
    patch = hsv[ly0:ly1, lx0:lx1]
    hh = patch[:, :, 0].astype(np.int16)
    ss, vv = patch[:, :, 1], patch[:, :, 2]
    # 底色 = 棋盘那层浅蓝（V≈220）。V 必须 >=205：淡紫车漆同色相但 V≈190，
    # 阈值不放高就会把淡紫车身当成底色，误杀淡紫车的箭头。
    bg = ((hh >= 105) & (hh <= 126) & (ss >= 45) & (ss <= 95) & (vv >= 205))
    on_ring = ring > 0
    ratio = round(float((bg & on_ring).sum()) / total, 3)
    # 环带车漆：非底色、够亮够饱和（箭头黑色描边不算）
    sel = on_ring & (~bg) & (ss > 70) & (vv > 90)
    paint = classify_hsv(*np.median(patch[sel], axis=0)) if sel.sum() >= 20 else None
    return ratio, paint


def _angle_dist(a, b):
    d = abs((float(a) - float(b)) % 180.0)
    return min(d, 180.0 - d)


def tilt_info(arrows, tol=TILT_TOL_DEG):
    tilted = [a for a in arrows
              if a.get("dir") in DIAG_DIRS
              and any(_angle_dist(a.get("axis", 0.0), t) <= tol
                      for t in TILT_AXES_DEG)]
    return {
        "tilted": bool(tilted),
        "count": len(tilted),
        "axes": sorted({round(float(a["axis"]), 1) for a in tilted}),
        "dirs": sorted({a["dir"] for a in tilted}),
    }


def _pair_score(car, a, pad=18):
    """「这辆车的箭头恰好是这枚白块」的置信度，越小越可信。

    依次比较：
      1. 白块中心是否严格落在车框内（斜停时相邻车框会重叠十几像素，只用
         外扩框会把邻居的箭头算进来）；
      2. 白块四周的车漆颜色是否与这辆车同色（邻居箭头长在邻居的车漆上）；
      3. 露出棋盘底色的比例（饰板/尾翼 >0.30，真箭头≈0）；
      4. 到车框中心的距离，只作最后的天平。
    """
    bx0, by0 = car["bx"], car["by"]
    bx1, by1 = bx0 + car["bw"], by0 + car["bh"]
    ax, ay = a["x"], a["y"]
    if not (bx0-pad <= ax <= bx1+pad and by0-pad <= ay <= by1+pad):
        return None
    strict = 0 if (bx0 <= ax <= bx1 and by0 <= ay <= by1) else 1
    paint = a.get("paint")
    color_bad = 0 if (paint is None or paint == car["color"]) else 1
    d = (ax - (bx0+bx1)/2.0)**2 + (ay - (by0+by1)/2.0)**2
    return (strict, color_bad, round(a.get("bg", 0.0), 2), d)


def merge_overlapping_cars(cars):
    """把同色且 bbox 高度重叠的碎块并回一辆车。

    车顶那个巨大的白色方向箭头会把车漆切成「车顶小块 + 车身大块」。小块
    往往分不到箭头、靠启发式判成反方向，正好压在真车车头上把整辆车堵死：
    第13关最左粉车被切成 (161,1686) 67x54「向下」和 (179,1727) 69x143
    「向上」，两块 bbox 重叠 56%，互相判成对方的 blocker。
    只合同色、交叠面积超过小块 40% 的块，避免把并排相邻的同色车误并。
    """
    out = []
    used = [False] * len(cars)
    for i, c in enumerate(cars):
        if used[i]:
            continue
        group = [c]
        used[i] = True
        for j in range(i + 1, len(cars)):
            d = cars[j]
            if used[j] or d["color"] != c["color"]:
                continue
            ix = min(c["bx"] + c["bw"], d["bx"] + d["bw"]) - max(c["bx"], d["bx"])
            iy = min(c["by"] + c["bh"], d["by"] + d["bh"]) - max(c["by"], d["by"])
            if ix <= 8 or iy <= 8:
                continue
            # 还得看中心距：第13关两辆上下叠放的蓝巴士 bbox 也重叠 52%，
            # 但箭头中心相距 72px，是两辆独立的车，不能并。
            if (c["x"] - d["x"])**2 + (c["y"] - d["y"])**2 > 55**2:
                continue
            small = min(c["bw"] * c["bh"], d["bw"] * d["bh"])
            if ix * iy < 0.40 * small:
                continue
            group.append(d)
            used[j] = True
        if len(group) == 1:
            out.append(c)
            continue
        main = max(group, key=lambda x: x["area"])
        m = dict(main)
        bx = min(g["bx"] for g in group)
        by = min(g["by"] for g in group)
        x1 = max(g["bx"] + g["bw"] for g in group)
        y1 = max(g["by"] + g["bh"] for g in group)
        m["bx"], m["by"] = int(bx), int(by)
        m["bw"], m["bh"] = int(x1 - bx), int(y1 - by)
        m["area"] = sum(g["area"] for g in group)
        out.append(m)
    return out


def assign_arrows(cars, arrows):
    """车 ←→ 箭头一对一匹配，返回 (每辆车的箭头下标 or None, 已用下标集合)。

    之前的做法是「每辆车各自在 (车框+18px) 里挑一个最像箭头的白块」，问题是
    同一个白块能被两辆车同时挑走（实测第11关有 5 辆车抢到邻居的箭头，方向
    从 up-right 整个反成 up-left，行车线画到了相反方向）。这里改成全局贪心：
    所有(车,箭头)对按置信度排序，先到先得、一枚箭头只归一辆车。
    """
    pairs = []
    for ci, c in enumerate(cars):
        for ai, a in enumerate(arrows):
            s = _pair_score(c, a)
            if s is not None:
                pairs.append((s, ci, ai))
    pairs.sort()
    owner, used = {}, set()
    for _, ci, ai in pairs:
        if ci in owner or ai in used:
            continue
        owner[ci] = ai
        used.add(ai)
    return owner, used


def detect_direction(car, img, arrows=None, hsv=None):
    """单辆车的朝向：框里有箭头就用箭头，没有则退回「白块偏在哪半边」的启发式。

    注意：analyze 里用的是 assign_arrows 的全图一对一指派，不会走这条按车
    逐个挑箭头的路径（那样两辆车会抢到同一枚箭头，方向整体反过来）。
    """
    if arrows:
        cand = [(s, a) for a in arrows for s in [_pair_score(car, a)] if s is not None]
        if cand:
            cand.sort(key=lambda t: t[0])
            a = cand[0][1]
            car["vec"] = a.get("vec", DIR_VEC.get(a["dir"], (0.0, -1.0)))
            car["axis"] = a.get("axis", 0.0)
            return a["dir"], 0.0
    bx, by, bw, bh = car["bx"], car["by"], car["bw"], car["bh"]
    if hsv is None:
        hsv = cv2.cvtColor(img, cv2.COLOR_BGR2HSV)
    roi = hsv[by:by+bh, bx:bx+bw]
    white = ((hsv[:, :, 1] < 60) & (hsv[:, :, 2] > 235)).astype(np.uint8)
    if bw >= bh:
        proj = white.sum(axis=0); mid = bw/2.0
        ws = proj[2:bw-2]; xs = np.arange(2, bw-2)
        c = float((xs*ws).sum()/ws.sum()) if ws.sum() else mid
        d = "right" if c >= mid else "left"
    else:
        proj = white.sum(axis=1); mid = bh/2.0
        ws = proj[2:bh-2]; ys = np.arange(2, bh-2)
        c = float((ys*ws).sum()/ws.sum()) if ws.sum() else mid
        d = "down" if c >= mid else "up"
    car["vec"] = DIR_VEC[d]
    car["axis"] = 0.0 if d in ("left", "right") else 90.0
    return d, round(c, 1)


def cars_from_arrows(img, arrows, existing, hsv=None):
    """用未被任何车辆占用的白箭头补建车辆。

    每辆车车身上都有一个白色方向箭头；颜色连通域对相邻/低饱和车辆容易
    漏检或粘连，箭头是最可靠的锚点。这里只为「没被认领」的箭头补车，
    颜色用箭头周围一小块车漆的中位色判定。
    """
    if hsv is None:
        hsv = cv2.cvtColor(img, cv2.COLOR_BGR2HSV)
    out = []
    h_img, w_img = hsv.shape[:2]
    for a in arrows:
        x, y = int(a["x"]), int(a["y"])
        d2 = [(x - c["x"])**2 + (y - c["y"])**2 for c in list(existing) + out]
        if any(v < 50**2 for v in d2):
            continue
        # 车头白色饰板/尾翼也是白色块，会被当成箭头补出一辆"phantom 车"。
        # 判据从「必须落在框内」放宽到「贴着框 26px 内」：饰板常伸出框外一点
        # （实测第13关 6 枚假箭头离最近车框只有 5~17px），只认 inbox 会漏掉。
        # 真箭头属于另一辆漏检车时与最近车框之间留有车身间隙，不会被误杀。
        def _box_dist(c):
            dx = max(c["bx"] - x, 0, x - c["bx"] - c["bw"])
            dy = max(c["by"] - y, 0, y - c["by"] - c["bh"])
            return (dx * dx + dy * dy) ** 0.5
        near_c = min((c for c in list(existing) + out),
                     key=lambda c: _box_dist(c), default=None)
        near = _box_dist(near_c) if near_c else 1e9
        # 只过滤「贴着某辆已识别车、且环带车漆同色」的白块——那是该车的白饰板。
        # 淡紫/银灰车的真箭头常伸出车漆外（bg 高达 0.6，bg 判据对它们失效），
        # 但 paint 仍是自己的颜色，与旁边那辆不同色，必须保留，否则整辆车漏检、
        # 挡在它前面的车反而被判可开出（实测第13关蓝巴士净空 239px）。
        if near_c is not None and a.get("paint") == near_c["color"]:
            if near <= 26 or (near <= 40 and a.get("bg", 0.0) > 0.30):
                continue
        # 离所有车框都远、四周露出棋盘底色的白块多半是饰板/角标。第11关
        # (174,1241) 那枚 bg=0.37/near=86 的假箭头被补成一辆车，横在棕色车
        # 前面。但淡紫/淡蓝车的真箭头四周全是棋盘底色，bg 能到 0.6 以上且
        # 离别的车框也远（第13关 (583,1716) bg=0.628/near=69）——bg>0.55
        # 的一律保留，否则整辆车漏检、它前面的车反而被判可开出。
        if near > 40 and 0.30 < a.get("bg", 0.0) <= 0.55:
            continue
        r = 26
        patch = hsv[max(0, y-r):min(h_img, y+r+1),
                    max(0, x-r):min(w_img, x+r+1)].reshape(-1, 3)
        color = classify_region(patch)
        if color is None:
            continue
        d = a.get("dir", "up")
        vec = a.get("vec", DIR_VEC.get(d, (0.0, -1.0)))
        if d in ("up", "down"):
            bw, bh = 78, 150
        elif d in ("left", "right"):
            bw, bh = 150, 78
        else:
            bw, bh = 125, 125
        out.append({
            "x": x, "y": y,
            "bx": x - bw // 2, "by": y - bh // 2,
            "bw": bw, "bh": bh,
            "color": color, "area": bw * bh, "obb": None,
            "dir": d, "vec": vec, "axis": a.get("axis", 0.0),
            "from_arrow": True,
        })
    return out


def _obb_of(car):
    o = car.get("obb")
    if o:
        return o["cx"], o["cy"], o["L"], o["W"], o["angle"]
    return (car["bx"] + car["bw"]/2.0, car["by"] + car["bh"]/2.0,
            max(car["bw"], car["bh"]), min(car["bw"], car["bh"]), 0.0)


def pick_tap_point(car, hsv_img):
    """在车身内选一个落在实心车漆上的可点击点（支持斜向车）。"""
    cx, cy = int(car["x"]), int(car["y"])
    bx, by, bw, bh = car["bx"], car["by"], car["bw"], car["bh"]
    my_hue = CAR_HUE.get(car["color"], 0)
    ux, uy = car.get("vec", (0.0, -1.0))
    short = max(10, min(bw, bh) // 5)
    cand = [(cx, cy)]
    for k in (0.5, 1.0):
        cand.append((int(cx - ux*short*k), int(cy - uy*short*k)))
        cand.append((int(cx + uy*short*k), int(cy + ux*short*k)))
        cand.append((int(cx - uy*short*k), int(cy - ux*short*k)))
    h, w = hsv_img.shape[:2]
    for x, y in cand:
        if not (0 <= x < w and 0 <= y < h):
            continue
        if not (bx <= x <= bx+bw and by <= y <= by+bh):
            continue
        hh, ss, vv = hsv_img[y, x]
        dh = min(abs(int(hh)-my_hue), 180-abs(int(hh)-my_hue))
        if ss > 70 and vv > 130 and dh <= 22:
            return x, y
    return cx, cy


# ---------- 可开出判定（沿箭头方向扫掠到棋盘边界） ----------
# 车辆逻辑尺寸按 1080x2400 基准标定。旧实现拿 minAreaRect 的 OBB 当车轴，但
# 2.5D 渲染下车身光斑长轴实测 39.4°，而箭头（= 行进方向）是 26.6°，相差 13°，
# 车道一开始就画歪；再加上车道宽度按整车宽、且不限距离地把接驳区已停的车也当
# 障碍，导致第11关 59 车只有 1 辆被判可开出。
CAR_LEN = 118.0
CAR_WID = 72.0
# 第12关有接近 200px 的长巴士，用固定 118 会把车头/车尾各漏掉 40px，车尾明明
# 压着另一辆车却判成「畅通」——实测 (59,1630) 那辆粉车就是这样被误判可开出。
# 所以车长用实测值，但只在明显长于标准车时才采用：斜停车身带 3D 侧面，实测
# 长度会虚高 10% 左右（第11关普通车 130 vs 真实 118），一律采用会改变已经和
# 目视校对过的第11关结论。宽度不做实测——实测宽度被侧面撑大得更多（72 的车
# 能测出 85），而 ±0.20 车宽这条射线的阈值正是按 72 标定的。
CAR_LEN_BUS = 155.0
SPAN_AXES = (0.0, 90.0, 26.565, 153.435)  # 8 方向对应的 4 条轴
# 每条射线相对车中心的侧向偏移（车宽倍数）。斜停布局里侧向邻居会侵入车头一个
# 角：只取中心射线会把"被切角"判成畅通，取满车宽又会把邻居判成挡路。实测
# ±0.20 车宽刚好把两类分开（第11关：1 辆 -> 4 辆，与肉眼核对一致）。
#
# 只有「仅中心射线」那一级必须去掉：一条 1px 的线能从两辆车之间几像素的缝里
# 穿过去，实测第11关有车因此被判能开出，其实车身（72px 宽）整整压着邻居。
# 现在最低要求两侧各留出 0.12 车宽（±8.6px）的净空，仍属于「挤过去」，
# 排序时排在 tier0 之后。
EXIT_RAY_TIERS = ((0.0, -0.20, 0.20), (0.0, -0.12, 0.12))


def _car_vec(car):
    """行进方向：优先用箭头实测的 vec（用户确认箭头方向即行进方向）。"""
    v = car.get("vec")
    if v is not None and len(v) >= 2:
        return float(v[0]), float(v[1])
    ux, uy = DIR_VEC.get(car.get("dir"), (0.0, -1.0))
    return float(ux), float(uy)


def _img_scale(shape):
    h, w = shape[:2]
    return ((w / 1080.0) + (h / 2400.0)) / 2.0


def _car_size(car, shape):
    """这辆车的逻辑长宽（像素）：普通车用标准尺寸，横平竖直的长巴士用实测车长。

    斜停的车不采用实测长度：2.5D 侧面会把实测长度撑大 10%，而且斜车的箭头
    偶尔会被判成相邻的 45° 方向，车一拉长，侧向射线就会蹭到旁边的车（实测
    第11关 (974,1821) 那辆青色长车因此被判成不可开出，实际它上方是空的）。
    """
    s = _img_scale(shape)
    sp = car.get("spans")
    if sp and car.get("dir") in ("up", "down", "left", "right"):
        ux, uy = _car_vec(car)
        deg = np.degrees(np.arctan2(uy, ux)) % 180.0
        axis = min(sp, key=lambda d: _angle_dist(d, deg))
        L = sp[axis][0] / s
        if L > CAR_LEN_BUS:
            return min(L, 250.0) * s, CAR_WID * s
    return CAR_LEN * s, CAR_WID * s


def _car_center(car):
    """车身中心：用车漆外接框中心，不用像素重心。

    颜色掩码只抓高饱和亮面（车顶），像素重心会被拉向亮面——实测横向最多偏
    13px、纵向最多偏 34px。射线一旦按重心出发，就从邻居车顶上方擦过去，把
    明明并排堵着的车判成「可开出」（实测第13关蓝巴士净空 446px，右边就是
    黄巴士）。外接框中心仍落在真实车身上，不受亮面偏移影响。
    """
    return (float(car["bx"]) + float(car["bw"]) / 2.0,
            float(car["by"]) + float(car["bh"]) / 2.0)


def car_footprint(car, shape, shrink=0.0):
    """按箭头方向摆一个矩形（尺寸取车漆实测）作为这辆车的逻辑足迹。"""
    ux, uy = _car_vec(car)
    px, py = -uy, ux
    L, W = _car_size(car, shape)
    hl = max(4.0, L / 2.0 - shrink)
    hw = max(4.0, W / 2.0 - shrink)
    cx, cy = _car_center(car)
    pts = []
    for sx, sy in ((1, 1), (1, -1), (-1, -1), (-1, 1)):
        pts.append([cx + sx*hl*ux + sy*hw*px, cy + sx*hl*uy + sy*hw*py])
    return np.array(pts, np.int32)


def detect_gray_obstacles(img, hsv=None):
    """灰色问号/炸弹车：不可送客，但必须占位。

    车辆连通域只收 sat>70 的高饱和车漆，这类车车身实测 S≈7~9、V≈120~145，
    整辆被漏掉；射线于是从它们身上穿过去，把被堵死的车判成可开出（实测第
    13 关红巴士净空 404px，正前方就是一辆问号车）。这里单独用低饱和中亮
    掩码找它们，只返回占位框，不加入可选车辆列表。
    """
    if hsv is None:
        hsv = cv2.cvtColor(img, cv2.COLOR_BGR2HSV)
    x0, y0, x1, y1 = _region_px(img, BOARD)
    sat, val = hsv[:, :, 1], hsv[:, :, 2]
    m = ((sat < 25) & (val > 80) & (val < 190)).astype(np.uint8)
    # 棋盘白虚线边框/棋盘外的浅灰地面也会落进这个范围，贴边裁掉。
    m[:y0 + 8, :] = 0
    m[y1 - 8:, :] = 0
    m[:, :x0 + 8] = 0
    m[:, x1 - 8:] = 0
    # 车顶白色问号把灰色块切成几片，闭运算补回整车。
    m = cv2.morphologyEx(m, cv2.MORPH_CLOSE, np.ones((7, 7), np.uint8))
    n, lab, stats, cents = cv2.connectedComponentsWithStats(m, 8)
    out = []
    for i in range(1, n):
        x, y, w, h, area = stats[i]
        if area < 1800 or area > 30000:
            continue
        if max(w, h) < 70 or min(w, h) < 32 or max(w, h) > 230:
            continue
        if w / float(h) > 3.5 or h / float(w) > 3.5:
            continue
        if area < 0.35 * w * h:
            continue
        cx, cy = float(cents[i][0]), float(cents[i][1])
        if not (x0 + 20 <= cx <= x1 - 20 and y0 + 20 <= cy <= y1 - 20):
            continue
        out.append({"bx": int(x), "by": int(y), "bw": int(w), "bh": int(h),
                    "x": cx, "y": cy, "area": int(area)})
    return out


def build_occupancy(cars, shape, obstacles=None):
    """把所有车的足迹画成标签图（像素值 = 车序号+1，0 表示空）。

    灰色障碍车用外接框占位：它们没有箭头，套车形足迹反而会因方向猜错漏挡。
    标签从 500 起，避开车辆序号，射线只要读到非 0 且非自身就算挡路。
    """
    h, w = shape[:2]
    occ = np.zeros((h, w), np.int32)
    for i, c in enumerate(cars):
        cv2.fillPoly(occ, [car_footprint(c, shape, shrink=3)], i + 1)
    for j, o in enumerate(obstacles or []):
        cv2.rectangle(occ, (o["bx"] - 2, o["by"] - 2),
                      (o["bx"] + o["bw"] + 2, o["by"] + o["bh"] + 2),
                      500 + j, -1)
    return occ


def _edge_dist(car, shape, off=0.0):
    """沿箭头方向从车中心到棋盘边界的距离。"""
    ux, uy = _car_vec(car)
    px, py = -uy, ux
    cx, cy = float(car["x"]) + px*off, float(car["y"]) + py*off
    x0, y0, x1, y1 = _box_px(shape, BOARD)
    cand = []
    if ux > 1e-6:
        cand.append((x1 - cx) / ux)
    if ux < -1e-6:
        cand.append((x0 - cx) / ux)
    if uy > 1e-6:
        cand.append((y1 - cy) / uy)
    if uy < -1e-6:
        cand.append((y0 - cy) / uy)
    return max(0.0, min(cand)) if cand else 0.0


def _ray_scan(car, idx, occ, shape, off):
    """单条射线：从车头扫到棋盘边界，返回 (畅通, 净空px, 挡路车序号)。"""
    ux, uy = _car_vec(car)
    px, py = -uy, ux
    ccx, ccy = _car_center(car)
    cx = ccx + px*off
    cy = ccy + py*off
    x0, y0, x1, y1 = _box_px(shape, BOARD)
    h, w = occ.shape[:2]
    d = _edge_dist(car, shape, off)
    # 从车头（不是车心）开始扫：长车的车头比标准车远，从车心扫会把压在车头
    # 前方的那辆车漏掉。
    t = _car_size(car, shape)[0] / 2.0
    while t < d:
        x, y = int(cx + ux*t), int(cy + uy*t)
        if not (x0 <= x < x1 and y0 <= y < y1):
            return True, t, None
        if 0 <= x < w and 0 <= y < h:
            v = int(occ[y, x])
            if v != 0 and v != idx + 1:
                return False, t, v - 1
        t += 5.0
    return True, d, None


def exit_scan(car, idx, occ, shape):
    """沿箭头方向扫到棋盘边界，判定这辆车能不能开出去。

    由严到宽依次尝试射线组（±0.20 车宽 -> ±0.12 -> 仅中心），返回
    (能否开出, 命中的层级, 净空 px, 挡路车序号)。层级 0 最可信，层级越大越像
    勉强挤过去，供上层排序时优先选层级小、净空大的车。
    """
    wid = _car_size(car, shape)[1]
    last = (False, len(EXIT_RAY_TIERS) - 1, 0.0, None)
    for tier, offs in enumerate(EXIT_RAY_TIERS):
        ok, clear, blocker = True, 1e9, None
        for off in offs:
            r_ok, r_clear, r_blocker = _ray_scan(car, idx, occ, shape, off*wid)
            if not r_ok:
                ok, clear, blocker = False, r_clear, r_blocker
                break
            clear = min(clear, r_clear)
        if ok:
            return True, tier, (0.0 if clear > 1e8 else clear), None
        # 记录最宽松一级的结论：连中心射线都撞，就是真的被挡死了
        last = (False, tier, clear, blocker)
    return last


def can_exit(car, cars, img_shape, docked=None, hsv=None, idx=None):
    """兼容旧调用：单辆车的可开出判定。

    docked/hsv 参数保留只为兼容；接驳区车停在棋盘上方且是"已经开出去"的车，
    扫掠又只到棋盘边界为止，所以它们天然不参与判定。
    """
    occ = build_occupancy(cars, img_shape)
    i = idx
    if i is None:
        i = next((k for k, o in enumerate(cars) if o is car), 0)
    return exit_scan(car, i, occ, img_shape)[0]


def detect_unlock_slots(img, template_path=None, threshold=0.8):
    """在接驳区匹配「看广告」播放图标，返回整枚解锁按钮的可点击中心。

    旧版用两枚按钮的大模板 unlock.png，当前 UI 下峰值只有 ~0.60，阈值 0.65
    会全部漏掉；播放图标是独立 UI 元素，峰值 0.98+，空槽位只有 ~0.16。
    """
    tpl = load_template(template_path, "unlock_icon.png")
    if tpl is None:
        return []
    x0, y0, x1, y1 = _region_px(img, DOCK)
    search = img[y0:y1, x0:x1]
    if tpl.shape[0] > search.shape[0] or tpl.shape[1] > search.shape[1]:
        return []
    res = cv2.matchTemplate(search, tpl, cv2.TM_CCOEFF_NORMED)
    sx, sy = img.shape[1] / 1080.0, img.shape[0] / 2400.0
    dx = int(round(UNLOCK_ICON_TO_BUTTON[0] * sx))
    dy = int(round(UNLOCK_ICON_TO_BUTTON[1] * sy))
    min_dist = max(30, int(round(70 * sx)))
    pts = []
    for y, x in zip(*np.where(res >= threshold)):
        px = int(x + tpl.shape[1] // 2 + x0) + dx
        py = int(y + tpl.shape[0] // 2 + y0) + dy
        if all((px - a) ** 2 + (py - b) ** 2 > min_dist ** 2 for a, b in pts):
            pts.append((px, py))
    return pts


def detect_docked_cars(img, hsv=None):
    """检测停在接驳位上的车，返回 bbox + 颜色列表。"""
    x0, y0, x1, y1 = _region_px(img, DOCK)
    if hsv is None:
        hsv = cv2.cvtColor(img, cv2.COLOR_BGR2HSV)
    hsv = hsv[y0:y1, x0:x1]
    # 接驳区背景本身是低饱和的 H≈119/V≈170，不能套棋盘那套低饱和车辆阈值，
    # 否则整行背景会连成一块。这里只认高饱和车漆（蓝/绿/红/黄等）。
    sat, val = hsv[:, :, 1], hsv[:, :, 2]
    m = ((sat > 90) & (val > 85)).astype(np.uint8)
    m = cv2.morphologyEx(m, cv2.MORPH_CLOSE,
                         cv2.getStructuringElement(cv2.MORPH_RECT, (9, 9)))
    n, lab, stats, cents = cv2.connectedComponentsWithStats(m)
    out = []
    for i in range(1, n):
        x, y, w, h, area = stats[i]
        if area < 1500 or w < 35 or h < 35 or w > 260 or h > 260:
            continue
        cx_abs = int(cents[i][0]) + x0
        if cx_abs < 160:      # 排除左侧 X2 倍数图标
            continue
        # 取连通域中位色判定颜色
        ys, xs = np.where(lab == i)
        if xs.size < 100:
            continue
        pixels = hsv[ys, xs]
        color = classify_region(pixels)
        if color is None:
            continue
        out.append({"bx": x + x0, "by": y + y0, "bw": w, "bh": h,
                    "x": int(cents[i][0]) + x0, "y": int(cents[i][1]) + y0,
                    "color": color, "area": int(area)})
    return out


def detect_dock_colors(img, hsv=None):
    """返回接驳区已有车辆的颜色集合（本游戏选车规则的核心依据）。"""
    cars = detect_docked_cars(img, hsv)
    # 银灰/淡紫也是合法车色，不能再当 unknown 排除（否则会重复点同色车）
    colors = sorted(set(c["color"] for c in cars))
    return {"colors": colors, "cars": cars}


def detect_empty_slots(img, template_path=None, threshold=0.72):
    """模板匹配接驳行里「空 P 位」数量，返回中心坐标列表。"""
    tpl = load_template(template_path, "p_slot.png")
    if tpl is None:
        return []
    x0, y0, x1, y1 = _region_px(img, DOCK)
    search = img[y0:y1, x0:x1]
    if tpl.shape[0] > search.shape[0] or tpl.shape[1] > search.shape[1]:
        return []
    res = cv2.matchTemplate(search, tpl, cv2.TM_CCOEFF_NORMED)
    locs = np.where(res >= threshold)
    pts = []
    for y, x in zip(*locs):
        px = int(x + tpl.shape[1] / 2 + x0)
        py = int(y + tpl.shape[0] / 2 + y0)
        if all((px-a)**2 + (py-b)**2 > 40**2 for a, b in pts):
            pts.append((px, py))
    return pts


def detect_end_dialog(img, template_path=None, threshold=0.75):
    """检测「挑战失败 / 挑战成功」结算弹窗的蓝色横幅，返回 True。"""
    tpl = load_template(template_path, "fail_banner.png")
    if tpl is None:
        return False
    res = cv2.matchTemplate(img, tpl, cv2.TM_CCOEFF_NORMED)
    return float(res.max()) >= threshold


def detect_unlock_confirm(img, template_path=None, threshold=0.72):
    """检测点「解锁」位后弹出的确认框中的蓝色「使用」按钮，返回中心坐标。

    该按钮是看广告解锁流程的必要一步；同时用于把「解锁确认框」与
    「助力礼包」弹窗区分开——两者右上角 × 的样式/位置几乎相同。
    """
    tpl = load_template(template_path, "use_button.png")
    if tpl is None:
        return None
    res = cv2.matchTemplate(img, tpl, cv2.TM_CCOEFF_NORMED)
    _, maxv, _, maxloc = cv2.minMaxLoc(res)
    if maxv < threshold:
        return None
    return (int(maxloc[0] + tpl.shape[1] / 2),
            int(maxloc[1] + tpl.shape[0] / 2))


def detect_revive_dialog(img, template_path=None, threshold=0.80):
    """检测「复活」弹窗（紫色标题横幅）。用户定稿：命中立即结束，不做任何操作。

    复活弹窗的 × 与助力礼包 × 几乎相同（模板匹配均 0.98+），极易误判成助力礼包
    而被点 × 关掉，必须用标题横幅单独识别并优先拦截。
    """
    tpl = load_template(template_path, "revive_banner.png")
    if tpl is None:
        return False
    res = cv2.matchTemplate(img, tpl, cv2.TM_CCOEFF_NORMED)
    return float(res.max()) >= threshold


_UNSET = object()


def detect_gift_popup(img, template_path=None, threshold=0.72, gray=None, gift_x=_UNSET):
    """检测「助力礼包」弹窗，返回右上角 × 的中心坐标；非弹窗返回 None。

    快速判据：弹窗遮罩使全图灰度均值从 ~159 降到 ~106；再用 × 模板精确匹配。
    关键：先排除「解锁确认框」与「复活弹窗」——它们的 × 与助力礼包 ×
    几乎一模一样，绝不能当助力礼包关掉。
    """
    if gift_x is not _UNSET:
        return gift_x
    if detect_unlock_confirm(img) is not None or detect_revive_dialog(img):
        return None
    if gray is None:
        gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
    if float(gray.mean()) > 140:
        return None
    tpl = load_template(template_path, "gift_x.png")
    if tpl is None:
        # 模板缺失时退化为「暗屏即弹窗」+ 固定相对坐标
        h, w = img.shape[:2]
        return (int(w * 0.855), int(h * 0.238))
    x0, y0, x1, y1 = _region_px(img, GIFT_X_SEARCH)
    search = img[y0:y1, x0:x1]
    if tpl.shape[0] > search.shape[0] or tpl.shape[1] > search.shape[1]:
        return None
    res = cv2.matchTemplate(search, tpl, cv2.TM_CCOEFF_NORMED)
    _, maxv, _, maxloc = cv2.minMaxLoc(res)
    if maxv < threshold:
        return None
    return (int(x0 + maxloc[0] + tpl.shape[1] / 2),
            int(y0 + maxloc[1] + tpl.shape[0] / 2))


def analyze(img, gift_x=_UNSET):
    # HSV 全图只转一次，之后所有检测共用；模板也由 load_template 缓存。
    hsv_full = cv2.cvtColor(img, cv2.COLOR_BGR2HSV)
    gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
    # 先找箭头：粘连车块要靠箭头中心做种子切分，所以箭头必须先于车块检测。
    arrows = detect_arrows(img, hsv_full)
    cars = detect_cars(img, hsv_full, arrows)
    # 车顶大白箭头会把一辆车切成上下两块，小块没箭头还会判成反方向堵住自己
    cars = merge_overlapping_cars(cars)
    # 箭头一对一指派：每辆车最多认领一枚箭头，避免两辆车抢同一枚（会把方向
    # 整个反过来，行车线跑到相反方向）。
    owner, used = assign_arrows(cars, arrows)
    for ci, c in enumerate(cars):
        ai = owner.get(ci)
        if ai is not None:
            a = arrows[ai]
            c["dir"] = a["dir"]
            c["vec"] = a.get("vec", DIR_VEC.get(a["dir"], (0.0, -1.0)))
            c["axis"] = a.get("axis", 0.0)
            c["arrow_off"] = 0.0
        else:
            # 框里没有可用箭头（低饱和车漏检、箭头被描边吃掉）：退回车框启发式
            c["dir"], c["arrow_off"] = detect_direction(c, img, None, hsv_full)
    # 颜色连通域漏掉的车（低饱和/粘连），用没被认领的箭头补回来
    extra = [a for i, a in enumerate(arrows) if i not in used]
    cars += cars_from_arrows(img, extra, cars, hsv_full)
    dock = detect_dock_colors(img, hsv_full)
    docked = dock["cars"]
    obstacles = detect_gray_obstacles(img, hsv_full)
    # 占位图只建一次，所有车共用；每辆车沿箭头方向扫到棋盘边界判定可开出。
    # 灰色问号车也要占位，否则射线会从它们身上穿过去。
    occ = build_occupancy(cars, img.shape, obstacles)
    dock_set = set(dock["colors"])
    for i, c in enumerate(cars):
        ok, tier, clear_px, blocker = exit_scan(c, i, occ, img.shape)
        c["can_exit"] = ok
        c["exit_tier"] = tier
        c["exit_clear"] = int(clear_px)
        c["exit_blocker"] = blocker
        # 几何上能开、但接驳区已有同色车：这类不该往接驳区送（会撞色占位）。
        c["dock_dup"] = c["color"] in dock_set
        c["tap"] = pick_tap_point(c, hsv_full)
    return {"cars": cars, "dock": dock, "obstacles": obstacles,
            "docked": docked, "empty_slots": detect_empty_slots(img),
            "gift_x": detect_gift_popup(img, gray=gray, gift_x=gift_x),
            "tilt": tilt_info(arrows), "arrows": len(arrows)}


def annotate(img, result, pick=None):
    vis = img.copy()
    for c in result["cars"]:
        col = DRAW.get(c["color"], (150, 150, 150))
        cv2.rectangle(vis, (c["bx"], c["by"]), (c["bx"]+c["bw"], c["by"]+c["bh"]), col, 2)
        label = DIR_ARROW.get(c["dir"], "?")
        cv2.putText(vis, label, (c["x"]-6, c["y"]+6), cv2.FONT_HERSHEY_SIMPLEX, 0.5, (0, 0, 0), 2)
        vec = c.get("vec")
        if vec:
            ex = int(c["x"] + vec[0]*22); ey = int(c["y"] + vec[1]*22)
            cv2.line(vis, (int(c["x"]), int(c["y"])), (ex, ey), (255, 0, 255), 2)
            cv2.circle(vis, (ex, ey), 3, (255, 0, 255), -1)
        # 可开出：绿圈 + 沿箭头画出净空；撞色的车改用橙色圈标 DUP，避免看错。
        if c.get("can_exit"):
            if c.get("dock_dup"):
                cv2.circle(vis, (c["x"], c["y"]), 44, (0, 165, 255), 4)
                cv2.putText(vis, "DUP", (c["x"]-20, c["y"]+6),
                            cv2.FONT_HERSHEY_SIMPLEX, 0.6, (0, 60, 130), 3)
                cv2.putText(vis, "DUP", (c["x"]-20, c["y"]+6),
                            cv2.FONT_HERSHEY_SIMPLEX, 0.6, (255, 255, 255), 1)
            else:
                cv2.circle(vis, (c["x"], c["y"]), 44, (60, 200, 60), 4)
                if vec and c.get("exit_clear"):
                    cl = c["exit_clear"]
                    cv2.line(vis, (c["x"], c["y"]),
                             (int(c["x"]+vec[0]*cl), int(c["y"]+vec[1]*cl)), (60, 200, 60), 2)
    # 灰色障碍车只占位不送客，用灰色虚框标出，方便核对射线为什么被挡。
    for o in result.get("obstacles", []):
        cv2.rectangle(vis, (o["bx"], o["by"]),
                      (o["bx"] + o["bw"], o["by"] + o["bh"]), (190, 190, 190), 2)
        cv2.putText(vis, "?", (o["bx"] + 4, o["by"] + 18),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.6, (190, 190, 190), 2)
    # 接驳区已有车颜色：大号文字 + 圈
    for d in result["dock"]["cars"]:
        col = DRAW.get(d["color"], (150, 150, 150))
        cv2.circle(vis, (d["x"], d["y"]), 22, col, 3)
        cv2.putText(vis, d["color"][:3].upper(), (d["x"]-22, d["y"]-28),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.6, col, 2)
    if pick:
        picks = pick if isinstance(pick, (list, tuple)) else [pick]
        for i, p in enumerate(picks, 1):
            cv2.rectangle(vis, (p["bx"]-4, p["by"]-4),
                          (p["bx"]+p["bw"]+4, p["by"]+p["bh"]+4), (0, 255, 0), 4)
            cv2.putText(vis, str(i), (p["bx"]-4, max(0, p["by"]-10)),
                        cv2.FONT_HERSHEY_SIMPLEX, 0.7, (0, 255, 0), 2)
    return vis


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--once", action="store_true", help="兼容 quick.sh 入口标记")
    ap.add_argument("--image")
    ap.add_argument("--device")
    ap.add_argument("--output", default=os.path.join(OUTPUT_DIR, "ring_annotated.png"))
    args = ap.parse_args()

    if args.image:
        img = cv2.imread(args.image)
    else:
        img = grab(args.device)
    if img is None:
        print("抓图失败"); return
    res = analyze(img)
    print(json.dumps({
        "cars": len(res["cars"]),
        "colors": {c: sum(1 for x in res["cars"] if x["color"] == c)
                   for c in set(x["color"] for x in res["cars"])},
        "exitable": sum(1 for c in res["cars"] if c["can_exit"]),
        "sendable": sum(1 for c in res["cars"]
                        if c["can_exit"] and not c.get("dock_dup")),
        "dock_colors": res["dock"]["colors"],
        "docked_cars": len(res["dock"]["cars"]),
        "empty_slots": len(res["empty_slots"]),
        "unlock_slots": len(detect_unlock_slots(img)),
        "gift_x": res["gift_x"],
        "is_game": is_game(img),
        "tilt": res["tilt"],
    }, ensure_ascii=False))
    vis = annotate(img, res)
    os.makedirs(os.path.dirname(os.path.abspath(args.output)), exist_ok=True)
    cv2.imwrite(args.output, vis)
    print("saved", args.output)


if __name__ == "__main__":
    main()
