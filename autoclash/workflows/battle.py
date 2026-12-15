"""Prepare the field and deploy the army along one edge."""

import logging
import random
import time

import cv2
import numpy as np

from autoclash.vision.battle import (
    MissingDeploymentArea,
    UnitType,
    battle_cards,
    card_count,
    deployment_mask,
    deployment_region,
    match_card,
    totem_points,
    unit_deployed,
)
from autoclash.vision.battle_end import destruction_percent, event_currency, exit_control, reward_layout
from autoclash.vision.opponent import inspect_opponent
from autoclash.workflows.chest import dismiss_rating


logger = logging.getLogger(__name__)
STALL_SECONDS = 20


def _collect_rewards(device, frame, record):
    selected = set()
    deadline = time.monotonic() + 12
    while time.monotonic() < deadline:
        layout = reward_layout(frame)
        if not layout:
            return frame
        if layout not in selected:
            choice = event_currency(frame, layout)
            if choice:
                currency, point = choice
                logger.info('选择%s：%s', currency, point)
                device.tap(*point)
                selected.add(layout)
                if record:
                    record('BATTLE', dict(state=layout, currency=currency, point=point), frame)
        time.sleep(0.4)
        frame = device.screenshot()
    raise ValueError('活动奖励未识别或选择后弹窗未关闭')


def _wait_for_return(device, record, frame=None, *, event_rewards=False):
    deadline = time.monotonic() + 210
    previous = None
    unchanged_since = None
    samples = 0
    last_action = None
    while time.monotonic() < deadline:
        if frame is None:
            frame = device.screenshot()
        if event_rewards and reward_layout(frame):
            previous = None
            frame = _collect_rewards(device, frame, record)
        control = exit_control(frame)
        if control is None and dismiss_rating(device, frame=frame):
            previous = None
            frame = None
            continue
        action = None
        if control == 'RETURN_HOME':
            action = 'RETURN_HOME', (1280, 1240)
        elif control == 'CONFIRM_END' and last_action != 'CONFIRM_END':
            action = 'CONFIRM_END', (1558, 930)
        elif last_action is None:
            percent = destruction_percent(frame)
            if percent is None or inspect_opponent(frame)['state'] != 'IN_BATTLE':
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
                    action = 'END_BATTLE', (183, 1128)
        if action:
            last_action, point = action
            logger.info('战斗收尾：%s %s', last_action, point)
            device.tap(*point)
            if record:
                record('BATTLE', dict(state=last_action, point=point), frame)
            if last_action == 'RETURN_HOME':
                return
            deadline = time.monotonic() + 30
        frame = None
        time.sleep(0.6 if last_action else 1.5)
    raise ValueError('等待战斗结算或回营按钮超时')


def _prepare_field(device, rng, record):
    previous = None
    for attempt in range(1, 5):
        logger.info('缩小地图 %d/4', attempt)
        device.pinch(1280, 670, 800, 75, 450)
        time.sleep(0.7)
        frame = device.screenshot()
        if record:
            record('BATTLE', dict(state='ZOOM', attempt=attempt), frame)
        field = cv2.cvtColor(frame[240:1040, 480:2080], cv2.COLOR_BGR2GRAY)
        view = cv2.resize(field, (400, 200), interpolation=cv2.INTER_AREA)
        if view.std() < 12:
            raise ValueError('战场画面缺少可辨识细节')
        if previous is not None and np.mean(cv2.absdiff(previous, view) < 15) >= 0.9:
            break
        previous = view
    else:
        raise ValueError('无法确认缩放已稳定')
    direction, horizontal, vertical = rng.choice((('右', 1, 0), ('左', -1, 0), ('下', 0, 1), ('上', 0, -1)))
    distance = rng.randint(100, 180)
    logger.info('向%s滑动一次，距离 %d 像素', direction, distance)
    device.swipe(1280, 670, 1280 + horizontal * distance, 670 + vertical * distance, 420)
    time.sleep(0.75)
    frame = device.screenshot()
    if record:
        record('BATTLE', dict(state='AFTER_SWIPE', direction=direction, distance=distance), frame)
    return frame


