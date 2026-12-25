"""只读识别对手搜索或预览界面状态及可掠夺战利品数值。
.venv/bin/python -m autoclash.cli.inspect.opponent [-s <序列号>] | --image <截图>
"""

from autoclash.cli._common import run_single_frame_inspect
from autoclash.vision.opponent import inspect_opponent


def main():
    return run_single_frame_inspect(
        '只读识别对手界面与战利品',
        lambda frame: inspect_opponent(frame, include_loot=True),
    )


if __name__ == '__main__':
    raise SystemExit(main())
