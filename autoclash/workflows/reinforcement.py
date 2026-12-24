"""Donate before requesting reinforcements, then close clan chat."""

import logging
import time

import cv2
import numpy as np

from autoclash.device.jitter import sleep_jitter
from autoclash.vision.home import read_home_resources, resources_below_ratio
from autoclash.vision.reinforcement import detect_reinforcement, donation_buttons
from autoclash.workflows.interrupt import ReconnectedToHome, handle_interrupt


logger = logging.getLogger(__name__)
CHAT_STATES = ('CASTLE_READY', 'CASTLE_DISABLED', 'COOLDOWN', 'CHAT_UNAVAILABLE')
MAX_INTERRUPT_RETRIES = 3
MAX_DONATION_REQUESTS = 8
MAX_DONATION_ROUNDS = 12
UNFILLABLE_Y_TOLERANCE = 18


def _tap_and_wait(device, point, expected, record):
    device.tap(*point, jitter=(8, 8))
    for _ in range(5):
        sleep_jitter(0.23, 0.05)
        frame = device.screenshot()
        screen = detect_reinforcement(frame)
        if screen['state'] in expected:
            break
    if record:
        record(screen, frame)
    return screen, frame


def _poll_reinforcement(device, *, attempts=5):
    for index in range(attempts):
        if index > 0:
            sleep_jitter(0.25, 0.05)
        frame = device.screenshot()
        screen = detect_reinforcement(frame)
        if screen['state'] != 'UNKNOWN':
            return screen, frame
    return screen, frame


def _chat_list_signature(frame):
    crop = frame[80:790, 0:590]
    if not crop.size:
        return None
    gray = cv2.cvtColor(crop, cv2.COLOR_BGR2GRAY)
    return cv2.resize(gray, (96, 128), interpolation=cv2.INTER_AREA)


def _chat_list_changed(before, after):
    if before is None or after is None or before.shape != after.shape:
        return True
    return float(np.mean(cv2.absdiff(before, after))) >= 3.0


def close_clan_chat(device, frame=None, *, screen=None, record=None, interrupt_counters=None):
    """Close open donation/request dialogs and clan chat until HOME is visible."""
    if frame is None and screen is None:
        frame = device.screenshot()
    if screen is None:
        screen = detect_reinforcement(frame)
    counters = interrupt_counters if interrupt_counters is not None else {}
    for _ in range(4):
        if screen['state'] == 'HOME':
            return frame
        if screen['state'] in CHAT_STATES:
            screen, frame = _tap_and_wait(device, screen['close'], ('HOME',), record)
            continue
        if screen['state'] in ('DONATION_DIALOG', 'REQUEST_DIALOG'):
            screen, frame = _tap_and_wait(device, screen['close'], CHAT_STATES + ('HOME',), record)
            continue
        if handle_interrupt(device, frame, record=record, counters=counters) is not None:
            screen, frame = _poll_reinforcement(device)
            if record:
                record(screen, frame)
            continue
        break
    if screen['state'] != 'HOME':
        raise ValueError(f"关闭部落聊天后未能恢复家乡，当前界面：{screen['state']}")
    logger.info('部落聊天已关闭')
    return frame


def _donate(device, screen, frame, record, *, skip_ys=()):
    # A completed request disappears and the next one can take its place.
    # Skip past requests that remain open but have no more usable cards.
    above = frame.shape[0]
    total_taps = 0
    donated_requests = 0
    unfillable_ys = []
    for _ in range(MAX_DONATION_REQUESTS):
        if screen['state'] not in CHAT_STATES:
            break
        button = next(
            (
                point for point in donation_buttons(frame)
                if point[1] < above and all(abs(point[1] - y) > UNFILLABLE_Y_TOLERANCE for y in skip_ys)
            ),
            None,
        )
        if not button:
            break
        logger.info('点击部落成员的增援按钮 %s', button)
        screen, frame = _tap_and_wait(device, button, ('DONATION_DIALOG',), record)
        if screen['state'] != 'DONATION_DIALOG':
            above = button[1] - 20
            continue

        # Card positions stay fixed, but the number still needed is not shown
        # on the cards. Refresh after a pass, as fulfilled cards turn gray.
        request_taps = 0
        for _ in range(MAX_DONATION_ROUNDS):
            if screen['state'] != 'DONATION_DIALOG' or not screen['cards']:
                break
            cards = screen['cards']
            logger.info('捐献可用卡片 %s', cards)
            for index, point in enumerate(cards):
                if index:
                    sleep_jitter(0.08, 0.02)
                device.tap(*point, jitter=(7, 7))
            request_taps += len(cards)
            sleep_jitter(0.22, 0.04)
            screen, frame = _poll_reinforcement(device)
            if record:
                record(screen, frame)
        if request_taps > 0:
            total_taps += request_taps
            donated_requests += 1
        elif screen['state'] == 'DONATION_DIALOG':
            unfillable_ys.append(button[1])
        if screen['state'] == 'DONATION_DIALOG':
            above = button[1] - 20
            screen, frame = _tap_and_wait(device, screen['close'], CHAT_STATES + ('HOME',), record)
    return screen, frame, {'taps': total_taps, 'requests': donated_requests, 'unfillable_ys': unfillable_ys}


