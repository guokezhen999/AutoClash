"""Read the weekly raid medal shop on Chinese 1600×900 screens."""

import cv2
import numpy as np

from autoclash.vision._common import red_close_button
from autoclash.vision.hud_ocr import is_home
from autoclash.vision.magic_item_catalog import BUY_ITEMS, match_item_text
from autoclash.vision.ocr import has_text, read_int, read_text
from autoclash.vision.sell_magic_item import _match, _template
from autoclash.vision.template import match_template


PRICES = {name: spec.buy.price for name, spec in BUY_ITEMS.items()}
TENT_SCALES = (1.0, 1.2, 1.4, 1.6, 1.8, 2.0, 2.3, 2.6)


def medal_balance(frame):
    return read_int(frame[798:835, 200:363], mode='auto', min_value=0)


def _tent(frame):
    roi = (113, 88, 1413, 781)
    for name, offset in [('tent_uncovered', 0), ('tent', 0), ('tent_small', -2)]:
        hit = match_template(frame, _template(name), roi=roi, threshold=0.89, max_diff=22)
        if hit:
            col, row = hit.center
            return col + offset, row + 6

    # The “新” badge can cover the roof, and resource bubbles can hide the right side.
    # Cropping eight rows shifts the first template's center down by four pixels.
    for template, dx, dy in [(_template('tent_uncovered')[8:], 0, 2), (_template('tent_small'), -2, 6)]:
        hit = match_template(
            frame, template, roi=roi, threshold=0.90, max_diff=18,
            scales=TENT_SCALES, mode='gray',
        )
        if hit:
            col, row = hit.center
            return col + round(dx * hit.scale), row + round(dy * hit.scale)
    return None


def remaining(frame, target, *, max_value=3):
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
    return read_int(255 - digit, mode='raw', min_value=0, max_value=max_value)


def _sold_cards(frame, include_counts, items=None):
    target_items = tuple(BUY_ITEMS) if items is None else tuple(items)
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
        name = match_item_text(text, target_items, exact=True)
        if name:
            target = (col, row + 99)
            card = {'target': target, 'gray': False, 'count_visible': True, 'covered': True}
            if include_counts:
                card['count'] = remaining(frame, target, max_value=BUY_ITEMS[name].buy.max_count)
            cards[name] = card
    return cards


def _cards(frame, include_counts, items=None):
    target_items = tuple(BUY_ITEMS) if items is None else tuple(items)
    cards = _sold_cards(frame, include_counts, items=target_items)
    shop_roi = (469, 138, 1388, 850)
    for name in target_items:
        if name in cards:
            continue
        spec = BUY_ITEMS[name].buy
        hit = match_template(
            frame, _template(name), roi=shop_roi, threshold=spec.threshold,
            scales=(1.05,), mode='auto', check_faded=True,
        )
        if hit is None:
            continue
        col = hit.center[0] - spec.card_dx
        row = hit.center[1]
        if hit.gray and row - 162 >= 138:
            title = read_text(frame[row - 162:row - 130, col - 81:col + 81], mode='auto', lang='chi_sim')
            title_item = match_item_text(title, BUY_ITEMS, exact=True)
            if title_item and title_item != name:
                continue
        target = (col, row)
        visible = row - 111 >= 138
        card = {'target': target, 'gray': hit.gray, 'count_visible': visible}
        if include_counts and visible and not hit.gray:
            card['count'] = remaining(frame, target, max_value=spec.max_count)
        cards[name] = card
    return cards


def _confirmation(frame, items=None):
    target_items = tuple(BUY_ITEMS) if items is None else tuple(items)
    close = frame[244:304, 1096:1156]
    if cv2.countNonZero(cv2.inRange(close, (0, 0, 185), (155, 155, 255))) < 1360:
        return None
    if not has_text(frame[255:303, 706:888], '购买商品', exact=False):
        return None
    text = read_text(frame[397:447, 619:969], mode='raw', lang='chi_sim')
    item = match_item_text(text, target_items, exact=False)
    medal = _match(frame[519:619, 788:919], 'confirm_medal', 0.93)
    price = None
    if medal:
        right = 788 + medal[0][0] - 41
        price = read_int(frame[534:606, 681:right], mode='auto', min_value=0)
    valid = item and price == BUY_ITEMS[item].buy.price
    return {'state': 'CONFIRM', 'item': item, 'price': price, 'close': (1126, 274),
            'target': (797, 569) if valid else None}


def detect_buy_magic_item(frame, *, include_counts=True, items=None):
    if frame is None or frame.shape != (900, 1600, 3):
        return {'state': 'UNKNOWN'}
    close = red_close_button(frame, 1384, 96)
    if close:
        tab = frame[293:311, 178:209]
        if cv2.countNonZero(cv2.inRange(tab, (0, 150, 85), (80, 245, 205))) > 390:
            if _match(frame[781:847, 359:434], 'raid_medal', 0.93):
                return {'state': 'SHOP', 'items': _cards(frame, include_counts, items=items), 'close': close}
        elif has_text(frame[73:119, 719:875], '每周精选'):
            return {'state': 'TABS', 'target': (266, 303), 'close': close}
    if is_home(frame):
        return {'state': 'HOME', 'target': _tent(frame)}
    return _confirmation(frame, items=items) or {'state': 'UNKNOWN'}
