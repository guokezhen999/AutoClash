"""Read-only regular battle menu and opponent preview inspection (1600×900 base)."""

import re
import unicodedata

import cv2

from autoclash.vision.hud_ocr import is_home
from autoclash.vision.ocr import has_text, read_int, read_lines, read_text


_FACTOR = r'[1-9][0-9]?(?:\.[0-9]{1,2})?'
_MULTIPLIER = re.compile(
    rf'(?<![a-z0-9.])(?:[x×✕*]\s*({_FACTOR})|({_FACTOR})\s*[x×✕*倍])(?![a-z0-9.])',
    re.IGNORECASE,
)


def _loot_multiplier(crop):
    for line in read_lines(crop(8, 65, 370, 294), min_height=458):
        match = _MULTIPLIER.search(unicodedata.normalize('NFKC', line.text))
        if match:
            number = match[1] or match[2]
            return float(number) if '.' in number else int(number)
    return 1


def _read_loot_rows(crop, rows, *, color_masks=None):
    loot = {}
    for resource, center in rows:
        band = crop(78, center - 15, 270, center + 15)
        value = read_int(band, mode='auto', min_value=0)
        if value is None and color_masks and resource in color_masks:
            lower, upper = color_masks[resource]
            mask = cv2.inRange(band, lower, upper)
            value = read_int(255 - mask, mode='raw', min_value=0)
        loot[resource] = value
    return loot


def _colored_loot(crop):
    masks = {
        'gold': ((192, 239, 243), (209, 255, 255)),
        'elixir': ((241, 220, 243), (255, 237, 255)),
        'dark_elixir': ((231, 231, 231), (248, 248, 248)),
    }
    return _read_loot_rows(crop, [('gold', 126), ('elixir', 176), ('dark_elixir', 229)], color_masks=masks)


def _bonus_loot(crop):
    yellow = ((75, 235, 235), (130, 255, 255))
    masks = {'gold': yellow, 'elixir': yellow, 'dark_elixir': yellow}
    return _read_loot_rows(crop, [('gold', 129), ('elixir', 180), ('dark_elixir', 229)], color_masks=masks)


def _plain_loot(crop):
    return _read_loot_rows(crop, [('gold', 139), ('elixir', 187), ('dark_elixir', 234)])


def _preview(crop, width, include_loot):
    scale = width / 1600
    if has_text(crop(1431, 634, 1550, 675), '下一个', exact=False):
        if not include_loot:
            return {'state': 'OPPONENT_PREVIEW'}
        loot = _colored_loot(crop)
        if all(value is None for value in loot.values()):
            loot = _bonus_loot(crop)
        next_button = (1490, 656)
    elif has_text(crop(1438, 597, 1542, 637), '下一个', exact=False):
        if not include_loot:
            return {'state': 'OPPONENT_PREVIEW'}
        next_button = (1490, 616)
        if '战利品' in read_text(crop(73, 93, 247, 122)):
            loot = _plain_loot(crop)
        else:
            loot = _bonus_loot(crop)
    else:
        return None
    return {
        'state': 'OPPONENT_PREVIEW',
        'loot': loot,
        'next_button': tuple(round(coord * scale) for coord in next_button),
    }


def inspect_opponent(frame, *, include_loot=False, previous=None):
    if frame is None or frame.ndim != 3 or frame.shape[2] != 3 or not frame.size:
        return {'state': 'UNKNOWN'}
    height, width = frame.shape[:2]
    if width * 9 != height * 16 or width < 960:
        return {'state': 'UNKNOWN'}

    def crop(left, top, right, bottom):
        scale = width / 1600
        return frame[round(top * scale):round(bottom * scale),
                     round(left * scale):round(right * scale)]

    preview = _preview(crop, width, include_loot)
    if preview is not None:
        if include_loot:
            if previous and previous.get('loot') == preview['loot']:
                preview['multiplier'] = previous['multiplier']
            else:
                preview['multiplier'] = _loot_multiplier(crop)
        return preview
    if cv2.mean(cv2.inRange(frame[::8, ::8], (218,) * 3, (255,) * 3))[0] > 185:
        return {'state': 'SEARCHING'}
    end_button = crop(25, 678, 200, 729)
    if cv2.countNonZero(cv2.inRange(end_button, (0, 0, 175), (120, 120, 255))) >= 0.65 * end_button.shape[0] * end_button.shape[1]:
        return {'state': 'IN_BATTLE'}
    if has_text(crop(192, 629, 299, 664), '搜索对手'):
        return {'state': 'SEARCH_MENU'}
    if is_home(frame):
        return {'state': 'HOME'}
    if has_text(crop(1369, 775, 1488, 828), '进攻', exact=False):
        return {'state': 'ARMY_CONFIRM'}
    return {'state': 'UNKNOWN'}
