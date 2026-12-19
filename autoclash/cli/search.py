import argparse
import json
import logging
from datetime import datetime
from pathlib import Path

import cv2

from autoclash.device.adb_device import BASE_SIZE, AdbDevice, parse_resolution
from autoclash.vision.battle import ARMY_DIR, load_templates
from autoclash.vision.opponent import inspect_opponent
from autoclash.workflows.search_opponent import RESOURCES, search_opponent


def main():
    parser = argparse.ArgumentParser(description='资源门槛为基础值乘以战利品倍数，所有指定资源达标才进攻')
    parser.add_argument('-s', '--serial', required=True)
    parser.add_argument('--gold', type=int, help='最低金币')
    parser.add_argument('--elixir', type=int, help='最低圣水')
    parser.add_argument('--dark-elixir', type=int, help='最低黑油')
    parser.add_argument('--templates', type=Path, default=ARMY_DIR)
    parser.add_argument('--resolution', help='设备分辨率，如 1600x900 或 2560x1440，留空自动识别')
    parser.add_argument('--event-rewards', action='store_true', help='选择限时活动货币，优先符石')
    parser.add_argument('--restart-after-deploy', action='store_true', help='下完兵、法术和英雄技能后重启游戏回营')
    parser.add_argument('--execute', action='store_true', help='允许持续消耗金币换人并自动下兵')
    args = parser.parse_args()
    device = AdbDevice(args.serial, resolution=parse_resolution(args.resolution), logical_size=BASE_SIZE)
    if not args.execute:
        print(inspect_opponent(device.screenshot(), include_loot=True))
        return 0
    minimums = {key: getattr(args, key) for key in RESOURCES if getattr(args, key) is not None}
    if not minimums or min(minimums.values()) < 0:
        parser.error('执行时请指定至少一项非负门槛：--gold、--elixir、--dark-elixir')
    try:
        templates = load_templates(args.templates)
    except ValueError as error:
        parser.error(str(error))
    logging.basicConfig(level=logging.INFO, format='%(asctime)s %(message)s')
    directory = Path('cache/test_runs') / datetime.now().strftime('search_%Y%m%d_%H%M%S_%f')
    directory.mkdir(parents=True)
    print(directory, flush=True)
    index = 0

    def record(phase, observation, frame):
        nonlocal index
        index += 1
        name = f"{index:03}_{observation['state']}.png"
        if not cv2.imwrite(str(directory / name), frame, [cv2.IMWRITE_PNG_COMPRESSION, 1]):
            raise OSError(name)
        entry = dict(time=datetime.now().isoformat(), file=name, phase=phase, **observation)
        if phase == 'BATTLE':
            if 'center' in observation:
                center, row = observation['center']
                image = frame[max(0, row-135):row+125, max(0, center-110):center+110]
            else:
                image = frame[719:]
            entry['crop'] = f"{index:03}_{observation.get('unit', 'bar')}_{observation['state']}.png"
            if not cv2.imwrite(str(directory / entry['crop']), image):
                raise OSError(entry['crop'])
        print(entry, flush=True)
        with (directory / 'events.jsonl').open('a') as log:
            print(json.dumps(entry), file=log)

    outcome = search_opponent(
        device, minimums, templates, record=record,
        event_rewards=args.event_rewards,
        restart_after_deploy=args.restart_after_deploy,
    )
    (directory / 'result.json').write_text(json.dumps(outcome, indent=2))
    print(outcome)
    return 0 if outcome['status'] == 'DEPLOYED' else 1


if __name__ == '__main__':
    raise SystemExit(main())
