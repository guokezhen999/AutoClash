from dataclasses import dataclass
from enum import Enum
from pathlib import Path
import random

import cv2
import numpy as np

from autoclash.vision.army_catalog import ARMY_DIR
from autoclash.vision.ocr import read_int, read_text
from autoclash.vision.template import is_faded, load_template, match_all, match_template


_HUD_BOXES = (
    (0, 0, 300, 294),        # 左上对手与战利品信息
    (656, 0, 944, 100),      # 顶部倒计时/战斗标题
    (1225, 0, 1600, 213),    # 右上自身资源条
    (0, 656, 763, 900),      # 左下结束/强化按钮
    (1306, 594, 1600, 900),  # 右下“下一个”按钮
    (0, 741, 1600, 900),     # 底部兵种卡槽栏
)


class UnitType(Enum):
    LIMITED_TROOP = '限时兵种'
    TROOP = '兵种'
    SIEGE = '攻城机器'
    HERO = '英雄'
    SPELL = '法术'

    @property
    def single(self):
        return self in (UnitType.HERO, UnitType.SIEGE)


@dataclass(frozen=True)
class Template:
    kind: UnitType
    image: np.ndarray


@dataclass(frozen=True)
class Card:
    center: tuple[int, int]
    gray: bool
    kind: UnitType
    score: float


def load_templates(directory=ARMY_DIR):
    templates = {}
    for kind in UnitType:
        for path in sorted((Path(directory) / kind.value).glob('*.png')):
            if path.stem in templates:
                raise ValueError(f'不同分类的模板名称重复：{path.stem}')
            try:
                image = load_template(path, color=True)
            except FileNotFoundError:
                image = None
            if image is None or image.shape[0] * 1.25 > 182 or image.shape[1] * 1.25 > 1600 or not image.std():
                raise ValueError(f'需要有效的卡槽头像模板：{path}')
            templates[path.stem] = Template(kind, image)
    if not templates:
        raise ValueError(f'{directory} 下未找到分类模板，请检查兵种、限时兵种、攻城机器、英雄、法术子目录')
    return templates


_BAR_ROI = (0, 719, 1600, 900)
_CARD_SCALES = (1.0, 1.25, 1.1, 0.9)
_SIEGE_CENTER_SHIFT = 25


def _validate_frame(frame):
    if frame is None or frame.shape != (900, 1600, 3):
        raise ValueError('需要 1600×900 战斗截图')


def _to_card(hit, kind, full_height):
    center_x = hit.center[0]
    if kind == UnitType.SIEGE:
        center_x -= round(_SIEGE_CENTER_SHIFT * hit.scale)
    center_y = hit.top + round(full_height * hit.scale / 2)
    return Card((center_x, center_y), hit.gray, kind, hit.score)


def _match_card(frame, template):
    full_h = template.image.shape[0]
    hit = match_template(
        frame, template.image, roi=_BAR_ROI, threshold=0.65,
        scales=_CARD_SCALES, mode='auto', early_stop=0.92, check_faded=True,
    )
    if hit is not None:
        card = _to_card(hit, template.kind, full_h)
        if hit.score >= 0.78 or (template.kind == UnitType.HERO and has_health_bar(frame, card)):
            return card
    # Deployed heroes / siege machines get weapon glow or switch arrows over the bottom 35%.
    if template.kind.single:
        top_patch = template.image[:round(full_h * 0.65), :]
        top_hit = match_template(
            frame, top_patch, roi=_BAR_ROI, threshold=0.75,
            scales=_CARD_SCALES, mode='auto', early_stop=0.92, check_faded=True,
        )
        if top_hit is not None:
            card = _to_card(top_hit, template.kind, full_h)
            if has_health_bar(frame, card):
                return card
    return None


def match_card(frame, name, template):
    _validate_frame(frame)
    card = _match_card(frame, template)
    if card is None:
        raise ValueError(f'已识别的卡槽丢失：{name}')
    return card


def battle_cards(frame, templates):
    _validate_frame(frame)
    matches = []
    for name, template in templates.items():
        card = _match_card(frame, template)
        if card is not None:
            matches.append((name, card))
    cards = {}
    for name, card in sorted(matches, key=lambda item: item[1].score, reverse=True):
        if any(abs(card.center[0] - other.center[0]) < 47 for other in cards.values()):
            continue
        cards[name] = card
    return dict(sorted(cards.items(), key=lambda item: item[1].center[0]))


