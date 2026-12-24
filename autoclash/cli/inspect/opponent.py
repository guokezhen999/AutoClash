"""只读识别对手搜索或预览界面状态及可掠夺战利品数值。
.venv/bin/python -m autoclash.cli.inspect.opponent [-s <序列号>] | --image <截图>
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
from autoclash.vision.opponent import inspect_opponent


def main():
    parser = argparse.ArgumentParser(description='只读识别对手界面与战利品')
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
        print(dump_json(inspect_opponent(frame, include_loot=True)))
    except (ValueError, RuntimeError, OSError, cv2.error) as error:
        logging.error('%s', error)
        return 1
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
