import argparse
import json

from autoclash.device.adb_device import BASE_SIZE, AdbDevice, parse_resolution
from autoclash.vision.disconnect import detect_disconnect
from autoclash.workflows.reconnect import reconnect


def main():
    parser = argparse.ArgumentParser(description='识别长时间未操作或服务器连接中断弹窗')
    parser.add_argument('-s', '--serial')
    parser.add_argument('--resolution', help='设备分辨率，如 1600x900 或 2560x1440，留空自动识别')
    parser.add_argument('--reload', action='store_true', help='复核后点击一次，等待家乡')
    args = parser.parse_args()
    device = AdbDevice(args.serial, resolution=parse_resolution(args.resolution), logical_size=BASE_SIZE)
    if args.reload:
        print(json.dumps({'state': reconnect(device)}))
    else:
        target = detect_disconnect(device.screenshot())
        print(json.dumps({'state': 'DISCONNECTED' if target else 'NO_DIALOG', 'target': target}))


if __name__ == '__main__':
    main()
