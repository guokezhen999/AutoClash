"""Follow clan capital raids across game restarts until attempts run out."""

import logging
import random
import time

from autoclash.device.jitter import sleep_jitter
from autoclash.vision.battle import UnitType
from autoclash.vision.capital import (
    balloon, capital_army, capital_coins, capital_home, capital_peak_entry, capital_state,
    districts, next_raid_close_point, raid_chances, raid_points, return_home_button,
    treasury_button, treasury_close_point, treasury_contribute_ready, treasury_menu_item,
)
from autoclash.workflows._common import (
    CLOSE_JITTER,
    grayscale_view,
    poll_state,
    region_moved,
    views_stable,
    zoom_out_home,
)
from autoclash.workflows.interrupt import (
    ReconnectedToHome,
    consume_reconnect,
    handle_interrupt,
    reconnect_retry_status,
)
from autoclash.workflows.reconnect import reconnect


logger = logging.getLogger(__name__)
DEFAULT_DONATE_THRESHOLD = 25000
MAX_RAIDS = 6
DEPLOY_TIMEOUT = 240  # Includes the opening countdown and the full battle.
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


def _wait(device, expected, *, timeout=120, zoom_on_home=False):
    states = (expected,) if isinstance(expected, str) else expected
    last_state = None
    last_log = time.monotonic()

    def on_miss(active_states, screen):
        nonlocal last_state, last_log
        state = screen['state']
        now = time.monotonic()
        if state != last_state or now - last_log >= 5.0:
            logger.info('等待都城页面 %s，当前画面：%s', active_states, state)
            last_state = state
            last_log = now

    matched, frame, screen = poll_state(
        device,
        states,
        lambda img, _active: {'state': capital_state(img)},
        timeout=timeout,
        interval=(0.6, 0.15),
        on_miss=on_miss,
        sleep_first=True,
        interrupt_handler=handle_interrupt,
        sleep_fn=sleep_jitter,
    )
    if matched:
        if zoom_on_home and screen['state'] == 'HOME':
            zoom_out_home(device)
            return _wait(device, 'HOME', timeout=timeout)
        return frame
    raise ValueError(f'等待都城页面 {states} 超时，最后画面：{screen["state"]}')


def _scroll(device, frame, down):
    start, end = (250, 638) if down else (638, 250)
    device.swipe(
        813, start, 813, end, 650,
        start_jitter=SWIPE_JITTER, end_jitter=SWIPE_JITTER,
        duration_jitter=SWIPE_DURATION_JITTER,
    )
    sleep_jitter(0.55, 0.12)
    current = _wait(device, 'RAID_MAP')
    moved = region_moved(frame, current, (375, 150, 1219, 688), step=6, channel=1, threshold=10, strict=True)
    return current, moved


def _choose_district(device, frame, *, record=None):
    for down in (True, False):
        for step in range(7):
            choices = districts(frame)
            logger.info('当前可进攻区域：%s', choices)
            if choices:
                best, point = max(choices, key=lambda choice: choice[0])
                logger.info('选择摧毁率 %d%% 的区域：%s', best, point)
                device.tap(*point, jitter=DISTRICT_JITTER)
                selected = _wait(device, 'SELECTED')
                if record:
                    record({'state': 'SELECTED', 'percent': best}, selected)
                return best
            if step == 6:
                break
            frame, moved = _scroll(device, frame, down)
            if not moved:
                break
    raise ValueError('没有识别到摧毁率低于 100% 的区域')


