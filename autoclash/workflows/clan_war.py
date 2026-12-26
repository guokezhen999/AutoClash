"""Clan War automated attack workflow (up to 2 specified enemy indices with directional deployment)."""

import logging
import random
import time

import numpy as np

from autoclash.device.jitter import sleep_jitter
from autoclash.vision.army_catalog import DEFAULT_DEPLOYABLE_SPELLS
from autoclash.vision.battle import (
    MissingDeploymentArea,
    UnitType,
    battle_cards,
    card_count,
    card_faded,
    match_card,
    unit_deployed,
)
from autoclash.vision.battle_end import CONFIRM_END_POS, END_BATTLE_POS, destruction_percent
from autoclash.vision.clan_war import (
    CLAN_WAR_DIRECTIONS,
    SWIPE_VECTOR,
    WAR_CARD_DISMISS_POS,
    WAR_RESULT_MAP_POS,
    WAR_RETURN_HOME_POS,
    battle_star_count,
    clan_war_deployment_mask,
    clan_war_entrance,
    detect_clan_war,
    directional_deployment_region,
    has_one_star,
    war_totem_points,
)
from autoclash.vision.disconnect import detect_disconnect
from autoclash.vision.hud_ocr import is_home
from autoclash.workflows._common import (
    CONFIRM_JITTER,
    END_JITTER,
    RETURN_JITTER,
    grayscale_view,
    poll_state,
    views_stable,
    wait_state,
)
from autoclash.workflows.interrupt import ReconnectedToHome, handle_interrupt
from autoclash.workflows.launcher import wait_home


logger = logging.getLogger(__name__)

BATTLE_TIMEOUT = 210
STALL_SECONDS = 25
MAX_AREA_TAPS = 5
MAX_REGION_PROBES = 2
PROBE_TAPS = 2
CHECK_INTERVAL_TAPS = 8
MAX_INDEX_STEPS = 55
DEPLOYABLE_SPELLS = DEFAULT_DEPLOYABLE_SPELLS
CARD_JITTER = (11, 14)
SPELL_JITTER = (8, 8)
BUTTON_JITTER = (18, 10)
ARROW_JITTER = (8, 12)
DISMISS_JITTER = (30, 30)

# Fallback tap points on the enemy war map when no base number OCR hits are visible.
_FALLBACK_BASE_TAPS = (
    (590, 390),
    (990, 440),
    (1150, 640),
    (950, 720),
    (760, 520),
)


def normalize_clan_war_targets(targets):
    """Validate and normalize 1–2 Clan War targets: [{'index': int, 'direction': str}, ...]."""
    if not isinstance(targets, (list, tuple)) or not (1 <= len(targets) <= 2):
        raise ValueError('请指定 1~2 个部落战进攻目标')
    normalized = []
    seen = set()
    for item in targets:
        if not isinstance(item, dict):
            raise ValueError('部落战目标格式无效')
        index = item.get('index')
        direction = item.get('direction')
        if type(index) is not int or not (1 <= index <= 50):
            raise ValueError('对方序号需为 1~50 的整数')
        if direction not in CLAN_WAR_DIRECTIONS:
            raise ValueError(f'下兵位置需为 {"/".join(CLAN_WAR_DIRECTIONS)} 之一')
        if index in seen:
            raise ValueError(f'部落战目标序号重复：{index}')
        seen.add(index)
        normalized.append({'index': index, 'direction': direction})
    return normalized


def _detect_with_bases(frame, active_states):
    scan = 'WAR_MAP' in active_states
    return detect_clan_war(frame, scan_bases=scan)


def _check_battle_interrupt(frame, *, deployed=False):
    if detect_disconnect(frame) is not None:
        raise ReconnectedToHome('部落战战斗过程中检测到掉线弹窗')
    if is_home(frame):
        raise ReconnectedToHome('部落战战斗过程中已回到家乡')


def _has_progress(before, after, unmatched=()):
    unmatched = set(unmatched)
    after_map = {name: count for name, _, count in after}
    for name, _, count in before:
        if name in unmatched:
            continue
        if name not in after_map or after_map[name] < count:
            return True
    return False


