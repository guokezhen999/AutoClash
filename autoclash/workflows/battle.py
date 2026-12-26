"""Prepare the field and deploy the army along one edge."""

import logging
import random
import time

import numpy as np

from autoclash.device.jitter import sleep_jitter
from autoclash.vision.army_catalog import DEFAULT_DEPLOYABLE_SPELLS, match_army_style
from autoclash.vision.battle import (
    MissingDeploymentArea,
    UnitType,
    battle_cards,
    card_count,
    card_faded,
    deployment_mask,
    deployment_region,
    match_card,
    siege_choices,
    siege_menu_open,
    siege_switch,
    totem_points,
    unit_deployed,
)
from autoclash.vision.battle_end import (
    CONFIRM_END_POS,
    END_BATTLE_POS,
    RETURN_HOME_POS,
    destruction_percent,
    event_currency,
    exit_control,
    reward_layout,
)
from autoclash.vision.disconnect import detect_disconnect
from autoclash.vision.hud_ocr import is_home
from autoclash.vision.opponent import inspect_opponent
from autoclash.workflows import reinforcement
from autoclash.workflows._common import (
    CONFIRM_JITTER,
    END_JITTER,
    RETURN_JITTER,
    grayscale_view,
    views_stable,
)
from autoclash.workflows.chest import dismiss_rating
from autoclash.workflows.launcher import wait_home
from autoclash.workflows.reconnect import reconnect


logger = logging.getLogger(__name__)
BATTLE_TIMEOUT = 210
STALL_SECONDS = 20
MAX_AREA_TAPS = 5
MAX_REGION_PROBES = 2
PROBE_TAPS = 2
CHECK_INTERVAL_TAPS = 8
DEPLOYABLE_SPELLS = DEFAULT_DEPLOYABLE_SPELLS
CARD_JITTER = (11, 14)
SPELL_JITTER = (8, 8)
REWARD_JITTER = (18, 12)


class BattleDisconnected(Exception):
    """Raised when a disconnect dialog interrupts battle preparation or deployment."""

    def __init__(self, frame, *, deployed=False):
        super().__init__('战斗过程中检测到掉线弹窗')
        self.frame = frame
        self.deployed = deployed


class BattleReturnedHome(Exception):
    """Raised when the game returns to the home village during battle."""

    def __init__(self, frame, *, deployed=False):
        super().__init__('战斗过程中检测到已回到家乡界面')
        self.frame = frame
        self.deployed = deployed


def _check_disconnect(frame, *, deployed=False):
    if detect_disconnect(frame) is not None:
        raise BattleDisconnected(frame, deployed=deployed)


def _check_home(frame, *, deployed=False):
    if is_home(frame):
        raise BattleReturnedHome(frame, deployed=deployed)


def _assert_still_in_battle(device, frame, record, *, deployed, allow_preview=True,
                            event_rewards=False, rng=None):
    allowed = ('OPPONENT_PREVIEW', 'IN_BATTLE') if allow_preview else ('IN_BATTLE',)
    state = 'UNKNOWN'
    for check in range(2):
        if event_rewards and reward_layout(frame):
            frame = _collect_rewards(device, frame, record)
        _check_home(frame, deployed=deployed)
        if exit_control(frame):
            return False, frame
        _check_disconnect(frame, deployed=deployed)
        state = inspect_opponent(frame)['state']
        if state == 'HOME':
            raise BattleReturnedHome(frame, deployed=deployed)
        if state in allowed:
            return True, frame
        if check == 0:
            sleep_jitter(0.35, 0.08, rng=rng)
            frame = device.screenshot()
    logger.info('无法确认仍在战斗界面（当前状态：%s），停止继续操作', state)
    if not deployed:
        raise ValueError('无法确认战斗界面，停止操作')
    return False, frame