def handle_reinforcements(device, frame, *, donate=False, request=True, record=None):
    if not (donate or request):
        return 'SKIPPED'
    interrupt_counters = {}
    result = 'UNAVAILABLE'
    try:
        for attempt in range(MAX_INTERRUPT_RETRIES + 1):
            screen = detect_reinforcement(frame)
            if screen['state'] == 'UNKNOWN':
                if (
                    attempt < MAX_INTERRUPT_RETRIES
                    and handle_interrupt(
                        device, frame, record=record, counters=interrupt_counters,
                        raise_on_reconnect=True,
                    ) is not None
                ):
                    _, frame = _poll_reinforcement(device)
                    continue
                if record:
                    record(screen, frame)
                break
            if record:
                record(screen, frame)
            if screen['state'] == 'HOME':
                if not screen['target']:
                    logger.info('未找到部落聊天入口，跳过增援流程')
                    return 'UNAVAILABLE'
                logger.info('打开部落聊天')
                screen, frame = _tap_and_wait(device, screen['target'], CHAT_STATES, record)
                if screen['state'] == 'HOME':
                    logger.info('部落聊天未打开，跳过增援流程')
                    return 'UNAVAILABLE'
                if (
                    screen['state'] == 'UNKNOWN'
                    and attempt < MAX_INTERRUPT_RETRIES
                    and handle_interrupt(
                        device, frame, record=record, counters=interrupt_counters,
                        raise_on_reconnect=True,
                    ) is not None
                ):
                    _, frame = _poll_reinforcement(device)
                    continue

            if donate and screen['state'] in CHAT_STATES:
                screen, frame, _ = _donate(device, screen, frame, record)
                donate = False
                if (
                    screen['state'] == 'UNKNOWN'
                    and attempt < MAX_INTERRUPT_RETRIES
                    and handle_interrupt(
                        device, frame, record=record, counters=interrupt_counters,
                        raise_on_reconnect=True,
                    ) is not None
                ):
                    _, frame = _poll_reinforcement(device)
                    continue
            if not request:
                result = 'DONATION_CHECKED'
                break

            if screen['state'] == 'CASTLE_READY':
                logger.info('点击城堡+')
                screen, frame = _tap_and_wait(
                    device, screen['target'], ('REQUEST_DIALOG', 'COOLDOWN', 'CASTLE_DISABLED'), record,
                )
                if (
                    screen['state'] == 'UNKNOWN'
                    and attempt < MAX_INTERRUPT_RETRIES
                    and handle_interrupt(
                        device, frame, record=record, counters=interrupt_counters,
                        raise_on_reconnect=True,
                    ) is not None
                ):
                    _, frame = _poll_reinforcement(device)
                    continue

            if screen['state'] == 'CASTLE_DISABLED':
                logger.info('请求增援按钮为灰色，直接关闭部落聊天')
                result = 'DISABLED'
            elif screen['state'] == 'COOLDOWN':
                logger.info('增援请求倒计时中，直接关闭部落聊天')
                result = 'COOLDOWN'
            elif screen['state'] == 'REQUEST_DIALOG' and screen.get('target'):
                logger.info('发送增援请求')
                screen, frame = _tap_and_wait(device, screen['target'], CHAT_STATES + ('HOME',), record)
                if screen['state'] != 'REQUEST_DIALOG':
                    result = 'SUBMITTED'
            break

        # Never resubmit if the dialog stays open or the send button is disabled.
        if screen['state'] == 'REQUEST_DIALOG':
            logger.info('请求增援弹窗未关闭，取消并返回部落聊天')
            screen, frame = _tap_and_wait(device, screen['close'], CHAT_STATES + ('HOME',), record)
        if result == 'UNAVAILABLE':
            logger.info('增援不可用，跳过请求')
        close_clan_chat(device, frame, screen=screen, record=record, interrupt_counters=interrupt_counters)
        return result
    except ReconnectedToHome:
        logger.info('增援流程中途掉线重连已回到家乡，跳过当前步骤')
        return 'RECONNECTED'