def _prepare_war_field(device, direction, rng, record):
    """Zoom out (same as home battle) and swipe opposite to `direction` to expose the deploy edge."""
    previous = None
    frame = None
    for attempt in range(1, 5):
        logger.info('缩小部落战地图 %d/4', attempt)
        device.pinch(
            800, 419, 500, 47, 450,
            center_jitter=(24, 18), radius_jitter=16, duration_jitter=50, rng=rng,
        )
        sleep_jitter(0.7, 0.15, rng=rng)
        frame = device.screenshot()
        if record:
            record({'state': 'ZOOM', 'attempt': attempt}, frame)
        _check_battle_interrupt(frame)
        screen = detect_clan_war(frame)
        if screen['state'] != 'BATTLE':
            return frame
        view = grayscale_view(frame, (300, 150, 1300, 650), (400, 200))
        if view.std() < 12:
            raise ValueError('部落战战场画面缺少可辨识细节')
        if previous is not None and views_stable(previous, view, pixel_diff=15, ratio=0.9):
            break
        previous = view
    else:
        _check_battle_interrupt(frame)
        raise ValueError('无法确认部落战缩放已稳定')

    sx, sy = SWIPE_VECTOR[direction]
    if sx != 0 and sy != 0:
        dist_x = rng.randint(175, 225)
        dist_y = rng.randint(135, 175)
        start_x = 800 - sx * 120
        start_y = 419 - sy * 90
        end_x = start_x + sx * dist_x
        end_y = start_y + sy * dist_y
    else:
        dist = rng.randint(190, 250)
        start_x = 800 - sx * 130
        start_y = 419 - sy * 100
        end_x = start_x + sx * dist
        end_y = start_y + sy * dist

    logger.info('下兵位置 %s，向反方向滑动 (%d, %d) -> (%d, %d)',
                direction, start_x, start_y, end_x, end_y)
    device.swipe(
        start_x, start_y, end_x, end_y, 440,
        start_jitter=(24, 18), end_jitter=(14, 14), duration_jitter=60, rng=rng,
    )
    sleep_jitter(0.75, 0.15, rng=rng)
    frame = device.screenshot()
    if record:
        record({'state': 'AFTER_SWIPE', 'direction': direction}, frame)
    _check_battle_interrupt(frame)
    return frame


def _end_battle_now(device, record, *, frame=None):
    """Click 结束战斗 -> 确定 -> 战争地图 and return to the war map."""
    if frame is None:
        frame = device.screenshot()
    screen = detect_clan_war(frame)
    if screen['state'] == 'BATTLE':
        point = device.tap(*END_BATTLE_POS, jitter=END_JITTER)
        logger.info('点击结束战斗：%s', point)
        if record:
            record({'state': 'END_BATTLE', 'point': point}, frame)
        frame, screen = wait_state(
            device, ('CONFIRM_END', 'WAR_RESULT', 'WAR_BASE_CARD', 'WAR_MAP'),
            lambda img, _states: detect_clan_war(img),
            timeout=15, interval=(0.35, 0.08), record=record, error_prefix='等待结束战斗确认',
        )
    if screen['state'] == 'CONFIRM_END':
        point = device.tap(*CONFIRM_END_POS, jitter=CONFIRM_JITTER)
        logger.info('确认结束战斗：%s', point)
        if record:
            record({'state': 'CONFIRM_END', 'point': point}, frame)
        frame, screen = wait_state(
            device, ('WAR_RESULT', 'WAR_BASE_CARD', 'WAR_MAP'),
            lambda img, _states: detect_clan_war(img),
            timeout=20, interval=(0.4, 0.1), record=record, error_prefix='等待战斗结算页',
        )
    if screen['state'] == 'WAR_RESULT':
        point = device.tap(*screen['war_map'], jitter=RETURN_JITTER)
        logger.info('点击战争地图返回：%s', point)
        if record:
            record({'state': 'WAR_RESULT', 'point': point}, frame)
        frame, screen = wait_state(
            device, ('WAR_BASE_CARD', 'WAR_MAP'),
            lambda img, _states: detect_clan_war(img),
            timeout=25, interval=(0.45, 0.1), record=record, error_prefix='等待返回战争地图',
        )
    return frame, screen


