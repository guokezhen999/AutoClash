"""识别部落战界面或在指定 --execute 时按对方序号与下兵方向自动进攻。
.venv/bin/python -m autoclash.cli.workflows.clan_war -s <序列号> --target 3:左上 --target 5:右下 --execute
.venv/bin/python -m autoclash.cli.workflows.clan_war --image <截图>
"""

import argparse
import logging
from pathlib import Path

from autoclash.cli._common import (
    CLI_ERRORS,
    add_source_args,
    configure_logging,
    create_device,
    dump_json,
    load_frame,
    reject_image_execute,
)
from autoclash.vision.battle import ARMY_DIR, load_templates
from autoclash.vision.clan_war import (
    CLAN_WAR_DIRECTIONS,
    battle_star_count,
    clan_war_deployment_mask,
    clan_war_entrance,
    detect_clan_war,
    directional_deployment_region,
    war_scoreboard,
)
from autoclash.workflows.clan_war import attack_clan_war


def _parse_target(raw):
    if ':' not in raw and '：' not in raw:
        raise argparse.ArgumentTypeError(f'目标格式应为 序号:方向（如 3:左上），收到：{raw}')
    sep = ':' if ':' in raw else '：'
    idx_text, direction = raw.split(sep, 1)
    idx_text = idx_text.strip()
    direction = direction.strip()
    if not idx_text.isdigit() or not (1 <= int(idx_text) <= 50):
        raise argparse.ArgumentTypeError(f'对方序号需为 1~50 的整数：{idx_text}')
    if direction not in CLAN_WAR_DIRECTIONS:
        raise argparse.ArgumentTypeError(f'下兵方向需为 {"/".join(CLAN_WAR_DIRECTIONS)} 之一：{direction}')
    return {'index': int(idx_text), 'direction': direction}


def main():
    parser = argparse.ArgumentParser(description='部落战识别与指定序号/方向自动进攻，默认只读识别')
    add_source_args(parser, image_help='离线识别部落战截图，不连接设备')
    parser.add_argument('--templates', type=Path, default=ARMY_DIR, help='兵种/法术/英雄模板目录')
    parser.add_argument(
        '--target',
        action='append',
        type=_parse_target,
        help='进攻目标，格式为 序号:方向（如 3:左上），最多指定 2 次',
    )
    parser.add_argument('--auto-start-index', type=int, help='未满星时从该序号（含）起自动补星，满星时按指定目标进攻')
    parser.add_argument('--execute', action='store_true', help='实际执行部落战进攻，默认只识别')
    args = parser.parse_args()
    reject_image_execute(parser, args)
    configure_logging()
    try:
        if args.image:
            frame = load_frame(args.image)
            device = None
        else:
            device = create_device(args.serial, resolution=args.resolution)
            frame = device.screenshot()

        if not args.execute:
            screen = detect_clan_war(frame, scan_bases=True)
            if screen['state'] in ('WAR_MAP', 'WAR_BASE_CARD'):
                screen['scoreboard'] = war_scoreboard(frame)
            elif screen['state'] == 'HOME':
                screen['entrance'] = clan_war_entrance(frame)
            elif screen['state'] == 'BATTLE':
                screen['stars'] = battle_star_count(frame)
                try:
                    mask = clan_war_deployment_mask(frame)
                    screen['deployment_pixels'] = int(mask.sum())
                    if args.target:
                        direction = args.target[0]['direction']
                        region = directional_deployment_region(mask, direction)
                        screen['direction_pixels'] = {direction: int(region.sum())}
                except ValueError as err:
                    screen['deployment_error'] = str(err)
            print(dump_json(screen, indent=2))
            return 0

        if not args.target:
            parser.error('使用 --execute 时请通过 --target 至少指定 1 个目标（如 --target 3:左上）')
        templates = load_templates(args.templates)
        result = attack_clan_war(device, args.target, templates, auto_start_index=args.auto_start_index)
        print(dump_json(result, indent=2))
    except CLI_ERRORS as error:
        logging.error('%s', error)
        return 1
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
