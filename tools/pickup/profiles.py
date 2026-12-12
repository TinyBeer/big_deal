"""两套玩法共用一个引擎所需的配置。

区域坐标基于 1080x2400 竖屏，按截图实测标定；颜色池各自独立。
在 `tools/pickup` 下以 `import profiles` 方式使用。
"""
import os

HERE = os.path.dirname(os.path.abspath(__file__))
TEMPLATES = os.path.join(HERE, "templates")

DIR_VEC = {
    "right": (1.0, 0.0), "down": (0.0, 1.0),
    "left": (-1.0, 0.0), "up": (0.0, -1.0),
    "down-right": (0.894, 0.447), "up-left": (-0.894, -0.447),
    "down-left": (-0.894, 0.447), "up-right": (0.894, -0.447),
}
DIR_PRIORITY = {"up": 0, "up-left": 1, "up-right": 1, "left": 2, "right": 2,
                "down": 3, "down-left": 4, "down-right": 4}
DIR_ARROW = {"left": "L", "right": "R", "up": "U", "down": "D",
             "up-left": "UL", "up-right": "UR",
             "down-left": "DL", "down-right": "DR"}
DIAG_DIRS = ("up-left", "up-right", "down-left", "down-right")
TILT_AXES = (26.565, 153.435)
TILT_TOL = 8.0

# 统一色板（两套引擎都输出这些名字，缺失的颜色按 None 处理）
DRAW = {
    "red": (60, 60, 235), "brown": (70, 75, 140), "orange": (40, 160, 245),
    "yellow": (40, 215, 245), "lime": (60, 235, 100), "green": (60, 215, 75),
    "cyan": (225, 215, 70), "blue": (235, 100, 45),
    "lavender": (225, 180, 235), "purple": (200, 60, 220),
    "magenta": (170, 70, 220), "pink": (170, 70, 235),
    "gray": (150, 150, 150), "unknown": (150, 150, 150),
    "obstacle": (90, 90, 90), "special": (180, 180, 190),
}
CAR_HUE = {"red": 3, "brown": 175, "orange": 20, "yellow": 30, "lime": 42,
           "green": 60, "cyan": 90, "blue": 105, "lavender": 115,
           "purple": 140, "magenta": 152, "pink": 165, "gray": 115,
           "unknown": 0, "obstacle": 0}

# 完整色系分类器（环形岛：颜色多，含橙/紫/品红/银灰）
COLOR_NAMES = ("red", "brown", "orange", "yellow", "lime", "green", "cyan",
               "blue", "lavender", "purple", "magenta", "pink", "gray")
NOT_CAR_COLORS = ("unknown", "obstacle")


def classify_full(h, s=255, v=255):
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


def classify_classic(h, s=255, v=255):
    """停车场旧色系：仅红/深红/黄/绿/青/蓝/粉 + 灰?车。"""
    h = int(h) % 180
    if v < 90 or s < 60:
        return "unknown"
    if h >= 168 or h <= 10:
        return "brown" if (v < 195 and s < 160) else "red"
    if 16 <= h <= 34:
        return "yellow"
    if 40 <= h <= 78:
        return "green"
    if 80 <= h <= 98:
        return "cyan"
    if 99 <= h <= 125:
        return "blue"
    if 150 <= h <= 167:
        return "pink"
    return None


RING = {
    "slug": "ring",
    "name": "环形岛接客",
    "template_dir": os.path.join(TEMPLATES, "ring"),
    "board": (0.004, 0.483, 0.996, 0.8925),
    "dock": (0.12, 0.345, 0.98, 0.425),
    "queue": None,
    "gift_search": (0.70, 0.19, 0.99, 0.32),
    "classifier": classify_full,
    "not_car": NOT_CAR_COLORS,
    "car_colors": COLOR_NAMES,
    "unlock_tpl": "unlock_icon.png",
    "unlock_threshold": 0.80,
    "unlock_offset": (36, -49),
    "slot_tpl": "p_slot.png",
    "slot_threshold": 0.72,
    "slot_nms": 40,
    "game_mark": "game_mark.png",
    "gift_x": "gift_x.png",
    "revive": "revive_banner.png",
    "end": "fail_banner.png",
    "confirm": "use_button.png",
    "detect_tpl": "detect.png",  # 左上角蓝色暂停按钮，用于游戏类型自动识别
    "target_mode": "dock",     # 统一策略：只看接驳区颜色，不判断队首乘客
    "tilt_stop": False,        # 倾斜关继续自动处理
    "rotary_stop": False,      # 环形岛无旋转圆盘关卡
    "batch": True,             # 一次点一批不重色车
    "slot_confirm": 2,
    "car_mode": "seeds",       # 箭头种子切分：密集关卡车漆会粘连
}

