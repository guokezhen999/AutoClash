"""识别评分弹窗与宝箱页面，并在指定 --execute 时自动处理及敲箱。
.venv/bin/python -m autoclash.cli.workflows.chest -s <序列号> [--execute] | --image <路径>
"""

import argparse
from datetime import datetime
import logging
from pathlib import Path

import cv2

from autoclash.cli._common import (
    RESOLUTION_HELP,
    append_event,
    collect_image_paths,
    configure_logging,
    create_device,
    create_run_dir,
    dump_json,
    load_frame,
    save_frame,
    write_result,
)
from autoclash.vision.chest import detect_chest
from autoclash.workflows.chest import open_chest


def _run(device):
    directory = create_run_dir('chest')
    print(directory, flush=True)

    def record(screen, frame):
        now = datetime.now()
        image = f"{now:%H%M%S_%f}_{screen['state']}.png"
        save_frame(directory / image, frame)
        append_event(directory, dict(time=now.isoformat(), image=image, **screen))

    try:
        result = open_chest(device, record=record)
    except (ValueError, RuntimeError, OSError, cv2.error) as error:
        result = {'state': 'FAILED', 'reason': str(error)}
    write_result(directory, result)
    return 0 if result['state'] in ('DONE', 'RATING_DISMISSED', 'NO_CHEST') else 1


def main():
    parser = argparse.ArgumentParser(description='识别并处理评分弹窗与敲宝箱流程，默认只读识别')
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument('-s', '--serial', help='ADB 设备序列号')
    source.add_argument('--image', type=Path, help='离线识别截图或 PNG 目录')
    parser.add_argument('--resolution', help=RESOLUTION_HELP)
    parser.add_argument('--execute', action='store_true', help='执行点击不再提示、敲宝箱与点击继续')
    args = parser.parse_args()
    if args.image and args.execute:
        parser.error('--image 只能用于只读识别')
    configure_logging()
    try:
        if args.image:
            for path in collect_image_paths(args.image):
                print(dump_json({'image': path.name, **detect_chest(load_frame(path))}))
            return 0
        device = create_device(args.serial, resolution=args.resolution)
        if not args.execute:
            print(dump_json(detect_chest(device.screenshot())))
            return 0
    except (ValueError, RuntimeError, OSError, cv2.error) as error:
        logging.error('%s', error)
        return 1
    return _run(device)


if __name__ == '__main__':
    raise SystemExit(main())
