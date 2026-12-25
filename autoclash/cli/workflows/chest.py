"""识别评分弹窗与宝箱页面，并在指定 --execute 时自动处理及敲箱。
.venv/bin/python -m autoclash.cli.workflows.chest -s <序列号> [--execute] | --image <路径>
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
    run_recorded_workflow,
)
from autoclash.vision.chest import detect_chest
from autoclash.workflows.chest import open_chest


def main():
    parser = argparse.ArgumentParser(description='识别并处理评分弹窗与敲宝箱流程，默认只读识别')
    add_source_args(parser)
    parser.add_argument('--execute', action='store_true', help='执行点击不再提示、敲宝箱与点击继续')
    args = parser.parse_args()
    reject_image_execute(parser, args)
    configure_logging()
    try:
        if args.image:
            inspect_images(args.image, detect_chest)
            return 0
        device = create_device(args.serial, resolution=args.resolution)
        if not args.execute:
            print(dump_json(detect_chest(device.screenshot())))
            return 0
    except CLI_ERRORS as error:
        logging.error('%s', error)
        return 1
    return run_recorded_workflow(
        'chest',
        lambda record: open_chest(device, record=record),
        ok_states=('DONE', 'RATING_DISMISSED', 'NO_CHEST'),
    )


if __name__ == '__main__':
    raise SystemExit(main())