def _has_progress(before, after, unmatched=()):
    unmatched = set(unmatched)
    after_map = {name: count for name, _, count in after}
    for name, _, count in before:
        if name in unmatched:
            continue
        if name not in after_map or after_map[name] < count:
            return True
    return False


def _collect_rewards(device, frame, record):
    selected = set()
    waiting = False
    deadline = time.monotonic() + 12
    while True:
        _check_disconnect(frame, deployed=True)
        layout = reward_layout(frame)
        if not layout:
            return frame
        if time.monotonic() >= deadline:
            if waiting:
                raise ValueError('等待活动奖励弹窗自动关闭超时')
            raise ValueError('选择活动奖励后弹窗未关闭')
        if not waiting and layout not in selected:
            choice = event_currency(frame, layout)
            if choice:
                currency, point = choice
                point = device.tap(*point, jitter=REWARD_JITTER)
                logger.info('选择%s：%s', currency, point)
                selected.add(layout)
                if record:
                    record('BATTLE', dict(state=layout, currency=currency, point=point), frame)
            else:
                logger.info('未识别到活动货币，等待奖励弹窗自动关闭')
                waiting = True
                deadline = time.monotonic() + BATTLE_TIMEOUT
        sleep_jitter(1.0 if waiting else 0.4, 0.1)
        frame = device.screenshot()


def _wait_for_return(device, record, frame=None, *, event_rewards=False):
    deadline = time.monotonic() + BATTLE_TIMEOUT
    previous = None
    unchanged_since = None
    samples = 0
    last_action = None

    def try_reconnect(current_frame):
        if detect_disconnect(current_frame) is None:
            return False
        battle_record = (lambda s, img: record('BATTLE', s, img)) if record else None
        result = reconnect(device, frame=current_frame, record=battle_record)
        if result == 'HOME':
            return True
        if result == 'TIMEOUT':
            raise ValueError('战斗收尾阶段掉线重连超时')
        return False

    while time.monotonic() < deadline:
        if frame is None:
            frame = device.screenshot()
        if event_rewards and reward_layout(frame):
            previous = None
            frame = _collect_rewards(device, frame, record)
        if is_home(frame):
            logger.info('战斗收尾阶段检测到已回到家乡')
            if record:
                record('BATTLE', dict(state='HOME'), frame)
            return
        control = exit_control(frame)
        if control is None and dismiss_rating(device, frame=frame):
            previous = None
            frame = None
            continue
        action = None
        if control == 'RETURN_HOME':
            action = 'RETURN_HOME', RETURN_HOME_POS, RETURN_JITTER
        elif control == 'CONFIRM_END' and last_action != 'CONFIRM_END':
            action = 'CONFIRM_END', CONFIRM_END_POS, CONFIRM_JITTER
        elif last_action is None:
            percent = destruction_percent(frame)
            state = inspect_opponent(frame)['state']
            if state == 'HOME':
                logger.info('战斗收尾阶段检测到已回到家乡')
                if record:
                    record('BATTLE', dict(state='HOME'), frame)
                return
            if percent is None or state != 'IN_BATTLE':
                if try_reconnect(frame):
                    return
                previous = None
            elif percent != previous:
                previous = percent
                unchanged_since = time.monotonic()
                samples = 1
                logger.info('当前摧毁率 %d%%', percent)
            else:
                samples += 1
                if percent < 100 and samples >= 3 and time.monotonic() - unchanged_since >= STALL_SECONDS:
                    logger.info('摧毁率 %d%% 持续 %d 秒未变化，结束战斗', percent, STALL_SECONDS)
                    action = 'END_BATTLE', END_BATTLE_POS, END_JITTER
        elif control is None and try_reconnect(frame):
            return
        if action:
            last_action, point, action_jitter = action
            point = device.tap(*point, jitter=action_jitter)
            logger.info('战斗收尾：%s %s', last_action, point)
            if record:
                record('BATTLE', dict(state=last_action, point=point), frame)
            if last_action == 'RETURN_HOME':
                return
            deadline = time.monotonic() + 30
        frame = None
        if last_action:
            sleep_jitter(0.6, 0.15)
        else:
            sleep_jitter(1.5, 0.3)
    raise ValueError('等待战斗结算或回营按钮超时')


