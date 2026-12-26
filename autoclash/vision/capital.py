"""Clan capital HUD and raid field recognition at 1600×900."""

from functools import lru_cache

import cv2
import numpy as np

from autoclash.vision._common import color_coverage, hsv_red_mask
from autoclash.vision.battle import (
    _HUD_BOXES, ARMY_DIR, UnitType, _inner_grass, battle_cards, deployment_region,
    filter_deployment, load_templates, sample_deployment_points,
)
from autoclash.vision.home import detect_home
from autoclash.vision.ocr import find_text, has_text, read_int


CAPITAL_DIR = ARMY_DIR.parent / 'capital'


@lru_cache(maxsize=1)
def capital_templates():
    return {name: template for name, template in load_templates(CAPITAL_DIR).items()
            if template.kind in (UnitType.TROOP, UnitType.SPELL)}


def _digits(mask, size, *, correct_o=False):
    left, top, width, height = cv2.boundingRect(mask)
    if not width or not height:
        return None
    tight = mask[top:top + height, left:left + width]
    if size == 1 and 0.75 <= width / height <= 1.1:
        holes = cv2.connectedComponentsWithStats(255 - tight)[2][1:]
        for col, row, span, length, _ in holes:
            if (0 < col and col + span < width and 0 < row and row + length < height
                    and 0.42 <= length / height <= 0.7 and abs(row + length / 2 - height / 2) < height * 0.12):
                return 0
    value = read_int(255 - tight, mode='raw', min_value=0, correct_o=correct_o)
    if value is not None and len(str(value)) == size:
        return value
    return None


