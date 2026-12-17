"""Locate the action below a verified Chinese disconnect message."""

import numpy as np

from autoclash.vision.ocr import read_lines


DIALOG_INTERIOR = (625, 555, 1935, 885)


def _has_dark_dialog(frame, scale):
    left, top, right, bottom = (round(value * scale) for value in DIALOG_INTERIOR)
    interior = frame[top:bottom, left:right]
    if not interior.size:
        return False
    neutral = np.ptp(interior, axis=2) <= 12
    dark_bg = neutral & np.all((interior >= 15) & (interior <= 65), axis=2)
    if float(dark_bg.mean()) < 0.65:
        return False
    bright_text = np.all(interior >= 175, axis=2)
    return float(bright_text.mean()) >= 0.008


def detect_disconnect(frame):
    if frame is None or frame.ndim != 3 or frame.shape[2] != 3 or not frame.size:
        return None
    height, width = frame.shape[:2]
    if width * 9 != height * 16 or width < 960:
        return None
    scale = width / 2560
    if not _has_dark_dialog(frame, scale):
        return None
    left, top = round(630 * scale), round(555 * scale)
    region = frame[top:round(887 * scale), left:round(1910 * scale)]
    lines = read_lines(region, mode='inverted', lang='chi_sim', min_height=None)
    if not lines:
        lines = read_lines(region, mode='raw', lang='chi_sim', min_height=None)

    message_bottom = None
    action = None
    for box in lines:
        text = ''.join(box.text.split())
        if '太久没有进行操作' in text and '已断开连接' in text:
            action = '重新载入游戏'
            message_bottom = box.bottom
            continue
        if '与服务器失去连接' in text and '网络连接' in text:
            action = '重试'
            message_bottom = box.bottom
            continue
        if action and message_bottom is not None and box.top > message_bottom and text == action:
            return left + box.center[0], top + box.center[1]
    return None
