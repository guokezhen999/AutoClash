"""只读识别家乡页面状态及金币、圣水、黑油与工人等资源信息。
.venv/bin/python -m autoclash.cli.inspect.home [-s <序列号>] | --image <截图>
"""

import argparse
import logging
from pathlib import Path

import cv2

from autoclash.cli._common import (
    RESOLUTION_HELP,
    configure_logging,
    create_device,
    dump_json,
    load_frame,
)
from autoclash.vision.home import detect_home, read_home_resources


def main():
    parser = argparse.ArgumentParser(description='只读识别家乡状态及资源，不执行触控')
    source = parser.add_mutually_exclusive_group()
    source.add_argument('-s', '--serial', help='ADB 设备序列号，留空自动识别')
    source.add_argument('--image', type=Path, help='离线识别截图，不连接 ADB')
    parser.add_argument('--resolution', help=RESOLUTION_HELP)
    args = parser.parse_args()
    configure_logging()
    try:
        if args.image:
            frame = load_frame(args.image)
        else:
            frame = create_device(args.serial, resolution=args.resolution).screenshot()
        state, scores = detect_home(frame)
        payload = {
            'state': state,
            'scores': {name: round(score, 4) for name, score in scores.items()},
        }
        if state == 'HOME':
            payload['resources'] = read_home_resources(frame)
        print(dump_json(payload))
    except (ValueError, RuntimeError, OSError, cv2.error) as error:
        logging.error('%s', error)
        return 1
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
