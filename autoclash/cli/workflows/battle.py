"""识别对手预览或战斗页面，并在指定 --execute 时执行自动下兵。
.venv/bin/python -m autoclash.cli.workflows.battle -s <序列号> [--execute] | --image <截图>
"""

import argparse
import logging
from pathlib import Path

import cv2

from autoclash.cli._common import RESOLUTION_HELP, configure_logging, create_device, load_frame
from autoclash.vision.battle import ARMY_DIR, battle_cards, card_count, load_templates
from autoclash.vision.battle_end import event_currency, exit_control, reward_layout
from autoclash.vision.opponent import inspect_opponent
from autoclash.workflows.battle import BattleDisconnected, BattleReturnedHome, deploy_once


def main():
    parser = argparse.ArgumentParser(description='在对手预览或战斗页面执行同侧下兵，默认只读识别')
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument('-s', '--serial', help='ADB 设备序列号')
    source.add_argument('--image', type=Path, help='离线识别战斗截图，不连接设备')
    parser.add_argument('--templates', type=Path, default=ARMY_DIR, help='兵种/法术/英雄模板目录')
    parser.add_argument('--resolution', help=RESOLUTION_HELP)
    parser.add_argument('--event-rewards', action='store_true', help='选择限时活动货币，优先符石')
    parser.add_argument('--restart-after-deploy', action='store_true', help='下完兵、法术和英雄技能后重启游戏回营')
    parser.add_argument('--execute', action='store_true', help='实际缩放、滑动和下兵，默认只识别')
    args = parser.parse_args()
    if args.image and args.execute:
        parser.error('--image 只能用于只读识别')
    configure_logging()
    try:
        templates = load_templates(args.templates)
        if args.image:
            frame = load_frame(args.image)
            device = None
        else:
            device = create_device(args.serial, resolution=args.resolution)
            frame = device.screenshot()
        layout = reward_layout(frame) if args.event_rewards else None
        if not args.execute:
            if layout:
                print(layout, event_currency(frame, layout))
                return 0
            control = exit_control(frame)
            if control:
                print(control)
                return 0
            cards = battle_cards(frame, templates)
            if not cards:
                raise ValueError('未匹配到任何卡槽')
            for name, card in cards.items():
                print(f'{card.kind.value} {name} ×{card_count(frame, card)} '
                      f'位置={card.center} 相似度={card.score:.2f} 灰色={card.gray}')
            return 0
        if not layout and not exit_control(frame) and inspect_opponent(frame)['state'] not in ('OPPONENT_PREVIEW', 'IN_BATTLE'):
            raise ValueError('当前不在对手预览或战斗页面')
        deploy_once(
            device, frame, templates,
            event_rewards=args.event_rewards,
            restart_after_deploy=args.restart_after_deploy,
        )
    except (BattleDisconnected, BattleReturnedHome, ValueError, RuntimeError, OSError, cv2.error) as error:
        logging.error('%s', error)
        return 1
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
