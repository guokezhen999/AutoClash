"""Search from home until an opponent meets the requested loot minimums."""

import logging
import math
import time
from decimal import Decimal

from autoclash.device.jitter import sleep_jitter
from autoclash.vision.battle import MissingDeploymentArea
from autoclash.vision.battle_end import (
    CONFIRM_END_POS,
    END_BATTLE_POS,
    RETURN_HOME_POS,
    end_button_visible,
    exit_control,
    reward_layout,
)
from autoclash.vision.disconnect import detect_disconnect
from autoclash.vision.hud_ocr import is_home
from autoclash.vision.opponent import inspect_opponent, inspect_ranked
from autoclash.workflows._common import CONFIRM_JITTER, END_JITTER, RETURN_JITTER
from autoclash.workflows.battle import (
    BattleDisconnected,
    BattleReturnedHome,
    _collect_rewards,
    deploy_once,
    finish_battle,
)
from autoclash.workflows.chest import dismiss_rating
from autoclash.workflows.interrupt import (
    MAX_RECONNECTS,
    ReconnectedToHome,
    consume_reconnect,
    handle_interrupt,
    reconnect_retry_status,
)
from autoclash.workflows.launcher import wait_home
from autoclash.workflows.reconnect import reconnect
from autoclash.workflows.search_config import RESOURCES, prepare_advanced_search


logger = logging.getLogger(__name__)
MAX_ABORT_RETRIES = 3
MAX_FORCED_AREA_SKIPS = 5
NEXT_RETRY_DELAY = 3.0
ATTACK_JITTER = (18, 14)
BUTTON_JITTER = (24, 12)
MENU_DISMISS_POS = (1500, 565)


def _dismiss_attack_menu(device, phase, *, record=None):
    device.tap(*MENU_DISMISS_POS, jitter=BUTTON_JITTER)
    home_record = (lambda s, img: record(phase, s, img)) if record else None
    wait_home(device, timeout=10, record=home_record)


def exit_preview(device):
    frame = device.screenshot()
    if not end_button_visible(frame) or inspect_opponent(frame)['state'] != 'OPPONENT_PREVIEW':
        raise ValueError('未确认仍处于对手预览，停止退出操作')
    device.tap(*END_BATTLE_POS, jitter=END_JITTER)
    deadline = time.monotonic() + 30
    confirmed = returning = False
    while time.monotonic() < deadline:
        sleep_jitter(0.5, 0.12)
        frame = device.screenshot()
        if is_home(frame):
            return
        control = exit_control(frame)
        if control == 'CONFIRM_END' and not confirmed and not returning:
            device.tap(*CONFIRM_END_POS, jitter=CONFIRM_JITTER)
            confirmed = True
        elif control == 'RETURN_HOME' and not returning:
            device.tap(*RETURN_HOME_POS, jitter=RETURN_JITTER)
            returning = True
        elif control is None and detect_disconnect(frame) is not None:
            consume_reconnect()
            if reconnect(device, frame=frame) == 'HOME':
                return
    raise ValueError('退出对手预览后未确认回到家乡')


