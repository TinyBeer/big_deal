#!/usr/bin/env python3
"""螺丝三消 · 自动解锁与收集/释放。

先解锁顶部绿色「解锁盒子」（进广告 → 返回对局），再用已解锁箱子的颜色作为
目标色：有同色未遮挡螺丝就批量点击收集；没有时点一颗未遮挡螺丝释放挡板。

用法（统一入口见 quick.sh）：
  tools/screws/quick.sh --dry-run     # 只识别并演示第一步
  tools/screws/quick.sh --image shot.png --dry-run --skip-unlock
  tools/screws/quick.sh               # 默认：解锁 → 收集/释放循环
  tools/screws/quick.sh --unlock-only # 只解锁，不做收集点击
"""
import argparse
import os
import sys
import time

import cv2
import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))  # tools/
import screw_vision as sv  # noqa: E402
from common.adb import dump_ui, find_text_node, key_back, tap  # noqa: E402
from common.notify import add_notify_args, notify_phone, send_notify  # noqa: E402

RETURN_TEXTS = ("点击立即返回", "立即返回", "返回游戏")
SECURITY_TEXTS = ("安全验证", "京东验证")
TOOL_NAME = "螺丝收集"


def grab(serial=None):
    try:
        return sv.grab(serial, check=True)
    except RuntimeError as exc:
        print("抓图失败: %s" % exc, flush=True)
        return None


def check_stop_popup(serial=None, img=None, ui_check=True):
    """最高优先级：弹窗/安全验证，返回停止原因或 None（每轮开头/解锁前检查）。"""
    if ui_check and serial is not None:
        ui = dump_ui(serial)
        if find_text_node(ui, ("清空孔位",)):
            return "检测到「清空孔位」弹窗，结束任务"
        if find_text_node(ui, SECURITY_TEXTS):
            return "遇到安全验证，请手动完成后重跑"
    if img is not None and sv.find_clear_slots_popup(img):
        return "检测到「清空孔位」弹窗，结束任务"
    return None


def in_game(img):
    """画面里有箱子且不太暗即认为在对局。"""
    if img is None:
        return False
    boxes = sv.detect_boxes(img)
    hsv = cv2.cvtColor(img, cv2.COLOR_BGR2HSV)
    return len(boxes) > 0 and float(hsv[:, :, 2].mean()) > 150


def return_to_game(serial, args, quick_back=False):
    """等广告结束并回到对局。

    quick_back=True 用于「挂机久无操作自动跳广告」：直接按返回键，不等倒计时。
    解锁广告先等 ad_wait，然后点一次返回文案；没回游戏再用返回键兜底。
    """
    deadline = time.time() + args.ad_timeout
    if not quick_back:
        time.sleep(max(0.0, args.ad_wait))
    backs = 0
    text_tried = False
    grab_fails = 0
    while time.time() < deadline:
        img = grab(serial)
        if img is None:
            grab_fails += 1
            if grab_fails >= 3:
                print("  连续抓图失败，停止等待广告返回", flush=True)
                return False
            time.sleep(1.0)
            continue
        grab_fails = 0
        if in_game(img):
            return True
        if not quick_back and not text_tried:
            hit = find_text_node(dump_ui(serial), RETURN_TEXTS)
            if hit:
                tap(hit[0][0], hit[0][1], serial, touch=True)
                print("  点返回控件 (%d,%d)" % hit[0], flush=True)
                text_tried = True
                time.sleep(2.0)
                continue
            text_tried = True
        if backs < args.max_back:
            key_back(serial)
            backs += 1
            print("  按返回键 %d/%d" % (backs, args.max_back), flush=True)
            time.sleep(1.0 if quick_back else 1.5)
            continue
        time.sleep(0.5 if quick_back else 1.5)
    return False


def locked_boxes(img):
    if img is None:
        return []
    return [b for b in sv.detect_boxes(img) if b["locked"]]


def wait_after_click(serial, args, before):
    """点击后轮询，返回 (是否成功, 是否在广告页)。"""
    deadline = time.time() + args.state_timeout
    grab_fails = 0
    while time.time() < deadline:
        img = grab(serial)
        if img is None:
            grab_fails += 1
            if grab_fails >= 3:
                return False, False
            time.sleep(0.7)
            continue
        if in_game(img):
            after = len(locked_boxes(img))
            if after < before:
                return True, False
            return False, False
        return False, True
    return False, True


def wait_stable(serial, args):
    """点击后等画面稳定：最短等待 + 连续两帧差异够小即返回。"""
    time.sleep(args.wait)
    prev = None
    img = None
    start = time.time()
    while time.time() - start < args.max_wait:
        img = grab(serial)
        if img is None:
            break
        small = cv2.resize(cv2.cvtColor(img, cv2.COLOR_BGR2GRAY), (270, 600))
        if prev is not None and np.mean(cv2.absdiff(small, prev)) / 255.0 < 0.012:
            break
        prev = small
        time.sleep(0.12)
    return img if img is not None else grab(serial)


