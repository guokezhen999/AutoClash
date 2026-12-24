"""Verify each item once, then sell the initial quantity at fixed intervals."""

import logging
import time

import cv2

from autoclash.device.jitter import sleep_jitter
from autoclash.vision.magic_item_catalog import SELL_ITEMS, normalize_sell_items
from autoclash.vision.sell_magic_item import ITEMS, detect_sell_magic_item, item_count
from autoclash.workflows.interrupt import ReconnectedToHome, handle_interrupt


logger = logging.getLogger(__name__)
TAP_INTERVAL = 0.2
TAP_INTERVAL_JITTER = 0.05
DETAIL_ATTEMPTS = 3
ENTRY_JITTER = (12, 10)
CLOSE_JITTER = (8, 8)
ITEM_JITTER = (14, 10)
BUTTON_JITTER = (20, 10)
SWIPE_JITTER = (24, 12)
SWIPE_DURATION_JITTER = 60


def _wait(device, states, *, item=None, timeout=12, record=None, recover_states=None, items=None):
    active_states = states
    deadline = time.monotonic() + timeout
    previous = None
    counters = {}
    while time.monotonic() < deadline:
        frame = device.screenshot()
        screen = detect_sell_magic_item(frame, states=active_states, include_counts=False, items=items)
        if screen['state'] in active_states:
            if record and screen != previous:
                record(screen, frame)
            if item and screen.get('item') not in (None, item):
                raise ValueError(f'{ITEMS[item]} 弹窗未通过复核：{screen}')
            if not item or (screen.get('item') == item and screen.get('target')):
                return frame, screen
        else:
            if handle_interrupt(
                device, frame, record=record, counters=counters,
                raise_on_reconnect='HOME' not in active_states,
            ) is not None:
                previous = None
                deadline = time.monotonic() + timeout
                if recover_states is not None:
                    active_states = recover_states
                continue
            if record and screen != previous:
                record(screen, frame)
        previous = screen
        sleep_jitter(0.06, 0.02)
    raise ValueError(f'等待 {active_states} 超时，最后识别结果：{previous}')


def _scroll(device, frame, down, *, items=None):
    start, end = (300, 619) if down else (619, 300)
    device.swipe(
        813, start, 813, end, 380,
        start_jitter=SWIPE_JITTER, end_jitter=SWIPE_JITTER,
        duration_jitter=SWIPE_DURATION_JITTER,
    )
    sleep_jitter(0.15, 0.04)
    current, screen = _wait(device, ('INVENTORY',), items=items)
    before = frame[169:763:6, 94:1500:6]
    after = current[169:763:6, 94:1500:6]
    moved = cv2.mean(cv2.absdiff(before, after))[1] > 10
    return (current, screen), moved


def _find(device, view, name, *, items=None):
    item = view[1]['items'].get(name)
    if item and (item['gray'] or item['count_visible']):
        return view
    for down in (False, True):
        for _ in range(6):
            if item:
                logger.info('%s 数量栏未露全，滑动后重新定位', ITEMS[name])
            view, moved = _scroll(device, view[0], down, items=items)
            item = view[1]['items'].get(name)
            if item and (item['gray'] or item['count_visible']):
                return view
            if not moved:
                break
    raise ValueError(f'未找到{ITEMS[name]}或数量栏未露全')


def _open_inventory(device, record=None, *, items=None):
    states = ('HOME', 'INVENTORY')
    view = _wait(device, states, record=record, items=items)
    for _ in range(3):
        if view[1]['state'] == 'INVENTORY':
            return view
        device.tap(*view[1]['target'], jitter=ENTRY_JITTER)
        view = _wait(device, ('INVENTORY',), record=record, recover_states=states, items=items)
    raise ValueError(f'未能打开背包，最后识别结果：{view[1]}')


def _close_inventory(device, view, record):
    close = view[1].get('close')
    if not close:
        raise ValueError('未识别到背包关闭按钮')
    device.tap(*close, jitter=CLOSE_JITTER)
    _wait(device, ('HOME',), record=record)
    logger.info('背包已关闭，已返回家乡')


def _tap(device, target, *, jitter=ITEM_JITTER):
    device.tap(*target, jitter=jitter)
    sleep_jitter(TAP_INTERVAL, TAP_INTERVAL_JITTER)


def _sell_stack(device, view, name, detail, record):
    frame, inventory = view
    item = inventory['items'][name]
    count = item_count(frame, item['target'], name)
    logger.info('%s 数量 %d', ITEMS[name], count)
    _tap(device, detail['target'], jitter=BUTTON_JITTER)
    _, confirm = _wait(device, ('CONFIRM',), item=name, record=record, items=(name,))
    _tap(device, confirm['target'], jitter=BUTTON_JITTER)
    for _ in range(count - 1):
        _tap(device, item['target'], jitter=ITEM_JITTER)
        _tap(device, detail['target'], jitter=BUTTON_JITTER)
        _tap(device, confirm['target'], jitter=BUTTON_JITTER)
    return count


def sell_magic_item(device, record=None, *, items=None, on_error=None):
    target_items = normalize_sell_items(items)
    if not target_items:
        return {'state': 'DONE', 'submitted': {}}
    submitted = {}
    skipped = []
    try:
        view = _open_inventory(device, record, items=target_items)
        for name in target_items:
            label = SELL_ITEMS[name].label
            for attempt in range(1, DETAIL_ATTEMPTS + 1):
                view = _find(device, view, name, items=target_items)
                item = view[1]['items'][name]
                if item['gray']:
                    logger.info('%s 灰色，跳过', label)
                    submitted[name] = 0
                    break
                _tap(device, item['target'])
                frame, detail = _wait(device, ('DETAIL',), record=record, items=target_items)
                if detail['item'] == name and detail['target']:
                    submitted[name] = _sell_stack(device, view, name, detail, record)
                    view = _wait(device, ('INVENTORY',), record=record, items=target_items)
                    break
                actual = ITEMS.get(detail['item'], '无法识别')
                logger.warning('%s 详情为%s，关闭详情（%d/%d）', label, actual, attempt, DETAIL_ATTEMPTS)
                if not detail.get('close'):
                    raise ValueError('未识别到详情关闭按钮，停止操作')
                if attempt == DETAIL_ATTEMPTS and on_error:
                    on_error(f'{label} 详情连续不符', frame)
                _tap(device, detail['close'], jitter=CLOSE_JITTER)
                view = _wait(device, ('INVENTORY',), record=record, items=target_items)
            else:
                logger.warning('%s 详情连续不符，跳过', label)
                skipped.append(name)
                submitted[name] = 0
        _close_inventory(device, view, record)
    except ReconnectedToHome:
        logger.info('出售魔法物品中途掉线重连已回到家乡，跳过当前步骤')
        return {'state': 'RECONNECTED', 'submitted': submitted, 'skipped': skipped}
    if skipped:
        return {'state': 'PARTIAL', 'submitted': submitted, 'skipped': skipped}
    return {'state': 'DONE', 'submitted': submitted}
