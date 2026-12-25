"""Clan Games (部落竞赛) workflow: open caravan, inspect score/tasks, accept or abandon."""

import logging
import random

import cv2

from autoclash.device.jitter import sleep_jitter
from autoclash.vision.clan_games import CHALLENGE_TAB_POS, detect_clan_games
from autoclash.vision.clan_games_catalog import (
    load_clan_games_catalog,
    normalize_clan_games_config,
)
from autoclash.workflows._common import (
    CLOSE_JITTER,
    TOP_LEFT_SWIPES,
    poll_state,
    region_moved,
    tap_with_delay,
)
from autoclash.workflows.interrupt import ReconnectedToHome, handle_interrupt


logger = logging.getLogger(__name__)

ENTRANCE_JITTER = (10, 10)
TAB_JITTER = (14, 8)
CARD_JITTER = (18, 12)
BUTTON_JITTER = (24, 14)
SWIPE_JITTER = (20, 12)
SWIPE_DURATION_JITTER = 60

ENTER_BOARD_DELAY = (0.90, 0.15)
BOARD_SETTLE_DELAY = (0.55, 0.10)
OPEN_DETAIL_DELAY = (0.60, 0.10)
AFTER_START_DELAY = (1.10, 0.15)
AFTER_ABANDON_DELAY = (0.65, 0.10)
AFTER_CONFIRM_DELAY = (0.90, 0.15)
SCROLL_SETTLE_DELAY = (0.70, 0.12)
CLOSE_SETTLE_DELAY = (0.55, 0.10)
START_ABANDON_WAIT_TIMEOUT = 2.5


def _tap(device, point, *, jitter, delay=(0.35, 0.08)):
    tap_with_delay(device, point, jitter=jitter, delay=delay[0], delay_jitter=delay[1], sleep_fn=sleep_jitter)


def _poll_states(device, states, record=None, *, target_tasks=None, include_cards=False,
                 include_points=False, include_score=False, recover_states=None, timeout=10.0,
                 catalog=None):
    return poll_state(
        device,
        states,
        lambda frame, _active: detect_clan_games(
            frame,
            target_tasks=target_tasks,
            include_cards=include_cards,
            include_points=include_points,
            include_score=include_score,
            catalog=catalog,
        ),
        timeout=timeout,
        interval=(0.15, 0.03),
        record=record,
        recover_states=recover_states,
        interrupt_handler=handle_interrupt,
        sleep_fn=sleep_jitter,
    )


def _wait(device, states, record=None, *, target_tasks=None, include_cards=False,
          include_points=False, include_score=False, recover_states=None, timeout=10.0,
          catalog=None):
    matched, frame, screen = _poll_states(
        device, states, record,
        target_tasks=target_tasks, include_cards=include_cards,
        include_points=include_points, include_score=include_score,
        recover_states=recover_states, timeout=timeout, catalog=catalog,
    )
    if matched:
        return frame, screen
    raise ValueError(f'等待部落竞赛界面 {states} 超时，最后识别结果：{screen}')


def _close_clan_games(device, record=None):
    counters = {}
    for _ in range(6):
        frame = device.screenshot()
        screen = detect_clan_games(frame, include_cards=False, include_score=False, include_entrance=False)
        state = screen['state']
        if state == 'HOME':
            if record:
                record(screen, frame)
            return frame
        if state == 'CONFIRM_ABANDON':
            _tap(device, screen['cancel'], jitter=BUTTON_JITTER, delay=CLOSE_SETTLE_DELAY)
            continue
        if screen.get('close'):
            _tap(device, screen['close'], jitter=CLOSE_JITTER, delay=CLOSE_SETTLE_DELAY)
            continue
        if handle_interrupt(device, frame, record=record, counters=counters) is not None:
            continue
        sleep_jitter(0.35, 0.08)
    raise ValueError('关闭部落竞赛界面失败，未能回到家乡')


