"""Spend one shared gold/elixir budget on the cheapest available wall tier."""

import logging

from autoclash.device.jitter import sleep_jitter
from autoclash.vision.upgrade_wall import detect_upgrade_wall
from autoclash.workflows._common import region_moved
from autoclash.workflows.interrupt import ReconnectedToHome, handle_interrupt


logger = logging.getLogger(__name__)
RESOURCES = {'gold': '金币', 'elixir': '圣水'}
MAX_SWIPES = 14


def _tap(device, point):
    device.tap(*point, jitter=(7, 6))


def _observe(device, record, expected, *, delay=0.2, closing=False):
    counters = {}
    for attempt in range(4):
        sleep_jitter(delay if not attempt else 0.16, 0.03)
        frame = device.screenshot()
        screen = detect_upgrade_wall(frame, closing=closing)
        if screen['state'] in expected:
            break
        if screen['state'] == 'UNKNOWN':
            if handle_interrupt(
                device, frame, record=record, counters=counters,
                raise_on_reconnect='HOME' not in expected,
            ) is not None:
                continue
    if record:
        record(screen, frame)
    return screen, frame


def _find_wall(device, record):
    screen, frame = _observe(device, record, ('BUILD',))
    for _ in range(MAX_SWIPES):
        if screen['state'] != 'BUILD' or not screen.get('scroll'):
            break
        # Keep overlapping rows, especially when the last visible row is a wall.
        before_frame = frame
        end = 440 if screen.get('walls') else 255
        device.swipe(
            1385, 715, 1385, end, 480,
            start_jitter=(12, 8), end_jitter=(12, 8), duration_jitter=60,
        )
        screen, frame = _observe(device, record, ('BUILD',), delay=0.3)
        if not region_moved(before_frame, frame, (1190, 78, 1580, 785), step=5, channel=1, threshold=4):
            break
    if screen['state'] != 'BUILD' or screen.get('scroll') or not screen.get('target'):
        return None
    return screen


def _select_quantity(device, wall, count, record):
    if not wall.get('more'):
        return wall if count == 1 else None
    _tap(device, wall['more'])
    batch, _ = _observe(device, record, ('WALL_BATCH',))
    if batch['state'] != 'WALL_BATCH' or not batch.get('quantity'):
        return None
    if batch.get('price') is not None and batch['price'] != batch['quantity'] * wall['price']:
        return None
    delta = count - batch['quantity']
    if not delta:
        return batch
    tens, ones = divmod(max(0, delta), 10)
    for control, taps in (('plus_ten', tens), ('plus_one', ones), ('minus_one', max(0, -delta))):
        if taps and not batch.get(control):
            return None
        for _ in range(taps):
            _tap(device, batch[control])
            sleep_jitter(0.08, 0.02)
    batch, _ = _observe(device, record, ('WALL_BATCH',))
    if batch['state'] == 'WALL_BATCH' and batch.get('quantity') == count:
        return batch
    return None


def _submit(device, wall, resource, count, price, record):
    selection = _select_quantity(device, wall, count, record)
    total = count * price
    if not selection or selection.get('price') != total or not selection.get(resource):
        logger.warning('城墙数量、总价或支付按钮不符，跳过升级')
        return False
    _tap(device, selection[resource])
    dialog, _ = _observe(device, record, ('CONFIRM',))
    if (dialog['state'] != 'CONFIRM' or dialog.get('resource') != resource
            or dialog.get('price') != total or not dialog.get('target')):
        logger.warning('城墙升级弹窗与预计支出不符，取消升级')
        return False
    _tap(device, dialog['target'])
    logger.info('已提交升级 %d 块城墙，预计消耗 %s %s', count, f'{total:,}', RESOURCES[resource])
    return True


def _return_home(device, record):
    counters = {}
    for _ in range(5):
        screen, frame = _observe(device, record, ('HOME', 'CONFIRM', 'BUILD'), closing=True)
        if screen['state'] == 'HOME':
            return frame
        if screen['state'] == 'CONFIRM':
            _tap(device, screen['cancel'])
        elif screen['state'] == 'BUILD':
            _tap(device, screen['close'])
        elif not handle_interrupt(device, frame, record=record, counters=counters):
            break
    raise ValueError('升级城墙后未能恢复家乡')


def upgrade_walls(device, resources, threshold, spend_percent, *, frame=None, record=None):
    """Return the refreshed home frame after a submission, or None if skipped."""
    if threshold is None:
        return None
    if not resources or any(resources.get(key, {}).get(field) is None
                            for key in RESOURCES for field in ('amount', 'ratio')):
        logger.info('金币或圣水读数不完整，跳过升级城墙')
        return None
    order = sorted(RESOURCES, key=lambda key: resources[key]['ratio'], reverse=True)
    if resources[order[0]]['ratio'] <= threshold:
        return None
    budget = sum(resources[key]['amount'] for key in order) * spend_percent // 100
    logger.info('储量超过 %d%%，升级城墙预算 %s，优先使用%s', threshold, f'{budget:,}', RESOURCES[order[0]])
    if frame is None:
        frame = device.screenshot()
    submitted = 0
    price = None
    # Each confirmation spends one currency. Only reopen if the other one
    # can still pay for a whole wall from the original tier and budget.
    while order:
        if price and min(budget, resources[order[0]]['amount']) < price:
            break
        home = detect_upgrade_wall(frame)
        if home['state'] != 'HOME' or not home.get('target'):
            logger.info('未找到家乡建造入口，跳过升级城墙')
            break
        _tap(device, home['target'])
        reconnected = False
        try:
            row = _find_wall(device, record)
            if not row or not row.get('price') or not row.get('count'):
                logger.info('未找到价格为白色且数量可读的城墙，跳过升级')
                break
            if price and row['price'] != price:
                break
            price = row['price']
            if budget < price or not any(resources[key]['amount'] >= price for key in order):
                logger.info('预算或单项资源不足以升级一块城墙')
                break
            _tap(device, row['target'])
            wall, _ = _observe(device, record, ('WALL',))
            if wall['state'] != 'WALL' or wall.get('price') != price:
                logger.warning('选中城墙单价与列表不符，跳过升级')
                break
            order = [key for key in order if wall.get(key) and resources[key]['amount'] >= price]
            if not order:
                logger.info('没有可用的金币或圣水升级按钮，跳过升级')
                break
            resource = order.pop(0)
            count = min(row['count'], budget // price, resources[resource]['amount'] // price)
            if not _submit(device, wall, resource, count, price, record):
                break
            submitted += count
            budget -= count * price
            if count == row['count']:
                break
        except ReconnectedToHome:
            reconnected = True
            logger.info('升级城墙中途掉线重连已回到家乡，跳过当前步骤')
            frame = device.screenshot()
            break
        finally:
            if not reconnected:
                frame = _return_home(device, record)
    return frame if submitted else None