def _abort_battle(device, *, record=None, event_rewards=False):
    deadline = time.monotonic() + 45
    last_taps = {}
    while time.monotonic() < deadline:
        frame = device.screenshot()
        if is_home(frame):
            if record:
                record('BATTLE', {'state': 'ABORTED_HOME'}, frame)
            return
        if event_rewards and reward_layout(frame):
            _collect_rewards(device, frame, record)
            continue
        now = time.monotonic()
        control = exit_control(frame)
        if control == 'RETURN_HOME':
            if now - last_taps.get('RETURN_HOME', -999) >= 3.0:
                logger.info('放弃战斗：点击回营 %s', RETURN_HOME_POS)
                if record:
                    record('BATTLE', {'state': 'ABORT_RETURN_HOME'}, frame)
                device.tap(*RETURN_HOME_POS, jitter=RETURN_JITTER)
                last_taps['RETURN_HOME'] = now
        elif control == 'CONFIRM_END':
            if now - last_taps.get('CONFIRM_END', -999) >= 3.0:
                logger.info('放弃战斗：点击确定 %s', CONFIRM_END_POS)
                if record:
                    record('BATTLE', {'state': 'ABORT_CONFIRM_END'}, frame)
                device.tap(*CONFIRM_END_POS, jitter=CONFIRM_JITTER)
                last_taps['CONFIRM_END'] = now
        elif control is None and dismiss_rating(device, frame=frame):
            continue
        elif end_button_visible(frame):
            if now - last_taps.get('END_BATTLE', -999) >= 3.0:
                logger.info('未检测到可部署区域且无搜索按钮，点击放弃战斗 %s', END_BATTLE_POS)
                if record:
                    record('BATTLE', {'state': 'ABORT_END_BATTLE'}, frame)
                device.tap(*END_BATTLE_POS, jitter=END_JITTER)
                last_taps['END_BATTLE'] = now
        elif control is None and detect_disconnect(frame) is not None:
            consume_reconnect()
            abort_record = (lambda s, img: record('BATTLE', s, img)) if record else None
            if reconnect(device, frame=frame, record=abort_record) == 'HOME':
                return
        sleep_jitter(0.5, 0.12)
    raise ValueError('放弃战斗后未确认回到家乡')


def _resource_decay(skip_count, max_skips):
    """Decay resource requirements linearly from 100% to 50% after `max_skips / 2` skips."""
    if max_skips is None or max_skips <= 0:
        return Decimal(1)
    half = Decimal(max_skips) / Decimal(2)
    if Decimal(skip_count) <= half:
        return Decimal(1)
    if skip_count >= max_skips:
        return Decimal('0.5')
    return Decimal('0.5') + Decimal(max_skips - skip_count) / Decimal(max_skips)


def _scale_advanced_search(active_advanced, multiplier):
    if not active_advanced:
        return None
    scaled = {}
    if 'weighted' in active_advanced:
        rule = active_advanced['weighted']
        scaled['weighted'] = {
            'dark_weight': rule['dark_weight'],
            'threshold': math.ceil(Decimal(str(rule['threshold'])) * multiplier),
        }
    if 'combo' in active_advanced:
        rule = active_advanced['combo']
        scaled['combo'] = {
            'gold_elixir_threshold': math.ceil(Decimal(str(rule['gold_elixir_threshold'])) * multiplier),
            'dark_elixir_threshold': math.ceil(Decimal(str(rule['dark_elixir_threshold'])) * multiplier),
        }
    return scaled


def _evaluate_loot(loot, scaled_minimums, scaled_advanced):
    if scaled_minimums:
        normal_missing = [key for key in scaled_minimums if loot.get(key) is None]
        if not normal_missing and all(loot[key] >= value for key, value in scaled_minimums.items()):
            return True, [], 'normal'
    gold = loot.get('gold')
    elixir = loot.get('elixir')
    dark = loot.get('dark_elixir')
    if scaled_advanced and 'weighted' in scaled_advanced:
        rule = scaled_advanced['weighted']
        k = Decimal(str(rule['dark_weight']))
        threshold = Decimal(rule['threshold'])
        if gold is not None and elixir is not None:
            if k == 0:
                if Decimal(gold) + Decimal(elixir) > threshold:
                    return True, [], 'weighted'
            elif dark is not None:
                if Decimal(gold) + Decimal(elixir) + Decimal(dark) * k > threshold:
                    return True, [], 'weighted'
            elif Decimal(gold) + Decimal(elixir) > threshold:
                return True, [], 'weighted'
    if scaled_advanced and 'combo' in scaled_advanced:
        rule = scaled_advanced['combo']
        if gold is not None and elixir is not None and dark is not None:
            if gold + elixir > rule['gold_elixir_threshold'] and dark > rule['dark_elixir_threshold']:
                return True, [], 'combo'
    needed = set(scaled_minimums.keys()) if scaled_minimums else set()
    if scaled_advanced and 'weighted' in scaled_advanced:
        needed.update(('gold', 'elixir'))
        if Decimal(str(scaled_advanced['weighted']['dark_weight'])) > 0:
            needed.add('dark_elixir')
    if scaled_advanced and 'combo' in scaled_advanced:
        needed.update(('gold', 'elixir', 'dark_elixir'))
    missing = [key for key in RESOURCES if key in needed and loot.get(key) is None]
    return False, missing, None


