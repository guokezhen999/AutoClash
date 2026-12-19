from dataclasses import dataclass
from enum import Enum
from pathlib import Path
import random

import cv2
import numpy as np

from autoclash.vision.ocr import read_int, read_text
from autoclash.vision.template import load_template, match_template


ARMY_DIR = Path(__file__).resolve().parents[2] / 'res' / 'template' / 'army'
_HUD_BOXES = (
    (0, 0, 300, 294),        # 左上对手与战利品信息
    (656, 0, 944, 100),      # 顶部倒计时/战斗标题
    (1225, 0, 1600, 213),    # 右上自身资源条
    (0, 656, 763, 900),      # 左下结束/强化按钮
    (1306, 594, 1600, 900),  # 右下“下一个”按钮
    (0, 741, 1600, 900),     # 底部兵种卡槽栏
)


class UnitType(Enum):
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
        raise ValueError(f'{directory} 下未找到分类模板，请检查兵种、攻城机器、英雄、法术子目录')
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
    text = read_text(crop, mode='auto', lang='eng')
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


def _boundary(field, inside, outside):
    redness = field[:, :, 2].astype(np.float32) - field[:, :, 1]
    ridge = (redness > 20) & (redness - cv2.blur(redness, (7, 7)) > 25)
    inner_fraction = cv2.blur(inside.astype(np.float32), (11, 11))
    outer_fraction = cv2.blur(outside.astype(np.float32), (11, 11))
    edge = (ridge & (inner_fraction > 0.15) & (outer_fraction > 0.15)).astype(np.uint8)
    rising = diagonal_support(edge, -1)
    falling = diagonal_support(edge, 1)
    return edge & (np.maximum(rising, falling) >= 15)


def _ground_masks(frame):
    height, width = frame.shape[:2]
    field = cv2.resize(frame, (960, round(height * 960 / width)), interpolation=cv2.INTER_AREA)
    hue, saturation, value = cv2.split(cv2.cvtColor(field, cv2.COLOR_BGR2HSV))
    inner_hue, light = _inner_grass(hue, saturation, value)
    ground = (saturation > 40) & (value > light * 0.65) & (value < light * 1.35)
    inside = ground & (hue >= inner_hue - 4) & (hue <= inner_hue + 3)
    outside = ground & (hue > inner_hue + 3) & (hue <= 60)
    edge = _boundary(field, inside, outside)
    if not edge.any():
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
