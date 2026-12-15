import argparse
import json
from datetime import datetime
from pathlib import Path

import cv2

from autoclash.device.adb_device import BASE_SIZE, AdbDevice, normalize_frame, parse_resolution
from autoclash.vision.account import detect_account_screen
from autoclash.workflows.account import detect_accounts, switch_account


def main(*, switch=False):
    parser = argparse.ArgumentParser(description='切换账号' if switch else '检测全部账号并返回家乡')
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument('-s', '--serial', help='连接设备并执行流程')
    source.add_argument('--image', type=Path, help='离线截图或 PNG 目录')
    parser.add_argument('--resolution', help='设备分辨率，如 1600x900 或 2560x1440，留空自动识别')
    if switch:
        parser.add_argument('name', help='完整的 Supercell ID 显示名')
    args = parser.parse_args()
    if args.image:
        paths = sorted(args.image.glob('*.png')) if args.image.is_dir() else [args.image]
        if not paths:
            parser.error('目录中没有 PNG 截图')
        for path in paths:
            frame = cv2.imread(str(path))
            if frame is None:
                parser.error(f'无法读取截图: {path}')
            screen = detect_account_screen(normalize_frame(frame), details=not switch)
            if switch and screen['state'] == 'ACCOUNTS':
                screen['target'] = next((card['target'] for card in screen['accounts']
                                         if card['name'] == args.name.strip()), None)
            print(json.dumps({'image': path.name, **screen}, ensure_ascii=False))
        return 0
    workflow = 'switch_account' if switch else 'detect_accounts'
    directory = Path('cache/test_runs') / datetime.now().strftime(f'{workflow}_%Y%m%d_%H%M%S_%f')
    directory.mkdir(parents=True)
    print(directory, flush=True)

    def record(screen, frame):
        now = datetime.now()
        image = f"{now:%H%M%S_%f}_{screen['state']}.png"
        entry = dict(time=now.isoformat(), image=image, **screen)
        if not cv2.imwrite(str(directory / image), frame, [cv2.IMWRITE_PNG_COMPRESSION, 1]):
            raise OSError(f'无法保存截图: {image}')
        line = json.dumps(entry, ensure_ascii=False)
        print(line, flush=True)
        with (directory / 'events.jsonl').open('a', encoding='utf-8') as log:
            print(line, file=log)

    try:
        device = AdbDevice(args.serial, raw_screenshots=args.serial.startswith('127.0.0.1:'),
                           resolution=parse_resolution(args.resolution), logical_size=BASE_SIZE)
        result = switch_account(device, args.name, record) if switch else detect_accounts(device, record)
    except (ValueError, RuntimeError, OSError, cv2.error) as error:
        result = {'state': 'FAILED', 'reason': str(error)}
    (directory / 'result.json').write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding='utf-8')
    print(json.dumps(result, ensure_ascii=False))
    return 0 if result['state'] in ('DONE', 'SUBMITTED') else 1


if __name__ == '__main__':
    raise SystemExit(main())
