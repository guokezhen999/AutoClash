"""识别城墙升级界面，并在指定 --execute 时按资源阈值与消耗比例执行一次刷墙。
.venv/bin/python -m autoclash.cli.workflows.upgrade_wall -s <序列号> [--execute --threshold <百分比>] | --image <路径>
"""

import argparse
import logging
from pathlib import Path

import cv2

from autoclash.cli._common import (
    ALL_IMAGE_EXTENSIONS,
    RESOLUTION_HELP,
    collect_image_paths,
    configure_logging,
    create_device,
    dump_json,
    load_frame,
)
from autoclash.vision.home import read_home_resources
from autoclash.vision.upgrade_wall import detect_upgrade_wall


def _inspect(frame):
    screen = detect_upgrade_wall(frame)
    if screen['state'] == 'HOME':
        screen['resources'] = read_home_resources(frame)
    return screen


def main():
    parser = argparse.ArgumentParser(description='识别城墙升级流程，默认只读')
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument('-s', '--serial', help='ADB 设备序列号')
    source.add_argument('--image', type=Path, help='离线识别截图或截图目录')
    parser.add_argument('--resolution', help=RESOLUTION_HELP)
    parser.add_argument('--execute', action='store_true', help='从家乡执行一次城墙升级，会消耗金币或圣水')
    parser.add_argument('--threshold', type=int, help='金币或圣水储量超过该百分比时触发')
    parser.add_argument('--spend', type=int, default=20, help='最多消耗金币和圣水总量的百分比，默认 20')
    args = parser.parse_args()
    if args.image and args.execute:
        parser.error('--image 只能用于只读识别')
    if args.execute and (args.threshold is None or not 1 <= args.threshold <= 100 or not 1 <= args.spend <= 100):
        parser.error('执行时请指定 --threshold，触发和消耗比例均须为 1 到 100 的整数')
    configure_logging()
    try:
        if args.image:
            for path in collect_image_paths(args.image, extensions=ALL_IMAGE_EXTENSIONS):
                print(dump_json({'image': path.name, **_inspect(load_frame(path))}))
            return 0
        device = create_device(args.serial, resolution=args.resolution)
        frame = device.screenshot()
        if args.execute:
            from autoclash.workflows.upgrade_wall import upgrade_walls

            upgrade_walls(device, read_home_resources(frame), args.threshold, args.spend, frame=frame)
        else:
            print(dump_json(_inspect(frame)))
    except (ValueError, RuntimeError, OSError, cv2.error) as error:
        logging.error('%s', error)
        return 1
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
