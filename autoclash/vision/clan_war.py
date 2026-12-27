"""Clan War screen recognition, star detection, and directional deployment masks (1600×900)."""

import random
import re

import cv2
import numpy as np

from autoclash.vision._common import color_coverage, hsv_red_mask
from autoclash.vision.battle import (
    MissingDeploymentArea,
    _boundary,
    _red_ridge,
    _shift,
    central_spell_points,
    diagonal_support,
)
from autoclash.vision.battle_end import destruction_percent, end_button_visible, exit_control
from autoclash.vision.hud_ocr import is_home
from autoclash.vision.ocr import has_text, read_int, read_lines, read_text


CLAN_WAR_DIRECTIONS = ('上', '下', '左', '右', '左上', '右上', '左下', '右下')

# Camera swipe vector (dx, dy) to pull the requested deployment edge/corner into view.
SWIPE_VECTOR = {
    '上': (0, 1),
    '下': (0, -1),
    '左': (1, 0),
    '右': (-1, 0),
    '左上': (1, 1),
    '右上': (-1, 1),
    '左下': (1, -1),
    '右下': (-1, -1),
}

# Clan War battle HUD boxes (no Home Battle "下一个" button on the bottom-right).
_WAR_HUD_BOXES = (
    (0, 0, 300, 294),        # Top-left opponent and loot info
    (656, 0, 944, 100),      # Top countdown / battle timer
    (1225, 0, 1600, 213),    # Top-right resource bars
    (0, 656, 763, 900),      # Bottom-left surrender / boost buttons
    (1330, 645, 1600, 900),  # Bottom-right stars and destruction %
    (0, 741, 1600, 900),     # Bottom troop / hero / spell bar
)

# 3 battle star boxes at bottom-right (1600×900 base).
_STAR_BOXES = (
    (1339, 685, 1377, 723),
    (1383, 685, 1421, 723),
    (1427, 685, 1465, 723),
)

WAR_ENTRANCE_POS = (86, 565)
WAR_RETURN_HOME_POS = (103, 813)
WAR_SWITCH_ENEMY_POS = (110, 455)
WAR_CARD_ATTACK_POS = (1016, 685)
WAR_CARD_NO_REPLAY_ATTACK_POS = (903, 694)
WAR_CARD_LEFT_POS = (414, 716)
WAR_CARD_RIGHT_POS = (1185, 716)
WAR_CARD_DISMISS_POS = (280, 420)
WAR_CONFIRM_DESTROYED_OK_POS = (974, 581)
WAR_CONFIRM_DESTROYED_CANCEL_POS = (622, 581)
WAR_ARMY_ATTACK_POS = (1414, 803)
WAR_ARMY_CLOSE_POS = (1550, 82)
WAR_CONFIRM_ATTACK_OK_POS = (960, 598)
WAR_CONFIRM_ATTACK_CANCEL_POS = (640, 598)
WAR_RESULT_MAP_POS = (800, 790)

_BASE_INDEX_RE = re.compile(r'^\s*(\d{1,2})\s*[.,:：、\s]')
_GREEN_BGR = ((0, 155, 60), (130, 255, 230))
_ORANGE_BGR = ((0, 60, 185), (135, 210, 255))


def _validate_frame(frame):
    if frame is None or frame.shape != (900, 1600, 3):
        raise ValueError('需要 1600×900 截图')


def _war_hud_mask(height, width):
    mask = np.zeros((height, width), dtype=bool)
    scale_x, scale_y = width / 1600.0, height / 900.0
    for left, top, right, bottom in _WAR_HUD_BOXES:
        mask[round(top * scale_y):round(bottom * scale_y),
             round(left * scale_x):round(right * scale_x)] = True
    mask[:8, :] = True
    mask[-8:, :] = True
    mask[:, :8] = True
    mask[:, -8:] = True
    return mask