def _activate_war_heroes(device, cards, rng, record, *, frame=None, allowed_units=None):
    heroes = [
        name for name, card in cards.items()
        if card.kind == UnitType.HERO and not card.gray
        and (allowed_units is None or name in allowed_units)
    ]
    if not heroes:
        return False, frame
    rng.shuffle(heroes)
    for name in heroes:
        wait_until = time.monotonic() + max(1.5, rng.uniform(3.5, 6.5))
        while time.monotonic() < wait_until:
            sleep_jitter(0.8, 0.15, rng=rng)
            frame = device.screenshot()
            _check_battle_interrupt(frame, deployed=True)
            screen = detect_clan_war(frame)
            if screen['state'] != 'BATTLE':
                return True, frame
            if has_one_star(frame):
                logger.info('等待英雄技能期间已获得 1 星，立即结束战斗')
                return True, frame
        if card_faded(frame, cards[name]):
            logger.info('%s头像已变灰，跳过技能', name)
            continue
        point = device.tap(*cards[name].center, jitter=CARD_JITTER, rng=rng)
        logger.info('点击%s技能：%s', name, point)
        if record:
            record({'state': 'HERO_SKILL', 'unit': name, 'point': point}, frame)
    return False, frame


def _finish_war_deployment(device, frame, cards, templates, rng, record, area_frame=None, mask=None, *,
                           allowed_units=None):
    _check_battle_interrupt(frame, deployed=True)
    if detect_clan_war(frame)['state'] != 'BATTLE' or has_one_star(frame):
        return True, frame
    allowed_spells = DEPLOYABLE_SPELLS if allowed_units is None else allowed_units
    spells = [
        name for name, card in cards.items()
        if card.kind == UnitType.SPELL and not card.gray and name in allowed_spells
    ]
    for name in spells:
        _check_battle_interrupt(frame, deployed=True)
        if detect_clan_war(frame)['state'] != 'BATTLE' or has_one_star(frame):
            return True, frame
        try:
            card = match_card(frame, name, templates[name])
            count = card_count(frame, card)
            if count and mask is None:
                area_frame = frame
                mask = clan_war_deployment_mask(frame)
            points = war_totem_points(area_frame, mask, count) if count else []
        except ValueError as error:
            logger.info('跳过%s：%s', name, error)
            points = []
        if not points:
            continue
        device.tap(*card.center, jitter=CARD_JITTER, rng=rng)
        sleep_jitter(0.36, 0.14, rng=rng)
        for index, point in enumerate(points, 1):
            current = device.screenshot()
            _check_battle_interrupt(current, deployed=True)
            if detect_clan_war(current)['state'] != 'BATTLE':
                return True, current
            if has_one_star(current):
                logger.info('施放法术期间已获得 1 星，立即结束战斗')
                return True, current
            if card_faded(current, card):
                break
            tapped = device.tap(*point, jitter=SPELL_JITTER, rng=rng)
            logger.info('施放%s %d/%d：%s', name, index, count, tapped)
            sleep_jitter(0.22, 0.10, rng=rng)
        frame = device.screenshot()
        if record:
            record({'state': 'AFTER_SPELL', 'unit': name, 'points': points}, frame)
    return _activate_war_heroes(device, cards, rng, record, frame=frame, allowed_units=allowed_units)


