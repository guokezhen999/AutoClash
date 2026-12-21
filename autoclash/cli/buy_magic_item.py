import argparse
import json
import logging
from datetime import datetime
from pathlib import Path

import cv2

from autoclash.device.adb_device import BASE_SIZE, AdbDevice, normalize_frame, parse_resolution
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
    directory = Path('cache/test_runs') / datetime.now().strftime('buy_magic_item_%Y%m%d_%H%M%S_%f')
    directory.mkdir(parents=True)
    print(directory, flush=True)

    def record(screen, frame):
        now = datetime.now()
        image = f"{now:%H%M%S_%f}_{screen['state']}.png"
        entry = dict(time=now.isoformat(), image=image, **screen)
        cv2.imwrite(str(directory / image), frame, [cv2.IMWRITE_PNG_COMPRESSION, 1])
        print(entry, flush=True)
        with (directory / 'events.jsonl').open('a') as log:
            print(json.dumps(entry), file=log)

    try:
        result = buy_verified(device, record, items=items)
    except (ValueError, RuntimeError, OSError, cv2.error) as error:
        result = {'state': 'FAILED', 'reason': str(error)}
    (directory / 'result.json').write_text(json.dumps(result, ensure_ascii=False, indent=2))
    print(result)
    return 0 if result['state'] == 'DONE' else 1


def main():
    parser = argparse.ArgumentParser(description='用突袭奖章购买指定的魔法物品')
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument('-s', '--serial', help='连接设备并立即花费突袭奖章购买选定物品')
    source.add_argument('--image', type=Path, help='离线截图或 PNG 目录')
    parser.add_argument('--items', help='逗号分隔的物品 ID，或 all；留空运行默认三项、离线识别全部')
    parser.add_argument('--resolution', help='设备分辨率，如 1600x900 或 2560x1440，留空自动识别')
    args = parser.parse_args()
    try:
        items = _parse_items(args.items)
    except ValueError as error:
        parser.error(str(error))
    if args.image:
        paths = sorted(args.image.glob('*.png')) if args.image.is_dir() else [args.image]
        if not paths:
            parser.error('目录中没有 PNG 截图')
        for path in paths:
            frame = cv2.imread(str(path))
            if frame is None:
                parser.error(f'无法读取截图: {path}')
            print(json.dumps({'image': path.name, **detect_buy_magic_item(normalize_frame(frame), items=items)}))
        return
    logging.basicConfig(level=logging.INFO, format='%(asctime)s %(message)s')
    try:
        device = AdbDevice(args.serial, raw_screenshots=args.serial.startswith('127.0.0.1:'),
                           resolution=parse_resolution(args.resolution), logical_size=BASE_SIZE)
    except (ValueError, RuntimeError) as error:
        logging.error('%s', error)
        return 1
    return _run(device, items)


if __name__ == '__main__':
    raise SystemExit(main())
