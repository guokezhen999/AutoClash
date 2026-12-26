"""Profile navigation and Supercell ID cards on 1600×900 screenshots."""

from difflib import SequenceMatcher
from pathlib import Path
import re

import cv2
import numpy as np

from autoclash.vision.hud_ocr import is_home
from autoclash.vision.ocr import has_text, read_text
from autoclash.vision.template import load_template, match_all, match_score, match_template
from autoclash.vision.welcome import detect_welcome_back


TEMPLATE_DIR = Path(__file__).resolve().parents[2] / 'res/template/account'
PANEL_SCALES = (1.0, 1.06, 0.94, 1.12, 0.88)
AVATAR_SCALES = (0.85, 0.95, 1.0, 1.05, 1.15, 1.25)


def _template(name):
    extension = 'jpg' if name in ('share', 'copy') else 'png'
    return load_template(TEMPLATE_DIR / f'{name}.{extension}', color=True)


def _icon(frame, name, left, top, right, bottom, *, scales=(1.0,), threshold=0.85, max_diff=25):
    hit = match_template(
        frame, _template(name), roi=(left, top, right, bottom),
        threshold=threshold, scales=scales, mode='color',
        max_diff=max_diff, early_stop=0.92,
    )
    return hit.center if hit is not None else None


def _clean_text(text):
    return ''.join(ch.lower() for ch in (text or '') if ch.isalnum() or '\u4e00' <= ch <= '\u9fff')


def _white_village(crop):
    """Locate white lettering without turning colored decorations into letters."""
    # Opening the account panel dims the settings banner behind it.
    brightness = crop.min(axis=2)
    white = brightness >= max(128, round(int(brightness.max()) * 0.92))
    columns = np.flatnonzero(np.count_nonzero(white, axis=0) >= 3)
    # Plain names start near the left edge. Keep the original antialiased
    # strokes and outlines, especially for thin Chinese characters.
    if columns.size and columns[0] >= 24:
        text = read_text(crop[:, columns[0] - 4:columns[-1] + 5], mode='raw', clean=False)
        if _clean_text(text):
            return text
    return read_text(crop, mode='raw', clean=False)


def _card_village(crop):
    # The card has neutral gray text on white. Remove color before grayscale
    # conversion so an emoji cannot obscure the remaining text during OCR.
    gray = cv2.cvtColor(crop, cv2.COLOR_BGR2GRAY)
    gray[np.ptp(crop, axis=2) > 12] = 255
    return read_text(gray, mode='raw', clean=False)


def home_village(frame):
    """Read the currently logged-in village name at the top-left of HOME."""
    if frame is None or frame.shape[:2] != (900, 1600):
        raise ValueError('账号流程需要 1600×900 截图')
    return _white_village(frame[70:104, 150:480])


def match_account_by_village(accounts, village, *, exact_only=False):
    """Match a displayed village name to an account in the run queue."""
    target = _clean_text(village)
    if not target:
        return None
    exact = [account['name'] for account in accounts if _clean_text(account.get('village')) == target]
    if len(exact) == 1:
        return exact[0]
    if exact_only or exact:
        return None
    scored = []
    for account in accounts:
        candidate = _clean_text(account.get('village'))
        if not candidate:
            continue
        ratio = SequenceMatcher(None, target, candidate).ratio()
        if ratio >= 0.75:
            scored.append((ratio, account['name']))
    if not scored:
        return None
    scored.sort(reverse=True)
    if len(scored) > 1 and scored[0][0] - scored[1][0] < 0.05:
        return None
    return scored[0][1]


def current_banner_info(frame):
    """Extract the currently logged-in account's avatar patch and village name from SETTINGS/ACCOUNTS."""
    if frame is None or frame.shape[:2] != (900, 1600):
        raise ValueError('账号流程需要 1600×900 截图')
    avatar = frame[143:198, 644:699].copy()
    crop = frame[138:178, 718:988]
    village = _white_village(crop)
    if not village:
        red = crop[:, :, 2]
        norm = cv2.normalize(red, None, 0, 255, cv2.NORM_MINMAX)
        _, mask = cv2.threshold(norm, 175, 255, cv2.THRESH_BINARY)
        village = read_text(255 - mask, mode='raw', lang='chi_sim+eng', clean=False)
    return avatar, village


def card_avatar_score(frame, target, banner_avatar):
    """Match a card's circular avatar against the Settings banner avatar."""
    tx, ty = target
    roi = (max(0, tx - 275), max(0, ty - 50), max(0, tx - 140), min(frame.shape[0], ty + 50))
    return match_score(frame, banner_avatar, roi=roi, scales=AVATAR_SCALES, mode='color')


