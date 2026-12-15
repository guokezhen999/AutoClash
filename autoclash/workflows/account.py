"""Scan saved accounts or select one by its displayed Supercell ID."""

import time

import cv2

from autoclash.vision.account import account_list, detect_account_screen


MAX_SWIPES = 24
STATES = ('HOME', 'PROFILE', 'SETTINGS', 'ACCOUNTS')


def _wait(device, states, record=None):
    previous = None
    deadline = time.monotonic() + 10
    while time.monotonic() < deadline:
        frame = device.screenshot()
        screen = detect_account_screen(frame, read_cards=False)
        if record and screen != previous:
            record(screen, frame)
            previous = screen
        if screen['state'] in states:
            return frame, screen
        time.sleep(0.1)
    raise ValueError(f'等待 {states} 超时，最后识别结果：{screen}')


def _open(device, frame, screen, record):
    while screen['state'] != 'ACCOUNTS':
        following = STATES[STATES.index(screen['state']) + 1:]
        device.tap(*screen['target'])
        frame, screen = _wait(device, following, record)
    return frame


def _close(device, record):
    _, screen = _wait(device, STATES, record)
    if screen['state'] == 'ACCOUNTS':
        device.tap(*screen['close'])
        _, screen = _wait(device, STATES[:-1], record)
    if screen['state'] != 'HOME':
        device.tap(*screen['close'])
        _wait(device, ('HOME',), record)


def _settled(device, previous):
    for _ in range(10):
        time.sleep(0.12)
        current, _ = _wait(device, ('ACCOUNTS',))
        before = previous[180::4, 1700:2520:4]
        after = current[180::4, 1700:2520:4]
        if cv2.absdiff(before, after).mean() < 0.5:
            return current
        previous = current
    raise ValueError('账号列表未停止滚动')


def _run(device, target=None, record=None):
    accounts = {}
    cache = {}
    selected = False
    incomplete = False
    frame, screen = _wait(device, STATES, record)
    try:
        frame = _open(device, frame, screen, record)
        for page in range(MAX_SWIPES + 1):
            for attempt in range(4):
                screen = account_list(frame, details=target is None, cache=cache)
                if record:
                    record(dict(state='ACCOUNTS', page=page + 1, requested=target, **screen), frame)
                if screen['accounts'] or screen['end']:
                    break
                if attempt == 3:
                    raise ValueError('账号列表未加载或无法识别')
                frame = _settled(device, frame)
            incomplete |= bool(screen['unreadable'])
            for card in screen['accounts']:
                point = card.pop('target')
                if card['name'] == target:
                    device.tap(*point)
                    selected = True
                    return {'state': 'SUBMITTED', 'name': target, 'target': point}
                accounts[card['name']] = card
            if screen['end'] or page == MAX_SWIPES:
                break
            device.swipe(2130, 1270, 2130, 825, 500)
            current = _settled(device, frame)
            if cv2.absdiff(frame[180:, 1700:], current[180:, 1700:]).mean() < 0.5:
                break
            frame = current
        if incomplete or not screen['end']:
            return {'state': 'PARTIAL', 'accounts': list(accounts.values())}
        if target is not None:
            return {'state': 'NOT_FOUND', 'name': target}
        return {'state': 'DONE', 'accounts': list(accounts.values())}
    finally:
        if not selected:
            _close(device, record)


def detect_accounts(device, record=None):
    return _run(device, record=record)


def switch_account(device, name, record=None):
    if not name.strip():
        raise ValueError('请指定 Supercell ID 名称')
    return _run(device, name.strip(), record)
