"""Recognize clan chat, donations and reinforcement requests at 1600×900."""

from pathlib import Path

import cv2

from autoclash.vision.home import detect_home
from autoclash.vision.hud_ocr import is_home
from autoclash.vision.ocr import has_text, read_text
from autoclash.vision.template import is_faded, load_template, match_all, match_template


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


def donation_buttons(frame):
    """Locate green 增援 buttons in the message list, above the fixed toolbar."""
    hsv = cv2.cvtColor(frame[80:790, 380:578], cv2.COLOR_BGR2HSV)
    green = cv2.inRange(hsv, (30, 90, 140), (80, 255, 255))
    buttons = []
    for left, top, width, height, area in cv2.connectedComponentsWithStats(green)[2][1:]:
        if not (125 <= width <= 170 and 40 <= height <= 70 and area > width * height * 0.45):
            continue
        x, y = int(380 + left + width // 2), int(80 + top + height // 2)
        if has_text(frame[y - 22:y + 22, x - 44:x + 44], '增援'):
            buttons.append((x, y))
    return sorted(buttons, key=lambda point: point[1], reverse=True)


def _donation_cards(frame, row):
    # The selected resource tab is recessed. Never select the gem tab.
    resources = frame[row - 5:row + 5, 1068:1078]
    gems = frame[row - 5:row + 5, 1281:1291]
    if gems.mean() - resources.mean() < 20:
        return []
    # Only the selectable cards have a price, unlike the donation history.
    cards = []
    for name in ('donate_elixir', 'donate_dark_elixir'):
        template = load_template(TEMPLATE_DIR / f'{name}.png')
        for hit in match_all(frame, template, roi=(700, row + 100, 1450, 900), threshold=0.82):
            price = frame[hit.top:hit.bottom, hit.left:hit.right]
            x, y = hit.center[0] - 36, hit.center[1] - 48
            if is_faded(price) or is_faded(frame[y - 32:y + 28, x - 45:x + 45], min_ratio=0.3):
                continue
            cards.append((x, y))
    return sorted(cards, key=lambda point: point[::-1])


def detect_reinforcement(frame, *, include_donations=False):
    if frame is None or frame.shape != (900, 1600, 3):
        return {'state': 'UNKNOWN'}

    close = _icon(frame, 'close_chat', (606, 339, 703, 482))
    if close:
        chat = {'close': close}
        if include_donations:
            chat['donation_buttons'] = donation_buttons(frame)
        # The gem shortcut replaces the castle during cooldown. Never tap it.
        if _icon(frame, 'gem', (495, 801, 606, 860)):
            return {'state': 'COOLDOWN', **chat}
        castle = _match_icon(frame, 'castle', (481, 793, 610, 898), mode='auto', check_faded=True)
        if castle:
            if castle.gray:
                return {'state': 'CASTLE_DISABLED', **chat}
            return {'state': 'CASTLE_READY', 'target': castle.center, **chat}
        timer = read_text(frame[857:886, 512:599])
        if '分' in timer or '秒' in timer:
            return {'state': 'COOLDOWN', **chat}
        return {'state': 'CHAT_UNAVAILABLE', **chat}

    if detect_home(frame)[0] == 'HOME':
        # The right-hand village HUD can remain visible while the chat is sliding.
        entry = _icon(frame, 'open_chat', (0, 360, 165, 543))
        if entry or is_home(frame):
            return {'state': 'HOME', 'target': entry}

    tab = _icon(frame, 'donate_resources', (1080, 0, 1220, 540))
    if tab:
        return {'state': 'DONATION_DIALOG', 'close': (350, 450), 'cards': _donation_cards(frame, tab[1])}

    if has_text(frame[73:131, 720:879], '请求增援'):
        screen = {'state': 'REQUEST_DIALOG', 'close': (622, 624)}
        button = cv2.cvtColor(frame[595:656, 883:1076], cv2.COLOR_BGR2HSV)
        green = cv2.inRange(button, (30, 90, 140), (80, 255, 255))
        if cv2.countNonZero(green) > green.size * 0.45 and has_text(frame[603:655, 932:1029], '发送'):
            screen['target'] = (979, 626)
        return screen
    return {'state': 'UNKNOWN'}
