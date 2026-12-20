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
from autoclash.workflows.battle import BattleDisconnected, _collect_rewards, deploy_once, finish_battle
from autoclash.workflows.chest import dismiss_rating
from autoclash.workflows.interrupt import MAX_RECONNECTS, handle_interrupt
from autoclash.workflows.reconnect import reconnect


logger = logging.getLogger(__name__)
RESOURCES = ('gold', 'elixir', 'dark_elixir')
MAX_ABORT_RETRIES = 3
NEXT_RETRY_DELAY = 3.0
MAX_LOOT_READS = 3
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


def search_opponent(device, minimums, templates, *, record=None, event_rewards=False,
                    max_skips=None, on_skip=None, restart_after_deploy=False, request_reinforcements=True,
                    donate_reinforcements=False):
    if not minimums or any(key not in RESOURCES or value < 0 for key, value in minimums.items()):
        raise ValueError('请指定至少一项非负资源门槛')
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
        skipped = candidate = None
        last_skip_at = 0.0
        loot_reads = 0
        restart = False
        for phase, expected, target, target_jitter, timeout in steps:
            if candidate is not None and phase != 'PREVIEW':
                continue
            deadline = time.monotonic() + timeout
            while time.monotonic() < deadline:
                frame = device.screenshot()
                if frame is None or frame.shape != (900, 1600, 3):
                    return dict(status='UNSUPPORTED_SIZE', phase=phase)
                observation = inspect_opponent(frame, include_loot=True, previous=candidate)
                state = observation['state']
                if state == 'OPPONENT_PREVIEW':
                    multiplier = Decimal(str(observation['multiplier']))
                    observation['minimums'] = {
                        key: math.ceil(value * multiplier) for key, value in minimums.items()
                    }
                if state == 'OPPONENT_PREVIEW' and phase != 'PREVIEW':
                    if record:
                        record('PREVIEW', observation, frame)
                    candidate = observation
                    break
                if record:
                    record(phase, observation, frame)
                if state == 'IN_BATTLE':
                    return dict(status='IN_BATTLE', phase=phase)
                if state == 'HOME' and phase in ('CONFIRM', 'PREVIEW'):
                    return dict(status='RETURNED_HOME', phase=phase)
                if state != expected and phase in ('HOME', 'MENU', 'CONFIRM'):
                    interrupt_record = (lambda s, img: record(phase, s, img)) if record else None
                    if handle_interrupt(device, frame, record=interrupt_record, counters=interrupt_counters) is not None:
                        restart = True
                        break
                elif state == 'UNKNOWN' and phase == 'PREVIEW':
                    interrupt_record = (lambda s, img: record(phase, s, img)) if record else None
                    if handle_interrupt(device, frame, record=interrupt_record, counters=interrupt_counters) is not None:
                        restart = True
                        break
                if time.monotonic() >= deadline:
                    return dict(status='TIMEOUT', phase=phase)
                if state == 'SEARCHING':
                    skipped = None
                    loot_reads = 0
                if state != 'OPPONENT_PREVIEW':
                    candidate = None
                if state == expected:
                    if target is None:
                        loot = observation.get('loot') or {}
                        unchanged = loot == skipped
                        missing = [key for key in minimums if loot.get(key) is None]
                        if (unchanged or missing) and detect_disconnect(frame) is not None:
                            interrupt_record = (lambda s, img: record(phase, s, img)) if record else None
                            if handle_interrupt(device, frame, record=interrupt_record, counters=interrupt_counters) is not None:
                                restart = True
                                break
                            candidate = None
                            sleep_jitter(0.45, 0.12)
                            continue
                        if unchanged and time.monotonic() - last_skip_at < NEXT_RETRY_DELAY:
                            candidate = None
                            sleep_jitter(0.45, 0.12)
                            continue
                        loot_reads += 1
                        stable = candidate is not None and all(
                            candidate['loot'].get(key) == loot.get(key) for key in minimums
                        )
                        if unchanged:
                            logger.info('点击后资源未变化，重试换人')
                        elif missing:
                            logger.info('未读到所需资源 %s，跳过当前对手', ', '.join(missing))
                        elif not stable and loot_reads < MAX_LOOT_READS:
                            candidate = observation
                            sleep_jitter(0.45, 0.12)
                            continue
                        elif not stable:
                            logger.info('连续 %d 次资源读数不稳定，跳过当前对手', loot_reads)
                        elif all(loot[key] >= value for key, value in observation['minimums'].items()):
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
                                    loot_reads = 0
                                    skip_count += 1
                                    if on_skip:
                                        on_skip(skip_count)
                                    skipped = after.get('loot') or loot
                                    candidate = None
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
                                logger.info('下兵前掉线已重连回营，重新开始搜索对手')
                                restart = True
                                break
                            except ValueError as error:
                                return dict(status='DEPLOY_FAILED', phase='BATTLE', loot=loot, reason=str(error))
                            return dict(status='DEPLOYED', phase='BATTLE', loot=loot)
                        if max_skips is not None and skip_count >= max_skips:
                            exit_preview(device)
                            return dict(status='LIMIT', phase='PREVIEW', loot=loot, skip_count=skip_count)
                        device.tap(*observation['next_button'], jitter=BUTTON_JITTER)
                        last_skip_at = time.monotonic()
                        loot_reads = 0
                        skip_count += 1
                        if on_skip:
                            on_skip(skip_count)
                        skipped = loot
                        candidate = None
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