def siege_switch(frame):
    """The green switch also appears when the equipped machine has no portrait template."""
    _validate_frame(frame)
    hit = match_template(frame, load_template(ARMY_DIR / 'siege_switch.png'),
                         roi=(0, 815, 1600, 900), scales=(1.0, 1.08, 0.9, 1.25), threshold=0.80)
    return hit.center if hit else None


def siege_menu_open(frame):
    # The switch remains visible under the dim overlay. Only the title confirms the menu.
    _validate_frame(frame)
    return match_template(frame, load_template(ARMY_DIR / 'siege_menu.png'),
                          roi=(0, 465, 1600, 590), threshold=0.82) is not None


def siege_choices(frame, templates):
    """Read the enlarged row, retaining duplicate machines in screen order."""
    if not siege_menu_open(frame):
        return []
    choices = []
    for name, template in templates.items():
        if template.kind != UnitType.SIEGE:
            continue
        hits = match_all(frame, template.image, roi=(0, 560, 1600, 720),
                         scales=(1.25, 1.2, 1.1, 1.0), threshold=0.80, min_distance=54)
        for hit in hits:
            if is_faded(frame[hit.top:hit.bottom, hit.left:hit.right]):
                continue
            card = _to_card(hit, template.kind, template.image.shape[0])
            choices.append((name, card))
    # Resolve competing templates on one slot by score, but never rank different slots by score.
    slots = []
    for name, card in sorted(choices, key=lambda item: -item[1].score):
        if all(abs(card.center[0] - other.center[0]) >= 54 for _, other in slots):
            slots.append((name, card))
    return sorted(slots, key=lambda item: item[1].center[0])


def card_faded(frame, card):
    center, row = card.center
    portrait = frame[row - 13:row + 19, center - 19:center + 19]
    return bool(portrait.size and is_faded(portrait))


def unit_deployed(frame, card):
    if card.gray:
        return True
    return card.kind.single and has_health_bar(frame, card)


def has_health_bar(frame, card):
    center, row = card.center
    header = frame[max(0, row - 69):max(0, row - 19), max(0, center - 53):center + 19]
    if not header.size:
        return False
    health = cv2.inRange(cv2.cvtColor(header, cv2.COLOR_BGR2HSV),
                         (38, 200, 195), (85, 255, 255))
    return bool(np.count_nonzero(np.count_nonzero(health, axis=1) >= 25) >= 3)


def card_count(frame, card):
    if card.gray:
        return 0
    if card.kind.single:
        return 1
    center, row = card.center
    crop = frame[max(0, row - 58):max(0, row - 28), max(0, center - 9):center + 47]
    if not crop.size:
        return 1
    for mode in ('raw', 'white'):
        text = read_text(crop, mode=mode, lang='eng')
        if text:
            digits = text.lstrip('xX×*')
            if digits.isdecimal() and int(digits) > 0:
                return int(digits)
    mask = cv2.inRange(crop, (200, 200, 200), (255, 255, 255))
    _, _, stats, _ = cv2.connectedComponentsWithStats(mask)
    components = sorted(
        (int(stat[0]), int(stat[2]))
        for stat in stats[1:]
        if stat[4] > 8
    )
    if len(components) >= 2:
        after_x = max(0, components[0][0] + components[0][1] - 1)
        value = read_int(crop[:, after_x:], mode='auto', min_value=1)
        if value is not None:
            return value
    return 1


class MissingDeploymentArea(ValueError):
    pass


def _inner_grass(hue, saturation, value, *, capital=False):
    light = value.astype(np.float32)
    variance = cv2.blur(light ** 2, (5, 5)) - cv2.blur(light, (5, 5)) ** 2
    if capital:
        flat = (variance < 120) & (saturation > 115) & (hue >= 43) & (hue <= 62) & (value > 100)
    else:
        flat = (variance < 120) & (saturation > 40) & (hue >= 22) & (hue <= 31)
    histogram = np.bincount(hue[flat], minlength=32)
    mode = int(histogram.argmax())
    if histogram[mode] < hue.size * 0.005:
        if capital:
            bright = (variance < 120) & (saturation > 60) & (saturation <= 115) & (hue >= 43) & (hue <= 62) & (value > 140)
            histogram = np.bincount(hue[bright], minlength=32)
            mode = int(histogram.argmax())
            if histogram[mode] >= hue.size * 0.005:
                samples = bright & (np.abs(hue.astype(np.int16) - mode) <= 2)
                return mode, float(np.median(value[samples])) - 40.0
        raise MissingDeploymentArea('未检测到明显的禁放区着色')
    samples = flat & (np.abs(hue.astype(np.int16) - mode) <= 2)
    return mode, float(np.median(value[samples]))


