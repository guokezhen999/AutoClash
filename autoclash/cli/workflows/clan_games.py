"""连接设备运行部落竞赛接取或放弃任务流程。
.venv/bin/python -m autoclash.cli.workflows.clan_games [-s <序列号>] [--mode accept|abandon_only]
"""

import argparse
import logging

from autoclash.cli._common import (
    CLI_ERRORS,
    RESOLUTION_HELP,
    configure_logging,
    create_device,
    dump_json,
)
from autoclash.vision.clan_games_catalog import (
    VALID_AFTER_MAX_SCORE,
    VALID_MODES,
    normalize_clan_games_config,
)
from autoclash.workflows.clan_games import run_clan_games


def main():
    parser = argparse.ArgumentParser(description='连接设备执行部落竞赛任务流程')
    parser.add_argument('-s', '--serial', default=None, help='ADB 设备序列号，留空自动识别')
    parser.add_argument('--resolution', help=RESOLUTION_HELP)
    parser.add_argument('--mode', choices=VALID_MODES, default='accept',
                        help='运行模式：accept 自动接取任务，abandon_only 仅放弃任务')
    parser.add_argument('--max-score', type=int, default=None, help='达到目标分数后触发后续策略')
    parser.add_argument('--after-max-score', choices=VALID_AFTER_MAX_SCORE, default='stop',
                        help='达到目标分数后的动作：stop 停止或 abandon_only 仅放弃')
    parser.add_argument('--tasks', nargs='*', default=None, help='允许接取的任务 ID 列表，留空使用默认任务集')
    args = parser.parse_args()
    configure_logging()
    try:
        config = normalize_clan_games_config(
            {
                'enabled': True,
                'mode': args.mode,
                'max_score': args.max_score,
                'after_max_score': args.after_max_score,
                'tasks': args.tasks,
            },
            strict=True,
        )
        device = create_device(args.serial, resolution=args.resolution)
        result = run_clan_games(device, config)
        print(dump_json(result, indent=2))
    except CLI_ERRORS as error:
        logging.error('%s', error)
        return 1
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
