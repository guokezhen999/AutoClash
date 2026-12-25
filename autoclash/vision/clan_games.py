"""Vision recognition for Clan Games (部落竞赛) on Chinese 1600×900 screens."""

import re

import cv2
import numpy as np

from autoclash.vision._common import hsv_red_mask, red_close_button
from autoclash.vision.clan_games_catalog import CLAN_GAMES_DIR, load_clan_games_catalog
from autoclash.vision.hud_ocr import is_home
from autoclash.vision.ocr import has_text, read_int, read_text
from autoclash.vision.template import load_template, match_template


CLOSE_POS = (1418, 56)
CHALLENGE_TAB_POS = (621, 61)
CONFIRM_ABANDON_POS = (973, 584)
CANCEL_ABANDON_POS = (623, 584)

ENTRANCE_ROI = (113, 88, 1413, 781)
ENTRANCE_TEMPLATE = CLAN_GAMES_DIR / 'caravan.png'
ENTRANCE_THRESHOLD = 0.78
ENTRANCE_SCALES = (1.0, 1.12, 1.26, 1.42, 1.6, 1.8, 2.05, 2.35, 2.7, 0.88)
ACTIVE_TIMER_TEMPLATE = CLAN_GAMES_DIR / 'active_timer.png'
ACTIVE_TIMER_THRESHOLD = 0.80
COOLDOWN_TITLE_ROI = (820, 215, 1140, 280)
BOARD_ROI = (560, 140, 1400, 680)
POPUP_ROI = (280, 110, 1520, 740)
SCORE_ROIS = (
    (195, 790, 455, 835),
    (210, 795, 445, 830),
)

_SCORE_RE = re.compile(r'(\d+)\s*/\s*(\d+)')


def parse_score_text(text: str) -> tuple[int | None, int | None]:
    if not text:
        return None, None
    cleaned = (
        text.replace('O', '0')
        .replace('o', '0')
        .replace('，', ',')
        .replace(',', '')
        .replace(' ', '')
    )
    match = _SCORE_RE.search(cleaned)
    if not match:
        return None, None
    current = int(match.group(1))
    maximum = int(match.group(2))
    if maximum <= 0:
        return None, None
    return current, maximum


def read_clan_games_score(frame) -> tuple[int | None, int | None]:
    for x1, y1, x2, y2 in SCORE_ROIS:
        crop = frame[y1:y2, x1:x2]
        for mode in ('raw', 'white'):
            text = read_text(crop, mode=mode, lang='eng', clean=True)
            current, maximum = parse_score_text(text)
            if current is not None and maximum is not None:
                return current, maximum
    return None, None


def _entrance_templates():
    paths = []
    if ENTRANCE_TEMPLATE.is_file():
        paths.append(ENTRANCE_TEMPLATE)
    paths.extend(sorted(CLAN_GAMES_DIR.glob('caravan_*.png')))
    templates = []
    for path in paths:
        try:
            templates.append(load_template(path, color=True))
        except FileNotFoundError:
            continue
    return templates


def find_entrance(frame) -> tuple[int, int] | None:
    best = None
    for tpl in _entrance_templates():
        hit = match_template(
            frame,
            tpl,
            roi=ENTRANCE_ROI,
            threshold=ENTRANCE_THRESHOLD,
            scales=ENTRANCE_SCALES,
            mode='color',
            early_stop=0.92,
            name='caravan',
        )
        if hit is not None and (best is None or hit.score > best.score):
            best = hit
            if best.score >= 0.92:
                break
    if best is None:
        return None
    cx, cy = best.center
    cy = min(frame.shape[0] - 20, cy + round(10 * best.scale))
    return int(cx), int(cy)


def _find_popup_header(frame):
    x1, y1, x2, y2 = POPUP_ROI
    roi = frame[y1:y2, x1:x2]
    hsv = cv2.cvtColor(roi, cv2.COLOR_BGR2HSV)
    gold = cv2.inRange(hsv, (18, 120, 180), (32, 255, 255))
    count, _, stats, _ = cv2.connectedComponentsWithStats(gold)
    best = None
    for idx in range(1, count):
        left, top, width, height, area = stats[idx]
        if width >= 350 and 35 <= height <= 420 and area >= 14000:
            bbox = (x1 + int(left), y1 + int(top), x1 + int(left + width), y1 + int(top + height))
            if best is None or area > best[0]:
                best = (area, bbox)
    if best is None:
        return None, ''
    bx1, by1, bx2, by2 = best[1]
    title_bottom = min(by2, by1 + 65)
    title = read_text(frame[by1:title_bottom, bx1 + 40:bx2 - 40], mode='auto', lang='chi_sim+eng')
    return best[1], title


