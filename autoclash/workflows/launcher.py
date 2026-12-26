import logging
import time

from autoclash.device.jitter import sleep_jitter
from autoclash.vision.account import detect_account_screen
from autoclash.vision.buy_magic_item import detect_buy_magic_item
from autoclash.vision.clan_games import detect_clan_games
from autoclash.vision.clan_war import detect_clan_war
from autoclash.vision.cwl_medal import shop_close
from autoclash.vision.disconnect import detect_disconnect
from autoclash.vision.hud_ocr import is_home
from autoclash.vision.reinforcement import detect_reinforcement
from autoclash.vision.sell_magic_item import detect_sell_magic_item
from autoclash.workflows._common import zoom_out_home
from autoclash.workflows.interrupt import CLOSE_JITTER, handle_interrupt
from autoclash.workflows.reconnect import reconnect


logger = logging.getLogger(__name__)


def wait_home(device, timeout=45, *, record=None, zoom_out=False):
    """Optionally pinch once on arrival and return a fresh, confirmed home frame."""
    deadline = time.monotonic() + timeout
    counters = {}
    while time.monotonic() < deadline:
        frame = device.screenshot()
        if is_home(frame):
            if zoom_out:
                logger.info('已进入家乡，双指缩小地图')
                zoom_out_home(device)
                zoom_out = False
                deadline = time.monotonic() + timeout
                continue
            return frame
        if handle_interrupt(device, frame, record=record, counters=counters) is not None:
            deadline = time.monotonic() + timeout
            continue
        sleep_jitter(0.5, 0.12)
    raise ValueError('等待家乡页面超时')


def recover_home(device, task, *, record=None):
    previous = None
    counters = {}
    for _ in range(10):
        frame = device.screenshot()
        if is_home(frame):
            return True
        if detect_disconnect(frame):
            return reconnect(device, frame=frame, record=record) == 'HOME'
        try:
            interrupted = handle_interrupt(device, frame, record=record, counters=counters)
        except ValueError:
            return False
        if interrupted is not None:
            previous = None
            continue
        if task == 'sell':
            screen = detect_sell_magic_item(frame, include_counts=False)
        elif task == 'buy':
            screen = detect_buy_magic_item(frame, include_counts=False)
        elif task == 'cwl_medals':
            screen = {'state': 'SHOP', 'close': shop_close(frame)}
        elif task == 'clan_games':
            screen = detect_clan_games(frame, include_cards=False, include_score=False, include_entrance=False)
        elif task == 'clan_war':
            screen = detect_clan_war(frame)
        elif task in ('home', 'donate'):
            screen = detect_reinforcement(frame)
            if not screen.get('close'):
                screen = detect_clan_games(frame, include_cards=False, include_score=False, include_entrance=False)
        elif task is None:
            screen = detect_account_screen(frame, read_cards=False)
        else:
            screen = {}
        if screen.get('close') and screen['state'] != previous:
            device.tap(*screen['close'], jitter=CLOSE_JITTER)
            previous = screen['state']
        sleep_jitter(0.6, 0.15)
    return False
