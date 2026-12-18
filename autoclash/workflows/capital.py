"""Follow clan capital raids across game restarts until attempts run out."""

import logging
import random
import time

import cv2

from autoclash.device.jitter import sleep_jitter
from autoclash.vision.battle import UnitType
from autoclash.vision.capital import (
    balloon, capital_army, capital_home, capital_state, districts, raid_chances,
    raid_points, selection_matches,
)
from autoclash.vision.hud_ocr import read_label
from autoclash.workflows.interrupt import handle_interrupt
from autoclash.workflows.reconnect import reconnect


logger = logging.getLogger(__name__)
MAP_ENTRY_STATES = ('NEXT_RAID', 'CAPITAL', 'RAID_MAP')
START_STATES = ('HOME', 'RAID_RESULT', *MAP_ENTRY_STATES)
CARD_JITTER = (11, 14)
SPELL_JITTER = (10, 10)
DISTRICT_JITTER = (14, 10)
BALLOON_JITTER = (12, 10)
BUTTON_JITTER = (22, 12)
CORNER_JITTER = (18, 12)
SWIPE_JITTER = (24, 12)
SWIPE_DURATION_JITTER = 70


def _wait(device, expected, timeout=18):
    states = (expected,) if isinstance(expected, str) else expected
    deadline = time.monotonic() + timeout
    counters = {}
    while time.monotonic() < deadline:
        sleep_jitter(0.6, 0.15)
        frame = device.screenshot()
        state = capital_state(frame)
        if state in states:
            return frame
        if handle_interrupt(device, frame, counters=counters) is not None:
            deadline = time.monotonic() + timeout
    raise ValueError(f'等待都城页面超时：{expected}')


def _scroll(device, frame, down):
    start, end = (250, 638) if down else (638, 250)
    device.swipe(
        813, start, 813, end, 650,
        start_jitter=SWIPE_JITTER, end_jitter=SWIPE_JITTER,
        duration_jitter=SWIPE_DURATION_JITTER,
    )
    sleep_jitter(0.55, 0.12)
    current = _wait(device, 'RAID_MAP')
    before = frame[150:688:6, 375:1219:6]
    after = current[150:688:6, 375:1219:6]
    moved = cv2.mean(cv2.absdiff(before, after))[1] > 10
    return current, moved


def _choose_district(device, frame):
    for down in (True, False):
        for step in range(7):
            choices = districts(frame)
            logger.info('当前可进攻区域：%s', choices)
            if choices:
                best, point = max(choices, key=lambda choice: choice[0])
                logger.info('选择摧毁率 %d%% 的区域：%s', best, point)
                device.tap(*point, jitter=DISTRICT_JITTER)
                for _ in range(2):
                    selected = _wait(device, 'SELECTED')
                    if selection_matches(frame, point, selected, best):
                        return best
                raise ValueError('选中区域的摧毁率与目标不符，取消进攻')
            if step == 6:
                break
            frame, moved = _scroll(device, frame, down)
            if not moved:
                break
    raise ValueError('没有识别到摧毁率低于 100% 的区域')


def _deploy(device, rng):
    deadline = time.monotonic() + 30
    while True:
        frame = device.screenshot()
        try:
            army = capital_army(frame)
            if not any(count for _, count in army.values()):
                raise ValueError('没有可投放的兵种或法术')
            troops, spells = raid_points(frame, rng, army)
            break
        except ValueError as error:
            logger.info('本帧未下兵：%s', error)
            state = capital_state(frame)
            if state == 'RAID_RESULT':
                return frame
            if state == 'HOME':
                raise ValueError('确认进攻后返回家乡，未下兵') from error
            if time.monotonic() >= deadline:
                raise ValueError(f'未找到可下兵区域：{state}，{error}') from error
    for _ in range(4):
        points = {UnitType.TROOP: iter(troops), UnitType.SPELL: iter(spells)}
        for name, (card, count) in army.items():
            logger.info('%s ×%d 位置=%s 相似度=%.3f', name, count, card.center, card.score)
            if not count:
                continue
            device.tap(*card.center, jitter=CARD_JITTER, rng=rng)
            tap_jitter = SPELL_JITTER if card.kind == UnitType.SPELL else None
            for _ in range(count):
                device.tap(*next(points[card.kind]), jitter=tap_jitter, rng=rng)
                sleep_jitter(0.185, 0.065, rng=rng)
        sleep_jitter(0.45, 0.10, rng=rng)
        for attempt in range(3):
            frame = device.screenshot()
            state = capital_state(frame)
            if state == 'UNKNOWN':
                frame = _wait(device, ('BATTLE', 'RAID_RESULT'))
                state = capital_state(frame)
            if state == 'RAID_RESULT':
                return frame
            if state != 'BATTLE':
                raise ValueError('未确认仍在都城战斗，不重启游戏')
            try:
                updated = capital_army(frame)
                if updated.keys() != army.keys():
                    raise ValueError('投放前后匹配到的都城卡槽不一致，不重启游戏')
                if any(count > army[name][1] for name, (_, count) in updated.items()):
                    raise ValueError('投放后识别数量异常增加')
                army = updated
                break
            except ValueError as error:
                if attempt == 2:
                    raise
                logger.info('投放后卡槽状态不明，重新取帧：%s', error)
        if not any(count for _, count in army.values()):
            return None
    remaining = {name: count for name, (_, count) in army.items() if count}
    raise ValueError(f'兵种或法术未放完，不重启游戏：{remaining}')