def diagonal_support(edge, slope):
    diagonal = np.zeros((19, 25), np.float32)
    cv2.line(diagonal, (0, 0), (24, 18), 1, 2)
    return cv2.filter2D(edge, -1, diagonal if slope > 0 else diagonal[::-1])


def _hud_mask(height, width):
    mask = np.zeros((height, width), dtype=bool)
    scale_x, scale_y = width / 1600.0, height / 900.0
    for left, top, right, bottom in _HUD_BOXES:
        mask[round(top * scale_y):round(bottom * scale_y),
             round(left * scale_x):round(right * scale_x)] = True
    mask[:8, :] = True
    mask[-8:, :] = True
    mask[:, :8] = True
    mask[:, -8:] = True
    return mask


def _shift(array, dx, dy):
    height, width = array.shape[:2]
    shifted = np.zeros_like(array)
    y1, y2 = max(0, -dy), min(height, height - dy)
    x1, x2 = max(0, -dx), min(width, width - dx)
    shifted[y1:y2, x1:x2] = array[y1 + dy:y2 + dy, x1 + dx:x2 + dx]
    return shifted


def _red_ridge(field, lab, hud):
    blue, green, red = (field[:, :, channel].astype(np.float32) for channel in range(3))
    a_channel = lab[:, :, 1]
    red_sig = red - 0.5 * (green + blue)
    red_local = red_sig - cv2.blur(red_sig, (9, 9))
    a_local = a_channel - cv2.blur(a_channel, (9, 9))
    r_local = red - cv2.blur(red, (9, 9))
    return (~hud) & (red_local > 16) & (a_local > 4) & (r_local > 8) & (red > 80)


def _boundary(ridge, inside, outside):
    inner_fraction = cv2.blur(inside.astype(np.float32), (11, 11))
    outer_fraction = cv2.blur(outside.astype(np.float32), (11, 11))
    edge = (ridge & (inner_fraction > 0.15) & (outer_fraction > 0.15)).astype(np.uint8)
    rising = diagonal_support(edge, -1)
    falling = diagonal_support(edge, 1)
    return edge & (np.maximum(rising, falling) >= 15)


def _ground_masks(frame):
    height, width = frame.shape[:2]
    field = cv2.resize(frame, (960, round(height * 960 / width)), interpolation=cv2.INTER_AREA)
    hud = _hud_mask(*field.shape[:2])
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
    smooth = l_var < 120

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
            & (np.abs(da) <= 26.0)
            & (np.abs(side1[:, 0] - side2[:, 0]) < 25.0)
            & (np.abs(side1[:, 2] - side2[:, 2]) < 18.0)
        )
        if not valid.any():
            continue
        side1, side2, da = side1[valid], side2[valid], da[valid]
        in_samples.append(np.where(da[:, None] > 0, side1, side2))
        out_samples.append(np.where(da[:, None] > 0, side2, side1))

    if not out_samples:
        raise MissingDeploymentArea('未检测到明显的禁放区着色')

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
    if cluster_count < 240 or cluster_count / len(s_out) < 0.55:
        raise MissingDeploymentArea('未检测到明显的禁放区着色')

    med_out = np.median(s_out[in_cluster], axis=0)
    med_in = np.median(s_in[in_cluster], axis=0)
    da_med = float(med_in[1] - med_out[1])
    if da_med < 4.0:
        raise MissingDeploymentArea('未检测到明显的禁放区着色')

    l_mid, a_mid, b_mid = 0.5 * (med_out + med_in)
    ground = (~hud) & (np.abs(light - l_mid) < 42.0) & (np.abs(b_channel - b_mid) < 22.0)
    a_span = max(10.0, da_med * 1.4)
    outside = ground & (a_channel < a_mid) & (a_channel >= med_out[1] - a_span)
    inside = ground & (a_channel >= a_mid) & (a_channel <= med_in[1] + a_span)
    if float((outside & smooth).mean()) < 0.010 or float((inside & smooth).mean()) < 0.040:
        raise MissingDeploymentArea('未检测到明显的禁放区着色')

    edge = _boundary(ridge, inside, outside)
    if int(edge.sum()) < 250:
        raise MissingDeploymentArea('未找到分隔两种地面的部署边界')
    distance = cv2.distanceTransform(1 - edge, cv2.DIST_L2, 5)
    return inside, outside, distance


