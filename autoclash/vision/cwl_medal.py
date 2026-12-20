"""Locate the Honor Shop tab and read only the league medal counter."""

import re
from pathlib import Path

from autoclash.vision.hud_ocr import is_home
from autoclash.vision.ocr import read_text
from autoclash.vision.template import load_template, match_template


TEMPLATE_DIR = Path(__file__).resolve().parents[2] / 'res/template/cwl_medal'
SHOP_BUTTON = (1515, 451)


def _balance(crop):
    for mode in ('raw', 'white'):
        text = read_text(crop, mode=mode, lang='eng').replace(',', '')
        match = re.fullmatch(r'(0|[1-9][0-9]{0,3})[/／]2500', text)
        if match and int(match[1]) <= 2500:
            return int(match[1])
    return None


def shop_close(frame):
    hit = match_template(frame, load_template(TEMPLATE_DIR / 'close.png'),
                         roi=(1480, 10, 1595, 120), threshold=0.85, max_diff=35)
    return hit.center if hit else None


def detect_cwl_medal(frame):
    if frame is None or frame.shape != (900, 1600, 3):
        return {'state': 'UNKNOWN'}
    close = shop_close(frame)
    if close:
        # The number of currencies varies by account, so search the entire bottom bar.
        medal = match_template(frame, load_template(TEMPLATE_DIR / 'league_medal.png'),
                               roi=(0, 778, frame.shape[1], frame.shape[0]), threshold=0.86)
        if medal:
            x, y = medal.left, medal.top
            balance = _balance(frame[y + 10:y + 46, max(0, x - 158):x + 2])
            return {'state': 'HONOR_SHOP', 'cwl_medals': balance, 'close': close}
        tab = match_template(frame, load_template(TEMPLATE_DIR / 'honor_shop.png'),
                             roi=(340, 0, 1460, 160), threshold=0.83)
        return {'state': 'SHOP', 'target': tab.center if tab else None, 'close': close}
    if is_home(frame):
        return {'state': 'HOME', 'target': SHOP_BUTTON}
    return {'state': 'UNKNOWN'}