def _deploy(device, rng, *, record=None):
    frame = _wait(device, ('BATTLE', 'RAID_RESULT'))
    state = capital_state(frame)
    if record:
        record({'state': state}, frame)
    if state == 'RAID_RESULT':
        return frame
    army = capital_army(frame)
    if not any(count for _, count in army.values()):
        raise ValueError('没有可投放的兵种或法术')
    # The orange map border can disappear after the first troop is deployed.
    opening_frame = frame
    previous = None
    round_index = 0
    deadline = time.monotonic() + DEPLOY_TIMEOUT
    while True:
        round_index += 1
        troops, spells = raid_points(opening_frame, rng, army, previous=previous)
        previous = troops, spells
        points = {UnitType.TROOP: iter(troops), UnitType.SPELL: iter(spells)}
        for name, (card, count) in army.items():
            if not count:
                continue
            logger.info('%s ×%d 位置=%s 相似度=%.3f', name, count, card.center, card.score)
            device.tap(*card.center, jitter=CARD_JITTER, rng=rng)
            tap_jitter = SPELL_JITTER if card.kind == UnitType.SPELL else None
            for _ in range(count):
                device.tap(*next(points[card.kind]), jitter=tap_jitter, rng=rng)
                sleep_jitter(0.185, 0.065, rng=rng)
        sleep_jitter(0.45, 0.10, rng=rng)
        frame = device.screenshot()
        state = capital_state(frame)
        if state == 'UNKNOWN':
            frame = _wait(device, ('BATTLE', 'RAID_RESULT'))
            state = capital_state(frame)
        if record:
            record({'state': state, 'round': round_index}, frame)
        if state == 'RAID_RESULT':
            return frame
        if state != 'BATTLE':
            raise ValueError(f'未确认仍在都城战斗，不重启游戏：{state}')
        updated = capital_army(frame)
        if updated.keys() != army.keys():
            raise ValueError('投放前后匹配到的都城卡槽不一致，不重启游戏')
        if any(count > army[name][1] for name, (_, count) in updated.items()):
            raise ValueError('投放后识别数量异常增加')
        army = updated
        if not any(count for _, count in army.values()):
            return None
        remaining = {name: count for name, (_, count) in army.items() if count}
        if time.monotonic() >= deadline:
            raise ValueError(f'都城投放超时，仍未结算，不重启游戏：{remaining}')
        logger.info('第 %d 轮投放后剩余 %s，换位置继续投放', round_index, remaining)


def _recover_home(device, frame):
    from autoclash.vision.disconnect import detect_disconnect

    if detect_disconnect(frame) is None:
        return None
    consume_reconnect()
    result = reconnect(device, frame=frame)
    if result == 'NO_DIALOG':
        return None
    if result != 'HOME':
        raise ValueError(f'重连后未确认家乡：{result}')
    logger.info('重连成功，重新定位家乡视角')
    return device.screenshot()


def _prepare_home(device, frame, *, allow_reconnect=True):
    previous = grayscale_view(frame, (275, 156, 1325, 656), (336, 160))
    for stage in ('缩至最小', '滑至底部'):
        for attempt in range(1, 6):
            logger.info('家乡视角：%s %d/5', stage, attempt)
            if stage == '缩至最小':
                zoom_out_home(device)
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
                    raise ReconnectedToHome('定位家乡视角时掉线重连已回到家乡')
                frame = _wait(device, 'HOME')
            if balloon(frame)[1] is not None:
                return frame
            current = grayscale_view(frame, (275, 156, 1325, 656), (336, 160))
            stable = views_stable(previous, current, pixel_diff=15, ratio=0.90)
            previous = current
            if stable:
                break
        else:
            logger.info('家乡视角%s未达到静止阈值，继续检查热气球', stage)
    return frame


def _enter_capital(device, frame, *, record=None, last_chance_used=False):
    for attempt in range(1, 5):
        chances, point = balloon(frame)
        if point is None:
            frame = _prepare_home(device, frame)
            chances, point = balloon(frame)
        if point is None:
            frame = _wait(device, 'HOME')
            chances, point = balloon(frame)
        if point is None:
            if last_chance_used and attempt == 1:
                logger.info('已打完地图显示的最后一次突袭，回营后未发现额外次数')
                return None
            raise ValueError('未识别到热气球剑标')
        if chances == 0:
            return None
        logger.info('热气球剩余次数：%s，点击 %s', chances if chances is not None else '以突袭地图为准', point)
        if record:
            record({'state': 'HOME', 'balloon': list(point), 'chances': chances}, frame)
        device.tap(*point, jitter=BALLOON_JITTER)
        counters = {}
        left_home = False
        for _ in range(6):
            sleep_jitter(0.6, 0.15)
            frame = device.screenshot()
            state = capital_state(frame)
            if state in MAP_ENTRY_STATES:
                return frame
            if handle_interrupt(device, frame, counters=counters, raise_on_reconnect=True) is not None:
                left_home = True
                break
            if state != 'HOME':
                left_home = True
                break
        if left_home:
            return _wait(device, MAP_ENTRY_STATES)
        logger.info('点击热气球后仍停在家乡（%d/4），重新寻找热气球', attempt)
        frame = _prepare_home(device, frame)
    raise ValueError('多次点击热气球未能进入部落都城')