def search_opponent(device, minimums, templates, *, record=None, event_rewards=False,
                    max_skips=None, on_skip=None, restart_after_deploy=False, request_reinforcements=True,
                    donate_reinforcements=False, advanced_search=None, deploy_units=None, army_styles=None,
                    siege_priority=None):
    minimums = dict(minimums or {})
    if any(key not in RESOURCES or isinstance(value, bool) or value < 0 for key, value in minimums.items()):
        raise ValueError('请指定至少一项非负资源门槛')
    active_advanced = prepare_advanced_search(advanced_search)
    if not minimums and not active_advanced:
        raise ValueError('请指定至少一项非负资源门槛或启用高级条件')
    if max_skips is not None and max_skips < 0:
        raise ValueError('最大换人次数不能为负数')
    skip_count = 0
    abort_count = 0
    forced_area_skips = 0
    reconnects = 0
    interrupt_counters = {}
    steps = (
        ('HOME', 'HOME', (103, 781), ATTACK_JITTER, 12),
        ('MENU', 'SEARCH_MENU', (244, 653), BUTTON_JITTER, 10),
        ('CONFIRM', 'ARMY_CONFIRM', (1413, 803), BUTTON_JITTER, 15),
        ('PREVIEW', 'OPPONENT_PREVIEW', None, None, 60),
    )
    while True:
        skipped = None
        last_skip_at = 0.0
        restart = False
        for phase, expected, target, target_jitter, timeout in steps:
            deadline = time.monotonic() + timeout
            while time.monotonic() < deadline:
                frame = device.screenshot()
                if frame is None or frame.shape != (900, 1600, 3):
                    return dict(status='UNSUPPORTED_SIZE', phase=phase)
                observation = inspect_opponent(frame, include_loot=True)
                state = observation['state']
                if state == 'OPPONENT_PREVIEW':
                    if phase != 'PREVIEW':
                        phase, expected, target, target_jitter, timeout = steps[-1]
                        deadline = time.monotonic() + timeout
                    multiplier = Decimal(str(observation['multiplier']))
                    decay = _resource_decay(skip_count, max_skips)
                    effective_scale = multiplier * decay
                    observation['minimums'] = {
                        key: math.ceil(value * effective_scale) for key, value in minimums.items()
                    }
                    if decay < 1:
                        observation['decay'] = float(decay)
                    scaled_advanced = _scale_advanced_search(active_advanced, effective_scale)
                    if scaled_advanced:
                        observation['advanced_conditions'] = scaled_advanced
                if record:
                    record(phase, observation, frame)
                if state == 'ATTACK_COOLDOWN':
                    logger.info('常规战进攻需等待，点击右侧空地退出进攻菜单')
                    _dismiss_attack_menu(device, phase, record=record)
                    return dict(status='ATTACK_COOLDOWN', phase=phase)
                # The red end button also appears while the next opponent loads.
                if state == 'IN_BATTLE' and phase != 'PREVIEW':
                    return dict(status='IN_BATTLE', phase=phase)
                if state == 'HOME' and phase in ('CONFIRM', 'PREVIEW'):
                    return dict(status='RETURNED_HOME', phase=phase)
                if state != expected and phase in ('HOME', 'MENU', 'CONFIRM'):
                    interrupt_record = (lambda s, img: record(phase, s, img)) if record else None
                    try:
                        if handle_interrupt(
                            device, frame, record=interrupt_record, counters=interrupt_counters,
                            raise_on_reconnect=phase != 'HOME',
                        ) is not None:
                            restart = True
                            break
                    except ReconnectedToHome:
                        reconnects += 1
                        count, cap = reconnect_retry_status(reconnects)
                        logger.info('搜索对手中途掉线重连已回到家乡，重新开始搜索流程（第 %d/%d 次重连）',
                                    count, cap)
                        restart = True
                        break
                elif state == 'UNKNOWN' and phase == 'PREVIEW':
                    interrupt_record = (lambda s, img: record(phase, s, img)) if record else None
                    try:
                        if handle_interrupt(
                            device, frame, record=interrupt_record, counters=interrupt_counters,
                            raise_on_reconnect=True,
                        ) is not None:
                            restart = True
                            break
                    except ReconnectedToHome:
                        reconnects += 1
                        count, cap = reconnect_retry_status(reconnects)
                        logger.info('搜索对手中途掉线重连已回到家乡，重新开始搜索流程（第 %d/%d 次重连）',
                                    count, cap)
                        restart = True
                        break
                if time.monotonic() >= deadline:
                    return dict(status='TIMEOUT', phase=phase)
                if state == 'SEARCHING':
                    skipped = None
                if state == expected:
                    if target is None:
                        loot = observation.get('loot') or {}
                        unchanged = loot == skipped
                        matched, missing, matched_reason = _evaluate_loot(
                            loot, observation['minimums'], observation.get('advanced_conditions'),
                        )
                        if (unchanged or (not matched and missing)) and detect_disconnect(frame) is not None:
                            interrupt_record = (lambda s, img: record(phase, s, img)) if record else None
                            try:
                                if handle_interrupt(
                                    device, frame, record=interrupt_record, counters=interrupt_counters,
                                    raise_on_reconnect=True,
                                ) is not None:
                                    restart = True
                                    break
                            except ReconnectedToHome:
                                reconnects += 1
                                count, cap = reconnect_retry_status(reconnects)
                                logger.info('搜索对手中途掉线重连已回到家乡，重新开始搜索流程（第 %d/%d 次重连）',
                                            count, cap)
                                restart = True
                                break
                            sleep_jitter(0.45, 0.12)
                            continue
                        if unchanged and time.monotonic() - last_skip_at < NEXT_RETRY_DELAY:
                            sleep_jitter(0.45, 0.12)
                            continue
                        if unchanged:
                            logger.info('点击后资源未变化，重试换人')
                            device.tap(*observation['next_button'], jitter=BUTTON_JITTER)
                            last_skip_at = time.monotonic()
                            deadline = time.monotonic() + timeout
                            sleep_jitter(0.45, 0.12)
                            continue
                        force_attack = max_skips is not None and skip_count >= max_skips
                        if matched or force_attack:
                            if not matched and force_attack:
                                logger.info('已达最大搜索次数（%d/%d）仍未达到资源目标，强制进攻当前对手',
                                            skip_count, max_skips)
                            elif matched_reason == 'weighted':
                                logger.info('满足高级条件 1（金+水+黑×k > 阈值），开始进攻')
                            elif matched_reason == 'combo':
                                logger.info('满足高级条件 2（金+水 > 阈值1 且 黑 > 阈值2），开始进攻')
                            elif observation.get('decay') is not None:
                                logger.info('搜索 %d/%d 次，资源要求已衰减至 %d%%，满足条件开始进攻',
                                            skip_count, max_skips, round(observation['decay'] * 100))
                            try:
                                deploy_once(
                                    device, frame, templates, record=record,
                                    event_rewards=event_rewards,
                                    donate_reinforcements=donate_reinforcements,
                                    request_reinforcements=request_reinforcements,
                                    restart_after_deploy=restart_after_deploy,
                                    deploy_units=deploy_units, army_styles=army_styles,
                                    siege_priority=siege_priority,
                                )
                            except MissingDeploymentArea:
                                current = device.screenshot()
                                after = inspect_opponent(current, include_loot=True)
                                if after['state'] == 'OPPONENT_PREVIEW' and after.get('next_button'):
                                    if force_attack:
                                        forced_area_skips += 1
                                        if forced_area_skips > MAX_FORCED_AREA_SKIPS:
                                            exit_preview(device)
                                            return dict(
                                                status='DEPLOY_FAILED', phase='BATTLE', loot=loot,
                                                reason=f'强制进攻连续 {MAX_FORCED_AREA_SKIPS} 次未检测到可部署区域',
                                            )
                                        logger.info('强制进攻未检测到可部署区域，搜索下一个对手继续强制进攻（%d/%d）',
                                                    forced_area_skips, MAX_FORCED_AREA_SKIPS)
                                    else:
                                        logger.info('未检测到可部署区域，存在搜索按钮，继续搜索下一个')
                                        skip_count += 1
                                        if on_skip:
                                            on_skip(skip_count)
                                    device.tap(*after['next_button'], jitter=BUTTON_JITTER)
                                    last_skip_at = time.monotonic()
                                    skipped = after.get('loot') or loot
                                    deadline = time.monotonic() + timeout
                                    sleep_jitter(0.45, 0.12)
                                    continue
                                abort_count += 1
                                try:
                                    _abort_battle(device, record=record, event_rewards=event_rewards)
                                except ValueError as error:
                                    return dict(status='DEPLOY_FAILED', phase='BATTLE', loot=loot, reason=str(error))
                                if abort_count > MAX_ABORT_RETRIES:
                                    return dict(status='DEPLOY_FAILED', phase='BATTLE', loot=loot,
                                                reason=f'连续放弃 {MAX_ABORT_RETRIES} 次后仍未检测到可部署区域')
                                logger.info('已放弃并返回家乡，重新开始家乡进攻流程（%d/%d）',
                                            abort_count, MAX_ABORT_RETRIES)
                                restart = True
                                break
                            except BattleReturnedHome as error:
                                if error.deployed:
                                    try:
                                        finish_battle(device, record, request_reinforcements=request_reinforcements,
                                                      donate_reinforcements=donate_reinforcements)
                                    except ValueError as failure:
                                        return dict(status='DEPLOY_FAILED', phase='BATTLE', loot=loot, reason=str(failure))
                                    return dict(status='DEPLOYED', phase='BATTLE', loot=loot)
                                abort_count += 1
                                if abort_count > MAX_ABORT_RETRIES:
                                    return dict(status='RETURNED_HOME', phase='BATTLE', loot=loot)
                                logger.info('战斗中检测到已回到家乡且未下兵，重新开始家乡进攻流程（%d/%d）',
                                            abort_count, MAX_ABORT_RETRIES)
                                restart = True
                                break
                            except BattleDisconnected as error:
                                try:
                                    count, cap = consume_reconnect(counters=interrupt_counters)
                                except ValueError as limit_error:
                                    return dict(status='DEPLOY_FAILED', phase='BATTLE', loot=loot,
                                                reason=str(limit_error))
                                reconnects += 1
                                battle_record = (lambda s, img: record('BATTLE', s, img)) if record else None
                                reconnected = reconnect(device, frame=error.frame, record=battle_record)
                                if reconnected != 'HOME':
                                    return dict(status='DEPLOY_FAILED', phase='BATTLE', loot=loot,
                                                reason='掉线重连超时，未能回到家乡')
                                if error.deployed:
                                    try:
                                        finish_battle(device, record, request_reinforcements=request_reinforcements,
                                                      donate_reinforcements=donate_reinforcements)
                                    except ValueError as failure:
                                        return dict(status='DEPLOY_FAILED', phase='BATTLE', loot=loot, reason=str(failure))
                                    return dict(status='DEPLOYED', phase='BATTLE', loot=loot)
                                logger.info('下兵前掉线重连已回到家乡，重新开始搜索流程（第 %d/%d 次重连）',
                                            count, cap)
                                restart = True
                                break
                            except ValueError as error:
                                return dict(status='DEPLOY_FAILED', phase='BATTLE', loot=loot, reason=str(error))
                            return dict(status='DEPLOYED', phase='BATTLE', loot=loot)
                        elif missing:
                            logger.info('未读到所需资源 %s，跳过当前对手', ', '.join(missing))
                        elif observation.get('decay') is not None:
                            logger.info('搜索 %d/%d 次（资源要求衰减至 %d%%），未达目标继续换人',
                                        skip_count, max_skips, round(observation['decay'] * 100))
                        device.tap(*observation['next_button'], jitter=BUTTON_JITTER)
                        last_skip_at = time.monotonic()
                        skip_count += 1
                        if on_skip:
                            on_skip(skip_count)
                        skipped = loot
                        deadline = time.monotonic() + timeout
                        sleep_jitter(0.45, 0.12)
                        continue
                    device.tap(*target, jitter=target_jitter)
                    sleep_jitter(0.45, 0.12)
                    break
                if phase == 'HOME' and state != 'UNKNOWN':
                    return dict(status='NOT_HOME', phase=phase)
                sleep_jitter(0.45, 0.12)
            else:
                return dict(status='TIMEOUT', phase=phase)
            if restart:
                break
        if not restart:
            break


