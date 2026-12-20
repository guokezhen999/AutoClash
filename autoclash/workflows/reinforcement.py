"""Request reinforcements once, then return to the village with chat closed."""

import logging

from autoclash.device.jitter import sleep_jitter
from autoclash.vision.reinforcement import detect_reinforcement


logger = logging.getLogger(__name__)
CHAT_STATES = ('CASTLE_READY', 'COOLDOWN', 'CHAT_UNAVAILABLE')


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
    return screen


def request_reinforcements(device, frame, *, record=None):
    screen = detect_reinforcement(frame)
    if record:
        record(screen, frame)
    if screen['state'] == 'HOME':
        if not screen['target']:
            logger.info('未找到部落聊天入口，跳过请求增援')
            return 'UNAVAILABLE'
        logger.info('打开部落聊天')
        screen = _tap_and_wait(device, screen['target'], CHAT_STATES, record)
        if screen['state'] == 'HOME':
            logger.info('部落聊天未打开，跳过请求增援')
            return 'UNAVAILABLE'

    result = 'UNAVAILABLE'
    if screen['state'] == 'CASTLE_READY':
        logger.info('点击城堡+')
        screen = _tap_and_wait(device, screen['target'], ('REQUEST_DIALOG', 'COOLDOWN'), record)
    if screen['state'] == 'COOLDOWN':
        logger.info('增援请求倒计时中，直接关闭部落聊天')
        result = 'COOLDOWN'
    elif screen['state'] == 'REQUEST_DIALOG' and screen.get('target'):
        logger.info('发送增援请求')
        screen = _tap_and_wait(device, screen['target'], CHAT_STATES + ('HOME',), record)
        if screen['state'] != 'REQUEST_DIALOG':
            result = 'SUBMITTED'

    # Never resubmit if the dialog stays open or the send button is disabled.
    if screen['state'] == 'REQUEST_DIALOG':
        logger.info('请求增援弹窗未关闭，取消并返回部落聊天')
        screen = _tap_and_wait(device, screen['close'], CHAT_STATES + ('HOME',), record)
    if result == 'UNAVAILABLE':
        logger.info('增援不可用，跳过请求')
    for _ in range(2):
        if screen['state'] not in CHAT_STATES:
            break
        screen = _tap_and_wait(device, screen['close'], ('HOME',), record)
    if screen['state'] != 'HOME':
        raise ValueError(f"请求增援后未能恢复家乡，当前界面：{screen['state']}")
    logger.info('部落聊天已关闭')
    return result