def donate_loop(
    device,
    *,
    deadline,
    resource_threshold=None,
    on_resources=None,
    on_need_farm=None,
    on_donated=None,
    record=None,
    poll_interval=2.0,
    unfillable_cooldown=25.0,
    farm_cooldown=60.0,
):
    """Stay on clan chat, donate available requests, and farm when resources dip below threshold."""
    interrupt_counters = {}
    unknown_streak = 0
    open_chat_failures = 0
    unfillable_ys = []
    unfillable_sig = None
    unfillable_until = 0.0
    farm_cooldown_until = 0.0
    frame = device.screenshot()

    def _clear_unfillable():
        nonlocal unfillable_ys, unfillable_sig, unfillable_until
        unfillable_ys = []
        unfillable_sig = None
        unfillable_until = 0.0

    def _maybe_farm(res, *, chat_screen=None):
        nonlocal farm_cooldown_until
        if res is None:
            return False
        if on_resources:
            on_resources(res)
        if resource_threshold is None or not on_need_farm or time.monotonic() < farm_cooldown_until:
            return False
        low = resources_below_ratio(res, resource_threshold)
        if not low:
            return False
        if chat_screen is not None:
            close_clan_chat(device, frame, screen=chat_screen, record=record, interrupt_counters=interrupt_counters)
        outcome = on_need_farm(low, res)
        _clear_unfillable()
        interrupt_counters.clear()
        if outcome == 'limit':
            farm_cooldown_until = time.monotonic() + farm_cooldown
        return True

    while time.monotonic() < deadline:
        screen = detect_reinforcement(frame)
        if screen['state'] == 'UNKNOWN':
            if handle_interrupt(device, frame, record=record, counters=interrupt_counters) is not None:
                unknown_streak = 0
                _clear_unfillable()
                frame = device.screenshot()
                continue
            unknown_streak += 1
            if unknown_streak >= 5:
                raise ValueError('捐兵期间无法识别当前界面')
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                break
            wait = min(1.0, remaining)
            sleep_jitter(wait, min(0.15, wait * 0.2))
            frame = device.screenshot()
            continue

        unknown_streak = 0

        if screen['state'] in ('DONATION_DIALOG', 'REQUEST_DIALOG'):
            screen, frame = _tap_and_wait(device, screen['close'], CHAT_STATES + ('HOME',), record)
            continue

        if screen['state'] == 'HOME':
            res = read_home_resources(frame)
            if _maybe_farm(res):
                if time.monotonic() >= deadline:
                    break
                frame = device.screenshot()
                continue
            if not screen.get('target'):
                raise ValueError('未找到部落聊天入口')
            logger.info('打开部落聊天')
            screen, frame = _tap_and_wait(device, screen['target'], CHAT_STATES, record)
            if screen['state'] == 'HOME':
                open_chat_failures += 1
                if open_chat_failures >= 3:
                    raise ValueError('无法打开部落聊天页面')
            else:
                open_chat_failures = 0
            continue

        # Healthy chat state: reset interrupt counters so long sessions survive repeated disconnects.
        interrupt_counters.clear()
        open_chat_failures = 0

        res = read_home_resources(frame)
        if _maybe_farm(res, chat_screen=screen):
            if time.monotonic() >= deadline:
                break
            frame = device.screenshot()
            continue

        sig = _chat_list_signature(frame)
        if unfillable_ys and (time.monotonic() >= unfillable_until or _chat_list_changed(unfillable_sig, sig)):
            _clear_unfillable()

        buttons = donation_buttons(frame)
        actionable = [
            point for point in buttons
            if all(abs(point[1] - y) > UNFILLABLE_Y_TOLERANCE for y in unfillable_ys)
        ]
        if actionable:
            screen, frame, stats = _donate(device, screen, frame, record, skip_ys=unfillable_ys)
            if stats['unfillable_ys']:
                for y in stats['unfillable_ys']:
                    if all(abs(y - old) > UNFILLABLE_Y_TOLERANCE for old in unfillable_ys):
                        unfillable_ys.append(y)
                unfillable_sig = _chat_list_signature(frame)
                unfillable_until = time.monotonic() + unfillable_cooldown
            if stats['taps'] > 0:
                if on_donated:
                    on_donated(stats)
                continue

        remaining = deadline - time.monotonic()
        if remaining <= 0:
            break
        wait = min(poll_interval, remaining)
        sleep_jitter(wait, min(0.3, wait * 0.2))
        frame = device.screenshot()

    close_clan_chat(device, frame=None, record=record, interrupt_counters={})
