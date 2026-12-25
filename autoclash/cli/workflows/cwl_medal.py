"""离线识别联赛商店截图，或连接设备从家乡读取当前账号的联赛奖章数。
.venv/bin/python -m autoclash.cli.workflows.cwl_medal -s <序列号> | --image <路径>
"""

import argparse
import logging

from autoclash.cli._common import (
    CLI_ERRORS,
    add_source_args,
    configure_logging,
    create_device,
    dump_json,
    inspect_images,
)
from autoclash.vision.cwl_medal import detect_cwl_medal
from autoclash.workflows.cwl_medal import check_cwl_medals
from autoclash.workflows.launcher import wait_home


def main():
    parser = argparse.ArgumentParser(description='从家乡查看当前账号的联赛奖章并关闭商店')
    add_source_args(parser, serial_help='指定设备，从家乡执行一次')
    args = parser.parse_args()
    configure_logging()
    try:
        if args.image:
            inspect_images(args.image, detect_cwl_medal)
            return 0
        device = create_device(args.serial, resolution=args.resolution)
        wait_home(device)
        print(dump_json({'cwl_medals': check_cwl_medals(device)}))
    except CLI_ERRORS as error:
        logging.error('%s', error)
        return 1
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
