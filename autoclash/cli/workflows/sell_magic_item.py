"""离线识别背包页面，或连接设备依次出售指定魔法物品。
.venv/bin/python -m autoclash.cli.workflows.sell_magic_item -s <序列号> [--items <ID|all>] | --image <路径>
"""

from autoclash.cli._common import run_magic_item_cli
from autoclash.vision.magic_item_catalog import SELL_ITEMS, normalize_sell_items
from autoclash.vision.sell_magic_item import detect_sell_magic_item
from autoclash.workflows.sell_magic_item import sell_magic_item


def main():
    return run_magic_item_cli(
        description='从家乡打开背包，依次出售指定的魔法物品',
        serial_help='连接设备并立即卖光选定物品',
        prefix='sell_magic_item',
        allowed_items=SELL_ITEMS,
        normalize_items=normalize_sell_items,
        detect_fn=detect_sell_magic_item,
        workflow_fn=sell_magic_item,
        save_frames=False,
    )


if __name__ == '__main__':
    raise SystemExit(main())
