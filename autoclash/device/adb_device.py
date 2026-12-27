import logging
import os
import re
import subprocess
import time

import cv2
import numpy as np

from autoclash.device.jitter import jitter_int, jitter_point
from autoclash.device.touch_client import (
    TOUCH_COMMAND_TIMEOUT,
    TouchClient,
    VALID_TOUCH_ENGINES,
    build_touch_jar,
)


BASE_SIZE = (1600, 900)
SCREENSHOT_TIMEOUT = 15
LOCAL_RAW_TIMEOUT = 3
LOCAL_PNG_TIMEOUT = 6
SCREENSHOT_ATTEMPTS = 3
SCREENSHOT_RETRY_DELAY = 1.0
_RESOLUTION_RE = re.compile(r'^\s*(\d+)\s*[xX*×]\s*(\d+)\s*$')
logger = logging.getLogger(__name__)


def validate_resolution(width, height):
    width, height = int(width), int(height)
    if width < 960 or height < 540 or width <= height or width * 9 != height * 16:
        raise ValueError(
            f'分辨率 {width}×{height} 不受支持，当前模板需要横屏 16:9（如 1600×900、1920×1080、2560×1440）'
        )
    return width, height


def parse_resolution(value):
    if value is None:
        return None
    if isinstance(value, (tuple, list)) and len(value) == 2:
        return validate_resolution(value[0], value[1])
    if isinstance(value, str):
        text = value.strip()
        if not text or text.lower() == 'auto':
            return None
        match = _RESOLUTION_RE.fullmatch(text)
        if not match:
            raise ValueError('分辨率格式无效，请使用 宽x高（如 1600x900 或 2560x1440）')
        return validate_resolution(int(match.group(1)), int(match.group(2)))
    raise ValueError('分辨率格式无效，请使用 宽x高（如 1600x900 或 2560x1440）')


def normalize_frame(frame, target_size=BASE_SIZE):
    if frame is None or frame.ndim != 3 or frame.shape[2] != 3 or not frame.size:
        return frame
    height, width = frame.shape[:2]
    if (width, height) == target_size:
        return frame
    validate_resolution(width, height)
    interpolation = cv2.INTER_AREA if width > target_size[0] else cv2.INTER_CUBIC
    return cv2.resize(frame, target_size, interpolation=interpolation)


def _run(*args, timeout=15):
    result = subprocess.run(args, capture_output=True, timeout=timeout)
    if result.returncode:
        detail = (result.stderr or result.stdout).decode(errors='replace').strip()
        raise RuntimeError(f'{args[0]} 失败 ({result.returncode}): {detail}')
    return result.stdout


def _duration(milliseconds):
    if not 50 <= milliseconds <= 10000:
        raise ValueError('手势时长应在 50 到 10000 毫秒之间')
    return int(milliseconds)


