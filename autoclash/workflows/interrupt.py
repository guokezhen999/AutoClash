"""Unified handling for unexpected popups and chest interruptions across workflows."""

from contextlib import contextmanager
from contextvars import ContextVar
import logging

from autoclash.device.jitter import sleep_jitter
from autoclash.vision.chest import detect_chest
from autoclash.vision.crafted_defense import detect_crafted_defense_dialog
from autoclash.vision.disconnect import detect_disconnect
from autoclash.vision.league import detect_league_dialog
from autoclash.vision.raid_weekend import detect_raid_weekend_dialog, is_raid_weekend_loading
from autoclash.vision.rating import detect_rating_dialog
from autoclash.vision.update import detect_update_dialog
from autoclash.vision.welcome import detect_welcome_back
from autoclash.workflows.chest import MAX_RATING_TAPS, open_chest


logger = logging.getLogger(__name__)
MAX_UPDATE_TAPS = 3
MAX_LEAGUE_TAPS = 3
MAX_CRAFTED_DEFENSE_TAPS = 3
MAX_RAID_WEEKEND_TAPS = 6
MAX_RAID_WEEKEND_WAITS = 12
MAX_WELCOME_TAPS = 3
MAX_CHEST_ROUNDS = 5
MAX_RECONNECTS = 3
DISMISS_JITTER = (60, 20)
CLOSE_JITTER = (8, 8)
WELCOME_JITTER = (20, 10)
RATING_JITTER = (14, 6)
POPUP_DELAY = (0.45, 0.12)
RAID_WEEKEND_TAP_DELAY = (1.0, 0.2)
RAID_WEEKEND_WAIT_DELAY = (1.5, 0.25)


class ReconnectedToHome(Exception):
    """Raised when a disconnect triggers reconnect() and returns the game to HOME."""


_ACCOUNT_RECONNECTS: ContextVar[dict | None] = ContextVar('account_reconnects', default=None)


@contextmanager
def account_reconnect_scope(limit=MAX_RECONNECTS):
    """Accumulate reconnect attempts across all workflows executed for one account."""
    state = {'count': 0, 'limit': limit}
    token = _ACCOUNT_RECONNECTS.set(state)
    try:
        yield state
    finally:
        _ACCOUNT_RECONNECTS.reset(token)


def consume_reconnect(*, counters=None, limit=MAX_RECONNECTS):
    """Increment the active account reconnect counter (or local `counters`) and enforce the limit."""
    scope = _ACCOUNT_RECONNECTS.get()
    if scope is not None:
        scope['count'] += 1
        current = scope['count']
        cap = scope['limit']
        if counters is not None:
            counters['reconnect'] = current
    else:
        counts = counters if counters is not None else {}
        counts['reconnect'] = counts.get('reconnect', 0) + 1
        current = counts['reconnect']
        cap = limit
    if current > cap:
        raise ValueError(f'当前账号累计掉线重连次数已达上限（{cap} 次）')
    return current, cap


def reconnect_retry_status(local_count, *, limit=MAX_RECONNECTS):
    """Return `(count, cap)` after catching `ReconnectedToHome` without double-counting."""
    scope = _ACCOUNT_RECONNECTS.get()
    if scope is not None and scope['count'] > 0:
        if scope['count'] > scope['limit']:
            raise ValueError(f'当前账号累计掉线重连次数已达上限（{scope["limit"]} 次）')
        return scope['count'], scope['limit']
    if local_count > limit:
        raise ValueError(f'连续触发掉线重连次数已达上限（{limit} 次）')
    return local_count, limit


def _dismiss_popup(device, frame, *, counts, key, state, target, max_taps, jitter,
                   log_message, limit_error, delay=POPUP_DELAY, record=None):
    if target is None:
        return None
    counts[key] = counts.get(key, 0) + 1
    if counts[key] > max_taps:
        raise ValueError(limit_error)
    logger.info(log_message, target)
    if record:
        record({'state': state, 'target': target}, frame)
    device.tap(*target, jitter=jitter)
    sleep_jitter(*delay)
    return state