def clan_war_entrance(frame):
    """Locate the left-side Clan War button with its remaining-attacks red badge on HOME."""
    _validate_frame(frame)
    badge_roi = frame[530:585, 20:85]
    hsv = cv2.cvtColor(badge_roi, cv2.COLOR_BGR2HSV)
    red = hsv_red_mask(hsv, min_sat=140, min_val=130)
    _, _, stats, centroids = cv2.connectedComponentsWithStats(red)
    best = None
    for stat, centroid in zip(stats[1:], centroids[1:]):
        left, top, width, height, area = (int(v) for v in stat)
        if area < 350 or not (20 <= width <= 60 and 18 <= height <= 48):
            continue
        if best is None or area > best[0]:
            best = (area, left, top, width, height, centroid)
    if best is None:
        return None
    _, left, top, width, height, _ = best
    # Crop tightly inside the red badge to read the white digit ("2" or "1").
    x1 = 20 + left
    y1 = 530 + top
    x2 = 20 + left + width
    y2 = 530 + top + height
    badge_crop = frame[y1:y2, x1:x2]
    count = read_int(badge_crop, mode='auto', min_value=1, max_value=2)
    if count is None:
        white = cv2.inRange(badge_crop, (190, 190, 190), (255, 255, 255))
        if cv2.countNonZero(white) >= 20:
            count = read_int(255 - white, mode='raw', min_value=1, max_value=2)
    if count is None:
        text = read_text(badge_crop, mode='auto', lang='eng')
        digits = ''.join(ch for ch in text if ch.isdigit())
        if digits in ('1', '2'):
            count = int(digits)
    # Crossed swords button sits slightly below-right of the red badge.
    center = (min(130, 20 + left + width + 22), min(600, 530 + top + height + 10))
    return {'target': center, 'badge': count}


def remaining_war_attacks(frame):
    """Read the yellow remaining attacks digit under '剩余进攻次数' on the war map."""
    _validate_frame(frame)
    if not has_text(frame[198:244, 705:895], '剩余进攻次数', exact=False):
        return None
    crop = frame[234:272, 782:822]
    hsv = cv2.cvtColor(crop, cv2.COLOR_BGR2HSV)
    yellow = cv2.inRange(hsv, (15, 100, 175), (40, 255, 255))
    if cv2.countNonZero(yellow) >= 25:
        value = read_int(255 - yellow, mode='raw', min_value=0, max_value=2)
        if value is not None:
            return value
    wide = frame[232:275, 760:840]
    wide_hsv = cv2.cvtColor(wide, cv2.COLOR_BGR2HSV)
    wide_yellow = cv2.inRange(wide_hsv, (15, 100, 175), (40, 255, 255))
    if cv2.countNonZero(wide_yellow) >= 25:
        value = read_int(255 - wide_yellow, mode='raw', min_value=0, max_value=2)
        if value is not None:
            return value
    return read_int(crop, mode='auto', min_value=0, max_value=2)


def war_scoreboard(frame):
    """Read our (left) score and attack quota, independently of personal attacks."""
    _validate_frame(frame)
    for mode in ('raw', 'white'):
        text = read_text(frame[156:191, 482:566], mode=mode, lang='eng')
        match = re.fullmatch(r'(\d{1,3})[/／](\d{2,3})', text)
        if not match:
            continue
        used, total = map(int, match.groups())
        if total not in range(10, 101, 10) or used > total:
            continue
        maximum = total // 2 * 3
        stars = read_int(frame[103:140, 637:700], min_value=0, max_value=min(maximum, used * 3))
        if stars is not None:
            return {'used_attacks': used, 'total_attacks': total, 'stars': stars,
                    'max_stars': maximum, 'full': stars == maximum}
    return None


def _star_slots(frame, centers, radius):
    """Count bright silver stars, rejecting partially lit or out-of-order slots."""
    count = 0
    for i, (x, y) in enumerate(centers):
        patch = frame[y-radius:y+radius, x-radius:x+radius]
        white = color_coverage(patch, (178,) * 3, (255,) * 3)
        if white >= 0.28:
            if i != count:
                return None
            count += 1
        elif white > 0.12:
            return None
    return count


def _card_best_stars(frame):
    # The best attack panel is fixed even when the map label scrolls behind the HUD.
    stars = _star_slots(frame, ((520, 739), (577, 739), (638, 739)), 23)
    if stars == 3:
        return 3
    percent = read_text(frame[678:712, 627:706], lang='eng')
    if percent == '100%':
        return 3
    if re.fullmatch(r'\d{1,2}%', percent):
        return stars
    return None


def _has_orange_arrow(frame, roi):
    x1, y1, x2, y2 = roi
    patch = frame[y1:y2, x1:x2]
    hsv = cv2.cvtColor(patch, cv2.COLOR_BGR2HSV)
    orange = cv2.inRange(hsv, (8, 120, 140), (28, 255, 255))
    return cv2.countNonZero(orange) >= 1200


