"""One verified retry or reload, followed by bounded, read-only checks."""

import time

from autoclash.vision.disconnect import detect_disconnect
from autoclash.vision.hud_ocr import is_home
from autoclash.workflows.chest import dismiss_rating


def reconnect(device, timeout=45, *, frame=None):
    target = detect_disconnect(device.screenshot() if frame is None else frame)
    if target is None:
        return 'NO_DIALOG'
    if detect_disconnect(device.screenshot()) != target:
        return 'SCREEN_CHANGED'
    device.tap(*target)
    deadline = time.monotonic() + timeout
    consecutive_home = 0
    while time.monotonic() < deadline:
        time.sleep(1)
        frame = device.screenshot()
        if detect_disconnect(frame) is not None:
            consecutive_home = 0
            continue
        if dismiss_rating(device, frame=frame):
            consecutive_home = 0
            continue
        if is_home(frame):
            consecutive_home += 1
            if consecutive_home == 2:
                return 'HOME'
        else:
            consecutive_home = 0
    return 'TIMEOUT'