def _open_board(device, record, *, target_tasks, catalog):
    all_states = ('HOME', 'BOARD', 'COOLDOWN', 'TABS', 'DETAIL_START', 'DETAIL_ABANDON', 'DETAIL_BLOCKED', 'CONFIRM_ABANDON')
    frame, screen = _wait(
        device, all_states, record,
        target_tasks=target_tasks, include_cards=True, include_points=True, include_score=True,
        catalog=catalog,
    )
    entered_from_outside = False
    for _ in range(5):
        state = screen['state']
        if state == 'COOLDOWN':
            return frame, screen
        if state == 'BOARD':
            if entered_from_outside:
                sleep_jitter(*BOARD_SETTLE_DELAY)
                frame, screen = _wait(
                    device, ('BOARD', 'COOLDOWN'), record,
                    target_tasks=target_tasks, include_cards=True, include_points=True, include_score=True,
                    catalog=catalog,
                )
            return frame, screen
        if state == 'CONFIRM_ABANDON':
            _tap(device, screen['cancel'], jitter=BUTTON_JITTER, delay=CLOSE_SETTLE_DELAY)
            frame, screen = _wait(
                device, ('BOARD', 'COOLDOWN', 'DETAIL_ABANDON', 'DETAIL_START', 'HOME'), record,
                target_tasks=target_tasks, include_cards=True, include_points=True, include_score=True,
                catalog=catalog,
            )
            continue
        if state in ('DETAIL_START', 'DETAIL_ABANDON', 'DETAIL_BLOCKED'):
            _tap(device, screen['close'], jitter=CLOSE_JITTER, delay=CLOSE_SETTLE_DELAY)
            frame, screen = _wait(
                device, ('BOARD', 'COOLDOWN', 'HOME'), record,
                target_tasks=target_tasks, include_cards=True, include_points=True, include_score=True,
                catalog=catalog,
            )
            continue
        if state == 'TABS':
            entered_from_outside = True
            _tap(device, screen['target'], jitter=TAB_JITTER, delay=ENTER_BOARD_DELAY)
            frame, screen = _wait(
                device, ('BOARD', 'COOLDOWN'), record,
                target_tasks=target_tasks, include_cards=True, include_points=True, include_score=True,
                recover_states=all_states, catalog=catalog,
            )
            continue
        if state == 'HOME':
            if not screen.get('target'):
                for swipe in TOP_LEFT_SWIPES:
                    device.swipe(
                        *swipe,
                        start_jitter=SWIPE_JITTER, end_jitter=SWIPE_JITTER,
                        duration_jitter=SWIPE_DURATION_JITTER,
                    )
                    sleep_jitter(0.55, 0.10)
                    frame, screen = _wait(device, ('HOME',), record, catalog=catalog)
                    if screen.get('target'):
                        break
            if not screen.get('target'):
                return None, None
            entered_from_outside = True
            _tap(device, screen['target'], jitter=ENTRANCE_JITTER, delay=ENTER_BOARD_DELAY)
            frame, screen = _wait(
                device, ('BOARD', 'COOLDOWN', 'TABS'), record,
                target_tasks=target_tasks, include_cards=True, include_points=True, include_score=True,
                recover_states=all_states, catalog=catalog,
            )
    raise ValueError(f'未能打开部落竞赛挑战界面，最后识别结果：{screen}')


def _scroll_board(device, before_frame, record, *, start_y, end_y, target_tasks=None,
                  include_cards=True, include_points=True, include_score=True, catalog=None):
    device.swipe(
        970, start_y, 970, end_y, 480,
        start_jitter=SWIPE_JITTER, end_jitter=SWIPE_JITTER,
        duration_jitter=SWIPE_DURATION_JITTER,
    )
    sleep_jitter(*SCROLL_SETTLE_DELAY)
    frame, screen = _wait(
        device, ('BOARD',), record,
        target_tasks=target_tasks, include_cards=include_cards,
        include_points=include_points, include_score=include_score,
        catalog=catalog,
    )
    moved = region_moved(before_frame, frame, (580, 150, 1360, 660), step=6, channel=1, threshold=4.0)
    return frame, screen, moved


