"""Search from home until an opponent meets the requested loot minimums."""

import time

from autoclash.vision.battle_end import end_button_visible, exit_control
from autoclash.vision.hud_ocr import is_home
from autoclash.vision.opponent import inspect_opponent
from autoclash.workflows.battle import deploy_once


RESOURCES = ('gold', 'elixir', 'dark_elixir')


def exit_preview(device):
    frame = device.screenshot()
    if not end_button_visible(frame) or inspect_opponent(frame)['state'] != 'OPPONENT_PREVIEW':
        raise ValueError('未确认仍处于对手预览，停止退出操作')
    device.tap(183, 1128)
    deadline = time.monotonic() + 30
    confirmed = returning = False
    while time.monotonic() < deadline:
        time.sleep(0.5)
        frame = device.screenshot()
        if is_home(frame):
            return
        control = exit_control(frame)
        if control == 'CONFIRM_END' and not confirmed and not returning:
            device.tap(1558, 930)
            confirmed = True
        elif control == 'RETURN_HOME' and not returning:
            device.tap(1280, 1240)
            returning = True
    raise ValueError('退出对手预览后未确认回到家乡')


def search_opponent(device, minimums, templates, *, record=None, event_rewards=False,
                    max_skips=None, on_skip=None):
    if not minimums or any(key not in RESOURCES or value < 0 for key, value in minimums.items()):
        raise ValueError('请指定至少一项非负资源门槛')
    if max_skips is not None and max_skips < 0:
        raise ValueError('最大换人次数不能为负数')
    skip_count = 0
    skipped = candidate = None
    steps = (
        ('HOME', 'HOME', (165, 1250), 12),
        ('MENU', 'SEARCH_MENU', (390, 1045), 10),
        ('CONFIRM', 'ARMY_CONFIRM', (2260, 1284), 15),
        ('PREVIEW', 'OPPONENT_PREVIEW', None, 60),
    )
    for phase, expected, target, timeout in steps:
        if candidate is not None and phase != 'PREVIEW':
            continue
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            frame = device.screenshot()
            if frame is None or frame.shape != (1440, 2560, 3):
                return dict(status='UNSUPPORTED_SIZE', phase=phase)
            observation = inspect_opponent(frame, include_loot=True)
            state = observation['state']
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
            if time.monotonic() >= deadline:
                return dict(status='TIMEOUT', phase=phase)
            if state == 'SEARCHING':
                skipped = None
            if state != 'OPPONENT_PREVIEW':
                candidate = None
            if state == expected:
                if target is None:
                    loot = observation.get('loot') or {}
                    if loot == skipped or any(loot.get(key) is None for key in minimums):
                        candidate = None
                        time.sleep(0.45)
                        continue
                    if candidate is None or any(candidate['loot'].get(key) != loot[key] for key in minimums):
                        candidate = observation
                        time.sleep(0.45)
                        continue
                    if all(loot[key] >= value for key, value in minimums.items()):
                        try:
                            deploy_once(device, frame, templates, record=record, event_rewards=event_rewards)
                        except ValueError as error:
                            return dict(status='DEPLOY_FAILED', phase='BATTLE', loot=loot, reason=str(error))
                        return dict(status='DEPLOYED', phase='BATTLE', loot=loot)
                    if max_skips is not None and skip_count >= max_skips:
                        exit_preview(device)
                        return dict(status='LIMIT', phase='PREVIEW', loot=loot, skip_count=skip_count)
                    device.tap(*observation['next_button'])
                    skip_count += 1
                    if on_skip:
                        on_skip(skip_count)
                    skipped = loot
                    candidate = None
                    deadline = time.monotonic() + timeout
                    time.sleep(0.45)
                    continue
                device.tap(*target)
                time.sleep(0.45)
                break
            if phase == 'HOME' and state != 'UNKNOWN':
                return dict(status='NOT_HOME', phase=phase)
            time.sleep(0.45)
        else:
            return dict(status='TIMEOUT', phase=phase)
