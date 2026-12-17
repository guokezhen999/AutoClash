"""Read the weekly raid medal shop on Chinese 1600×900 screens."""

import cv2
import numpy as np

from autoclash.vision.hud_ocr import is_home
from autoclash.vision.ocr import has_text, read_int, read_text
from autoclash.vision.sell_magic_item import ITEMS, _close_button, _match, _template
from autoclash.vision.template import match_template


PRICES = {'clock_tower_potion': 100, 'resource_potion': 115, 'wall_ring': 225}


def medal_balance(frame):
    return read_int(frame[798:835, 200:363], mode='auto', min_value=0)


def _tent(frame):
    region = frame[88:781, 113:1413]
    for name, offset in [('tent_uncovered', 0), ('tent', 0), ('tent_small', -2)]:
        match = _match(region, name, 0.89)
        if match:
            (col, row), _ = match
            return col + 113 + offset, row + 88 + 6
    return None


def remaining(frame, target):
    col, row = target
    line = frame[row - 111:row - 88, col - 25:col + 25]
    mask = cv2.inRange(line, (181,) * 3, (255,) * 3)
    _, labels, stats, _ = cv2.connectedComponentsWithStats(mask)
    parts = sorted((left, index) for index, (left, _, width, height, _) in enumerate(stats[1:], 1)
                   if 0 < left < line.shape[1] - width and 4 <= width <= 15 and 13 <= height <= 19)
    if len(parts) != 3 or not 55 <= stats[parts[1][1], cv2.CC_STAT_AREA] <= 95:
        return None
    digit = np.uint8(labels == parts[0][1]) * 255
    _, _, width, height, area = stats[parts[0][1]]
    if width >= 12 and 150 <= area <= 200 and height >= 14:
        contours, _ = cv2.findContours(digit, cv2.RETR_CCOMP, cv2.CHAIN_APPROX_SIMPLE)
        if len(contours) == 2:
            return 0
    return read_int(255 - digit, mode='raw', min_value=0, max_value=3)


def _sold_cards(frame, include_counts):
    boards = cv2.inRange(frame[138:848, 438:1406], (0, 45, 105), (45, 135, 215))
    cards = {}
    for left, top, width, height, area in cv2.connectedComponentsWithStats(boards)[2][1:]:
        if not (231 <= width <= 300 and 28 <= height <= 128 and area >= 4680):
            continue
        col = 438 + int(left) + 146
        row = 138 + int(top) - 61
        if row - 63 < 138:
            continue
        crop = frame[row - 63:row - 31, col - 81:col + 81]
        text = read_text(crop, mode='auto', lang='chi_sim')
        text = text.replace('约水', '药水').replace('壁垒之式', '壁垒之戒')
        name = next((key for key, label in ITEMS.items() if label == text), None)
        if name:
            target = (col, row + 99)
            card = {'target': target, 'gray': False, 'count_visible': True, 'covered': True}
            if include_counts:
                card['count'] = remaining(frame, target)
            cards[name] = card
    return cards


def _cards(frame, include_counts):
    cards = _sold_cards(frame, include_counts)
    shop_roi = (469, 138, 1388, 850)
    for name in ITEMS:
        if name in cards:
            continue
        hit = match_template(
            frame, _template(name), roi=shop_roi, threshold=0.86,
            scales=(1.05,), mode='auto', check_faded=True,
        )
        if hit is None:
            continue
        col = hit.center[0] - (23 if name == 'wall_ring' else 9)
        row = hit.center[1]
        target = (col, row)
        visible = row - 111 >= 138
        card = {'target': target, 'gray': hit.gray, 'count_visible': visible}
        if include_counts and visible and not hit.gray:
            card['count'] = remaining(frame, target)
        cards[name] = card
    return cards


def _confirmation(frame):
    close = frame[244:304, 1096:1156]
    if cv2.countNonZero(cv2.inRange(close, (0, 0, 185), (155, 155, 255))) < 1360:
        return None
    if not has_text(frame[255:303, 706:888], '购买商品', exact=False):
        return None
    text = read_text(frame[397:447, 619:969], mode='raw', lang='chi_sim').replace('约水', '药水')
    item = next((name for name, label in ITEMS.items() if label in text), None)
    medal = _match(frame[519:619, 788:919], 'confirm_medal', 0.93)
    price = None
    if medal:
        right = 788 + medal[0][0] - 41
        price = read_int(frame[534:606, 681:right], mode='auto', min_value=0)
    valid = item and price == PRICES[item]
    return {'state': 'CONFIRM', 'item': item, 'price': price, 'close': (1126, 274),
            'target': (797, 569) if valid else None}


def detect_buy_magic_item(frame, *, include_counts=True):
    if frame is None or frame.shape != (900, 1600, 3):
        return {'state': 'UNKNOWN'}
    close = _close_button(frame, 1384, 96)
    if close:
        tab = frame[293:311, 178:209]
        if cv2.countNonZero(cv2.inRange(tab, (0, 150, 85), (80, 245, 205))) > 390:
            if _match(frame[781:847, 359:434], 'raid_medal', 0.93):
                return {'state': 'SHOP', 'items': _cards(frame, include_counts), 'close': close}
        elif has_text(frame[73:119, 719:875], '每周精选'):
            return {'state': 'TABS', 'target': (266, 303), 'close': close}
    if is_home(frame):
        return {'state': 'HOME', 'target': _tent(frame)}
    return _confirmation(frame) or {'state': 'UNKNOWN'}