def pick_screw_batch(candidates, excluded, scale, limit):
    """每批每种颜色最多取一颗，批次内不出现重复颜色。

    颜色按候选数量降序排列，组内按从上到下、从左到右取第一颗；
    避开近期点过的位置。
    """
    pool = [
        s for s in candidates
        if not any((s["x"] - x) ** 2 + (s["y"] - y) ** 2 < (28 * scale) ** 2
                   for x, y in excluded)
    ]
    if not pool:
        return []
    groups = {}
    for s in pool:
        groups.setdefault(s["color"], []).append(s)
    for members in groups.values():
        members.sort(key=lambda s: (s["y"], s["x"]))
    colors = sorted(groups, key=lambda c: (-len(groups[c]), c))
    ordered = []
    for color in colors:
        ordered.append(groups[color][0])
        if limit > 0 and len(ordered) >= limit:
            break
    return ordered


def unlock_round(serial, args, target, before):
    x = target["x"] + target["w"] // 2
    y = target["y"] + target["h"] // 2
    tap(x, y, serial)
    print("  点解锁盒子 @(%d,%d)" % (x, y), flush=True)
    time.sleep(args.settle)

    ok, in_ad = wait_after_click(serial, args, before)
    if ok:
        return True
    if in_ad:
        print("  进入广告页，等待看完 ...", flush=True)
        if not return_to_game(serial, args):
            print("  广告页未返回对局", flush=True)
            return False
        time.sleep(args.settle)
        img = grab(serial)
        return len(locked_boxes(img)) < before
    print("  回到对局但待解锁箱数量未变", flush=True)
    return False


