import time

from autoclash.vision.account import detect_account_screen
from autoclash.vision.buy_magic_item import detect_buy_magic_item
from autoclash.vision.chest import detect_chest
from autoclash.vision.disconnect import detect_disconnect
from autoclash.vision.hud_ocr import is_home
from autoclash.vision.sell_magic_item import detect_sell_magic_item
from autoclash.workflows.chest import open_chest
from autoclash.workflows.reconnect import reconnect


def wait_home(device, timeout=45):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        frame = device.screenshot()
        if is_home(frame):
            return
        if detect_disconnect(frame):
            raise ValueError('检测到掉线弹窗')
        if detect_chest(frame)['state'] != 'UNKNOWN':
            open_chest(device, frame=frame)
            deadline = time.monotonic() + timeout
            continue
        time.sleep(0.5)
    raise ValueError('等待家乡页面超时')


def recover_home(device, task):
    previous = None
    for _ in range(7):
        frame = device.screenshot()
        if is_home(frame):
            return True
        if detect_disconnect(frame):
            return reconnect(device, frame=frame) == 'HOME'
        if detect_chest(frame)['state'] != 'UNKNOWN':
            try:
                open_chest(device, frame=frame)
            except ValueError:
                return False
            continue
        if task == 'sell':
            screen = detect_sell_magic_item(frame, include_counts=False)
        elif task == 'buy':
            screen = detect_buy_magic_item(frame, include_counts=False)
        elif task is None:
            screen = detect_account_screen(frame, read_cards=False)
        else:
            screen = {}
        if screen.get('close') and screen['state'] != previous:
            device.tap(*screen['close'])
            previous = screen['state']
        time.sleep(0.6)
    return False