def _deploy_war_army(device, frame, direction, templates, rng, record, *, deploy_units=None):
    """Zoom, swipe opposite to `direction`, detect war deployment mask, deploy into that direction."""
    frame = _prepare_war_field(device, direction, rng, record)
    if detect_clan_war(frame)['state'] != 'BATTLE':
        return frame
    cards = battle_cards(frame, templates)
    allowed = None if deploy_units is None else frozenset(deploy_units)
    troops = [n for n, c in cards.items() if c.kind == UnitType.TROOP and (allowed is None or n in allowed)]
    heroes = [n for n, c in cards.items() if c.kind == UnitType.HERO and (allowed is None or n in allowed)]
    machines = [n for n, c in cards.items() if c.kind == UnitType.SIEGE and (allowed is None or n in allowed)]
    rng.shuffle(heroes)
    order = troops + heroes + machines
    if not order:
        raise ValueError('部落战未识别到可部署的兵种、英雄或攻城机器')

    pending = [(n, cards[n], card_count(frame, cards[n])) for n in order if not cards[n].gray]
    if not pending:
        return frame
    deployed = set(order) - {n for n, _, _ in pending}
    any_deployed = bool(deployed)
    selected_unit = pending[0][0]
    device.tap(*pending[0][1].center, jitter=CARD_JITTER, rng=rng)

    area_tap = None
    for attempt in range(MAX_AREA_TAPS + 1):
        try:
            mask = clan_war_deployment_mask(frame)
            region = directional_deployment_region(mask, direction, rng=rng)
            area_frame = frame
            break
        except MissingDeploymentArea:
            if area_tap is not None:
                _check_battle_interrupt(frame, deployed=any_deployed)
                if detect_clan_war(frame)['state'] != 'BATTLE':
                    return frame
            if attempt >= MAX_AREA_TAPS:
                if record:
                    record({'state': 'MISSING_AREA', 'direction': direction, 'attempts': MAX_AREA_TAPS}, frame)
                raise MissingDeploymentArea(f'点击地图 {MAX_AREA_TAPS} 次后仍未检测到部落战可部署区域')
            area_tap = (rng.randint(562, 1038), rng.randint(262, 531))
            logger.info('点击部落战地图触发部署区域显示 %d/%d：%s', attempt + 1, MAX_AREA_TAPS, area_tap)
            device.tap(*area_tap)
            sleep_jitter(0.22, 0.06, rng=rng)
            frame = device.screenshot()
            if record:
                record({'state': 'AREA_TAP', 'attempt': attempt + 1, 'point': area_tap}, frame)
            _check_battle_interrupt(frame, deployed=any_deployed)
            if detect_clan_war(frame)['state'] != 'BATTLE':
                return frame

    def _pending_units(current_frame):
        pending_list = []
        unmatched = set()
        for name in order:
            if name in deployed:
                continue
            if cards[name].kind.single and unit_deployed(current_frame, cards[name]):
                deployed.add(name)
                continue
            try:
                card = match_card(current_frame, name, templates[name])
            except ValueError:
                _check_battle_interrupt(current_frame, deployed=any_deployed)
                unmatched.add(name)
                deployed.add(name)
                continue
            if unit_deployed(current_frame, card):
                deployed.add(name)
                continue
            pending_list.append((name, card, card_count(current_frame, card)))
        return pending_list, unmatched

    if area_tap is not None:
        if has_one_star(frame):
            return frame
        before = list(pending)
        pending, unmatched = _pending_units(frame)
        if _has_progress(before, pending, unmatched):
            any_deployed = True

    remaining_mask = mask.copy()
    if pending:
        probe_succeeded = False
        for probe_index in range(1, MAX_REGION_PROBES + 1):
            if not pending:
                break
            if probe_index > 1:
                remaining_mask[region > 0] = 0
                try:
                    region = directional_deployment_region(remaining_mask, direction, rng=rng)
                except MissingDeploymentArea:
                    break
            rows, columns = np.nonzero(region)
            probe_name, probe_card, probe_count = pending[0]
            before_pending = list(pending)
            if probe_index > 1 or selected_unit != probe_name:
                device.tap(*probe_card.center, jitter=CARD_JITTER, rng=rng)
                sleep_jitter(0.36, 0.14, rng=rng)
                selected_unit = probe_name
            elif area_tap is None:
                sleep_jitter(0.36, 0.14, rng=rng)
            logger.info('探测部落战 %s 下兵区域 %d/%d：%s（候选像素 %d）',
                        direction, probe_index, MAX_REGION_PROBES, probe_name, len(rows))
            for tap_index in range(PROBE_TAPS):
                choice = rng.randrange(len(rows))
                device.tap(int(columns[choice]), int(rows[choice]))
                if tap_index + 1 < PROBE_TAPS:
                    sleep_jitter(0.22, 0.10, rng=rng)
            sleep_jitter(0.45, 0.12, rng=rng)
            frame = device.screenshot()
            if record:
                record({'state': 'AREA_PROBE', 'direction': direction, 'attempt': probe_index,
                        'unit': probe_name}, frame)
            _check_battle_interrupt(frame, deployed=any_deployed)
            if detect_clan_war(frame)['state'] != 'BATTLE' or has_one_star(frame):
                return frame
            pending, unmatched = _pending_units(frame)
            if _has_progress(before_pending, pending, unmatched) or (
                not probe_card.kind.single and probe_count == 1 and destruction_percent(frame) is not None
            ):
                probe_succeeded = True
                any_deployed = True
                break
            logger.info('探测区域 %d/%d 未下出%s，尝试微调选区', probe_index, MAX_REGION_PROBES, probe_name)
        if not probe_succeeded and not any_deployed:
            raise MissingDeploymentArea(f'探测 {direction} 方向 {MAX_REGION_PROBES} 处区域后仍未成功下出任何兵种')

    rows, columns = np.nonzero(region)
    logger.info('选定部落战 %s 方向下兵区域（%d 像素），下兵顺序：%s',
                direction, len(rows), ' -> '.join(order))

    stagnant_rounds = 0
    for round_index in range(1, 6):
        if round_index > 1:
            selected_unit = None
            previous_pending = list(pending)
            pending, unmatched = _pending_units(frame)
            if not _has_progress(previous_pending, pending, unmatched):
                stagnant_rounds += 1
                if not any_deployed:
                    raise MissingDeploymentArea('整轮放置未下出任何兵种')
                if stagnant_rounds >= 2:
                    break
                remaining_mask[region > 0] = 0
                try:
                    region = directional_deployment_region(remaining_mask, direction, rng=rng)
                    rows, columns = np.nonzero(region)
                except MissingDeploymentArea:
                    break
            else:
                any_deployed = True
                stagnant_rounds = 0
        if not pending:
            logger.info('全部兵种、英雄与攻城机器已放置完成')
            break
        for unit_index, (name, card, count) in enumerate(pending):
            if unit_index > 0:
                sleep_jitter(0.4, 0.15, rng=rng)
                current = device.screenshot()
                _check_battle_interrupt(current, deployed=any_deployed)
                if detect_clan_war(current)['state'] != 'BATTLE':
                    return current
                if has_one_star(current):
                    logger.info('下兵过程中已获得 1 星，提前结束部署')
                    return current
            if selected_unit != name:
                device.tap(*card.center, jitter=CARD_JITTER, rng=rng)
                sleep_jitter(0.36, 0.14, rng=rng)
                selected_unit = name
            for attempt in range(1, count + 1):
                choice = rng.randrange(len(rows))
                device.tap(int(columns[choice]), int(rows[choice]))
                if attempt < count:
                    sleep_jitter(0.22, 0.10, rng=rng)
                    if attempt % CHECK_INTERVAL_TAPS == 0:
                        current = device.screenshot()
                        _check_battle_interrupt(current, deployed=any_deployed)
                        if detect_clan_war(current)['state'] != 'BATTLE' or has_one_star(current):
                            return current
                        if card_faded(current, card):
                            break
        sleep_jitter(0.55, 0.15, rng=rng)
        frame = device.screenshot()
        _check_battle_interrupt(frame, deployed=any_deployed)
        if detect_clan_war(frame)['state'] != 'BATTLE' or has_one_star(frame):
            return frame
        if record:
            record({'state': 'AFTER_ROUND', 'round': round_index, 'direction': direction}, frame)

    _, frame = _finish_war_deployment(
        device, frame, cards, templates, rng, record, area_frame, mask, allowed_units=allowed,
    )
    return frame