def _prepare_field(device, rng, record):
    previous = None
    for attempt in range(1, 5):
        logger.info('缩小地图 %d/4', attempt)
        device.pinch(
            800, 419, 500, 47, 450,
            center_jitter=(24, 18), radius_jitter=16, duration_jitter=50, rng=rng,
        )
        sleep_jitter(0.7, 0.15, rng=rng)
        frame = device.screenshot()
        if record:
            record('BATTLE', dict(state='ZOOM', attempt=attempt), frame)
        _check_home(frame, deployed=False)
        if exit_control(frame):
            return frame
        _check_disconnect(frame, deployed=False)
        if inspect_opponent(frame)['state'] not in ('OPPONENT_PREVIEW', 'IN_BATTLE'):
            return frame
        view = grayscale_view(frame, (300, 150, 1300, 650), (400, 200))
        if view.std() < 12:
            _check_disconnect(frame, deployed=False)
            raise ValueError('战场画面缺少可辨识细节')
        if previous is not None and views_stable(previous, view, pixel_diff=15, ratio=0.9):
            break
        previous = view
    else:
        _check_home(frame, deployed=False)
        _check_disconnect(frame, deployed=False)
        raise ValueError('无法确认缩放已稳定')
    direction, horizontal, vertical = rng.choice((('右', 1, 0), ('左', -1, 0), ('下', 0, 1), ('上', 0, -1)))
    distance = rng.randint(62, 112)
    logger.info('向%s滑动一次，距离 %d 像素', direction, distance)
    device.swipe(
        800, 419, 800 + horizontal * distance, 419 + vertical * distance, 420,
        start_jitter=(30, 20), end_jitter=(12, 12), duration_jitter=60, rng=rng,
    )
    sleep_jitter(0.75, 0.15, rng=rng)
    frame = device.screenshot()
    if record:
        record('BATTLE', dict(state='AFTER_SWIPE', direction=direction, distance=distance), frame)
    _check_home(frame, deployed=False)
    if exit_control(frame):
        return frame
    after_view = grayscale_view(frame, (300, 150, 1300, 650), (400, 200))
    if views_stable(previous, after_view, pixel_diff=15, ratio=0.85):
        _check_disconnect(frame, deployed=False)
    return frame


def _activate_heroes(device, cards, rng, record, *, event_rewards=False, frame=None, allowed_units=None):
    heroes = [
        name for name, card in cards.items()
        if card.kind == UnitType.HERO and not card.gray
        and (allowed_units is None or name in allowed_units)
    ]
    if not heroes:
        return True
    if frame is not None:
        _check_home(frame, deployed=True)
        if exit_control(frame):
            return False
        if inspect_opponent(frame)['state'] != 'IN_BATTLE':
            _check_disconnect(frame, deployed=True)
            logger.info('无法确认仍在战斗，停止释放技能')
            return False
    rng.shuffle(heroes)
    for name in heroes:
        sleep_jitter(6.0, 3.0, rng=rng)
        frame = device.screenshot()
        if event_rewards:
            frame = _collect_rewards(device, frame, record)
        _check_home(frame, deployed=True)
        if exit_control(frame):
            return False
        if inspect_opponent(frame)['state'] != 'IN_BATTLE':
            _check_disconnect(frame, deployed=True)
            logger.info('无法确认仍在战斗，停止释放技能')
            return False
        if card_faded(frame, cards[name]):
            logger.info('%s头像已变灰，跳过技能', name)
            continue
        point = device.tap(*cards[name].center, jitter=CARD_JITTER, rng=rng)
        logger.info('点击%s技能：%s', name, point)
        if record:
            record('BATTLE', dict(state='HERO_SKILL', unit=name, point=point), frame)
    return True


