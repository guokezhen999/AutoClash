import argparse
import logging
from pathlib import Path
import random

import cv2

from autoclash.device.adb_device import BASE_SIZE, AdbDevice, normalize_frame, parse_resolution
from autoclash.vision.capital import (
    balloon, capital_army, capital_coins, capital_peak_entry, capital_state, districts,
    next_raid_close_point, raid_chances, raid_points, return_home_button, selected_percent,
    treasury_button, treasury_close_point, treasury_contribute_ready, treasury_menu_item,
)
from autoclash.workflows.capital import DEFAULT_DONATE_THRESHOLD, raid_once


def inspect_frame(frame):
    state = capital_state(frame)
    result = {'state': state}
    if state == 'HOME':
        result['chances'], result['balloon'] = balloon(frame)
    elif state == 'NEXT_RAID':
        result['close'] = next_raid_close_point(frame)
    elif state == 'CAPITAL':
        result['return_home'] = return_home_button(frame)
        result['coins'] = capital_coins(frame)
        result['peak_entry'] = capital_peak_entry(frame)
    elif state == 'CAPITAL_PEAK':
        result['coins'] = capital_coins(frame)
        result['treasury_menu'] = treasury_menu_item(frame)
        result['treasury_button'] = treasury_button(frame)
    elif state == 'CAPITAL_TREASURY':
        result['contribute_ready'] = treasury_contribute_ready(frame)
        result['close'] = treasury_close_point(frame)
    elif state == 'RAID_MAP':
        result['chances'] = raid_chances(frame)
        result['districts'] = districts(frame)
    elif state == 'SELECTED':
        result['percent'] = selected_percent(frame)
    elif state == 'BATTLE':
        army = capital_army(frame)
        result['cards'] = {name: (card.kind.value, card.center, round(card.score, 3), count)
                           for name, (card, count) in army.items()}
        result['counts'] = [count for _, count in army.values()]
        if any(result['counts']):
            try:
                troops, spells = raid_points(frame, random.Random(0), army)
                result.update(troop_points=troops, spell_points=spells)
            except ValueError as error:
                result['area_error'] = str(error)
    return result


def main():
    parser = argparse.ArgumentParser(description='都城突袭，默认只读识别')
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument('-s', '--serial')
    source.add_argument('--image', type=Path, help='离线识别截图或截图目录')
    parser.add_argument('--resolution', help='设备分辨率，如 1600x900 或 2560x1440，留空自动识别')
    parser.add_argument('--donate-threshold', type=int, default=DEFAULT_DONATE_THRESHOLD,
                        help=f'每次都城进攻前，都城币超过该阈值则先捐献（默认 {DEFAULT_DONATE_THRESHOLD}，设为 0 关闭）')
    parser.add_argument('--execute', action='store_true', help='执行突袭，结算回到地图后有剩余次数则继续进攻')
    args = parser.parse_args()
    if args.image and args.execute:
        parser.error('离线识别不能指定 --execute')
    if args.donate_threshold < 0:
        parser.error('--donate-threshold 不能为负数')
    donate_threshold = args.donate_threshold or None
    logging.basicConfig(level=logging.INFO, format='%(asctime)s %(message)s')
    try:
        if args.image:
            paths = sorted(args.image.glob('*.png')) if args.image.is_dir() else [args.image]
            if not paths:
                raise ValueError('目录内没有 PNG 截图')
            for path in paths:
                print(path.name, inspect_frame(normalize_frame(cv2.imread(str(path)))))
        else:
            device = AdbDevice(args.serial, resolution=parse_resolution(args.resolution), logical_size=BASE_SIZE)
            if args.execute:
                print(raid_once(device, donate_threshold=donate_threshold))
            else:
                print(inspect_frame(device.screenshot()))
    except (ValueError, RuntimeError) as error:
        logging.error('%s', error)
        return 1
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
