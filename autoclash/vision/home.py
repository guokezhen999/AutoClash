"""Read-only home HUD detection on 16:9 Android screenshots (1600×900 base)."""

import cv2
import numpy as np


ICON_STRIP = (1431, 638, 1562, 681)


def _coverage(region, lower, upper):
    return cv2.countNonZero(cv2.inRange(region, lower, upper)) / (region.shape[0] * region.shape[1])


def _icon_scores(strip):
    hsv = cv2.cvtColor(strip, cv2.COLOR_BGR2HSV)
    cap = _coverage(hsv[11:17, 22:55], (8, 125, 155), (22, 215, 255))
    face = _coverage(hsv[22:39, 34:44], (2, 55, 180), (21, 150, 255))
    smile = _coverage(hsv[52:60, 25:53], (0, 0, 160), (179, 60, 255))
    hair = _coverage(hsv[21:32, 136:169], (18, 105, 205), (36, 235, 255))
    cork = _coverage(hsv[7:12, 175:186], (0, 65, 175), (21, 180, 255))
    potion = _coverage(hsv[37:56, 181:197], (80, 115, 175), (104, 255, 255))
    return {'builder': min(cap, face, smile), 'barbarian_potion': min(hair, cork, potion)}


def detect_home(frame):
    """Return a state and diagnostic scores; only HOME permits home actions."""
    if frame is None or frame.ndim != 3 or frame.shape[2] != 3 or not frame.size:
        return 'UNKNOWN', {}
    height, width = frame.shape[:2]
    if width * 9 != height * 16 or width < 960:
        return 'UNKNOWN', {}
    scale = width / 1600
    left, top, right, bottom = (round(value * scale) for value in ICON_STRIP)
    strip = cv2.resize(frame[top:bottom, left:right], (210, 70))
    scores = _icon_scores(strip)
    if min(scores.values()) >= 0.65:
        return 'HOME', scores
    if max(scores.values()) < 0.20 and np.max(strip) >= 160:
        return 'NOT_HOME', scores
    return 'UNKNOWN', scores
