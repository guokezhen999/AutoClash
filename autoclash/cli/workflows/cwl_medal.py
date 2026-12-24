"""离线识别联赛商店截图，或连接设备从家乡读取当前账号的联赛奖章数。
.venv/bin/python -m autoclash.cli.workflows.cwl_medal -s <序列号> | --image <路径>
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
from autoclash.vision.cwl_medal import detect_cwl_medal
from autoclash.workflows.cwl_medal import check_cwl_medals
from autoclash.workflows.launcher import wait_home


def main():
    parser = argparse.ArgumentParser(description='从家乡查看当前账号的联赛奖章并关闭商店')
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument('-s', '--serial', help='指定设备，从家乡执行一次')
    source.add_argument('--image', type=Path, help='离线识别截图或 PNG 目录')
    parser.add_argument('--resolution', help=RESOLUTION_HELP)
    args = parser.parse_args()
    configure_logging()
    try:
        if args.image:
            for path in collect_image_paths(args.image):
                screen = detect_cwl_medal(load_frame(path))
                print(dump_json({'image': path.name, **screen}))
            return 0
        device = create_device(args.serial, resolution=args.resolution)
        wait_home(device)
        print(dump_json({'cwl_medals': check_cwl_medals(device)}))
    except (ValueError, RuntimeError, OSError, cv2.error) as error:
        logging.error('%s', error)
        return 1
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
