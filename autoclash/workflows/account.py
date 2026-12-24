"""Scan saved accounts or select one by its displayed Supercell ID."""

import logging
import time

import cv2

from autoclash.device.jitter import sleep_jitter
from autoclash.vision.account import (
    account_list,
    current_banner_info,
    detect_account_screen,
    home_village,
    match_account_by_village,
)
from autoclash.workflows.interrupt import ReconnectedToHome, handle_interrupt
from autoclash.workflows.launcher import recover_home, wait_home


logger = logging.getLogger(__name__)
MAX_SWIPES = 24
MAX_OPEN_STEPS = 8
ACCOUNT_TIMEOUT = 20
SWITCH_HOME_TIMEOUT = 90
SWITCH_ATTEMPTS = 2
STATES = ('HOME', 'PROFILE', 'SETTINGS', 'ACCOUNTS')
NAV_JITTER = (12, 8)
CLOSE_JITTER = (8, 8)
CARD_JITTER = (30, 10)
SWIPE_JITTER = (24, 12)
SWIPE_DURATION_JITTER = 60


def _wait(device, states, record=None, *, recover_states=None, timeout=ACCOUNT_TIMEOUT):
    active_states = states
    previous = None
    counters = {}
    deadline = time.monotonic() + timeout
    while True:
        frame = device.screenshot()
        screen = detect_account_screen(frame, read_cards=False)
        if screen['state'] in active_states:
            if record and screen != previous:
                record(screen, frame)
            return frame, screen
        interrupted = handle_interrupt(
            device, frame, record=record, counters=counters,
            raise_on_reconnect='HOME' not in active_states,
        )
        if interrupted is not None:
            previous = None
            deadline = time.monotonic() + timeout
            if recover_states is not None:
                active_states = recover_states
            continue
        if record and screen != previous:
            record(screen, frame)
            previous = screen
        if time.monotonic() >= deadline:
            raise ValueError(f'等待 {active_states} 超时，最后识别结果：{screen}')
        sleep_jitter(0.1, 0.03)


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


def _read_page(device, frame, page, target, cache, record):
    """Loading animations and scrolling share one deadline per page."""
    deadline = time.monotonic() + ACCOUNT_TIMEOUT
    stable = page == 0
    recorded_empty = False
    while True:
        if stable:
            screen = account_list(frame, details=target is None, cache=cache)
            ready = bool(screen['accounts'] or screen['end'])
            if record and (ready or not recorded_empty):
                record(dict(state='ACCOUNTS', page=page + 1, requested=target, **screen), frame)
            if ready:
                return frame, screen
            recorded_empty = True
        sleep_jitter(0.12, 0.03)
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise ValueError('账号列表未加载或无法识别' if stable else '账号列表未停止滚动')
        before = frame[113::4, 1063:1575:4]
        frame, _ = _wait(device, ('ACCOUNTS',), timeout=remaining)
        after = frame[113::4, 1063:1575:4]
        stable = cv2.absdiff(before, after).mean() < 0.5


def _run(device, target=None, record=None, *, on_error=None):
    accounts = {}
    cache = {}
    selected = False
    incomplete = False
    reconnected = False
    frame, screen = _wait(device, STATES, record)
    failed = False
    try:
        frame = _open(device, frame, screen, record)
        for page in range(MAX_SWIPES + 1):
            previous = frame
            frame, screen = _read_page(device, frame, page, target, cache, record)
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
            if page and cv2.absdiff(previous[113:, 1063:], frame[113:, 1063:]).mean() < 0.5:
                break
            device.swipe(
                1331, 794, 1331, 516, 500,
                start_jitter=SWIPE_JITTER, end_jitter=SWIPE_JITTER,
                duration_jitter=SWIPE_DURATION_JITTER,
            )
        if incomplete or not screen['end']:
            if target is not None and on_error:
                on_error('切号未提交：PARTIAL', frame)
            return {'state': 'PARTIAL', 'accounts': list(accounts.values())}
        if target is not None:
            if on_error:
                on_error('切号未提交：NOT_FOUND', frame)
            return {'state': 'NOT_FOUND', 'name': target}
        return {'state': 'DONE', 'accounts': list(accounts.values())}
    except ReconnectedToHome:
        reconnected = True
        logger.info('账号列表操作中途掉线重连已回到家乡，跳过当前步骤')
        return {'state': 'RECONNECTED', 'accounts': list(accounts.values())}
    except Exception as error:
        failed = True
        if on_error:
            on_error(error)
        raise
    finally:
        if not selected and not reconnected:
            try:
                _close(device, record)
            except Exception:
                if not failed:
                    raise


def _open_settings(device, frame, screen, record):
    for _ in range(MAX_OPEN_STEPS):
        if screen['state'] in ('SETTINGS', 'ACCOUNTS'):
            return frame
        following = STATES[STATES.index(screen['state']) + 1:]
        device.tap(*screen['target'], jitter=NAV_JITTER)
        frame, screen = _wait(device, following, record, recover_states=STATES)
    raise ValueError(f'未能打开设置界面，最后识别结果：{screen}')


def detect_current_account(device, accounts, record=None, *, on_error=None):
    """Identify the currently logged-in account from HOME or SETTINGS without scrolling."""
    frame, screen = _wait(device, STATES, record)
    if screen['state'] == 'HOME':
        matched = match_account_by_village(accounts, home_village(frame))
        if matched is not None:
            return matched
    failed = False
    reconnected = False
    try:
        frame = _open_settings(device, frame, screen, record)
        _, banner_village = current_banner_info(frame)
        return match_account_by_village(accounts, banner_village)
    except ReconnectedToHome:
        reconnected = True
        logger.info('识别当前账号中途掉线重连已回到家乡，跳过当前步骤')
        return None
    except Exception as error:
        failed = True
        if on_error:
            on_error(error)
        raise
    finally:
        if not reconnected:
            try:
                _close(device, record)
            except Exception:
                if not failed:
                    raise


def detect_accounts(device, record=None, *, on_error=None):
    result = _run(device, record=record, on_error=on_error)
    if result['state'] == 'RECONNECTED':
        return {'state': 'PARTIAL', 'accounts': result.get('accounts', [])}
    return result


def switch_account(device, name, record=None, *, wait_for_home=False, on_error=None):
    name = name.strip()
    if not name:
        raise ValueError('请指定 Supercell ID 名称')
    for attempt in range(1, SWITCH_ATTEMPTS + 1):
        submitted = False
        try:
            result = _run(device, name, record, on_error=on_error if attempt == SWITCH_ATTEMPTS else None)
            if result['state'] == 'RECONNECTED':
                return result
            submitted = result['state'] == 'SUBMITTED'
            if submitted:
                if wait_for_home:
                    result['frame'] = wait_home(device, timeout=SWITCH_HOME_TIMEOUT, record=record)
                return result
            if attempt == SWITCH_ATTEMPTS:
                return result
            reason = result['state']
        except ValueError as error:
            if attempt == SWITCH_ATTEMPTS:
                raise
            # Before submission _run already closes the account panel on failure.
            if submitted and not recover_home(device, None, record=record):
                raise
            reason = str(error)
        logger.info('切号失败（%s），重新查找账号 %s（第 %d/%d 次）', reason, name, attempt + 1, SWITCH_ATTEMPTS)