def _handle_raid_weekend(device, frame, *, counts, record=None):
    target = detect_raid_weekend_dialog(frame)
    if target is None:
        return None
    if is_raid_weekend_loading(frame) and counts.get('raid_weekend_wait', 0) < MAX_RAID_WEEKEND_WAITS:
        counts['raid_weekend_wait'] = counts.get('raid_weekend_wait', 0) + 1
        if counts['raid_weekend_wait'] == 1:
            logger.info('识别到突袭周末战绩弹窗正在加载，等待加载完成')
            if record:
                record({'state': 'RAID_WEEKEND_LOADING', 'target': target}, frame)
        sleep_jitter(*RAID_WEEKEND_WAIT_DELAY)
        return 'RAID_WEEKEND_LOADING'
    return _dismiss_popup(
        device, frame, counts=counts, key='raid_weekend', state='RAID_WEEKEND_DIALOG',
        target=target, max_taps=MAX_RAID_WEEKEND_TAPS, jitter=CLOSE_JITTER,
        log_message='识别到突袭周末战绩弹窗，点击关闭：%s',
        limit_error='点击突袭周末战绩弹窗关闭按钮后页面未关闭',
        delay=RAID_WEEKEND_TAP_DELAY,
        record=record,
    )


def handle_interrupt(device, frame, *, record=None, allow_chest=True, allow_reconnect=True,
                     counters=None, raise_on_reconnect=False):
    """Handle one blocking popup/chest/disconnect on `frame`; return its kind or None."""
    counts = counters if counters is not None else {}

    def reconnect_dialog(current):
        # While reconnect() is waiting for home, its own loop owns retry timing.
        if not allow_reconnect:
            return None
        consume_reconnect(counters=counts)
        from autoclash.workflows.reconnect import reconnect

        result = reconnect(device, frame=current, record=record)
        if result == 'HOME':
            if raise_on_reconnect:
                raise ReconnectedToHome('掉线重连已回到家乡')
            return 'DISCONNECT'
        if result != 'NO_DIALOG':
            raise ValueError('掉线重连超时，未能回到家乡')

    if allow_reconnect and detect_disconnect(frame) is not None:
        handled = reconnect_dialog(frame)
        if handled:
            return handled

    popups = (
        ('update', 'UPDATE_DIALOG', detect_update_dialog, MAX_UPDATE_TAPS, DISMISS_JITTER,
         '识别到更新弹窗，点击窗口外关闭：%s', '点击更新弹窗窗口外后弹窗未关闭'),
        ('league', 'LEAGUE_DIALOG', detect_league_dialog, MAX_LEAGUE_TAPS, CLOSE_JITTER,
         '识别到联赛页面，点击关闭：%s', '点击联赛页面关闭按钮后页面未关闭'),
        ('crafted_defense', 'CRAFTED_DEFENSE_DIALOG', detect_crafted_defense_dialog,
         MAX_CRAFTED_DEFENSE_TAPS, WELCOME_JITTER,
         '识别到精工防御阶段结束弹窗，点击继续：%s', '点击精工防御弹窗「继续」后弹窗未关闭'),
    )
    for key, state, detector, max_taps, jitter, log_message, limit_error in popups:
        handled = _dismiss_popup(
            device, frame, counts=counts, key=key, state=state, target=detector(frame),
            max_taps=max_taps, jitter=jitter, log_message=log_message, limit_error=limit_error,
            record=record,
        )
        if handled is not None:
            return handled

    handled = _handle_raid_weekend(device, frame, counts=counts, record=record)
    if handled is not None:
        return handled

    handled = _dismiss_popup(
        device, frame, counts=counts, key='welcome', state='WELCOME',
        target=detect_welcome_back(frame), max_taps=MAX_WELCOME_TAPS, jitter=WELCOME_JITTER,
        log_message='识别到欢迎回来弹窗，点击确定：%s',
        limit_error='点击欢迎回来弹窗「确定」后弹窗未关闭',
        record=record,
    )
    if handled is not None:
        return handled

    if allow_chest:
        chest = detect_chest(frame)
        if chest['state'] != 'UNKNOWN':
            counts['chest'] = counts.get('chest', 0) + 1
            if counts['chest'] > MAX_CHEST_ROUNDS:
                raise ValueError('连续处理宝箱或评分弹窗次数已达上限')
            result = open_chest(device, frame=frame, record=record, on_disconnect=reconnect_dialog)
            if result['state'] == 'DISCONNECT':
                return 'DISCONNECT'
            return 'RATING_DIALOG' if result['state'] == 'RATING_DISMISSED' else 'CHEST'
    else:
        return _dismiss_popup(
            device, frame, counts=counts, key='rating', state='RATING_DIALOG',
            target=detect_rating_dialog(frame), max_taps=MAX_RATING_TAPS, jitter=RATING_JITTER,
            log_message='识别到评分弹窗，点击不再提示：%s',
            limit_error='点击评分弹窗「不再提示」后弹窗未关闭',
            record=record,
        )

    return None