def _chance_digit(mask):
    _, labels, stats, _ = cv2.connectedComponentsWithStats(mask)
    parts = [index for index, (_, _, width, height, area) in enumerate(stats[1:], 1)
             if 14 <= height <= 42 and 0.25 <= width / height <= 1.1 and area >= 55]
    if len(parts) != 1:
        return None
    index = parts[0]
    left, top, width, height, _ = stats[index]
    digit = (labels[top:top + height, left:left + width] == index).astype(np.uint8) * 255
    if width / height < 0.56:
        return 1
    count = _digits(digit, 1)
    if count is not None and count <= 6:
        return count
    if (digit[int(height * 0.8):, :].mean() > 190 and
            digit[height // 3:height // 2, :width // 3].mean() < 80):
        return 2
    return None


def balloon(frame):
    hsv = cv2.cvtColor(frame, cv2.COLOR_BGR2HSV)
    rows, cols = frame.shape[:2]
    red = cv2.inRange(hsv, (0, 125, 140), (10, 255, 255))
    red |= cv2.inRange(hsv, (170, 125, 140), (179, 255, 255))
    candidates = []
    for left, top, width, height, area in cv2.connectedComponentsWithStats(red)[2][1:]:
        if not (0.024 * cols <= width <= 0.08 * cols and 0.60 <= height / width <= 0.82
                and 0.55 <= area / (width * height) <= 0.87):
            continue
        center = int(left + width // 2)
        target = int(top + 1.5 * width)
        if not (0.1 * cols < center < 0.9 * cols and 0.1 * rows < top and target < 0.92 * rows):
            continue
        badge = cv2.resize(frame[top:top + height, left:left + width], (100, 70))
        sword = cv2.cvtColor(badge[4:46, 51:94], cv2.COLOR_BGR2HSV)
        blue = cv2.inRange(sword, (85, 20, 145), (115, 230, 255))
        gold = cv2.inRange(sword, (18, 135, 175), (35, 255, 255))
        vertical, horizontal = np.nonzero(blue | gold)
        if len(vertical) < 100 or np.ptp(vertical) < 15 or np.ptp(horizontal) < 15:
            continue
        if np.corrcoef(vertical, horizontal)[0, 1] > -0.45:
            continue
        count = None
        for threshold in (180, 160, 200):
            mask = cv2.inRange(badge[6:45, 16:51], (0, threshold, threshold), (255, 255, 255))
            count = _chance_digit(mask)
            if count is not None:
                break
        candidates.append((count, (center, target)))
    if len(candidates) > 1:
        numbered = [item for item in candidates if item[0] is not None]
        if numbered:
            candidates = numbered
    if len(candidates) == 1:
        return candidates[0]
    return None, None


def raid_chances(frame):
    number = cv2.resize(frame[675:706, 1463:1494], (50, 50), interpolation=cv2.INTER_CUBIC)
    mask = cv2.inRange(number, (0, 180, 185), (255, 255, 255))
    return _chance_digit(mask)


def _is_percent_glyph(glyph):
    height, width = glyph.shape
    padded = cv2.copyMakeBorder(255 - glyph, 1, 1, 1, 1, cv2.BORDER_CONSTANT, value=255)
    _, _, stats, centroids = cv2.connectedComponentsWithStats(padded)
    holes = [((cx - 1) / width, (cy - 1) / height)
             for index, (cx, cy) in enumerate(centroids[1:], 1)
             if stats[index, 0] > 0 and stats[index, 1] > 0]
    if len(holes) != 2:
        return False
    holes.sort(key=lambda item: item[1])
    (top_x, top_y), (bot_x, bot_y) = holes
    return top_x < 0.40 and top_y < 0.45 and bot_x > 0.55 and bot_y > 0.50


def _percentages(frame, top, bottom, left, right):
    mask = cv2.inRange(frame[top:bottom, left:right], (181,) * 3, (255,) * 3)
    _, labels, stats, _ = cv2.connectedComponentsWithStats(mask)
    parts = [(index, *map(int, stat)) for index, stat in enumerate(stats[1:], 1)
             if 15 <= stat[3] <= 22 and 5 <= stat[2] <= 20 and stat[4] >= 65]
    for pct_index, col, row, width, height, area in parts:
        if not (16 <= width <= 20 and 17 <= height <= 22 and 180 <= area <= 290):
            continue
        if not mask[row + height // 2, col + width // 2]:
            continue
        glyph = (labels[row:row + height, col:col + width] == pct_index).astype(np.uint8) * 255
        if not _is_percent_glyph(glyph):
            continue
        digits = []
        start = col
        for index, pos, line, span, _, _ in sorted(parts, key=lambda part: -part[1]):
            if abs(line - row) <= 2 and 1 <= start - pos - span <= 5:
                digits.append(index)
                start = pos
        if len(digits) == 3:
            value = 100
        elif len(digits) in (1, 2):
            crop = labels[max(0, row - 3):row + height + 3, start:col]
            value = _digits(np.isin(crop, digits).astype(np.uint8) * 255, len(digits))
        else:
            continue
        if value is not None:
            yield value, (left + col + 56, top + row + 119)


def districts(frame):
    return [(value, point) for value, point in _percentages(frame, 75, 775, 219, 1381)
            if value < 100 and point[1] < 863 and not (point[0] - 56 >= 1200 and point[1] - 119 < 200)]


def selected_percent(frame):
    values = list(_percentages(frame, 744, 803, 375, 531))
    return values[0][0] if len(values) == 1 else None


def capital_home(frame):
    attack = has_text(frame[841:882, 56:151], '战斗')
    build = has_text(frame[841:882, 1450:1525], '建造')
    return (attack and build) or ((attack or build) and detect_home(frame)[0] == 'HOME')


def return_home_button(frame):
    if has_text(frame[823:858, 74:138], '回营'):
        return 103, 813
    return None


def _red_close_point(frame, top, bottom, left, right, fallback):
    roi = frame[top:bottom, left:right]
    hsv = cv2.cvtColor(roi, cv2.COLOR_BGR2HSV)
    red = hsv_red_mask(hsv, min_sat=140, min_val=140)
    _, _, stats, centroids = cv2.connectedComponentsWithStats(red)
    best = None
    for stat, centroid in zip(stats[1:], centroids[1:]):
        if stat[4] > 500 and (best is None or stat[4] > best[0]):
            best = (stat[4], (left + round(centroid[0]), top + round(centroid[1])))
    return best[1] if best is not None else fallback


def next_raid_close_point(frame):
    return _red_close_point(frame, 40, 170, 1260, 1430, (1355, 106))


def treasury_close_point(frame):
    return _red_close_point(frame, 10, 110, 1240, 1380, (1313, 54))


def capital_coins(frame):
    """Read top-right capital gold (yellow/purple coin bar) on CAPITAL or CAPITAL_PEAK."""
    icon = cv2.cvtColor(frame[22:82, 1515:1585], cv2.COLOR_BGR2HSV)
    purple = cv2.inRange(icon, (130, 80, 100), (165, 255, 255))
    yellow = cv2.inRange(icon, (15, 120, 140), (35, 255, 255))
    if cv2.countNonZero(purple) < 300 or cv2.countNonZero(yellow) < 500:
        return None
    crop = frame[32:69, 1340:1516]
    value = read_int(crop, mode='auto', min_value=0, max_value=100000)
    if value is not None:
        return value
    mask = cv2.inRange(crop, (200, 200, 200), (255, 255, 255))
    _, _, stats, _ = cv2.connectedComponentsWithStats(mask)
    parts = [stat for stat in stats[1:] if stat[3] >= 12 and stat[4] >= 40]
    if not parts:
        return None
    return _digits(mask, len(parts))


def capital_peak_entry(frame):
    box = find_text(frame[220:460, 560:1040], '都城之巅', exact=False, mode='auto')
    if box is not None:
        return box.center[0] + 560, box.bottom + 220 + 60
    return 762, 381


def treasury_menu_item(frame):
    box = find_text(frame[110:460, 620:980], '都城宝库', exact=False, mode='auto')
    if box is None:
        return None
    return box.center[0] + 620, box.center[1] + 110


def treasury_button(frame):
    box = find_text(frame[760:860, 600:1020], '宝库', exact=True, mode='auto')
    if box is None:
        return None
    return box.center[0] + 600, box.top + 760 - 30


def treasury_contribute_ready(frame):
    button = frame[750:850, 1070:1320]
    hsv = cv2.cvtColor(button, cv2.COLOR_BGR2HSV)
    return (color_coverage(hsv, (30, 80, 140), (80, 255, 255)) > 0.35
            and has_text(button, '贡献', exact=False))


def _next_raid(frame):
    button = cv2.cvtColor(frame[769:844, 656:944], cv2.COLOR_BGR2HSV)
    return (color_coverage(button, (30, 80, 140), (80, 255, 255)) > 0.6
            and has_text(frame[788:825, 744:856], '下次突袭'))


def _battle_ready(frame):
    button = cv2.cvtColor(frame[674:738, 24:205], cv2.COLOR_BGR2HSV)
    red = cv2.inRange(button, (0, 140, 120), (10, 255, 255))
    red |= cv2.inRange(button, (170, 140, 120), (179, 255, 255))
    if cv2.countNonZero(red) < red.size * 0.45:
        return False
    if frame[760:895, 200:1400].mean() > 160:
        return False
    return has_text(frame[691:724, 56:175], '放弃', '结束战斗')


def capital_state(frame):
    if frame is None or frame.shape != (900, 1600, 3):
        raise ValueError('需要 1600×900 都城截图')
    if _next_raid(frame):
        return 'NEXT_RAID'
    if capital_home(frame):
        return 'HOME'
    if has_text(frame[759:800, 756:838], '地图') and has_text(frame[595:641, 725:872], '损耗的部队', exact=False):
        return 'RAID_RESULT'
    if _battle_ready(frame):
        return 'BATTLE'
    if has_text(frame[108:163, 656:938], '立即进攻', exact=False):
        if has_text(frame[484:553, 1263:1375], '进攻'):
            return 'CONFIRM'
        return 'UNKNOWN'
    if has_text(frame[28:88, 690:895], '都城宝库'):
        return 'CAPITAL_TREASURY'
    button_crop = frame[806:856, 1403:1581]
    if has_text(button_crop, '地图', exact=False) and has_text(frame[44:91, 725:875], '部落都城', exact=False):
        return 'CAPITAL'
    if has_text(frame[30:78, 760:920], '都城之巅'):
        return 'CAPITAL_PEAK'
    if has_text(button_crop, '突袭信息', exact=False):
        return 'SELECTED' if has_text(frame[775:819, 894:994], '进攻') else 'RAID_MAP'
    return 'UNKNOWN'


def capital_army(frame):
    cards = battle_cards(frame, capital_templates())
    if not any(card.kind == UnitType.TROOP for card in cards.values()):
        raise ValueError('战斗卡栏未匹配到兵种模板')
    army = {}
    for name, card in sorted(cards.items(), key=lambda item: item[1].kind == UnitType.SPELL):
        center, row = card.center
        header = frame[max(0, row - 64):row - 24, max(0, center - 20):min(frame.shape[1], center + 48)]
        white = cv2.inRange(header, (181,) * 3, (255,) * 3)
        if card.gray:
            gray = cv2.inRange(header, (100,) * 3, (155,) * 3)
            if cv2.countNonZero(gray) < 155 or cv2.countNonZero(white) >= 12:
                raise ValueError(f'无法确认{name}是否耗尽')
            army[name] = (card, 0)
            continue
        _, labels, stats, _ = cv2.connectedComponentsWithStats(white)
        glyphs = sorted(
            [
                (index, stat)
                for index, stat in enumerate(stats[1:], 1)
                if 4 <= stat[2] <= 24 and 11 <= stat[3] <= 22 and stat[4] >= 40
            ],
            key=lambda item: item[1][0],
        )
        if len(glyphs) >= 2:
            min_top = min(stat[1] for _, stat in glyphs)
            max_height = max(stat[3] for _, stat in glyphs)
            if glyphs[0][1][1] >= min_top + 2 or glyphs[0][1][3] <= max_height - 2:
                glyphs = glyphs[1:]
        digits = [index for index, _ in glyphs]
        number = _digits(np.isin(labels, digits).astype(np.uint8) * 255, len(digits), correct_o=True)
        if number is None or number < 1:
            raise ValueError(f'{name}数量不明')
        army[name] = (card, number)
    return army


def army_counts(frame):
    return [count for _, count in capital_army(frame).values()]


def _striped_field(hue, saturation, value, grass):
    orange = (hue > 11) & (hue < 26) & (saturation > 95) & (value > 120)
    orange[455:] = False
    stripes = cv2.morphologyEx(orange.astype(np.uint8), cv2.MORPH_OPEN, np.ones((1, 6), np.uint8))
    rows, columns = np.ogrid[:hue.shape[0], :hue.shape[1]]
    field = np.ones_like(grass)
    for slope in (0.75, -0.75):
        projection = np.rint(rows + slope * columns).astype(np.int32)
        projection -= projection.min()
        votes = np.bincount(projection[stripes > 0], minlength=projection.max() + 1)
        support = np.convolve(votes, np.ones(13), mode='same')
        peak = int(support.argmax())
        if support[peak] < 650:
            raise ValueError('未识别到都城地图橙绿条纹')
        direction = 1 if np.median(projection[grass]) > peak else -1
        offset = direction * (projection - peak)
        field &= offset > 8
        span = direction * (np.arange(len(support)) - peak)
        opposite = np.where((span > 540) & (span < 690), support, 0)
        if opposite.max() >= 350:
            field &= offset < span[opposite.argmax()] - 8
    return field


def _building_spell_score(field, hue, saturation, value, playable, grass, candidates):
    hud = np.zeros_like(playable)
    for left, top, right, bottom in _HUD_BOXES:
        hud[round(top * 0.6):round(bottom * 0.6), round(left * 0.6):round(right * 0.6)] = True
    hud[:65, 340:620] = True
    hud[:65, :240] = True
    hud[:145, :165] = True
    hud[:125, 730:] = True
    hud[390:, :145] = True

    open_area = cv2.dilate(
        candidates.astype(np.uint8),
        cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (15, 15)),
    ).astype(bool)
    water = (hue >= 85) & (hue <= 125) & (saturation > 75)
    non_terrain = playable & ~hud & ~water & ~grass & ~open_area
    dark_struct = non_terrain & (value < 85)
    vivid_roof = non_terrain & (saturation > 110) & (value >= 70)
    gray = cv2.cvtColor(field, cv2.COLOR_BGR2GRAY)
    grad_x = cv2.Sobel(gray, cv2.CV_32F, 1, 0, ksize=3)
    grad_y = cv2.Sobel(gray, cv2.CV_32F, 0, 1, ksize=3)
    edge = non_terrain & (np.hypot(grad_x, grad_y) > 85)

    building_map = (
        dark_struct.astype(np.float32) * 1.2
        + vivid_roof.astype(np.float32) * 1.5
        + edge.astype(np.float32) * 0.6
    )
    density = cv2.GaussianBlur(building_map, (0, 0), sigmaX=28, sigmaY=28)

    valid = playable & ~hud & ~water & ~candidates
    valid[:36, :] = False
    valid[:, :24] = False
    valid[:, -24:] = False
    dist_play = cv2.distanceTransform(playable.astype(np.uint8), cv2.DIST_L2, 5)
    valid &= dist_play >= 14
    return np.where(valid, density, 0.0)


def _raid_masks(frame):
    field = cv2.resize(frame, (960, 540), interpolation=cv2.INTER_AREA)
    hue, saturation, value = cv2.split(cv2.cvtColor(field, cv2.COLOR_BGR2HSV))
    mode, light = _inner_grass(hue, saturation, value, capital=True)
    grass = (hue >= mode - 12) & (hue <= mode + 6) & (saturation > 60) & (value > light * 0.65)
    interior_seed = grass & (saturation > 115) & (value > light - 10)
    if interior_seed.mean() < 0.01:
        interior_seed = grass & (value > light + 14) & (saturation < 115)
    playable = _striped_field(hue, saturation, value, interior_seed)
    playable[440:, :] = False
    light_grass = playable & grass & (value > light + 14) & (value < light * 1.35) & (saturation < 115)
    candidates = cv2.blur(light_grass.astype(np.float32), (5, 5)) > 0.43
    kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (5, 5))
    candidates = cv2.morphologyEx(candidates.astype(np.uint8), cv2.MORPH_CLOSE, kernel).astype(bool)
    deployment = filter_deployment(frame, candidates & playable, inset=510)
    spell_score = _building_spell_score(field, hue, saturation, value, playable, grass, candidates)
    return deployment, spell_score


def _dense_spell_points(score_map, frame_shape, count, *, spacing=140, avoid=()):
    if count <= 0:
        return []
    height, width = frame_shape[:2]
    field_h, field_w = score_map.shape
    radius = max(1, round(spacing * field_w / width))
    working = score_map.copy()
    for x, y in avoid:
        center = (round(x * field_w / width), round(y * field_h / height))
        cv2.circle(working, center, radius // 2, 0.0, -1)
    points = []
    for _ in range(count):
        index = int(np.argmax(working))
        if working.flat[index] <= 0.05:
            break
        row, col = divmod(index, field_w)
        points.append((round(col * width / field_w), round(row * height / field_h)))
        cv2.circle(working, (col, row), radius, 0.0, -1)
    return points


def _retry_area(deployment, previous):
    # Prefer the interior of a different patch. Keep small deployment zones usable.
    for radius in (24, 0):
        available = deployment.copy()
        for point in previous:
            cv2.circle(available, point, radius, 0, -1)
        if available.any():
            distance = cv2.distanceTransform(available, cv2.DIST_L2, 5)
            return (distance >= distance.max() * 0.5).astype(np.uint8)
    return deployment


def raid_points(frame, rng, army, *, previous=None):
    troop_count = sum(count for card, count in army.values() if card.kind == UnitType.TROOP)
    spell_count = sum(count for card, count in army.values() if card.kind == UnitType.SPELL)
    deployment, spell_score = _raid_masks(frame)
    last_spells = ()
    if previous is not None:
        last_troops, last_spells = previous
        deployment = _retry_area(deployment, last_troops + last_spells)
    region = deployment_region(deployment, rng=rng)
    troops = sample_deployment_points(region, troop_count, rng=rng)
    spells = _dense_spell_points(spell_score, frame.shape, spell_count, avoid=last_spells)
    if len(spells) < spell_count:
        spells.extend(sample_deployment_points(region, spell_count - len(spells), rng=rng))
    return troops, spells
