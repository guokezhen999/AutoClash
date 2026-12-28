"""Detect the raid weekend results popup and locate its top-right close button."""

import cv2
import numpy as np

from autoclash.vision._common import crop_scaled, frame_scale, has_hsv_close_button
from autoclash.vision.ocr import has_text


CLOSE_BUTTON_REGION = (1334, 23, 1396, 81)
CLOSE_BUTTON = (1365, 52)
TITLE_REGION = (620, 25, 980, 95)
ATTACK_REWARD_REGION = (460, 285, 630, 340)
RAIDS_LABEL_REGION = (800, 400, 1150, 455)
NEXT_BUTTON_REGION = (1120, 760, 1380, 855)
SPINNER_REGION = (740, 390, 860, 505)
LOADING_BODY_REGION = (250, 380, 1350, 720)


def is_raid_weekend_loading(frame):
    """Return True when the raid weekend results dialog body is still showing the loading spinner."""
    scale = frame_scale(frame)
    if scale is None:
        return False
    spinner = crop_scaled(frame, SPINNER_REGION, scale)
    body = crop_scaled(frame, LOADING_BODY_REGION, scale)
    if not spinner.size or not body.size:
        return False
    hsv = cv2.cvtColor(spinner, cv2.COLOR_BGR2HSV)
    orange = cv2.inRange(hsv, (5, 120, 150), (25, 255, 255))
    orange_ratio = cv2.countNonZero(orange) / (spinner.shape[0] * spinner.shape[1])
    if orange_ratio < 0.04:
        return False
    neutral = np.ptp(body, axis=2) <= 15
    light_gray = neutral & np.all((body >= 195) & (body <= 240), axis=2)
    return float(light_gray.mean()) >= 0.85


def detect_raid_weekend_dialog(frame):
    """Return the (x, y) center of the top-right 'X' button when the raid weekend results dialog is visible."""
    scale = frame_scale(frame)
    if scale is None or not has_hsv_close_button(frame, CLOSE_BUTTON_REGION, scale):
        return None
    if not has_text(crop_scaled(frame, TITLE_REGION, scale), '突袭周末', exact=False):
        return None
    if not (
        has_text(crop_scaled(frame, ATTACK_REWARD_REGION, scale), '进攻奖励', exact=False)
        or has_text(crop_scaled(frame, RAIDS_LABEL_REGION, scale), '已摧毁', exact=False)
        or has_text(crop_scaled(frame, NEXT_BUTTON_REGION, scale), '下一个', exact=False)
    ):
        return None
    return round(CLOSE_BUTTON[0] * scale), round(CLOSE_BUTTON[1] * scale)
