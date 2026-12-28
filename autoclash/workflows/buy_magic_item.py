"""Buy each weekly offer using its initial remaining purchase count."""

import logging

import cv2

from autoclash.device.jitter import sleep_jitter
from autoclash.vision.buy_magic_item import detect_buy_magic_item, medal_balance, remaining
from autoclash.vision.magic_item_catalog import BUY_ITEMS, normalize_buy_items
from autoclash.workflows._common import (
    CLOSE_JITTER,
    TOP_LEFT_SWIPES,
    region_moved,
    tap_with_delay,
    wait_state,
    zoom_out_home,
)
from autoclash.workflows.interrupt import MAX_RECONNECTS, ReconnectedToHome, handle_interrupt


logger = logging.getLogger(__name__)
TENT_JITTER = (10, 10)
TAB_JITTER = (16, 10)
CARD_JITTER = (18, 12)
CONFIRM_JITTER = (20, 10)
SWIPE_JITTER = (20, 12)
SWIPE_DURATION_JITTER = 60


def _tap(device, target, *, jitter):
    tap_with_delay(device, target, jitter=jitter, sleep_fn=sleep_jitter)


def _wait(device, states, record, *, recover_states=None, items=None):
    return wait_state(
        device,
        states,
        lambda frame, _active: detect_buy_magic_item(frame, include_counts=False, items=items),
        timeout=10,
        interval=(0.06, 0.02),
        record=record,
        recover_states=recover_states,
        interrupt_handler=handle_interrupt,
        sleep_fn=sleep_jitter,
    )


def _open_shop(device, record, *, items=None):
    states = ('HOME', 'SHOP', 'TABS')
    view = _wait(device, states, record, items=items)
    for _ in range(4):
        if view[1]['state'] == 'SHOP':
            return view
        if view[1]['state'] == 'HOME':
            home = view[1]
            for swipe in TOP_LEFT_SWIPES:
                if home['target']:
                    break
                device.swipe(
                    *swipe,
                    start_jitter=SWIPE_JITTER, end_jitter=SWIPE_JITTER,
                    duration_jitter=SWIPE_DURATION_JITTER,
                )
                sleep_jitter(0.45, 0.10)
                _, home = _wait(device, ('HOME',), record, items=items)
            if not home['target']:
                # At high zoom the bottom toolbar can still obscure the trader.
                zoom_out_home(device)
                _, home = _wait(device, ('HOME',), record, items=items)
            if not home['target']:
                raise ValueError('未找到商人帐篷')
            _tap(device, home['target'], jitter=TENT_JITTER)
            view = _wait(device, ('SHOP', 'TABS'), record, recover_states=states, items=items)
            continue
        if view[1]['state'] == 'TABS':
            _tap(device, view[1]['target'], jitter=TAB_JITTER)
            view = _wait(device, ('SHOP',), record, recover_states=states, items=items)
    raise ValueError(f'未能打开商人商店，最后识别结果：{view[1]}')


def _find(device, view, name, target_items, record):
    order = list(target_items)
    later = order[order.index(name) + 1:]
    card = view[1]['items'].get(name)
    if card and (card['gray'] or card['count_visible']):
        return view, card
    above = bool(card or any(other in view[1]['items'] for other in later))
    reversed_once = False
    for _ in range(9):
        before_frame = view[0]
        start, end = (344, 513) if above else (669, 300)
        device.swipe(
            931, start, 931, end, 480,
            start_jitter=SWIPE_JITTER, end_jitter=SWIPE_JITTER,
            duration_jitter=SWIPE_DURATION_JITTER,
        )
        sleep_jitter(0.2, 0.05)
        view = _wait(device, ('SHOP',), record, items=target_items)
        card = view[1]['items'].get(name)
        if card and (card['gray'] or card['count_visible']):
            return view, card
        moved = region_moved(before_frame, view[0], (475, 144, 1375, 844), step=6, channel=1, threshold=5)
        if not moved:
            if reversed_once:
                break
            above = not above
            reversed_once = True
    return view, None


