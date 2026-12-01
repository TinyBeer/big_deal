#!/usr/bin/env python3
"""熊猫乐园浏览任务自动机：任务面板 → 去浏览 → 浮窗完成 → 返回面板。"""
import argparse
import os
import subprocess
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))  # tools/
import panda_vision as pv  # noqa: E402
from common.adb import detect_device, key_back, tap  # noqa: E402
from common.notify import add_notify_args, notify_phone, send_notify  # noqa: E402
from common.screen import grab  # noqa: E402

TOOL_NAME = "熊猫乐园浏览任务"


def shot(serial, path=None):
    img = grab(serial, check=True)
    if path is not None:
        pv.annotate(img.copy(), {}, path)
    return img


def open_panel(serial):
    img = shot(serial)
    if pv.find_one(img, "task_button", 0.92):
        tap(135, 2190, serial, touch=True)
        time.sleep(1.2)
        return True
    if pv.find_one(img, "browse_button", 0.92):
        return True
    key_back(serial)
    time.sleep(1.2)
    img = shot(serial)
    close = pv.find_one(img, "exit_close", 0.9)
    if close:
        tap(close[0], close[1], serial, touch=True)
        time.sleep(1.0)
        img = shot(serial)
    if pv.find_one(img, "task_button", 0.92):
        tap(135, 2190, serial, touch=True)
        time.sleep(1.2)
        return True
    return False


def ensure_daily_tab(serial):
    img = shot(serial)
    hit = pv.find_one(img, "daily_tab", 0.9)
    if hit:
        tap(hit[0], hit[1], serial, touch=True)
        time.sleep(0.8)
    return True


def scroll_top(serial):
    cmd = ["adb", "-s", serial, "shell", "input", "swipe",
           "540", "1150", "540", "1900", "350"]
    for _ in range(5):
        subprocess.run(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        time.sleep(0.4)


def scroll_down(serial):
    cmd = ["adb", "-s", serial, "shell", "input", "swipe",
           "540", "1900", "540", "1150", "400"]
    subprocess.run(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    time.sleep(0.6)


def visible_browse(serial, threshold=0.92):
    return pv.match(shot(serial), "browse_button", threshold, top=10)


def handle_modal(serial, img, debug_dir=None):
    """完成弹窗：点击领取 → 我知道了。返回是否处理过。"""
    hit = pv.find_one(img, "claim_button", 0.92)
    if hit:
        tap(hit[0], hit[1], serial, touch=True)
        print("  点击领取", flush=True)
        time.sleep(1.0)
        img = shot(serial)
    hit = pv.find_one(img, "know_button", 0.92)
    if hit:
        tap(hit[0], hit[1], serial, touch=True)
        print("  关闭获得薪酬弹窗", flush=True)
        time.sleep(0.8)
        return True
    return False


def run_task(serial, hit, args):
    x, y = hit[:2]
    tap(x, y, serial, touch=True)
    print("  去浏览 @(%d,%d)，等待 %.1fs" % (x, y, args.dwell), flush=True)
    time.sleep(args.dwell)
    return True


def back_to_panel(serial):
    key_back(serial)
    time.sleep(1.2)
    img = shot(serial)
    close = pv.find_one(img, "exit_close", 0.9)
    if close:
        tap(close[0], close[1], serial, touch=True)
        time.sleep(1.0)
        img = shot(serial)
    if not visible_browse(serial) and not pv.find_one(img, "task_button", 0.92):
        open_panel(serial)
        ensure_daily_tab(serial)


def auto_run(args):
    serial = args.device or detect_device()
    if not serial:
        print("未找到 adb 设备", file=sys.stderr)
        return 1
    done = 0
    try:
        if not open_panel(serial):
            print("当前页面既无任务按钮也无浏览按钮，退出", file=sys.stderr)
            return 1
        ensure_daily_tab(serial)
        scroll_top(serial)
        idle = 0
        for _ in range(1 if args.once else args.max_scroll):
            hits = visible_browse(serial)
            if not hits:
                idle += 1
                if idle >= 3:
                    break
                scroll_down(serial)
                continue
            idle = 0
            if args.dry_run:
                print("[dry] 可点击去浏览 %d 处: %s" % (len(hits), hits), flush=True)
                break
            hit = hits[0]
            if run_task(serial, hit, args):
                done += 1
            else:
                print("  任务超时，按返回继续", flush=True)
            back_to_panel(serial)
            # 已完成项变成「继续浏览」，继续扫描当前屏
        print("完成 %d 个浏览任务" % done, flush=True)
    except Exception as exc:
        msg = "浏览任务失败：%s" % exc
        print(msg, file=sys.stderr, flush=True)
        if args.notify:
            notify_phone(msg, serial, tool_name=TOOL_NAME, tool_slug="panda_browse")
        return 1
    if args.notify and not args.dry_run:
        send_notify("完成 %d 个浏览任务" % done, args, TOOL_NAME, tool_slug="panda_browse")
    return 0


def main():
    ap = argparse.ArgumentParser(description="熊猫乐园浏览任务自动化")
    ap.add_argument("--device", help="adb 设备序列号")
    ap.add_argument("--dry-run", action="store_true", help="只识别不点击")
    ap.add_argument("--once", action="store_true", help="只执行一个浏览任务")
    ap.add_argument("--dwell", type=float, default=12, help="单个任务固定停留秒数")
    ap.add_argument("--poll", type=float, default=1.0, help="浮窗轮询间隔")
    ap.add_argument("--max-scroll", type=int, default=12, help="最多扫描轮数")
    add_notify_args(ap, "panda_browse", TOOL_NAME, default_message="浏览任务完成")
    args = ap.parse_args()
    sys.exit(auto_run(args))


if __name__ == "__main__":
    main()
