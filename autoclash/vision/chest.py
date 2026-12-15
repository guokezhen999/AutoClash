"""Recognize the chest-opening sequence and reward screen on 2560×1440 screenshots."""

from functools import lru_cache
from pathlib import Path

import cv2
import pytesseract

from autoclash.vision.home import detect_home
from autoclash.vision.rating import detect_rating_dialog


CHEST_TEMPLATE_DIR = Path(__file__).resolve().parents[2] / 'res' / 'template' / 'chest'
TAP_POINT = (1280, 720)
CONTINUE_BUTTON = (1256, 1233)
SLOT_Y_RANGE = (1152, 1266)
SLOT_X_RANGES = ((1050, 1148), (1160, 1258), (1276, 1374), (1387, 1485))
MATCH_THRESHOLD = 0.72


@lru_cache(maxsize=1)
def _load_templates():
    templates = {}
    for name in ('tap_ready', 'tap_used'):
        path = CHEST_TEMPLATE_DIR / f'{name}.png'
        image = cv2.imread(str(path))
        if image is None:
            raise ValueError(f'缺少宝箱模板：{path}')
        templates[name] = image
    return templates


def _coverage(crop, lower, upper):
    return cv2.countNonZero(cv2.inRange(crop, lower, upper)) / (crop.shape[0] * crop.shape[1])


def _read_button_label(crop):
    mask = cv2.inRange(crop, (180, 180, 180), (255, 255, 255))
    if cv2.countNonZero(mask) < 0.04 * mask.size:
        return ''
    padded = cv2.copyMakeBorder(255 - mask, 20, 20, 20, 20, cv2.BORDER_CONSTANT, value=255)
    result = pytesseract.image_to_string(padded, lang='chi_sim', config='--psm 8', timeout=3)
    return ''.join(ch for ch in result if '\u4e00' <= ch <= '\u9fff')


def _is_reward_screen(frame):
    if detect_home(frame)[0] == 'HOME':
        return False
    green = (0, 155, 60), (130, 255, 230)
    if _coverage(frame[1175:1295, 1060:1450], *green) < 0.55:
        return False
    return _read_button_label(frame[1208:1260, 1205:1305]) == '继续'


def _detect_tap_slots(frame):
    templates = _load_templates()
    ready = used = 0
    y1, y2 = SLOT_Y_RANGE
    for x1, x2 in SLOT_X_RANGES:
        roi = frame[y1:y2, x1:x2]
        ready_score = float(cv2.matchTemplate(roi, templates['tap_ready'], cv2.TM_CCOEFF_NORMED).max())
        used_score = float(cv2.matchTemplate(roi, templates['tap_used'], cv2.TM_CCOEFF_NORMED).max())
        if ready_score >= MATCH_THRESHOLD and ready_score >= used_score:
            ready += 1
        elif used_score >= MATCH_THRESHOLD and used_score > ready_score:
            used += 1
    if ready + used >= 3:
        return ready, used
    return None


def detect_chest(frame):
    """Classify a frame into RATING_DIALOG, CHEST_REWARD, CHEST_TAP, or UNKNOWN."""
    rating_target = detect_rating_dialog(frame)
    if rating_target is not None:
        return {'state': 'RATING_DIALOG', 'target': rating_target}
    if frame is None or frame.shape != (1440, 2560, 3):
        return {'state': 'UNKNOWN'}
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
