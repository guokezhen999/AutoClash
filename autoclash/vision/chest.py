"""Recognize the chest-opening sequence and reward screen on 1600×900 screenshots."""

from pathlib import Path

import cv2

from autoclash.vision.home import detect_home
from autoclash.vision.ocr import has_text
from autoclash.vision.rating import detect_rating_dialog
from autoclash.vision.template import load_template, match_score


CHEST_TEMPLATE_DIR = Path(__file__).resolve().parents[2] / 'res' / 'template' / 'chest'
TAP_POINT = (800, 450)
CONTINUE_BUTTON = (785, 771)
CLAIM_BUTTON = (800, 708)
SLOT_Y_RANGE = (720, 791)
SLOT_X_RANGES = ((656, 718), (725, 786), (798, 859), (867, 928))
MATCH_THRESHOLD = 0.72


def _coverage(crop, lower, upper):
    return cv2.countNonZero(cv2.inRange(crop, lower, upper)) / (crop.shape[0] * crop.shape[1])


def _is_reward_screen(frame):
    if detect_home(frame)[0] == 'HOME':
        return False
    green = (0, 155, 60), (130, 255, 230)
    if _coverage(frame[734:809, 663:906], *green) < 0.55:
        return False
    return has_text(frame[755:788, 753:816], '继续')


def _is_star_bonus_claim(frame):
    if detect_home(frame)[0] == 'HOME':
        return False
    hsv = cv2.cvtColor(frame[664:753, 678:922], cv2.COLOR_BGR2HSV)
    if _coverage(hsv, (35, 100, 110), (75, 255, 255)) < 0.55:
        return False
    if not has_text(frame[685:735, 760:890], '领取'):
        return False
    return has_text(frame[165:225, 590:1010], '胜利之星', exact=False)


def _detect_tap_slots(frame):
    try:
        tap_ready = load_template(CHEST_TEMPLATE_DIR / 'tap_ready.png')
        tap_used = load_template(CHEST_TEMPLATE_DIR / 'tap_used.png')
    except FileNotFoundError as error:
        raise ValueError(f'缺少宝箱模板：{error}') from error
    ready = used = 0
    y1, y2 = SLOT_Y_RANGE
    for x1, x2 in SLOT_X_RANGES:
        roi = (x1, y1, x2, y2)
        ready_score = match_score(frame, tap_ready, roi=roi, mode='color')
        used_score = match_score(frame, tap_used, roi=roi, mode='color')
        if ready_score >= MATCH_THRESHOLD and ready_score >= used_score:
            ready += 1
        elif used_score >= MATCH_THRESHOLD and used_score > ready_score:
            used += 1
    if ready + used >= 3:
        return ready, used
    return None


def detect_chest(frame):
    """Classify a frame into RATING_DIALOG, CHEST_CLAIM, CHEST_REWARD, CHEST_TAP, or UNKNOWN."""
    rating_target = detect_rating_dialog(frame)
    if rating_target is not None:
        return {'state': 'RATING_DIALOG', 'target': rating_target}
    if frame is None or frame.shape != (900, 1600, 3):
        return {'state': 'UNKNOWN'}
    if _is_star_bonus_claim(frame):
        return {'state': 'CHEST_CLAIM', 'target': CLAIM_BUTTON}
    if _is_reward_screen(frame):
        return {'state': 'CHEST_REWARD', 'target': CONTINUE_BUTTON}
    slots = _detect_tap_slots(frame)
    if slots is not None:
        ready, used = slots
        return {
            'state': 'CHEST_TAP',
            'remaining': ready,
            'used': used,
            'target': TAP_POINT,
        }
    return {'state': 'UNKNOWN'}
