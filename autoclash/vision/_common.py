"""Shared low-level vision primitives for 16:9 framing, color masks, and popups."""

import cv2
import numpy as np

from autoclash.vision.ocr import read_lines


END_BATTLE_RED = ((0, 0, 175), (120, 120, 255))
DARK_DIALOG_INTERIOR = (625, 555, 1935, 885)


def frame_scale(frame, *, base_width=1600):
    """Return `width / base_width` for valid 16:9 BGR frames (width >= 960), else None."""
    if frame is None or frame.ndim != 3 or frame.shape[2] != 3 or not frame.size:
        return None
    height, width = frame.shape[:2]
    if width * 9 != height * 16 or width < 960:
        return None
    return width / base_width


def crop_scaled(frame, roi, scale):
    left, top, right, bottom = (round(value * scale) for value in roi)
    return frame[top:bottom, left:right]


def normalize_16_9_frame(frame):
    """Validate a 16:9 BGR frame and resize it to 1600×900 when needed."""
    scale = frame_scale(frame)
    if scale is None:
        return None
    height, width = frame.shape[:2]
    if (height, width) == (900, 1600):
        return frame
    interpolation = cv2.INTER_AREA if width >= 1600 else cv2.INTER_CUBIC
    return cv2.resize(frame, (1600, 900), interpolation=interpolation)


def color_coverage(region, lower, upper):
    if region is None or not region.size:
        return 0.0
    return cv2.countNonZero(cv2.inRange(region, lower, upper)) / (region.shape[0] * region.shape[1])


def hsv_red_mask(hsv, *, min_sat=120, min_val=110, low_h=10, high_h=170):
    """Build a uint8 (0/255) mask covering both red hue wraparound bands."""
    low = cv2.inRange(hsv, (0, min_sat, min_val), (low_h, 255, 255))
    high = cv2.inRange(hsv, (high_h, min_sat, min_val), (179, 255, 255))
    return cv2.bitwise_or(low, high)


def red_close_button(frame, col, row):
    """Check for a standard red-and-white 1600×900 close 'X' button centered at (col, row)."""
    close = frame[row - 21:row + 20, col - 21:col + 20]
    red = cv2.countNonZero(cv2.inRange(close, (0, 0, 185), (155, 155, 255)))
    white = cv2.countNonZero(cv2.inRange(close, (210,) * 3, (255,) * 3))
    return (col, row) if red > 330 and white > 115 else None


def has_hsv_close_button(frame, region, scale):
    """Check for a scaled red-and-white close button inside `region` (1600×900 base)."""
    button = crop_scaled(frame, region, scale)
    if not button.size:
        return False
    hsv = cv2.cvtColor(button, cv2.COLOR_BGR2HSV)
    red = hsv_red_mask(hsv, min_sat=120, min_val=110)
    white = cv2.inRange(hsv, (0, 0, 210), (179, 40, 255))
    area = button.shape[0] * button.shape[1]
    return (cv2.countNonZero(red) / area) >= 0.35 and (cv2.countNonZero(white) / area) >= 0.08


def has_dark_dialog(frame, scale, *, interior=DARK_DIALOG_INTERIOR):
    """Detect a neutral dark modal dialog with bright text (2560×1440 base)."""
    patch = crop_scaled(frame, interior, scale)
    if not patch.size:
        return False
    neutral = np.ptp(patch, axis=2) <= 12
    dark_bg = neutral & np.all((patch >= 15) & (patch <= 65), axis=2)
    if float(dark_bg.mean()) < 0.65:
        return False
    bright_text = np.all(patch >= 175, axis=2)
    return float(bright_text.mean()) >= 0.008


def read_dialog_lines(region, *, lang):
    lines = read_lines(region, mode='inverted', lang=lang, min_height=None)
    if not lines:
        lines = read_lines(region, mode='raw', lang=lang, min_height=None)
    return lines