def _buy(device, view, name, card, target_items, record):
    if not card:
        return view, None
    if card['gray']:
        return view, 0
    spec = BUY_ITEMS[name]
    count = remaining(view[0], card['target'], max_value=spec.buy.max_count)
    logger.info('%s 剩余购买次数：%s', spec.label, count)
    if card.get('covered') and count != 0:
        return view, None
    if not count:
        return view, count
    for _ in range(2):
        _tap(device, card['target'], jitter=CARD_JITTER)
        _, confirm = _wait(device, ('CONFIRM',), record, items=(name,))
        if confirm['item'] == name and confirm['target']:
            _tap(device, confirm['target'], jitter=CONFIRM_JITTER)
            for _ in range(count - 1):
                _tap(device, card['target'], jitter=CARD_JITTER)
                _tap(device, confirm['target'], jitter=CONFIRM_JITTER)
            return _wait(device, ('SHOP',), record, items=target_items), count
        _tap(device, confirm['close'], jitter=CLOSE_JITTER)
        view = _wait(device, ('SHOP',), record, items=target_items)
        card = view[1]['items'].get(name)
        if not card or card['gray']:
            break
    return view, None


def buy_magic_item(device, record=None, *, items=None, on_error=None):
    target_items = normalize_buy_items(items)
    if not target_items:
        return {'state': 'DONE', 'submitted': {}}
    submitted = {}
    skipped = []
    reconnects = 0
    while True:
        try:
            view = _open_shop(device, record, items=target_items)
            for name in target_items:
                if name in submitted:
                    continue
                view, card = _find(device, view, name, target_items, record)
                view, count = _buy(device, view, name, card, target_items, record)
                if count is None:
                    label = BUY_ITEMS[name].label
                    logger.warning('未能确认%s，跳过', label)
                    if on_error:
                        on_error(f'未能确认{label}', view[0])
                    skipped.append(name)
                submitted[name] = count or 0
            _tap(device, view[1]['close'], jitter=CLOSE_JITTER)
            _wait(device, ('HOME',), record, items=target_items)
            break
        except ReconnectedToHome:
            if all(name in submitted for name in target_items):
                logger.info('关闭商人商店中途掉线重连已回到家乡，购买流程已完成')
                break
            reconnects += 1
            if reconnects > MAX_RECONNECTS:
                raise ValueError('购买魔法物品连续触发掉线重连次数已达上限')
            logger.info('购买魔法物品中途掉线重连已回到家乡，重新执行流程（第 %d/%d 次重连）',
                        reconnects, MAX_RECONNECTS)
            continue
        except (ValueError, RuntimeError, OSError, cv2.error) as error:
            if on_error:
                on_error(error)
            _, screen = _wait(device, ('SHOP', 'CONFIRM', 'HOME'), record, items=target_items)
            if screen['state'] == 'CONFIRM':
                _tap(device, screen['close'], jitter=CLOSE_JITTER)
                _, screen = _wait(device, ('SHOP',), record, items=target_items)
            if screen['state'] == 'SHOP':
                _tap(device, screen['close'], jitter=CLOSE_JITTER)
                _wait(device, ('HOME',), record, items=target_items)
            raise
    if skipped:
        return {'state': 'PARTIAL', 'submitted': submitted, 'skipped': skipped}
    return {'state': 'DONE', 'submitted': submitted}


def buy_verified(device, record=None, *, items=None, on_error=None):
    target_items = normalize_buy_items(items)
    if not target_items:
        return {'state': 'DONE', 'submitted': {}, 'expected': 0, 'spent': 0, 'raid_medals': None}
    balances = []
    last_shop = None

    def observe(screen, frame):
        nonlocal last_shop
        if screen['state'] == 'SHOP':
            if on_error:
                last_shop = frame
            balances.append(medal_balance(frame))
            screen = dict(screen, balance=balances[-1])
        if record:
            record(screen, frame)

    result = buy_magic_item(device, observe, items=target_items, on_error=on_error)
    expected = sum(BUY_ITEMS[name].buy.price * count for name, count in result['submitted'].items())
    spent = None
    if balances and None not in (balances[0], balances[-1]):
        spent = balances[0] - balances[-1]
    balance = next((value for value in reversed(balances) if value is not None), None)
    result.update(expected=expected, spent=spent, raid_medals=balance)
    if result['state'] == 'RECONNECTED':
        return result
    if spent != expected:
        if on_error:
            on_error(f'奖章支出未核实：预计 {expected}，实测 {spent}', last_shop)
        result['state'] = 'UNVERIFIED'
    return result