def auto_run(args, initial=None):
    serial = args.device
    start = time.time()
    unlocked = clicks = releases = 0
    fails = 0
    recent = []
    failed = []
    stop_reason = ""

    while clicks < args.max_clicks and time.time() - start < args.max_seconds:
        img = initial if initial is not None else grab(serial)
        if img is None:
            stop_reason = "抓图失败，请检查 adb 连接"
            print(stop_reason, flush=True)
            break
        reason = check_stop_popup(serial, img)
        if reason:
            stop_reason = reason
            print(stop_reason, flush=True)
            break
        initial = None
        res = sv.analyze(img)
        os.makedirs(os.path.dirname(os.path.abspath(args.output)), exist_ok=True)
        cv2.imwrite(args.output, sv.annotate(img, res))
        box_desc = ", ".join(
            "%s%s" % (b["color_zh"], "(未解锁)" if b["locked"] else "")
            for b in res["boxes"]
        )
        print("boxes: %s" % (box_desc or "未识别到"), flush=True)

        if not in_game(img):
            print("不在对局（挂机跳广告/加载页），直接返回 ...", flush=True)
            if not return_to_game(serial, args, quick_back=True):
                stop_reason = "无法回到对局"
                break
            continue

        scale = img.shape[1] / 1080.0
        now = time.time()
        recent = [(x, y, t) for x, y, t in recent if now - t < args.recent_seconds]
        failed = [(x, y, t) for x, y, t in failed if now - t < 30]
        excluded = [(x, y) for x, y, _ in recent + failed]

        locked = [b for b in res["boxes"] if b["locked"]]
        if args.unlock_only and not locked:
            stop_reason = "已无待解锁箱，完成"
            print(stop_reason, flush=True)
            break

        if locked and not args.skip_unlock:
            if unlocked < args.max_unlock:
                if args.dry_run:
                    b = locked[0]
                    print("[dry] 待解锁 %d 个，第一个 @(%d,%d)" % (
                        len(locked), b["x"] + b["w"] // 2, b["y"] + b["h"] // 2), flush=True)
                    break
                reason = check_stop_popup(serial, grab(serial))
                if reason:
                    stop_reason = reason
                    print(reason, flush=True)
                    break
                if unlock_round(serial, args, locked[0], len(locked)):
                    unlocked += 1
                    fails = 0
                    print("解锁成功 %d 个（剩余待解锁 %d）" %
                          (unlocked, len(locked) - 1), flush=True)
                else:
                    fails += 1
                    print("解锁未成功（连续 %d/%d）" % (fails, args.max_fails), flush=True)
                    if fails >= args.max_fails:
                        stop_reason = "连续 %d 次解锁未成功，停止" % fails
                        print(stop_reason, flush=True)
                        break
                    key_back(serial)
                    time.sleep(args.settle)
                time.sleep(args.gap)
                continue

        # 收集：目标色来自已解锁箱；释放：没有目标色螺丝时点一颗未遮挡螺丝
        targets = set(args.targets) if args.targets else {
            b["color"] for b in res["boxes"] if not b["locked"]
        }
        collect = [s for s in res["screws"] if s["color"] in targets]
        mode = "collect"
        batch = pick_screw_batch(collect, excluded, scale, args.batch_size)
        if not batch:
            if releases >= args.max_release:
                stop_reason = "已释放 %d 次挡板，仍未收集到螺丝" % releases
                print(stop_reason, flush=True)
                break
            pool = [s for s in res["screws"] if s["color"] not in targets] or res["screws"]
            batch = pick_screw_batch(pool, excluded, scale, 1)
            mode = "release"
            releases += 1
        if not batch:
            stop_reason = "没有可点击的螺丝"
            print(stop_reason, flush=True)
            break
        batch = batch[:max(0, args.max_clicks - clicks)]
        if not batch:
            break

        if args.dry_run:
            first = batch[0]
            print("[dry] %s: 目标色=%s 候选=%d 本批颜色=%s 首颗=%s(%d,%d)" % (
                mode, ",".join(sorted(targets)) or "无", len(collect),
                ",".join(s["color"] for s in batch[:5]),
                first["color"], first["x"], first["y"]), flush=True)
            break

        for i, screw in enumerate(batch):
            tap(screw["x"], screw["y"], serial)
            clicks += 1
            recent.append((screw["x"], screw["y"], time.time()))
            print("[%d] %s %s (%d,%d)" % (
                clicks, mode, screw["color"], screw["x"], screw["y"]), flush=True)
            if i < len(batch) - 1:
                time.sleep(args.batch_gap)

        after = wait_stable(serial, args)
        if after is not None:
            after_res = sv.analyze(after)
            for screw in batch:
                if any((s["x"] - screw["x"]) ** 2 + (s["y"] - screw["y"]) ** 2
                       < (28 * scale) ** 2 for s in after_res["screws"]):
                    failed.append((screw["x"], screw["y"], time.time()))
                    print("  ! 点击后螺丝仍在，暂时跳过 (%d,%d)" %
                          (screw["x"], screw["y"]), flush=True)
        time.sleep(args.click_gap)

    message = ("%s；" % stop_reason if stop_reason else "") + \
              "解锁 %d 个箱子，点击 %d 次（释放挡板 %d 次），耗时 %.0fs" % (
                  unlocked, clicks, releases, time.time() - start)
    print("done: " + message, flush=True)
    if args.notify and not args.dry_run:
        send_notify(message, args, TOOL_NAME, tool_slug="screws")
    return unlocked


def main():
    ap = argparse.ArgumentParser(description="螺丝三消 · 自动解锁与收集/释放")
    ap.add_argument("--image", help="本地截图（配合 --dry-run 调试首步）")
    ap.add_argument("--device", help="adb 设备序列号")
    ap.add_argument("--auto", action="store_true", help="自动运行（默认）")
    ap.add_argument("--once", action="store_true", help="只识别一次，由 quick.sh 转发给视觉模块")
    ap.add_argument("--dry-run", action="store_true", help="只识别并演示第一步，不点击")
    ap.add_argument("--output", default=os.path.join(sv.OUT_DIR, "annotated.png"))
    ap.add_argument("--targets", nargs="*", choices=list(sv.COLOR_ZH),
                    help="手动指定目标颜色，覆盖已解锁箱颜色")
    ap.add_argument("--skip-unlock", action="store_true", help="跳过解锁，直接测试收集/释放")
    ap.add_argument("--unlock-only", action="store_true", help="只解锁箱子，不做收集点击")
    ap.add_argument("--max-unlock", type=int, default=4, help="本轮最多解锁几个箱子")
    ap.add_argument("--max-clicks", type=int, default=200, help="本轮最多点击几颗螺丝")
    ap.add_argument("--max-release", type=int, default=20, help="最多尝试几次释放挡板")
    ap.add_argument("--max-seconds", type=float, default=600)
    ap.add_argument("--batch-size", type=int, default=4,
                    help="收集时一次识别最多点几颗（默认 4，与盒子数一致；0=不限）")
    ap.add_argument("--batch-gap", type=float, default=0.15, help="批内点击间隔（默认 0.15s）")
    ap.add_argument("--wait", type=float, default=0.35, help="点击后最短等待")
    ap.add_argument("--max-wait", type=float, default=1.8, help="点击后最长等待")
    ap.add_argument("--click-gap", type=float, default=0.2, help="每轮之间的额外间隔")
    ap.add_argument("--recent-seconds", type=float, default=4.0,
                    help="多久内不重复点击同一位置")
    ap.add_argument("--ad-wait", type=float, default=16.0, help="解锁广告页先等多久")
    ap.add_argument("--ad-timeout", type=float, default=50.0, help="等广告结束总超时")
    ap.add_argument("--max-back", type=int, default=5, help="广告页最多按几次返回键（返回键优先）")
    ap.add_argument("--state-timeout", type=float, default=12.0, help="点击后等待状态变化")
    ap.add_argument("--settle", type=float, default=1.2)
    ap.add_argument("--gap", type=float, default=0.8)
    ap.add_argument("--max-fails", type=int, default=3)
    add_notify_args(ap, "screws", TOOL_NAME, default_message="auto")
    args = ap.parse_args()

    initial = None
    if args.image:
        initial = cv2.imread(args.image)
        if initial is None:
            sys.exit("图片读取失败: " + args.image)
    try:
        auto_run(args, initial)
    except BaseException:
        if args.notify and not args.dry_run:
            notify_phone("螺丝收集异常中断", args.device,
                         tool_name=TOOL_NAME, tool_slug="screws")
        raise


if __name__ == "__main__":
    main()
