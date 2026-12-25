"""离线识别账号页截图，或连接设备扫描全部 Supercell ID 账号并返回家乡。
.venv/bin/python -m autoclash.cli.workflows.detect_accounts -s <序列号> | --image <路径>
"""

import argparse
import logging

from autoclash.cli._common import (
    CLI_ERRORS,
    add_source_args,
    configure_logging,
    create_device,
    inspect_images,
    run_recorded_workflow,
)
from autoclash.vision.account import detect_account_screen
from autoclash.workflows.account import detect_accounts, switch_account


def main(*, switch=False):
    parser = argparse.ArgumentParser(description='切换账号' if switch else '检测全部账号并返回家乡')
    add_source_args(parser, serial_help='连接设备并执行流程')
    if switch:
        parser.add_argument('name', help='完整的 Supercell ID 显示名')
    args = parser.parse_args()
    configure_logging()
    if args.image:
        def inspect_frame(frame):
            screen = detect_account_screen(frame, details=not switch)
            if switch and screen['state'] == 'ACCOUNTS':
                screen['target'] = next(
                    (card['target'] for card in screen['accounts'] if card['name'] == args.name.strip()),
                    None,
                )
            return screen

        try:
            inspect_images(args.image, inspect_frame)
        except CLI_ERRORS as error:
            logging.error('%s', error)
            return 1
        return 0

    workflow = 'switch_account' if switch else 'detect_accounts'

    def run_workflow(record):
        device = create_device(args.serial, resolution=args.resolution)
        return switch_account(device, args.name, record) if switch else detect_accounts(device, record)

    return run_recorded_workflow(workflow, run_workflow, ok_states=('DONE', 'SUBMITTED'))


if __name__ == '__main__':
    raise SystemExit(main())
