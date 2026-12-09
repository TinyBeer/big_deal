"""自动判断当前画面属于哪款接客游戏。

判据必须与游戏阶段无关（不能依赖接驳位空位数/解锁位数——中途进入时这些会变）：
- ring 的 game_mark 模板（底部「刷新」按钮）：真游戏界面峰值 ~1.0，其它画面 <0.31
- parking 的顶部乘客队列长度：有队列时通常 >= 6 段
- 棋盘区域箭头/车辆密度作为弱参考

game_mark 是 ring 独有 UI 元素，最可靠；队列是 parking 独有，次之。
"""
import cv2
import numpy as np

import pickup_vision as pv
import profiles as pf

GAME_MARK_THRESHOLD = 0.75
QUEUE_MIN = 6


def _game_mark_score(img):
    tpl = pv.load_template(pf.RING, "game_mark.png")
    if tpl is None:
        return 0.0
    return float(cv2.matchTemplate(img, tpl, cv2.TM_CCOEFF_NORMED).max())


def detect(img):
    """返回 ('ring'|'parking', 详情字典)。无法判断时返回 (None, 详情)。"""
    hsv = cv2.cvtColor(img, cv2.COLOR_BGR2HSV)
    gm = _game_mark_score(img)
    queue = pv.detect_queue(img, pf.PARKING)
    qn = len(queue["colors"])
    arrows = {}
    for slug in ("ring", "parking"):
        arrows[slug] = len(pv.detect_arrows(img, hsv, pf.get(slug)))

    detail = {"game_mark": round(gm, 3), "queue": qn,
              "arrows": arrows}

    # ring 独有 game_mark：命中即 ring（与游戏阶段无关）
    if gm >= GAME_MARK_THRESHOLD:
        return "ring", detail
    # parking 独有乘客队列：段数足够即 parking
    if qn >= QUEUE_MIN:
        return "parking", detail
    # 两者都弱：按棋盘箭头数相对自身区域的命中量取较大者
    if arrows["parking"] > arrows["ring"] * 1.2 and arrows["parking"] >= 10:
        return "parking", detail
    if arrows["ring"] >= 10:
        return "ring", detail
    return None, detail


def describe(detail):
    return "game_mark=%.3f queue=%d arrows(ring=%d,parking=%d)" % (
        detail["game_mark"], detail["queue"],
        detail["arrows"]["ring"], detail["arrows"]["parking"])
