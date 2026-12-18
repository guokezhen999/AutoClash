import argparse
import json
from pathlib import Path

import cv2

from autoclash.device.adb_device import BASE_SIZE, AdbDevice, parse_resolution
from autoclash.vision.home import detect_home, read_home_resources


def main():
    parser = argparse.ArgumentParser(description='只识别家乡及资源，不执行触控')
    source = parser.add_mutually_exclusive_group()
    source.add_argument('-s', '--serial')
    source.add_argument('--image', type=Path, help='离线截图，不连接 ADB')
    parser.add_argument('--resolution', help='设备分辨率，如 1600x900 或 2560x1440，留空自动识别')
    args = parser.parse_args()
    if args.image:
        frame = cv2.imread(str(args.image))
        if frame is None:
            parser.error(f'无法读取截图: {args.image}')
    else:
        frame = AdbDevice(args.serial, resolution=parse_resolution(args.resolution), logical_size=BASE_SIZE).screenshot()
    state, scores = detect_home(frame)
    payload = {
        'state': state,
        'scores': {name: round(score, 4) for name, score in scores.items()},
    }
    if state == 'HOME':
        payload['resources'] = read_home_resources(frame)
    print(json.dumps(payload, ensure_ascii=False))


if __name__ == '__main__':
    main()
