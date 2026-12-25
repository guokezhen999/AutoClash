import argparse
from pathlib import Path

import cv2

from .adb_device import AdbDevice


def main():
    parser = argparse.ArgumentParser(description='ADB 单步操作，不运行场景识别')
    parser.add_argument('-s', '--serial')
    commands = parser.add_subparsers(dest='action', required=True)
    commands.add_parser('screenshot').add_argument('path', type=Path)
    commands.add_parser('tap').add_argument('point', nargs=2, type=int)
    commands.add_parser('keyevent').add_argument('code', type=int)
    swipe = commands.add_parser('swipe')
    for name in ('x1', 'y1', 'x2', 'y2'):
        swipe.add_argument(name, type=int)
    pinch = commands.add_parser('pinch')
    for name in ('center_x', 'center_y', 'start_radius', 'end_radius'):
        pinch.add_argument(name, type=int)
    zoom = commands.add_parser('zoom')
    zoom.add_argument('direction', choices=['in', 'out'])
    for command in (swipe, pinch, zoom):
        command.add_argument('--ms', type=int, default=450)
    args = parser.parse_args()
    with AdbDevice(args.serial) as device:
        if args.action == 'screenshot':
            image = device.screenshot()
            args.path.parent.mkdir(parents=True, exist_ok=True)
            if not cv2.imwrite(str(args.path), image):
                raise OSError(f'无法保存截图: {args.path}')
            print(f'{args.path}: {device.size}')
        elif args.action == 'tap':
            device.tap(*args.point)
        elif args.action == 'keyevent':
            device.keyevent(args.code)
        elif args.action == 'swipe':
            device.swipe(args.x1, args.y1, args.x2, args.y2, args.ms)
        elif args.action == 'pinch':
            device.pinch(args.center_x, args.center_y, args.start_radius, args.end_radius, args.ms)
        elif args.action == 'zoom':
            device.zoom(args.direction, args.ms)


if __name__ == '__main__':
    main()
