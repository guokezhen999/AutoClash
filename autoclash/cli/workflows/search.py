"""按金币、圣水、黑油门槛持续搜索对手，并在指定 --execute 时自动下兵。
.venv/bin/python -m autoclash.cli.workflows.search -s <序列号> --gold <值> [--execute]
"""

import argparse
from datetime import datetime
import logging
from pathlib import Path

import cv2

from autoclash.cli._common import (
    RESOLUTION_HELP,
    append_event,
    configure_logging,
    create_device,
    create_run_dir,
    dump_json,
    save_frame,
    write_result,
)
from autoclash.vision.battle import ARMY_DIR, load_templates
from autoclash.vision.opponent import inspect_opponent
from autoclash.workflows.search_opponent import RESOURCES, search_opponent


def main():
    parser = argparse.ArgumentParser(description='按资源门槛搜索对手并进攻（所有指定资源达标才进攻），默认只读')
    parser.add_argument('-s', '--serial', required=True, help='ADB 设备序列号')
    parser.add_argument('--gold', type=int, help='最低金币门槛')
    parser.add_argument('--elixir', type=int, help='最低圣水门槛')
    parser.add_argument('--dark-elixir', type=int, help='最低黑油门槛')
    parser.add_argument('--templates', type=Path, default=ARMY_DIR, help='兵种/法术/英雄模板目录')
    parser.add_argument('--resolution', help=RESOLUTION_HELP)
    parser.add_argument('--event-rewards', action='store_true', help='选择限时活动货币，优先符石')
    parser.add_argument('--restart-after-deploy', action='store_true', help='下完兵、法术和英雄技能后重启游戏回营')
    parser.add_argument('--execute', action='store_true', help='允许持续消耗金币换人并自动下兵')
    args = parser.parse_args()
    configure_logging()
    try:
        device = create_device(args.serial, resolution=args.resolution)
        if not args.execute:
            print(dump_json(inspect_opponent(device.screenshot(), include_loot=True)))
            return 0
    except (ValueError, RuntimeError, OSError, cv2.error) as error:
        logging.error('%s', error)
        return 1

    minimums = {key: getattr(args, key) for key in RESOURCES if getattr(args, key) is not None}
    if not minimums or min(minimums.values()) < 0:
        parser.error('执行时请指定至少一项非负门槛：--gold、--elixir、--dark-elixir')
    try:
        templates = load_templates(args.templates)
    except ValueError as error:
        parser.error(str(error))

    directory = create_run_dir('search')
    print(directory, flush=True)
    index = 0

    def record(phase, observation, frame):
        nonlocal index
        index += 1
        name = f"{index:03}_{observation['state']}.png"
        save_frame(directory / name, frame)
        entry = dict(time=datetime.now().isoformat(), file=name, phase=phase, **observation)
        if phase == 'BATTLE':
            if 'center' in observation:
                center, row = observation['center']
                image = frame[max(0, row - 135):row + 125, max(0, center - 110):center + 110]
            else:
                image = frame[719:]
            entry['crop'] = f"{index:03}_{observation.get('unit', 'bar')}_{observation['state']}.png"
            save_frame(directory / entry['crop'], image, fast_png=False)
        append_event(directory, entry)

    try:
        outcome = search_opponent(
            device, minimums, templates, record=record,
            event_rewards=args.event_rewards,
            restart_after_deploy=args.restart_after_deploy,
        )
    except (ValueError, RuntimeError, OSError, cv2.error) as error:
        outcome = {'status': 'FAILED', 'reason': str(error)}
    write_result(directory, outcome)
    return 0 if outcome['status'] in ('DEPLOYED', 'ATTACK_COOLDOWN') else 1


if __name__ == '__main__':
    raise SystemExit(main())