def _close_next_raid(device, frame, *, record=None):
    point = next_raid_close_point(frame)
    logger.info('都城进度弹窗，点击关闭按钮 %s', point)
    if record:
        record({'state': 'NEXT_RAID'}, frame)
    device.tap(*point, jitter=CLOSE_JITTER)
    return _wait(device, ('CAPITAL', 'RAID_MAP'))


def _return_capital_from_peak(device, frame):
    state = capital_state(frame)
    if state == 'CAPITAL_TREASURY':
        device.tap(*treasury_close_point(frame), jitter=CLOSE_JITTER)
        frame = _wait(device, ('CAPITAL_PEAK', 'CAPITAL'))
        state = capital_state(frame)
    if state == 'CAPITAL_PEAK':
        device.tap(103, 813, jitter=CORNER_JITTER)
        frame = _wait(device, 'CAPITAL')
    return frame


def _stable_capital_coins(device, frame, *, record=None):
    previous = capital_coins(frame)
    sleep_jitter(1.2, 0.15)
    frame = device.screenshot()
    if capital_state(frame) == 'NEXT_RAID':
        frame = _close_next_raid(device, frame, record=record)
        previous = None
    coins = capital_coins(frame)
    for _ in range(3):
        if coins is not None and coins == previous:
            return frame, coins
        previous = coins
        sleep_jitter(0.5, 0.10)
        frame = device.screenshot()
        if capital_state(frame) == 'NEXT_RAID':
            frame = _close_next_raid(device, frame, record=record)
            previous = None
        coins = capital_coins(frame)
    return frame, coins


def _donate_coins(device, frame, threshold, *, record=None):
    frame, coins = _stable_capital_coins(device, frame, record=record)
    if record:
        record({'state': 'CAPITAL', 'capital_coins': coins}, frame)
    if coins is None:
        raise ValueError('未识别到右上角都城币')
    if coins <= threshold:
        logger.info('都城币 %d 未超过阈值 %d，直接进攻', coins, threshold)
        return frame, 0
    logger.info('都城币 %d 超过阈值 %d，开始捐献都城币', coins, threshold)
    peak_point = capital_peak_entry(frame)
    device.tap(*peak_point, jitter=DISTRICT_JITTER)
    frame = _wait(device, 'CAPITAL_PEAK')
    if record:
        record({'state': 'CAPITAL_PEAK', 'capital_coins': coins}, frame)

    menu_point = None
    for _ in range(3):
        device.tap(835, 56, jitter=BUTTON_JITTER)
        for _ in range(4):
            sleep_jitter(0.35, 0.08)
            frame = device.screenshot()
            menu_point = treasury_menu_item(frame)
            if menu_point is not None:
                break
        if menu_point is not None:
            break
    if menu_point is None:
        raise ValueError('未在都城之巅菜单找到都城宝库')

    device.tap(*menu_point, jitter=DISTRICT_JITTER)
    btn_point = None
    for _ in range(6):
        sleep_jitter(0.35, 0.08)
        frame = device.screenshot()
        btn_point = treasury_button(frame)
        if btn_point is not None:
            break
    if btn_point is None:
        raise ValueError('未识别到都城大本营宝库按钮')

    device.tap(*btn_point, jitter=DISTRICT_JITTER)
    frame = _wait(device, 'CAPITAL_TREASURY')
    if record:
        record({'state': 'CAPITAL_TREASURY', 'capital_coins': coins}, frame)

    donated = 0
    for _ in range(2):
        if not treasury_contribute_ready(frame):
            break
        device.tap(1195, 800, jitter=BUTTON_JITTER)
        donated = coins
        for _ in range(5):
            sleep_jitter(0.4, 0.08)
            frame = device.screenshot()
            if capital_state(frame) != 'CAPITAL_TREASURY' or not treasury_contribute_ready(frame):
                break
        if capital_state(frame) != 'CAPITAL_TREASURY' or not treasury_contribute_ready(frame):
            break
    if donated:
        logger.info('已捐献都城币 %d，返回部落都城', donated)
    else:
        logger.info('都城宝库贡献按钮不可用，返回部落都城')
    frame = _return_capital_from_peak(device, frame)
    if record:
        record({'state': 'CAPITAL', 'donated': donated}, frame)
    return frame, donated


