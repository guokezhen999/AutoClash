"""Inspect the build menu or run one budgeted wall upgrade from home."""

import argparse
import json
import logging
from pathlib import Path

import cv2

from autoclash.device.adb_device import BASE_SIZE, AdbDevice, normalize_frame, parse_resolution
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
    source.add_argument('-s', '--serial')
    source.add_argument('--image', type=Path, help='离线识别截图或截图目录')
    parser.add_argument('--resolution', help='设备分辨率，留空自动识别')
    parser.add_argument('--execute', action='store_true', help='从家乡执行一次城墙升级，会消耗金币或圣水')
    parser.add_argument('--threshold', type=int, help='金币或圣水储量超过该百分比时触发')
    parser.add_argument('--spend', type=int, default=20, help='最多消耗金币和圣水总量的百分比，默认 20')
    args = parser.parse_args()
    if args.image and args.execute:
        parser.error('--image 只能用于只读识别')
    if args.execute and (args.threshold is None or not 1 <= args.threshold <= 100 or not 1 <= args.spend <= 100):
        parser.error('执行时请指定 --threshold，触发和消耗比例均须为 1 到 100 的整数')
    logging.basicConfig(level=logging.INFO, format='%(asctime)s %(message)s')
    try:
        if args.image:
            paths = [args.image]
            if args.image.is_dir():
                paths = sorted(p for p in args.image.iterdir() if p.suffix.lower() in ('.png', '.jpg', '.jpeg'))
            if not paths:
                parser.error('目录中没有截图')
            for path in paths:
                frame = cv2.imread(str(path))
                if frame is None:
                    parser.error(f'无法读取截图: {path}')
                print(json.dumps({'image': path.name, **_inspect(normalize_frame(frame))}, ensure_ascii=False))
            return 0
        device = AdbDevice(args.serial, resolution=parse_resolution(args.resolution), logical_size=BASE_SIZE)
        frame = device.screenshot()
        if args.execute:
            from autoclash.workflows.upgrade_wall import upgrade_walls

            upgrade_walls(device, read_home_resources(frame), args.threshold, args.spend, frame=frame)
        else:
            print(json.dumps(_inspect(frame), ensure_ascii=False))
    except (ValueError, RuntimeError, OSError, cv2.error) as error:
        logging.error('%s', error)
        return 1
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
