"""Search from home until an opponent meets the requested loot minimums."""

import logging
import math
import time
from decimal import Decimal

from autoclash.device.jitter import sleep_jitter
from autoclash.vision.battle import MissingDeploymentArea
from autoclash.vision.battle_end import end_button_visible, exit_control, reward_layout
from autoclash.vision.disconnect import detect_disconnect
from autoclash.vision.hud_ocr import is_home
from autoclash.vision.opponent import inspect_opponent
from autoclash.workflows.battle import (
    BattleDisconnected,
    BattleReturnedHome,
    _collect_rewards,
    deploy_once,
    finish_battle,
)
from autoclash.workflows.chest import dismiss_rating
from autoclash.workflows.interrupt import MAX_RECONNECTS, ReconnectedToHome, handle_interrupt
from autoclash.workflows.reconnect import reconnect


logger = logging.getLogger(__name__)
RESOURCES = ('gold', 'elixir', 'dark_elixir')
MAX_ABORT_RETRIES = 3
NEXT_RETRY_DELAY = 3.0
ATTACK_JITTER = (18, 14)
BUTTON_JITTER = (24, 12)
END_JITTER = (18, 10)
CONFIRM_JITTER = (22, 10)
RETURN_JITTER = (24, 12)


def exit_preview(device):
    frame = device.screenshot()
    if not end_button_visible(frame) or inspect_opponent(frame)['state'] != 'OPPONENT_PREVIEW':
        raise ValueError('未确认仍处于对手预览，停止退出操作')
    device.tap(114, 705, jitter=END_JITTER)
    deadline = time.monotonic() + 30
    confirmed = returning = False
    while time.monotonic() < deadline:
        sleep_jitter(0.5, 0.12)
        frame = device.screenshot()
        if is_home(frame):
            return
        control = exit_control(frame)
        if control == 'CONFIRM_END' and not confirmed and not returning:
            device.tap(974, 581, jitter=CONFIRM_JITTER)
            confirmed = True
        elif control == 'RETURN_HOME' and not returning:
            device.tap(800, 775, jitter=RETURN_JITTER)
            returning = True
        elif control is None and detect_disconnect(frame) is not None:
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
                logger.info('放弃战斗：点击回营 (800, 775)')
                if record:
                    record('BATTLE', {'state': 'ABORT_RETURN_HOME'}, frame)
                device.tap(800, 775, jitter=RETURN_JITTER)
                last_taps['RETURN_HOME'] = now
        elif control == 'CONFIRM_END':
            if now - last_taps.get('CONFIRM_END', -999) >= 3.0:
                logger.info('放弃战斗：点击确定 (974, 581)')
                if record:
                    record('BATTLE', {'state': 'ABORT_CONFIRM_END'}, frame)
                device.tap(974, 581, jitter=CONFIRM_JITTER)
                last_taps['CONFIRM_END'] = now
        elif control is None and dismiss_rating(device, frame=frame):
            continue
        elif end_button_visible(frame):
            if now - last_taps.get('END_BATTLE', -999) >= 3.0:
                logger.info('未检测到可部署区域且无搜索按钮，点击放弃战斗 (114, 705)')
                if record:
                    record('BATTLE', {'state': 'ABORT_END_BATTLE'}, frame)
                device.tap(114, 705, jitter=END_JITTER)
                last_taps['END_BATTLE'] = now
        elif control is None and detect_disconnect(frame) is not None:
            abort_record = (lambda s, img: record('BATTLE', s, img)) if record else None
            if reconnect(device, frame=frame, record=abort_record) == 'HOME':
                return
        sleep_jitter(0.5, 0.12)
    raise ValueError('放弃战斗后未确认回到家乡')


def _is_valid_non_neg_number(value, *, allow_float=False):
    if value is None or isinstance(value, bool):
        return False
    if allow_float:
        return isinstance(value, (int, float)) and math.isfinite(value) and value >= 0
    return isinstance(value, int) and value >= 0


