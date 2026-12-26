"""Recognize the chest-opening sequence and reward screen on 1600×900 screenshots."""

from pathlib import Path

import cv2

from autoclash.vision._common import color_coverage
from autoclash.vision.home import detect_home
from autoclash.vision.ocr import has_text
from autoclash.vision.rating import detect_rating_dialog
from autoclash.vision.template import load_template, match_score


CHEST_TEMPLATE_DIR = Path(__file__).resolve().parents[2] / 'res' / 'template' / 'chest'
TAP_POINT = (800, 450)
CONTINUE_BUTTONS = ((785, 771), (813, 791), (813, 801))
RAINBOW_LOCK_REGION = (708, 330, 932, 570)
CLAIM_BUTTON = (800, 708)
SLOT_Y_RANGE = (720, 791)
SLOT_X_RANGES = ((656, 718), (725, 786), (798, 859), (867, 928))
MATCH_THRESHOLD = 0.72


def _find_continue_button(frame):
    green = (0, 155, 60), (130, 255, 230)
    for x, y in CONTINUE_BUTTONS:
        if color_coverage(frame[y - 32:y + 33, x - 107:x + 107], *green) < 0.55:
            continue
        if has_text(frame[y - 16:y + 17, x - 32:x + 31], '继续'):
            return x, y
    return None


def _is_star_bonus_claim(frame):
    hsv = cv2.cvtColor(frame[664:753, 678:922], cv2.COLOR_BGR2HSV)
    if color_coverage(hsv, (35, 100, 110), (75, 255, 255)) < 0.55:
        return False
    if not has_text(frame[685:735, 760:890], '领取'):
        return False
    return has_text(frame[165:225, 590:1010], '胜利之星', exact=False)


def _chest_template(name):
    try:
        return load_template(CHEST_TEMPLATE_DIR / name)
    except FileNotFoundError as error:
        raise ValueError(f'缺少宝箱模板：{error}') from error


def _match_tap_slots(frame, prefix):
    tap_ready = _chest_template(f'{prefix}_ready.png')
    tap_used = _chest_template(f'{prefix}_used.png')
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
    """Identify a rating dialog, chest claim, reward, or tappable chest."""
    rating_target = detect_rating_dialog(frame)
    if rating_target is not None:
        return {'state': 'RATING_DIALOG', 'target': rating_target}
    if frame is None or frame.shape != (900, 1600, 3):
        return {'state': 'UNKNOWN'}
    if detect_home(frame)[0] == 'HOME':
        return {'state': 'UNKNOWN'}
    if _is_star_bonus_claim(frame):
        return {'state': 'CHEST_CLAIM', 'target': CLAIM_BUTTON}
    continue_target = _find_continue_button(frame)
    if continue_target is not None:
        return {'state': 'CHEST_REWARD', 'target': continue_target}
    # Require at least three matching slots of the same style.
    slots = _match_tap_slots(frame, 'tap') or _match_tap_slots(frame, 'hammer')
    if slots is not None:
        ready, used = slots
        return {
            'state': 'CHEST_TAP',
            'remaining': ready,
            'used': used,
            'target': TAP_POINT,
        }
    lock = _chest_template('rainbow_lock.png')
    if match_score(frame, lock, roi=RAINBOW_LOCK_REGION) >= 0.85:
        return {'state': 'CHEST_SINGLE_TAP', 'target': TAP_POINT}
    return {'state': 'UNKNOWN'}
