"""Donate before requesting reinforcements, then close clan chat."""

import logging

from autoclash.device.jitter import sleep_jitter
from autoclash.vision.reinforcement import detect_reinforcement, donation_buttons
from autoclash.workflows.interrupt import handle_interrupt


logger = logging.getLogger(__name__)
CHAT_STATES = ('CASTLE_READY', 'CASTLE_DISABLED', 'COOLDOWN', 'CHAT_UNAVAILABLE')
MAX_INTERRUPT_RETRIES = 3
MAX_DONATION_REQUESTS = 8
MAX_DONATION_ROUNDS = 12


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


def _donate(device, screen, frame, record):
    # A completed request disappears and the next one can take its place.
    # Skip past requests that remain open but have no more usable cards.
    above = frame.shape[0]
    for _ in range(MAX_DONATION_REQUESTS):
        if screen['state'] not in CHAT_STATES:
            break
        button = next((point for point in donation_buttons(frame) if point[1] < above), None)
        if not button:
            break
        logger.info('点击部落成员的增援按钮 %s', button)
        screen, frame = _tap_and_wait(device, button, ('DONATION_DIALOG',), record)
        if screen['state'] != 'DONATION_DIALOG':
            above = button[1] - 20
            continue

        # Card positions stay fixed, but the number still needed is not shown
        # on the cards. Refresh after a pass, as fulfilled cards turn gray.
        for _ in range(MAX_DONATION_ROUNDS):
            if screen['state'] != 'DONATION_DIALOG' or not screen['cards']:
                break
            logger.info('捐献可用卡片 %s', screen['cards'])
            for index, point in enumerate(screen['cards']):
                if index:
                    sleep_jitter(0.08, 0.02)
                device.tap(*point, jitter=(7, 7))
            sleep_jitter(0.22, 0.04)
            screen, frame = _poll_reinforcement(device)
            if record:
                record(screen, frame)
        if screen['state'] == 'DONATION_DIALOG':
            above = button[1] - 20
            screen, frame = _tap_and_wait(device, screen['close'], CHAT_STATES + ('HOME',), record)
    return screen, frame


def handle_reinforcements(device, frame, *, donate=False, request=True, record=None):
    if not (donate or request):
        return 'SKIPPED'
    interrupt_counters = {}
    result = 'UNAVAILABLE'
    for attempt in range(MAX_INTERRUPT_RETRIES + 1):
        screen = detect_reinforcement(frame)
        if screen['state'] == 'UNKNOWN':
            if (
                attempt < MAX_INTERRUPT_RETRIES
                and handle_interrupt(device, frame, record=record, counters=interrupt_counters) is not None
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
                and handle_interrupt(device, frame, record=record, counters=interrupt_counters) is not None
            ):
                _, frame = _poll_reinforcement(device)
                continue

        if donate and screen['state'] in CHAT_STATES:
            screen, frame = _donate(device, screen, frame, record)
            donate = False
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
                and handle_interrupt(device, frame, record=record, counters=interrupt_counters) is not None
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
    for _ in range(4):
        if screen['state'] == 'HOME':
            break
        if screen['state'] in CHAT_STATES:
            screen, frame = _tap_and_wait(device, screen['close'], ('HOME',), record)
            continue
        if screen['state'] in ('DONATION_DIALOG', 'REQUEST_DIALOG'):
            screen, frame = _tap_and_wait(device, screen['close'], CHAT_STATES + ('HOME',), record)
            continue
        if handle_interrupt(device, frame, record=record, counters=interrupt_counters) is not None:
            screen, frame = _poll_reinforcement(device)
            if record:
                record(screen, frame)
            continue
        break
    if screen['state'] != 'HOME':
        raise ValueError(f"增援流程后未能恢复家乡，当前界面：{screen['state']}")
    logger.info('部落聊天已关闭')
    return result
