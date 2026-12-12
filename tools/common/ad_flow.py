#!/usr/bin/env python3
"""统一的广告退出流程。

以广告页自身特征（「立即返回」文案是否消失）驱动退出，不依赖各游戏的
「是否在对局」判据；游戏判据只作为退出后的一次可选事后校验。
"""
import time

from common.adb import dump_ui, find_text_node, key_back, tap

# 取各工具文案的并集
RETURN_TEXTS = ("点击立即返回", "立即返回", "返回游戏")
SECURITY_TEXTS = ("安全验证", "京东验证")


def has_security(serial, texts=SECURITY_TEXTS):
    return find_text_node(dump_ui(serial), texts) is not None


def has_webview(root):
    if root is None:
        return False
    return any("WebView" in (n.get("class") or "") for n in root.iter("node"))


def is_ad_page(serial, *, return_texts=RETURN_TEXTS):
    """判断是否在广告/落地页：返回文案优先，其次 WebView 控件。"""
    root = dump_ui(serial)
    if root is None:
        return False
    return find_text_node(root, return_texts) is not None or has_webview(root)


def exit_ad(serial, *, ad_wait=0.0, ad_timeout=30.0,
            return_texts=RETURN_TEXTS, security_texts=SECURITY_TEXTS,
            max_clicks=2, max_backs=None, is_in_game=None, grab_fn=None,
            on_frame=None, return_point_fn=None):
    """退出广告页。

    返回 True 表示文案已消失且（如提供校验）确认回到游戏；
    返回 False 表示校验后仍未回到游戏，调用方应停止工具。

    max_backs: 按返回键的次数上限，None 表示不限制。
    on_frame(img): 每轮抓图后的回调，供调用方做终止弹窗等检查。
    return_point_fn(img): 视觉返回控件检测，返回 (x, y) 或 None。
    """
    if ad_wait > 0:
        time.sleep(ad_wait)

    deadline = time.time() + max(0, ad_timeout - ad_wait)
    clicks = 0
    backs = 0
    exited = False

    def can_back():
        return max_backs is None or backs < max_backs

    def press_back():
        nonlocal backs
        key_back(serial)
        backs += 1
        time.sleep(1.5)

    while time.time() < deadline:
        root = dump_ui(serial)
        if root is None:  # 控件树读取失败要重试，不能等同于「找不到」
            time.sleep(1)
            continue
        img = grab_fn(serial) if grab_fn is not None else None
        if img is not None and on_frame is not None:
            on_frame(img)
        hit = find_text_node(root, return_texts)
        if hit:
            if clicks < max_clicks:
                pos, _ = hit
                tap(pos[0], pos[1], serial, touch=True)
                clicks += 1
                time.sleep(1.5)
            else:
                # 点到上限仍在广告页，交给返回键兜底
                break
            continue
        if return_point_fn is not None and img is not None:
            point = return_point_fn(img)
            if point:
                tap(point[0], point[1], serial, touch=True)
                clicks += 1
                time.sleep(1.5)
                continue
        if has_webview(root):
            # 无返回文案的 WebView 落地页：按返回键后复查
            if can_back():
                print("广告落地页无返回文案，按返回键", flush=True)
                press_back()
            continue
        # 「立即返回」文案消失 → 广告侧判定已退出
        exited = True
        break

    if not exited:
        if has_security(serial, security_texts):
            print("安全验证界面，不按返回键", flush=True)
        elif can_back():
            print("广告退出：文案未消失或等待超时，按返回键兜底", flush=True)
            press_back()

    # 游戏判据只做事后校验，不参与退出流程。刚点完返回时画面可能还在过渡
    # （遮罩未散、按钮未渲染），先重试几帧再决定是否按返回键，避免误伤。
    if is_in_game is not None and grab_fn is not None:
        in_game = False
        for attempt in range(4):
            img = grab_fn(serial)
            if img is not None and is_in_game(img):
                in_game = True
                break
            if attempt < 3:
                time.sleep(0.8)
        if not in_game:
            print("广告返回后未在游戏界面，再按一次返回键", flush=True)
            if can_back():
                press_back()
            img = grab_fn(serial)
            if img is None or not is_in_game(img):
                print("广告返回后仍未回到游戏界面", flush=True)
                return False
    return True