def totem_points(frame, deployment, count):
    if count <= 0:
        return []
    inside, outside, distance = _ground_masks(frame)
    inner_density = cv2.blur(inside.astype(np.float32), (31, 31))
    outer_density = cv2.blur(outside.astype(np.float32), (31, 31))
    valid = (inner_density > 0.12) & (outer_density < 0.08) & (distance > 18)
    return central_spell_points(valid, deployment, count)


def central_spell_points(valid, deployment, count, *, spacing=20, radius=None):
    height, width = deployment.shape
    if radius is None:
        radius = height // 4
    if count <= 0:
        return []
    rows, columns = np.nonzero(valid)
    rows = rows * height // valid.shape[0]
    columns = columns * width // valid.shape[1]
    distances = (columns - width // 2) ** 2 + (rows - height // 2) ** 2
    candidates = np.flatnonzero((distances <= radius ** 2) & (deployment[rows, columns] == 0))
    points = []
    for index in candidates[np.argsort(distances[candidates])]:
        point = int(columns[index]), int(rows[index])
        if all((point[0] - left) ** 2 + (point[1] - top) ** 2 >= spacing ** 2 for left, top in points):
            points.append(point)
            if len(points) == count:
                break
    return points


def deployment_mask(frame):
    _, outside, distance = _ground_masks(frame)
    coverage = cv2.blur(outside.astype(np.float32), (7, 7))
    mask = ((coverage > 0.58) & (distance < 65)).astype(np.uint8)
    kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (5, 5))
    mask = cv2.morphologyEx(mask, cv2.MORPH_OPEN, kernel)
    count, labels, stats, _ = cv2.connectedComponentsWithStats(mask)
    near_edge = distance < 14
    keep = np.zeros(count, dtype=bool)
    for index in range(1, count):
        if stats[index, cv2.CC_STAT_AREA] >= 65 and np.any((labels == index) & near_edge):
            keep[index] = True
    return filter_deployment(frame, keep[labels])


def filter_deployment(frame, candidates, *, inset=230):
    height, width = frame.shape[:2]
    mask = cv2.resize(candidates.astype(np.uint8), (width, height), interpolation=cv2.INTER_NEAREST)
    scale_x, scale_y = width / 1600, height / 900
    for left, top, right, bottom in _HUD_BOXES:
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
    keep = stats[:, cv2.CC_STAT_AREA] >= radius * radius * 12
    keep[0] = False
    mask = keep[labels].astype(np.uint8)
    if not mask.any():
        raise MissingDeploymentArea('未找到可用的外侧下兵区域')
    return mask


def deployment_region(mask, *, rng=None, max_distance=None):
    if not np.any(mask):
        raise MissingDeploymentArea('未找到可用的外侧下兵区域')
    rng = rng if rng is not None else random.SystemRandom()
    height, width = mask.shape
    max_distance = round(width * 0.20) if max_distance is None else max_distance
    radius = max_distance / 2.0
    scale = 8
    small = cv2.resize(mask.astype(np.float32), (max(1, width // scale), max(1, height // scale)),
                       interpolation=cv2.INTER_AREA)
    small_radius = max(1, round(radius / scale))
    disk = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * small_radius + 1, 2 * small_radius + 1)).astype(np.float32)
    density = cv2.filter2D(small, -1, disk, borderType=cv2.BORDER_CONSTANT)
    valid = small >= 0.5
    if not valid.any():
        valid = small > 0
    peak = float(density[valid].max())
    anchor_rows, anchor_cols = np.nonzero(valid & (density >= peak * 0.45))
    picked = rng.randrange(len(anchor_rows))
    center_x = min(width - 1, int(anchor_cols[picked] * scale + scale // 2))
    center_y = min(height - 1, int(anchor_rows[picked] * scale + scale // 2))
    rows, columns = np.nonzero(mask)
    in_range = (columns - center_x) ** 2 + (rows - center_y) ** 2 <= radius ** 2
    if not np.any(in_range):
        raise MissingDeploymentArea('未找到满足距离约束的下兵区域')
    region = np.zeros_like(mask)
    region[rows[in_range], columns[in_range]] = 1
    return region


def sample_deployment_points(region, count, *, rng=None):
    rows, columns = np.nonzero(region)
    if not len(rows):
        raise MissingDeploymentArea('下兵区域为空')
    rng = rng if rng is not None else random.SystemRandom()
    if count <= len(rows):
        indices = rng.sample(range(len(rows)), count)
    else:
        indices = [rng.randrange(len(rows)) for _ in range(count)]
    return [(int(columns[index]), int(rows[index])) for index in indices]