def _open_raid_map(device, frame):
    for _ in range(2):
        state = capital_state(frame)
        if state == 'NEXT_RAID':
            logger.info('都城进度弹窗，点击下次突袭')
            device.tap(800, 806, jitter=BUTTON_JITTER)
            frame = _wait(device, ('CAPITAL', 'RAID_MAP'))
            state = capital_state(frame)
        if state == 'CAPITAL':
            device.tap(1494, 794, jitter=CORNER_JITTER)
            frame = _wait(device, ('RAID_MAP', 'NEXT_RAID'))
            state = capital_state(frame)
        if state == 'RAID_MAP':
            return frame
    raise ValueError('未确认突袭地图入口')


def _return_home(device, *, from_map=True):
    try:
        if from_map:
            device.tap(103, 813, jitter=CORNER_JITTER)
        for _ in range(3):
            frame = _wait(device, 'CAPITAL')
            point = return_home_button(frame)
            if point is not None:
                logger.info('识别到都城回营按钮，点击 %s', point)
                device.tap(*point, jitter=CORNER_JITTER)
                _wait(device, 'HOME', zoom_on_home=True)
                return
        raise ValueError('未识别到都城回营按钮')
    except ReconnectedToHome:
        return


def raid_once(device, *, rng=None, record=None, on_attack=None,
              donate_threshold=DEFAULT_DONATE_THRESHOLD):
    rng = rng if rng is not None else random.SystemRandom()
    frame = device.screenshot()
    state = capital_state(frame)
    if state == 'UNKNOWN':
        frame = _recover_home(device, frame)
        if frame is None:
            frame = _wait(device, START_STATES)
        state = capital_state(frame)
    if record:
        record({'state': state}, frame)
    targets = []
    donated_total = 0
    last_chance_used = False
    reconnects = 0
    while True:
        try:
            if state == 'RAID_RESULT':
                logger.info('都城结算，点击地图返回突袭界面')
                if record:
                    record({'state': 'RAID_RESULT'}, frame)
                device.tap(800, 778, jitter=BUTTON_JITTER)
                frame = _wait(device, MAP_ENTRY_STATES)
                state = capital_state(frame)
            if len(targets) >= MAX_RAIDS:
                if state == 'NEXT_RAID':
                    frame = _close_next_raid(device, frame, record=record)
                    state = capital_state(frame)
                if state != 'HOME':
                    _return_home(device, from_map=state == 'RAID_MAP')
                logger.info('已完成 %d 次都城突袭，已回营', len(targets))
                break
            if state == 'HOME':
                frame = _enter_capital(device, frame, record=record, last_chance_used=last_chance_used)
                if frame is None:
                    if not targets:
                        return {'status': 'NO_CHANCES'}
                    break
                state = capital_state(frame)
            if donate_threshold is not None:
                if state == 'NEXT_RAID':
                    frame = _close_next_raid(device, frame, record=record)
                    state = capital_state(frame)
                elif state == 'RAID_MAP':
                    chances = raid_chances(frame)
                    if chances == 0:
                        _return_home(device)
                        break
                    device.tap(103, 813, jitter=CORNER_JITTER)
                    frame = _wait(device, ('CAPITAL', 'NEXT_RAID'))
                    state = capital_state(frame)
                    if state == 'NEXT_RAID':
                        frame = _close_next_raid(device, frame, record=record)
                        state = capital_state(frame)
                if state == 'CAPITAL':
                    frame, donated = _donate_coins(device, frame, donate_threshold, record=record)
                    donated_total += donated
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
            percent = _choose_district(device, frame, record=record)
            device.tap(944, 797, jitter=BUTTON_JITTER)
            confirm_frame = _wait(device, 'CONFIRM')
            if record:
                record({'state': 'CONFIRM'}, confirm_frame)
            device.tap(1319, 519, jitter=BUTTON_JITTER)
            frame = _deploy(device, rng, record=record)
            targets.append(percent)
            last_chance_used = chances == 1
            if on_attack:
                on_attack(len(targets))
            if frame is None:
                logger.info('兵种与法术均已耗尽，重新启动游戏')
                device.restart_game()
                frame = _wait(device, START_STATES, zoom_on_home=True)
            state = capital_state(frame)
        except ReconnectedToHome:
            reconnects += 1
            count, cap = reconnect_retry_status(reconnects)
            logger.info('都城进攻中途掉线重连已回到家乡，重新执行流程（第 %d/%d 次重连）',
                        count, cap)
            frame = _wait(device, START_STATES, zoom_on_home=True)
            state = capital_state(frame)
            continue
    return {'status': 'HOME', 'target_percents': targets, 'donated_coins': donated_total}