def _activate_heroes(device, cards, rng, record, *, event_rewards=False):
    heroes = [name for name, card in cards.items() if card.kind == UnitType.HERO and not card.gray]
    rng.shuffle(heroes)
    for name in heroes:
        time.sleep(rng.uniform(3, 9))
        frame = device.screenshot()
        if event_rewards:
            frame = _collect_rewards(device, frame, record)
        if inspect_opponent(frame)['state'] != 'IN_BATTLE':
            logger.info('无法确认仍在战斗，停止释放技能')
            return
        center, row = cards[name].center
        portrait = frame[row - 20:row + 30, center - 30:center + 30]
        if np.mean(np.ptp(portrait, axis=2) > 22) < 0.08:
            logger.info('%s头像已变灰，跳过技能', name)
            continue
        point = (center + rng.randint(-18, 18), row + rng.randint(-22, 22))
        logger.info('点击%s技能：%s', name, point)
        device.tap(*point)
        if record:
            record('BATTLE', dict(state='HERO_SKILL', unit=name, point=point), frame)


def _finish_deployment(device, frame, cards, templates, rng, record, area_frame=None, mask=None, *, event_rewards=False):
    name = '图腾法术'
    if name in cards and cards[name].kind == UnitType.SPELL and not cards[name].gray:
        try:
            card = match_card(frame, name, templates[name])
            count = card_count(frame, card)
            if count and mask is None:
                area_frame = frame
                mask = deployment_mask(frame)
            points = totem_points(area_frame, mask, count) if count else []
            if len(points) < count:
                logger.info('中心附近仅找到 %d 个可靠落点，剩余图腾法术 %d 个', len(points), count)
        except ValueError as error:
            logger.info('跳过图腾法术：%s', error)
            points = []
        if points:
            if inspect_opponent(frame)['state'] != 'IN_BATTLE':
                return
            device.tap(*card.center)
            time.sleep(rng.uniform(0.22, 0.50))
            for index, point in enumerate(points, 1):
                current = device.screenshot()
                if event_rewards:
                    current = _collect_rewards(device, current, record)
                if inspect_opponent(current)['state'] != 'IN_BATTLE':
                    return
                center, row = card.center
                portrait = current[row - 20:row + 30, center - 30:center + 30]
                if np.mean(np.ptp(portrait, axis=2) > 22) < 0.08:
                    logger.info('图腾法术已耗尽，停止施放')
                    break
                logger.info('施放图腾法术 %d/%d：%s', index, count, point)
                device.tap(*point)
                time.sleep(rng.uniform(0.12, 0.32))
            if record:
                record('BATTLE', dict(state='AFTER_TOTEM', points=points), device.screenshot())
    _activate_heroes(device, cards, rng, record, event_rewards=event_rewards)


def deploy_once(device, frame, templates, *, rng=None, record=None, event_rewards=False):
    if frame is None or frame.shape != (1440, 2560, 3):
        raise ValueError('需要 2560×1440 战斗截图')
    if exit_control(frame) or (event_rewards and reward_layout(frame)):
        return _wait_for_return(device, record, frame, event_rewards=event_rewards)
    _deploy_army(device, frame, templates, rng, record, event_rewards=event_rewards)
    _wait_for_return(device, record, event_rewards=event_rewards)