def _wait_one_star_and_exit(device, record, frame=None):
    """Wait until 1 star appears (or battle stalls/ends), then end battle and return to war map."""
    deadline = time.monotonic() + BATTLE_TIMEOUT
    previous = None
    unchanged_since = None
    samples = 0

    while time.monotonic() < deadline:
        if frame is None:
            frame = device.screenshot()
        _check_battle_interrupt(frame, deployed=True)
        screen = detect_clan_war(frame)
        if screen['state'] in ('CONFIRM_END', 'WAR_RESULT', 'WAR_BASE_CARD', 'WAR_MAP'):
            return _end_battle_now(device, record, frame=frame)
        if screen['state'] == 'BATTLE':
            stars = battle_star_count(frame)
            pct = destruction_percent(frame)
            if stars is not None and stars >= 1:
                logger.info('检测到已获得 %d 星（摧毁率 %s%%），立即结束战斗',
                            stars, pct if pct is not None else '?')
                if record:
                    record({'state': 'ONE_STAR', 'stars': stars, 'percent': pct}, frame)
                return _end_battle_now(device, record, frame=frame)
            if pct is not None:
                if pct != previous:
                    previous = pct
                    unchanged_since = time.monotonic()
                    samples = 1
                    logger.info('当前摧毁率 %d%%，等待 1 星', pct)
                else:
                    samples += 1
                    if samples >= 3 and time.monotonic() - unchanged_since >= STALL_SECONDS:
                        logger.info('摧毁率 %d%% 持续 %d 秒未变化，结束战斗', pct, STALL_SECONDS)
                        return _end_battle_now(device, record, frame=frame)
        frame = None
        sleep_jitter(1.0, 0.2)
    raise ValueError('等待部落战 1 星或结算超时')


