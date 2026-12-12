#!/usr/bin/env python3
"""接客类游戏通用视觉引擎。

环形岛与停车场共用同一套「车 + 白箭头 + 顶部接驳位」画面语言；差异（区域
坐标、颜色池、目标规则、模板）由 profiles.py 注入。车辆检测以箭头为锚点，
可开出判定沿箭头方向做分层射线扫描。
"""
import cv2
import numpy as np

import profiles as pf
import shapes

_TEMPLATE_CACHE = {}


def load_template(cfg, name):
    if not name:
        return None
    path = cfg["template_dir"] + "/" + name
    if path not in _TEMPLATE_CACHE:
        _TEMPLATE_CACHE[path] = cv2.imread(path)
    return _TEMPLATE_CACHE[path]


def region_px(img, box):
    h, w = img.shape[:2]
    x0, y0, x1, y1 = box
    return (int(x0*w), int(y0*h), int(x1*w), int(y1*h))


def box_px(shape, box):
    h, w = shape[:2]
    x0, y0, x1, y1 = box
    return (int(x0*w), int(y0*h), int(x1*w), int(y1*h))


def paint_color(pixels, classifier):
    if pixels is None or len(pixels) == 0:
        return None
    hi = pixels[(pixels[:, 1] > 70) & (pixels[:, 2] > 90)]
    if len(hi) >= 40:
        top = hi[(hi[:, 1] > 150) & (hi[:, 2] >= 232)]
        src = top if len(top) >= 60 else hi
        return classifier(*np.median(src, axis=0))
    h, s, v = pixels[:, 0], pixels[:, 1], pixels[:, 2]
    lo = pixels[(s >= 30) & (s <= 110) & (v > 90) & (v < 235) &
                (((h >= 105) & (h <= 125) & (v < 205)) |
                 ((h < 105) | (h > 125)))]
    if len(lo) >= 40:
        return classifier(*np.median(lo, axis=0))
    return None


# ---------- 箭头检测（宽高比定轴 + 三角头判向，支持 8 方向） ----------
AXIS_AR_HI, AXIS_AR_LO = 1.45, 0.69


def _span_diff(t, n):
    mid = (float(t.min()) + float(t.max())) / 2.0
    lo, hi = n[t < mid], n[t >= mid]
    slo = float(np.ptp(lo)) if lo.size else 0.0
    shi = float(np.ptp(hi)) if hi.size else 0.0
    return abs(shi - slo), (1 if shi > slo else -1)


def _axis_dir(w, h, xs, ys, angle_deg):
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
    t = xs * ct + ys * st
    nrm = -xs * st + ys * ct
    _, sign = _span_diff(t, nrm)
    ux, uy = ct * sign, st * sign
    if kind == "H":
        name = "right" if ux > 0 else "left"
    elif kind == "V":
        name = "down" if uy > 0 else "up"
    else:
        name, _ = _axis_dir_legacy(float(np.degrees(th)) % 180.0, sign)
    return name, (float(ux), float(uy)), float(np.degrees(th)) % 180.0


def _axis_dir_legacy(angle_deg, sign):
    th = np.radians(angle_deg)
    ux, uy = np.cos(th) * sign, np.sin(th) * sign
    ax, ay = abs(ux), abs(uy)
    if ax >= ay:
        name = "right" if ux > 0 else "left"
    else:
        name = "down" if uy > 0 else "up"
    dev = min(abs(angle_deg), abs(angle_deg - 90), abs(angle_deg - 180))
    if dev > 10:
        v = "right" if ux > 0 else "left"
        h = "down" if uy > 0 else "up"
        name = h + "-" + v
        if name not in pf.DIR_VEC:
            name = v if ax >= ay else h
    return name, (float(ux), float(uy))


def _ring_stats(hsv, lab, idx, x, y, w, h, classifier):
    pad = 12
    ly0, ly1 = max(0, y-pad), min(lab.shape[0], y+h+pad)
    lx0, lx1 = max(0, x-pad), min(lab.shape[1], x+w+pad)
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
    bg = ((hh >= 105) & (hh <= 126) & (ss >= 45) & (ss <= 95) & (vv >= 205))
    on_ring = ring > 0
    ratio = round(float((bg & on_ring).sum()) / total, 3)
    sel = on_ring & (~bg) & (ss > 70) & (vv > 90)
    paint = classifier(*np.median(patch[sel], axis=0)) if sel.sum() >= 20 else None
    return ratio, paint


def detect_arrows(img, hsv, cfg, margin=25):
    white = ((hsv[:, :, 2] > 235) & (hsv[:, :, 1] < 50)).astype(np.uint8)
    x0, y0, x1, y1 = region_px(img, cfg["board"])
    sx, sy = img.shape[1] / 1080.0, img.shape[0] / 2400.0
    mx, my = int(margin * sx), int(margin * sy)
    m = cv2.morphologyEx(white[y0:y1, x0:x1], cv2.MORPH_CLOSE,
                         np.ones((3, 3), np.uint8))
    n, lab, stats, cents = cv2.connectedComponentsWithStats(m)
    arrows = []
    for i in range(1, n):
        x, y, w, h, area = stats[i]
        if not (200 < area < 2500 and 15 < w < 110 and 10 < h < 110):
            continue
        cx, cy = cents[i]
        if (cx < mx or cx > (x1-x0)-mx or cy < my or cy > (y1-y0)-my):
            continue
        ys, xs = np.where(lab == i)
        pts = np.column_stack([xs, ys]).astype(np.float32)
        (_, _), (rw, rh), rang = cv2.minAreaRect(pts)
        la = (rang if rw >= rh else rang + 90) % 180
        name, vec, la = _axis_dir(w, h, xs, ys, la)
        bg, paint = _ring_stats(hsv[y0:y1, x0:x1], lab, i, x, y, w, h,
                                cfg["classifier"])
        arrows.append({"x": float(cx)+x0, "y": float(cy)+y0, "dir": name,
                       "vec": vec, "axis": round(la, 2), "w": int(w), "h": int(h),
                       "bg": bg, "paint": paint})
    return arrows


