"""Read-only magic item recognition for Chinese 2560×1440 screenshots."""

from functools import lru_cache
from pathlib import Path

import cv2
import numpy as np

from autoclash.vision.digits import read_number
from autoclash.vision.hud_ocr import has_label, is_home, read_label


TEMPLATE_DIR = Path(__file__).resolve().parents[2] / 'res/template/magic_item'
ITEMS = {
    'resource_potion': '资源药水',
    'clock_tower_potion': '时光钟楼药水',
    'wall_ring': '壁垒之戒',
}


@lru_cache(maxsize=None)
def _template(name):
    path = TEMPLATE_DIR / f'{name}.png'
    image = cv2.imread(str(path))
    if image is None:
        raise FileNotFoundError(path)
    return image


def _match(region, name, threshold, *, gray=None):
    template = _template(name)
    if gray is None:
        scores = cv2.matchTemplate(region, template, cv2.TM_CCOEFF_NORMED)
    else:
        scores = cv2.matchTemplate(gray, cv2.cvtColor(template, cv2.COLOR_BGR2GRAY), cv2.TM_CCOEFF_NORMED)
    _, score, _, (left, top) = cv2.minMaxLoc(scores)
    if score < threshold:
        return None
    height, width = template.shape[:2]
    patch = region[top:top + height, left:left + width]
    faded = gray is not None and np.mean(np.ptp(patch, axis=2) > 22) < 0.08
    if not faded and cv2.absdiff(patch, template).mean() > 22:
        return None
    return (left + width // 2, top + height // 2), bool(faded)


def _number(crop):
    for scale in (0.8, 1.0, 0.7):
        value = read_number(cv2.resize(crop, None, fx=scale, fy=1), 42)
        if value is not None:
            return value
    return None


def _stock_line(frame, target, name):
    center = target[0] - (32 if name == 'wall_ring' else 10)
    line = target[1] + 106
    if line + 33 > 1235:
        return None
    crop = frame[line - 33:line + 33, center - 105:center + 105]
    mask = cv2.inRange(crop, (181,) * 3, (255,) * 3)
    stats = cv2.connectedComponentsWithStats(mask)[2][1:]
    separators = [(left, width) for left, _, width, height, area in stats
                  if 29 <= width <= 35 and 39 <= height <= 45 and 440 <= area <= 550]
    if len(separators) != 1:
        return None
    left, width = separators[0]
    parts = sorted((col, span) for col, _, span, height, _ in stats
                   if col + span < left and 38 <= height <= 45)
    if not parts or not any(col >= left + width and 38 <= height <= 45
                            for col, _, _, height, _ in stats):
        return None
    return crop, left, width, parts


def _stock(line, *, include_capacity=False):
    crop, left, width, parts = line
    count = _number(crop[:, :left])
    if count is None and len(parts) == 2:
        digits = [_number(crop[:, col - 2:col + span + 2]) for col, span in parts]
        if all(digit is not None and 0 <= digit <= 9 for digit in digits):
            count = 10 * digits[0] + digits[1]
    capacity = _number(crop[:, left + width:]) if include_capacity else None
    return count, capacity


def item_count(frame, target, name):
    line = _stock_line(frame, target, name)
    if line is None:
        raise ValueError(f'{ITEMS[name]}数量栏不可见')
    count, _ = _stock(line)
    if count is None or count < 1:
        raise ValueError(f'{ITEMS[name]}库存无法确认，停止出售')
    return count


def _inventory(frame, include_counts):
    region = frame[270:1235, 110:2450]
    gray = cv2.cvtColor(region, cv2.COLOR_BGR2GRAY)
    items = {}
    for name in ITEMS:
        threshold = 0.84 if name == 'wall_ring' else 0.90
        match = _match(region, name, threshold, gray=gray)
        if not match:
            continue
        (col, row), faded = match
        target = (col + 110, row + 270)
        line = _stock_line(frame, target, name)
        items[name] = {'target': target, 'gray': faded, 'count_visible': line is not None}
        if include_counts and line is not None:
            count, capacity = _stock(line, include_capacity=True)
            items[name].update(count=count, capacity=capacity)
    return items


def _confirmation_item(frame):
    region = frame[490:830, 810:1175]
    icons = [cv2.resize(region, None, fx=1 / scale, fy=1 / scale) for scale in (1.7, 1.9)]
    matches = [name for name in ITEMS if any(_match(icon, name, 0.88) for icon in icons)]
    return matches[0] if len(matches) == 1 else None


def _detail_item(frame):
    crop = frame[145:200, 1110:1440]
    for scale in (1.0, 0.65, 0.9, 1.5):
        title = read_label(cv2.resize(crop, None, fx=scale, fy=scale, interpolation=cv2.INTER_CUBIC))
        for name, label in ITEMS.items():
            if title == label:
                return name
    return None


def _close_button(frame, col, row):
    close = frame[row - 33:row + 32, col - 33:col + 32]
    red = cv2.countNonZero(cv2.inRange(close, (0, 0, 185), (155, 155, 255)))
    white = cv2.countNonZero(cv2.inRange(close, (210,) * 3, (255,) * 3))
    return (col, row) if red > 850 and white > 300 else None


def detect_sell_magic_item(frame, *, states=('HOME', 'CONFIRM', 'DETAIL', 'INVENTORY'), include_counts=True):
    if frame is None or frame.shape != (1440, 2560, 3):
        return {'state': 'UNKNOWN'}
    if 'HOME' in states and is_home(frame):
        bag = _match(frame[1240:1430, 2030:2230], 'bag', 0.92)
        if bag:
            (col, row), _ = bag
            return {'state': 'HOME', 'target': (2030 + col, 1240 + row)}
    if 'CONFIRM' in states and has_label(frame[350:445, 1050:1410], '出售魔法物品'):
        item = _confirmation_item(frame)
        confirm = has_label(frame[920:1010, 1470:1640], '确定')
        screen = {'state': 'CONFIRM', 'item': item, 'target': (1555, 965) if item and confirm else None}
        return screen
    if 'DETAIL' in states and has_label(frame[1140:1220, 765:890], '出售'):
        item = _detail_item(frame)
        return {'state': 'DETAIL', 'item': item, 'target': (827, 1180) if item else None,
                'close': _close_button(frame, 1978, 168)}
    if 'INVENTORY' in states:
        tab = cv2.resize(frame[165:220, 840:1010], None, fx=1.5, fy=1.5, interpolation=cv2.INTER_CUBIC)
        if has_label(tab, '魔法物品'):
            return {'state': 'INVENTORY', 'items': _inventory(frame, include_counts), 'close': _close_button(frame, 2420, 178)}
    return {'state': 'UNKNOWN'}
