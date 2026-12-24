"""交互式选择或连接 ADB 设备，并按 Enter 键连续截屏保存到指定目录。
.venv/bin/python -m autoclash.cli.tools.screenshot <输出目录> [-s <序列号或端口>]
"""

import argparse
from datetime import datetime
import os
from pathlib import Path
import subprocess
import sys

import cv2

from autoclash.device.adb_device import AdbDevice
from autoclash.device.discovery import connect_device, list_devices


def _is_connect_target(target):
    return ':' in target or (target.isdigit() and 1 <= int(target) <= 65535)


def _connect_online(target):
    result = connect_device(target)
    serial = result['serial']
    state = result['devices'].get(serial, {}).get('state')
    if state != 'device':
        raise RuntimeError(f'设备 {serial} 未就绪（当前状态: {state or "unknown"}）')
    return serial


def _resolve_target(target, devices):
    text = target.strip()
    if text in devices:
        state = devices[text]['state']
        if state == 'device':
            return text
        if state == 'offline' and ':' in text:
            return _connect_online(text)
        raise RuntimeError(f'设备 {text} 未就绪（当前状态: {state}）')
    if _is_connect_target(text):
        return _connect_online(text)
    raise RuntimeError(f'未找到已连接设备: {text}')


def _select_serial(target):
    devices = list_devices()
    if target:
        return _resolve_target(target, devices)

    online = [info for info in devices.values() if info['state'] == 'device']
    if len(online) == 1:
        return online[0]['serial']

    if online:
        print('检测到多个已连接设备:', flush=True)
        for index, info in enumerate(online, 1):
            label = f" ({info['model']})" if info['model'] else ''
            print(f"  {index}. {info['serial']}{label}", flush=True)
        prompt = '请输入设备编号，或输入 ADB 端口 / IP:端口: '
    else:
        prompt = '未发现已连接设备，请输入 ADB 端口或 IP:端口（如 16384 或 127.0.0.1:16384）: '

    while True:
        choice = input(prompt).strip()
        if not choice:
            continue
        if online and choice.isdigit() and 1 <= int(choice) <= len(online):
            return online[int(choice) - 1]['serial']
        try:
            return _resolve_target(choice, list_devices())
        except (ValueError, RuntimeError) as error:
            print(f'连接失败: {error}', file=sys.stderr, flush=True)


def _capture_and_save(device, output_dir):
    image = device.screenshot()
    path = output_dir / f'{datetime.now():%Y%m%d_%H%M%S_%f}.png'
    if not cv2.imwrite(str(path), image):
        raise OSError(f'无法保存截图: {path}')
    return path, (image.shape[1], image.shape[0])


def main():
    parser = argparse.ArgumentParser(description='按 Enter 键执行 ADB 截图并保存到指定目录')
    parser.add_argument('output_dir', type=Path, help='截图保存目录')
    parser.add_argument('-s', '--serial', help='ADB 设备序列号、端口（如 16384）或 IP:端口，留空自动识别或交互连接')
    args = parser.parse_args()

    if args.output_dir.exists() and not args.output_dir.is_dir():
        parser.error(f'目标路径不是目录: {args.output_dir}')

    try:
        serial = _select_serial(args.serial or os.getenv('ANDROID_SERIAL'))
        device = AdbDevice(serial, raw_screenshots=serial.startswith('127.0.0.1:'))
    except (EOFError, KeyboardInterrupt):
        print('\n已取消')
        return 0
    except (RuntimeError, ValueError, subprocess.TimeoutExpired) as error:
        print(error, file=sys.stderr)
        return 1

    args.output_dir.mkdir(parents=True, exist_ok=True)
    print(f'设备: {device.serial} | 保存目录: {args.output_dir}', flush=True)
    print('按 Enter 截图，按 Ctrl+C 退出', flush=True)

    count = 0
    while True:
        try:
            input()
        except (EOFError, KeyboardInterrupt):
            break
        try:
            path, (width, height) = _capture_and_save(device, args.output_dir)
        except (RuntimeError, OSError, subprocess.TimeoutExpired, cv2.error) as error:
            print(f'截图失败: {error}', file=sys.stderr, flush=True)
            continue
        count += 1
        print(f'[{count}] {path} ({width}x{height})', flush=True)

    print(f'\n已退出，共保存 {count} 张截图')
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
