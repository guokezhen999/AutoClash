"""Verify each item once, then sell the initial quantity at fixed intervals."""

import logging

from autoclash.device.jitter import sleep_jitter
from autoclash.vision.magic_item_catalog import SELL_ITEMS, normalize_sell_items
from autoclash.vision.sell_magic_item import ITEMS, detect_sell_magic_item, item_count
from autoclash.workflows._common import CLOSE_JITTER, region_moved, tap_with_delay, wait_state
from autoclash.workflows.interrupt import MAX_RECONNECTS, ReconnectedToHome, handle_interrupt


logger = logging.getLogger(__name__)
TAP_INTERVAL = 0.2
TAP_INTERVAL_JITTER = 0.05
DETAIL_ATTEMPTS = 3
ENTRY_JITTER = (12, 10)
ITEM_JITTER = (14, 10)
BUTTON_JITTER = (20, 10)
SWIPE_JITTER = (24, 12)
SWIPE_DURATION_JITTER = 60


def _wait(device, states, *, item=None, timeout=12, record=None, recover_states=None, items=None):
    def check_item(_frame, screen):
        if item and screen.get('item') not in (None, item):
            raise ValueError(f'{ITEMS[item]} 弹窗未通过复核：{screen}')
        return not item or bool(screen.get('item') == item and screen.get('target'))

    return wait_state(
        device,
        states,
        lambda frame, active: detect_sell_magic_item(frame, states=active, include_counts=False, items=items),
        timeout=timeout,
        interval=(0.06, 0.02),
        record=record,
        record_non_match=True,
        dedup_record=True,
        recover_states=recover_states,
        predicate=check_item,
        interrupt_handler=handle_interrupt,
        sleep_fn=sleep_jitter,
    )


def _scroll(device, frame, down, *, items=None):
    start, end = (300, 619) if down else (619, 300)
    device.swipe(
        813, start, 813, end, 380,
        start_jitter=SWIPE_JITTER, end_jitter=SWIPE_JITTER,
        duration_jitter=SWIPE_DURATION_JITTER,
    )
    sleep_jitter(0.15, 0.04)
    current, screen = _wait(device, ('INVENTORY',), items=items)
    moved = region_moved(frame, current, (94, 169, 1500, 763), step=6, channel=1, threshold=10, strict=True)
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
    tap_with_delay(
        device, target, jitter=jitter,
        delay=TAP_INTERVAL, delay_jitter=TAP_INTERVAL_JITTER, sleep_fn=sleep_jitter,
    )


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
    reconnects = 0
    while True:
        try:
            view = _open_inventory(device, record, items=target_items)
            for name in target_items:
                if name in submitted:
                    continue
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
            break
        except ReconnectedToHome:
            if all(name in submitted for name in target_items):
                logger.info('关闭背包中途掉线重连已回到家乡，出售流程已完成')
                break
            reconnects += 1
            if reconnects > MAX_RECONNECTS:
                raise ValueError('出售魔法物品连续触发掉线重连次数已达上限')
            logger.info('出售魔法物品中途掉线重连已回到家乡，重新执行流程（第 %d/%d 次重连）',
                        reconnects, MAX_RECONNECTS)
            continue
    if skipped:
        return {'state': 'PARTIAL', 'submitted': submitted, 'skipped': skipped}
    return {'state': 'DONE', 'submitted': submitted}
