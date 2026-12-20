"""Recognize the clan chat and the reinforcement request dialog at 1600×900."""

from pathlib import Path

import cv2

from autoclash.vision.home import detect_home
from autoclash.vision.hud_ocr import is_home
from autoclash.vision.ocr import has_text, read_text
from autoclash.vision.template import load_template, match_template


TEMPLATE_DIR = Path(__file__).resolve().parents[2] / 'res/template/reinforcement'


def _match_icon(frame, name, roi, *, mode='color', check_faded=False):
    template = load_template(TEMPLATE_DIR / f'{name}.png')
    return match_template(
        frame, template, roi=roi, threshold=0.82, mode=mode,
        max_diff=30, check_faded=check_faded,
    )


def _icon(frame, name, roi):
    hit = _match_icon(frame, name, roi)
    return hit.center if hit else None


def detect_reinforcement(frame):
    if frame is None or frame.shape != (900, 1600, 3):
        return {'state': 'UNKNOWN'}

    close = _icon(frame, 'close_chat', (606, 339, 703, 482))
    if close:
        # The gem shortcut replaces the castle during cooldown. Never tap it.
        if _icon(frame, 'gem', (495, 801, 606, 860)):
            return {'state': 'COOLDOWN', 'close': close}
        castle = _match_icon(frame, 'castle', (481, 793, 610, 898), mode='auto', check_faded=True)
        if castle:
            if castle.gray:
                return {'state': 'CASTLE_DISABLED', 'close': close}
            return {'state': 'CASTLE_READY', 'target': castle.center, 'close': close}
        timer = read_text(frame[857:886, 512:599])
        if '分' in timer or '秒' in timer:
            return {'state': 'COOLDOWN', 'close': close}
        return {'state': 'CHAT_UNAVAILABLE', 'close': close}

    if detect_home(frame)[0] == 'HOME':
        # The right-hand village HUD can remain visible while the chat is sliding.
        entry = _icon(frame, 'open_chat', (0, 360, 165, 543))
        if entry or is_home(frame):
            return {'state': 'HOME', 'target': entry}

    if has_text(frame[73:131, 720:879], '请求增援'):
        screen = {'state': 'REQUEST_DIALOG', 'close': (622, 624)}
        button = cv2.cvtColor(frame[595:656, 883:1076], cv2.COLOR_BGR2HSV)
        green = cv2.inRange(button, (30, 90, 140), (80, 255, 255))
        if cv2.countNonZero(green) > green.size * 0.45 and has_text(frame[603:655, 932:1029], '发送'):
            screen['target'] = (979, 626)
        return screen
    return {'state': 'UNKNOWN'}
