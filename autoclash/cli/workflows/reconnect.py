"""检测掉线或长时间未操作弹窗，并在指定 --reload 时重载等待回营。
.venv/bin/python -m autoclash.cli.workflows.reconnect [-s <序列号>] [--reload]
"""

import argparse
import logging

import cv2

from autoclash.cli._common import RESOLUTION_HELP, configure_logging, create_device, dump_json
from autoclash.vision.disconnect import detect_disconnect
from autoclash.workflows.reconnect import reconnect


def main():
    parser = argparse.ArgumentParser(description='识别长时间未操作、服务器连接中断或客户端和服务器不同步弹窗，默认只读')
    parser.add_argument('-s', '--serial', help='ADB 设备序列号，留空自动识别')
    parser.add_argument('--resolution', help=RESOLUTION_HELP)
    parser.add_argument('--reload', action='store_true', help='点击重连并等待返回家乡，多次无效时重启游戏')
    args = parser.parse_args()
    configure_logging()
    try:
        device = create_device(args.serial, resolution=args.resolution)
        if args.reload:
            print(dump_json({'state': reconnect(device)}))
        else:
            target = detect_disconnect(device.screenshot())
            print(dump_json({'state': 'DISCONNECTED' if target else 'NO_DIALOG', 'target': target}))
    except (ValueError, RuntimeError, OSError, cv2.error) as error:
        logging.error('%s', error)
        return 1
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
