"""Unified handling for unexpected popups and chest interruptions across workflows."""

import logging

from autoclash.device.jitter import sleep_jitter
from autoclash.vision.chest import detect_chest
from autoclash.vision.disconnect import detect_disconnect
from autoclash.vision.league import detect_league_dialog
from autoclash.vision.raid_weekend import detect_raid_weekend_dialog
from autoclash.vision.rating import detect_rating_dialog
from autoclash.vision.update import detect_update_dialog
from autoclash.vision.welcome import detect_welcome_back
from autoclash.workflows.chest import MAX_RATING_TAPS, open_chest
from autoclash.workflows.welcome import MAX_WELCOME_TAPS


logger = logging.getLogger(__name__)
MAX_UPDATE_TAPS = 3
MAX_LEAGUE_TAPS = 3
MAX_RAID_WEEKEND_TAPS = 3
MAX_CHEST_ROUNDS = 5
MAX_RECONNECTS = 3
DISMISS_JITTER = (60, 20)
CLOSE_JITTER = (8, 8)
WELCOME_JITTER = (20, 10)
RATING_JITTER = (14, 6)


class ReconnectedToHome(Exception):
    """Raised when a disconnect triggers reconnect() and returns the game to HOME."""


def dismiss_update_dialog(device, *, frame=None, record=None):
    """Tap outside the update dialog window once if the update prompt is visible."""
    current = device.screenshot() if frame is None else frame
    target = detect_update_dialog(current)
    if target is None:
        return False
    logger.info('识别到更新弹窗，点击窗口外关闭：%s', target)
    if record:
        record({'state': 'UPDATE_DIALOG', 'target': target}, current)
    device.tap(*target, jitter=DISMISS_JITTER)
    sleep_jitter(0.45, 0.12)
    return True


def dismiss_league_dialog(device, *, frame=None, record=None):
    """Tap the top-right close button once if the league overview dialog is visible."""
    current = device.screenshot() if frame is None else frame
    target = detect_league_dialog(current)
    if target is None:
        return False
    logger.info('识别到联赛页面，点击关闭：%s', target)
    if record:
        record({'state': 'LEAGUE_DIALOG', 'target': target}, current)
    device.tap(*target, jitter=CLOSE_JITTER)
    sleep_jitter(0.45, 0.12)
    return True


def dismiss_raid_weekend_dialog(device, *, frame=None, record=None):
    """Tap the top-right close button once if the raid weekend results dialog is visible."""
    current = device.screenshot() if frame is None else frame
    target = detect_raid_weekend_dialog(current)
    if target is None:
        return False
    logger.info('识别到突袭周末战绩弹窗，点击关闭：%s', target)
    if record:
        record({'state': 'RAID_WEEKEND_DIALOG', 'target': target}, current)
    device.tap(*target, jitter=CLOSE_JITTER)
    sleep_jitter(0.45, 0.12)
    return True


def handle_interrupt(device, frame, *, record=None, allow_chest=True, allow_reconnect=True,
                     counters=None, raise_on_reconnect=False):
    """Handle one blocking popup/chest/disconnect on `frame`; return its kind or None."""
    counts = counters if counters is not None else {}

    if allow_reconnect and detect_disconnect(frame) is not None:
        counts['reconnect'] = counts.get('reconnect', 0) + 1
        if counts['reconnect'] > MAX_RECONNECTS:
            raise ValueError('连续触发掉线重连次数已达上限')
        from autoclash.workflows.reconnect import reconnect

        result = reconnect(device, frame=frame, record=record)
        if result == 'HOME':
            if raise_on_reconnect:
                raise ReconnectedToHome('掉线重连已回到家乡')
            return 'DISCONNECT'
        if result == 'SCREEN_CHANGED':
            return 'DISCONNECT'
        if result != 'NO_DIALOG':
            raise ValueError('掉线重连超时，未能回到家乡')

    update_target = detect_update_dialog(frame)
    if update_target is not None:
        counts['update'] = counts.get('update', 0) + 1
        if counts['update'] > MAX_UPDATE_TAPS:
            raise ValueError('点击更新弹窗窗口外后弹窗未关闭')
        logger.info('识别到更新弹窗，点击窗口外关闭：%s', update_target)
        if record:
            record({'state': 'UPDATE_DIALOG', 'target': update_target}, frame)
        device.tap(*update_target, jitter=DISMISS_JITTER)
        sleep_jitter(0.45, 0.12)
        return 'UPDATE_DIALOG'

    league_target = detect_league_dialog(frame)
    if league_target is not None:
        counts['league'] = counts.get('league', 0) + 1
        if counts['league'] > MAX_LEAGUE_TAPS:
            raise ValueError('点击联赛页面关闭按钮后页面未关闭')
        logger.info('识别到联赛页面，点击关闭：%s', league_target)
        if record:
            record({'state': 'LEAGUE_DIALOG', 'target': league_target}, frame)
        device.tap(*league_target, jitter=CLOSE_JITTER)
        sleep_jitter(0.45, 0.12)
        return 'LEAGUE_DIALOG'

    raid_weekend_target = detect_raid_weekend_dialog(frame)
    if raid_weekend_target is not None:
        counts['raid_weekend'] = counts.get('raid_weekend', 0) + 1
        if counts['raid_weekend'] > MAX_RAID_WEEKEND_TAPS:
            raise ValueError('点击突袭周末战绩弹窗关闭按钮后页面未关闭')
        logger.info('识别到突袭周末战绩弹窗，点击关闭：%s', raid_weekend_target)
        if record:
            record({'state': 'RAID_WEEKEND_DIALOG', 'target': raid_weekend_target}, frame)
        device.tap(*raid_weekend_target, jitter=CLOSE_JITTER)
        sleep_jitter(0.45, 0.12)
        return 'RAID_WEEKEND_DIALOG'

    welcome_target = detect_welcome_back(frame)
    if welcome_target is not None:
        counts['welcome'] = counts.get('welcome', 0) + 1
        if counts['welcome'] > MAX_WELCOME_TAPS:
            raise ValueError('点击欢迎回来弹窗「确定」后弹窗未关闭')
        logger.info('识别到欢迎回来弹窗，点击确定：%s', welcome_target)
        if record:
            record({'state': 'WELCOME', 'target': welcome_target}, frame)
        device.tap(*welcome_target, jitter=WELCOME_JITTER)
        sleep_jitter(0.45, 0.12)
        return 'WELCOME'

    if allow_chest:
        chest = detect_chest(frame)
        if chest['state'] != 'UNKNOWN':
            counts['chest'] = counts.get('chest', 0) + 1
            if counts['chest'] > MAX_CHEST_ROUNDS:
                raise ValueError('连续处理宝箱或评分弹窗次数已达上限')
            result = open_chest(device, frame=frame, record=record)
            return 'RATING_DIALOG' if result['state'] == 'RATING_DISMISSED' else 'CHEST'
    else:
        rating_target = detect_rating_dialog(frame)
        if rating_target is not None:
            counts['rating'] = counts.get('rating', 0) + 1
            if counts['rating'] > MAX_RATING_TAPS:
                raise ValueError('点击评分弹窗「不再提示」后弹窗未关闭')
            logger.info('识别到评分弹窗，点击不再提示：%s', rating_target)
            if record:
                record({'state': 'RATING_DIALOG', 'target': rating_target}, frame)
            device.tap(*rating_target, jitter=RATING_JITTER)
            sleep_jitter(0.45, 0.12)
            return 'RATING_DIALOG'

    return None
