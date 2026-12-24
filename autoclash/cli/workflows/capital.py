"""识别部落都城相关页面，并在指定 --execute 时自动执行都城突袭。
.venv/bin/python -m autoclash.cli.workflows.capital -s <序列号> [--execute] | --image <路径>
"""

import argparse
import logging
from pathlib import Path
import random

import cv2

from autoclash.cli._common import (
    RESOLUTION_HELP,
    collect_image_paths,
    configure_logging,
    create_device,
    load_frame,
)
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
    source.add_argument('-s', '--serial', help='ADB 设备序列号')
    source.add_argument('--image', type=Path, help='离线识别截图或 PNG 目录')
    parser.add_argument('--resolution', help=RESOLUTION_HELP)
    parser.add_argument('--donate-threshold', type=int, default=DEFAULT_DONATE_THRESHOLD,
                        help=f'每次都城进攻前，都城币超过该阈值则先捐献（默认 {DEFAULT_DONATE_THRESHOLD}，设为 0 关闭）')
    parser.add_argument('--execute', action='store_true', help='执行突袭，结算回到地图后有剩余次数则继续进攻')
    args = parser.parse_args()
    if args.image and args.execute:
        parser.error('--image 只能用于只读识别')
    if args.donate_threshold < 0:
        parser.error('--donate-threshold 不能为负数')
    donate_threshold = args.donate_threshold or None
    configure_logging()
    try:
        if args.image:
            for path in collect_image_paths(args.image):
                print(path.name, inspect_frame(load_frame(path)))
        else:
            device = create_device(args.serial, resolution=args.resolution)
            if args.execute:
                print(raid_once(device, donate_threshold=donate_threshold))
            else:
                print(inspect_frame(device.screenshot()))
    except (ValueError, RuntimeError, OSError, cv2.error) as error:
        logging.error('%s', error)
        return 1
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
