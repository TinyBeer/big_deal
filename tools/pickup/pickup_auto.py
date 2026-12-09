#!/usr/bin/env python3
"""共用自动主循环：抓图 -> 状态处理 -> 识别 -> 策略选车 -> 点击 -> 等稳定。"""
import argparse
import os
import sys
import time

import cv2

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.dirname(HERE))  # tools/
import pickup_vision as pv  # noqa: E402
import profiles as pf  # noqa: E402
import strategy as st  # noqa: E402
import game_detect  # noqa: E402
from common.adb import dump_ui, find_text_node, key_back, tap  # noqa: E402
from common.screen import grab  # noqa: E402
from common.notify import add_notify_args, send_notify  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
RETURN_TEXTS = ("立即返回", "返回游戏")
SECURITY_TEXTS = ("安全验证", "京东验证")
DISMISS_TEXTS = ("不了", "关闭", "下次再说", "跳过", "我知道了")
END_TEXTS = ("挑战失败", "挑战成功", "挑战完成", "再来一局")


def has_security(serial):
    return find_text_node(dump_ui(serial), SECURITY_TEXTS) is not None


def has_end_text(serial):
    return find_text_node(dump_ui(serial), END_TEXTS) is not None


def wait_for_user(serial, timeout, cfg):
    deadline = time.time()+timeout
    while time.time() < deadline:
        time.sleep(2)
        if has_security(serial):
            continue
        img = grab(serial)
        if find_text_node(dump_ui(serial), RETURN_TEXTS):
            continue
        if img is not None and float(img.mean()) > 30:
            return True
    return False


def watch_ad_return(serial, wait, timeout, cfg):
    time.sleep(wait)
    start = time.time()
    while time.time()-start < max(0, timeout-wait):
        found = find_text_node(dump_ui(serial), RETURN_TEXTS)
        if found:
            pos, _ = found
            tap(pos[0], pos[1], serial, touch=True)
            time.sleep(1.5)
        img = grab(serial)
        if img is not None and float(img.mean()) > 25:
            if cfg.get("game_mark"):
                if pv.is_game(img, cfg):
                    return True
            else:
                res = pv.analyze(img, cfg)
                if res["cars"]:
                    return True
        time.sleep(1)
    img = grab(serial)
    if img is not None and cfg.get("game_mark") and pv.is_game(img, cfg):
        return True
    if has_security(serial):
        return False
    key_back(serial)
    return False


def dismiss_popup(serial):
    found = find_text_node(dump_ui(serial), DISMISS_TEXTS)
    if found:
        pos, _ = found
        tap(pos[0], pos[1], serial, touch=True)
        time.sleep(0.6)
        return True
    return False


def wait_stable(serial, min_wait, max_wait):
    time.sleep(min_wait)
    prev, img, start = None, None, time.time()
    while time.time()-start < max_wait:
        img = grab(serial)
        if img is None:
            time.sleep(0.15)
            continue
        small = cv2.resize(cv2.cvtColor(img, cv2.COLOR_BGR2GRAY), (270, 600))
        if prev is not None and np_mean_diff(small, prev) < 0.012:
            break
        prev = small
        time.sleep(0.15)
    return img if img is not None else grab(serial)


def np_mean_diff(a, b):
    import numpy as np
    return float(np.mean(cv2.absdiff(a, b)))/255.0


def unlock_all_docks(serial, args, cfg):
    unlocked = 0
    for _ in range(args.max_unlock+2):
        if has_security(serial):
            if not wait_for_user(serial, args.security_timeout, cfg):
                break
        img = grab(serial)
        if img is None:
            time.sleep(1)
            continue
        slots = pv.detect_unlock_slots(img, cfg)
        if not slots:
            break
        x, y = slots[0]
        print("开局解锁 %d: (%d,%d)" % (unlocked+1, x, y), flush=True)
        if args.dry_run:
            return unlocked+1
        tap(x, y, serial)
        time.sleep(1.2)
        confirm = pv.detect_unlock_confirm(grab(serial), cfg)
        if confirm:
            tap(confirm[0], confirm[1], serial, touch=True)
            time.sleep(1.2)
        watch_ad_return(serial, args.ad_wait, args.ad_timeout, cfg)
        unlocked += 1
        time.sleep(args.settle)
    return unlocked


