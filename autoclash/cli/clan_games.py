"""CLI runner for Clan Games (部落竞赛) workflow."""

import argparse
import json
import logging

from autoclash.device.adb_device import BASE_SIZE, AdbDevice
from autoclash.vision.clan_games_catalog import default_clan_games_tasks
from autoclash.workflows.clan_games import run_clan_games


def main():
    parser = argparse.ArgumentParser(description='Run Clan Games workflow on a connected device.')
    parser.add_argument('--serial', default=None, help='ADB device serial')
    parser.add_argument('--mode', choices=('accept', 'abandon_only'), default='accept')
    parser.add_argument('--max-score', type=int, default=None)
    parser.add_argument('--after-max-score', choices=('stop', 'abandon_only'), default='stop')
    parser.add_argument('--tasks', nargs='*', default=None, help='Task IDs to accept')
    args = parser.parse_args()

    logging.basicConfig(level=logging.INFO, format='%(asctime)s %(levelname)s %(message)s')
    device = AdbDevice(args.serial, logical_size=BASE_SIZE)
    config = {
        'enabled': True,
        'mode': args.mode,
        'max_score': args.max_score,
        'after_max_score': args.after_max_score,
        'tasks': list(default_clan_games_tasks()) if args.tasks is None else args.tasks,
    }
    result = run_clan_games(device, config)
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    main()