PARKING = {
    "slug": "parking",
    "name": "停车场接客",
    "template_dir": os.path.join(TEMPLATES, "parking"),
    "board": (0.037, 0.410, 0.963, 0.763),
    "dock": (0.10, 0.285, 1.0, 0.375),
    "queue": (0.31, 0.2265, 0.778, 0.229),
    "gift_search": None,
    "classifier": classify_classic,
    "not_car": ("unknown", "obstacle"),
    "car_colors": ("red", "brown", "yellow", "green", "cyan", "blue", "pink"),
    "unlock_tpl": "unlock.png",
    "unlock_threshold": 0.72,
    "unlock_offset": (0, 0),
    "slot_tpl": "p_slot.png",
    "slot_threshold": 0.72,
    "slot_nms": 40,
    "game_mark": None,
    "gift_x": None,
    "revive": None,
    "end": None,
    "confirm": None,
    "detect_tpl": "detect.png",  # 左上角绿色齿轮设置按钮
    "target_mode": "dock",     # 统一策略：只看接驳区颜色，不判断队首乘客
    "tilt_stop": True,         # 倾斜关默认解锁后停手
    "rotary_stop": True,       # 旋转圆盘关卡立即停手（常规斜车不在停手范围）
    "batch": False,            # 单车决策（batch-size 默认 1，可改）
    "slot_confirm": 1,
    "car_mode": "by_color",    # 逐颜色连通域：车不粘连，按色切块最稳
    "color_ranges": {
        "red": ((0, 10),), "brown": ((170, 179),),
        "yellow": ((16, 34),), "green": ((40, 78),),
        "cyan": ((80, 98),), "blue": ((99, 125),),
        "pink": ((150, 169),),
    },
}

# 接驳位解锁 + 接客（螺丝/叉车关）：车与箭头和停车场同源，额外多一排螺丝解锁按钮。
# 空槽用颜色连通域检测（虚线框倾斜，模板匹配不稳）；解锁按钮用橙色螺丝头环形校验。
DOCK = {
    "slug": "dock",
    "name": "接驳位解锁接客",
    "template_dir": os.path.join(TEMPLATES, "dock"),
    "board": (0.03, 0.49, 0.97, 0.88),
    "dock": (0.02, 0.35, 0.98, 0.46),
    "queue": None,
    "gift_search": None,
    "classifier": classify_full,
    "not_car": NOT_CAR_COLORS,
    "car_colors": COLOR_NAMES,
    "unlock_tpl": None,
    "unlock_mode": "screw",
    "slot_tpl": None,
    "slot_mode": "color",
    "game_mark": "game_mark.png",
    "revive": "revive_banner.png",  # 棕色「复活」横幅：命中立即停手
    "end": None,
    "confirm": None,       # 点螺丝直接跳广告，无「使用」确认
    "gift_x": None,
    "claim_tpl": "claim.png",
    "close_tpl": "close_x.png",
    "return_tpl": "return_tag.png",
    "detect_tpl": "detect.png",  # 左上角蓝色暂停按钮
    "target_mode": "dock",
    "tilt_stop": False,
    "rotary_stop": False,
    "batch": True,
    "slot_confirm": 2,
    "car_mode": "seeds",       # 统一箭头种子切分：dock 实测召回 99%（by_color 仅 75%）
    "shape_match": False,  # dock 无可用的车形模板，带锁车靠点击无响应屏蔽
    "color_ranges": {
        "red": ((0, 10), (174, 179)),
        "orange": ((11, 27),),
        "yellow": ((28, 35),),
        "lime": ((36, 48),),
        "green": ((49, 78),),
        "cyan": ((79, 98),),
        "blue": ((99, 114),),
        "purple": ((115, 147),),
        "pink": ((148, 173),),
    },
    # 空槽：浅紫底 + 白虚线框，HSV 100~150 / S25~80 / V>=190
    "slot_hue": (100, 150),
    "slot_smin": 25,
    "slot_smax": 80,
    "slot_vmin": 190,
    "slot_area": (12000, 40000),
    "slot_side": (140, 230),
    # 螺丝解锁按钮：橙色螺丝头 + 白色圆角托底
    "screw_hue": (8, 30),
    "screw_smin": 150,
    "screw_vmin": 150,
    "screw_area": (150, 900),
    "screw_side": (13, 36),
    "screw_fill": 0.45,
}

PROFILES = {"ring": RING, "parking": PARKING, "dock": DOCK}


def get(name):
    if name not in PROFILES:
        raise ValueError("unknown profile: %s" % name)
    return PROFILES[name]
