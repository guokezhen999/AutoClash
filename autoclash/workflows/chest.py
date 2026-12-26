"""Dismiss the rating prompt and open chests until the final reward continues."""

import logging
import time

from autoclash.device.jitter import sleep_jitter
from autoclash.vision.chest import TAP_POINT, detect_chest
from autoclash.vision.disconnect import detect_disconnect
from autoclash.vision.hud_ocr import is_home
from autoclash.vision.rating import detect_rating_dialog


logger = logging.getLogger(__name__)
TAP_INTERVAL = 0.45
TAP_INTERVAL_JITTER = 0.10
MAX_TAPS = 20
MAX_RATING_TAPS = 3
MAX_CLAIM_TAPS = 3
MAX_CONTINUE_TAPS = 3
CLAIM_TRANSITION_WAIT = 3.5
RATING_JITTER = (14, 6)
BUTTON_JITTER = (24, 12)
CHEST_TAP_JITTER = (50, 40)


def dismiss_rating(device, *, frame=None, record=None):
    """Tap '不再提示' once if the rating dialog is visible."""
    current = device.screenshot() if frame is None else frame
    target = detect_rating_dialog(current)
    if target is None:
        return False
    logger.info('识别到评分弹窗，点击不再提示：%s', target)
    device.tap(*target, jitter=RATING_JITTER)
    if record:
        record({'state': 'RATING_DIALOG', 'target': target}, current)
    sleep_jitter(0.45, 0.12)
    return True


def inspect_chest(frame):
    """Recognize a reload dialog even during a chest animation."""
    target = detect_disconnect(frame)
    if target is not None:
        return {'state': 'DISCONNECTED', 'target': target}
    return detect_chest(frame)


def open_chest(device, *, frame=None, record=None, timeout=45, on_disconnect=None):
    """Open a chest, yielding any reload dialog to the caller's reconnect policy."""
    current = device.screenshot() if frame is None else frame
    screen = inspect_chest(current)
    if screen['state'] == 'UNKNOWN':
        return {'state': 'NO_CHEST', 'rating_dismissed': False, 'taps': 0}

    deadline = time.monotonic() + timeout
    rating_dismissed = False
    seen_chest = False
    taps = 0
    rating_taps = 0
    claim_taps = 0
    continue_taps = 0
    unknown_streak = 0

    while time.monotonic() < deadline:
        state = screen['state']
        if state == 'DISCONNECTED':
            if on_disconnect is None:
                from autoclash.workflows.reconnect import reconnect

                state = reconnect(device, frame=current, record=record)
            else:
                state = on_disconnect(current) or state
            return {'state': state, 'rating_dismissed': rating_dismissed, 'taps': taps}

        if state == 'RATING_DIALOG':
            rating_taps += 1
            if rating_taps > MAX_RATING_TAPS:
                raise ValueError('点击评分弹窗「不再提示」后弹窗未关闭')
            logger.info('识别到评分弹窗，点击不再提示：%s', screen['target'])
            device.tap(*screen['target'], jitter=RATING_JITTER)
            rating_dismissed = True
            if record:
                record(screen, current)
            sleep_jitter(0.45, 0.12)
            current = device.screenshot()
            screen = inspect_chest(current)
            if screen['state'] == 'UNKNOWN' and not seen_chest:
                return {'state': 'RATING_DISMISSED', 'rating_dismissed': True, 'taps': taps}
            continue

        if state == 'CHEST_CLAIM':
            seen_chest = True
            unknown_streak = 0
            claim_taps += 1
            if claim_taps > MAX_CLAIM_TAPS:
                raise ValueError('点击胜利之星宝箱「领取」后页面未关闭')
            logger.info('识别到胜利之星宝箱领取弹窗，点击领取：%s', screen['target'])
            if record:
                record(screen, current)
            device.tap(*screen['target'], jitter=BUTTON_JITTER)
            sleep_jitter(0.6, 0.15)
            current = device.screenshot()
            screen = inspect_chest(current)
            transition_deadline = min(deadline, time.monotonic() + CLAIM_TRANSITION_WAIT)
            while screen['state'] == 'UNKNOWN' and time.monotonic() < transition_deadline:
                sleep_jitter(0.45, 0.12)
                current = device.screenshot()
                screen = inspect_chest(current)
            continue

        if state == 'CHEST_SINGLE_TAP':
            logger.info('识别到彩虹宝箱，点击一次：%s', screen['target'])
            if record:
                record(screen, current)
            device.tap(*screen['target'], jitter=CHEST_TAP_JITTER)
            taps += 1
            # The chest may remain visible during the animation. Never tap it again.
            while time.monotonic() < deadline:
                sleep_jitter(0.45, 0.12)
                current = device.screenshot()
                screen = inspect_chest(current)
                if screen['state'] in ('CHEST_REWARD', 'DISCONNECTED'):
                    break
            else:
                raise ValueError('点击彩虹宝箱后未识别到奖励页面')
            continue

        if state == 'CHEST_TAP':
            seen_chest = True
            unknown_streak = 0
            remaining = screen['remaining']
            if remaining > 0:
                batch = min(remaining, MAX_TAPS - taps)
                if batch <= 0:
                    raise ValueError('敲宝箱点击次数已达上限，未出现奖励页面')
                target = screen['target']
                logger.info('敲宝箱，剩余 %d 次，连续点击 %d 次：%s', remaining, batch, target)
                if record:
                    record(screen, current)
                for index in range(batch):
                    device.tap(*target, jitter=CHEST_TAP_JITTER)
                    taps += 1
                    if index + 1 < batch:
                        sleep_jitter(TAP_INTERVAL, TAP_INTERVAL_JITTER)
                sleep_jitter(0.6, 0.15)
            else:
                sleep_jitter(0.45, 0.12)
            current = device.screenshot()
            screen = inspect_chest(current)
            continue

        if state == 'CHEST_REWARD':
            seen_chest = True
            unknown_streak = 0
            continue_taps += 1
            if continue_taps > MAX_CONTINUE_TAPS:
                raise ValueError('点击宝箱奖励「继续」后页面未关闭')
            logger.info('识别到宝箱奖励，点击继续：%s', screen['target'])
            if record:
                record(screen, current)
            device.tap(*screen['target'], jitter=BUTTON_JITTER)
            close_deadline = min(deadline, time.monotonic() + 4)
            while time.monotonic() < close_deadline:
                sleep_jitter(0.45, 0.12)
                current = device.screenshot()
                screen = inspect_chest(current)
                if screen['state'] == 'DISCONNECTED':
                    break
                if screen['state'] != 'CHEST_REWARD':
                    return {'state': 'DONE', 'rating_dismissed': rating_dismissed, 'taps': taps}
            continue

        # state == 'UNKNOWN' after seeing chest (e.g., opening animation before reward)
        if is_home(current):
            return {'state': 'DONE', 'rating_dismissed': rating_dismissed, 'taps': taps}
        unknown_streak += 1
        if unknown_streak >= 6:
            if taps >= MAX_TAPS:
                raise ValueError('敲宝箱后未识别到奖励页面')
            logger.info('宝箱过渡画面持续未出现奖励，补点一次：%s', TAP_POINT)
            device.tap(*TAP_POINT, jitter=CHEST_TAP_JITTER)
            taps += 1
            unknown_streak = 0
        sleep_jitter(0.45, 0.12)
        current = device.screenshot()
        screen = inspect_chest(current)

    raise ValueError('处理评分弹窗或敲宝箱超时')