def tilt_info(arrows):
    def dist(a, b):
        d = abs((float(a)-float(b)) % 180.0)
        return min(d, 180.0-d)
    tilted = [a for a in arrows if a.get("dir") in pf.DIAG_DIRS
              and any(dist(a.get("axis", 0.0), t) <= pf.TILT_TOL
                      for t in pf.TILT_AXES)]
    return {"tilted": bool(tilted), "count": len(tilted),
            "axes": sorted({round(float(a["axis"]), 1) for a in tilted}),
            "dirs": sorted({a["dir"] for a in tilted})}


# 旋转圆盘中心在 1080x2400 基准图中的比例坐标
ROTARY_CX, ROTARY_CY, ROTARY_HALF = 0.495, 0.533, 70


def detect_rotary(img, cfg=None, threshold=0.18):
    """旋转不变的旋转圆盘检测。

    圆盘持续旋转，中心白色三箭头圆环的朝向会变，固定朝向的模板匹配不可靠。
    改为统计固定半径环带的白色像素占比：箭头只落在 18~38 环带，内圈和外圈
    几乎没有，与旋转角度无关。常规关卡中心没有这个环，环带占比很低。
    """
    h, w = img.shape[:2]
    cx, cy = int(ROTARY_CX*w), int(ROTARY_CY*h)
    if (cx < ROTARY_HALF or cy < ROTARY_HALF or
            cx+ROTARY_HALF > w or cy+ROTARY_HALF > h):
        return False
    patch = img[cy-ROTARY_HALF:cy+ROTARY_HALF,
                cx-ROTARY_HALF:cx+ROTARY_HALF]
    hsv = cv2.cvtColor(patch, cv2.COLOR_BGR2HSV)
    white = (hsv[:, :, 2] > 225) & (hsv[:, :, 1] < 55)
    yy, xx = np.mgrid[-ROTARY_HALF:ROTARY_HALF,
                      -ROTARY_HALF:ROTARY_HALF]
    rad = np.sqrt(xx.astype(np.float64)**2 + yy.astype(np.float64)**2)
    inner = float(white[rad < 18].mean())
    ring = float(white[(rad >= 18) & (rad < 38)].mean())
    outer = float(white[(rad >= 38) & (rad < 55)].mean())
    return bool(ring > threshold and inner < 0.16 and outer < 0.18)


# ---------- 粘连车切分（箭头种子 + 分水岭） ----------
SPLIT_CAR_AREA, SPLIT_MIN_AREA = 24000.0, 900


def _fill_holes(mask):
    m = np.pad(mask, 1, mode="constant", constant_values=0)
    ff = m.copy()
    cv2.floodFill(ff, np.zeros((m.shape[0]+2, m.shape[1]+2), np.uint8), (0, 0), 2)
    holes = (ff != 2) & (m == 0)
    out = mask.copy()
    out[holes[1:-1, 1:-1]] = 1
    return out


def _extra_seeds(region):
    filled = _fill_holes(region)
    for k in range(9, 42, 2):
        er = cv2.erode(filled, np.ones((k, k), np.uint8))
        n, _, stats, cents = cv2.connectedComponentsWithStats(er)
        cores = [(float(cents[i][0]), float(cents[i][1]))
                 for i in range(1, n) if stats[i][4] >= 120]
        if len(cores) >= 2:
            return cores
    dist = cv2.distanceTransform(filled, cv2.DIST_L2, 5)
    r = 22
    peak = ((dist >= cv2.dilate(dist, np.ones((2*r+1, 2*r+1), np.uint8))-1.0)
            & (dist >= 15.0)).astype(np.uint8)
    n, _, stats, cents = cv2.connectedComponentsWithStats(peak)
    return [(float(cents[i][0]), float(cents[i][1]))
            for i in range(1, n) if stats[i][4] >= 1]


def _split_blob(comp, seeds, rounds=3):
    filled = _fill_holes(comp)
    h, w = filled.shape
    gap = cv2.distanceTransform((filled == 0).astype(np.uint8), cv2.DIST_L2, 5)
    seeds = [(float(x), float(y)) for x, y in seeds
             if 0 <= int(y) < h and 0 <= int(x) < w and gap[int(y), int(x)] <= 32]
    if not seeds:
        return []
    regions = []
    for _ in range(rounds):
        ys, xs = np.where(filled > 0)
        if ys.size == 0:
            break
        pts = np.column_stack([xs, ys]).astype(np.float32)
        sd = np.asarray(seeds, np.float32)
        d = (np.linalg.norm(pts[:, None, :]-sd[None, :, :], axis=2)
             if len(sd) > 1 else np.linalg.norm(pts-sd[0], axis=1)[:, None])
        owner = d.argmin(1)
        regions = []
        for k in range(len(sd)):
            sel = owner == k
            if int(sel.sum()) < SPLIT_MIN_AREA:
                continue
            reg = np.zeros(filled.shape, np.uint8)
            reg[pts[sel, 1].astype(int), pts[sel, 0].astype(int)] = 1
            regions.append(reg)
        extra = []
        for reg in regions:
            if int(reg.sum()) <= SPLIT_CAR_AREA:
                continue
            for cx, cy in _extra_seeds(reg):
                if all((cx-sx)**2+(cy-sy)**2 > 32**2 for sx, sy in seeds):
                    extra.append((cx, cy))
        if not extra:
            break
        seeds = seeds + extra
    out = []
    for reg in regions:
        ys, xs = np.where(reg > 0)
        if xs.size == 0:
            continue
        cx, cy = xs.mean(), ys.mean()
        inside = [(sx, sy) for sx, sy in seeds
                  if 0 <= int(sy) < h and 0 <= int(sx) < w and reg[int(sy), int(sx)] > 0]
        inside.sort(key=lambda s: (s[0]-cx)**2+(s[1]-cy)**2)
        out.append((reg, inside[0] if inside else None))
    return out


SPAN_AXES = (0.0, 90.0, 26.565, 153.435)