def _prepare_advanced_search(advanced_search):
    if not advanced_search or not advanced_search.get('enabled'):
        return None
    weighted = advanced_search.get('weighted') or {}
    combo = advanced_search.get('combo') or {}
    active = {}
    if weighted.get('enabled'):
        dark_weight = weighted.get('dark_weight')
        threshold = weighted.get('threshold')
        if not (_is_valid_non_neg_number(dark_weight, allow_float=True) and _is_valid_non_neg_number(threshold)):
            raise ValueError('高级条件 1（金+水+黑×k > 阈值）参数无效')
        active['weighted'] = {'dark_weight': dark_weight, 'threshold': threshold}
    if combo.get('enabled'):
        ge = combo.get('gold_elixir_threshold')
        de = combo.get('dark_elixir_threshold')
        if not (_is_valid_non_neg_number(ge) and _is_valid_non_neg_number(de)):
            raise ValueError('高级条件 2（金+水 > 阈值1 且 黑 > 阈值2）参数无效')
        active['combo'] = {'gold_elixir_threshold': ge, 'dark_elixir_threshold': de}
    if not active:
        raise ValueError('已启用高级条件，请至少启用一项高级规则')
    return active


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
                    donate_reinforcements=False, advanced_search=None):
    minimums = dict(minimums or {})
    if any(key not in RESOURCES or isinstance(value, bool) or value < 0 for key, value in minimums.items()):
        raise ValueError('请指定至少一项非负资源门槛')
    active_advanced = _prepare_advanced_search(advanced_search)
    if not minimums and not active_advanced:
        raise ValueError('请指定至少一项非负资源门槛或启用高级条件')
    if max_skips is not None and max_skips < 0:
        raise ValueError('最大换人次数不能为负数')
    skip_count = 0
    abort_count = 0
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
                    observation['minimums'] = {
                        key: math.ceil(value * multiplier) for key, value in minimums.items()
                    }
                    scaled_advanced = _scale_advanced_search(active_advanced, multiplier)
                    if scaled_advanced:
                        observation['advanced_conditions'] = scaled_advanced
                if record:
                    record(phase, observation, frame)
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
                        logger.info('搜索对手中途掉线重连已回到家乡，跳过当前步骤')
                        return dict(status='RECONNECTED', phase=phase)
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
                        logger.info('搜索对手中途掉线重连已回到家乡，跳过当前步骤')
                        return dict(status='RECONNECTED', phase=phase)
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
                                logger.info('搜索对手中途掉线重连已回到家乡，跳过当前步骤')
                                return dict(status='RECONNECTED', phase=phase)
                            sleep_jitter(0.45, 0.12)
                            continue
                        if unchanged and time.monotonic() - last_skip_at < NEXT_RETRY_DELAY:
                            sleep_jitter(0.45, 0.12)
                            continue
                        if unchanged:
                            logger.info('点击后资源未变化，重试换人')
                        elif matched:
                            if matched_reason == 'weighted':
                                logger.info('满足高级条件 1（金+水+黑×k > 阈值），开始进攻')
                            elif matched_reason == 'combo':
                                logger.info('满足高级条件 2（金+水 > 阈值1 且 黑 > 阈值2），开始进攻')
                            try:
                                deploy_once(
                                    device, frame, templates, record=record,
                                    event_rewards=event_rewards,
                                    donate_reinforcements=donate_reinforcements,
                                    request_reinforcements=request_reinforcements,
                                    restart_after_deploy=restart_after_deploy,
                                )
                            except MissingDeploymentArea:
                                current = device.screenshot()
                                after = inspect_opponent(current, include_loot=True)
                                if after['state'] == 'OPPONENT_PREVIEW' and after.get('next_button'):
                                    if max_skips is not None and skip_count >= max_skips:
                                        exit_preview(device)
                                        return dict(status='LIMIT', phase='PREVIEW', loot=loot, skip_count=skip_count)
                                    logger.info('未检测到可部署区域，存在搜索按钮，继续搜索下一个')
                                    device.tap(*after['next_button'], jitter=BUTTON_JITTER)
                                    last_skip_at = time.monotonic()
                                    skip_count += 1
                                    if on_skip:
                                        on_skip(skip_count)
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
                                interrupt_counters['reconnect'] = interrupt_counters.get('reconnect', 0) + 1
                                if interrupt_counters['reconnect'] > MAX_RECONNECTS:
                                    return dict(status='DEPLOY_FAILED', phase='BATTLE', loot=loot,
                                                reason='连续触发掉线重连次数已达上限')
                                battle_record = (lambda s, img: record('BATTLE', s, img)) if record else None
                                reconnected = reconnect(device, frame=error.frame, record=battle_record)
                                if reconnected == 'TIMEOUT':
                                    return dict(status='DEPLOY_FAILED', phase='BATTLE', loot=loot,
                                                reason='掉线重连超时，未能回到家乡')
                                if error.deployed:
                                    try:
                                        finish_battle(device, record, request_reinforcements=request_reinforcements,
                                                      donate_reinforcements=donate_reinforcements)
                                    except ValueError as failure:
                                        return dict(status='DEPLOY_FAILED', phase='BATTLE', loot=loot, reason=str(failure))
                                    return dict(status='DEPLOYED', phase='BATTLE', loot=loot)
                                logger.info('下兵前掉线重连已回到家乡，跳过当前步骤')
                                return dict(status='RECONNECTED', phase='BATTLE', loot=loot)
                            except ValueError as error:
                                return dict(status='DEPLOY_FAILED', phase='BATTLE', loot=loot, reason=str(error))
                            return dict(status='DEPLOYED', phase='BATTLE', loot=loot)
                        elif missing:
                            logger.info('未读到所需资源 %s，跳过当前对手', ', '.join(missing))
                        if max_skips is not None and skip_count >= max_skips:
                            exit_preview(device)
                            return dict(status='LIMIT', phase='PREVIEW', loot=loot, skip_count=skip_count)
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
