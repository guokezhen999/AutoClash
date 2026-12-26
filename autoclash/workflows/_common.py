"""Shared polling loops, frame-motion checks, and UI constants for ADB workflows."""

import time

import cv2
import numpy as np

from autoclash.device.jitter import sleep_jitter
from autoclash.workflows.interrupt import CLOSE_JITTER, handle_interrupt


END_JITTER = (18, 10)
CONFIRM_JITTER = (22, 10)
RETURN_JITTER = (24, 12)

TOP_LEFT_SWIPES = (
    (531, 256, 1088, 644, 550),
    (531, 256, 1088, 644, 550),
)


def zoom_out_home(device):
    """Pinch once on a confirmed Home Village and let the camera settle."""
    device.zoom('out', center_jitter=(24, 18), radius_jitter=16, duration_jitter=50)
    sleep_jitter(0.8, 0.15)


def tap_with_delay(device, point, *, jitter, delay=0.2, delay_jitter=0.05, sleep_fn=sleep_jitter):
    device.tap(*point, jitter=jitter)
    sleep_fn(delay, delay_jitter)


def poll_state(
    device,
    states,
    detect,
    *,
    timeout=10.0,
    interval=(0.06, 0.02),
    record=None,
    record_non_match=False,
    dedup_record=False,
    recover_states=None,
    predicate=None,
    on_miss=None,
    sleep_first=False,
    interrupt_handler=handle_interrupt,
    sleep_fn=sleep_jitter,
):
    """Poll `detect(frame, active_states)` until a target state matches or timeout expires."""
    active_states = (states,) if isinstance(states, str) else states
    deadline = time.monotonic() + timeout
    previous = None
    counters = {}
    frame = None
    screen = {'state': 'UNKNOWN'}
    while True:
        if sleep_first:
            sleep_fn(*interval)
        frame = device.screenshot()
        screen = detect(frame, active_states)
        if screen['state'] in active_states:
            if record and (not dedup_record or screen != previous):
                record(screen, frame)
            if predicate is None or predicate(frame, screen):
                return True, frame, screen
            previous = screen
        else:
            if on_miss is not None:
                on_miss(active_states, screen)
            if interrupt_handler(
                device, frame, record=record, counters=counters,
                raise_on_reconnect='HOME' not in active_states,
            ) is not None:
                previous = None
                deadline = time.monotonic() + timeout
                if recover_states is not None:
                    active_states = recover_states
                continue
            if record and record_non_match and (not dedup_record or screen != previous):
                record(screen, frame)
            previous = screen
        if time.monotonic() >= deadline:
            return False, frame, screen
        if not sleep_first:
            sleep_fn(*interval)


def wait_state(
    device,
    states,
    detect,
    *,
    error_prefix='等待',
    **kwargs,
):
    matched, frame, screen = poll_state(device, states, detect, **kwargs)
    if matched:
        return frame, screen
    raise ValueError(f'{error_prefix} {states} 超时，最后识别结果：{screen}')


def region_moved(before, after, roi, *, step=6, channel=1, threshold=5.0, strict=False):
    """Compare a subsampled `(x1, y1, x2, y2)` region between two frames to detect movement."""
    x1, y1, x2, y2 = roi
    patch_before = before[y1:y2:step, x1:x2:step]
    patch_after = after[y1:y2:step, x1:x2:step]
    diff_img = cv2.absdiff(patch_before, patch_after)
    diff = float(cv2.mean(diff_img)[channel]) if channel is not None else float(diff_img.mean())
    return diff > threshold if strict else diff >= threshold


def grayscale_view(frame, roi, size):
    x1, y1, x2, y2 = roi
    gray = cv2.cvtColor(frame[y1:y2, x1:x2], cv2.COLOR_BGR2GRAY)
    return cv2.resize(gray, size, interpolation=cv2.INTER_AREA)


def views_stable(previous, current, *, pixel_diff=15, ratio=0.90):
    return float(np.mean(cv2.absdiff(previous, current) < pixel_diff)) >= ratio
