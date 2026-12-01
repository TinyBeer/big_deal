#!/usr/bin/env python3
"""熊猫乐园浏览任务：基于模板匹配的画面识别（基准分辨率 1080x2400）。"""
import os

import cv2
import numpy as np

BASE_W, BASE_H = 1080, 2400
TEMPLATE_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "templates")
TEMPLATES = {}


def load_template(name):
    if name not in TEMPLATES:
        path = os.path.join(TEMPLATE_DIR, name + ".png")
        img = cv2.imread(path, cv2.IMREAD_COLOR)
        if img is None:
            raise RuntimeError("模板读取失败: " + path)
        TEMPLATES[name] = img
    return TEMPLATES[name]


def match(img, name, threshold=0.82, top=5):
    """返回按匹配度降序的 [(cx, cy, score), ...]，坐标基于传入图。"""
    tpl = load_template(name)
    h, w = img.shape[:2]
    scale = min(w / BASE_W, h / BASE_H)
    tw, th = max(1, int(tpl.shape[1] * scale)), max(1, int(tpl.shape[0] * scale))
    small = cv2.resize(tpl, (tw, th), interpolation=cv2.INTER_AREA)
    if tw > w or th > h:
        return []
    res = cv2.matchTemplate(img, small, cv2.TM_CCOEFF_NORMED)
    loc = np.argwhere(res >= threshold)
    hits = []
    for y, x in loc:
        hits.append((int(x + tw / 2), int(y + th / 2), float(res[y, x])))
    hits.sort(key=lambda it: it[2], reverse=True)
    out = []
    for hit in hits:
        if all((hit[0] - o[0]) ** 2 + (hit[1] - o[1]) ** 2 > 30 ** 2 for o in out):
            out.append(hit)
        if len(out) >= top:
            break
    return out


def find_one(img, name, threshold=0.82):
    hits = match(img, name, threshold, top=1)
    return hits[0] if hits else None


def annotate(img, boxes, out_path):
    for name, (x, y, score) in boxes.items():
        cv2.rectangle(img, (x - 60, y - 40), (x + 60, y + 40), (0, 255, 0), 2)
        cv2.putText(img, "%s %.2f" % (name, score), (x - 60, y - 50),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.7, (0, 255, 0), 2)
    cv2.imwrite(out_path, img)
