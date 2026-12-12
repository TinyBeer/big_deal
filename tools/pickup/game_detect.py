"""自动判断当前画面属于哪款接客游戏。

主判据：左上角按钮模板——三款游戏各不相同、与游戏阶段无关：
- ring：白底双竖线暂停按钮
- dock：蓝底双竖线暂停按钮
- parking：绿色齿轮设置按钮

自匹配接近 1.0、交叉 ≤0.31，按最高分判定。若都未命中（按钮被弹窗遮挡等），
再回退到底部 game_mark、顶部队列与箭头密度等旧判据。
"""
import cv2
import numpy as np

import pickup_vision as pv
import profiles as pf

DETECT_THRESHOLD = 0.70
GAME_MARK_THRESHOLD = 0.75
QUEUE_MIN = 6
SLUGS = ("ring", "parking", "dock")
DETECT_BOX = pv.DETECT_BOX  # 左上角按钮搜索区，与 is_game 共用


def _detect_score(img, cfg):
    tpl = pv.load_template(cfg, cfg["detect_tpl"]) if cfg.get("detect_tpl") else None
    if tpl is None:
        return 0.0
    x0, y0, x1, y1 = pv.region_px(img, DETECT_BOX)
    search = img[y0:y1, x0:x1]
    if tpl.shape[0] > search.shape[0] or tpl.shape[1] > search.shape[1]:
        return 0.0
    return float(cv2.matchTemplate(search, tpl, cv2.TM_CCOEFF_NORMED).max())


def _game_mark_score(img, cfg):
    tpl = pv.load_template(cfg, cfg["game_mark"]) if cfg.get("game_mark") else None
    if tpl is None:
        return 0.0
    return float(cv2.matchTemplate(img, tpl, cv2.TM_CCOEFF_NORMED).max())


def detect(img):
    """返回 ('ring'|'parking'|'dock', 详情字典)。无法判断时返回 (None, 详情)。"""
    hsv = cv2.cvtColor(img, cv2.COLOR_BGR2HSV)
    marks = {slug: _detect_score(img, pf.get(slug)) for slug in SLUGS}
    gm = _game_mark_score(img, pf.RING)
    dgm = _game_mark_score(img, pf.DOCK)
    queue = pv.detect_queue(img, pf.PARKING)
    qn = len(queue["colors"])
    arrows = {slug: len(pv.detect_arrows(img, hsv, pf.get(slug))) for slug in SLUGS}

    detail = {"detect": {k: round(v, 3) for k, v in marks.items()},
              "game_mark": round(gm, 3), "dock_mark": round(dgm, 3),
              "queue": qn, "arrows": arrows}

    # 主判据：左上角按钮，最高分且过阈值
    best = max(marks, key=marks.get)
    if marks[best] >= DETECT_THRESHOLD:
        return best, detail

    # 回退：底部 game_mark / 顶部队列 / 箭头密度
    if dgm >= GAME_MARK_THRESHOLD:
        return "dock", detail
    if gm >= GAME_MARK_THRESHOLD:
        return "ring", detail
    if qn >= QUEUE_MIN:
        return "parking", detail
    if arrows["parking"] > arrows["ring"] * 1.2 and arrows["parking"] >= 10:
        return "parking", detail
    if arrows["ring"] >= 10:
        return "ring", detail
    if arrows["dock"] >= 10:
        return "dock", detail
    return None, detail


def describe(detail):
    d = detail.get("detect", {})
    return ("detect(ring=%.3f,parking=%.3f,dock=%.3f) game_mark=%.3f dock_mark=%.3f "
            "queue=%d arrows(ring=%d,parking=%d,dock=%d)") % (
        d.get("ring", 0), d.get("parking", 0), d.get("dock", 0),
        detail["game_mark"], detail["dock_mark"], detail["queue"],
        detail["arrows"]["ring"], detail["arrows"]["parking"],
        detail["arrows"]["dock"])
