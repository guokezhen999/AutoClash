"""One verified retry or reload, followed by bounded, read-only checks."""

import logging
import time

from autoclash.device.jitter import sleep_jitter
from autoclash.vision.disconnect import detect_disconnect
from autoclash.vision.hud_ocr import is_home
from autoclash.workflows.interrupt import handle_interrupt


logger = logging.getLogger(__name__)
BUTTON_JITTER = (14, 6)


def reconnect(device, timeout=45, *, frame=None, record=None):
    current = device.screenshot() if frame is None else frame
    target = detect_disconnect(current)
    if target is None:
        return 'NO_DIALOG'
    confirmed = device.screenshot()
    if detect_disconnect(confirmed) != target:
        return 'SCREEN_CHANGED'
    logger.info('识别到掉线弹窗，点击重连：%s', target)
    if record:
        record({'state': 'DISCONNECT', 'target': target}, confirmed)
    device.tap(*target, jitter=BUTTON_JITTER)
    deadline = time.monotonic() + timeout
    consecutive_home = 0
    counters = {}
    while time.monotonic() < deadline:
        sleep_jitter(1.0, 0.2)
        frame = device.screenshot()
        if detect_disconnect(frame) is not None:
            consecutive_home = 0
            continue
        if handle_interrupt(device, frame, record=record, allow_reconnect=False, counters=counters) is not None:
            consecutive_home = 0
            deadline = time.monotonic() + timeout
            continue
        if is_home(frame):
            consecutive_home += 1
            if consecutive_home == 2:
                return 'HOME'
        else:
            consecutive_home = 0
    return 'TIMEOUT'
