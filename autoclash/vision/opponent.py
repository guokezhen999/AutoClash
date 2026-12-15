"""Read-only regular battle menu and opponent preview inspection."""

import cv2

from autoclash.vision.digits import read_number
from autoclash.vision.hud_ocr import has_label, is_home, read_label


def _bonus_loot(crop, scale):
    loot = {}
    for resource, center in [('gold', 206), ('elixir', 288), ('dark_elixir', 367)]:
        row = crop(125, center - 23, 390, center + 23)
        yellow = cv2.inRange(row, (75, 235, 235), (130, 255, 255))
        loot[resource] = read_number(cv2.cvtColor(yellow, cv2.COLOR_GRAY2BGR), 30 * scale)
    return loot


def _colored_loot(crop, scale):
    loot = {}
    for resource, center, color in (
        ('gold', 201, (204, 251, 255)),
        ('elixir', 282, (253, 232, 255)),
        ('dark_elixir', 367, (243, 243, 243)),
    ):
        row = crop(126, center - 22, 414, center + 22)
        mask = cv2.inRange(row, tuple(value - 12 for value in color),
                           tuple(min(255, value + 5) for value in color))
        loot[resource] = read_number(cv2.cvtColor(mask, cv2.COLOR_GRAY2BGR), 30 * scale)
    return loot


def _preview(crop, width, include_loot):
    if has_label(crop(2290, 1015, 2480, 1080), '下一个', exact=False):
        if not include_loot:
            return {'state': 'OPPONENT_PREVIEW'}
        loot = _colored_loot(crop, width / 2560)
        next_button = (2384, 1050)
    elif has_label(crop(1438, 597, 1542, 637, 1600), '下一个', exact=False):
        if not include_loot:
            return {'state': 'OPPONENT_PREVIEW'}
        next_button = (2384, 985)
        if '战利品' in read_label(crop(73, 93, 247, 122, 1600)):
            loot = {}
            for resource, center in [('gold', 139), ('elixir', 187), ('dark_elixir', 234)]:
                row = crop(79, center - 14, 270, center + 14, 1600)
                loot[resource] = read_number(row, 19 * width / 1600)
        else:
            loot = _bonus_loot(crop, width / 2560)
    else:
        return None
    return {'state': 'OPPONENT_PREVIEW', 'loot': loot,
            'next_button': tuple(round(coord * width / 2560) for coord in next_button)}


def inspect_opponent(frame, *, include_loot=False):
    if frame is None or frame.ndim != 3 or frame.shape[2] != 3 or not frame.size:
        return {'state': 'UNKNOWN'}
    height, width = frame.shape[:2]
    if width * 9 != height * 16 or width < 1280:
        return {'state': 'UNKNOWN'}

    def crop(left, top, right, bottom, base=2560):
        scale = width / base
        return frame[round(top * scale):round(bottom * scale),
                     round(left * scale):round(right * scale)]

    preview = _preview(crop, width, include_loot)
    if preview is not None:
        return preview
    if cv2.mean(cv2.inRange(frame[::12, ::12], (218,) * 3, (255,) * 3))[0] > 185:
        return {'state': 'SEARCHING'}
    if has_label(crop(1110, 25, 1450, 80), '战斗结束', exact=False):
        return {'state': 'IN_BATTLE'}
    if has_label(crop(307, 1007, 478, 1063), '搜索对手'):
        return {'state': 'SEARCH_MENU'}
    if is_home(frame):
        return {'state': 'HOME'}
    if has_label(crop(2190, 1240, 2380, 1324), '进攻', exact=False):
        return {'state': 'ARMY_CONFIRM'}
    return {'state': 'UNKNOWN'}
