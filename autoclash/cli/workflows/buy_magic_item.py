"""离线识别商人页面，或连接设备花费突袭奖章购买指定魔法物品。
.venv/bin/python -m autoclash.cli.workflows.buy_magic_item -s <序列号> [--items <ID|all>] | --image <路径>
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
from autoclash.vision.buy_magic_item import detect_buy_magic_item
from autoclash.vision.magic_item_catalog import BUY_ITEMS, normalize_buy_items
from autoclash.workflows.buy_magic_item import buy_verified


def _parse_items(raw):
    if raw is None:
        return None
    if raw.strip().lower() == 'all':
        return tuple(BUY_ITEMS)
    parts = [part.strip() for part in raw.split(',') if part.strip()]
    return normalize_buy_items(parts)


def _run(device, items):
    directory = create_run_dir('buy_magic_item')
    print(directory, flush=True)

    def record(screen, frame):
        now = datetime.now()
        image = f"{now:%H%M%S_%f}_{screen['state']}.png"
        save_frame(directory / image, frame)
        append_event(directory, dict(time=now.isoformat(), image=image, **screen))

    try:
        result = buy_verified(device, record, items=items)
    except (ValueError, RuntimeError, OSError, cv2.error) as error:
        result = {'state': 'FAILED', 'reason': str(error)}
    write_result(directory, result)
    return 0 if result['state'] == 'DONE' else 1


def main():
    parser = argparse.ArgumentParser(description='用突袭奖章购买指定的魔法物品')
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument('-s', '--serial', help='连接设备并立即花费突袭奖章购买选定物品')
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
                print(dump_json({'image': path.name, **detect_buy_magic_item(load_frame(path), items=items)}))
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
