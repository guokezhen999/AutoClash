"""Retry disconnect dialogs up to a small cap, then restart the game if still stuck."""

import logging
import time

from autoclash.device.jitter import sleep_jitter
from autoclash.vision.disconnect import detect_disconnect
from autoclash.vision.hud_ocr import is_home
from autoclash.workflows.interrupt import handle_interrupt


logger = logging.getLogger(__name__)
BUTTON_JITTER = (14, 6)
MAX_RECONNECT_TAPS = 3
RETRY_INTERVAL = 3.0


def _tap_reconnect(device, target, frame, *, attempt, max_taps, record=None, retry=False):
    if retry:
        logger.info('重连后仍掉线，再次点击重连（%d/%d）：%s', attempt, max_taps, target)
    else:
        logger.info('识别到掉线弹窗，点击重连（%d/%d）：%s', attempt, max_taps, target)
    if record:
        record({'state': 'DISCONNECT', 'target': target, 'attempt': attempt}, frame)
    device.tap(*target, jitter=BUTTON_JITTER)
    return time.monotonic()


def _wait_home(device, timeout, *, max_taps, retry_interval, record=None,
               initial_taps=0, last_tap_at=None, last_frame=None):
    taps = initial_taps
    deadline = (last_tap_at if last_tap_at is not None else time.monotonic()) + timeout
    consecutive_home = 0
    counters = {}
    frame = last_frame
    while time.monotonic() < deadline:
        sleep_jitter(1.0, 0.2)
        frame = device.screenshot()
        retry_target = detect_disconnect(frame)
        if retry_target is not None:
            consecutive_home = 0
            now = time.monotonic()
            if last_tap_at is not None and now - last_tap_at < retry_interval:
                continue
            if taps < max_taps:
                taps += 1
                last_tap_at = _tap_reconnect(
                    device, retry_target, frame,
                    attempt=taps, max_taps=max_taps, record=record, retry=taps > 1,
                )
                deadline = last_tap_at + timeout
                continue
            return False, frame
        if handle_interrupt(device, frame, record=record, allow_reconnect=False, counters=counters) is not None:
            consecutive_home = 0
            deadline = time.monotonic() + timeout
            continue
        if is_home(frame):
            consecutive_home += 1
            if consecutive_home == 2:
                return True, frame
        else:
            consecutive_home = 0
    return False, frame


def reconnect(device, timeout=45, *, frame=None, record=None,
              max_taps=MAX_RECONNECT_TAPS, retry_interval=RETRY_INTERVAL):
    current = device.screenshot() if frame is None else frame
    target = detect_disconnect(current)
    if target is None:
        return 'NO_DIALOG'
    last_tap_at = _tap_reconnect(
        device, target, current, attempt=1, max_taps=max_taps, record=record,
    )
    ok, last_frame = _wait_home(
        device, timeout, max_taps=max_taps, retry_interval=retry_interval,
        record=record, initial_taps=1, last_tap_at=last_tap_at, last_frame=current,
    )
    if ok:
        return 'HOME'

    logger.warning('连续重连无效，结束游戏进程重新进入')
    if record and last_frame is not None:
        record({'state': 'RESTART_GAME'}, last_frame)
    try:
        device.restart_game()
    except Exception as error:
        logger.warning('重启游戏失败：%s', error)
        return 'TIMEOUT'

    ok, _ = _wait_home(
        device, timeout, max_taps=max_taps, retry_interval=retry_interval,
        record=record, initial_taps=0, last_tap_at=None, last_frame=last_frame,
    )
    return 'HOME' if ok else 'TIMEOUT'
