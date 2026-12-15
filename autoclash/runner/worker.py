import json
import os
import signal
import sys
import threading


def _watch_parent():
    if not os.read(sys.stdin.fileno(), 1) and os.getpgrp() == os.getpid():
        os.killpg(os.getpid(), signal.SIGKILL)


def _send(**data):
    print(json.dumps(data, ensure_ascii=False), flush=True)


def _report(state, message, **fields):
    _send(state=state, message=message, **fields)


def main():
    job = json.loads(sys.stdin.buffer.readline())
    threading.Thread(target=_watch_parent, daemon=True).start()
    from autoclash.device.adb_device import BASE_SIZE, AdbDevice
    from autoclash.runner.adapters import execute, scan_accounts

    serial = job['serial']
    resolution = tuple(job['resolution']) if job.get('resolution') else None
    device = AdbDevice(serial, raw_screenshots=serial.startswith('127.0.0.1:'),
                       resolution=resolution, logical_size=BASE_SIZE)
    if job['kind'] == 'scan':
        scan = scan_accounts(device, _report)
        message = f"识别到 {len(scan['accounts'])} 个账号，已返回家乡"
        if scan['state'] == 'PARTIAL':
            message += '，列表可能不完整'
        _send(status=scan['state'].lower(), message=message, scan=scan)
    else:
        status = execute(device, job['queue'], _report)
        _send(status=status, message='任务全部完成' if status == 'done' else '执行结束，部分账号未全部完成')


if __name__ == '__main__':
    try:
        main()
    except Exception as error:
        _send(status='failed', message=str(error)[:500] or '设备执行异常')
