"""Profile navigation and Supercell ID cards on 2560×1440 screenshots."""

import re
from functools import lru_cache
from pathlib import Path

import cv2
import numpy as np
import pytesseract

from autoclash.vision.hud_ocr import has_label, is_home


TEMPLATE_DIR = Path(__file__).resolve().parents[2] / 'res/template/account'
PANEL_SCALES = (1.0, 1.06, 0.94, 1.12, 0.88)


@lru_cache(maxsize=None)
def _template(name):
    path = TEMPLATE_DIR / f'{name}.png'
    image = cv2.imread(str(path))
    if image is None:
        raise FileNotFoundError(path)
    return image


def _icon(frame, name, left, top, right, bottom, *, scales=(1.0,), threshold=0.85, max_diff=25):
    base = _template(name)
    region = frame[top:bottom, left:right]
    best = None
    for scale in scales:
        template = base if scale == 1.0 else cv2.resize(base, None, fx=scale, fy=scale)
        height, width = template.shape[:2]
        if height > region.shape[0] or width > region.shape[1]:
            continue
        scores = cv2.matchTemplate(region, template, cv2.TM_CCOEFF_NORMED)
        _, score, _, (col, row) = cv2.minMaxLoc(scores)
        patch = region[row:row + height, col:col + width]
        if score >= threshold and cv2.absdiff(patch, template).mean() < max_diff:
            if best is None or score > best[0]:
                best = (score, left + col + width // 2, top + row + height // 2)
            if score >= 0.92:
                break
    return (best[1], best[2]) if best is not None else None


def _text(crop, language):
    return pytesseract.image_to_string(crop, lang=language, config='--psm 7', timeout=3).strip()


def account_list(frame, *, details=True, cache=None):
    base = _template('game')
    search_left, search_right = 1550, 2050
    region = frame[:, search_left:search_right]
    best_scale = 1.0
    best_scores = None
    best_peak = -1.0
    for scale in PANEL_SCALES:
        template = base if scale == 1.0 else cv2.resize(base, None, fx=scale, fy=scale)
        scores = cv2.matchTemplate(region, template, cv2.TM_CCOEFF_NORMED)
        peak = float(scores.max())
        if peak > best_peak:
            best_peak = peak
            best_scale = scale
            best_scores = scores
        if peak >= 0.96:
            break

    peaks = best_scores.max(axis=1)
    cards = []
    unreadable = 0
    window = max(41, round(41 * best_scale) | 1)
    maxima = cv2.dilate(peaks[:, None], np.ones((window, 1), np.uint8)).ravel()
    pad_top = round(37 * best_scale)
    pad_bot = round(82 * best_scale)
    block_height = pad_top + pad_bot
    strip = frame[450:800, 2540:2555].mean(axis=(1, 2))
    white_ys = np.flatnonzero(strip >= 252)
    min_name_top = (450 + int(white_ys[-1]) + round(10 * best_scale)) if len(white_ys) else 450
    for row in np.flatnonzero((peaks > 0.82) & (peaks == maxima)).tolist():
        if row - pad_top < min_name_top or row + pad_bot > len(frame):
            continue
        col = search_left + int(best_scores[row].argmax())
        x1 = max(0, col - round(6 * best_scale))
        x2 = min(frame.shape[1] - round(190 * best_scale), col + round(492 * best_scale))
        block = cv2.cvtColor(frame[row - pad_top:row + pad_bot, x1:x2], cv2.COLOR_BGR2GRAY)
        if block.shape[0] < block_height or block.shape[1] < round(120 * best_scale):
            continue
        name_end = round(36 * best_scale)
        village_top = round(43 * best_scale)
        village_bot = round(82 * best_scale)
        village_left = round(56 * best_scale)
        level_top = round(86 * best_scale)
        key = block[:name_end].tobytes()
        card = cache.get(key) if cache is not None else None
        if card is None:
            name = _text(block[:name_end], 'eng')
            if not name:
                unreadable += 1
                continue
            card = {'name': name}
            if details:
                card['village'] = _text(block[village_top:village_bot, village_left:], 'chi_sim+eng')
                level = re.match(r'\d+', _text(block[level_top:], 'chi_sim'))
                card['town_hall'] = int(level.group()) if level else None
            if cache is not None:
                cache[key] = card
        cards.append({**card, 'target': (col + round(232 * best_scale), row + round(18 * best_scale))})
    end = bool(_icon(frame, 'login', 1550, 160, 2000, 1440, scales=PANEL_SCALES, threshold=0.80, max_diff=30))
    return {'accounts': cards, 'unreadable': unreadable, 'end': end}


def detect_account_screen(frame, *, details=True, read_cards=True):
    if frame.shape[:2] != (1440, 2560):
        raise ValueError('账号流程需要 2560×1440 截图')
    close = _icon(frame, 'panel_close', 2400, 20, 2545, 150, scales=PANEL_SCALES)
    if close:
        screen = {'state': 'ACCOUNTS', 'close': close}
        if read_cards:
            screen.update(account_list(frame, details=details))
        return screen
    close = _icon(frame, 'close', 2160, 46, 2320, 182)
    if close:
        switch = _icon(frame, 'switch', 1600, 200, 1760, 340)
        if switch and has_label(frame[255:300, 1900:2000], '打开'):
            return {'state': 'SETTINGS', 'target': switch, 'close': close}
        if has_label(frame[102:145, 1980:2070], '设置'):
            return {'state': 'PROFILE', 'target': (2025, 124), 'close': close}
    if _icon(frame, 'level', 10, 80, 150, 160) and is_home(frame):
        return {'state': 'HOME', 'target': (135, 160)}
    return {'state': 'UNKNOWN'}
