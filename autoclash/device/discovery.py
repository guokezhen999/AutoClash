import re
import subprocess


from autoclash.device.adb_device import AdbDevice, validate_resolution

_HOST = re.compile(r'^(?:\[[0-9A-Fa-f:]+\]|[A-Za-z0-9](?:[A-Za-z0-9.-]*[A-Za-z0-9])?)$')
_WM_SIZE = re.compile(r'(Override|Physical)\s+size:\s*(\d+)x(\d+)')


def _run_adb(*args, timeout=6):
    try:
        return subprocess.run(['adb', *args], capture_output=True, text=True,
                              errors='replace', timeout=timeout)
    except FileNotFoundError as error:
        raise RuntimeError('找不到 adb，请安装 Android Platform Tools 并检查 PATH') from error
    except subprocess.TimeoutExpired as error:
        raise RuntimeError(f"adb {args[0]} 超时，请检查目标地址是否可达") from error
    except OSError as error:
        raise RuntimeError(f"无法执行 adb {args[0]}，请检查本机 ADB 环境") from error


def _normalize_address(target):
    text = (target or '').strip()
    if not text:
        raise ValueError('请输入 ADB 端口或 IP:端口（如 16384 或 127.0.0.1:16384）')
    if text.startswith('-') or any(ch.isspace() for ch in text):
        raise ValueError('地址格式无效，请输入端口（如 16384）或 IP:端口（如 127.0.0.1:16384）')
    if text.isdigit():
        host, port_text = '127.0.0.1', text
    else:
        if ':' not in text:
            raise ValueError('地址格式无效，请输入端口（如 16384）或 IP:端口（如 127.0.0.1:16384）')
        host, port_text = text.rsplit(':', 1)
        if not host or not port_text.isdigit() or '..' in host or not _HOST.fullmatch(host):
            raise ValueError('地址格式无效，请输入端口（如 16384）或 IP:端口（如 127.0.0.1:16384）')
        if host.lower() == 'localhost':
            host = '127.0.0.1'
    port = int(port_text)
    if not 1 <= port <= 65535:
        raise ValueError('端口号应在 1 到 65535 之间')
    return f'{host}:{port}'


def _parse_connect(result, address):
    lines = [line.strip() for line in f'{result.stdout}\n{result.stderr}'.splitlines()
             if line.strip() and not line.lstrip().startswith('*')]
    detail = lines[-1] if lines else ''
    ok = result.returncode == 0 and any(
        line.lower().startswith(('connected to ', 'already connected to ')) for line in lines
    )
    if not ok:
        raise RuntimeError(detail or f'无法连接到 {address}')
    return detail


def list_devices():
    result = _run_adb('devices', '-l', timeout=6)
    if result.returncode != 0:
        raise RuntimeError('无法获取设备列表，请检查 adb devices -l')
    devices = {}
    for line in result.stdout.splitlines():
        fields = line.split()
        if len(fields) < 2 or line.startswith(('List of devices', '*')):
            continue
        serial, state = fields[:2]
        model = next((field[6:] for field in fields[2:] if field.startswith('model:')), '')
        devices[serial] = dict(serial=serial, state=state, model=model.replace('_', ' '))
    return devices


def connect_device(target):
    address = _normalize_address(target)
    detail = _parse_connect(_run_adb('connect', address, timeout=8), address)
    devices = list_devices()
    if address in devices and devices[address]['state'] == 'offline':
        _run_adb('disconnect', address, timeout=5)
        detail = _parse_connect(_run_adb('connect', address, timeout=8), address)
        devices = list_devices()
    return dict(serial=address, message=detail, devices=devices)


def disconnect_device(serial):
    if ':' not in serial or serial.startswith('-'):
        return
    try:
        _run_adb('disconnect', serial, timeout=5)
    except RuntimeError:
        pass


def detect_device_resolution(serial):
    """Detect landscape screen resolution (width, height) from an online ADB device."""
    result = _run_adb('-s', serial, 'shell', 'wm', 'size', timeout=6)
    if result.returncode == 0:
        found = {}
        for match in _WM_SIZE.finditer(result.stdout):
            found[match.group(1)] = (int(match.group(2)), int(match.group(3)))
        pair = found.get('Override') or found.get('Physical')
        if pair:
            width, height = max(pair), min(pair)
            return validate_resolution(width, height)
    device = AdbDevice(serial, raw_screenshots=serial.startswith('127.0.0.1:'))
    frame = device.screenshot()
    height, width = frame.shape[:2]
    return validate_resolution(width, height)
