"""选车策略（两玩法统一）。

两款游戏共用同一套决策：可开出 + 颜色不在接驳区 → 一次选一批不重色的车；
接驳区颜色全占用时出一辆疏通；空位不足且无新色车可出时停手。
不判断队首乘客颜色（愤怒接不到没有后果）。差异只在批量大小与倾斜停手，由
profile / 参数控制。
"""
import random

import profiles as pf


def base_options(ap):
    ap.add_argument("--max-clicks", type=int, default=200)
    ap.add_argument("--max-seconds", type=int, default=900)
    ap.add_argument("--wait", type=float, default=0.35)
    ap.add_argument("--max-wait", type=float, default=1.6)
    ap.add_argument("--gap", type=float, default=0.15)
    ap.add_argument("--settle", type=float, default=1.2)
    ap.add_argument("--ad-wait", type=int, default=15)
    ap.add_argument("--ad-timeout", type=int, default=40)
    ap.add_argument("--security-timeout", type=int, default=300)
    ap.add_argument("--ui-check-every", type=int, default=5)
    ap.add_argument("--recent-seconds", type=float, default=4.0)
    ap.add_argument("--failed-seconds", type=float, default=25.0)
    ap.add_argument("--max-no-effect", type=int, default=6)
    ap.add_argument("--min-empty-slots", type=int, default=1)
    ap.add_argument("--no-unlock", action="store_true")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--device")
    ap.add_argument("--image", help="离线截图分析（自动 dry-run，不触碰手机）")


def ring_options(ap):
    ap.add_argument("--max-unlock", type=int, default=6)
    ap.add_argument("--unlock-threshold", type=float, default=0.8)
    ap.add_argument("--batch-size", type=int, default=3)
    ap.add_argument("--batch-gap", type=float, default=0.35)
    ap.add_argument("--batch-empty-margin", type=int, default=1)
    ap.add_argument("--slot-confirm", type=int, default=2)
    ap.add_argument("--debug-json", action="store_true")


def parking_options(ap):
    ap.add_argument("--max-unlock", type=int, default=6)
    ap.add_argument("--unlock-threshold", type=float, default=0.72)
    ap.add_argument("--allow-rotary", action="store_true",
                    help="遇到旋转圆盘关卡不停止（默认立即停止）")
    ap.add_argument("--allow-tilted", action="store_true",
                    help="兼容旧参数，作用同 --allow-rotary")
    ap.add_argument("--slot-confirm", type=int, default=1)


def dock_options(ap):
    ap.add_argument("--max-unlock", type=int, default=6,
                    help="本轮最多解锁几个接驳位")
    ap.add_argument("--max-fails", type=int, default=3,
                    help="连续解锁失败上限")
    ap.add_argument("--claim", action="store_true",
                    help="福利弹窗点「领取(视频)」而不是 X（默认只关弹窗）")
    ap.add_argument("--batch-size", type=int, default=3)
    ap.add_argument("--batch-gap", type=float, default=0.35)
    ap.add_argument("--batch-empty-margin", type=int, default=1)
    ap.add_argument("--slot-confirm", type=int, default=2)


def available_cars(result, cfg):
    return [c for c in result["cars"]
            if c.get("can_exit") and c["color"] not in cfg["not_car"]]


def pick(result, cfg, args, is_blocked):
    """统一选车：接驳区撞色过滤 + 批内不重色，必要时出车疏通。"""
    usable = [c for c in available_cars(result, cfg) if not is_blocked(c)]
    if not usable:
        return [], "none"
    docked = set(result["target"]["colors"])
    fresh = [c for c in usable if c["color"] not in docked]
    fresh.sort(key=lambda c: (c.get("exit_tier", 9), -c.get("exit_clear", 0),
                              c["y"], pf.DIR_PRIORITY.get(c.get("dir"), 5)))
    n_empty = len(result.get("empty_slots", []))
    batch_size = getattr(args, "batch_size", 1)
    margin = getattr(args, "batch_empty_margin", 0)
    limit = max(1, batch_size if batch_size > 0 else len(fresh))
    limit = max(1, min(limit, max(1, n_empty-margin)))
    chosen, used = [], set(docked)
    for c in fresh:
        if len(chosen) >= limit:
            break
        if c["color"] in used:
            continue
        used.add(c["color"])
        chosen.append(c)
    if chosen:
        return chosen, ("batch" if len(chosen) > 1 else "match")
    # 接驳区颜色全占用：出一辆疏通（避免死等）
    pool = sorted(usable, key=lambda c: (c.get("exit_tier", 9),
                                         -c.get("exit_clear", 0), c["y"]))
    return [random.choice(pool)], "clear"


def should_stop(result, args, cfg):
    """统一停止条件：空位不足且无新色车可出；连续确认由主循环的 slot_confirm 控制。"""
    docked = set(result["target"]["colors"])
    fresh = [c for c in available_cars(result, cfg) if c["color"] not in docked]
    n_empty = len(result.get("empty_slots", []))
    stop = n_empty <= args.min_empty_slots and not fresh
    return stop, {"n_empty": n_empty, "docked": sorted(docked), "fresh": len(fresh)}


STRATEGIES = {"ring": (pick, should_stop), "parking": (pick, should_stop),
              "dock": (pick, should_stop)}


def get(cfg):
    return STRATEGIES[cfg["slug"]]