def _region_to_car(region, ox, oy, hsv_patch, classifier):
    ys, xs = np.where(region > 0)
    if xs.size < SPLIT_MIN_AREA:
        return None
    color = paint_color(hsv_patch[ys, xs], classifier)
    if color is None:
        return None
    obb = None
    if xs.size >= 200:
        (rcx, rcy), (rw, rh), rang = cv2.minAreaRect(
            np.column_stack([xs, ys]).astype(np.float32))
        if rw >= rh:
            L, W, la = rw, rh, rang % 180
        else:
            L, W, la = rh, rw, (rang+90) % 180
        obb = {"cx": float(rcx)+ox, "cy": float(rcy)+oy,
               "L": float(L), "W": float(W), "angle": float(la)}
    spans = {}
    for deg in SPAN_AXES:
        th = np.radians(deg)
        ux, uy = np.cos(th), np.sin(th)
        along = xs*ux + ys*uy
        cross = -xs*uy + ys*ux
        spans[deg] = (float(np.ptp(along))+2.0, float(np.ptp(cross))+2.0)
    return {"x": int(xs.mean())+ox, "y": int(ys.mean())+oy,
            "bx": int(xs.min())+ox, "by": int(ys.min())+oy,
            "bw": int(xs.max()-xs.min()+1), "bh": int(ys.max()-ys.min()+1),
            "color": color, "area": int(xs.size), "obb": obb, "spans": spans}


