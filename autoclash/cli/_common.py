"""CLI 公共辅助函数，统一封装设备连接、离线截图加载、JSON 输出与运行日志记录。
供 autoclash.cli 各子模块内部导入使用。
"""

import argparse
from datetime import datetime
import json
import logging
from pathlib import Path

import cv2

from autoclash.device.adb_device import BASE_SIZE, AdbDevice, normalize_frame, parse_resolution


RESOLUTION_HELP = '设备分辨率，如 1600x900 或 2560x1440，留空自动识别'
DEFAULT_IMAGE_EXTENSIONS = ('.png',)
ALL_IMAGE_EXTENSIONS = ('.png', '.jpg', '.jpeg')
CLI_ERRORS = (ValueError, RuntimeError, OSError, cv2.error)


def configure_logging():
    logging.basicConfig(level=logging.INFO, format='%(asctime)s %(message)s')


def dump_json(data, *, indent=None):
    return json.dumps(data, ensure_ascii=False, indent=indent)


def create_device(serial=None, *, resolution=None, logical_size=BASE_SIZE):
    return AdbDevice(
        serial,
        resolution=parse_resolution(resolution),
        logical_size=logical_size,
    )


def add_source_args(parser, *, required=True, serial_help='ADB 设备序列号',
                    image_help='离线识别截图或 PNG 目录'):
    source = parser.add_mutually_exclusive_group(required=required)
    source.add_argument('-s', '--serial', help=serial_help)
    source.add_argument('--image', type=Path, help=image_help)
    parser.add_argument('--resolution', help=RESOLUTION_HELP)
    return source


def reject_image_execute(parser, args):
    if args.image and args.execute:
        parser.error('--image 只能用于只读识别')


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


def inspect_images(target, inspector, *, extensions=DEFAULT_IMAGE_EXTENSIONS):
    for path in collect_image_paths(target, extensions=extensions):
        print(dump_json({'image': path.name, **inspector(load_frame(path))}))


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


def make_screen_recorder(directory, *, save_frames=True):
    def record(screen, frame):
        now = datetime.now()
        if save_frames:
            image = f"{now:%H%M%S_%f}_{screen['state']}.png"
            save_frame(directory / image, frame)
            append_event(directory, dict(time=now.isoformat(), image=image, **screen))
        else:
            append_event(directory, dict(time=now.isoformat(), **screen))
    return record


def run_recorded_workflow(prefix, run_fn, *, ok_states=('DONE',), save_frames=True):
    directory = create_run_dir(prefix)
    print(directory, flush=True)
    record = make_screen_recorder(directory, save_frames=save_frames)
    try:
        result = run_fn(record)
    except CLI_ERRORS as error:
        result = {'state': 'FAILED', 'reason': str(error)}
    write_result(directory, result)
    return 0 if result['state'] in ok_states else 1


def run_single_frame_inspect(description, inspector):
    parser = argparse.ArgumentParser(description=description)
    add_source_args(
        parser,
        required=False,
        serial_help='ADB 设备序列号，留空自动识别',
        image_help='离线识别截图，不连接 ADB',
    )
    args = parser.parse_args()
    configure_logging()
    try:
        frame = load_frame(args.image) if args.image else create_device(
            args.serial, resolution=args.resolution,
        ).screenshot()
        print(dump_json(inspector(frame)))
    except CLI_ERRORS as error:
        logging.error('%s', error)
        return 1
    return 0


def run_magic_item_cli(*, description, serial_help, prefix, allowed_items,
                       normalize_items, detect_fn, workflow_fn, save_frames=True):
    parser = argparse.ArgumentParser(description=description)
    add_source_args(parser, serial_help=serial_help)
    parser.add_argument('--items', help='逗号分隔的物品 ID，或 all；留空运行默认三项、离线识别全部')
    args = parser.parse_args()
    try:
        if args.items is None:
            items = None
        elif args.items.strip().lower() == 'all':
            items = tuple(allowed_items)
        else:
            items = normalize_items([part.strip() for part in args.items.split(',') if part.strip()])
    except ValueError as error:
        parser.error(str(error))
    configure_logging()
    if args.image:
        try:
            inspect_images(args.image, lambda frame: detect_fn(frame, items=items))
        except CLI_ERRORS as error:
            logging.error('%s', error)
            return 1
        return 0
    try:
        device = create_device(args.serial, resolution=args.resolution)
    except (ValueError, RuntimeError) as error:
        logging.error('%s', error)
        return 1
    return run_recorded_workflow(
        prefix,
        lambda record: workflow_fn(device, record, items=items),
        save_frames=save_frames,
    )
