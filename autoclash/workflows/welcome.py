"""Dismiss the '首领，欢迎回来！' village summary dialog."""

import logging

from autoclash.device.jitter import sleep_jitter
from autoclash.vision.welcome import detect_welcome_back


logger = logging.getLogger(__name__)
MAX_WELCOME_TAPS = 3
BUTTON_JITTER = (20, 10)


def dismiss_welcome_back(device, *, frame=None, record=None):
    """Tap '确定' once if the welcome-back dialog is visible."""
    current = device.screenshot() if frame is None else frame
    target = detect_welcome_back(current)
    if target is None:
        return False
    logger.info('识别到欢迎回来弹窗，点击确定：%s', target)
    device.tap(*target, jitter=BUTTON_JITTER)
    if record:
        record({'state': 'WELCOME', 'target': target}, current)
    sleep_jitter(0.45, 0.12)
    return True