def _complete_ranked_signup(device, *, record=None, interrupt_counters=None, confirmed=False):
    """Confirm the tournament signup dialog, wait for registered status, and dismiss the attack menu."""
    deadline = time.monotonic() + 15
    while time.monotonic() < deadline:
        sleep_jitter(0.45, 0.12)
        frame = device.screenshot()
        if frame is None or frame.shape != (900, 1600, 3):
            return dict(status='UNSUPPORTED_SIZE', phase='SIGNUP')
        observation = inspect_ranked(frame)
        state = observation['state']
        if record:
            record('SIGNUP', observation, frame)
        if state == 'RANKED_SIGNUP_CONFIRM' and not confirmed:
            logger.info('确认参加排位战锦标赛，点击参加锦标赛')
            device.tap(*observation['confirm_button'], jitter=BUTTON_JITTER)
            confirmed = True
            deadline = time.monotonic() + 12
            continue
        if state == 'RANKED_REGISTERED':
            logger.info('排位战已报名（锦标赛筹备中），退出进攻菜单并跳过本轮排位赛')
            _dismiss_attack_menu(device, 'MENU', record=record)
            return dict(status='RANKED_REGISTERED', phase='MENU')
        if state == 'HOME':
            return dict(status='RANKED_REGISTERED', phase='MENU')
        if state == 'UNKNOWN':
            interrupt_record = (lambda s, img: record('SIGNUP', s, img)) if record else None
            handle_interrupt(
                device, frame, record=interrupt_record, counters=interrupt_counters,
                raise_on_reconnect=True,
            )
    return dict(status='TIMEOUT', phase='SIGNUP')


