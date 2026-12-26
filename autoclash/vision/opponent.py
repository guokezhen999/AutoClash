"""Read-only regular battle menu and opponent preview inspection (1600×900 base)."""

import re
import unicodedata

import cv2

from autoclash.vision._common import END_BATTLE_RED, color_coverage, crop_scaled, frame_scale
from autoclash.vision.hud_ocr import is_home
from autoclash.vision.ocr import has_text, read_int, read_lines, read_text


_FACTOR = r'[1-9][0-9]?(?:\.[0-9]{1,2})?'
_MULTIPLIER = re.compile(
    rf'(?<![a-z0-9.])(?:[x×✕*]\s*({_FACTOR})|({_FACTOR})\s*[x×✕*倍])(?![a-z0-9.])',
    re.IGNORECASE,
)


def _loot_multiplier(lines):
    for line in lines:
        match = _MULTIPLIER.search(unicodedata.normalize('NFKC', line.text))
        if match:
            number = match[1] or match[2]
            return float(number) if '.' in number else int(number)
    return 1


def _read_loot_rows(crop, rows, *, color_masks=None, lines=(), scale=1):
    loot = {}
    for resource, center in rows:
        # The amount starts near x=82. The separate multiplier sits to its right.
        row = [line for line in lines if abs(line.center[1] / scale + 65 - center) <= 21]
        amounts = [line for line in row if 65 <= line.left / scale + 8 <= 100]
        if len(amounts) == 1:
            digits = re.sub(r'[\s,]+', '', amounts[0].text)
            if digits.isdecimal() and (digits == '0' or not digits.startswith('0')):
                loot[resource] = int(digits)
                continue
        right = min([270] + [round(line.left / scale) for line in row if line.left / scale > 150])
        band = crop(78, center - 21, right, center + 21)
        value = read_int(band, mode='auto', min_value=0)
        if value is None and color_masks and resource in color_masks:
            lower, upper = color_masks[resource]
            mask = cv2.inRange(band, lower, upper)
            if cv2.countNonZero(mask):
                value = read_int(255 - mask, mode='raw', min_value=0)
        loot[resource] = value
    return loot


def _colored_loot(crop, *, lines=(), scale=1):
    masks = {
        'gold': ((192, 239, 243), (209, 255, 255)),
        'elixir': ((241, 220, 243), (255, 237, 255)),
        'dark_elixir': ((231, 231, 231), (248, 248, 248)),
    }
    return _read_loot_rows(crop, [('gold', 126), ('elixir', 176), ('dark_elixir', 229)],
                           color_masks=masks, lines=lines, scale=scale)


def _bonus_loot(crop, *, only=None, lines=(), scale=1):
    yellow = ((75, 235, 235), (130, 255, 255))
    rows = [('gold', 129), ('elixir', 180), ('dark_elixir', 229)]
    if only is not None:
        rows = [(key, center) for key, center in rows if key in only]
    return _read_loot_rows(crop, rows, color_masks={key: yellow for key, _ in rows},
                           lines=lines, scale=scale)


def _plain_loot(crop, *, lines=(), scale=1):
    return _read_loot_rows(crop, [('gold', 139), ('elixir', 187), ('dark_elixir', 234)],
                           lines=lines, scale=scale)


def _preview(crop, width, include_loot):
    scale = width / 1600
    if has_text(crop(1431, 634, 1550, 675), '下一个', exact=False):
        if not include_loot:
            return {'state': 'OPPONENT_PREVIEW'}
        lines = read_lines(crop(8, 65, 370, 294), min_height=458)
        loot = _colored_loot(crop, lines=lines, scale=scale)
        missing = {key for key, value in loot.items() if value is None}
        if missing:
            loot.update(_bonus_loot(crop, only=missing, lines=lines, scale=scale))
        next_button = (1490, 656)
    elif has_text(crop(1438, 597, 1542, 637), '下一个', exact=False):
        if not include_loot:
            return {'state': 'OPPONENT_PREVIEW'}
        next_button = (1490, 616)
        lines = read_lines(crop(8, 65, 370, 294), min_height=458)
        if '战利品' in read_text(crop(73, 93, 247, 122)):
            loot = _plain_loot(crop, lines=lines, scale=scale)
        else:
            loot = _bonus_loot(crop, lines=lines, scale=scale)
    else:
        return None
    return {
        'state': 'OPPONENT_PREVIEW',
        'loot': loot,
        'multiplier': _loot_multiplier(lines),
        'next_button': tuple(round(coord * scale) for coord in next_button),
    }


def inspect_opponent(frame, *, include_loot=False, previous=None):
    scale = frame_scale(frame)
    if scale is None:
        return {'state': 'UNKNOWN'}
    width = frame.shape[1]

    def crop(left, top, right, bottom):
        return crop_scaled(frame, (left, top, right, bottom), scale)

    preview = _preview(crop, width, include_loot)
    if preview is not None:
        if include_loot and previous and previous.get('loot') == preview['loot']:
            preview['multiplier'] = previous['multiplier']
        return preview
    if cv2.mean(cv2.inRange(frame[::8, ::8], (218,) * 3, (255,) * 3))[0] > 185:
        return {'state': 'SEARCHING'}
    if is_home(frame):
        return {'state': 'HOME'}
    if color_coverage(crop(25, 678, 200, 729), *END_BATTLE_RED) >= 0.65:
        return {'state': 'IN_BATTLE'}
    # The disabled regular battle button has a fixed label above a changing timer.
    if (color_coverage(crop(75, 625, 415, 714), (135,) * 3, (195,) * 3) >= 0.65
            and has_text(crop(162, 623, 326, 665), '进攻需等待')):
        return {'state': 'ATTACK_COOLDOWN'}
    if has_text(crop(192, 629, 299, 664), '搜索对手'):
        return {'state': 'SEARCH_MENU'}
    if has_text(crop(1369, 775, 1488, 828), '进攻', exact=False):
        return {'state': 'ARMY_CONFIRM'}
    return {'state': 'UNKNOWN'}