def auto_run(args):
    cfg = pf.get(args.profile)
    if getattr(args, "image", None):
        offline = cv2.imread(args.image)
        if offline is None:
            print("离线截图读取失败: %s" % args.image, flush=True)
            return
        args.dry_run = True
        args.no_unlock = True
        globals()["grab"] = lambda serial=None: offline
    pick, stop_fn = st.get(cfg)
    serial = args.device
    start = time.time()
    clicks = unlocked = 0
    stop_reason = ""
    if not args.no_unlock:
        unlocked = unlock_all_docks(serial, args, cfg)
        time.sleep(args.settle)
    if cfg["tilt_stop"] and not getattr(args, "allow_tilted", False):
        res = None
        for _ in range(3):
            img = wait_stable(serial, 0.2, 0.8)
            if img is None or float(img.mean()) < 15:
                continue
            res = pv.analyze(img, cfg)
            if res["cars"]:
                break
        if res and res.get("tilt", {}).get("tilted"):
            stop_reason = "检测到倾斜关卡，停止自动接客"
            print(stop_reason, flush=True)
    recent, failed = [], []
    no_effect = low_streak = ui_counter = 0
    while (not stop_reason and clicks < args.max_clicks
           and time.time()-start < args.max_seconds):
        img = grab(serial)
        if img is None or float(img.mean()) < 15:
            if has_security(serial):
                if not wait_for_user(serial, args.security_timeout, cfg):
                    break
                continue
            if find_text_node(dump_ui(serial), RETURN_TEXTS):
                watch_ad_return(serial, args.ad_wait, args.ad_timeout, cfg)
                continue
            time.sleep(1)
            continue
        revive, end, gift = pv.detect_popups(img, cfg)
        if revive or end:
            stop_reason = "复活/结算弹窗，停止"
            print(stop_reason, flush=True)
            break
        if gift:
            tap(gift[0], gift[1], serial, touch=True)
            time.sleep(0.8)
            continue
        if cfg.get("game_mark") and not pv.is_game(img, cfg):
            time.sleep(0.5)
            continue
        ui_counter += 1
        if ui_counter % args.ui_check_every == 0:
            if has_security(serial):
                if not wait_for_user(serial, args.security_timeout, cfg):
                    break
                continue
            if find_text_node(dump_ui(serial), RETURN_TEXTS):
                watch_ad_return(serial, args.ad_wait, args.ad_timeout, cfg)
                continue
            if dismiss_popup(serial):
                continue
        result = pv.analyze(img, cfg)
        if not result["cars"]:
            time.sleep(1)
            continue
        should, info = stop_fn(result, args, cfg)
        if should:
            low_streak += 1
            if low_streak >= getattr(args, "slot_confirm", 1):
                stop_reason = "空位不足（%s）" % info
                print(stop_reason, flush=True)
                break
        else:
            low_streak = 0
        now = time.time()
        recent = [(x, y, t) for x, y, t in recent if now-t < args.recent_seconds]
        failed = [(x, y, t) for x, y, t in failed if now-t < args.failed_seconds]

        def blocked(c):
            return any((c["x"]-x)**2+(c["y"]-y)**2 < 45**2
                       for x, y, _ in recent+failed)

        batch, mode = pick(result, cfg, args, blocked)
        if not batch and failed:
            failed.clear()
            batch, mode = pick(result, cfg, args, blocked)
        if not batch:
            stop_reason = "无可开出的车"
            print(stop_reason, flush=True)
            break
        print("状态: 车=%d 可开出=%d 选=%d辆(%s)" % (
            len(result["cars"]), sum(1 for c in result["cars"] if c["can_exit"]),
            len(batch), mode), flush=True)
        if args.dry_run:
            out = os.path.join(ROOT, "outputs", "pickup", cfg["slug"],
                               cfg["slug"]+"_dryrun.png")
            os.makedirs(os.path.dirname(out), exist_ok=True)
            cv2.imwrite(out, pv.annotate(img, result, cfg, batch))
            print("[dry] 标注图: "+out, flush=True)
            break
        for i, cand in enumerate(batch):
            tx, ty = cand["tap"]
            tap(tx, ty, serial)
            clicks += 1
            recent.append((cand["x"], cand["y"], time.time()))
            if i < len(batch)-1:
                time.sleep(getattr(args, "batch_gap", 0.35))
        after = wait_stable(serial, args.wait, args.max_wait)
        moved = False
        if after is not None:
            after_res = pv.analyze(after, cfg)
            if cfg["slug"] == "ring":
                moved = any(
                    not any(c["color"] == b["color"] and
                            (c["x"]-b["x"])**2+(c["y"]-b["y"])**2 <= 50**2
                            for c in after_res["cars"]) for b in batch)
            else:
                moved = (len(after_res["cars"]) < len(result["cars"]) or
                         after_res["target"]["colors"] != result["target"]["colors"])
        if moved:
            no_effect = 0
        else:
            no_effect += len(batch)
            for b in batch:
                failed.append((b["x"], b["y"], time.time()))
            if no_effect >= args.max_no_effect:
                stop_reason = "连续点击无响应"
                print(stop_reason, flush=True)
                break
        time.sleep(args.gap)
    message = ("%s；" % stop_reason if stop_reason else "") + \
              "解锁 %d 位，点击 %d 次，耗时 %.0fs" % (unlocked, clicks, time.time()-start)
    print("done: "+message, flush=True)
    if args.notify and not args.dry_run:
        send_notify(message, args, cfg["name"], tool_slug="pickup_"+cfg["slug"])


def main():
    # 先抓图判断游戏类型，再注册该玩法的专属参数（--profile 默认 auto）
    pre = argparse.ArgumentParser(add_help=False)
    pre.add_argument("--profile", choices=("auto", "ring", "parking"), default="auto")
    pre.add_argument("--image")
    pre.add_argument("--device")
    known, _ = pre.parse_known_args()
    if known.profile == "auto":
        import cv2
        from common.screen import grab
        img = cv2.imread(known.image) if known.image else grab(known.device)
        if img is None:
            print("抓图失败，无法自动判断游戏类型", flush=True)
            return
        detected, info = game_detect.detect(img)
        print("自动识别游戏: %s (%s)" % (detected, game_detect.describe(info)), flush=True)
        if detected is None:
            print("无法判断游戏类型，请用 --profile ring|parking 指定", flush=True)
            return
        known.profile = detected

    ap = argparse.ArgumentParser()
    ap.add_argument("--profile", choices=("auto", "ring", "parking"), default="auto")
    st.base_options(ap)
    if known.profile == "ring":
        st.ring_options(ap)
    else:
        st.parking_options(ap)
    add_notify_args(ap, "pickup", "接客工具", default_message='auto')
    args = ap.parse_args()
    args.profile = known.profile
    auto_run(args)


if __name__ == "__main__":
    main()