def pick_current_account(candidates, banner_village):
    """Choose the Supercell ID display name matching the Settings banner avatar and village."""
    target_village = _clean_text(banner_village)
    best_name = None
    best_rank = -1.0
    for name, info in candidates.items():
        avatar_score = info.get('avatar_score', 0.0)
        card_village = _clean_text(info.get('village'))
        village_sim = (
            SequenceMatcher(None, target_village, card_village).ratio()
            if target_village and card_village else 0.0
        )
        if avatar_score < 0.72 and village_sim < 0.75:
            continue
        rank = avatar_score + 0.5 * village_sim
        if rank > best_rank:
            best_rank = rank
            best_name = name
    return best_name


def account_list(frame, *, details=True, cache=None):
    hits = match_all(
        frame, _template('game'), roi=(969, 0, 1281, frame.shape[0]),
        threshold=0.82, scales=PANEL_SCALES, mode='color',
        vertical_window=26, early_stop=0.96,
    )
    cards = []
    unreadable = 0
    best_scale = hits[0].scale if hits else 1.0
    pad_top = round(23 * best_scale)
    pad_bot = round(51 * best_scale)
    block_height = pad_top + pad_bot
    strip = frame[281:500, 1588:1597].mean(axis=(1, 2))
    white_ys = np.flatnonzero(strip >= 252)
    min_name_top = (281 + int(white_ys[-1]) + round(6 * best_scale)) if len(white_ys) else 281
    for hit in hits:
        row, col = hit.top, hit.left
        if row - pad_top < min_name_top or row + pad_bot > len(frame):
            continue
        x1 = max(0, col - round(4 * best_scale))
        x2 = min(frame.shape[1] - round(119 * best_scale), col + round(308 * best_scale))
        color = frame[row - pad_top:row + pad_bot, x1:x2]
        block = cv2.cvtColor(color, cv2.COLOR_BGR2GRAY)
        if block.shape[0] < block_height or block.shape[1] < round(75 * best_scale):
            continue
        name_end = round(23 * best_scale)
        village_top = round(27 * best_scale)
        village_bot = round(51 * best_scale)
        village_left = round(35 * best_scale)
        level_top = round(54 * best_scale)
        key = block[:name_end].tobytes()
        card = cache.get(key) if cache is not None else None
        if card is None:
            name = read_text(block[:name_end], mode='raw', lang='eng', clean=False)
            if not name:
                unreadable += 1
                continue
            card = {'name': name}
            if details:
                card['village'] = _card_village(color[village_top:village_bot, village_left:])
                level = re.search(r'\d+', read_text(block[level_top:], mode='raw', lang='chi_sim+eng', clean=False))
                card['town_hall'] = int(level.group()) if level else None
            if cache is not None:
                cache[key] = card
        cards.append({**card, 'target': (col + round(145 * best_scale), row + round(11 * best_scale))})
    end = bool(_icon(frame, 'login', 969, 100, 1250, 900, scales=PANEL_SCALES, threshold=0.80, max_diff=30))
    return {'accounts': cards, 'unreadable': unreadable, 'end': end}


def detect_tag_screen(frame, states):
    """Only act inside the profile panel and on the requested button."""
    close = _icon(frame, 'close', 1350, 29, 1450, 114)
    if close:
        if 'TAG_COPY' in states:
            target = _icon(frame, 'copy', 390, 206, 920, 309)
            if target:
                return dict(state='TAG_COPY', target=target, close=close)
        if 'TAG_SHARE' in states:
            target = _icon(frame, 'share', 300, 207, 685, 297)
            if target:
                return dict(state='TAG_SHARE', target=target, close=close)
    return {'state': 'UNKNOWN'}


def detect_account_screen(frame, *, details=True, read_cards=True):
    if frame.shape[:2] != (900, 1600):
        raise ValueError('账号流程需要 1600×900 截图')
    close = _icon(frame, 'panel_close', 1500, 12, 1591, 94, scales=PANEL_SCALES)
    if close:
        screen = {'state': 'ACCOUNTS', 'close': close}
        if read_cards:
            screen.update(account_list(frame, details=details))
        return screen
    close = _icon(frame, 'close', 1350, 29, 1450, 114)
    if close:
        switch = _icon(frame, 'switch', 1000, 125, 1100, 213)
        if switch and has_text(frame[159:188, 1188:1250], '打开'):
            return {'state': 'SETTINGS', 'target': switch, 'close': close}
        if has_text(frame[64:91, 1238:1294], '设置'):
            return {'state': 'PROFILE', 'target': (1266, 78), 'close': close}
    if _icon(frame, 'level', 6, 50, 94, 100) and is_home(frame):
        return {'state': 'HOME', 'target': (84, 100)}
    welcome = detect_welcome_back(frame)
    if welcome:
        return {'state': 'WELCOME', 'target': welcome}
    return {'state': 'UNKNOWN'}