def _dismiss_base_card(device, frame, screen, record):
    """Tap empty ground on the war map to close the open base info popup."""
    for attempt in range(1, 5):
        if screen['state'] == 'WAR_MAP':
            return frame, screen
        point = device.tap(*screen.get('dismiss', WAR_CARD_DISMISS_POS), jitter=DISMISS_JITTER)
        logger.info('点击战争地图空地关闭查看窗口 (%d/4)：%s', attempt, point)
        if record:
            record({'state': 'DISMISS_CARD', 'point': point}, frame)
        matched, frame, screen = poll_state(
            device, ('WAR_MAP', 'WAR_BASE_CARD'), _detect_with_bases,
            timeout=3.5, interval=(0.35, 0.08), sleep_first=True,
        )
        if matched and screen['state'] == 'WAR_MAP':
            return frame, screen
    raise ValueError('点击战争地图空地后未能关闭基地查看窗口')


def _open_any_base_card(device, frame, screen, target_index, record):
    """Open the base detail card (directly tapping target_index if visible, otherwise any visible base)."""
    bases = screen.get('bases') or {}
    if target_index in bases:
        tap_pos = bases[target_index]
        logger.info('战争地图直接识别到 %d 号基地，点击：%s', target_index, tap_pos)
        device.tap(*tap_pos, jitter=BUTTON_JITTER)
        matched, next_frame, next_screen = poll_state(
            device, 'WAR_BASE_CARD', lambda img, _s: detect_clan_war(img),
            timeout=5.0, interval=(0.35, 0.08), sleep_first=True, record=record,
        )
        if matched:
            return next_frame, next_screen

    candidates = [pos for _, pos in sorted(bases.items())] + list(_FALLBACK_BASE_TAPS)
    for tap_pos in candidates:
        logger.info('点击基地打开查看窗口：%s', tap_pos)
        device.tap(*tap_pos, jitter=BUTTON_JITTER)
        matched, next_frame, next_screen = poll_state(
            device, 'WAR_BASE_CARD', lambda img, _s: detect_clan_war(img),
            timeout=3.5, interval=(0.35, 0.08), sleep_first=True,
        )
        if matched:
            if record:
                record(next_screen, next_frame)
            return next_frame, next_screen
    raise ValueError('在战争地图上未能点开任何敌方基地卡片')


def _select_target_base(device, frame, screen, target_index, record):
    """Navigate on the enemy war map until WAR_BASE_CARD shows `target_index`."""
    if screen['state'] == 'WAR_MAP':
        frame, screen = _open_any_base_card(device, frame, screen, target_index, record)

    stalled = 0
    for _ in range(MAX_INDEX_STEPS):
        current = screen.get('target_index')
        if current == target_index:
            logger.info('已定位到敌方 %d 号基地（可进攻：%s）', target_index, screen.get('attack_enabled'))
            return frame, screen
        if current is None:
            stalled += 1
            if stalled >= 4:
                raise ValueError(f'无法识别当前基地卡片序号，未能定位 {target_index} 号')
            sleep_jitter(0.4, 0.1)
            frame = device.screenshot()
            screen = detect_clan_war(frame)
            if screen['state'] != 'WAR_BASE_CARD':
                raise ValueError(f'定位 {target_index} 号基地时卡片意外关闭')
            continue

        stalled = 0
        if target_index > current:
            arrow = screen.get('right_arrow')
            step_label = '下一个'
        else:
            arrow = screen.get('left_arrow')
            step_label = '上一个'
        if arrow is None:
            raise ValueError(f'当前在 {current} 号基地，无法继续切换到 {target_index} 号（可能超出对战人数）')
        logger.info('当前 %d 号，目标 %d 号，点击%s箭头：%s', current, target_index, step_label, arrow)
        device.tap(*arrow, jitter=ARROW_JITTER)
        sleep_jitter(0.45, 0.10)
        frame = device.screenshot()
        screen = detect_clan_war(frame)
        if screen['state'] != 'WAR_BASE_CARD':
            frame, screen = wait_state(
                device, 'WAR_BASE_CARD', lambda img, _s: detect_clan_war(img),
                timeout=5.0, interval=(0.3, 0.08), error_prefix='等待基地卡片切换',
            )
    raise ValueError(f'切换 {MAX_INDEX_STEPS} 次后仍未定位到敌方 {target_index} 号基地')


