"""Read league medals without opening an offer, then return to the village."""

import logging

from autoclash.device.jitter import sleep_jitter
from autoclash.vision.cwl_medal import SHOP_BUTTON, detect_cwl_medal
from autoclash.workflows.launcher import recover_home


logger = logging.getLogger(__name__)


def _wait_shop(device, record, *, entering):
    for _ in range(6):
        sleep_jitter(0.18, 0.04)
        frame = device.screenshot()
        screen = detect_cwl_medal(frame)
        if screen.get('cwl_medals') is not None or (entering and screen.get('state') == 'SHOP' and screen['target']):
            break
    if record:
        record(screen, frame)
    return screen, frame


def check_cwl_medals(device, *, record=None, on_error=None):
    """Start at a verified home screen."""
    logger.info('打开家乡商店')
    device.tap(*SHOP_BUTTON, jitter=(8, 8))
    try:
        screen, frame = _wait_shop(device, record, entering=True)
        if screen['state'] == 'SHOP' and screen['target']:
            logger.info('打开荣誉商店')
            device.tap(*screen['target'], jitter=(8, 8))
            screen, frame = _wait_shop(device, record, entering=False)
        if screen.get('cwl_medals') is None:
            message = '未能识别联赛奖章余额' if screen['state'] == 'HONOR_SHOP' else '未能打开荣誉商店'
            if on_error:
                on_error(message, frame)
            raise ValueError(message)
        device.tap(*screen['close'], jitter=(8, 8))
        sleep_jitter(0.2, 0.04)
        return screen['cwl_medals']
    finally:
        if not recover_home(device, 'cwl_medals', record=record):
            raise ValueError('查看联赛奖章后未能恢复家乡')
