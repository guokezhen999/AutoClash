import argparse
import json
from pathlib import Path

import cv2

from autoclash.device.adb_device import BASE_SIZE, AdbDevice, normalize_frame, parse_resolution
from autoclash.vision.opponent import inspect_opponent


def main():
    parser = argparse.ArgumentParser(description='只读识别对手界面与战利品')
    source = parser.add_mutually_exclusive_group()
    source.add_argument('-s', '--serial')
    source.add_argument('--image', type=Path)
    parser.add_argument('--resolution', help='设备分辨率，如 1600x900 或 2560x1440，留空自动识别')
    args = parser.parse_args()
    if args.image:
        frame = normalize_frame(cv2.imread(str(args.image)))
        if frame is None:
            parser.error(f'无法读取截图: {args.image}')
    else:
        frame = AdbDevice(args.serial, resolution=parse_resolution(args.resolution), logical_size=BASE_SIZE).screenshot()
    print(json.dumps(inspect_opponent(frame, include_loot=True)))


if __name__ == '__main__':
    main()
