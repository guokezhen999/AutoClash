"""Dismiss the rating prompt and open chests until the final reward continues."""

import logging
import time

from autoclash.vision.chest import TAP_POINT, detect_chest
from autoclash.vision.hud_ocr import is_home
from autoclash.vision.rating import detect_rating_dialog


logger = logging.getLogger(__name__)
TAP_INTERVAL = 0.45
MAX_TAPS = 20
MAX_RATING_TAPS = 3
MAX_CONTINUE_TAPS = 3


def dismiss_rating(device, *, frame=None, record=None):
    """Tap '不再提示' once if the rating dialog is visible."""
    current = device.screenshot() if frame is None else frame
    target = detect_rating_dialog(current)
    if target is None:
        return False
    logger.info('识别到评分弹窗，点击不再提示：%s', target)
    device.tap(*target)
    if record:
        record({'state': 'RATING_DIALOG', 'target': target}, current)
    time.sleep(0.45)
    return True


def open_chest(device, *, frame=None, record=None, timeout=45):
    """Handle rating dialog and chest-tapping until clicking '继续' closes the reward."""
    current = device.screenshot() if frame is None else frame
    screen = detect_chest(current)
    if screen['state'] == 'UNKNOWN':
        return {'state': 'NO_CHEST', 'rating_dismissed': False, 'taps': 0}

    deadline = time.monotonic() + timeout
    rating_dismissed = False
    seen_chest = False
    taps = 0
    rating_taps = 0
    continue_taps = 0
    unknown_streak = 0

    while time.monotonic() < deadline:
        state = screen['state']
        if state == 'RATING_DIALOG':
            rating_taps += 1
            if rating_taps > MAX_RATING_TAPS:
                raise ValueError('点击评分弹窗「不再提示」后弹窗未关闭')
            logger.info('识别到评分弹窗，点击不再提示：%s', screen['target'])
            device.tap(*screen['target'])
            rating_dismissed = True
            if record:
                record(screen, current)
            time.sleep(0.45)
            current = device.screenshot()
            screen = detect_chest(current)
            if screen['state'] == 'UNKNOWN' and not seen_chest:
                return {'state': 'RATING_DISMISSED', 'rating_dismissed': True, 'taps': taps}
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
                    device.tap(*target)
                    taps += 1
                    if index + 1 < batch:
                        time.sleep(TAP_INTERVAL)
                time.sleep(0.6)
            else:
                time.sleep(0.45)
            current = device.screenshot()
            screen = detect_chest(current)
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
            device.tap(*screen['target'])
            close_deadline = min(deadline, time.monotonic() + 4)
            while time.monotonic() < close_deadline:
                time.sleep(0.45)
                current = device.screenshot()
                screen = detect_chest(current)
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
            device.tap(*TAP_POINT)
            taps += 1
            unknown_streak = 0
        time.sleep(0.45)
        current = device.screenshot()
        screen = detect_chest(current)

    raise ValueError('处理评分弹窗或敲宝箱超时')