def attack_ranked(device, templates, *, record=None, event_rewards=False,
                  restart_after_deploy=False, request_reinforcements=True,
                  donate_reinforcements=False, deploy_units=None, army_styles=None,
                  siege_priority=None):
    """Enter a ranked battle from home (or sign up and skip this round), then reuse home battle deployment."""
    reconnects = 0
    interrupt_counters = {}
    phase_timeouts = {
        'HOME': 12,
        'MENU': 10,
        'CONFIRM': 15,
        'RANKED_CONFIRM': 15,
        'BATTLE_LOAD': 60,
    }
    while True:
        phase = 'HOME'
        committed = False
        unavailable_streak = 0
        deadline = time.monotonic() + phase_timeouts[phase]
        restart = False

        def advance(next_phase):
            nonlocal phase, deadline, unavailable_streak
            phase = next_phase
            unavailable_streak = 0
            deadline = time.monotonic() + phase_timeouts[phase]

        while time.monotonic() < deadline:
            frame = device.screenshot()
            if frame is None or frame.shape != (900, 1600, 3):
                return dict(status='UNSUPPORTED_SIZE', phase=phase)
            observation = inspect_ranked(frame)
            state = observation['state']
            if record:
                record(phase, observation, frame)

            if state == 'HOME':
                if phase == 'HOME':
                    device.tap(103, 781, jitter=ATTACK_JITTER)
                    sleep_jitter(0.45, 0.12)
                    advance('MENU')
                    continue
                if phase in ('CONFIRM', 'RANKED_CONFIRM', 'BATTLE_LOAD'):
                    return dict(status='RETURNED_HOME', phase=phase)
            elif state == 'RANKED_SIGNUP':
                if phase in ('HOME', 'MENU'):
                    logger.info('排位战尚未报名，点击参加锦标赛')
                    device.tap(*observation['button'], jitter=BUTTON_JITTER)
                    try:
                        return _complete_ranked_signup(
                            device, record=record, interrupt_counters=interrupt_counters,
                        )
                    except ReconnectedToHome:
                        return dict(status='RECONNECTED', phase='SIGNUP')
            elif state == 'RANKED_SIGNUP_CONFIRM':
                if phase in ('HOME', 'MENU'):
                    logger.info('确认参加排位战锦标赛，点击参加锦标赛')
                    device.tap(*observation['confirm_button'], jitter=BUTTON_JITTER)
                    try:
                        return _complete_ranked_signup(
                            device, record=record, interrupt_counters=interrupt_counters, confirmed=True,
                        )
                    except ReconnectedToHome:
                        return dict(status='RECONNECTED', phase='SIGNUP')
            elif state == 'RANKED_REGISTERED':
                if phase in ('HOME', 'MENU'):
                    logger.info('排位战已报名（锦标赛筹备中），退出进攻菜单并跳过本轮排位赛')
                    _dismiss_attack_menu(device, 'MENU', record=record)
                    return dict(status='RANKED_REGISTERED', phase='MENU')
            elif state == 'RANKED_COOLDOWN':
                if phase in ('HOME', 'MENU'):
                    logger.info('排位战进攻需等待，退出进攻菜单并跳过本轮排位赛')
                    _dismiss_attack_menu(device, 'MENU', record=record)
                    return dict(status='RANKED_COOLDOWN', phase='MENU')
            elif state == 'RANKED_UNAVAILABLE':
                if phase in ('HOME', 'MENU'):
                    if phase == 'HOME':
                        advance('MENU')
                    unavailable_streak += 1
                    if unavailable_streak >= 2:
                        logger.info('排位战当前不可进攻，退出进攻菜单并跳过本轮排位赛')
                        _dismiss_attack_menu(device, 'MENU', record=record)
                        return dict(status='RANKED_UNAVAILABLE', phase='MENU')
                    sleep_jitter(0.45, 0.12)
                    continue
            elif state == 'RANKED_READY':
                if phase in ('HOME', 'MENU'):
                    logger.info('排位战可进攻，点击搜索对手进入军队确认')
                    device.tap(*observation['button'], jitter=BUTTON_JITTER)
                    sleep_jitter(0.45, 0.12)
                    advance('CONFIRM')
                    continue
            elif state == 'ARMY_CONFIRM':
                if phase in ('HOME', 'MENU', 'CONFIRM'):
                    device.tap(*observation['attack_button'], jitter=BUTTON_JITTER)
                    sleep_jitter(0.45, 0.12)
                    advance('RANKED_CONFIRM')
                    continue
            elif state == 'RANKED_ATTACK_CONFIRM':
                if phase in ('HOME', 'MENU', 'CONFIRM', 'RANKED_CONFIRM'):
                    logger.info('确认排位战进攻，点击进攻！')
                    device.tap(*observation['confirm_button'], jitter=BUTTON_JITTER)
                    committed = True
                    sleep_jitter(0.45, 0.12)
                    advance('BATTLE_LOAD')
                    continue
            elif state == 'SEARCHING':
                if phase in ('CONFIRM', 'RANKED_CONFIRM'):
                    committed = True
                    advance('BATTLE_LOAD')
                if phase == 'BATTLE_LOAD':
                    sleep_jitter(0.45, 0.12)
                    continue
            elif state == 'IN_BATTLE':
                if phase != 'BATTLE_LOAD':
                    advance('BATTLE_LOAD')
                # Wait briefly so cloud fade-out finishes before zooming and reading cards.
                sleep_jitter(0.5, 0.1)
                battle_frame = device.screenshot()
                if battle_frame is None or battle_frame.shape != (900, 1600, 3):
                    return dict(status='UNSUPPORTED_SIZE', phase='BATTLE_LOAD')
                if inspect_ranked(battle_frame)['state'] != 'IN_BATTLE':
                    continue
                try:
                    deploy_once(
                        device, battle_frame, templates, record=record,
                        event_rewards=event_rewards,
                        donate_reinforcements=donate_reinforcements,
                        request_reinforcements=request_reinforcements,
                        restart_after_deploy=restart_after_deploy,
                        deploy_units=deploy_units, army_styles=army_styles,
                        siege_priority=siege_priority,
                    )
                except MissingDeploymentArea as error:
                    try:
                        _abort_battle(device, record=record, event_rewards=event_rewards)
                    except ValueError as abort_error:
                        return dict(status='DEPLOY_FAILED', phase='BATTLE', reason=str(abort_error))
                    return dict(status='DEPLOY_FAILED', phase='BATTLE', reason=str(error))
                except BattleReturnedHome as error:
                    if error.deployed:
                        try:
                            finish_battle(device, record, request_reinforcements=request_reinforcements,
                                          donate_reinforcements=donate_reinforcements)
                        except ValueError as failure:
                            return dict(status='DEPLOY_FAILED', phase='BATTLE', reason=str(failure))
                        return dict(status='DEPLOYED', phase='BATTLE')
                    return dict(status='RETURNED_HOME', phase='BATTLE')
                except BattleDisconnected as error:
                    try:
                        consume_reconnect(counters=interrupt_counters)
                    except ValueError as limit_error:
                        return dict(status='DEPLOY_FAILED', phase='BATTLE', reason=str(limit_error))
                    reconnects += 1
                    battle_record = (lambda s, img: record('BATTLE', s, img)) if record else None
                    reconnected = reconnect(device, frame=error.frame, record=battle_record)
                    if reconnected != 'HOME':
                        return dict(status='DEPLOY_FAILED', phase='BATTLE', reason='掉线重连超时，未能回到家乡')
                    if error.deployed:
                        try:
                            finish_battle(device, record, request_reinforcements=request_reinforcements,
                                          donate_reinforcements=donate_reinforcements)
                        except ValueError as failure:
                            return dict(status='DEPLOY_FAILED', phase='BATTLE', reason=str(failure))
                        return dict(status='DEPLOYED', phase='BATTLE')
                    return dict(status='RECONNECTED', phase='BATTLE')
                except ValueError as error:
                    return dict(status='DEPLOY_FAILED', phase='BATTLE', reason=str(error))
                return dict(status='DEPLOYED', phase='BATTLE')

            unavailable_streak = 0
            if state == 'UNKNOWN' or phase in ('MENU', 'CONFIRM', 'RANKED_CONFIRM'):
                interrupt_record = (lambda s, img: record(phase, s, img)) if record else None
                try:
                    if handle_interrupt(
                        device, frame, record=interrupt_record, counters=interrupt_counters,
                        raise_on_reconnect=phase != 'HOME',
                    ) is not None:
                        if committed:
                            return dict(status='RECONNECTED', phase=phase)
                        restart = True
                        break
                except ReconnectedToHome:
                    if committed:
                        return dict(status='RECONNECTED', phase=phase)
                    reconnects += 1
                    count, cap = reconnect_retry_status(reconnects)
                    logger.info('排位战进入中途掉线重连已回到家乡，重新开始排位战流程（第 %d/%d 次重连）',
                                count, cap)
                    restart = True
                    break
            sleep_jitter(0.45, 0.12)
        else:
            return dict(status='TIMEOUT', phase=phase)
        if not restart:
            break