def _find_action_button(frame, kind: str) -> tuple[int, int] | None:
    x1, y1, x2, y2 = POPUP_ROI
    roi = frame[y1:y2, x1:x2]
    hsv = cv2.cvtColor(roi, cv2.COLOR_BGR2HSV)
    if kind == 'start':
        mask = cv2.inRange(hsv, (35, 130, 140), (75, 255, 255))
        expected = '开始'
    else:
        mask = hsv_red_mask(hsv, min_sat=150, min_val=150)
        expected = '放弃'
    count, _, stats, centroids = cv2.connectedComponentsWithStats(mask)
    candidates = []
    for idx in range(1, count):
        left, top, width, height, area = stats[idx]
        if width >= 140 and 75 <= height <= 150 and area >= 9000:
            bx1, by1 = x1 + int(left), y1 + int(top)
            bx2, by2 = bx1 + int(width), by1 + int(height)
            candidates.append((area, (bx1, by1, bx2, by2), (x1 + int(centroids[idx][0]), y1 + int(centroids[idx][1]))))
    candidates.sort(reverse=True)
    for _, (bx1, by1, bx2, by2), center in candidates:
        if has_text(frame[by1:by2, bx1:bx2], expected, exact=False):
            return center
    return None


def _is_cooldown_dialog(frame) -> bool:
    x1, y1, x2, y2 = COOLDOWN_TITLE_ROI
    return has_text(frame[y1:y2, x1:x2], '冷却时间', exact=False)


def _detect_confirm_abandon(frame):
    if not has_text(frame[235:320, 680:920], '放弃挑战', exact=False):
        return None
    if not has_text(frame[540:630, 860:1080], '确定', exact=False):
        return None
    return {
        'state': 'CONFIRM_ABANDON',
        'confirm': CONFIRM_ABANDON_POS,
        'cancel': CANCEL_ABANDON_POS,
        'close': CANCEL_ABANDON_POS,
    }


def _is_challenge_tab_active(frame) -> bool:
    patch = frame[90:104, 600:640]
    return bool(patch.size and float(patch.mean()) >= 190.0)


