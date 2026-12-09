"""车型外形识别：颜色无关，按车头朝上归一化的灰度模板匹配。

两类结论：
- special：车头正面、带数字或问号的车，归为「不可开出」类别（占位但不送客）。
- sedan / bus：普通侧面车，容量由车身长度决定（数字仅是画面装饰）。
"""
import glob
import os

import cv2
import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
SHAPE_DIR = os.path.join(HERE, "shapes")
PATCH = 96
# special 车头样式稳定（自匹配 >=0.84，普通车 <=0.73），用 0.80 分开；
# sedan/bus 模板样本少，普通车型细分仅供参考，不影响决策。
MATCH_THRESHOLD = 0.80
SPECIAL_THRESHOLD = 0.80

_TEMPLATES = {}


def load_templates(profile="ring"):
    """按 profile 加载模板：不同游戏的车头样式不同，不能混用。"""
    if profile not in _TEMPLATES:
        items = []
        pattern = os.path.join(SHAPE_DIR, profile, "*.png")
        for path in sorted(glob.glob(pattern)):
            name = os.path.basename(path).split("_")[0]
            tpl = cv2.imread(path, cv2.IMREAD_GRAYSCALE)
            if tpl is not None:
                items.append((name, cv2.resize(tpl, (PATCH, PATCH))))
        _TEMPLATES[profile] = items
    return _TEMPLATES[profile]


def normalize_patch(car, img, mask_background=True):
    """裁剪车辆并按行进方向旋转到车头朝上，归一化灰度图。

    mask_background=True 时用车漆高饱和掩码去掉车身外的邻居和棋盘背景，
    只保留车形轮廓（填充为统一浅灰），这样模板与颜色、背景无关。
    """
    h, w = img.shape[:2]
    x0 = max(0, car["bx"]-3)
    y0 = max(0, car["by"]-3)
    x1 = min(w, car["bx"]+car["bw"]+3)
    y1 = min(h, car["by"]+car["bh"]+3)
    patch = img[y0:y1, x0:x1]
    if patch.size == 0:
        return None
    gray = cv2.cvtColor(patch, cv2.COLOR_BGR2GRAY)
    if mask_background:
        hsv = cv2.cvtColor(patch, cv2.COLOR_BGR2HSV)
        sat, val = hsv[:, :, 1], hsv[:, :, 2]
        m = ((sat > 45) & (val > 70)).astype(np.uint8)
        m = cv2.morphologyEx(m, cv2.MORPH_CLOSE, np.ones((5, 5), np.uint8))
        n, lab, stats, _ = cv2.connectedComponentsWithStats(m)
        if n > 1:
            k = 1+int(np.argmax(stats[1:, cv2.CC_STAT_AREA]))
            m = (lab == k).astype(np.uint8)
        m = cv2.dilate(m, np.ones((5, 5), np.uint8))
        gray = np.where(m > 0, gray, 235).astype(np.uint8)
    vec = car.get("vec", (0.0, -1.0))
    angle = np.degrees(np.arctan2(vec[1], vec[0])) + 90.0
    center = (patch.shape[1]/2.0, patch.shape[0]/2.0)
    mat = cv2.getRotationMatrix2D(center, angle, 1.0)
    cos = abs(mat[0, 0])
    sin = abs(mat[0, 1])
    nw = int(patch.shape[0]*sin+patch.shape[1]*cos)
    nh = int(patch.shape[0]*cos+patch.shape[1]*sin)
    mat[0, 2] += nw/2.0-center[0]
    mat[1, 2] += nh/2.0-center[1]
    rot = cv2.warpAffine(gray, mat, (nw, nh), borderValue=235)
    out = cv2.resize(rot, (PATCH, PATCH))
    return cv2.equalizeHist(out)


def classify(car, img, profile="ring"):
    """返回 (shape_name, score)。无模板或未命中返回 (None, score)。"""
    templates = load_templates(profile)
    if not templates:
        return None, 0.0
    p = normalize_patch(car, img)
    if p is None:
        return None, 0.0
    best_name, best_score = None, -1.0
    special_score = 0.0
    for name, tpl in templates:
        score = float(cv2.matchTemplate(p, tpl, cv2.TM_CCOEFF_NORMED)[0, 0])
        if name == "special":
            special_score = max(special_score, score)
        if score > best_score:
            best_name, best_score = name, score
    # special 是硬规则：命中即不可开出，与普通车型模板竞争时优先
    if special_score >= SPECIAL_THRESHOLD:
        return "special", special_score
    if best_score >= MATCH_THRESHOLD:
        return best_name, best_score
    return None, best_score


def capacity_of(car, shape, img_shape):
    """容量按车身长度分档；special 车返回 0。"""
    if shape == "special":
        return 0
    from pickup_vision import _car_size
    L, _ = _car_size(car, img_shape)
    s = ((img_shape[1]/1080.0)+(img_shape[0]/2400.0))/2.0
    length = L/s
    if length >= 165:
        return 3
    if length >= 130:
        return 2
    return 1