def _enter_war_battle(device, frame, screen, record):
    """Click 进攻！ on WAR_BASE_CARD -> optional CONFIRM_DESTROYED -> ARMY_SCREEN -> CONFIRM_ATTACK -> BATTLE."""
    point = device.tap(*screen['attack'], jitter=BUTTON_JITTER)
    logger.info('点击基地卡片「进攻！」：%s', point)
    if record:
        record({'state': 'TAP_CARD_ATTACK', 'point': point}, frame)

    frame, screen = wait_state(
        device, ('CONFIRM_DESTROYED', 'ARMY_SCREEN', 'CONFIRM_ATTACK', 'BATTLE'),
        lambda img, _s: detect_clan_war(img),
        timeout=12.0, interval=(0.35, 0.08), record=record, error_prefix='等待军队确认页',
    )
    if screen['state'] == 'CONFIRM_DESTROYED':
        point = device.tap(*screen['confirm'], jitter=CONFIRM_JITTER)
        logger.info('该基地已被摧毁，点击「确定」继续进攻：%s', point)
        if record:
            record({'state': 'TAP_CONFIRM_DESTROYED', 'point': point}, frame)
        frame, screen = wait_state(
            device, ('ARMY_SCREEN', 'CONFIRM_ATTACK', 'BATTLE'),
            lambda img, _s: detect_clan_war(img),
            timeout=12.0, interval=(0.35, 0.08), record=record, error_prefix='等待部落对战军队页',
        )
    if screen['state'] == 'ARMY_SCREEN':
        point = device.tap(*screen['attack'], jitter=BUTTON_JITTER)
        logger.info('点击军队确认页「进攻！」：%s', point)
        if record:
            record({'state': 'TAP_ARMY_ATTACK', 'point': point}, frame)
        frame, screen = wait_state(
            device, ('CONFIRM_ATTACK', 'BATTLE'),
            lambda img, _s: detect_clan_war(img),
            timeout=12.0, interval=(0.35, 0.08), record=record, error_prefix='等待最终确认进攻弹窗',
        )
    if screen['state'] == 'CONFIRM_ATTACK':
        point = device.tap(*screen['confirm'], jitter=CONFIRM_JITTER)
        logger.info('点击确认进攻弹窗「进攻！」：%s', point)
        if record:
            record({'state': 'TAP_CONFIRM_ATTACK', 'point': point}, frame)
        frame, screen = wait_state(
            device, 'BATTLE', lambda img, _s: detect_clan_war(img),
            timeout=20.0, interval=(0.45, 0.1), record=record, error_prefix='等待进入部落战战场',
        )
    return frame


def _return_to_home(device, frame, screen, record):
    """Dismiss any open card on the war map, tap 回营, and confirm HOME."""
    if screen['state'] == 'WAR_BASE_CARD':
        frame, screen = _dismiss_base_card(device, frame, screen, record)
    if screen['state'] == 'WAR_MAP':
        point = device.tap(*screen.get('return_home', WAR_RETURN_HOME_POS), jitter=RETURN_JITTER)
        logger.info('点击「回营」返回家乡：%s', point)
        if record:
            record({'state': 'WAR_RETURN_HOME', 'point': point}, frame)
    wait_home(device, timeout=30, record=record, zoom_out=True)


