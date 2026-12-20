import argparse
import json
import logging
from pathlib import Path

import cv2

from autoclash.device.adb_device import BASE_SIZE, AdbDevice, normalize_frame, parse_resolution
from autoclash.vision.reinforcement import detect_reinforcement
from autoclash.workflows.reinforcement import handle_reinforcements


def main():
    parser = argparse.ArgumentParser(description='识别部落聊天、捐献和请求增援，默认只读')
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument('-s', '--serial')
    source.add_argument('--image', type=Path, help='离线识别截图或 PNG 目录')
    parser.add_argument('--resolution', help='设备分辨率，留空自动识别')
    parser.add_argument('--execute', action='store_true', help='从家乡请求增援并关闭部落聊天')
    args = parser.parse_args()
    if args.image and args.execute:
        parser.error('--image 只能用于只读识别')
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
                screen = detect_reinforcement(normalize_frame(frame), include_donations=True)
                print(json.dumps({'image': path.name, **screen}, ensure_ascii=False))
            return 0
        device = AdbDevice(args.serial, resolution=parse_resolution(args.resolution), logical_size=BASE_SIZE)
        if args.execute:
            print(handle_reinforcements(device, device.screenshot()))
        else:
            print(json.dumps(detect_reinforcement(device.screenshot(), include_donations=True), ensure_ascii=False))
    except (ValueError, RuntimeError, OSError) as error:
        logging.error('%s', error)
        return 1
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
