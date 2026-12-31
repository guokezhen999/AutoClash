"""Read-only home HUD detection and resource bar inspection (1600×900 base)."""

import cv2
import numpy as np

from autoclash.vision._common import color_coverage, crop_scaled, frame_scale, normalize_16_9_frame
from autoclash.vision.ocr import read_int


ICON_STRIP = (1431, 638, 1562, 681)
# Each bar spec at 1600×900:
# (x_left, x1, x2, x_right, top_y1, top_y2, bot_y1, bot_y2, bgr, text_y1, text_y2, border_top, border_bot)
# x_left 为最左边黑线，x_right 为资源图标右端，[x1, x2) 为图标左侧的平直扫描区间
_RESOURCE_BARS = {
    'gold': (1244, 1252, 1534, 1581, 30, 32, 63, 67, (13, 192, 231), 34, 61, 28, 70),
    'elixir': (1244, 1252, 1536, 1579, 92, 94, 124, 128, (192, 39, 192), 96, 122, 90, 131),
    'dark_elixir': (1326, 1335, 1537, 1579, 153, 155, 186, 190, (51, 13, 39), 158, 184, 152, 193),
}
# Gem bar rows at 1600×900: normal (below dark elixir) and low-TH (no dark elixir bar).
# (x1, x2, text_y1, text_y2, border_top, border_bot, plus_box, gem_box)
_GEM_BARS = (
    (1374, 1532, 220, 247, 215, 257, (1326, 217, 1369, 253), (1538, 217, 1577, 255)),
    (1374, 1532, 158, 185, 153, 195, (1326, 155, 1369, 191), (1538, 155, 1577, 193)),
)
_GREEN_LOW = (35, 100, 100)
_GREEN_HIGH = (75, 255, 255)
_BAR_BOT_TOL = 24
_BAR_TOP_TOL = 36
_BAR_MAX_GAP = 4


def _icon_scores(strip):
    hsv = cv2.cvtColor(strip, cv2.COLOR_BGR2HSV)
    cap = color_coverage(hsv[11:17, 22:55], (8, 125, 155), (22, 215, 255))
    face = color_coverage(hsv[22:39, 34:44], (2, 55, 180), (21, 150, 255))
    smile = color_coverage(hsv[52:60, 25:53], (0, 0, 160), (179, 60, 255))
    hair = color_coverage(hsv[21:32, 136:169], (18, 105, 205), (36, 235, 255))
    cork = color_coverage(hsv[7:12, 175:186], (0, 65, 175), (21, 180, 255))
    potion = color_coverage(hsv[37:56, 181:197], (80, 115, 175), (104, 255, 255))
    # The alternate goblin icon has a green forehead and tilted orange ears.
    forehead = color_coverage(hsv[22:36, 160:174], (28, 100, 185), (43, 235, 255))
    left_ear = color_coverage(hsv[27:40, 129:136], (5, 70, 190), (26, 210, 255))
    right_ear = color_coverage(hsv[53:61, 191:201], (5, 70, 190), (26, 210, 255))
    return {
        'builder': min(cap, face, smile),
        'barbarian_potion': min(hair, cork, potion),
        'goblin': min(forehead, left_ear, right_ear),
    }


def detect_home(frame):
    """Return a state and diagnostic scores; only HOME permits home actions."""
    scale = frame_scale(frame)
    if scale is None:
        return 'UNKNOWN', {}
    strip = cv2.resize(crop_scaled(frame, ICON_STRIP, scale), (210, 70))
    scores = _icon_scores(strip)
    if scores['builder'] >= 0.65 and max(scores['barbarian_potion'], scores['goblin']) >= 0.65:
        return 'HOME', scores
    if max(scores.values()) < 0.20 and np.max(strip) >= 160:
        return 'NOT_HOME', scores
    return 'UNKNOWN', scores


def _bar_visible(frame, x1, x2, border_top, border_bot):
    top_border = frame[border_top, x1 + 8:x2 - 8]
    bot_border = frame[border_bot, x1 + 8:x2 - 8]
    return bool(
        np.mean(np.max(top_border, axis=1) < 40) > 0.75
        and np.mean(np.max(bot_border, axis=1) < 40) > 0.75
    )


def _read_white_digits(crop):
    # OCR can silently drop a digit in grouped amounts. Check the white glyphs
    # before using the result.
    mask = cv2.inRange(crop, (215, 215, 215), (255, 255, 255))
    components = cv2.connectedComponentsWithStats(mask)[2][1:]
    digits = sum(1 for x, y, w, h, area in components if h >= 12 and w >= 4)
    if digits == 0:
        return None
    amount = read_int(crop, mode='auto', min_value=0)
    if amount is None or len(str(amount)) != digits:
        amount = read_int(255 - mask, mode='raw', min_value=0)
        if amount is not None and len(str(amount)) != digits:
            amount = None
    return amount