def _finish_deployment(device, frame, cards, templates, rng, record, area_frame=None, mask=None, *,
                       event_rewards=False, allowed_units=None):
    _check_home(frame, deployed=True)
    if exit_control(frame):
        return False
    allowed_spells = DEPLOYABLE_SPELLS if allowed_units is None else allowed_units
    spells = [
        name for name, card in cards.items()
        if card.kind == UnitType.SPELL and not card.gray and name in allowed_spells
    ]
    for name in spells:
        _check_home(frame, deployed=True)
        if exit_control(frame):
            return False
        try:
            card = match_card(frame, name, templates[name])
            count = card_count(frame, card)
            if count and mask is None:
                area_frame = frame
                mask = deployment_mask(frame)
            points = totem_points(area_frame, mask, count) if count else []
            if len(points) < count:
                logger.info('中心附近仅找到 %d 个可靠落点，剩余%s %d 个', len(points), name, count)
        except ValueError as error:
            logger.info('跳过%s：%s', name, error)
            points = []
        if not points:
            continue
        if inspect_opponent(frame)['state'] != 'IN_BATTLE':
            _check_disconnect(frame, deployed=True)
            return False
        device.tap(*card.center, jitter=CARD_JITTER, rng=rng)
        sleep_jitter(0.36, 0.14, rng=rng)
        for index, point in enumerate(points, 1):
            current = device.screenshot()
            if event_rewards:
                current = _collect_rewards(device, current, record)
            _check_home(current, deployed=True)
            if exit_control(current):
                return False
            if inspect_opponent(current)['state'] != 'IN_BATTLE':
                _check_disconnect(current, deployed=True)
                return False
            if card_faded(current, card):
                logger.info('%s已耗尽，停止施放', name)
                break
            point = device.tap(*point, jitter=SPELL_JITTER, rng=rng)
            logger.info('施放%s %d/%d：%s', name, index, count, point)
            sleep_jitter(0.22, 0.10, rng=rng)
        frame = device.screenshot()
        if record:
            record('BATTLE', dict(state='AFTER_SPELL', unit=name, points=points), frame)
    return _activate_heroes(device, cards, rng, record, event_rewards=event_rewards, frame=frame,
                            allowed_units=allowed_units)


def finish_battle(device, record=None, *, request_reinforcements, donate_reinforcements=False, timeout=45):
    home_record = (lambda s, img: record('HOME', s, img)) if record else None
    frame = wait_home(device, timeout=timeout, record=home_record, zoom_out=True)
    if donate_reinforcements or request_reinforcements:
        chat_record = (lambda s, img: record('REINFORCEMENT', s, img)) if record else None
        reinforcement.handle_reinforcements(device, frame, donate=donate_reinforcements,
                                            request=request_reinforcements, record=chat_record)


def deploy_once(device, frame, templates, *, rng=None, record=None, event_rewards=False,
                restart_after_deploy=False, request_reinforcements=True, donate_reinforcements=False,
                deploy_units=None, army_styles=None, siege_priority=None):
    if frame is None or frame.shape != (900, 1600, 3):
        raise ValueError('需要 1600×900 战斗截图')
    _check_home(frame, deployed=False)
    if not exit_control(frame) and not (event_rewards and reward_layout(frame)):
        rng = rng if rng is not None else random.SystemRandom()
        try:
            still_in_battle = _deploy_army(
                device, frame, templates, rng, record,
                event_rewards=event_rewards, deploy_units=deploy_units, army_styles=army_styles,
                siege_priority=siege_priority,
            )
        except BattleReturnedHome as error:
            if not error.deployed:
                raise
            logger.info('战斗过程中检测到已回到家乡，跳过结算等待直接收尾')
            if record:
                record('BATTLE', dict(state='HOME'), error.frame)
            return finish_battle(device, record, request_reinforcements=request_reinforcements,
                                 donate_reinforcements=donate_reinforcements)
        if restart_after_deploy and still_in_battle:
            logger.info('兵种、法术与英雄技能均已释放，2 秒后关闭游戏，再等 2 秒启动')
            time.sleep(2)
            device.restart_game(start_delay=2)
            return finish_battle(device, record, request_reinforcements=request_reinforcements,
                                 donate_reinforcements=donate_reinforcements, timeout=90)
        frame = None
    _wait_for_return(device, record, frame, event_rewards=event_rewards)
    finish_battle(device, record, request_reinforcements=request_reinforcements,
                  donate_reinforcements=donate_reinforcements)