def _scroll_board_down(device, before_frame, record, *, target_tasks, catalog):
    return _scroll_board(
        device, before_frame, record, start_y=560, end_y=220,
        target_tasks=target_tasks, include_cards=True, include_points=True, include_score=True,
        catalog=catalog,
    )


def _scroll_board_up(device, before_frame, record, *, catalog=None):
    return _scroll_board(
        device, before_frame, record, start_y=220, end_y=580,
        include_cards=False, include_points=False, include_score=False,
        catalog=catalog,
    )


def _pick_best_matching(cards):
    matching = [card for card in cards if card['matched']]
    if not matching:
        return None
    return max(matching, key=lambda card: (card['points'] or 0, card['match_score']))


def _accept_card(device, card, record, *, score, max_score, catalog):
    _tap(device, card['target'], jitter=CARD_JITTER, delay=OPEN_DETAIL_DELAY)
    _, detail = _wait(
        device, ('DETAIL_START', 'DETAIL_ABANDON', 'DETAIL_BLOCKED'), record,
        include_score=False, catalog=catalog,
    )
    if detail['state'] == 'DETAIL_BLOCKED':
        logger.info('部落竞赛当前处于冷却中或无法开始挑战，跳过')
        _close_clan_games(device, record)
        return {'status': 'COOLDOWN', 'score': score, 'max_score': max_score}
    if detail['state'] == 'DETAIL_ABANDON':
        logger.info('部落竞赛已有进行中的任务，跳过')
        _close_clan_games(device, record)
        return {'status': 'ACTIVE_TASK', 'score': score, 'max_score': max_score}

    _tap(device, detail['start'], jitter=BUTTON_JITTER, delay=AFTER_START_DELAY)
    _wait(device, ('DETAIL_ABANDON', 'BOARD'), record, include_cards=False, catalog=catalog)
    label = card.get('label') or detail.get('title') or card.get('task_id') or '未知任务'
    points = card.get('points')
    logger.info('已接收部落竞赛任务：%s（%s 分）', label, points if points is not None else '?')
    _close_clan_games(device, record)
    return {
        'status': 'ACCEPTED',
        'task': card.get('task_id'),
        'label': label,
        'points': points,
        'score': score,
        'max_score': max_score,
    }


def _open_active_task_abandon(device, record, *, catalog):
    """After starting a task, wait for the abandon button or locate the yellow active card."""
    matched, frame, screen = _poll_states(
        device, ('DETAIL_ABANDON',), record,
        include_cards=False, include_score=False, timeout=START_ABANDON_WAIT_TIMEOUT, catalog=catalog,
    )
    if matched:
        return screen

    for _ in range(4):
        if screen['state'] not in ('DETAIL_ABANDON', 'BOARD', 'DETAIL_BLOCKED'):
            frame, screen = _wait(
                device, ('DETAIL_ABANDON', 'BOARD', 'DETAIL_BLOCKED'), record,
                include_cards=False, include_score=False, catalog=catalog,
            )
        if screen['state'] == 'DETAIL_ABANDON':
            return screen
        if screen['state'] == 'DETAIL_BLOCKED':
            _tap(device, CHALLENGE_TAB_POS, jitter=TAB_JITTER, delay=BOARD_SETTLE_DELAY)
            frame, screen = _wait(
                device, ('BOARD', 'DETAIL_ABANDON'), record,
                include_cards=False, include_score=False, catalog=catalog,
            )
            continue
        if screen['state'] == 'BOARD':
            active_card = screen.get('active_card')
            if active_card is None:
                for _ in range(3):
                    frame, screen, moved = _scroll_board_up(device, frame, record, catalog=catalog)
                    active_card = screen.get('active_card')
                    if active_card is not None or not moved:
                        break
            if active_card is None:
                sleep_jitter(*BOARD_SETTLE_DELAY)
                frame, screen = _wait(
                    device, ('BOARD', 'DETAIL_ABANDON'), record,
                    include_cards=False, include_score=False, catalog=catalog,
                )
                continue
            _tap(device, active_card, jitter=CARD_JITTER, delay=OPEN_DETAIL_DELAY)
            frame, screen = _wait(
                device, ('DETAIL_ABANDON', 'DETAIL_BLOCKED', 'BOARD'), record,
                include_cards=False, include_score=False, catalog=catalog,
            )
    raise ValueError(f"等待部落竞赛界面 ('DETAIL_ABANDON',) 超时，最后识别结果：{screen}")


