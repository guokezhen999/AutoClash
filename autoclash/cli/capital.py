import argparse
import logging
from pathlib import Path
import random

import cv2

from autoclash.device.adb_device import BASE_SIZE, AdbDevice, normalize_frame, parse_resolution
from autoclash.vision.capital import (
    balloon, capital_army, capital_state, districts, raid_chances, raid_points, selected_percent,
)
from autoclash.workflows.capital import raid_once


def inspect_frame(frame):
    state = capital_state(frame)
    result = {'state': state}
    if state == 'HOME':
        result['chances'], result['balloon'] = balloon(frame)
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
    parser.add_argument('--execute', action='store_true', help='执行突袭，结算回到地图后有剩余次数则继续进攻')
    args = parser.parse_args()
    if args.image and args.execute:
        parser.error('离线识别不能指定 --execute')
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
            print(raid_once(device) if args.execute else inspect_frame(device.screenshot()))
    except (ValueError, RuntimeError) as error:
        logging.error('%s', error)
        return 1
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
