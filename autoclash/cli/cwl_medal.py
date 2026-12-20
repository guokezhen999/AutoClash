import argparse
import json
import logging
from pathlib import Path

import cv2

from autoclash.device.adb_device import BASE_SIZE, AdbDevice, normalize_frame, parse_resolution
from autoclash.vision.cwl_medal import detect_cwl_medal
from autoclash.workflows.cwl_medal import check_cwl_medals
from autoclash.workflows.launcher import wait_home


def main():
    parser = argparse.ArgumentParser(description='从家乡查看当前账号的联赛奖章并关闭商店')
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument('-s', '--serial', help='指定设备，从家乡执行一次')
    source.add_argument('--image', type=Path, help='离线截图或 PNG 目录')
    parser.add_argument('--resolution', help='设备分辨率，留空自动识别')
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format='%(asctime)s %(message)s')
    try:
        if args.image:
            paths = sorted(args.image.glob('*.png')) if args.image.is_dir() else [args.image]
            if not paths:
                parser.error('目录中没有 PNG 截图')
            for path in paths:
                frame = cv2.imread(str(path))
                if frame is None:
                    parser.error(f'无法读取截图: {path}')
                screen = detect_cwl_medal(normalize_frame(frame))
                print(json.dumps({'image': path.name, **screen}, ensure_ascii=False))
            return 0
        device = AdbDevice(args.serial, raw_screenshots=args.serial.startswith('127.0.0.1:'),
                           resolution=parse_resolution(args.resolution), logical_size=BASE_SIZE)
        wait_home(device)
        print(json.dumps({'cwl_medals': check_cwl_medals(device)}))
    except (ValueError, RuntimeError, OSError, cv2.error) as error:
        logging.error('%s', error)
        return 1
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
