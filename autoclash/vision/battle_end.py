"""Recognize battle progress and exit controls on 2560×1440 screenshots."""

import cv2

from autoclash.vision.digits import read_number
from autoclash.vision.hud_ocr import has_label, read_label


def _coverage(crop, lower, upper):
    return cv2.countNonZero(cv2.inRange(crop, lower, upper)) / (crop.shape[0] * crop.shape[1])


def reward_layout(frame):
    if frame is None or frame.shape != (1440, 2560, 3):
        return None
    for row, layout in ((250, 'BATTLE_REWARD'), (405, 'RESULT_REWARD')):
        banner = frame[row - 23:row + 23, 1010:1550]
        if _coverage(banner, (15, 15, 100), (88, 88, 205)) < 0.55:
            continue
        if '选择一项奖励' in read_label(frame[row - 29:row + 30, 1135:1425]):
            return layout
    return None


def event_currency(frame, layout):
    if layout == 'BATTLE_REWARD':
        row, centers = 905, (766, 1280, 1794)
    elif layout == 'RESULT_REWARD':
        row, centers = 963, (745, 1283, 1816)
    else:
        return None
    fallback = None
    for center in centers:
        if read_label(frame[row + 30:row + 72, center - 60:center + 60]) != '活动货币':
            continue
        point = (center, row - 220)
        if read_label(frame[row - 28:row + 29, center - 86:center + 86]) == '符石':
            return '符石', point
        if fallback is None:
            fallback = '其他活动货币', point
    return fallback


def exit_control(frame):
    if frame is None or frame.shape != (1440, 2560, 3):
        return None
    green = (0, 155, 60), (130, 255, 230)
    if _coverage(frame[1180:1300, 1120:1440], *green) > 0.60:
        if has_label(frame[1210:1265, 1240:1325], '回营', '回曹'):
            return 'RETURN_HOME'
    if (_coverage(frame[840:1020, 1330:1780], *green) > 0.60
            and _coverage(frame[840:1015, 775:1220], (0, 60, 185), (135, 210, 255)) > 0.70
            and _coverage(frame[360:810, 700:1860], (200,) * 3, (255,) * 3) > 0.75
            and has_label(frame[890:975, 1480:1630], '确定')):
        return 'CONFIRM_END'
    return None


def end_button_visible(frame):
    return frame.shape == (1440, 2560, 3) and _coverage(
        frame[1085:1167, 40:320], (0, 0, 175), (120, 120, 255)) >= 0.65


def destruction_percent(frame):
    if frame is None or frame.shape != (1440, 2560, 3):
        return None
    if not end_button_visible(frame):
        return None
    if _coverage(frame[1108:1154, 2475:2516], (181,) * 3, (255,) * 3) < 0.45:
        return None
    value = read_number(frame[1090:1170, 2340:2473], 44)
    return value if value is not None and 0 <= value <= 100 else None
