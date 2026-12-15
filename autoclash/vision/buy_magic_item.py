"""Read the weekly raid medal shop on Chinese 2560×1440 screens."""

import cv2
import numpy as np

from autoclash.vision.digits import read_number
from autoclash.vision.hud_ocr import is_home, read_label
from autoclash.vision.sell_magic_item import ITEMS, _close_button, _match, _template


PRICES = {'clock_tower_potion': 100, 'resource_potion': 115, 'wall_ring': 225}


def medal_balance(frame):
    return read_number(frame[1276:1336, 320:580], 30)


def _tent(frame):
    region = frame[140:1250, 180:2260]
    for name, offset in [('tent_uncovered', 0), ('tent', 0), ('tent_small', -3)]:
        match = _match(region, name, 0.89)
        if match:
            (col, row), _ = match
            return col + 180 + offset, row + 140 + 9
    return None


def remaining(frame, target):
    col, row = target
    line = frame[row - 177:row - 141, col - 40:col + 40]
    mask = cv2.inRange(line, (181,) * 3, (255,) * 3)
    _, labels, stats, _ = cv2.connectedComponentsWithStats(mask)
    parts = sorted((left, index) for index, (left, _, width, height, _) in enumerate(stats[1:], 1)
                   if 0 < left < line.shape[1] - width and 7 <= width <= 23 and 23 <= height <= 29)
    if len(parts) != 3 or not 160 <= stats[parts[1][1], cv2.CC_STAT_AREA] <= 210:
        return None
    digit = np.uint8(labels == parts[0][1]) * 255
    _, _, width, height, area = stats[parts[0][1]]
    if width >= 21 and 420 <= area <= 470 and height >= 24:
        contours, _ = cv2.findContours(digit, cv2.RETR_CCOMP, cv2.CHAIN_APPROX_SIMPLE)
        if len(contours) == 2:
            return 0
    count = read_number(cv2.cvtColor(digit, cv2.COLOR_GRAY2BGR), 26)
    return count if count in (0, 1, 2, 3) else None


def _sold_cards(frame, include_counts):
    boards = cv2.inRange(frame[220:1356, 700:2250], (0, 45, 105), (45, 135, 215))
    cards = {}
    for left, top, width, height, area in cv2.connectedComponentsWithStats(boards)[2][1:]:
        if not (370 <= width <= 480 and 45 <= height <= 205 and area >= 12000):
            continue
        col = 700 + int(left) + 234
        row = 220 + int(top) - 98
        if row - 101 < 220:
            continue
        crop = frame[row - 101:row - 50, col - 130:col + 130]
        gray = cv2.cvtColor(crop, cv2.COLOR_BGR2GRAY)
        title = cv2.threshold(gray, 220, 255, cv2.THRESH_BINARY)[1]
        text = read_label(cv2.cvtColor(title, cv2.COLOR_GRAY2BGR))
        text = text.replace('约水', '药水').replace('壁垒之式', '壁垒之戒')
        name = next((key for key, label in ITEMS.items() if label == text), None)
        if name:
            target = (col, row + 159)
            card = {'target': target, 'gray': False, 'count_visible': True, 'covered': True}
            if include_counts:
                card['count'] = remaining(frame, target)
            cards[name] = card
    return cards


def _cards(frame, include_counts):
    region = frame[220:1360, 750:2220]
    gray = cv2.cvtColor(region, cv2.COLOR_BGR2GRAY)
    cards = _sold_cards(frame, include_counts)
    for name in ITEMS:
        if name in cards:
            continue
        icon = cv2.resize(_template(name), None, fx=1.05, fy=1.05)
        scores = cv2.matchTemplate(gray, cv2.cvtColor(icon, cv2.COLOR_BGR2GRAY), cv2.TM_CCOEFF_NORMED)
        _, score, _, (left, top) = cv2.minMaxLoc(scores)
        if score < 0.86:
            continue
        height, width = icon.shape[:2]
        patch = region[top:top + height, left:left + width]
        faded = np.mean(np.ptp(patch, axis=2) > 22) < 0.08
        col = 750 + left + width // 2 - (37 if name == 'wall_ring' else 14)
        row = 220 + top + height // 2
        target = (col, row)
        visible = row - 177 >= 220
        card = {'target': target, 'gray': bool(faded), 'count_visible': visible}
        if include_counts and visible and not faded:
            card['count'] = remaining(frame, target)
        cards[name] = card
    return cards


def _confirmation(frame):
    close = frame[390:486, 1753:1849]
    if cv2.countNonZero(cv2.inRange(close, (0, 0, 185), (155, 155, 255))) < 3500:
        return None
    title = cv2.threshold(cv2.cvtColor(frame[408:485, 1130:1420], cv2.COLOR_BGR2GRAY),
                          185, 255, cv2.THRESH_BINARY)[1]
    if not read_label(cv2.cvtColor(title, cv2.COLOR_GRAY2BGR)).startswith('购买商品'):
        return None
    text = read_label(255 - frame[635:715, 990:1550]).replace('约水', '药水')
    item = next((name for name, label in ITEMS.items() if label in text), None)
    medal = _match(frame[830:990, 1260:1470], 'confirm_medal', 0.93)
    price = None
    if medal:
        right = 1260 + medal[0][0] - 65
        price = read_number(frame[855:970, 1090:right], 63, tight_fallback=True)
    valid = item and price == PRICES[item]
    return {'state': 'CONFIRM', 'item': item, 'price': price, 'close': (1801, 438),
            'target': (1275, 910) if valid else None}


def detect_buy_magic_item(frame, *, include_counts=True):
    if frame is None or frame.shape != (1440, 2560, 3):
        return {'state': 'UNKNOWN'}
    close = _close_button(frame, 2214, 153)
    if close:
        tab = frame[468:498, 285:335]
        if cv2.countNonZero(cv2.inRange(tab, (0, 150, 85), (80, 245, 205))) > 1000:
            if _match(frame[1250:1355, 575:695], 'raid_medal', 0.93):
                return {'state': 'SHOP', 'items': _cards(frame, include_counts), 'close': close}
        elif read_label(cv2.resize(frame[116:190, 1150:1400], None, fx=0.75, fy=0.75)) == '每周精选':
            return {'state': 'TABS', 'target': (425, 485), 'close': close}
    if is_home(frame):
        return {'state': 'HOME', 'target': _tent(frame)}
    return _confirmation(frame) or {'state': 'UNKNOWN'}