def _read_card_index(frame):
    title_crop = frame[552:598, 560:1040]
    for lang in ('eng', 'chi_sim+eng'):
        text = read_text(title_crop, mode='auto', lang=lang)
        match = _BASE_INDEX_RE.match(text)
        if match:
            idx = int(match.group(1))
            if 1 <= idx <= 50:
                return idx
    # Fallback: isolate warm red-orange header text pixels on the dark card background.
    hsv = cv2.cvtColor(title_crop, cv2.COLOR_BGR2HSV)
    warm = hsv_red_mask(hsv, min_sat=70, min_val=120, low_h=22, high_h=168)
    if cv2.countNonZero(warm) >= 40:
        text = read_text(255 - warm, mode='raw', lang='eng')
        match = _BASE_INDEX_RE.match(text)
        if match:
            idx = int(match.group(1))
            if 1 <= idx <= 50:
                return idx
    return None


def _map_base_position(gray, left, y):
    """Anchor on the star outlines, or the building when no stars are displayed."""
    # The number starts the label. Its OCR box may end anywhere in the name.
    x0 = left - 35
    strip = gray[y-65:y-13, x0:left+225]
    outlines = cv2.inRange(strip, 0, 95)
    outlines = cv2.morphologyEx(outlines, cv2.MORPH_CLOSE, np.ones((3, 3), np.uint8))
    slots = []
    for contour in cv2.findContours(outlines, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)[0]:
        x, top, w, h = cv2.boundingRect(contour)
        if 27 <= w <= 34 and 26 <= h <= 35 and 380 <= cv2.contourArea(contour) <= 680:
            slots.append((x0 + x + w // 2, y - 65 + top + h // 2))
    # The two outer stars are 69 px apart. The middle star sits 8 px higher.
    slots.sort()
    for i, (lx, ly) in enumerate(slots):
        for rx, ry in slots[i+1:]:
            if 65 <= rx - lx <= 73 and abs(ry - ly) <= 4:
                return (lx + rx) // 2, (ly + ry) // 2
            if 31 <= rx - lx <= 38 and 5 <= abs(ry - ly) <= 11:
                return (rx if ry < ly else lx), max(ly, ry)

    # Unattacked bases have no star row. Locate the dark building beneath
    # the number independently of how many fragments OCR produced.
    building = gray[y+25:y+104, x0:left+225]
    density = np.convolve((building < 75).sum(axis=0), np.ones(90), mode='valid')
    x = x0 + int(density.argmax()) + 45
    if slots or density.max() < 500:
        return x, None
    return x, y - 36


def _visible_war_bases(frame):
    """Read base numbers with OCR and locate their icons independently."""
    roi = frame[200:850, 220:1380]
    gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
    bases = {}
    stars = {}
    for line in read_lines(roi, lang='eng', min_height=None):
        match = _BASE_INDEX_RE.match(line.text)
        if not match:
            continue
        idx = int(match.group(1))
        if not (1 <= idx <= 50) or idx in bases:
            continue
        y = 200 + line.center[1]
        x, star_y = _map_base_position(gray, 220 + line.left, y)
        bases[idx] = (min(1360, max(240, x)), min(820, y + 72))
        obscured = y < 260 or (650 < x < 950 and y < 330)
        stars[idx] = None if obscured or star_y is None else _star_slots(
            frame, ((x - 35, star_y), (x, star_y - 8), (x + 35, star_y)), 15,
        )
    return bases, stars


def _is_war_map(frame):
    return (
        has_text(frame[815:865, 1415:1580], '对战详细信息', exact=False)
        or has_text(frame[42:90, 40:225], '对战胜利奖励', exact=False)
        or (
            has_text(frame[815:865, 65:150], '回营', '回曹')
            and has_text(frame[138:185, 730:870], '战斗日', '准备日', exact=False)
        )
    )


def _is_confirm_war_target(frame):
    return (
        color_coverage(frame[515:645, 825:1125], *_GREEN_BGR) > 0.55
        and color_coverage(frame[515:645, 470:775], *_ORANGE_BGR) > 0.55
        and has_text(frame[240:310, 650:950], '确认进攻', exact=False)
        and has_text(frame[555:612, 915:1025], '确定')
    )


def _is_confirm_attack(frame):
    return (
        color_coverage(frame[535:660, 820:1100], *_GREEN_BGR) > 0.55
        and color_coverage(frame[535:660, 500:780], *_ORANGE_BGR) > 0.55
        and has_text(frame[210:275, 650:950], '确认进攻', exact=False)
        and has_text(frame[570:630, 880:1040], '进攻', exact=False)
    )


def _is_army_screen(frame):
    hsv = cv2.cvtColor(frame[768:838, 1260:1568], cv2.COLOR_BGR2HSV)
    return (
        color_coverage(hsv, (28, 70, 120), (80, 255, 255)) > 0.50
        and has_text(frame[775:830, 1365:1500], '进攻', exact=False)
        and has_text(frame[142:195, 20:160], '部落对战', exact=False)
    )


def _is_war_result(frame):
    return (
        color_coverage(frame[745:835, 695:905], *_GREEN_BGR) > 0.55
        and has_text(frame[768:815, 740:860], '战争地图', exact=False)
    )


def _war_card_visible(frame):
    """The card stays open after battle even if the scout button is disabled."""
    return (
        color_coverage(frame[503:545, 665:917], *_ORANGE_BGR) > 0.65
        and color_coverage(frame[631:638, 495:1105], (200,) * 3, (255,) * 3) > 0.25
    )


def _war_card_attack_pos(frame, card_visible):
    """The scout and attack buttons shift left together when there is no replay."""
    candidates = []
    for pos in (WAR_CARD_ATTACK_POS, WAR_CARD_NO_REPLAY_ATTACK_POS):
        x, _ = pos
        scout = frame[770:820, x-90:x+90]
        green = color_coverage(scout, *_GREEN_BGR)
        if green > 0.45 and (card_visible or has_text(scout, '侦察', exact=False)):
            candidates.append((green, pos))
    if candidates:
        return max(candidates)[1]
    if card_visible:
        for x, y in (WAR_CARD_ATTACK_POS, WAR_CARD_NO_REPLAY_ATTACK_POS):
            if has_text(frame[y-30:y+30, x-65:x+65], '进攻', exact=False):
                return x, y
    return None


def detect_clan_war(frame, *, scan_bases=False):
    """Classify the current Clan War screen and extract relevant buttons/metadata."""
    _validate_frame(frame)
    if _is_confirm_attack(frame):
        return {
            'state': 'CONFIRM_ATTACK',
            'confirm': WAR_CONFIRM_ATTACK_OK_POS,
            'cancel': WAR_CONFIRM_ATTACK_CANCEL_POS,
            'close': WAR_CONFIRM_ATTACK_CANCEL_POS,
        }
    if _is_confirm_war_target(frame):
        return {
            'state': 'CONFIRM_WAR_TARGET',
            'confirm': WAR_CONFIRM_DESTROYED_OK_POS,
            'cancel': WAR_CONFIRM_DESTROYED_CANCEL_POS,
            'close': WAR_CONFIRM_DESTROYED_CANCEL_POS,
        }
    if _is_army_screen(frame):
        return {
            'state': 'ARMY_SCREEN',
            'attack': WAR_ARMY_ATTACK_POS,
            'close': WAR_ARMY_CLOSE_POS,
        }
    if exit_control(frame) == 'CONFIRM_END':
        return {
            'state': 'CONFIRM_END',
            'confirm': WAR_CONFIRM_DESTROYED_OK_POS,
            'cancel': WAR_CONFIRM_DESTROYED_CANCEL_POS,
        }
    if _is_war_result(frame):
        return {
            'state': 'WAR_RESULT',
            'war_map': WAR_RESULT_MAP_POS,
            'close': WAR_RESULT_MAP_POS,
        }
    if end_button_visible(frame):
        return {'state': 'BATTLE'}
    if _is_war_map(frame):
        battle_day = has_text(frame[138:185, 730:870], '战斗日', exact=False)
        is_enemy_map = has_text(frame[390:445, 1430:1530], '我军', exact=False)
        is_friendly_map = has_text(frame[390:445, 60:160], '敌军', exact=False)
        remaining = remaining_war_attacks(frame)
        common = {
            'battle_day': battle_day,
            'is_enemy_map': is_enemy_map or not is_friendly_map,
            'switch_enemy': WAR_SWITCH_ENEMY_POS if is_friendly_map else None,
            'remaining_attacks': remaining,
            'return_home': WAR_RETURN_HOME_POS,
            'close': WAR_RETURN_HOME_POS,
        }
        card_visible = _war_card_visible(frame)
        attack_pos = _war_card_attack_pos(frame, card_visible)
        if card_visible or attack_pos is not None:
            enabled = False
            disabled = False
            if attack_pos is not None:
                x, y = attack_pos
                button = frame[y-35:y+35, x-90:x+90]
                enabled = color_coverage(button, *_ORANGE_BGR) > 0.55
                if not enabled:
                    saturation = cv2.cvtColor(button, cv2.COLOR_BGR2HSV)[:, :, 1].mean()
                    if has_text(button, '进攻', exact=False):
                        enabled = saturation >= 70
                        disabled = saturation < 20
            return {
                **common,
                'state': 'WAR_BASE_CARD',
                'target_index': _read_card_index(frame),
                'best_stars': 0 if attack_pos == WAR_CARD_NO_REPLAY_ATTACK_POS else _card_best_stars(frame),
                'attack_enabled': enabled,
                'attack_disabled': disabled,
                'attack': attack_pos,
                'left_arrow': WAR_CARD_LEFT_POS if _has_orange_arrow(frame, (369, 659, 441, 768)) else None,
                'right_arrow': WAR_CARD_RIGHT_POS if _has_orange_arrow(frame, (1158, 659, 1230, 768)) else None,
                'dismiss': WAR_CARD_DISMISS_POS,
                'close': WAR_CARD_DISMISS_POS,
            }
        result = {**common, 'state': 'WAR_MAP'}
        if scan_bases:
            result['bases'], result['base_stars'] = _visible_war_bases(frame)
        return result
    if is_home(frame):
        return {'state': 'HOME'}
    return {'state': 'UNKNOWN'}


def battle_star_count(frame):
    """Count earned battle stars (0..3) during an active battle, or None if HUD not visible."""
    _validate_frame(frame)
    pct = destruction_percent(frame)
    if pct is None:
        if color_coverage(frame[693:721, 1547:1573], (181,) * 3, (255,) * 3) < 0.45:
            return None
        if not has_text(frame[655:692, 1410:1510], '摧毁率', exact=False):
            return None
        pct = read_int(frame[681:731, 1463:1546], mode='auto', min_value=0, max_value=100)
        if pct is None:
            return None
    stars = 0
    for x1, y1, x2, y2 in _STAR_BOXES:
        patch = frame[y1:y2, x1:x2]
        hsv = cv2.cvtColor(patch, cv2.COLOR_BGR2HSV)
        lit = (hsv[:, :, 2] > 175) & (hsv[:, :, 1] < 55)
        if float(lit.mean()) >= 0.20:
            stars += 1
    if pct >= 50 and stars < 1:
        stars = 1
    if pct >= 100:
        stars = 3
    return stars


def has_one_star(frame):
    """Return True once at least 1 star has been earned during an active battle."""
    stars = battle_star_count(frame)
    return stars is not None and stars >= 1


def _war_ground_masks(frame):
    """Detect deployable outer terrain vs restricted inner terrain on Clan War maps."""
    height, width = frame.shape[:2]
    field = cv2.resize(frame, (960, round(height * 960 / width)), interpolation=cv2.INTER_AREA)
    hud = _war_hud_mask(*field.shape[:2])
    lab = cv2.cvtColor(field, cv2.COLOR_BGR2LAB).astype(np.float32)
    light, a_channel, b_channel = lab[:, :, 0], lab[:, :, 1], lab[:, :, 2]

    ridge = _red_ridge(field, lab, hud)
    ridge_u8 = ridge.astype(np.uint8)
    support_pos = diagonal_support(ridge_u8, 1)
    support_neg = diagonal_support(ridge_u8, -1)
    edge_pos = ridge & (support_pos >= 14) & (support_pos > support_neg + 2)
    edge_neg = ridge & (support_neg >= 14) & (support_neg > support_pos + 2)

    lab_smooth = cv2.blur(lab, (3, 3))
    l_var = cv2.blur(light * light, (3, 3)) - cv2.blur(light, (3, 3)) ** 2
    smooth = l_var < 140

    out_samples, in_samples = [], []
    for edge_dir, (dx, dy) in ((edge_pos, (-3, 4)), (edge_neg, (-3, -4))):
        both = edge_dir & _shift(smooth, dx, dy) & _shift(smooth, -dx, -dy)
        if not both.any():
            continue
        side1 = _shift(lab_smooth, dx, dy)[both]
        side2 = _shift(lab_smooth, -dx, -dy)[both]
        da = side1[:, 1] - side2[:, 1]
        valid = (
            (np.abs(da) >= 2.5)
            & (np.abs(da) <= 28.0)
            & (np.abs(side1[:, 0] - side2[:, 0]) < 28.0)
            & (np.abs(side1[:, 2] - side2[:, 2]) < 20.0)
        )
        if not valid.any():
            continue
        side1, side2, da = side1[valid], side2[valid], da[valid]
        in_samples.append(np.where(da[:, None] > 0, side1, side2))
        out_samples.append(np.where(da[:, None] > 0, side2, side1))

    if not out_samples:
        raise MissingDeploymentArea('未检测到明显的部落战禁放区着色')

    s_out = np.concatenate(out_samples, axis=0)
    s_in = np.concatenate(in_samples, axis=0)
    bin_a = np.clip((s_out[:, 1] // 8).astype(np.int32), 0, 31)
    bin_b = np.clip((s_out[:, 2] // 8).astype(np.int32), 0, 31)
    grid = np.zeros((32, 32), dtype=np.int32)
    np.add.at(grid, (bin_a, bin_b), 1)
    grid_smooth = cv2.blur(grid.astype(np.float32), (3, 3))
    best_a, best_b = np.unravel_index(int(grid_smooth.argmax()), grid_smooth.shape)
    center_a, center_b = best_a * 8 + 4, best_b * 8 + 4
    in_cluster = (np.abs(s_out[:, 1] - center_a) <= 12) & (np.abs(s_out[:, 2] - center_b) <= 12)
    cluster_count = int(in_cluster.sum())
    if cluster_count < 150 or cluster_count / len(s_out) < 0.45:
        raise MissingDeploymentArea('未检测到明显的部落战禁放区着色')

    med_out = np.median(s_out[in_cluster], axis=0)
    med_in = np.median(s_in[in_cluster], axis=0)
    da_med = float(med_in[1] - med_out[1])
    if da_med < 3.5:
        raise MissingDeploymentArea('未检测到明显的部落战禁放区着色')

    l_mid, a_mid, b_mid = 0.5 * (med_out + med_in)
    ground = (~hud) & (np.abs(light - l_mid) < 44.0) & (np.abs(b_channel - b_mid) < 24.0)
    a_span = max(10.0, da_med * 1.45)
    outside = ground & (a_channel < a_mid) & (a_channel >= med_out[1] - a_span)
    inside = ground & (a_channel >= a_mid) & (a_channel <= med_in[1] + a_span)
    if float((outside & smooth).mean()) < 0.008 or float((inside & smooth).mean()) < 0.015:
        raise MissingDeploymentArea('未检测到明显的部落战禁放区着色')

    edge = _boundary(ridge, inside, outside)
    if int(edge.sum()) < 160:
        raise MissingDeploymentArea('未找到分隔两种地面的部落战部署边界')
    distance = cv2.distanceTransform(1 - edge, cv2.DIST_L2, 5)
    return inside, outside, distance


def _filter_war_deployment(frame, candidates, *, inset=260):
    height, width = frame.shape[:2]
    mask = cv2.resize(candidates.astype(np.uint8), (width, height), interpolation=cv2.INTER_NEAREST)
    scale_x, scale_y = width / 1600.0, height / 900.0
    for left, top, right, bottom in _WAR_HUD_BOXES:
        mask[round(top * scale_y):round(bottom * scale_y),
             round(left * scale_x):round(right * scale_x)] = 0
    margin = max(5, round(width / 200))
    mask[:margin, :] = 0
    mask[-margin:, :] = 0
    mask[:, :margin] = 0
    mask[:, -margin:] = 0
    radius = max(3, round(width / inset))
    mask = (cv2.distanceTransform(mask, cv2.DIST_L2, 5) >= radius).astype(np.uint8)
    _, labels, stats, _ = cv2.connectedComponentsWithStats(mask)
    keep = stats[:, cv2.CC_STAT_AREA] >= radius * radius * 10
    keep[0] = False
    mask = keep[labels].astype(np.uint8)
    if not mask.any():
        raise MissingDeploymentArea('未找到可用的部落战外侧下兵区域')
    return mask


def clan_war_deployment_mask(frame):
    """Detect deployable outer rim on a Clan War battle screenshot."""
    _validate_frame(frame)
    _, outside, distance = _war_ground_masks(frame)
    coverage = cv2.blur(outside.astype(np.float32), (7, 7))
    kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (5, 5))
    near_edge = distance < 14
    for max_dist in (36, 55):
        raw = ((coverage > 0.55) & (distance >= 2) & (distance < max_dist)).astype(np.uint8)
        raw = cv2.morphologyEx(raw, cv2.MORPH_OPEN, kernel)
        count, labels, stats, _ = cv2.connectedComponentsWithStats(raw)
        keep = np.zeros(count, dtype=bool)
        for index in range(1, count):
            if stats[index, cv2.CC_STAT_AREA] >= 50 and np.any((labels == index) & near_edge):
                keep[index] = True
        if keep.any():
            try:
                return _filter_war_deployment(frame, keep[labels])
            except MissingDeploymentArea:
                continue
    raise MissingDeploymentArea('未找到可用的部落战外侧下兵区域')


def war_totem_points(frame, deployment, count):
    """Find interior spell drop points on a Clan War map."""
    if count <= 0:
        return []
    inside, outside, distance = _war_ground_masks(frame)
    inner_density = cv2.blur(inside.astype(np.float32), (31, 31))
    outer_density = cv2.blur(outside.astype(np.float32), (31, 31))
    valid = (inner_density > 0.04) & (outer_density < 0.25) & (distance > 18)
    return central_spell_points(valid, deployment, count)


def directional_deployment_region(mask, direction, *, rng=None, max_distance=260):
    """Select the deployment sub-region matching one of the 8 compass directions."""
    if direction not in CLAN_WAR_DIRECTIONS:
        raise ValueError(f'无效的下兵位置：{direction}')
    if not np.any(mask):
        raise MissingDeploymentArea('未找到可用的部落战外侧下兵区域')
    rng = rng if rng is not None else random.SystemRandom()
    ys, xs = np.nonzero(mask)
    xs_f = xs.astype(np.float32)
    ys_f = ys.astype(np.float32)

    if direction == '上':
        score, tangent, is_edge = -ys_f, xs_f, False
    elif direction == '下':
        score, tangent, is_edge = ys_f, xs_f, False
    elif direction == '左':
        score, tangent, is_edge = -xs_f, ys_f, False
    elif direction == '右':
        score, tangent, is_edge = xs_f, ys_f, False
    elif direction == '左上':
        score, tangent, is_edge = -(0.75 * xs_f + ys_f), 0.75 * xs_f - ys_f, True
    elif direction == '右上':
        score, tangent, is_edge = 0.75 * xs_f - ys_f, 0.75 * xs_f + ys_f, True
    elif direction == '左下':
        score, tangent, is_edge = -(0.75 * xs_f - ys_f), 0.75 * xs_f + ys_f, True
    else:  # 右下
        score, tangent, is_edge = 0.75 * xs_f + ys_f, 0.75 * xs_f - ys_f, True

    p98 = float(np.percentile(score, 98))
    band = 75.0 if is_edge else 95.0
    cand = score >= (p98 - band)
    if int(cand.sum()) < 80:
        cand = score >= float(np.percentile(score, 85))
    cand_xs, cand_ys = xs[cand], ys[cand]

    if is_edge:
        cand_t = tangent[cand]
        t_med = float(np.median(cand_t))
        t_span = max(80.0, float(np.percentile(cand_t, 85) - np.percentile(cand_t, 15)) * 0.35)
        mid = np.abs(cand_t - t_med) <= t_span
        if int(mid.sum()) >= 40:
            cand_xs, cand_ys = cand_xs[mid], cand_ys[mid]

    # Pick anchor slightly jittered around the directional centroid to avoid rigid taps.
    center_x = float(np.median(cand_xs)) + rng.uniform(-14.0, 14.0)
    center_y = float(np.median(cand_ys)) + rng.uniform(-14.0, 14.0)
    nearest = int(np.argmin((cand_xs - center_x) ** 2 + (cand_ys - center_y) ** 2))
    anchor_x, anchor_y = int(cand_xs[nearest]), int(cand_ys[nearest])

    radius = max_distance / 2.0
    in_range = (xs - anchor_x) ** 2 + (ys - anchor_y) ** 2 <= radius ** 2
    if not np.any(in_range):
        raise MissingDeploymentArea(f'未找到 {direction} 方向满足距离约束的下兵区域')
    region = np.zeros_like(mask)
    region[ys[in_range], xs[in_range]] = 1
    return region