class AdbDevice:
    """坐标以当前 Android 截图（或启用的 logical_size）的左上角为原点，单位为像素。"""

    def __init__(self, serial=None, *, raw_screenshots=None, required_size=None,
                 resolution=None, logical_size=None, touch_engine='auto'):
        if touch_engine not in VALID_TOUCH_ENGINES:
            raise ValueError(f'不支持的触控引擎：{touch_engine}，可选：{", ".join(VALID_TOUCH_ENGINES)}')
        self._required_size = parse_resolution(required_size) if required_size is not None else None
        self._resolution = parse_resolution(resolution) if resolution is not None else None
        self._logical_size = parse_resolution(logical_size) if logical_size is not None else None
        if self._resolution is not None and self._logical_size is None:
            self._logical_size = BASE_SIZE
        self.serial = serial or os.getenv('ANDROID_SERIAL')
        if not self.serial:
            self.serial = _run('adb', 'get-serialno').decode().strip()
            if not self.serial or self.serial == 'unknown':
                raise RuntimeError('请通过 -s 或 ANDROID_SERIAL 指定已连接的 ADB 设备')
        self._local = self.serial.startswith('127.0.0.1:')
        self._raw_screenshots = self._local if raw_screenshots is None else bool(raw_screenshots)
        self._shell_screenshots = self._local and self._raw_screenshots
        self._physical_size = self._resolution
        self._size = self._logical_size or self._physical_size
        self._touch = TouchClient(
            self.serial,
            lambda *args, **kwargs: self._adb(*args, **kwargs),
            engine=touch_engine,
        )

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        self.close()
        return False

    def close(self):
        self._touch.close()

    def _adb(self, *args, timeout=15):
        return _run('adb', '-s', self.serial, *map(str, args), timeout=timeout)

    def screenshot(self):
        frame = self._capture()
        actual = self._physical_size
        expected = self._resolution or self._required_size
        if expected and actual != expected:
            raise ValueError(f'截图为 {actual[0]}×{actual[1]}，与目标分辨率 '
                             f'{expected[0]}×{expected[1]} 不符')
        if self._logical_size:
            frame = normalize_frame(frame, self._logical_size)
            self._size = self._logical_size
        else:
            self._size = actual
        return frame

    @staticmethod
    def _decode_raw(data):
        if len(data) < 12:
            return None
        width, height, pixel_format = map(int, np.frombuffer(data, '<u4', count=3))
        offset = len(data) - width * height * 4
        if not width or not height or pixel_format not in (1, 2) or offset not in (12, 16):
            return None
        pixels = np.frombuffer(data, np.uint8, offset=offset).reshape(height, width, 4)
        return cv2.cvtColor(pixels, cv2.COLOR_RGBA2BGR)

    @staticmethod
    def _decode_png(data):
        if not data.startswith(b'\x89PNG\r\n\x1a\n'):
            raise RuntimeError(f'ADB 截图失败: {data[:120]!r}')
        image = cv2.imdecode(np.frombuffer(data, np.uint8), cv2.IMREAD_COLOR)
        if image is None:
            raise RuntimeError('无法解码 ADB 截图')
        return image

    def _capture(self):
        for attempt in range(1, SCREENSHOT_ATTEMPTS + 1):
            use_raw = self._raw_screenshots and attempt < SCREENSHOT_ATTEMPTS
            use_shell = use_raw and self._shell_screenshots and attempt == 1
            # -T keeps the frame binary, -n leaves stdin to the worker's parent watcher.
            command = ('shell', '-n', '-T', 'screencap') if use_shell else ('exec-out', 'screencap')
            if not use_raw:
                command += ('-p',)
            timeout = SCREENSHOT_TIMEOUT
            if self._local:
                timeout = LOCAL_RAW_TIMEOUT if use_raw else LOCAL_PNG_TIMEOUT
            try:
                data = self._adb(*command, timeout=timeout)
            except subprocess.TimeoutExpired as error:
                logger.warning('ADB 截图超时 (%d/%d) 设备=%s 命令=%s 超时=%ds 已接收=%d 字节',
                               attempt, SCREENSHOT_ATTEMPTS, self.serial, ' '.join(command),
                               timeout, len(error.output or b''))
                if attempt >= SCREENSHOT_ATTEMPTS:
                    raise
                if not self._local or not use_raw:
                    time.sleep(SCREENSHOT_RETRY_DELAY)
                continue
            except RuntimeError:
                if not use_shell:
                    raise
                # Older adb clients may not support these shell options.
                self._shell_screenshots = False
                continue
            image = self._decode_raw(data) if use_raw else self._decode_png(data)
            if image is None:
                if use_shell:
                    self._shell_screenshots = False
                else:
                    self._raw_screenshots = False
                continue
            self._physical_size = image.shape[1], image.shape[0]
            return image

    @property
    def physical_size(self):
        if self._physical_size is None:
            self.screenshot()
        return self._physical_size

    @property
    def size(self):
        if self._size is None or self._physical_size is None:
            self.screenshot()
        return self._size

    def _point(self, pos_x, pos_y):
        logical_w, logical_h = self.size
        if not (0 <= pos_x < logical_w and 0 <= pos_y < logical_h):
            raise ValueError(f'坐标 {(pos_x, pos_y)} 超出屏幕 {(logical_w, logical_h)}')
        phys_w, phys_h = self.physical_size
        if (phys_w, phys_h) == (logical_w, logical_h):
            return int(pos_x), int(pos_y)
        mapped_x = min(phys_w - 1, max(0, round(pos_x * phys_w / logical_w)))
        mapped_y = min(phys_h - 1, max(0, round(pos_y * phys_h / logical_h)))
        return int(mapped_x), int(mapped_y)

    def tap(self, pos_x, pos_y, *, jitter=None, dwell_ms=0, distribution='gauss', rng=None):
        if jitter is not None:
            pos_x, pos_y = jitter_point(
                (pos_x, pos_y), jitter, bounds=self.size, distribution=distribution, rng=rng
            )
        mapped_x, mapped_y = self._point(pos_x, pos_y)
        phys_w, phys_h = self.physical_size
        self._touch.execute(
            f'tap {mapped_x} {mapped_y} {phys_w} {phys_h} {int(dwell_ms)}',
            ('shell', 'input', 'tap', mapped_x, mapped_y),
        )
        return int(pos_x), int(pos_y)

    def swipe(self, start_x, start_y, end_x, end_y, duration_ms=400, *,
              start_jitter=None, end_jitter=None, duration_jitter=0,
              distribution='gauss', rng=None):
        if start_jitter is not None:
            start_x, start_y = jitter_point(
                (start_x, start_y), start_jitter, bounds=self.size, distribution=distribution, rng=rng
            )
        if end_jitter is not None:
            end_x, end_y = jitter_point(
                (end_x, end_y), end_jitter, bounds=self.size, distribution=distribution, rng=rng
            )
        if duration_jitter:
            duration_ms = jitter_int(
                duration_ms, duration_jitter, min_value=50, max_value=10000,
                distribution=distribution, rng=rng,
            )
        duration = _duration(duration_ms)
        sx, sy = self._point(start_x, start_y)
        ex, ey = self._point(end_x, end_y)
        phys_w, phys_h = self.physical_size
        self._touch.execute(
            f'swipe {sx} {sy} {ex} {ey} {duration} {phys_w} {phys_h}',
            ('shell', 'input', 'swipe', sx, sy, ex, ey, duration),
            timeout=max(TOUCH_COMMAND_TIMEOUT, duration / 1000.0 + 10.0),
        )

    def keyevent(self, code):
        self._adb('shell', 'input', 'keyevent', int(code))

    def clipboard_tag(self):
        """Return the Android clip timestamp and a normalized player tag, if present."""
        reply = self._touch.send('clipboard-tag')
        match = re.fullmatch(r'CLIP (\d+) (?:-|#?([0289PYLQGRJCUV]{3,16}))', reply or '')
        if not match:
            raise ValueError('无法读取设备剪贴板')
        return int(match[1]), f'#{match[2]}' if match[2] else None

    def restart_game(self, *, start_delay=0):
        package = 'com.supercell.clashofclans'
        activity = self._adb('shell', 'cmd', 'package', 'resolve-activity', '--brief', package)
        component = activity.decode().strip().splitlines()[-1:]
        if not component or not component[0].startswith(package + '/'):
            raise ValueError('无法确认游戏启动入口，不结束进程')
        activities = self._adb('shell', 'dumpsys', 'activity', 'activities').decode()
        if not any(package + '/' in line and ('topResumedActivity' in line or 'mResumedActivity' in line)
                   for line in activities.splitlines()):
            raise ValueError('游戏不在前台，不结束进程')
        self._adb('shell', 'am', 'force-stop', package)
        if start_delay > 0:
            time.sleep(start_delay)
        self._adb('shell', 'am', 'start', '-n', component[0])

    def pinch(self, center_x, center_y, start_radius, end_radius, duration_ms=450, *,
              center_jitter=None, radius_jitter=0, duration_jitter=0,
              distribution='gauss', rng=None):
        """双指缩放手势，半径增大为放大，减小为缩小。"""
        if duration_jitter:
            duration_ms = jitter_int(
                duration_ms, duration_jitter, min_value=50, max_value=10000,
                distribution=distribution, rng=rng,
            )
        duration = _duration(duration_ms)
        logical_w, logical_h = self.size
        phys_w, phys_h = self.physical_size
        start, end = int(start_radius), int(end_radius)
        if min(start, end) < 1 or start == end:
            raise ValueError('两个手势半径必须是不同的正整数')
        if radius_jitter:
            max_radius = max(1, (logical_w - 1) // 2)
            if end > start:
                start = jitter_int(start, radius_jitter, min_value=1, max_value=max(1, end - 1),
                                   distribution=distribution, rng=rng)
                end = jitter_int(end, radius_jitter, min_value=start + 1, max_value=max_radius,
                                 distribution=distribution, rng=rng)
            else:
                end = jitter_int(end, radius_jitter, min_value=1, max_value=max(1, start - 1),
                                 distribution=distribution, rng=rng)
                start = jitter_int(start, radius_jitter, min_value=end + 1, max_value=max_radius,
                                   distribution=distribution, rng=rng)
        radius = max(start, end)
        if center_jitter is not None and logical_w - radius > radius:
            center_x, center_y = jitter_point(
                (center_x, center_y),
                center_jitter,
                bounds=(radius, 0, logical_w - radius, logical_h),
                distribution=distribution,
                rng=rng,
            )
        self._point(center_x - radius, center_y)
        self._point(center_x + radius, center_y)
        mapped_x, mapped_y = self._point(center_x, center_y)
        if phys_w != logical_w:
            scale = phys_w / logical_w
            start = max(1, round(start * scale))
            end = max(1, round(end * scale))
            if start == end:
                end = start + (1 if end_radius > start_radius else -1)
        self._touch.send(
            f'pinch {mapped_x} {mapped_y} {start} {end} {duration} {phys_w} {phys_h}',
            timeout=max(TOUCH_COMMAND_TIMEOUT, duration / 1000.0 + 10.0),
        )

    def zoom(self, direction, duration_ms=450, *, center_jitter=None, radius_jitter=0,
             duration_jitter=0, distribution='gauss', rng=None):
        width, height = self.size
        near, far = width // 16, width // 4
        start, end = {'in': (near, far), 'out': (far, near)}[direction]
        self.pinch(
            width // 2, height // 2, start, end, duration_ms,
            center_jitter=center_jitter, radius_jitter=radius_jitter,
            duration_jitter=duration_jitter, distribution=distribution, rng=rng,
        )


__all__ = [
    'AdbDevice',
    'BASE_SIZE',
    'VALID_TOUCH_ENGINES',
    'build_touch_jar',
    'normalize_frame',
    'parse_resolution',
    'validate_resolution',
]
