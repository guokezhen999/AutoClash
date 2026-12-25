"""识别部落聊天、捐献与请求增援状态，并在指定 --execute 时执行增援流程。
.venv/bin/python -m autoclash.cli.workflows.reinforcement -s <序列号> [--execute] | --image <路径>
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
    reject_image_execute,
)
from autoclash.vision.reinforcement import detect_reinforcement
from autoclash.workflows.reinforcement import handle_reinforcements


def main():
    parser = argparse.ArgumentParser(description='识别部落聊天、捐献和请求增援，默认只读')
    add_source_args(parser)
    parser.add_argument('--execute', action='store_true', help='从家乡执行捐献/请求增援并关闭部落聊天')
    args = parser.parse_args()
    reject_image_execute(parser, args)
    configure_logging()
    try:
        if args.image:
            inspect_images(args.image, lambda frame: detect_reinforcement(frame, include_donations=True))
            return 0
        device = create_device(args.serial, resolution=args.resolution)
        if args.execute:
            print(handle_reinforcements(device, device.screenshot()))
        else:
            print(dump_json(detect_reinforcement(device.screenshot(), include_donations=True)))
    except CLI_ERRORS as error:
        logging.error('%s', error)
        return 1
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
