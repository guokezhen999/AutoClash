"""Detect the raid weekend results popup and locate its top-right close button."""

import cv2

from autoclash.vision.ocr import has_text


CLOSE_BUTTON_REGION = (1334, 23, 1396, 81)
CLOSE_BUTTON = (1365, 52)
TITLE_REGION = (620, 25, 980, 95)
ATTACK_REWARD_REGION = (460, 285, 630, 340)
RAIDS_LABEL_REGION = (800, 400, 1150, 455)
NEXT_BUTTON_REGION = (1120, 760, 1380, 855)


def _has_close_button(frame, scale):
    left, top, right, bottom = (round(value * scale) for value in CLOSE_BUTTON_REGION)
    button = frame[top:bottom, left:right]
    if not button.size:
        return False
    hsv = cv2.cvtColor(button, cv2.COLOR_BGR2HSV)
    red = (
        ((hsv[:, :, 0] <= 10) | (hsv[:, :, 0] >= 170))
        & (hsv[:, :, 1] >= 120)
        & (hsv[:, :, 2] >= 110)
    )
    white = (hsv[:, :, 1] <= 40) & (hsv[:, :, 2] >= 210)
    return float(red.mean()) >= 0.35 and float(white.mean()) >= 0.08


def detect_raid_weekend_dialog(frame):
    """Return the (x, y) center of the top-right 'X' button when the raid weekend results dialog is visible."""
    if frame is None or frame.ndim != 3 or frame.shape[2] != 3 or not frame.size:
        return None
    height, width = frame.shape[:2]
    if width * 9 != height * 16 or width < 960:
        return None
    scale = width / 1600
    if not _has_close_button(frame, scale):
        return None
    tx1, ty1, tx2, ty2 = (round(value * scale) for value in TITLE_REGION)
    if not has_text(frame[ty1:ty2, tx1:tx2], '突袭周末战绩', '突袭周未战绩', exact=False):
        return None
    rx1, ry1, rx2, ry2 = (round(value * scale) for value in RAIDS_LABEL_REGION)
    ax1, ay1, ax2, ay2 = (round(value * scale) for value in ATTACK_REWARD_REGION)
    nx1, ny1, nx2, ny2 = (round(value * scale) for value in NEXT_BUTTON_REGION)
    if not (
        has_text(frame[ry1:ry2, rx1:rx2], '突袭次数', exact=False)
        or has_text(frame[ay1:ay2, ax1:ax2], '进攻奖励', exact=False)
        or has_text(frame[ny1:ny2, nx1:nx2], '下一页', exact=False)
    ):
        return None
    return round(CLOSE_BUTTON[0] * scale), round(CLOSE_BUTTON[1] * scale)
