"""Request reinforcements once, then return to the village with chat closed."""

import logging

from autoclash.device.jitter import sleep_jitter
from autoclash.vision.reinforcement import detect_reinforcement
from autoclash.workflows.interrupt import handle_interrupt


logger = logging.getLogger(__name__)
CHAT_STATES = ('CASTLE_READY', 'CASTLE_DISABLED', 'COOLDOWN', 'CHAT_UNAVAILABLE')
MAX_INTERRUPT_RETRIES = 3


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


def request_reinforcements(device, frame, *, record=None):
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
                logger.info('未找到部落聊天入口，跳过请求增援')
                return 'UNAVAILABLE'
            logger.info('打开部落聊天')
            screen, frame = _tap_and_wait(device, screen['target'], CHAT_STATES, record)
            if screen['state'] == 'HOME':
                logger.info('部落聊天未打开，跳过请求增援')
                return 'UNAVAILABLE'
            if (
                screen['state'] == 'UNKNOWN'
                and attempt < MAX_INTERRUPT_RETRIES
                and handle_interrupt(device, frame, record=record, counters=interrupt_counters) is not None
            ):
                _, frame = _poll_reinforcement(device)
                continue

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
        if screen['state'] == 'REQUEST_DIALOG':
            screen, frame = _tap_and_wait(device, screen['close'], CHAT_STATES + ('HOME',), record)
            continue
        if handle_interrupt(device, frame, record=record, counters=interrupt_counters) is not None:
            screen, frame = _poll_reinforcement(device)
            if record:
                record(screen, frame)
            continue
        break
    if screen['state'] != 'HOME':
        raise ValueError(f"请求增援后未能恢复家乡，当前界面：{screen['state']}")
    logger.info('部落聊天已关闭')
    return result
