"""Verify each item once, then sell the initial quantity at fixed intervals."""

import logging
import time

import cv2

from autoclash.vision.sell_magic_item import ITEMS, detect_sell_magic_item, item_count


logger = logging.getLogger(__name__)
TAP_INTERVAL = 0.2
DETAIL_ATTEMPTS = 3


def _wait(device, states, *, item=None, timeout=12, record=None):
    deadline = time.monotonic() + timeout
    previous = None
    while time.monotonic() < deadline:
        frame = device.screenshot()
        screen = detect_sell_magic_item(frame, states=states, include_counts=False)
        if record and screen != previous:
            record(screen, frame)
        if screen['state'] in states:
            if item and screen.get('item') not in (None, item):
                raise ValueError(f'{ITEMS[item]} 弹窗未通过复核：{screen}')
            if not item or (screen.get('item') == item and screen.get('target')):
                return frame, screen
        previous = screen
        time.sleep(0.06)
    raise ValueError(f'等待 {states} 超时，最后识别结果：{previous}')


def _scroll(device, frame, down):
    start, end = (480, 990) if down else (990, 480)
    device.swipe(1300, start, 1300, end, 380)
    time.sleep(0.15)
    current, screen = _wait(device, ('INVENTORY',))
    before = frame[270:1220:6, 150:2400:6]
    after = current[270:1220:6, 150:2400:6]
    moved = cv2.mean(cv2.absdiff(before, after))[1] > 10
    return (current, screen), moved


def _find(device, view, name):
    item = view[1]['items'].get(name)
    if item and (item['gray'] or item['count_visible']):
        return view
    for down in (False, True):
        for _ in range(6):
            if item:
                logger.info('%s 数量栏未露全，滑动后重新定位', ITEMS[name])
            view, moved = _scroll(device, view[0], down)
            item = view[1]['items'].get(name)
            if item and (item['gray'] or item['count_visible']):
                return view
            if not moved:
                break
    raise ValueError(f'未找到{ITEMS[name]}或数量栏未露全')


def _open_inventory(device, record=None):
    states = ('HOME', 'INVENTORY')
    view = _wait(device, states, record=record)
    if view[1]['state'] == 'HOME':
        device.tap(*view[1]['target'])
        view = _wait(device, ('INVENTORY',), record=record)
    return view


def _close_inventory(device, view, record):
    close = view[1].get('close')
    if not close:
        raise ValueError('未识别到背包关闭按钮')
    device.tap(*close)
    _wait(device, ('HOME',), record=record)
    logger.info('背包已关闭，已返回家乡')


def _tap(device, target):
    device.tap(*target)
    time.sleep(TAP_INTERVAL)


def _sell_stack(device, view, name, detail, record):
    frame, inventory = view
    item = inventory['items'][name]
    count = item_count(frame, item['target'], name)
    logger.info('%s 数量 %d', ITEMS[name], count)
    _tap(device, detail['target'])
    _, confirm = _wait(device, ('CONFIRM',), item=name, record=record)
    _tap(device, confirm['target'])
    for _ in range(count - 1):
        _tap(device, item['target'])
        _tap(device, detail['target'])
        _tap(device, confirm['target'])
    return count


def sell_magic_item(device, record=None):
    view = _open_inventory(device, record)
    submitted = {}
    skipped = []
    for name, label in ITEMS.items():
        for attempt in range(1, DETAIL_ATTEMPTS + 1):
            view = _find(device, view, name)
            item = view[1]['items'][name]
            if item['gray']:
                logger.info('%s 灰色，跳过', label)
                submitted[name] = 0
                break
            _tap(device, item['target'])
            _, detail = _wait(device, ('DETAIL',), record=record)
            if detail['item'] == name and detail['target']:
                submitted[name] = _sell_stack(device, view, name, detail, record)
                view = _wait(device, ('INVENTORY',), record=record)
                break
            actual = ITEMS.get(detail['item'], '无法识别')
            logger.warning('%s 详情为%s，关闭详情（%d/%d）', label, actual, attempt, DETAIL_ATTEMPTS)
            if not detail.get('close'):
                raise ValueError('未识别到详情关闭按钮，停止操作')
            _tap(device, detail['close'])
            view = _wait(device, ('INVENTORY',), record=record)
        else:
            logger.warning('%s 详情连续不符，跳过', label)
            skipped.append(name)
            submitted[name] = 0
    _close_inventory(device, view, record)
    if skipped:
        return {'state': 'PARTIAL', 'submitted': submitted, 'skipped': skipped}
    return {'state': 'DONE', 'submitted': submitted}