def _select_siege(device, frame, cards, templates, allowed, rng, record, *, siege_priority=None):
    """Return the refreshed bar after a switch attempt, or None when no tap was needed."""
    wanted = {name for name, template in templates.items()
              if template.kind == UnitType.SIEGE and (allowed is None or name in allowed)}
    if not wanted or any(card.kind == UnitType.SIEGE and unit_deployed(frame, card)
                         for card in cards.values()):
        return None
    switch = siege_switch(frame)
    if not switch:
        return None

    def next_frame():
        sleep_jitter(0.30, 0.06, rng=rng)
        current = device.screenshot()
        _check_home(current)
        _check_disconnect(current)
        return current

    device.tap(*switch, jitter=(4, 3), rng=rng)
    for _ in range(4):
        frame = next_frame()
        if siege_menu_open(frame):
            break
    else:
        logger.info('未检测到更换部队面板，仅使用已确认的当前卡槽')
        return frame, battle_cards(frame, templates)

    choices = siege_choices(frame, templates)
    priority = [name for name in siege_priority or () if name in wanted]
    rank = {name: i for i, name in enumerate(priority)}
    choice = min(
        ((name, card) for name, card in choices if name in wanted),
        key=lambda item: (rank.get(item[0], len(priority)), item[1].center[0]),
        default=None,
    )
    name = choice[0] if choice else None
    if record:
        record('BATTLE', dict(state='SIEGE_MENU', choices=[name for name, _ in choices],
                              priority=priority, selected=name), frame)
    if choice:
        card = choice[1]
        logger.info('攻城机器顺序 %s，选择 %s，面板位置 %s',
                    ' → '.join(priority) or '从左到右', name, card.center)
        device.tap(*card.center, jitter=(7, 8), rng=rng)
    else:
        # Dismiss on the dimmed card bar, never on a potential deployment point.
        logger.info('面板中没有可识别的已选攻城机器，关闭面板')
        device.tap(60, 825, jitter=(5, 5), rng=rng)

    for _ in range(5):
        frame = next_frame()
        if siege_menu_open(frame):
            continue
        if not choice or exit_control(frame):
            break
        try:
            if not match_card(frame, name, templates[name]).gray:
                break
        except ValueError:
            # Wait for the new portrait to settle before scanning the whole bar again.
            continue
    if siege_menu_open(frame):
        raise ValueError('更换部队面板未关闭，停止下兵')
    updated = battle_cards(frame, templates)
    if choice and (name not in updated or updated[name].gray):
        logger.info('切换后未能确认%s，本场跳过攻城机器', name)
        updated = {key: card for key, card in updated.items() if card.kind != UnitType.SIEGE}
    return frame, updated


