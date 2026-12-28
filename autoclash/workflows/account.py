"""Scan saved accounts or select one by its displayed Supercell ID."""

import logging
import subprocess
import time

from autoclash.device.jitter import sleep_jitter
from autoclash.vision.account import (
    account_list,
    current_banner_info,
    detect_account_screen,
    detect_tag_screen,
    home_village,
    match_account_by_village,
)
from autoclash.workflows._common import CLOSE_JITTER, poll_state, region_moved, wait_state
from autoclash.workflows.interrupt import MAX_RECONNECTS, ReconnectedToHome, handle_interrupt
from autoclash.workflows.launcher import recover_home, wait_home


logger = logging.getLogger(__name__)
MAX_SWIPES = 24
MAX_OPEN_STEPS = 8
ACCOUNT_TIMEOUT = 20
SWITCH_HOME_TIMEOUT = 90
SWITCH_ATTEMPTS = 2
STATES = ('HOME', 'PROFILE', 'SETTINGS', 'ACCOUNTS')
NAV_JITTER = (12, 8)
CARD_JITTER = (30, 10)
SWIPE_JITTER = (24, 12)
SWIPE_DURATION_JITTER = 60


def _wait(device, states, record=None, *, recover_states=None, timeout=ACCOUNT_TIMEOUT):
    return wait_state(
        device,
        states,
        lambda frame, _active: detect_account_screen(frame, read_cards=False),
        timeout=timeout,
        interval=(0.1, 0.03),
        record=record,
        record_non_match=True,
        dedup_record=True,
        recover_states=recover_states,
        interrupt_handler=handle_interrupt,
        sleep_fn=sleep_jitter,
    )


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
        before_frame = frame
        frame, _ = _wait(device, ('ACCOUNTS',), timeout=remaining)
        stable = not region_moved(before_frame, frame, (1063, 113, 1575, 900), step=4, channel=None, threshold=0.5)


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
            if page and not region_moved(previous, frame, (1063, 113, 1600, 900), step=1, channel=None, threshold=0.5):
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
        if target is None:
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
            return frame, screen
        following = STATES[STATES.index(screen['state']) + 1:]
        device.tap(*screen['target'], jitter=NAV_JITTER)
        frame, screen = _wait(device, following, record, recover_states=STATES)
    raise ValueError(f'未能打开设置界面，最后识别结果：{screen}')


def detect_current_account(device, accounts, record=None, *, on_error=None):
    """Identify the currently logged-in account from HOME or SETTINGS without scrolling."""
    frame, screen = _wait(device, STATES, record)
    missing = {a['name'] for a in accounts if not a.get('village')}
    village = None
    if screen['state'] == 'HOME':
        village = home_village(frame)
        matched = match_account_by_village(accounts, village, exact_only=bool(missing))
        if matched is not None:
            return matched
    failed = False
    reconnected = False
    try:
        frame, screen = _open_settings(device, frame, screen, record)
        _, banner_village = current_banner_info(frame)
        village = banner_village or village
        matched = match_account_by_village(accounts, village, exact_only=bool(missing))
        if matched or not missing or not village:
            return matched
        # Older scans could lose the entire village name next to emoji.
        # Verify a visible card by ID and text without selecting it or editing the scan.
        frame = _open(device, frame, screen, record)
        _, page = _read_page(device, frame, 0, None, {}, record)
        visible = match_account_by_village(page['accounts'], village, exact_only=True)
        if visible in missing:
            return visible
        return None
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


