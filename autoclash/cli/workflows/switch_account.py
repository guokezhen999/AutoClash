"""离线识别账号页目标位置，或连接设备切换到指定的 Supercell ID 账号。
.venv/bin/python -m autoclash.cli.workflows.switch_account -s <序列号> <账号名> | --image <路径> <账号名>
"""

from autoclash.cli.workflows.detect_accounts import main as run


def main():
    return run(switch=True)


if __name__ == '__main__':
    raise SystemExit(main())
