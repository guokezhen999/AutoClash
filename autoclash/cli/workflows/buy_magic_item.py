"""离线识别商人页面，或连接设备花费突袭奖章购买指定魔法物品。
.venv/bin/python -m autoclash.cli.workflows.buy_magic_item -s <序列号> [--items <ID|all>] | --image <路径>
"""

from autoclash.cli._common import run_magic_item_cli
from autoclash.vision.buy_magic_item import detect_buy_magic_item
from autoclash.vision.magic_item_catalog import BUY_ITEMS, normalize_buy_items
from autoclash.workflows.buy_magic_item import buy_verified


def main():
    return run_magic_item_cli(
        description='用突袭奖章购买指定的魔法物品',
        serial_help='连接设备并立即花费突袭奖章购买选定物品',
        prefix='buy_magic_item',
        allowed_items=BUY_ITEMS,
        normalize_items=normalize_buy_items,
        detect_fn=detect_buy_magic_item,
        workflow_fn=buy_verified,
        save_frames=True,
    )


if __name__ == '__main__':
    raise SystemExit(main())