def _deploy_army(device, frame, templates, rng, record, *, event_rewards=False):
    rng = rng if rng is not None else random.SystemRandom()
    cards = battle_cards(frame, templates)
    troops = [name for name, card in cards.items() if card.kind == UnitType.TROOP]
    heroes = [name for name, card in cards.items() if card.kind == UnitType.HERO]
    machines = [name for name, card in cards.items() if card.kind == UnitType.SIEGE]
    rng.shuffle(heroes)
    order = troops + heroes + machines
    if not order:
        raise ValueError('未识别到可部署的兵种、英雄或攻城机器')
    if inspect_opponent(frame)['state'] == 'IN_BATTLE':
        if heroes and all(cards[name].gray for name in heroes):
            logger.info('所有英雄技能均不可用，停止操作')
            return
        if all(unit_deployed(frame, cards[name]) for name in order):
            return _finish_deployment(device, frame, cards, templates, rng, record, event_rewards=event_rewards)
    pending = [(name, cards[name], card_count(frame, cards[name])) for name in order
               if not unit_deployed(frame, cards[name])]
    if not pending:
        return
    frame = _prepare_field(device, rng, record)
    if inspect_opponent(frame)['state'] not in ('OPPONENT_PREVIEW', 'IN_BATTLE'):
        raise ValueError('无法确认战斗界面，停止选兵')
    device.tap(*pending[0][1].center)
    area_tap = None
    while True:
        try:
            mask = deployment_mask(frame)
            region = deployment_region(mask, rng=rng)
            area_frame = frame
            break
        except MissingDeploymentArea:
            if area_tap is not None and inspect_opponent(frame)['state'] not in ('OPPONENT_PREVIEW', 'IN_BATTLE'):
                raise ValueError('无法确认战斗界面，停止点图')
            area_tap = (rng.randint(900, 1660), rng.randint(420, 850))
            logger.info('点击地图触发部署区域显示：%s', area_tap)
            device.tap(*area_tap)
            time.sleep(0.2)
            frame = device.screenshot()
    rows, columns = np.nonzero(region)
    logger.info('选定随机下兵区域，共 %d 个可选像素，下兵顺序：%s', len(rows), ' -> '.join(order))

    deployed = set(order) - {name for name, _, _ in pending}

    def _pending_units(current_frame):
        pending = []
        for name in order:
            if name in deployed:
                continue
            if cards[name].kind.single and unit_deployed(current_frame, cards[name]):
                deployed.add(name)
                continue
            try:
                card = match_card(current_frame, name, templates[name])
            except ValueError:
                if record:
                    record('BATTLE', dict(state='UNMATCHED', unit=name), current_frame)
                raise
            if unit_deployed(current_frame, card):
                deployed.add(name)
                continue
            pending.append((name, card, card_count(current_frame, card)))
        return pending

    for round_index in range(1, 6):
        if round_index > 1:
            pending = _pending_units(frame)
        if not pending:
            logger.info('全部兵种和英雄已放置完成')
            break
        logger.info('第 %d 轮下兵：%s', round_index,
                    ', '.join(f'{name}×{count}' for name, _, count in pending))
        for unit_index, (name, card, count) in enumerate(pending):
            if unit_index > 0:
                time.sleep(rng.uniform(0.25, 0.65))
            if round_index > 1 or unit_index > 0:
                card_point = (card.center[0] + rng.randint(-18, 18),
                              card.center[1] + rng.randint(-22, 22))
                device.tap(*card_point)
                time.sleep(rng.uniform(0.22, 0.50))
            for attempt in range(1, count + 1):
                choice = rng.randrange(len(rows))
                point = (int(columns[choice]), int(rows[choice]))
                logger.info('第 %d 轮 %s 第 %d/%d 次放置：%s',
                            round_index, name, attempt, count, point)
                device.tap(*point)
                if attempt < count:
                    time.sleep(rng.uniform(0.12, 0.32))
        if record and round_index == 1 and area_tap is not None:
            record('BATTLE', dict(state='AFTER_AREA_TAP', point=area_tap), area_frame)
        time.sleep(rng.uniform(0.45, 0.75))
        frame = device.screenshot()
        if event_rewards:
            frame = _collect_rewards(device, frame, record)
        if exit_control(frame):
            return
        if record:
            record('BATTLE', dict(state='AFTER_ROUND', round=round_index,
                                  units=[name for name, _, _ in pending]), frame)
    else:
        leftover = _pending_units(frame)
        if leftover:
            names = ', '.join(f'{name}×{count}' for name, _, count in leftover)
            raise ValueError(f'多轮放置后仍有未下完单位：{names}')
    if record:
        time.sleep(0.6)
        frame = device.screenshot()
        record('BATTLE', dict(state='AFTER_DEPLOY'), frame)
    _finish_deployment(device, frame, cards, templates, rng, record, area_frame, mask, event_rewards=event_rewards)
