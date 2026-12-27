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
    from autoclash.runner.adapters import execute, execute_clan_war, execute_cwl_medals, execute_donate, scan_accounts
    from autoclash.runner.capture import CaptureRecorder

    serial = job['serial']
    resolution = tuple(job['resolution']) if job.get('resolution') else None
    capture = None
    if job.get('capture_path'):
        capture = CaptureRecorder(job['capture_path'], errors_only=job.get('errors_only', False))
    device = AdbDevice(serial, resolution=resolution, logical_size=BASE_SIZE)
    try:
        if job['kind'] == 'scan':
            scan = scan_accounts(device, _report, capture=capture)
            total = len(scan['accounts'])
            tagged = sum(bool(card.get('tag')) for card in scan['accounts'])
            message = f"识别到 {total} 个账号，获取玩家标签 {tagged}/{total}"
            message += '，已返回家乡' if scan.get('home_recovered', True) else '，未能返回家乡'
            if scan.get('list_incomplete'):
                message += '，列表可能不完整'
            _send(status=scan['state'].lower(), message=message, scan=scan)
        elif job['kind'] == 'cwl_medals':
            status = execute_cwl_medals(device, job['queue'], _report, capture=capture,
                                        account_directory=job.get('account_directory'))
            _send(status=status, message='联赛奖章查看完成' if status == 'done' else '部分账号未能读取联赛奖章')
        elif job['kind'] == 'donate':
            status = execute_donate(device, job['queue'], _report, capture=capture,
                                    account_directory=job.get('account_directory'),
                                    loop_count=job.get('loop_count'))
            _send(status=status, message='捐兵模式已完成' if status == 'done' else '捐兵模式结束，部分账号出现异常')
        elif job['kind'] == 'clan_war':
            status = execute_clan_war(device, job['queue'], _report, capture=capture,
                                      account_directory=job.get('account_directory'),
                                      preserve_order=bool(job.get('preserve_order')))
            _send(status=status, message='部落战已完成' if status == 'done' else '部落战结束，部分账号出现异常')
        else:
            status = execute(
                device, job['queue'], _report, capture=capture,
                loop_count=job.get('loop_count', 1),
            )
            _send(status=status, message='任务全部完成' if status == 'done' else '执行结束，部分账号未全部完成')
    finally:
        device.close()


if __name__ == '__main__':
    try:
        main()
    except Exception as error:
        _send(status='failed', message=str(error)[:500] or '设备执行异常')
