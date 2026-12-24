"""识别部落聊天、捐献与请求增援状态，并在指定 --execute 时执行增援流程。
.venv/bin/python -m autoclash.cli.workflows.reinforcement -s <序列号> [--execute] | --image <路径>
"""

import argparse
import logging
from pathlib import Path

import cv2

from autoclash.cli._common import (
    RESOLUTION_HELP,
    collect_image_paths,
    configure_logging,
    create_device,
    dump_json,
    load_frame,
)
from autoclash.vision.reinforcement import detect_reinforcement
from autoclash.workflows.reinforcement import handle_reinforcements


def main():
    parser = argparse.ArgumentParser(description='识别部落聊天、捐献和请求增援，默认只读')
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument('-s', '--serial', help='ADB 设备序列号')
    source.add_argument('--image', type=Path, help='离线识别截图或 PNG 目录')
    parser.add_argument('--resolution', help=RESOLUTION_HELP)
    parser.add_argument('--execute', action='store_true', help='从家乡执行捐献/请求增援并关闭部落聊天')
    args = parser.parse_args()
    if args.image and args.execute:
        parser.error('--image 只能用于只读识别')
    configure_logging()
    try:
        if args.image:
            for path in collect_image_paths(args.image):
                screen = detect_reinforcement(load_frame(path), include_donations=True)
                print(dump_json({'image': path.name, **screen}))
            return 0
        device = create_device(args.serial, resolution=args.resolution)
        if args.execute:
            print(handle_reinforcements(device, device.screenshot()))
        else:
            print(dump_json(detect_reinforcement(device.screenshot(), include_donations=True)))
    except (ValueError, RuntimeError, OSError, cv2.error) as error:
        logging.error('%s', error)
        return 1
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