def _abandon_card(device, card, record, *, score, max_score, catalog):
    _tap(device, card['target'], jitter=CARD_JITTER, delay=OPEN_DETAIL_DELAY)
    _, detail = _wait(
        device, ('DETAIL_START', 'DETAIL_ABANDON', 'DETAIL_BLOCKED'), record,
        include_score=False, catalog=catalog,
    )
    if detail['state'] == 'DETAIL_BLOCKED':
        logger.info('部落竞赛当前处于冷却中，无法放弃新任务')
        _close_clan_games(device, record)
        return {'status': 'COOLDOWN', 'score': score, 'max_score': max_score}

    title = detail.get('title') or card.get('label') or '随机任务'
    if detail['state'] == 'DETAIL_START':
        _tap(device, detail['start'], jitter=BUTTON_JITTER, delay=AFTER_START_DELAY)
        detail = _open_active_task_abandon(device, record, catalog=catalog)

    _tap(device, detail['abandon'], jitter=BUTTON_JITTER, delay=AFTER_ABANDON_DELAY)
    _, confirm = _wait(device, ('CONFIRM_ABANDON',), record, catalog=catalog)
    _tap(device, confirm['confirm'], jitter=BUTTON_JITTER, delay=AFTER_CONFIRM_DELAY)
    _wait(device, ('BOARD', 'HOME'), record, include_cards=False, catalog=catalog)
    logger.info('已放弃部落竞赛任务：%s', title)
    _close_clan_games(device, record)
    return {
        'status': 'ABANDONED',
        'title': title,
        'score': score,
        'max_score': max_score,
    }


def _clear_failed_task(device, failed_card, record, *, catalog):
    """Open the failed/expired challenge card and tap Abandon."""
    _tap(device, failed_card, jitter=CARD_JITTER, delay=OPEN_DETAIL_DELAY)
    _, detail = _wait(
        device, ('DETAIL_ABANDON', 'COOLDOWN', 'BOARD'), record,
        include_cards=False, include_score=False, catalog=catalog,
    )
    if detail['state'] != 'DETAIL_ABANDON':
        return
    title = detail.get('title') or '失败任务'
    _tap(device, detail['abandon'], jitter=BUTTON_JITTER, delay=AFTER_ABANDON_DELAY)
    _, after = _wait(
        device, ('CONFIRM_ABANDON', 'BOARD', 'COOLDOWN', 'HOME'), record,
        include_cards=False, include_score=False, catalog=catalog,
    )
    if after['state'] == 'CONFIRM_ABANDON':
        _tap(device, after['confirm'], jitter=BUTTON_JITTER, delay=AFTER_CONFIRM_DELAY)
        _wait(
            device, ('BOARD', 'COOLDOWN', 'HOME'), record,
            include_cards=False, include_score=False, catalog=catalog,
        )
    logger.info('已放弃失败的部落竞赛任务：%s', title)


