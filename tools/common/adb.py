#!/usr/bin/env python3
"""共用：adb 输入与控件树工具。

把各游戏 auto 脚本里重复的 adb tap / keyevent / uiautomator dump 收敛到这里。
业务判定（返回哪些文案、何时点返回）仍留在各脚本。
"""
import math
import re
import subprocess
import time
import xml.etree.ElementTree as ET

UI_XML = "/sdcard/window.xml"
_UI_CACHE = {}  # serial -> (读取时间, 控件树)；同一轮里多次查文案不必反复 dump

# 滑动时长标定：短距离沿用基准值，长距离按超出部分线性增加。
# 游戏把过快的长距离拖动识别为无效划动（成功率低），放慢可稳定触发。
SWIPE_BASE_MS = 400
SWIPE_FREE_PX = 150   # 约一格多，该距离内不加时
SWIPE_MS_PER_PX = 1.0
SWIPE_MAX_MS = 1200


def adb_prefix(serial=None):
    return ["adb"] + (["-s", serial] if serial else [])


def tap(x, y, serial=None, touch=False, check=False):
    cmd = adb_prefix(serial) + ["shell", "input"]
    if touch:
        cmd.append("touchscreen")
    cmd += ["tap", str(int(round(x))), str(int(round(y)))]
    try:
        subprocess.run(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                       check=check, timeout=5)
    except subprocess.TimeoutExpired:
        if check:
            raise


def tap_touch(x, y, serial=None, check=False):
    return tap(x, y, serial=serial, touch=True, check=check)


def swipe_duration(x1, y1, x2, y2):
    """按手势距离计算 adb swipe 时长（毫秒）。

    150px 内沿用 400ms；超出部分每像素 +1ms，上限 1200ms。
    例如 1 格(~100px) 仍为 400ms，7 格(~700px) 约 950ms。
    """
    distance = math.hypot(float(x2) - float(x1), float(y2) - float(y1))
    extra = max(0.0, distance - SWIPE_FREE_PX)
    return int(min(SWIPE_MAX_MS, SWIPE_BASE_MS + extra * SWIPE_MS_PER_PX))


def swipe(x1, y1, x2, y2, duration=SWIPE_BASE_MS, serial=None, touch=False, check=False):
    """从 (x1,y1) 拖动到 (x2,y2)，duration 毫秒。"""
    cmd = adb_prefix(serial) + ["shell", "input"]
    if touch:
        cmd.append("touchscreen")
    cmd += ["swipe", str(int(round(x1))), str(int(round(y1))),
            str(int(round(x2))), str(int(round(y2))), str(int(duration))]
    try:
        subprocess.run(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                       check=check, timeout=5)
    except subprocess.TimeoutExpired:
        if check:
            raise


def key_back(serial=None, check=False):
    cmd = adb_prefix(serial) + ["shell", "input", "keyevent", "4"]
    try:
        subprocess.run(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                       check=check, timeout=5)
    except subprocess.TimeoutExpired:
        if check:
            raise


def dump_ui(serial=None):
    """读控件树。必须带超时：页面有动画时 uiautomator dump 会一直等
    "could not get idle state"，subprocess 无超时会把整个 auto 脚本挂住，
    终端表现就是停在某一行再也不动。超时按「没读到控件树」处理，
    调用方 find_text_node 对 None 是安全的，主循环可以继续跑。
    """
    key = serial or "__default__"
    now = time.time()
    cached = _UI_CACHE.get(key)
    if cached and now - cached[0] < 0.6:
        return cached[1]
    adb = adb_prefix(serial)
    try:
        proc = subprocess.run(adb + ["shell", "uiautomator", "dump", UI_XML],
                              stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                              timeout=6)
        if proc.returncode != 0:
            return None
        data = subprocess.run(adb + ["exec-out", "cat", UI_XML],
                              stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                              timeout=3).stdout
    except subprocess.TimeoutExpired:
        return None
    try:
        root = ET.fromstring(data)
    except ET.ParseError:
        root = None
    _UI_CACHE[key] = (time.time(), root)
    return root


def find_text_node(root, keywords):
    if root is None:
        return None
    for node in root.iter("node"):
        text = node.get("text", "")
        if any(k in text for k in keywords):
            m = re.match(r"\[(\d+),(\d+)\]\[(\d+),(\d+)\]", node.get("bounds", ""))
            if m:
                x1, y1, x2, y2 = [int(v) for v in m.groups()]
                if x2 > x1 and y2 > y1:
                    return ((x1 + x2) // 2, (y1 + y2) // 2), text
    return None


def find_text(serial, keywords):
    return find_text_node(dump_ui(serial), keywords)


def detect_device():
    out = subprocess.run(["adb", "devices"], capture_output=True, text=True).stdout
    for line in out.splitlines():
        if line.strip().endswith("\tdevice"):
            return line.split()[0]
    return None