def detect_cars_by_color(img, hsv, cfg):
    """逐颜色做连通域：车与车之间有深色描边，适合不粘连的停车场画面。"""
    x0, y0, x1, y1 = region_px(img, cfg["board"])
    patch = hsv[y0:y1, x0:x1]
    hue, sat, val = patch[:, :, 0], patch[:, :, 1], patch[:, :, 2]
    cars, seen = [], set()
    ranges = dict(cfg["color_ranges"])
    for name, spans in ranges.items():
        mask = np.zeros(hue.shape, np.uint8)
        for lo, hi in spans:
            if lo < hi:
                mask |= ((hue >= lo) & (hue <= hi) & (sat > 85) & (val > 85))
            else:
                mask |= (((hue >= lo) | (hue <= hi)) & (sat > 85) & (val > 85))
        mm = cv2.morphologyEx(mask, cv2.MORPH_CLOSE,
                              cv2.getStructuringElement(cv2.MORPH_RECT, (9, 9)))
        n, _, stats, cents = cv2.connectedComponentsWithStats(mm)
        for i in range(1, n):
            xx, yy, ww, hh, area = stats[i]
            if area < 2200 or ww < 38 or hh < 38 or ww > 200 or hh > 210 or area > 42000:
                continue
            cx, cy = int(cents[i][0])+x0, int(cents[i][1])+y0
            key = (cx//20, cy//20)
            if key in seen:
                continue
            seen.add(key)
            ys, xs = np.where(mm == i)
            obb = None
            if xs.size >= 200:
                (rcx, rcy), (rw, rh), rang = cv2.minAreaRect(
                    np.column_stack([xs, ys]).astype(np.float32))
                if rw >= rh:
                    L, W, la = rw, rh, rang % 180
                else:
                    L, W, la = rh, rw, (rang+90) % 180
                obb = {"cx": float(rcx)+x0, "cy": float(rcy)+y0,
                       "L": float(L), "W": float(W), "angle": float(la)}
            cars.append({"x": cx, "y": cy, "bx": xx+x0, "by": yy+y0,
                         "bw": ww, "bh": hh, "color": name, "area": int(area),
                         "obb": obb})
    # 灰色问号车（低饱和中亮）也占位
    gm = ((sat < 52) & (val > 90) & (val < 205)).astype(np.uint8)
    gm = cv2.morphologyEx(gm, cv2.MORPH_CLOSE,
                          cv2.getStructuringElement(cv2.MORPH_RECT, (9, 9)))
    n, _, stats, cents = cv2.connectedComponentsWithStats(gm)
    for i in range(1, n):
        xx, yy, ww, hh, area = stats[i]
        if area < 2200 or ww < 38 or hh < 38 or ww > 200 or hh > 210 or area > 42000:
            continue
        cx, cy = int(cents[i][0])+x0, int(cents[i][1])+y0
        key = (cx//20, cy//20)
        if key in seen:
            continue
        seen.add(key)
        cars.append({"x": cx, "y": cy, "bx": xx+x0, "by": yy+y0,
                     "bw": ww, "bh": hh, "color": "unknown", "area": int(area),
                     "obb": None})
    return cars


def detect_cars(img, hsv, arrows, cfg):
    if cfg.get("car_mode") == "by_color":
        return detect_cars_by_color(img, hsv, cfg)
    x0, y0, x1, y1 = region_px(img, cfg["board"])
    patch = hsv[y0:y1, x0:x1]
    m = ((patch[:, :, 1] > 70) & (patch[:, :, 2] > 90)).astype(np.uint8)
    sx = img.shape[1] / 1080.0
    margin = max(5, int(round(8*sx)))
    m[:margin, :] = m[-margin:, :] = 0
    m[:, :margin] = m[:, -margin:] = 0
    seed_pts = [(a["x"]-x0, a["y"]-y0) for a in arrows]
    n, lab, stats, _ = cv2.connectedComponentsWithStats(m)
    cars, seen = [], set()
    for i in range(1, n):
        xx, yy, ww, hh, area = stats[i]
        if area < 1500 or ww < 38 or hh < 38:
            continue
        comp = (lab[yy:yy+hh, xx:xx+ww] == i).astype(np.uint8)
        local = [(px-xx, py-yy) for px, py in seed_pts
                 if 0 <= px-xx < ww and 0 <= py-yy < hh]
        pieces = _split_blob(comp, local)
        if not pieces:
            pieces = [(comp, None)]
        for reg, seed in pieces:
            car = _region_to_car(reg, xx+x0, yy+y0,
                                 patch[yy:yy+hh, xx:xx+ww], cfg["classifier"])
            if car is None:
                continue
            if seed is not None:
                car["x"] = int(seed[0])+xx+x0
                car["y"] = int(seed[1])+yy+y0
            elif car["area"] < 6000 and len(pieces) > 1:
                continue
            key = (car["x"]//20, car["y"]//20)
            if key in seen:
                continue
            seen.add(key)
            if len(pieces) > 1:
                car["split"] = True
            cars.append(car)
    return cars


def merge_overlapping_cars(cars):
    out, used = [], [False]*len(cars)
    for i, c in enumerate(cars):
        if used[i]:
            continue
        group, used[i] = [c], True
        for j in range(i+1, len(cars)):
            d = cars[j]
            if used[j] or d["color"] != c["color"]:
                continue
            ix = min(c["bx"]+c["bw"], d["bx"]+d["bw"])-max(c["bx"], d["bx"])
            iy = min(c["by"]+c["bh"], d["by"]+d["bh"])-max(c["by"], d["by"])
            if ix <= 8 or iy <= 8:
                continue
            if (c["x"]-d["x"])**2+(c["y"]-d["y"])**2 > 55**2:
                continue
            if ix*iy < 0.40*min(c["bw"]*c["bh"], d["bw"]*d["bh"]):
                continue
            group.append(d)
            used[j] = True
        if len(group) == 1:
            out.append(c)
            continue
        main = max(group, key=lambda x: x["area"])
        m = dict(main)
        m["bx"] = min(g["bx"] for g in group)
        m["by"] = min(g["by"] for g in group)
        m["bw"] = max(g["bx"]+g["bw"] for g in group)-m["bx"]
        m["bh"] = max(g["by"]+g["bh"] for g in group)-m["by"]
        m["area"] = sum(g["area"] for g in group)
        out.append(m)
    return out


def _pair_score(car, a, pad=18):
    bx0, by0 = car["bx"], car["by"]
    bx1, by1 = bx0+car["bw"], by0+car["bh"]
    ax, ay = a["x"], a["y"]
    if not (bx0-pad <= ax <= bx1+pad and by0-pad <= ay <= by1+pad):
        return None
    strict = 0 if (bx0 <= ax <= bx1 and by0 <= ay <= by1) else 1
    paint = a.get("paint")
    color_bad = 0 if (paint is None or paint == car["color"]) else 1
    d = (ax-(bx0+bx1)/2.0)**2+(ay-(by0+by1)/2.0)**2
    return (strict, color_bad, round(a.get("bg", 0.0), 2), d)


def assign_arrows(cars, arrows):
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


def cars_from_arrows(img, arrows, existing, hsv, cfg):
    out = []
    for a in arrows:
        x, y = int(a["x"]), int(a["y"])
        if any((x-c["x"])**2+(y-c["y"])**2 < 50**2
               for c in list(existing)+out):
            continue
        def box_dist(c):
            dx = max(c["bx"]-x, 0, x-c["bx"]-c["bw"])
            dy = max(c["by"]-y, 0, y-c["by"]-c["bh"])
            return (dx*dx+dy*dy)**0.5
        near_c = min(list(existing)+out, key=box_dist, default=None)
        near = box_dist(near_c) if near_c else 1e9
        if near_c and a.get("paint") == near_c["color"]:
            if near <= 26 or (near <= 40 and a.get("bg", 0.0) > 0.30):
                continue
        if near > 40 and 0.30 < a.get("bg", 0.0) <= 0.55:
            continue
        r = 26
        h, w = hsv.shape[:2]
        patch = hsv[max(0, y-r):min(h, y+r+1), max(0, x-r):min(w, x+r+1)].reshape(-1, 3)
        color = paint_color(patch, cfg["classifier"])
        if color is None:
            continue
        d = a.get("dir", "up")
        bw, bh = (78, 150) if d in ("up", "down") else (
            (150, 78) if d in ("left", "right") else (125, 125))
        out.append({"x": x, "y": y, "bx": x-bw//2, "by": y-bh//2,
                    "bw": bw, "bh": bh, "color": color, "area": bw*bh,
                    "obb": None, "dir": d, "vec": a.get("vec", pf.DIR_VEC[d]),
                    "axis": a.get("axis", 0.0), "from_arrow": True})
    return out


# ---------- 可开出判定：车辆足迹占用图 + 分层射线 ----------
CAR_LEN, CAR_WID, CAR_LEN_BUS = 118.0, 72.0, 155.0
EXIT_RAY_TIERS = ((0.0, -0.20, 0.20), (0.0, -0.12, 0.12))


def _car_vec(car):
    v = car.get("vec")
    if v and len(v) >= 2:
        return float(v[0]), float(v[1])
    return pf.DIR_VEC.get(car.get("dir"), (0.0, -1.0))


def _img_scale(shape):
    h, w = shape[:2]
    return ((w/1080.0)+(h/2400.0))/2.0


def _angle_dist(a, b):
    d = abs((float(a)-float(b)) % 180.0)
    return min(d, 180.0-d)


def _car_size(car, shape):
    s = _img_scale(shape)
    sp = car.get("spans")
    if sp and car.get("dir") in ("up", "down", "left", "right"):
        ux, uy = _car_vec(car)
        deg = np.degrees(np.arctan2(uy, ux)) % 180.0
        axis = min(sp, key=lambda d: _angle_dist(d, deg))
        L = sp[axis][0]/s
        if L > CAR_LEN_BUS:
            return min(L, 250.0)*s, CAR_WID*s
    return CAR_LEN*s, CAR_WID*s


def _car_center(car):
    return (float(car["bx"])+float(car["bw"])/2.0,
            float(car["by"])+float(car["bh"])/2.0)


def car_footprint(car, shape, board, shrink=0.0):
    ux, uy = _car_vec(car)
    px, py = -uy, ux
    L, W = _car_size(car, shape)
    hl, hw = max(4.0, L/2.0-shrink), max(4.0, W/2.0-shrink)
    cx, cy = _car_center(car)
    return np.array([[cx+sx*hl*ux+sy*hw*px, cy+sx*hl*uy+sy*hw*py]
                     for sx, sy in ((1, 1), (1, -1), (-1, -1), (-1, 1))], np.int32)


def build_occupancy(cars, shape, board, obstacles=None):
    h, w = shape[:2]
    occ = np.zeros((h, w), np.int32)
    for i, c in enumerate(cars):
        cv2.fillPoly(occ, [car_footprint(c, shape, board, shrink=3)], i+1)
    for j, o in enumerate(obstacles or []):
        cv2.rectangle(occ, (o["bx"]-2, o["by"]-2),
                      (o["bx"]+o["bw"]+2, o["by"]+o["bh"]+2), 500+j, -1)
    return occ


def _edge_dist(car, shape, board, off=0.0):
    ux, uy = _car_vec(car)
    px, py = -uy, ux
    cx, cy = _car_center(car)
    cx, cy = cx+px*off, cy+py*off
    x0, y0, x1, y1 = box_px(shape, board)
    cand = []
    if ux > 1e-6:
        cand.append((x1-cx)/ux)
    if ux < -1e-6:
        cand.append((x0-cx)/ux)
    if uy > 1e-6:
        cand.append((y1-cy)/uy)
    if uy < -1e-6:
        cand.append((y0-cy)/uy)
    return max(0.0, min(cand)) if cand else 0.0


def _ray_scan(car, idx, occ, shape, board, off):
    ux, uy = _car_vec(car)
    px, py = -uy, ux
    ccx, ccy = _car_center(car)
    cx, cy = ccx+px*off, ccy+py*off
    x0, y0, x1, y1 = box_px(shape, board)
    h, w = occ.shape[:2]
    d = _edge_dist(car, shape, board, off)
    t = _car_size(car, shape)[0]/2.0
    while t < d:
        x, y = int(cx+ux*t), int(cy+uy*t)
        if not (x0 <= x < x1 and y0 <= y < y1):
            return True, t, None
        if 0 <= x < w and 0 <= y < h:
            v = int(occ[y, x])
            if v != 0 and v != idx+1:
                return False, t, v-1
        t += 5.0
    return True, d, None


def exit_scan(car, idx, occ, shape, board):
    wid = _car_size(car, shape)[1]
    last = (False, len(EXIT_RAY_TIERS)-1, 0.0, None)
    for tier, offs in enumerate(EXIT_RAY_TIERS):
        ok, clear, blocker = True, 1e9, None
        for off in offs:
            r_ok, r_clear, r_blocker = _ray_scan(car, idx, occ, shape, board, off*wid)
            if not r_ok:
                ok, clear, blocker = False, r_clear, r_blocker
                break
            clear = min(clear, r_clear)
        if ok:
            return True, tier, (0.0 if clear > 1e8 else clear), None
        last = (False, tier, clear, blocker)
    return last


def detect_gray_obstacles(img, hsv, cfg):
    """低饱和灰?车：不可送客但占位。"""
    x0, y0, x1, y1 = region_px(img, cfg["board"])
    sat, val = hsv[:, :, 1], hsv[:, :, 2]
    m = ((sat < 25) & (val > 80) & (val < 190)).astype(np.uint8)
    m[:y0+8, :] = m[y1-8:, :] = 0
    m[:, :x0+8] = m[:, x1-8:] = 0
    m = cv2.morphologyEx(m, cv2.MORPH_CLOSE, np.ones((7, 7), np.uint8))
    n, _, stats, cents = cv2.connectedComponentsWithStats(m, 8)
    out = []
    for i in range(1, n):
        x, y, w, h, area = stats[i]
        if area < 1800 or area > 30000:
            continue
        if max(w, h) < 70 or min(w, h) < 32 or max(w, h) > 230:
            continue
        if w/float(h) > 3.5 or h/float(w) > 3.5:
            continue
        if area < 0.35*w*h:
            continue
        cx, cy = float(cents[i][0]), float(cents[i][1])
        if not (x0+20 <= cx <= x1-20 and y0+20 <= cy <= y1-20):
            continue
        out.append({"bx": int(x), "by": int(y), "bw": int(w), "bh": int(h),
                    "x": cx, "y": cy, "area": int(area)})
    return out


# ---------- 顶部目标与接驳位 ----------
def match_template(img, cfg, name, box, threshold, nms, offset=(0, 0)):
    tpl = load_template(cfg, name)
    if tpl is None:
        return []
    x0, y0, x1, y1 = region_px(img, box)
    search = img[y0:y1, x0:x1]
    if tpl.shape[0] > search.shape[0] or tpl.shape[1] > search.shape[1]:
        return []
    res = cv2.matchTemplate(search, tpl, cv2.TM_CCOEFF_NORMED)
    sx, sy = img.shape[1]/1080.0, img.shape[0]/2400.0
    dx, dy = int(offset[0]*sx), int(offset[1]*sy)
    pts = []
    for y, x in zip(*np.where(res >= threshold)):
        px = int(x+tpl.shape[1]/2+x0)+dx
        py = int(y+tpl.shape[0]/2+y0)+dy
        if all((px-a)**2+(py-b)**2 > nms**2 for a, b in pts):
            pts.append((px, py))
    return pts


def detect_slots(img, cfg):
    if cfg.get("slot_mode") == "color":
        hsv = cv2.cvtColor(img, cv2.COLOR_BGR2HSV)
        return detect_empty_slots_by_color(img, hsv, cfg)
    return match_template(img, cfg, cfg["slot_tpl"], cfg["dock"],
                          cfg["slot_threshold"], cfg["slot_nms"])


def detect_empty_slots_by_color(img, hsv, cfg):
    """dock 空停泊位：浅紫底 + 白虚线框，用 HSV 连通域检测（虚线倾斜，模板不稳）。"""
    x0, y0, x1, y1 = region_px(img, cfg["dock"])
    patch = hsv[y0:y1, x0:x1]
    lo, hi = cfg["slot_hue"]
    m = ((patch[:, :, 0] >= lo) & (patch[:, :, 0] <= hi) &
         (patch[:, :, 1] >= cfg["slot_smin"]) & (patch[:, :, 1] <= cfg["slot_smax"]) &
         (patch[:, :, 2] >= cfg["slot_vmin"])).astype(np.uint8)
    m = cv2.morphologyEx(m, cv2.MORPH_CLOSE, np.ones((7, 7), np.uint8))
    n, _, stats, cents = cv2.connectedComponentsWithStats(m, 8)
    pts = []
    amin, amax = cfg["slot_area"]
    smin, smax = cfg["slot_side"]
    for i in range(1, n):
        x, y, w, h, area = stats[i]
        if not (amin <= area <= amax) or not (smin <= w <= smax):
            continue
        if not (smin <= h <= smax):
            continue
        pts.append((int(cents[i][0])+x0, int(cents[i][1])+y0))
    return sorted(pts)


def _screw_ring_stats(hsv, cx, cy, r1, r2, cfg):
    """螺丝图标内/外圆环的白、橙占比。"""
    pad = int(r2) + 2
    patch = hsv[max(0, cy-pad):cy+pad+1, max(0, cx-pad):cx+pad+1]
    if patch.shape[:2] != (2*pad+1, 2*pad+1):
        return None
    ys, xs = np.mgrid[-pad:pad+1, -pad:pad+1]
    rr = np.sqrt(xs**2+ys**2)
    sel = (rr >= r1) & (rr <= r2)
    if not sel.any():
        return None
    px = patch[sel]
    h, s, v = px[:, 0], px[:, 1], px[:, 2]
    oh, ol = cfg["screw_hue"]
    return {
        "white": float(((s < 60) & (v > 215)).mean()),
        "orange": float(((h >= oh) & (h <= ol) &
                         (s > cfg["screw_smin"]) & (v > cfg["screw_vmin"])).mean()),
    }


def detect_screw_unlock_slots(img, cfg):
    """dock 解锁按钮：橙色螺丝头 + 白色圆角托底，两层环形校验排除车顶橙点。"""
    x0, y0, x1, y1 = region_px(img, cfg["dock"])
    patch = img[y0:y1, x0:x1]
    hsv = cv2.cvtColor(patch, cv2.COLOR_BGR2HSV)
    oh, ol = cfg["screw_hue"]
    m = ((hsv[:, :, 0] >= oh) & (hsv[:, :, 0] <= ol) &
         (hsv[:, :, 1] > cfg["screw_smin"]) & (hsv[:, :, 2] > cfg["screw_vmin"]))
    m = cv2.morphologyEx(m.astype(np.uint8), cv2.MORPH_OPEN, np.ones((3, 3), np.uint8))
    n, _, stats, cents = cv2.connectedComponentsWithStats(m)
    pts = []
    amin, amax = cfg["screw_area"]
    smin, smax = cfg["screw_side"]
    for i in range(1, n):
        x, y, w, h, area = stats[i]
        if not (amin <= area <= amax):
            continue
        if not (smin <= w <= smax and smin <= h <= smax):
            continue
        if not (0.6 <= w/float(h) <= 1.7):
            continue
        if area/float(w*h) < cfg["screw_fill"]:
            continue
        cx, cy = int(cents[i][0]), int(cents[i][1])
        inner = _screw_ring_stats(hsv, cx, cy, 13, 20, cfg)
        outer = _screw_ring_stats(hsv, cx, cy, 21, 30, cfg)
        if not inner or not outer:
            continue
        if not (inner["white"] >= 0.85 and inner["orange"] <= 0.05 and
                outer["orange"] <= 0.10 and outer["white"] >= 0.55):
            continue
        pts.append((cx+x0, cy+y0))
    return _dedup_x(pts, 60)


def _dedup_x(pts, min_gap):
    out = []
    for p in sorted(pts):
        if all(abs(p[0]-q[0]) > min_gap for q in out):
            out.append(p)
    return out


def detect_unlock_slots(img, cfg):
    if cfg.get("unlock_mode") == "screw":
        return detect_screw_unlock_slots(img, cfg)
    return match_template(img, cfg, cfg["unlock_tpl"], cfg["dock"],
                          cfg["unlock_threshold"], max(30, int(70*img.shape[1]/1080.0)),
                          cfg["unlock_offset"])


def detect_dock_colors(img, hsv, cfg):
    x0, y0, x1, y1 = region_px(img, cfg["dock"])
    patch = hsv[y0:y1, x0:x1]
    sat, val = patch[:, :, 1], patch[:, :, 2]
    m = ((sat > 90) & (val > 85)).astype(np.uint8)
    m = cv2.morphologyEx(m, cv2.MORPH_CLOSE,
                         cv2.getStructuringElement(cv2.MORPH_RECT, (9, 9)))
    n, lab, stats, cents = cv2.connectedComponentsWithStats(m)
    cars = []
    for i in range(1, n):
        x, y, w, h, area = stats[i]
        if area < 1500 or w < 35 or h < 35 or w > 260 or h > 260:
            continue
        if cfg["slug"] == "ring" and int(cents[i][0])+x0 < 160:
            continue
        ys, xs = np.where(lab == i)
        if xs.size < 100:
            continue
        color = paint_color(patch[ys, xs], cfg["classifier"])
        if color is None:
            continue
        cars.append({"x": int(cents[i][0])+x0, "y": int(cents[i][1])+y0,
                     "bx": x+x0, "by": y+y0, "bw": w, "bh": h,
                     "color": color, "area": int(area)})
    return {"colors": sorted(set(c["color"] for c in cars)), "cars": cars}


def detect_dock_car_colors(img, hsv, cfg):
    """dock 停泊位车色：高饱和彩色块，排除浅紫空槽(S~63)与浅蓝背景(S~120)。"""
    x0, y0, x1, y1 = region_px(img, cfg["dock"])
    patch = hsv[y0:y1, x0:x1]
    m = ((patch[:, :, 1] > 140) & (patch[:, :, 2] > 100)).astype(np.uint8)
    m = cv2.morphologyEx(m, cv2.MORPH_CLOSE, np.ones((9, 9), np.uint8))
    n, lab, stats, cents = cv2.connectedComponentsWithStats(m)
    cars = []
    for i in range(1, n):
        x, y, w, h, area = stats[i]
        if area < 2500 or w < 40 or h < 50 or area > 60000:
            continue
        ys, xs = np.where(lab == i)
        color = paint_color(patch[ys, xs], cfg["classifier"])
        if color is None:
            continue
        cars.append({"x": int(cents[i][0])+x0, "y": int(cents[i][1])+y0,
                     "bx": x+x0, "by": y+y0, "bw": w, "bh": h,
                     "color": color, "area": int(area)})
    return {"colors": sorted(set(c["color"] for c in cars)), "cars": cars}


def detect_queue(img, cfg):
    """顶部乘客队列：按头部采样行切颜色段，取队首。"""
    if not cfg["queue"]:
        return {"colors": [], "head": None, "seq": [], "head_side": "left"}
    qx0, qy0, qx1, qy1 = region_px(img, cfg["queue"])
    hsv = cv2.cvtColor(img, cv2.COLOR_BGR2HSV)
    def segs(valid):
        xs = np.where(valid)[0]
        if xs.size == 0:
            return []
        out, s, prev = [], int(xs[0]), int(xs[0])
        for xv in xs[1:]:
            xv = int(xv)
            if xv-prev > 3:
                out.append((s, prev)); s = xv
            prev = xv
        out.append((s, prev))
        return [(a, b) for a, b in out if 14 <= b-a+1 <= 48]
    best = None
    for yy in range(qy0, qy1):
        row = hsv[yy, qx0:qx1]
        valid = (row[:, 1] > 85) & (row[:, 2] > 85)
        ss = segs(valid)
        if best is None or len(ss) > best[0]:
            best = (len(ss), yy, valid, ss)
    if best is None or not best[3]:
        return {"colors": [], "head": None, "seq": [], "head_side": "left"}
    _, yy, _, ss = best
    seq = []
    for a, b in ss:
        cx = (a+b)//2+qx0
        patch = hsv[max(0, yy-2):yy+6, max(0, cx-3):cx+4]
        pm = (patch[:, :, 1] > 80) & (patch[:, :, 2] > 80)
        if pm.sum() < 3:
            continue
        vals = [float(np.median(patch[:, :, i][pm])) for i in range(3)]
        color = cfg["classifier"](*vals)
        if color:
            seq.append({"x": cx, "y": yy, "color": color})
    colors = [s["color"] for s in seq]
    return {"colors": colors, "head": colors[0] if colors else None,
            "seq": seq, "head_side": "left"}


# 左上角设置/暂停按钮搜索区（相对画面宽高），用于游戏类型识别与「是否在对局」
DETECT_BOX = (0.0, 0.0, 0.22, 0.25)


def is_game(img, cfg):
    """左上角设置按钮命中即在对局；亮度校验排除弹窗黑幕下的误匹配。"""
    tpl = load_template(cfg, cfg.get("detect_tpl"))
    if tpl is None:
        return True  # 未配置模板的玩法沿用旧行为，不阻断
    x0, y0, x1, y1 = region_px(img, DETECT_BOX)
    search = img[y0:y1, x0:x1]
    if search.size == 0 or tpl.shape[0] > search.shape[0] or tpl.shape[1] > search.shape[1]:
        return False
    tpl_v = float(cv2.cvtColor(tpl, cv2.COLOR_BGR2HSV)[:, :, 2].mean())
    res = cv2.matchTemplate(search, tpl, cv2.TM_CCOEFF_NORMED)
    for y, x in zip(*np.where(res >= 0.75)):
        patch = search[y:y+tpl.shape[0], x:x+tpl.shape[1]]
        if patch.shape[:2] != tpl.shape[:2]:
            continue
        if float(cv2.cvtColor(patch, cv2.COLOR_BGR2HSV)[:, :, 2].mean()) >= tpl_v*0.75:
            return True
    return False


def detect_popups(img, cfg):
    """返回 (复活, 结算, 礼包×坐标)；未配置的模板返回 False/None。"""
    def hit(name, threshold):
        tpl = load_template(cfg, name)
        if tpl is None:
            return False
        res = cv2.matchTemplate(img, tpl, cv2.TM_CCOEFF_NORMED)
        return float(res.max()) >= threshold
    revive = hit(cfg["revive"], 0.80)
    end = hit(cfg["end"], 0.75)
    gift = None
    if cfg["gift_x"]:
        tpl = load_template(cfg, cfg["gift_x"])
        gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
        if tpl is not None and float(gray.mean()) <= 140 and not revive:
            x0, y0, x1, y1 = region_px(img, cfg["gift_search"])
            search = img[y0:y1, x0:x1]
            if tpl.shape[:2] <= search.shape[:2]:
                res = cv2.matchTemplate(search, tpl, cv2.TM_CCOEFF_NORMED)
                _, maxv, _, loc = cv2.minMaxLoc(res)
                if maxv >= 0.72:
                    gift = (int(x0+loc[0]+tpl.shape[1]/2),
                            int(y0+loc[1]+tpl.shape[0]/2))
    return revive, end, gift


def detect_unlock_confirm(img, cfg):
    tpl = load_template(cfg, cfg["confirm"])
    if tpl is None:
        return None
    res = cv2.matchTemplate(img, tpl, cv2.TM_CCOEFF_NORMED)
    _, maxv, _, loc = cv2.minMaxLoc(res)
    if maxv < 0.72:
        return None
    return (int(loc[0]+tpl.shape[1]/2), int(loc[1]+tpl.shape[0]/2))


def pick_tap_point(car, hsv_img):
    cx, cy = int(car["x"]), int(car["y"])
    bx, by, bw, bh = car["bx"], car["by"], car["bw"], car["bh"]
    my_hue = pf.CAR_HUE.get(car["color"], 0)
    ux, uy = car.get("vec", (0.0, -1.0))
    short = max(10, min(bw, bh)//5)
    cand = [(cx, cy)]
    for k in (0.5, 1.0):
        cand += [(int(cx-ux*short*k), int(cy-uy*short*k)),
                 (int(cx+uy*short*k), int(cy+ux*short*k)),
                 (int(cx-uy*short*k), int(cy+ux*short*k))]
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


def analyze(img, cfg):
    hsv = cv2.cvtColor(img, cv2.COLOR_BGR2HSV)
    arrows = detect_arrows(img, hsv, cfg)
    cars = detect_cars(img, hsv, arrows, cfg)
    cars = merge_overlapping_cars(cars)
    owner, used = assign_arrows(cars, arrows)
    for ci, c in enumerate(cars):
        ai = owner.get(ci)
        if ai is not None:
            a = arrows[ai]
            c["dir"] = a["dir"]
            c["vec"] = a.get("vec", pf.DIR_VEC.get(a["dir"], (0.0, -1.0)))
            c["axis"] = a.get("axis", 0.0)
        else:
            d, _ = _detect_direction_fallback(c, img, hsv)
            c["dir"] = d
            c["vec"] = pf.DIR_VEC[d]
            c["axis"] = 0.0 if d in ("left", "right") else 90.0
    if cfg.get("car_mode") != "by_color":
        cars += cars_from_arrows(img, [a for i, a in enumerate(arrows) if i not in used],
                                 cars, hsv, cfg)
    obstacles = detect_gray_obstacles(img, hsv, cfg)
    occ = build_occupancy(cars, img.shape, cfg["board"], obstacles)
    for i, c in enumerate(cars):
        ok, tier, clear, blocker = exit_scan(c, i, occ, img.shape, cfg["board"])
        c["can_exit"] = ok
        c["exit_tier"] = tier
        c["exit_clear"] = int(clear)
        c["exit_blocker"] = blocker
        c["tap"] = pick_tap_point(c, hsv)
    # 外形识别：带数字/? 的车头车归为 special，不可开出；容量由车身大小定
    if cfg.get("shape_match", True):
        for c in cars:
            shape, score = shapes.classify(c, img, cfg["slug"])
            c["shape"] = shape or "unknown"
            c["shape_score"] = round(score, 3)
            c["capacity"] = shapes.capacity_of(c, shape, img.shape)
            if shape == "special":
                c["color"] = "special"
                c["can_exit"] = False
    if cfg["target_mode"] == "dock":
        target = (detect_dock_car_colors(img, hsv, cfg) if cfg["slug"] == "dock"
                  else detect_dock_colors(img, hsv, cfg))
        target["head"] = None
    else:
        target = detect_queue(img, cfg)
        target["cars"] = []
    revive, end, gift = detect_popups(img, cfg)
    claim = close = None
    if cfg.get("claim_tpl"):
        hits = match_template(img, cfg, cfg["claim_tpl"],
                              (0, 0.50, 1, 0.82), 0.70, 60)
        claim = hits[0] if hits else None
    if cfg.get("close_tpl"):
        hits = match_template(img, cfg, cfg["close_tpl"],
                              (0.75, 0.18, 1, 0.42), 0.70, 60)
        close = hits[0] if hits else None
    return {"cars": cars, "target": target, "obstacles": obstacles,
            "empty_slots": detect_slots(img, cfg),
            "unlock_slots": detect_unlock_slots(img, cfg),
            "tilt": tilt_info(arrows), "arrows": len(arrows),
            "revive": revive, "end": end, "gift_x": gift,
            "claim": claim, "close": close, "popup": bool(claim or close),
            "is_game": is_game(img, cfg), "confirm": detect_unlock_confirm(img, cfg)}


def find_return_point(img, cfg):
    """dock 广告落地页右上角红袋「点击立即返回」，供 exit_ad 的 return_point_fn 使用。"""
    if not cfg.get("return_tpl"):
        return None
    hits = match_template(img, cfg, cfg["return_tpl"],
                          (0.70, 0.15, 1, 0.40), 0.70, 60)
    return hits[0] if hits else None


def _detect_direction_fallback(car, img, hsv):
    bx, by, bw, bh = car["bx"], car["by"], car["bw"], car["bh"]
    white = ((hsv[:, :, 1] < 60) & (hsv[:, :, 2] > 235)).astype(np.uint8)
    roi = white[by:by+bh, bx:bx+bw]
    if bw >= bh:
        proj = roi.sum(axis=0)
        mid = bw/2.0
        ws, xs = proj[2:bw-2], np.arange(2, bw-2)
        c = float((xs*ws).sum()/ws.sum()) if ws.sum() else mid
        return ("right" if c >= mid else "left"), round(c, 1)
    proj = roi.sum(axis=1)
    mid = bh/2.0
    ws, ys = proj[2:bh-2], np.arange(2, bh-2)
    c = float((ys*ws).sum()/ws.sum()) if ws.sum() else mid
    return ("down" if c >= mid else "up"), round(c, 1)


def annotate(img, result, cfg, picks=None):
    vis = img.copy()
    for c in result["cars"]:
        col = pf.DRAW.get(c["color"], (150, 150, 150))
        cv2.rectangle(vis, (c["bx"], c["by"]), (c["bx"]+c["bw"], c["by"]+c["bh"]), col, 2)
        cv2.putText(vis, pf.DIR_ARROW.get(c.get("dir"), "?"), (c["x"]-6, c["y"]+6),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.5, (0, 0, 0), 2)
        vec = c.get("vec")
        if vec:
            ex, ey = int(c["x"]+vec[0]*22), int(c["y"]+vec[1]*22)
            cv2.line(vis, (int(c["x"]), int(c["y"])), (ex, ey), (255, 0, 255), 2)
            cv2.circle(vis, (ex, ey), 3, (255, 0, 255), -1)
        if c.get("shape") == "special":
            cv2.rectangle(vis, (c["bx"]-2, c["by"]-2),
                          (c["bx"]+c["bw"]+2, c["by"]+c["bh"]+2), (0, 0, 255), 3)
            cv2.putText(vis, "S:%d" % c.get("capacity", 0), (c["x"]-18, c["by"]-8),
                        cv2.FONT_HERSHEY_SIMPLEX, 0.5, (0, 0, 255), 2)
        elif c.get("can_exit"):
            cv2.circle(vis, (c["x"], c["y"]), 44, (60, 200, 60), 4)
    for o in result.get("obstacles", []):
        cv2.rectangle(vis, (o["bx"], o["by"]), (o["bx"]+o["bw"], o["by"]+o["bh"]),
                      (190, 190, 190), 2)
        cv2.putText(vis, "?", (o["bx"]+4, o["by"]+18),
                    cv2.FONT_HERSHEY_SIMPLEX, 0.6, (190, 190, 190), 2)
    for s in result["target"].get("seq", []):
        col = pf.DRAW.get(s["color"], (150, 150, 150))
        cv2.circle(vis, (s["x"], s["y"]), 8, col, -1)
    for d in result["target"].get("cars", []):
        col = pf.DRAW.get(d["color"], (150, 150, 150))
        cv2.circle(vis, (d["x"], d["y"]), 22, col, 3)
    if picks:
        for i, p in enumerate(picks, 1):
            cv2.rectangle(vis, (p["bx"]-4, p["by"]-4),
                          (p["bx"]+p["bw"]+4, p["by"]+p["bh"]+4), (0, 255, 0), 4)
            cv2.putText(vis, str(i), (p["bx"]-4, max(0, p["by"]-10)),
                        cv2.FONT_HERSHEY_SIMPLEX, 0.7, (0, 255, 0), 2)
    for x, y in result.get("unlock_slots", []):
        cv2.rectangle(vis, (int(x)-40, int(y)-40), (int(x)+40, int(y)+40),
                      (0, 0, 255), 3)
    for x, y in result.get("empty_slots", []):
        cv2.circle(vis, (int(x), int(y)), 18, (255, 0, 255), 2)
    if result.get("claim"):
        cx, cy = result["claim"]
        cv2.putText(vis, "CLAIM", (int(cx)-40, int(cy)), cv2.FONT_HERSHEY_SIMPLEX,
                    0.7, (0, 200, 0), 2)
    return vis
