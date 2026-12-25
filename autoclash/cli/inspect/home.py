"""只读识别家乡页面状态及金币、圣水、黑油与工人等资源信息。
.venv/bin/python -m autoclash.cli.inspect.home [-s <序列号>] | --image <截图>
"""

from autoclash.cli._common import run_single_frame_inspect
from autoclash.vision.home import detect_home, read_home_resources


def _inspect_home(frame):
    state, scores = detect_home(frame)
    payload = {
        'state': state,
        'scores': {name: round(score, 4) for name, score in scores.items()},
    }
    if state == 'HOME':
        payload['resources'] = read_home_resources(frame)
    return payload


def main():
    return run_single_frame_inspect('只读识别家乡状态及资源，不执行触控', _inspect_home)


if __name__ == '__main__':
    raise SystemExit(main())
