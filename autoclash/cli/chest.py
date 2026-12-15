import argparse
import json
import logging
from datetime import datetime
from pathlib import Path

import cv2

from autoclash.device.adb_device import BASE_SIZE, AdbDevice, normalize_frame, parse_resolution
from autoclash.vision.chest import detect_chest
from autoclash.workflows.chest import open_chest


def _run(device):
    directory = Path('cache/test_runs') / datetime.now().strftime('chest_%Y%m%d_%H%M%S_%f')
    directory.mkdir(parents=True)
    print(directory, flush=True)

    def record(screen, frame):
        now = datetime.now()
        image = f"{now:%H%M%S_%f}_{screen['state']}.png"
        entry = dict(time=now.isoformat(), image=image, **screen)
        cv2.imwrite(str(directory / image), frame, [cv2.IMWRITE_PNG_COMPRESSION, 1])
        print(json.dumps(entry, ensure_ascii=False), flush=True)
        with (directory / 'events.jsonl').open('a') as log:
            print(json.dumps(entry, ensure_ascii=False), file=log)

    try:
        result = open_chest(device, record=record)
    except (ValueError, RuntimeError, OSError, cv2.error) as error:
        result = {'state': 'FAILED', 'reason': str(error)}
    (directory / 'result.json').write_text(json.dumps(result, ensure_ascii=False, indent=2))
    print(json.dumps(result, ensure_ascii=False))
    return 0 if result['state'] in ('DONE', 'RATING_DISMISSED', 'NO_CHEST') else 1


def main():
    parser = argparse.ArgumentParser(description='识别并处理评分弹窗与敲宝箱流程，默认只读识别')
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument('-s', '--serial')
    source.add_argument('--image', type=Path, help='离线识别截图或 PNG 目录')
    parser.add_argument('--resolution', help='设备分辨率，如 1600x900 或 2560x1440，留空自动识别')
    parser.add_argument('--execute', action='store_true', help='执行点击不再提示、敲宝箱与点击继续')
    args = parser.parse_args()
    if args.image and args.execute:
        parser.error('--image 只能用于只读识别')
    if args.image:
        paths = sorted(args.image.glob('*.png')) if args.image.is_dir() else [args.image]
        if not paths:
            parser.error('目录中没有 PNG 截图')
        for path in paths:
            frame = cv2.imread(str(path))
            if frame is None:
                parser.error(f'无法读取截图: {path}')
            print(json.dumps({'image': path.name, **detect_chest(normalize_frame(frame))}, ensure_ascii=False))
        return 0
    logging.basicConfig(level=logging.INFO, format='%(asctime)s %(message)s')
    try:
        device = AdbDevice(args.serial, raw_screenshots=args.serial.startswith('127.0.0.1:'),
                           resolution=parse_resolution(args.resolution), logical_size=BASE_SIZE)
    except (ValueError, RuntimeError) as error:
        logging.error('%s', error)
        return 1
    if not args.execute:
        print(json.dumps(detect_chest(device.screenshot()), ensure_ascii=False))
        return 0
    return _run(device)


if __name__ == '__main__':
    raise SystemExit(main())