def _read_bar(frame, spec):
    x_left, x1, x2, x_right, top_y1, top_y2, bot_y1, bot_y2, bgr, text_y1, text_y2, border_top, border_bot = spec
    if not _bar_visible(frame, x1, x2, border_top, border_bot):
        return {'amount': None, 'ratio': None}

    target = np.array(bgr, dtype=np.int16)
    bot_strip = frame[bot_y1:bot_y2, x1:x2].astype(np.int16)
    top_strip = frame[top_y1:top_y2, x1:x2].astype(np.int16)
    bot_err = np.max(np.abs(bot_strip - target), axis=2).mean(axis=0)
    top_err = np.max(np.abs(top_strip - target), axis=2).mean(axis=0)
    filled = (bot_err <= _BAR_BOT_TOL) & (top_err <= _BAR_TOP_TOL)

    run = 0
    gap = 0
    for is_filled in filled[::-1]:
        if is_filled:
            run += 1 + gap
            gap = 0
        else:
            gap += 1
            if gap > _BAR_MAX_GAP:
                break
    if run == 0:
        ratio = 0.0
    else:
        edge_x = x2 - run
        if edge_x <= x1:
            cap_y = (border_top + border_bot) // 2 + 2
            cap_strip = frame[cap_y:cap_y + 4, x_left + 1:x1].astype(np.int16)
            cap_err = np.max(np.abs(cap_strip - target), axis=2).mean(axis=0)
            for err in cap_err[::-1]:
                if err <= _BAR_TOP_TOL:
                    edge_x -= 1
                else:
                    break
            if edge_x <= x_left + 1:
                edge_x = x_left
        ratio = round(min(100.0, max(0.0, (x_right - edge_x) / (x_right - x_left) * 100.0)), 1)

    crop = frame[text_y1:text_y2, x1:x2 - 2]
    return {'amount': _read_white_digits(crop), 'ratio': ratio}


def _gem_bar_visible(frame, hsv, spec):
    x1, x2, _, _, border_top, border_bot, plus_box, gem_box = spec
    if not _bar_visible(frame, x1, x2, border_top, border_bot):
        return False
    px1, py1, px2, py2 = plus_box
    gx1, gy1, gx2, gy2 = gem_box
    return (
        color_coverage(hsv[py1:py2, px1:px2], _GREEN_LOW, _GREEN_HIGH) >= 0.45
        and color_coverage(hsv[gy1:gy2, gx1:gx2], _GREEN_LOW, _GREEN_HIGH) >= 0.50
    )


def _read_gems_normalized(frame):
    hsv = cv2.cvtColor(frame, cv2.COLOR_BGR2HSV)
    for spec in _GEM_BARS:
        if _gem_bar_visible(frame, hsv, spec):
            x1, x2, text_y1, text_y2 = spec[:4]
            return _read_white_digits(frame[text_y1:text_y2, x1:x2])
    return None


def read_home_gems(frame):
    """Read gem balance on HOME; returns int or None."""
    normalized = normalize_16_9_frame(frame)
    if normalized is None or detect_home(normalized)[0] != 'HOME':
        return None
    return _read_gems_normalized(normalized)


def read_home_resources(frame):
    """Read gold, elixir, dark elixir (amounts + bar ratios), and gems on HOME."""
    normalized = normalize_16_9_frame(frame)
    if normalized is None:
        return None
    if detect_home(normalized)[0] != 'HOME':
        return None
    result = {name: _read_bar(normalized, spec) for name, spec in _RESOURCE_BARS.items()}
    if result['gold']['ratio'] is None and result['elixir']['ratio'] is None:
        return None
    result['gems'] = {'amount': _read_gems_normalized(normalized)}
    return result


def resources_exceed_ratio(resources, max_ratio):
    """Return True when all present home resources meet or exceed `max_ratio` percent."""
    if not resources or max_ratio is None:
        return False
    gold_ratio = resources.get('gold', {}).get('ratio')
    elixir_ratio = resources.get('elixir', {}).get('ratio')
    if gold_ratio is None or elixir_ratio is None:
        return False
    ratios = [gold_ratio, elixir_ratio]
    dark_ratio = resources.get('dark_elixir', {}).get('ratio')
    if dark_ratio is not None:
        ratios.append(dark_ratio)
    return all(ratio >= max_ratio for ratio in ratios)


def resources_below_ratio(resources, min_ratio, *, keys=('elixir', 'dark_elixir')):
    """Return resource keys whose present bar ratio is strictly below `min_ratio` percent."""
    if not resources or min_ratio is None:
        return []
    return [
        key for key in keys
        if (resources.get(key) or {}).get('ratio') is not None
        and resources[key]['ratio'] < min_ratio
    ]
