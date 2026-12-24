"""CLI 公共辅助函数，统一封装设备连接、离线截图加载、JSON 输出与运行日志记录。
供 autoclash.cli 各子模块内部导入使用。
"""

from datetime import datetime
import json
import logging
import os
from pathlib import Path

import cv2

from autoclash.device.adb_device import BASE_SIZE, AdbDevice, normalize_frame, parse_resolution


RESOLUTION_HELP = '设备分辨率，如 1600x900 或 2560x1440，留空自动识别'
DEFAULT_IMAGE_EXTENSIONS = ('.png',)
ALL_IMAGE_EXTENSIONS = ('.png', '.jpg', '.jpeg')


def configure_logging():
    logging.basicConfig(level=logging.INFO, format='%(asctime)s %(message)s')


def dump_json(data, *, indent=None):
    return json.dumps(data, ensure_ascii=False, indent=indent)


def create_device(serial=None, *, resolution=None, logical_size=BASE_SIZE):
    effective_serial = serial or os.getenv('ANDROID_SERIAL')
    return AdbDevice(
        serial,
        raw_screenshots=bool(effective_serial and effective_serial.startswith('127.0.0.1:')),
        resolution=parse_resolution(resolution),
        logical_size=logical_size,
    )


def collect_image_paths(target, *, extensions=DEFAULT_IMAGE_EXTENSIONS):
    path = Path(target)
    if not path.is_dir():
        return [path]
    allowed = {ext.lower() for ext in extensions}
    paths = sorted(p for p in path.iterdir() if p.is_file() and p.suffix.lower() in allowed)
    if not paths:
        label = 'PNG 截图' if allowed == {'.png'} else '截图'
        raise ValueError(f'目录中没有{label}: {path}')
    return paths


def load_frame(path, *, normalize=True):
    frame = cv2.imread(str(path))
    if frame is None:
        raise ValueError(f'无法读取截图: {path}')
    return normalize_frame(frame) if normalize else frame


def save_frame(path, frame, *, fast_png=True):
    params = [cv2.IMWRITE_PNG_COMPRESSION, 1] if fast_png else []
    if not cv2.imwrite(str(path), frame, params):
        raise OSError(f'无法保存截图: {path}')


def create_run_dir(prefix):
    directory = Path('cache/test_runs') / datetime.now().strftime(f'{prefix}_%Y%m%d_%H%M%S_%f')
    directory.mkdir(parents=True)
    return directory


def append_event(directory, entry):
    line = dump_json(entry)
    print(line, flush=True)
    with (directory / 'events.jsonl').open('a', encoding='utf-8') as log:
        print(line, file=log)


def write_result(directory, result):
    text = dump_json(result, indent=2)
    (directory / 'result.json').write_text(text, encoding='utf-8')
    print(dump_json(result))