def attack_clan_war(device, targets, templates, *, deploy_units=None, rng=None, record=None):
    """Enter Clan War from HOME, attack up to 2 specified enemy targets, exit on 1 star, and return HOME."""
    targets = normalize_clan_war_targets(targets)
    rng = rng if rng is not None else random.SystemRandom()

    frame = wait_home(device, timeout=30, record=record)
    entrance = clan_war_entrance(frame)
    if entrance is None:
        logger.info('家乡左侧未检测到带可进攻次数的部落战入口按钮，跳过')
        return {'status': 'NO_WAR_ENTRANCE', 'completed_attacks': 0, 'attacked_targets': []}

    logger.info('检测到部落战入口（红点数字：%s），点击进入：%s',
                entrance.get('badge') or '?', entrance['target'])
    if record:
        record({'state': 'WAR_ENTRANCE', **entrance}, frame)
    device.tap(*entrance['target'], jitter=BUTTON_JITTER)

    frame, screen = wait_state(
        device, ('WAR_MAP', 'WAR_BASE_CARD'), _detect_with_bases,
        timeout=18.0, interval=(0.45, 0.1), record=record, error_prefix='等待进入部落战地图',
    )
    if screen['state'] == 'WAR_BASE_CARD':
        frame, screen = _dismiss_base_card(device, frame, screen, record)

    if not screen.get('battle_day'):
        logger.info('当前部落战不在战斗日，返回家乡')
        _return_to_home(device, frame, screen, record)
        return {'status': 'NOT_BATTLE_DAY', 'completed_attacks': 0, 'attacked_targets': []}

    if not screen.get('is_enemy_map') and screen.get('switch_enemy'):
        logger.info('当前位于我军地图，切换到敌军地图')
        device.tap(*screen['switch_enemy'], jitter=BUTTON_JITTER)
        frame, screen = wait_state(
            device, 'WAR_MAP', _detect_with_bases,
            timeout=10.0, interval=(0.4, 0.1), sleep_first=True,
            predicate=lambda _img, s: bool(s.get('is_enemy_map')),
            error_prefix='等待切换敌军地图',
        )

    remaining = screen.get('remaining_attacks')
    logger.info('进入敌军战争地图，剩余进攻次数：%s', remaining if remaining is not None else '未知')
    if remaining == 0:
        logger.info('剩余进攻次数为 0，返回家乡')
        _return_to_home(device, frame, screen, record)
        return {'status': 'NO_CHANCES', 'completed_attacks': 0, 'attacked_targets': [], 'remaining_attacks': 0}

    attacked = []
    skipped = []
    for target in targets:
        if remaining is not None and remaining <= 0:
            logger.info('已无剩余进攻次数，停止继续进攻')
            break
        target_index = target['index']
        direction = target['direction']
        logger.info('开始查找敌方 %d 号基地（下兵位置：%s）', target_index, direction)
        frame, screen = _select_target_base(device, frame, screen, target_index, record)
        if not screen.get('attack_enabled'):
            logger.info('敌方 %d 号基地「进攻！」按钮不可用（可能已攻打过），跳过该目标', target_index)
            skipped.append(target_index)
            frame, screen = _dismiss_base_card(device, frame, screen, record)
            remaining = screen.get('remaining_attacks')
            continue

        battle_frame = _enter_war_battle(device, frame, screen, record)
        post_frame = _deploy_war_army(
            device, battle_frame, direction, templates, rng, record, deploy_units=deploy_units,
        )
        frame, screen = _wait_one_star_and_exit(device, record, frame=post_frame)
        attacked.append({'index': target_index, 'direction': direction})

        # Dismiss the viewing window by tapping empty ground on the war map before checking remaining attacks.
        if screen['state'] == 'WAR_BASE_CARD':
            frame, screen = _dismiss_base_card(device, frame, screen, record)
        else:
            frame, screen = wait_state(
                device, 'WAR_MAP', _detect_with_bases,
                timeout=8.0, interval=(0.35, 0.08), error_prefix='等待战争地图稳定',
            )
        remaining = screen.get('remaining_attacks')
        logger.info('完成进攻敌方 %d 号基地，剩余进攻次数：%s',
                    target_index, remaining if remaining is not None else '未知')

    _return_to_home(device, frame, screen, record)
    return {
        'status': 'DONE',
        'completed_attacks': len(attacked),
        'attacked_targets': attacked,
        'skipped_targets': skipped,
        'remaining_attacks': remaining,
    }
