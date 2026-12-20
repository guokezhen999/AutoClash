"""Identify build panel, wall selection and upgrade confirmation at 1600×900."""

import re
from pathlib import Path

import cv2

from autoclash.vision.hud_ocr import is_home
from autoclash.vision.ocr import has_text, read_int, read_lines, read_text
from autoclash.vision.sell_magic_item import _close_button
from autoclash.vision.template import load_template, match_template

TEMPLATE_DIR = Path(__file__).resolve().parents[2] / 'res/template/upgrade_wall'
CLOSE = (130, 603)
WALL_NAME = re.compile(r'城[墙墻培](?:[Xx×](\d{1,3}))?')


def _white_price(crop):
    white = cv2.inRange(crop, (225,) * 3, (255,) * 3)
    red = cv2.inRange(crop, (50, 50, 210), (175, 175, 255))
    return cv2.countNonZero(white) > 65 and cv2.countNonZero(red) < 20


def _build(frame):
    # Name centres are 71 px apart. Never assume that the last visible wall
    # is cheapest until the name on the next row is visible.
    lines = read_lines(frame[65:797, 1240:1410], min_height=1464)
    names = [(box.center[1] + 65, ''.join(box.text.split())) for box in lines]
    walls = []
    for y, name in names:
        match = WALL_NAME.fullmatch(name)
        if not match or y + 31 > 797:
            continue
        crop = frame[y + 10:y + 31, 1425:1567]
        white = _white_price(crop)
        price = read_int(crop, min_value=1) if white else None
        walls.append({'price': price, 'count': int(match[1] or 1), 'white': white,
                      'target': (1375, y + 10)})
    screen = {'state': 'BUILD', 'close': CLOSE, 'walls': walls, 'scroll': True}
    if not walls:
        return screen
    last_y = walls[-1]['target'][1] - 10
    below = [name for y, name in names if 64 <= y - last_y <= 79]
    if not below or any(WALL_NAME.match(name) for name in below):
        return screen
    screen['scroll'] = False
    candidates = [wall for wall in walls if wall['white']]
    if candidates and all(wall['price'] for wall in candidates):
        screen.update(min(candidates, key=lambda item: item['price']))
    return screen


def _selection(frame):
    # Locate the two currency icons independently. The blue wall-ring button
    # alongside them is never a valid payment target.
    buttons = {}
    for name in ('gold', 'elixir'):
        hit = match_template(frame, load_template(TEMPLATE_DIR / f'{name}.png'),
                             roi=(210, 720, 990, 760), threshold=0.85, max_diff=30)
        if hit:
            buttons[name] = hit.center
    if not buttons:
        return None

    title = read_text(frame[492:551, 412:786])
    if not re.match('城[墙墻]', title):
        return None
    actions = read_lines(frame[654:698, 255:900], min_height=88)
    screen = {'state': 'WALL', 'close': CLOSE, 'gold': None, 'elixir': None, 'price': None}
    for name, (x, y) in buttons.items():
        crop = frame[y - 10:y + 10, x - 123:x - 10]
        if _white_price(crop):
            screen[name] = (x - 57, y + 50)
            if screen['price'] is None:
                screen['price'] = read_int(crop, min_value=1)

    targets = sorted(255 + box.center[0] for box in actions
                     if box.text.startswith(('移除城', '添加城')))
    quantity = re.search(r'[×Xx](\d{1,3})$', title)
    if targets and not quantity:
        # A narrow ×1 often reads as xI against the village background.
        label = read_text(frame[492:551, 412:786], mode='white')
        quantity = re.search(r'[×Xx](\d{1,3}|I)', label)
    if targets or quantity:
        screen.update(state='WALL_BATCH', quantity=int(quantity[1].replace('I', '1')) if quantity else None)
        if len(targets) == 3:
            screen.update(minus_one=(targets[0], 634), plus_ten=(targets[1], 634),
                          plus_one=(targets[2], 634))
    else:
        for box in actions:
            if box.text == '升级更多':
                screen['more'] = (255 + box.center[0], 634)
    return screen


def _confirmation(frame):
    green = cv2.inRange(frame[600:628, 856:1090], (0, 140, 60), (110, 255, 200))
    if cv2.countNonZero(green) < green.size * 0.75:
        return None
    text = read_text(frame[350:415, 454:1140])
    if '升级选中的城墙' not in text and not has_text(frame[245:319, 709:899], '升级城墙'):
        return None
    match = re.search(r'花费(\d+)[个滴]?(金币|圣水)', text.replace(',', ''))
    screen = {'state': 'CONFIRM', 'cancel': (624, 580), 'resource': None, 'price': None, 'target': None}
    if match:
        resource = 'gold' if match[2] == '金币' else 'elixir'
        screen.update(price=int(match[1]), resource=resource, target=(974, 580))
    return screen


def detect_upgrade_wall(frame, *, closing=False):
    if frame is None or frame.shape != (900, 1600, 3):
        return {'state': 'UNKNOWN'}
    if _close_button(frame, 1573, 30) and has_text(frame[16:47, 1336:1433], '建筑和英雄'):
        if closing:
            return {'state': 'BUILD', 'close': CLOSE}
        return _selection(frame) or _build(frame)
    if is_home(frame):
        return {'state': 'HOME', 'target': (1495, 798)}
    return _confirmation(frame) or {'state': 'UNKNOWN'}
