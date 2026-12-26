"""识别评分弹窗与宝箱页面，并在指定 --execute 时自动处理及敲箱。
.venv/bin/python -m autoclash.cli.workflows.chest -s <序列号> [--execute] | --image <路径>
"""

import argparse
import logging

from autoclash.cli._common import (
    ALL_IMAGE_EXTENSIONS,
    CLI_ERRORS,
    add_source_args,
    configure_logging,
    create_device,
    dump_json,
    inspect_images,
    reject_image_execute,
    run_recorded_workflow,
)
from autoclash.workflows.chest import inspect_chest, open_chest


def main():
    parser = argparse.ArgumentParser(description='识别并处理评分弹窗与敲宝箱流程，默认只读识别')
    add_source_args(parser, image_help='离线识别截图或 PNG/JPG 目录')
    parser.add_argument('--execute', action='store_true', help='处理评分与宝箱，遇到掉线弹窗时重连')
    args = parser.parse_args()
    reject_image_execute(parser, args)
    configure_logging()
    try:
        if args.image:
            inspect_images(args.image, inspect_chest, extensions=ALL_IMAGE_EXTENSIONS)
            return 0
        device = create_device(args.serial, resolution=args.resolution)
        if not args.execute:
            print(dump_json(inspect_chest(device.screenshot())))
            return 0
    except CLI_ERRORS as error:
        logging.error('%s', error)
        return 1
    return run_recorded_workflow(
        'chest',
        lambda record: open_chest(device, record=record),
        ok_states=('DONE', 'RATING_DISMISSED', 'NO_CHEST', 'HOME'),
    )


if __name__ == '__main__':
    raise SystemExit(main())
