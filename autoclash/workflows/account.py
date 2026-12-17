"""Scan saved accounts or select one by its displayed Supercell ID."""

import time

import cv2

from autoclash.device.jitter import sleep_jitter
from autoclash.vision.account import (
    account_list,
    card_avatar_score,
    current_banner_info,
    detect_account_screen,
    pick_current_account,
)
from autoclash.workflows.interrupt import handle_interrupt


MAX_SWIPES = 24
MAX_OPEN_STEPS = 8
STATES = ('HOME', 'PROFILE', 'SETTINGS', 'ACCOUNTS')
NAV_JITTER = (12, 8)
CLOSE_JITTER = (8, 8)
CARD_JITTER = (30, 10)
SWIPE_JITTER = (24, 12)
SWIPE_DURATION_JITTER = 60


def _wait(device, states, record=None, *, recover_states=None, timeout=10):
    active_states = states
    previous = None
    counters = {}
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        frame = device.screenshot()
        screen = detect_account_screen(frame, read_cards=False)
        if screen['state'] in active_states:
            if record and screen != previous:
                record(screen, frame)
            return frame, screen
        interrupted = handle_interrupt(device, frame, record=record, counters=counters)
        if interrupted is not None:
            previous = None
            deadline = time.monotonic() + timeout
            if recover_states is not None:
                active_states = recover_states
            continue
        if record and screen != previous:
            record(screen, frame)
            previous = screen
        sleep_jitter(0.1, 0.03)
    raise ValueError(f'等待 {active_states} 超时，最后识别结果：{screen}')


def _open(device, frame, screen, record):
    for _ in range(MAX_OPEN_STEPS):
        if screen['state'] == 'ACCOUNTS':
            return frame
        following = STATES[STATES.index(screen['state']) + 1:]
        device.tap(*screen['target'], jitter=NAV_JITTER)
        frame, screen = _wait(device, following, record, recover_states=STATES)
    raise ValueError(f'未能打开账号列表，最后识别结果：{screen}')


def _close(device, record):
    for _ in range(4):
        _, screen = _wait(device, STATES, record)
        if screen['state'] == 'HOME':
            return
        device.tap(*screen['close'], jitter=CLOSE_JITTER)
    _wait(device, ('HOME',), record)


def _settled(device, previous):
    for _ in range(10):
        sleep_jitter(0.12, 0.03)
        current, _ = _wait(device, ('ACCOUNTS',))
        before = previous[113::4, 1063:1575:4]
        after = current[113::4, 1063:1575:4]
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
    failed = False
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
                    device.tap(*point, jitter=CARD_JITTER)
                    selected = True
                    return {'state': 'SUBMITTED', 'name': target, 'target': point}
                accounts[card['name']] = card
            if screen['end'] or page == MAX_SWIPES:
                break
            device.swipe(
                1331, 794, 1331, 516, 500,
                start_jitter=SWIPE_JITTER, end_jitter=SWIPE_JITTER,
                duration_jitter=SWIPE_DURATION_JITTER,
            )
            current = _settled(device, frame)
            if cv2.absdiff(frame[113:, 1063:], current[113:, 1063:]).mean() < 0.5:
                break
            frame = current
        if incomplete or not screen['end']:
            return {'state': 'PARTIAL', 'accounts': list(accounts.values())}
        if target is not None:
            return {'state': 'NOT_FOUND', 'name': target}
        return {'state': 'DONE', 'accounts': list(accounts.values())}
    except Exception:
        failed = True
        raise
    finally:
        if not selected:
            try:
                _close(device, record)
            except Exception:
                if not failed:
                    raise


def detect_current_account(device, record=None):
    """Identify the currently logged-in Supercell ID display name and return to HOME."""
    candidates = {}
    cache = {}
    frame, screen = _wait(device, STATES, record)
    failed = False
    try:
        frame = _open(device, frame, screen, record)
        banner_avatar, banner_village = current_banner_info(frame)
        for page in range(MAX_SWIPES + 1):
            for attempt in range(4):
                screen = account_list(frame, details=True, cache=cache)
                if screen['accounts'] or screen['end']:
                    break
                if attempt == 3:
                    raise ValueError('账号列表未加载或无法识别')
                frame = _settled(device, frame)
            for card in screen['accounts']:
                score = card_avatar_score(frame, card['target'], banner_avatar)
                previous = candidates.get(card['name'])
                if previous is None or score > previous['avatar_score']:
                    candidates[card['name']] = {
                        'village': card.get('village'),
                        'avatar_score': score,
                    }
            if screen['end'] or page == MAX_SWIPES:
                break
            device.swipe(
                1331, 794, 1331, 516, 500,
                start_jitter=SWIPE_JITTER, end_jitter=SWIPE_JITTER,
                duration_jitter=SWIPE_DURATION_JITTER,
            )
            current = _settled(device, frame)
            if cv2.absdiff(frame[113:, 1063:], current[113:, 1063:]).mean() < 0.5:
                break
            frame = current
        return pick_current_account(candidates, banner_village)
    except Exception:
        failed = True
        raise
    finally:
        try:
            _close(device, record)
        except Exception:
            if not failed:
                raise


def detect_accounts(device, record=None):
    return _run(device, record=record)


def switch_account(device, name, record=None):
    if not name.strip():
        raise ValueError('请指定 Supercell ID 名称')
    return _run(device, name.strip(), record)
