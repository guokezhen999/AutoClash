"""离线识别背包页面，或连接设备依次出售指定魔法物品。
.venv/bin/python -m autoclash.cli.workflows.sell_magic_item -s <序列号> [--items <ID|all>] | --image <路径>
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
    write_result,
)
from autoclash.vision.magic_item_catalog import SELL_ITEMS, normalize_sell_items
from autoclash.vision.sell_magic_item import detect_sell_magic_item
from autoclash.workflows.sell_magic_item import sell_magic_item


def _parse_items(raw):
    if raw is None:
        return None
    if raw.strip().lower() == 'all':
        return tuple(SELL_ITEMS)
    parts = [part.strip() for part in raw.split(',') if part.strip()]
    return normalize_sell_items(parts)


def _run(device, items):
    directory = create_run_dir('sell_magic_item')
    print(directory, flush=True)

    def record(screen, frame):
        append_event(directory, dict(time=datetime.now().isoformat(), **screen))

    try:
        result = sell_magic_item(device, record, items=items)
    except (ValueError, RuntimeError, OSError, cv2.error) as error:
        result = {'state': 'FAILED', 'reason': str(error)}
    write_result(directory, result)
    return 0 if result['state'] == 'DONE' else 1


def main():
    parser = argparse.ArgumentParser(description='从家乡打开背包，依次出售指定的魔法物品')
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument('-s', '--serial', help='连接设备并立即卖光选定物品')
    source.add_argument('--image', type=Path, help='离线识别截图或 PNG 目录')
    parser.add_argument('--items', help='逗号分隔的物品 ID，或 all；留空运行默认三项、离线识别全部')
    parser.add_argument('--resolution', help=RESOLUTION_HELP)
    args = parser.parse_args()
    try:
        items = _parse_items(args.items)
    except ValueError as error:
        parser.error(str(error))
    configure_logging()
    if args.image:
        try:
            for path in collect_image_paths(args.image):
                print(dump_json({'image': path.name, **detect_sell_magic_item(load_frame(path), items=items)}))
        except (ValueError, OSError, cv2.error) as error:
            logging.error('%s', error)
            return 1
        return 0
    try:
        device = create_device(args.serial, resolution=args.resolution)
    except (ValueError, RuntimeError) as error:
        logging.error('%s', error)
        return 1
    return _run(device, items)


if __name__ == '__main__':
    raise SystemExit(main())
