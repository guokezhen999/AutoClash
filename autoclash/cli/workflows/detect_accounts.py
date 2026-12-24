"""离线识别账号页截图，或连接设备扫描全部 Supercell ID 账号并返回家乡。
.venv/bin/python -m autoclash.cli.workflows.detect_accounts -s <序列号> | --image <路径>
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
from autoclash.vision.account import detect_account_screen
from autoclash.workflows.account import detect_accounts, switch_account


def main(*, switch=False):
    parser = argparse.ArgumentParser(description='切换账号' if switch else '检测全部账号并返回家乡')
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument('-s', '--serial', help='连接设备并执行流程')
    source.add_argument('--image', type=Path, help='离线识别截图或 PNG 目录')
    parser.add_argument('--resolution', help=RESOLUTION_HELP)
    if switch:
        parser.add_argument('name', help='完整的 Supercell ID 显示名')
    args = parser.parse_args()
    configure_logging()
    if args.image:
        try:
            for path in collect_image_paths(args.image):
                screen = detect_account_screen(load_frame(path), details=not switch)
                if switch and screen['state'] == 'ACCOUNTS':
                    screen['target'] = next(
                        (card['target'] for card in screen['accounts'] if card['name'] == args.name.strip()),
                        None,
                    )
                print(dump_json({'image': path.name, **screen}))
        except (ValueError, OSError, cv2.error) as error:
            logging.error('%s', error)
            return 1
        return 0

    workflow = 'switch_account' if switch else 'detect_accounts'
    directory = create_run_dir(workflow)
    print(directory, flush=True)

    def record(screen, frame):
        now = datetime.now()
        image = f"{now:%H%M%S_%f}_{screen['state']}.png"
        save_frame(directory / image, frame)
        append_event(directory, dict(time=now.isoformat(), image=image, **screen))

    try:
        device = create_device(args.serial, resolution=args.resolution)
        result = switch_account(device, args.name, record) if switch else detect_accounts(device, record)
    except (ValueError, RuntimeError, OSError, cv2.error) as error:
        result = {'state': 'FAILED', 'reason': str(error)}
    write_result(directory, result)
    return 0 if result['state'] in ('DONE', 'SUBMITTED') else 1


if __name__ == '__main__':
    raise SystemExit(main())