def run_clan_games(device, config, *, record=None, on_error=None, rng=None, catalog=None):
    """Execute one Clan Games check/accept/abandon pass from Home Village."""
    cfg = normalize_clan_games_config(config, strict=False)
    if not cfg['enabled']:
        return {'status': 'DISABLED'}

    specs = load_clan_games_catalog() if catalog is None else catalog
    target_tasks = tuple(cfg['tasks'])
    chooser = rng or random

    try:
        frame = None
        screen = None
        for attempt in range(2):
            frame, screen = _open_board(device, record, target_tasks=target_tasks, catalog=specs)
            if screen is None:
                logger.info('未找到部落竞赛入口（大篷车），跳过部落竞赛')
                return {'status': 'NO_ENTRANCE'}

            score = screen.get('score')
            max_score = screen.get('max_score')
            if score is not None and max_score is not None:
                logger.info('部落竞赛当前积分：%d/%d', score, max_score)

            if screen['state'] == 'COOLDOWN':
                logger.info('部落竞赛处于冷却倒计时，关闭界面')
                _close_clan_games(device, record)
                return {'status': 'COOLDOWN', 'score': score, 'max_score': max_score}

            if screen.get('has_active_task'):
                logger.info('当前已有进行中的部落竞赛任务，关闭界面')
                _close_clan_games(device, record)
                return {'status': 'ACTIVE_TASK', 'score': score, 'max_score': max_score}

            if screen.get('has_failed_task') and screen.get('failed_card') is not None:
                if attempt > 0:
                    raise ValueError('放弃失败任务后重新进入仍检测到失败任务')
                logger.info('检测到部落竞赛任务失败，点击放弃并重新进入')
                _clear_failed_task(device, screen['failed_card'], record, catalog=specs)
                _close_clan_games(device, record)
                continue

            break

        score = screen.get('score')
        max_score = screen.get('max_score')

        if score is not None and max_score is not None and score >= max_score:
            logger.info('部落竞赛积分已达游戏上限（%d/%d），跳过', score, max_score)
            _close_clan_games(device, record)
            return {'status': 'MAX_SCORE', 'score': score, 'max_score': max_score}

        effective_mode = cfg['mode']
        limit = cfg['max_score']
        if effective_mode == 'accept' and limit is not None and score is not None and score >= limit:
            if cfg['after_max_score'] == 'abandon_only':
                logger.info('当前积分 %d 已达阈值 %d，转为只放弃不在范围的任务', score, limit)
                effective_mode = 'abandon_only'
            else:
                logger.info('当前积分 %d 已达阈值 %d，不再接收新任务', score, limit)
                _close_clan_games(device, record)
                return {'status': 'SCORE_REACHED', 'score': score, 'max_score': max_score}

        if effective_mode == 'accept':
            best = _pick_best_matching(screen['cards'])
            if best is not None:
                return _accept_card(device, best, record, score=score, max_score=max_score, catalog=specs)
            for _ in range(3):
                frame, screen, moved = _scroll_board_down(
                    device, frame, record, target_tasks=target_tasks, catalog=specs,
                )
                best = _pick_best_matching(screen['cards'])
                if best is not None:
                    return _accept_card(device, best, record, score=score, max_score=max_score, catalog=specs)
                if not moved:
                    break
            non_matching = [card for card in screen['cards'] if not card['matched']]
            candidates = non_matching or screen['cards']
            if not candidates:
                logger.info('未识别到可接取的竞赛任务卡片，跳过')
                _close_clan_games(device, record)
                return {'status': 'NO_CARDS', 'score': score, 'max_score': max_score}
            chosen = chooser.choice(candidates)
            logger.info('未找到符合条件的部落竞赛任务，随机接取并放弃一项任务')
            return _abandon_card(device, chosen, record, score=score, max_score=max_score, catalog=specs)

        # effective_mode == 'abandon_only'
        non_matching = [card for card in screen['cards'] if not card['matched']]
        if not non_matching:
            for _ in range(3):
                frame, screen, moved = _scroll_board_down(
                    device, frame, record, target_tasks=target_tasks, catalog=specs,
                )
                non_matching = [card for card in screen['cards'] if not card['matched']]
                if non_matching or not moved:
                    break
        if not non_matching:
            logger.info('当前竞赛任务均在目标范围内，无需放弃')
            _close_clan_games(device, record)
            return {'status': 'ALL_IN_RANGE', 'score': score, 'max_score': max_score}
        chosen = chooser.choice(non_matching)
        logger.info('只放弃不在范围模式：随机选择非目标任务并放弃')
        return _abandon_card(device, chosen, record, score=score, max_score=max_score, catalog=specs)
    except ReconnectedToHome:
        logger.info('部落竞赛中途掉线重连已回到家乡，跳过当前步骤')
        return {'status': 'RECONNECTED'}
    except (ValueError, RuntimeError, OSError, cv2.error) as error:
        if on_error:
            on_error(error)
        try:
            _close_clan_games(device, record)
        except Exception:
            pass
        raise