def detect_pill_boxes(frame, *, require_icon_room=False) -> list[tuple[int, int, int, int]]:
    """Locate green point pills on the Clan Games challenge board (1600×900)."""
    x1, y1, x2, y2 = BOARD_ROI
    roi = frame[y1:y2, x1:x2]
    hsv = cv2.cvtColor(roi, cv2.COLOR_BGR2HSV)
    green = cv2.inRange(hsv, (40, 140, 140), (80, 255, 255))
    count, _, stats, _ = cv2.connectedComponentsWithStats(green)
    pills = []
    for idx in range(1, count):
        left, top, width, height, area = stats[idx]
        if not (120 <= width <= 175 and 25 <= height <= 55 and area > 2000):
            continue
        px1 = x1 + int(left)
        py1 = y1 + int(top)
        if require_icon_room and py1 - 156 < 140:
            continue
        pills.append((px1, py1, px1 + int(width), py1 + int(height)))
    pills.sort(key=lambda box: (box[1] // 80, box[0]))
    return pills


def pill_icon_roi(pill: tuple[int, int, int, int]) -> tuple[int, int, int, int] | None:
    px1, py1, px2, _ = pill
    icon_top = py1 - 156
    if icon_top < 140:
        return None
    return (px1 + 2, icon_top, px2 - 2, py1 - 6)


def _has_green_pills(frame) -> bool:
    return bool(detect_pill_boxes(frame))


def _active_timer_mask(shape: tuple[int, int]) -> np.ndarray:
    """Ring mask covering the stopwatch rim and top crown, ignoring rotating hands and corners."""
    height, width = shape
    mask = np.zeros((height, width), dtype=np.uint8)
    cx, cy = width // 2, round(height * 19 / 33)
    cv2.circle(mask, (cx, cy), min(width, height) // 2 - 2, 255, -1)
    cv2.circle(mask, (cx, cy), max(1, round(min(width, height) * 8 / 30)), 0, -1)
    mask[1:max(2, round(height * 8 / 33)), max(0, cx - 4):min(width, cx + 4)] = 255
    return mask


def _find_active_card(frame, cards=None) -> tuple[int, int] | None:
    if cards or _has_green_pills(frame):
        return None
    if not ACTIVE_TIMER_TEMPLATE.is_file():
        return None
    tpl = load_template(ACTIVE_TIMER_TEMPLATE, color=True)
    mask = _active_timer_mask(tpl.shape[:2])
    hit = match_template(
        frame,
        tpl,
        roi=BOARD_ROI,
        threshold=ACTIVE_TIMER_THRESHOLD,
        scales=(1.0,),
        mode='color',
        mask=mask,
        early_stop=0.95,
        name='active_timer',
    )
    if hit is None:
        return None
    x1, y1, x2, y2 = BOARD_ROI
    cx = min(x2 - 20, max(x1 + 20, hit.left + 64))
    cy = min(y2 - 20, max(y1 + 20, hit.top + 93))
    return int(cx), int(cy)


def _find_failed_card(frame, cards=None) -> tuple[int, int] | None:
    if cards or _has_green_pills(frame):
        return None
    x1, y1, x2, y2 = BOARD_ROI
    hsv = cv2.cvtColor(frame[y1:y2, x1:x2], cv2.COLOR_BGR2HSV)
    red = hsv_red_mask(hsv, min_sat=150, min_val=150)
    if int(cv2.countNonZero(red)) < 4000:
        return None
    merged = cv2.dilate(red, np.ones((15, 15), np.uint8), iterations=1)
    count, _, stats, _ = cv2.connectedComponentsWithStats(merged)
    best = None
    for idx in range(1, count):
        left, top, width, height, _ = stats[idx]
        if not (100 <= width <= 280 and 100 <= height <= 300):
            continue
        raw_area = int(cv2.countNonZero(red[top:top + height, left:left + width]))
        if raw_area < 4000:
            continue
        if best is None or raw_area > best[0]:
            cx = x1 + int(left + width // 2)
            cy = y1 + int(top + height // 2)
            best = (raw_area, (cx, cy))
    return best[1] if best is not None else None


def _detect_cards(frame, *, target_tasks=None, include_points=True, catalog=None):
    specs = load_clan_games_catalog() if catalog is None else catalog
    target_set = set(specs) if target_tasks is None else set(target_tasks)

    templates = []
    for spec in specs.values():
        for icon_path in (spec.icon_paths or (spec.icon_path,)):
            try:
                templates.append((spec, load_template(icon_path, color=True)))
            except FileNotFoundError:
                continue

    cards = []
    for pill in detect_pill_boxes(frame, require_icon_room=True):
        px1, py1, px2, py2 = pill
        icon_roi = pill_icon_roi(pill)
        if icon_roi is None:
            continue
        best_spec = None
        best_score = 0.0
        for spec, tpl in templates:
            hit = match_template(
                frame, tpl, roi=icon_roi, threshold=spec.threshold,
                scales=(1.0,), mode='color', early_stop=0.97, name=spec.id,
            )
            if hit is not None and hit.score > best_score:
                best_spec = spec
                best_score = hit.score
        points = None
        if include_points:
            points = read_int(frame[py1 + 3:py2 - 3, px1 + 10:px2 - 36], mode='auto', min_value=50, max_value=5000)
        task_id = best_spec.id if best_spec is not None else None
        cards.append({
            'pill': (px1, py1, px2, py2),
            'icon_roi': icon_roi,
            'target': ((px1 + px2) // 2, py1 - 70),
            'task_id': task_id,
            'label': best_spec.label if best_spec is not None else None,
            'match_score': round(best_score, 4),
            'matched': bool(task_id is not None and task_id in target_set),
            'points': points,
        })
    cards.sort(key=lambda item: (item['pill'][1] // 80, item['pill'][0]))
    return cards


def detect_clan_games(frame, *, target_tasks=None, include_cards=True, include_points=True,
                      include_score=True, include_entrance=True, catalog=None):
    if frame is None or frame.shape != (900, 1600, 3):
        return {'state': 'UNKNOWN'}

    confirm = _detect_confirm_abandon(frame)
    if confirm is not None:
        return confirm

    close = red_close_button(frame, *CLOSE_POS)
    if close and has_text(frame[40:150, 180:430], '部落竞赛', exact=False):
        score, max_score = read_clan_games_score(frame) if include_score else (None, None)
        base = {'close': close, 'score': score, 'max_score': max_score}

        start_btn = _find_action_button(frame, 'start')
        if start_btn is not None:
            _, title = _find_popup_header(frame)
            return {**base, 'state': 'DETAIL_START', 'start': start_btn, 'title': title}

        abandon_btn = _find_action_button(frame, 'abandon')
        if abandon_btn is not None:
            _, title = _find_popup_header(frame)
            return {**base, 'state': 'DETAIL_ABANDON', 'abandon': abandon_btn, 'title': title}

        if _is_cooldown_dialog(frame):
            return {**base, 'state': 'COOLDOWN'}

        header_bbox, title = _find_popup_header(frame)
        if header_bbox is not None:
            return {**base, 'state': 'DETAIL_BLOCKED', 'title': title}

        if not _is_challenge_tab_active(frame):
            return {**base, 'state': 'TABS', 'target': CHALLENGE_TAB_POS}

        cards = _detect_cards(
            frame, target_tasks=target_tasks, include_points=include_points, catalog=catalog,
        ) if include_cards else []
        has_idle_cards = bool(cards) if include_cards else _has_green_pills(frame)
        failed_card = None if has_idle_cards else _find_failed_card(frame, cards)
        active_card = None if (has_idle_cards or failed_card is not None) else _find_active_card(frame, cards)
        if has_idle_cards:
            board_state = 'IDLE'
        elif failed_card is not None:
            board_state = 'FAILED_TASK'
        elif active_card is not None:
            board_state = 'ACTIVE_TASK'
        else:
            board_state = 'UNKNOWN'
        return {
            **base,
            'state': 'BOARD',
            'board_state': board_state,
            'cards': cards,
            'has_active_task': active_card is not None,
            'active_card': active_card,
            'has_failed_task': failed_card is not None,
            'failed_card': failed_card,
        }

    if is_home(frame):
        return {'state': 'HOME', 'target': find_entrance(frame) if include_entrance else None}

    return {'state': 'UNKNOWN'}