def read_player_tag(device, record=None):
    """Copy the current player's tag from My Profile and return to HOME."""
    _, home = _wait(device, ('HOME',), record)
    device.tap(*home['target'], jitter=NAV_JITTER)
    _wait(device, ('PROFILE', 'SETTINGS'), record)
    # After switching accounts the panel usually reopens on Settings.
    device.tap(269, 78, jitter=NAV_JITTER)
    found, frame, share = poll_state(device, 'TAG_SHARE', detect_tag_screen, timeout=2, record=record)
    if not found:
        # The game can reopen My Profile scrolled down to achievements.
        if detect_account_screen(frame, read_cards=False)['state'] == 'PROFILE':
            device.swipe(790, 290, 790, 815, 220)
        _, share = wait_state(device, 'TAG_SHARE', detect_tag_screen, timeout=6, record=record)
    device.tap(*share['target'], jitter=(5, 5))
    _, copy = wait_state(device, 'TAG_COPY', detect_tag_screen, timeout=5, record=record)
    before, _ = device.clipboard_tag()
    device.tap(*copy['target'], jitter=NAV_JITTER)
    for _ in range(12):
        sleep_jitter(0.15, 0.03)
        timestamp, tag = device.clipboard_tag()
        if timestamp > before and tag:
            _close(device, record)
            return tag
    raise ValueError('复制后未读到新的玩家标签')


def _scan_tags(device, accounts, record, on_error):
    # Visit the original village last without changing the saved list order.
    original = match_account_by_village(accounts, home_village(device.screenshot()))
    ordered = sorted(accounts, key=lambda card: card['name'] == original)
    seen = set()
    for index, card in enumerate(ordered, 1):
        name = card['name']
        logger.info('获取玩家标签（%d/%d）：%s', index, len(accounts), name)
        try:
            if len(accounts) > 1 or original != name:
                result = switch_account(device, name, record, wait_for_home=True, zoom_out=False)
                if result['state'] != 'SUBMITTED':
                    raise ValueError(f"切号未提交：{result['state']}")
                actual = match_account_by_village(accounts, home_village(result['frame']), exact_only=True)
                if actual and actual != name:
                    raise ValueError('当前村庄与目标账号不符')
            tag = read_player_tag(device, record)
            if tag in seen:
                raise ValueError('标签与其他账号重复')
            seen.add(tag)
            card['tag'] = tag
            logger.info('%s 已读取玩家标签 %s', name, tag)
        except (ValueError, RuntimeError, OSError, subprocess.SubprocessError, ReconnectedToHome) as error:
            logger.warning('%s 未获取玩家标签：%s', name, error)
            if on_error:
                on_error(error)
            if not recover_home(device, None, record=record):
                logger.warning('未能回到家乡，停止获取剩余标签')
                return False
    return True


def detect_accounts(device, record=None, *, on_error=None):
    result = _run(device, record=record, on_error=on_error)
    if result['state'] == 'RECONNECTED':
        return {'state': 'PARTIAL', 'accounts': result.get('accounts', []), 'list_incomplete': True}
    if result['state'] == 'PARTIAL':
        result['list_incomplete'] = True
    if result['accounts'] and not _scan_tags(device, result['accounts'], record, on_error):
        result['home_recovered'] = False
    if any(not card.get('tag') for card in result['accounts']):
        result['state'] = 'PARTIAL'
    return result


def switch_account(device, name, record=None, *, wait_for_home=False, zoom_out=True, on_error=None):
    name = name.strip()
    if not name:
        raise ValueError('请指定 Supercell ID 名称')
    attempt = 1
    reconnects = 0
    while attempt <= SWITCH_ATTEMPTS:
        submitted = False
        try:
            result = _run(device, name, record, on_error=on_error if attempt == SWITCH_ATTEMPTS else None)
            if result['state'] != 'RECONNECTED':
                submitted = result['state'] == 'SUBMITTED'
                if submitted:
                    if wait_for_home:
                        result['frame'] = wait_home(device, timeout=SWITCH_HOME_TIMEOUT, record=record, zoom_out=zoom_out)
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
        else:
            if result['state'] == 'RECONNECTED':
                reconnects += 1
                if reconnects > MAX_RECONNECTS:
                    raise ValueError('切号连续触发掉线重连次数已达上限')
                logger.info('切号中途掉线重连已回到家乡，重新执行切号 %s（第 %d/%d 次重连）',
                            name, reconnects, MAX_RECONNECTS)
                continue
        attempt += 1
        logger.info('切号失败（%s），重新查找账号 %s（第 %d/%d 次）', reason, name, attempt, SWITCH_ATTEMPTS)
