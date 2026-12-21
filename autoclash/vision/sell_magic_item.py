"""Read-only magic item recognition for Chinese 1600×900 screenshots."""

from pathlib import Path

import cv2

from autoclash.vision.hud_ocr import is_home
from autoclash.vision.magic_item_catalog import SELL_ITEMS, match_item_text
from autoclash.vision.ocr import has_text, read_int, read_text
from autoclash.vision.template import load_template, match_template


TEMPLATE_DIR = Path(__file__).resolve().parents[2] / 'res/template/magic_item'
ITEMS = {name: spec.label for name, spec in SELL_ITEMS.items()}


def _template(name):
    return load_template(TEMPLATE_DIR / f'{name}.png', color=True)


def _match(region, name, threshold, *, allow_gray=False, scales=(1.0,), max_diff=22):
    hit = match_template(
        region, _template(name), threshold=threshold, scales=scales,
        mode='auto' if allow_gray else 'color',
        max_diff=max_diff, check_faded=allow_gray,
    )
    if hit is None:
        return None
    return hit.center, hit.gray


def _stock_line(frame, target, name):
    center = target[0] - SELL_ITEMS[name].sell.stock_dx
    line = target[1] + 66
    if line + 21 > 772:
        return None
    crop = frame[line - 21:line + 21, center - 66:center + 66]
    mask = cv2.inRange(crop, (181,) * 3, (255,) * 3)
    stats = cv2.connectedComponentsWithStats(mask)[2][1:]
    separators = [(left, width) for left, _, width, height, area in stats
                  if 17 <= width <= 23 and 23 <= height <= 29 and 160 <= area <= 235]
    if len(separators) != 1:
        return None
    left, width = separators[0]
    parts = sorted((col, span) for col, _, span, height, _ in stats
                   if col + span < left and 23 <= height <= 29)
    if not parts or not any(col >= left + width and 23 <= height <= 29
                            for col, _, _, height, _ in stats):
        return None
    return crop, left, width, parts


def _stock(line, *, include_capacity=False):
    crop, left, width, parts = line
    x0 = max(0, parts[0][0] - 2)
    x1 = min(left, parts[-1][0] + parts[-1][1] + 2)
    count = read_int(crop[:, x0:x1], mode='auto', min_value=0)
    if count is None:
        count = read_int(crop[:, :left], mode='auto', min_value=0)
    if count is None and len(parts) == 2:
        digits = [read_int(crop[:, max(0, col - 1):col + span + 2], mode='auto', min_value=0, max_value=9)
                  for col, span in parts]
        if all(digit is not None for digit in digits):
            count = 10 * digits[0] + digits[1]
    capacity = read_int(crop[:, left + width:], mode='auto', min_value=1) if include_capacity else None
    return count, capacity


def item_count(frame, target, name):
    line = _stock_line(frame, target, name)
    if line is None:
        raise ValueError(f'{ITEMS[name]}数量栏不可见')
    count, _ = _stock(line)
    if count is None or count < 1:
        raise ValueError(f'{ITEMS[name]}库存无法确认，停止出售')
    return count


def _inventory(frame, include_counts, items=None):
    target_items = tuple(SELL_ITEMS) if items is None else tuple(items)
    region = frame[169:772, 69:1531]
    found = {}
    for name in target_items:
        threshold = SELL_ITEMS[name].sell.threshold
        match = _match(region, name, threshold, allow_gray=True)
        if not match:
            continue
        (col, row), faded = match
        target = (col + 69, row + 169)
        line = _stock_line(frame, target, name)
        found[name] = {'target': target, 'gray': faded, 'count_visible': line is not None}
        if include_counts and line is not None:
            count, capacity = _stock(line, include_capacity=True)
            found[name].update(count=count, capacity=capacity)
    return found


def _confirmation_item(frame, items=None):
    target_items = tuple(SELL_ITEMS) if items is None else tuple(items)
    region = frame[306:519, 506:734]
    matches = [
        name for name in target_items
        if _match(region, name, 0.88, scales=(1.7, 1.9)) is not None
    ]
    return matches[0] if len(matches) == 1 else None


def _detail_item(frame):
    title = read_text(frame[91:125, 694:900], mode='auto', lang='chi_sim')
    return match_item_text(title, SELL_ITEMS, exact=True)


def _close_button(frame, col, row):
    close = frame[row - 21:row + 20, col - 21:col + 20]
    red = cv2.countNonZero(cv2.inRange(close, (0, 0, 185), (155, 155, 255)))
    white = cv2.countNonZero(cv2.inRange(close, (210,) * 3, (255,) * 3))
    return (col, row) if red > 330 and white > 115 else None


def detect_sell_magic_item(frame, *, states=('HOME', 'CONFIRM', 'DETAIL', 'INVENTORY'), include_counts=True, items=None):
    if frame is None or frame.shape != (900, 1600, 3):
        return {'state': 'UNKNOWN'}
    if 'HOME' in states and is_home(frame):
        bag = _match(frame[775:894, 1269:1394], 'bag', 0.92)
        if bag:
            (col, row), _ = bag
            return {'state': 'HOME', 'target': (1269 + col, 775 + row)}
    if 'CONFIRM' in states and has_text(frame[219:278, 656:881], '出售魔法物品'):
        item = _confirmation_item(frame, items=items)
        confirm = has_text(frame[575:631, 919:1025], '确定')
        return {'state': 'CONFIRM', 'item': item, 'target': (972, 603) if item and confirm else None}
    if 'DETAIL' in states and has_text(frame[713:763, 478:556], '出售'):
        item = _detail_item(frame)
        return {'state': 'DETAIL', 'item': item, 'target': (517, 738) if item else None,
                'close': _close_button(frame, 1236, 105)}
    if 'INVENTORY' in states and has_text(frame[103:138, 525:631], '魔法物品'):
        return {'state': 'INVENTORY', 'items': _inventory(frame, include_counts, items=items),
                'close': _close_button(frame, 1513, 111)}
    return {'state': 'UNKNOWN'}