def _recover_home(device, frame):
    result = reconnect(device, frame=frame)
    if result == 'NO_DIALOG':
        return None
    if result != 'HOME':
        raise ValueError(f'重连后未确认家乡：{result}')
    logger.info('重连成功，重新定位家乡视角')
    return device.screenshot()


def _prepare_home(device, frame, *, allow_reconnect=True):
    def view(image):
        field = cv2.cvtColor(image[156:656, 275:1325], cv2.COLOR_BGR2GRAY)
        return cv2.resize(field, (336, 160), interpolation=cv2.INTER_AREA)

    previous = view(frame)
    for stage in ('缩至最小', '滑至底部'):
        for attempt in range(1, 6):
            logger.info('家乡视角：%s %d/5', stage, attempt)
            if stage == '缩至最小':
                device.zoom('out', center_jitter=(24, 18), radius_jitter=16, duration_jitter=50)
            else:
                device.swipe(
                    800, 613, 800, 188, 600,
                    start_jitter=SWIPE_JITTER, end_jitter=SWIPE_JITTER,
                    duration_jitter=SWIPE_DURATION_JITTER,
                )
            sleep_jitter(0.8, 0.15)
            frame = device.screenshot()
            if not capital_home(frame):
                recovered = _recover_home(device, frame) if allow_reconnect else None
                if recovered is not None:
                    return _prepare_home(device, recovered, allow_reconnect=False)
                frame = _wait(device, 'HOME', timeout=6)
            current = view(frame)
            stable = (cv2.absdiff(previous, current) < 15).mean() >= 0.90
            previous = current
            if stable:
                break
        else:
            raise ValueError(f'无法确认家乡已{stage}，停止寻找热气球')
    return frame


def _enter_capital(device, frame):
    frame = _prepare_home(device, frame)
    chances, point = balloon(frame)
    if point is None:
        chances, point = balloon(_wait(device, 'HOME', timeout=6))
    if point is None:
        raise ValueError('未识别到热气球剑标')
    if chances == 0:
        return None
    logger.info('热气球剩余次数：%s', chances if chances is not None else '以突袭地图为准')
    device.tap(*point, jitter=BALLOON_JITTER)
    return _wait(device, MAP_ENTRY_STATES)


def _open_raid_map(device, frame):
    state = capital_state(frame)
    if state == 'NEXT_RAID':
        logger.info('都城进度弹窗，点击下次突袭')
        device.tap(800, 806, jitter=BUTTON_JITTER)
        frame = _wait(device, ('CAPITAL', 'RAID_MAP'))
        state = capital_state(frame)
    if state == 'CAPITAL':
        device.tap(1494, 794, jitter=CORNER_JITTER)
        return _wait(device, 'RAID_MAP')
    if state != 'RAID_MAP':
        raise ValueError('未确认突袭地图入口')
    return frame


def _return_home(device):
    device.tap(103, 813, jitter=CORNER_JITTER)
    frame = _wait(device, 'CAPITAL')
    if '回营' not in read_label(frame[819:863, 58:150]):
        raise ValueError('未识别到都城回营按钮')
    device.tap(103, 813, jitter=CORNER_JITTER)
    _wait(device, 'HOME', timeout=45)


def raid_once(device, *, rng=None, record=None, on_attack=None):
    rng = rng if rng is not None else random.SystemRandom()
    frame = device.screenshot()
    state = capital_state(frame)
    if state == 'UNKNOWN':
        frame = _recover_home(device, frame)
        if frame is None:
            frame = _wait(device, START_STATES, timeout=8)
        state = capital_state(frame)
    if record:
        record({'state': state}, frame)
    targets = []
    while True:
        if state == 'HOME':
            frame = _enter_capital(device, frame)
            if frame is None:
                if not targets:
                    return {'status': 'NO_CHANCES'}
                break
        elif state == 'RAID_RESULT':
            logger.info('都城结算，点击地图返回突袭界面')
            if record:
                record({'state': 'RAID_RESULT'}, frame)
            device.tap(800, 778, jitter=BUTTON_JITTER)
            frame = _wait(device, MAP_ENTRY_STATES)
        frame = _open_raid_map(device, frame)
        chances = raid_chances(frame)
        if chances is None:
            frame = _wait(device, 'RAID_MAP')
            chances = raid_chances(frame)
        if chances is None:
            raise ValueError('未识别到突袭地图右下角次数，停止操作')
        logger.info('突袭地图剩余次数：%d', chances)
        if record:
            record({'state': 'RAID_MAP', 'chances': chances}, frame)
        if chances == 0:
            _return_home(device)
            break
        if len(targets) >= 6:
            raise ValueError('已执行 6 次突袭，停止重复进攻')
        targets.append(_choose_district(device, frame))
        device.tap(944, 797, jitter=BUTTON_JITTER)
        _wait(device, 'CONFIRM')
        device.tap(1319, 519, jitter=BUTTON_JITTER)
        frame = _deploy(device, rng)
        if on_attack:
            on_attack(len(targets))
        if frame is None:
            logger.info('兵种与法术均已耗尽，重新启动游戏')
            device.restart_game()
            frame = _wait(device, START_STATES, timeout=90)
        elif record:
            record({'state': 'RAID_RESULT'}, frame)
        state = capital_state(frame)
    return {'status': 'HOME', 'target_percents': targets}