def _deploy_army(device, frame, templates, rng, record, *, event_rewards=False, deploy_units=None,
                 army_styles=None, siege_priority=None):
    rng = rng if rng is not None else random.SystemRandom()
    frame = _prepare_field(device, rng, record)
    _check_home(frame, deployed=False)
    if exit_control(frame):
        return False
    in_battle_now, frame = _assert_still_in_battle(
        device, frame, record, deployed=False, allow_preview=True,
        event_rewards=event_rewards, rng=rng,
    )
    if not in_battle_now:
        return False
    cards = battle_cards(frame, templates)
    detected = [name for name, card in cards.items() if card.kind == UnitType.TROOP]
    style = match_army_style(army_styles, detected)
    if style:
        deploy_units = style['deploy_units']
        siege_priority = style.get('siege_priority')
    allowed = None if deploy_units is None else frozenset(deploy_units)
    style_name = style['name'] if style else '默认方案'
    logger.info('检测到兵种 %s，使用流派 %s', '、'.join(detected) or '无', style_name)
    if record:
        record('BATTLE', dict(state='ARMY_STYLE', style=style_name, troops=detected,
                              deploy_units=sorted(allowed) if allowed is not None else None), frame)

    refreshed = _select_siege(device, frame, cards, templates, allowed, rng, record,
                              siege_priority=siege_priority)
    if refreshed is not None:
        frame, cards = refreshed
        in_battle_now, frame = _assert_still_in_battle(
            device, frame, record, deployed=False, event_rewards=event_rewards, rng=rng,
        )
        if not in_battle_now:
            return False
    state = inspect_opponent(frame)['state']

    def selected(kind):
        return [name for name, card in cards.items()
                if card.kind == kind and (allowed is None or name in allowed)]

    troops = selected(UnitType.TROOP)
    heroes = selected(UnitType.HERO)
    machines = selected(UnitType.SIEGE)[:1]
    rng.shuffle(heroes)
    order = troops + heroes + machines
    if not order:
        if allowed is not None:
            raise ValueError('未识别到已勾选的可部署兵种、英雄或攻城机器')
        raise ValueError('未识别到可部署的兵种、英雄或攻城机器')
    in_battle = state == 'IN_BATTLE'
    if in_battle and all(unit_deployed(frame, cards[name]) for name in order):
        return _finish_deployment(device, frame, cards, templates, rng, record,
                                  event_rewards=event_rewards, allowed_units=allowed)
    pending = [(name, cards[name], card_count(frame, cards[name])) for name in order
               if not (unit_deployed(frame, cards[name]) if in_battle else cards[name].gray)]
    if not pending:
        return False
    deployed = set(order) - {name for name, _, _ in pending}
    pre_deployed = bool(deployed)
    any_deployed = pre_deployed
    initial_pending = list(pending)
    selected_unit = pending[0][0]
    device.tap(*pending[0][1].center, jitter=CARD_JITTER, rng=rng)
    area_tap = None
    for attempt in range(MAX_AREA_TAPS + 1):
        try:
            mask = deployment_mask(frame)
            region = deployment_region(mask, rng=rng)
            area_frame = frame
            break
        except MissingDeploymentArea:
            if area_tap is not None:
                _check_home(frame, deployed=any_deployed)
                if exit_control(frame):
                    return False
                _check_disconnect(frame, deployed=any_deployed)
                if inspect_opponent(frame)['state'] not in ('OPPONENT_PREVIEW', 'IN_BATTLE'):
                    raise ValueError('无法确认战斗界面，停止点图')
            if attempt >= MAX_AREA_TAPS:
                if record:
                    record('BATTLE', dict(state='MISSING_AREA', attempts=MAX_AREA_TAPS), frame)
                raise MissingDeploymentArea(f'点击地图 {MAX_AREA_TAPS} 次后仍未检测到可部署区域')
            area_tap = (rng.randint(562, 1038), rng.randint(262, 531))
            logger.info('点击地图触发部署区域显示 %d/%d：%s', attempt + 1, MAX_AREA_TAPS, area_tap)
            device.tap(*area_tap)
            sleep_jitter(0.2, 0.05, rng=rng)
            frame = device.screenshot()
            if record:
                record('BATTLE', dict(state='AREA_TAP', attempt=attempt + 1, point=area_tap), frame)
            _check_home(frame, deployed=any_deployed)
            if exit_control(frame):
                return False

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
                _check_home(current_frame, deployed=any_deployed)
                _check_disconnect(current_frame, deployed=any_deployed)
                if record:
                    record('BATTLE', dict(state='UNMATCHED', unit=name), current_frame)
                logger.info('跳过未匹配卡槽：%s', name)
                unmatched.add(name)
                deployed.add(name)
                continue
            if unit_deployed(current_frame, card):
                deployed.add(name)
                continue
            pending_list.append((name, card, card_count(current_frame, card)))
        return pending_list, unmatched

    if area_tap is not None:
        in_battle_now, frame = _assert_still_in_battle(
            device, frame, record, deployed=any_deployed, allow_preview=True,
            event_rewards=event_rewards, rng=rng,
        )
        if not in_battle_now:
            return False
        pending, unmatched = _pending_units(frame)
        if _has_progress(initial_pending, pending, unmatched):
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
                    region = deployment_region(remaining_mask, rng=rng)
                except MissingDeploymentArea:
                    break
            rows, columns = np.nonzero(region)
            probe_name, probe_card, probe_count = pending[0]
            before_state = inspect_opponent(frame)['state']
            before_pending = list(pending)
            if probe_index > 1 or selected_unit != probe_name:
                device.tap(*probe_card.center, jitter=CARD_JITTER, rng=rng)
                sleep_jitter(0.36, 0.14, rng=rng)
                selected_unit = probe_name
            elif area_tap is None:
                sleep_jitter(0.36, 0.14, rng=rng)
            logger.info('探测下兵区域 %d/%d：%s（候选像素 %d）',
                        probe_index, MAX_REGION_PROBES, probe_name, len(rows))
            for tap_index in range(PROBE_TAPS):
                choice = rng.randrange(len(rows))
                point = (int(columns[choice]), int(rows[choice]))
                device.tap(*point)
                if tap_index + 1 < PROBE_TAPS:
                    sleep_jitter(0.22, 0.10, rng=rng)
            sleep_jitter(0.45, 0.12, rng=rng)
            frame = device.screenshot()
            if record:
                record('BATTLE', dict(state='AREA_PROBE', attempt=probe_index, unit=probe_name), frame)
            in_battle_now, frame = _assert_still_in_battle(
                device, frame, record, deployed=any_deployed, allow_preview=True,
                event_rewards=event_rewards, rng=rng,
            )
            if not in_battle_now:
                return False
            after_state = inspect_opponent(frame)['state']
            pending, unmatched = _pending_units(frame)
            progressed = _has_progress(before_pending, pending, unmatched) or (
                not probe_card.kind.single
                and probe_count == 1
                and before_state == 'OPPONENT_PREVIEW'
                and after_state == 'IN_BATTLE'
            )
            if progressed:
                probe_succeeded = True
                any_deployed = True
                if record and area_tap is not None:
                    record('BATTLE', dict(state='AFTER_AREA_TAP', point=area_tap), area_frame)
                break
            logger.info('探测区域 %d/%d 未下出%s，尝试更换区域',
                        probe_index, MAX_REGION_PROBES, probe_name)
        if not probe_succeeded:
            if record:
                record('BATTLE', dict(state='INVALID_AREA', attempts=MAX_REGION_PROBES), frame)
            if pre_deployed:
                logger.info('探测区域未下出剩余单位，继续后续流程')
                return _finish_deployment(device, frame, cards, templates, rng, record, area_frame, mask,
                                          event_rewards=event_rewards, allowed_units=allowed)
            raise MissingDeploymentArea(f'探测 {MAX_REGION_PROBES} 处区域后仍未成功下出任何兵种')

    rows, columns = np.nonzero(region)
    logger.info('选定随机下兵区域，共 %d 个可选像素，下兵顺序：%s', len(rows), ' -> '.join(order))

    stagnant_rounds = 0
    for round_index in range(1, 6):
        if round_index > 1:
            selected_unit = None
            previous_pending = list(pending)
            pending, unmatched = _pending_units(frame)
            if not _has_progress(previous_pending, pending, unmatched):
                _check_home(frame, deployed=any_deployed)
                _check_disconnect(frame, deployed=any_deployed)
                stagnant_rounds += 1
                if not any_deployed:
                    raise MissingDeploymentArea('整轮放置未下出任何兵种，判定可部署区域无效')
                if stagnant_rounds >= 2:
                    logger.info('连续 %d 轮未下出新单位，停止继续放置', stagnant_rounds)
                    break
                remaining_mask[region > 0] = 0
                try:
                    region = deployment_region(remaining_mask, rng=rng)
                    rows, columns = np.nonzero(region)
                    logger.info('上一轮无进展，切换新下兵区域（候选像素 %d）', len(rows))
                except MissingDeploymentArea:
                    logger.info('上一轮无进展且无可用备选区域，停止继续放置')
                    break
            else:
                any_deployed = True
                stagnant_rounds = 0
        if not pending:
            logger.info('全部兵种和英雄已放置完成')
            break
        logger.info('第 %d 轮下兵：%s', round_index,
                    ', '.join(f'{name}×{count}' for name, _, count in pending))
        for unit_index, (name, card, count) in enumerate(pending):
            if unit_index > 0:
                sleep_jitter(0.45, 0.20, rng=rng)
                current = device.screenshot()
                in_battle_now, current = _assert_still_in_battle(
                    device, current, record, deployed=any_deployed, allow_preview=True,
                    event_rewards=event_rewards, rng=rng,
                )
                if not in_battle_now:
                    return False
            if selected_unit != name:
                device.tap(*card.center, jitter=CARD_JITTER, rng=rng)
                sleep_jitter(0.36, 0.14, rng=rng)
                selected_unit = name
            for attempt in range(1, count + 1):
                choice = rng.randrange(len(rows))
                point = (int(columns[choice]), int(rows[choice]))
                logger.info('第 %d 轮 %s 第 %d/%d 次放置：%s',
                            round_index, name, attempt, count, point)
                device.tap(*point)
                if attempt < count:
                    sleep_jitter(0.22, 0.10, rng=rng)
                    if attempt % CHECK_INTERVAL_TAPS == 0:
                        current = device.screenshot()
                        in_battle_now, current = _assert_still_in_battle(
                            device, current, record, deployed=any_deployed, allow_preview=True,
                            event_rewards=event_rewards, rng=rng,
                        )
                        if not in_battle_now:
                            return False
                        if card_faded(current, card):
                            logger.info('%s已耗尽，停止继续放置', name)
                            break
        sleep_jitter(0.60, 0.15, rng=rng)
        frame = device.screenshot()
        in_battle_now, frame = _assert_still_in_battle(
            device, frame, record, deployed=any_deployed, allow_preview=True,
            event_rewards=event_rewards, rng=rng,
        )
        if not in_battle_now:
            return False
        if record:
            record('BATTLE', dict(state='AFTER_ROUND', round=round_index,
                                  units=[name for name, _, _ in pending]), frame)
    else:
        leftover, _ = _pending_units(frame)
        if leftover:
            _check_home(frame, deployed=any_deployed)
            _check_disconnect(frame, deployed=any_deployed)
            if not any_deployed:
                raise MissingDeploymentArea('多轮放置后仍未下出任何单位，判定可部署区域无效')
            names = ', '.join(f'{name}×{count}' for name, _, count in leftover)
            logger.info('跳过多轮放置后未下完单位，继续后续流程：%s', names)
    if record:
        sleep_jitter(0.6, 0.15, rng=rng)
        frame = device.screenshot()
        _check_home(frame, deployed=any_deployed)
        record('BATTLE', dict(state='AFTER_DEPLOY'), frame)
    return _finish_deployment(device, frame, cards, templates, rng, record, area_frame, mask,
                              event_rewards=event_rewards, allowed_units=allowed)
