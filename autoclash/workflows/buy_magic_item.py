"""Buy each weekly offer using its initial remaining purchase count."""

import logging
import time

import cv2

from autoclash.vision.buy_magic_item import PRICES, detect_buy_magic_item, medal_balance, remaining
from autoclash.vision.sell_magic_item import ITEMS
from autoclash.workflows.sell_magic_item import _tap


logger = logging.getLogger(__name__)


def _wait(device, states, record):
    deadline = time.monotonic() + 10
    while time.monotonic() < deadline:
        frame = device.screenshot()
        screen = detect_buy_magic_item(frame, include_counts=False)
        if screen['state'] in states:
            if record:
                record(screen, frame)
            return frame, screen
        time.sleep(0.06)
    raise ValueError(f'等待 {states} 超时，最后识别结果：{screen}')


def _open_shop(device, record):
    view = _wait(device, ('HOME', 'SHOP', 'TABS'), record)
    if view[1]['state'] == 'HOME':
        home = view[1]
        for swipe in [(1580, 890, 1140, 610, 420), (850, 410, 1740, 1030, 550),
                      (850, 410, 1740, 1030, 550)]:
            if home['target']:
                break
            device.swipe(*swipe)
            time.sleep(0.45)
            _, home = _wait(device, ('HOME',), record)
        if not home['target']:
            raise ValueError('未找到商人帐篷')
        _tap(device, home['target'])
        view = _wait(device, ('SHOP', 'TABS'), record)
    if view[1]['state'] == 'TABS':
        _tap(device, view[1]['target'])
        view = _wait(device, ('SHOP',), record)
    return view


def _find(device, view, name, record):
    order = list(PRICES)
    later = order[order.index(name) + 1:]
    moved = True
    for attempt in range(9):
        card = view[1]['items'].get(name)
        if card and (card['gray'] or card['count_visible']):
            return view, card
        if not moved or attempt == 8:
            break
        before = view[0][230:1350:6, 760:2200:6]
        above = card or any(other in view[1]['items'] for other in later)
        start, end = (550, 820) if above else (1070, 480)
        device.swipe(1490, start, 1490, end, 480)
        time.sleep(0.2)
        view = _wait(device, ('SHOP',), record)
        after = view[0][230:1350:6, 760:2200:6]
        moved = cv2.mean(cv2.absdiff(before, after))[1] >= 5
    return view, None


def _buy(device, view, name, card, record):
    if not card:
        return view, None
    if card['gray']:
        return view, 0
    count = remaining(view[0], card['target'])
    logger.info('%s 剩余购买次数：%s', ITEMS[name], count)
    if card.get('covered') and count != 0:
        return view, None
    if not count:
        return view, count
    for _ in range(2):
        _tap(device, card['target'])
        _, confirm = _wait(device, ('CONFIRM',), record)
        if confirm['item'] == name and confirm['target']:
            _tap(device, confirm['target'])
            for _ in range(count - 1):
                _tap(device, card['target'])
                _tap(device, confirm['target'])
            return _wait(device, ('SHOP',), record), count
        _tap(device, confirm['close'])
        view = _wait(device, ('SHOP',), record)
        card = view[1]['items'].get(name)
        if not card or card['gray']:
            break
    return view, None


def buy_magic_item(device, record=None):
    submitted = {}
    skipped = []
    view = _open_shop(device, record)
    try:
        for name in PRICES:
            view, card = _find(device, view, name, record)
            view, count = _buy(device, view, name, card, record)
            if count is None:
                logger.warning('未能确认%s，跳过', ITEMS[name])
                skipped.append(name)
            submitted[name] = count or 0
    except (ValueError, RuntimeError, OSError, cv2.error):
        _, screen = _wait(device, ('SHOP', 'CONFIRM', 'HOME'), record)
        if screen['state'] == 'CONFIRM':
            _tap(device, screen['close'])
            _, screen = _wait(device, ('SHOP',), record)
        if screen['state'] == 'SHOP':
            _tap(device, screen['close'])
            _wait(device, ('HOME',), record)
        raise
    _tap(device, view[1]['close'])
    _wait(device, ('HOME',), record)
    if skipped:
        return {'state': 'PARTIAL', 'submitted': submitted, 'skipped': skipped}
    return {'state': 'DONE', 'submitted': submitted}


def buy_verified(device, record=None):
    balances = []

    def observe(screen, frame):
        if screen['state'] == 'SHOP':
            balances.append(medal_balance(frame))
            screen = dict(screen, balance=balances[-1])
        if record:
            record(screen, frame)

    result = buy_magic_item(device, observe)
    expected = sum(PRICES[name] * count for name, count in result['submitted'].items())
    spent = None
    if balances and None not in (balances[0], balances[-1]):
        spent = balances[0] - balances[-1]
    result.update(expected=expected, spent=spent)
    if spent != expected:
        result['state'] = 'UNVERIFIED'
    return result
