"""Detect the Google Play rating prompt and locate its '不再提示' button."""

import numpy as np

from autoclash.vision.ocr import read_lines


DIALOG_REGION = (600, 540, 1960, 900)
DIALOG_INTERIOR = (625, 555, 1935, 885)


def _has_dark_dialog(frame, scale):
    left, top, right, bottom = (round(value * scale) for value in DIALOG_INTERIOR)
    interior = frame[top:bottom, left:right]
    if not interior.size:
        return False
    neutral = np.ptp(interior, axis=2) <= 12
    dark_bg = neutral & np.all((interior >= 15) & (interior <= 65), axis=2)
    if float(dark_bg.mean()) < 0.65:
        return False
    bright_text = np.all(interior >= 175, axis=2)
    return float(bright_text.mean()) >= 0.008


def _target_center(box, target):
    text = ''.join(box.text.split())
    if text == target:
        return box.center
    idx = text.find(target)
    if idx < 0:
        return None
    width = box.right - box.left
    start_ratio = idx / max(1, len(text))
    end_ratio = (idx + len(target)) / max(1, len(text))
    cx = box.left + round(width * (start_ratio + end_ratio) / 2)
    cy = (box.top + box.bottom) // 2
    return cx, cy


def detect_rating_dialog(frame):
    """Return the (x, y) center of '不再提示' when the rating prompt is visible."""
    if frame is None or frame.ndim != 3 or frame.shape[2] != 3 or not frame.size:
        return None
    height, width = frame.shape[:2]
    if width * 9 != height * 16 or width < 960:
        return None
    scale = width / 2560
    if not _has_dark_dialog(frame, scale):
        return None
    left, top, right, bottom = (round(value * scale) for value in DIALOG_REGION)
    region = frame[top:bottom, left:right]
    lines = read_lines(region, mode='inverted', lang='chi_sim+eng', min_height=None)
    if not lines:
        lines = read_lines(region, mode='raw', lang='chi_sim+eng', min_height=None)

    prompt_bottom = None
    for box in lines:
        line_text = ''.join(box.text.split())
        if '评分' in line_text and any(key in line_text for key in ('部落冲突', 'Google', 'Clans', '反馈意见')):
            prompt_bottom = box.bottom
            continue
        if prompt_bottom is None or box.top <= prompt_bottom:
            continue
        center = _target_center(box, '不再提示')
        if center is not None:
            return left + center[0], top + center[1]
    return None
