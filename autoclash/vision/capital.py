"""Clan capital HUD and raid field recognition at 2560×1440."""

from functools import lru_cache

import cv2
import numpy as np

from autoclash.vision.battle import (
    ARMY_DIR, UnitType, _inner_grass, battle_cards, central_spell_points, deployment_region,
    filter_deployment, load_templates, sample_deployment_points,
)
from autoclash.vision.digits import _ocr
from autoclash.vision.home import detect_home
from autoclash.vision.hud_ocr import has_label, read_label


CAPITAL_DIR = ARMY_DIR.parent / 'capital'


@lru_cache(maxsize=1)
def capital_templates():
    return {name: template for name, template in load_templates(CAPITAL_DIR).items()
            if template.kind in (UnitType.TROOP, UnitType.SPELL)}


def _digits(mask, size):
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
    for erosion, mode in ((1, 7), (0, 7), (1, 13), (2, 7)):
        text = _ocr(tight, erosion, mode)
        if len(text) == size and text.isdecimal() and (size == 1 or not text.startswith('0')):
            return int(text)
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
        if not (0.018 * cols <= width <= 0.08 * cols and 0.60 <= height / width <= 0.82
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
        for threshold in (180, 160, 200):
            mask = cv2.inRange(badge[6:45, 16:51], (0, threshold, threshold), (255, 255, 255))
            count = _chance_digit(mask)
            if count is not None:
                break
        candidates.append((count, (center, target)))
    if len(candidates) == 1:
        return candidates[0]
    return None, None


def raid_chances(frame):
    number = frame[1080:1130, 2340:2390]
    mask = cv2.inRange(number, (0, 180, 185), (255, 255, 255))
    return _chance_digit(mask)


def _percentages(frame, top, bottom, left, right):
    mask = cv2.inRange(frame[top:bottom, left:right], (181,) * 3, (255,) * 3)
    _, labels, stats, _ = cv2.connectedComponentsWithStats(mask)
    parts = [(index, *map(int, stat)) for index, stat in enumerate(stats[1:], 1)
             if 26 <= stat[3] <= 33 and 9 <= stat[2] <= 31 and stat[4] >= 170]
    for _, col, row, width, height, area in parts:
        if not (27 <= width <= 30 and 29 <= height <= 33 and 490 <= area <= 700):
            continue
        if not mask[row + height // 2, col + width // 2]:
            continue
        digits = []
        start = col
        for index, pos, line, span, _, _ in sorted(parts, key=lambda part: -part[1]):
            if abs(line - row) <= 3 and 1 <= start - pos - span <= 8:
                digits.append(index)
                start = pos
        if len(digits) == 3:
            value = 100
        elif len(digits) in (1, 2):
            crop = labels[max(0, row - 4):row + height + 4, start:col]
            value = _digits(np.isin(crop, digits).astype(np.uint8) * 255, len(digits))
        else:
            continue
        if value is not None:
            yield value, (left + col + 90, top + row + 190)


def districts(frame):
    return [(value, point) for value, point in _percentages(frame, 120, 1240, 350, 2210)
            if value < 100 and point[1] < 1380]


def selected_percent(frame):
    values = list(_percentages(frame, 1190, 1285, 600, 850))
    return values[0][0] if len(values) == 1 else None


def _label_glyphs(image):
    mask = cv2.inRange(image, (181,) * 3, (255,) * 3)
    _, labels, stats, _ = cv2.connectedComponentsWithStats(mask)
    glyphs = []
    for index, (left, top, width, height, area) in enumerate(stats[1:], 1):
        if 25 <= height <= 34 and 9 <= width <= 32 and area >= 160:
            part = labels[top:top + height, left:left + width] == index
            glyphs.append((left, cv2.resize(part.astype(np.float32), (28, 32))))
    return [glyph for _, glyph in sorted(glyphs, key=lambda item: item[0])]


def selection_matches(frame, point, selected, percent):
    if selected_percent(selected) == percent:
        return True
    col, row = point[0] - 90, point[1] - 190
    width = 62 if percent >= 10 else 32
    label = _label_glyphs(frame[row - 4:row + 37, col - width:col + 32])
    panel = _label_glyphs(selected[1190:1285, 640:805])
    return (len(label) == len(panel) == len(str(percent)) + 1 and
            all(np.abs(source - target).mean() < 0.09 for source, target in zip(label, panel)))


def capital_home(frame):
    attack = has_label(frame[1346:1412, 90:242], '战斗')
    build = has_label(frame[1346:1412, 2320:2440], '建造')
    return (attack and build) or ((attack or build) and detect_home(frame)[0] == 'HOME')


def _next_raid(frame):
    button = cv2.cvtColor(frame[1230:1350, 1050:1510], cv2.COLOR_BGR2HSV)
    green = cv2.inRange(button, (30, 80, 140), (80, 255, 255))
    return (cv2.countNonZero(green) > green.size * 0.6 and
            has_label(frame[1260:1320, 1190:1370], '下次突袭'))


def capital_state(frame):
    if frame is None or frame.shape != (1440, 2560, 3):
        raise ValueError('需要 2560×1440 都城截图')
    if _next_raid(frame):
        return 'NEXT_RAID'
    if capital_home(frame):
        return 'HOME'
    if has_label(frame[1215:1280, 1210:1340], '地图') and has_label(frame[952:1025, 1160:1395], '损耗的部队', exact=False):
        return 'RAID_RESULT'
    if has_label(frame[1105:1158, 90:280], '放弃', '结束战斗'):
        return 'BATTLE'
    if has_label(frame[172:260, 1050:1500], '立即进攻', exact=False):
        if has_label(frame[775:885, 2020:2200], '进攻'):
            return 'CONFIRM'
        return 'UNKNOWN'
    button_crop = frame[1290:1370, 2245:2530]
    if has_label(button_crop, '地图', exact=False) and has_label(frame[70:145, 1160:1400], '部落都城', exact=False):
        return 'CAPITAL'
    if has_label(button_crop, '突袭信息', exact=False):
        return 'SELECTED' if has_label(frame[1240:1310, 1430:1590], '进攻') else 'RAID_MAP'
    return 'UNKNOWN'


def capital_army(frame):
    cards = battle_cards(frame, capital_templates())
    if not any(card.kind == UnitType.TROOP for card in cards.values()):
        raise ValueError('战斗卡栏未匹配到兵种模板')
    army = {}
    for name, card in sorted(cards.items(), key=lambda item: item[1].kind == UnitType.SPELL):
        center, row = card.center
        header = frame[row - 84:row - 46, center - 12:center + 67]
        white = cv2.inRange(header, (181,) * 3, (255,) * 3)
        if card.gray:
            gray = cv2.inRange(header, (100,) * 3, (155,) * 3)
            if cv2.countNonZero(gray) < 400 or cv2.countNonZero(white) >= 30:
                raise ValueError(f'无法确认{name}是否耗尽')
            army[name] = (card, 0)
            continue
        _, labels, stats, _ = cv2.connectedComponentsWithStats(white)
        digits = [index for index, stat in enumerate(stats[1:], 1) if 24 <= stat[3] <= 29 and stat[4] > 120]
        number = _digits(np.isin(labels, digits).astype(np.uint8) * 255, len(digits))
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
        if opposite.max() >= 650:
            field &= offset < span[opposite.argmax()] - 8
    return field


def _raid_masks(frame):
    field = cv2.resize(frame, (960, 540), interpolation=cv2.INTER_AREA)
    hue, saturation, value = cv2.split(cv2.cvtColor(field, cv2.COLOR_BGR2HSV))
    mode, light = _inner_grass(hue, saturation, value, capital=True)
    grass = (hue >= mode - 12) & (hue <= mode + 6) & (saturation > 60) & (value > light * 0.65)
    playable = _striped_field(hue, saturation, value, grass & (saturation > 115) & (value > light - 10))
    light_grass = playable & grass & (value > light + 14) & (value < light * 1.35) & (saturation < 115)
    candidates = cv2.blur(light_grass.astype(np.float32), (5, 5)) > 0.43
    kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (5, 5))
    candidates = cv2.morphologyEx(candidates.astype(np.uint8), cv2.MORPH_CLOSE, kernel).astype(bool)
    deployment = filter_deployment(frame, candidates & playable, inset=510)
    dark_grass = playable & grass & (value < light + 9)
    density = cv2.blur(dark_grass.astype(np.float32), (31, 31))
    clearance = cv2.distanceTransform((~candidates).astype(np.uint8), cv2.DIST_L2, 5)
    water = (hue >= 90) & (hue <= 125) & (saturation > 95)
    return deployment, playable & ~water & (density > 0.18) & (clearance >= 68)


def raid_points(frame, rng, army):
    troop_count = sum(count for card, count in army.values() if card.kind == UnitType.TROOP)
    spell_count = sum(count for card, count in army.values() if card.kind == UnitType.SPELL)
    deployment, interior = _raid_masks(frame)
    region = deployment_region(deployment, rng=rng)
    troops = sample_deployment_points(region, troop_count, rng=rng)
    spells = central_spell_points(interior, deployment, spell_count, spacing=96, radius=frame.shape[0] // 2)
    if len(spells) < spell_count:
        spells.extend(sample_deployment_points(region, spell_count - len(spells), rng=rng))
    return troops, spells
