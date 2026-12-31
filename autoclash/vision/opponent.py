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


def _is_searching(frame):
    return cv2.mean(cv2.inRange(frame[::8, ::8], (218,) * 3, (255,) * 3))[0] > 185


def _in_battle(crop):
    return color_coverage(crop(25, 678, 200, 729), *END_BATTLE_RED) >= 0.65


def _scale_point(point, scale):
    return tuple(round(coord * scale) for coord in point)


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
    if _is_searching(frame):
        return {'state': 'SEARCHING'}
    if is_home(frame):
        return {'state': 'HOME'}
    if _in_battle(crop):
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


def inspect_ranked(frame):
    """Inspect ranked-battle entry, signup, confirmation, loading, and battle states."""
    scale = frame_scale(frame)
    if scale is None:
        return {'state': 'UNKNOWN'}

    def crop(left, top, right, bottom):
        return crop_scaled(frame, (left, top, right, bottom), scale)

    if _is_searching(frame):
        return {'state': 'SEARCHING'}
    if is_home(frame):
        return {'state': 'HOME'}
    if _in_battle(crop):
        return {'state': 'IN_BATTLE'}

    # Check the "确认进攻" modal before ARMY_CONFIRM because the bottom-right button stays dimmed behind it.
    if (color_coverage(crop(830, 545, 1090, 645), (0, 155, 60), (130, 255, 230)) >= 0.55
            and color_coverage(crop(505, 545, 765, 645), (0, 60, 185), (135, 210, 255)) >= 0.65
            and has_text(crop(700, 210, 900, 270), '确认进攻', exact=False)
            and has_text(crop(830, 545, 1090, 650), '进攻', exact=False)):
        return {'state': 'RANKED_ATTACK_CONFIRM', 'confirm_button': _scale_point((960, 600), scale)}

    # Check the "参加一次锦标赛" modal before the attack menu because the left card remains partially visible.
    signup_btn_hsv = cv2.cvtColor(crop(920, 660, 1265, 760), cv2.COLOR_BGR2HSV)
    if (color_coverage(signup_btn_hsv, (90, 100, 120), (120, 255, 255)) >= 0.55
            and has_text(crop(650, 115, 950, 170), '参加一次锦标赛', '锦标赛', exact=False)
            and has_text(crop(920, 660, 1270, 765), '参加锦标赛', exact=False)):
        return {'state': 'RANKED_SIGNUP_CONFIRM', 'confirm_button': _scale_point((1095, 712), scale)}

    if has_text(crop(1369, 775, 1488, 828), '进攻', exact=False):
        return {'state': 'ARMY_CONFIRM', 'attack_button': _scale_point((1413, 803), scale)}

    on_attack_menu = (
        has_text(crop(620, 555, 770, 610), '排位战', exact=False)
        or has_text(crop(192, 629, 299, 664), '搜索对手')
        or (color_coverage(crop(75, 625, 415, 714), (135,) * 3, (195,) * 3) >= 0.65
            and has_text(crop(162, 623, 326, 665), '进攻需等待'))
    )
    if on_attack_menu:
        btn_hsv = cv2.cvtColor(crop(530, 620, 865, 718), cv2.COLOR_BGR2HSV)
        if (color_coverage(btn_hsv, (90, 100, 120), (120, 255, 255)) >= 0.50
                and has_text(crop(530, 618, 860, 722), '参加锦标赛', '报名', exact=False)):
            return {'state': 'RANKED_SIGNUP', 'button': _scale_point((697, 670), scale)}
        if (color_coverage(btn_hsv, (12, 120, 160), (32, 255, 255)) >= 0.50
                and has_text(crop(530, 618, 860, 675), '搜索对手', exact=False)):
            return {'state': 'RANKED_READY', 'button': _scale_point((697, 670), scale)}
        if color_coverage(btn_hsv, (0, 0, 80), (179, 35, 210)) >= 0.50:
            if has_text(crop(530, 618, 860, 722), '已报名', '筹备中', exact=False):
                return {'state': 'RANKED_REGISTERED'}
            if has_text(crop(530, 618, 860, 722), '进攻需等待', exact=False):
                return {'state': 'RANKED_COOLDOWN'}
        return {'state': 'RANKED_UNAVAILABLE'}

    return {'state': 'UNKNOWN'}
