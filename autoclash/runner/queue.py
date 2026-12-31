from autoclash.vision.army_catalog import army_styles_issue, army_units_issue
from autoclash.vision.clan_games_catalog import clan_games_issue
from autoclash.vision.magic_item_catalog import DEFAULT_BUY_ITEMS, DEFAULT_SELL_ITEMS
from autoclash.workflows.search_config import (
    RESOURCES,
    advanced_search_issue,
    has_active_advanced_search,
    normalize_advanced_search,
)

TASKS = {'sell': '出售', 'buy': '购买', 'capital': '都城进攻', 'home': '家乡进攻'}


def build_queue(accounts):
    queue = []
    for account in accounts:
        if not account['selected']:
            continue
        home = account['home']
        tasks = [task for task in TASKS if (home['enabled'] if task == 'home' else account[task])]
        if not tasks:
            raise ValueError(f"{account['name']} 未开启任何任务")
        if account['sell'] and not account.get('sell_items', DEFAULT_SELL_ITEMS):
            raise ValueError(f"{account['name']} 请至少选择一项要出售的魔法物品")
        if account['buy'] and not account.get('buy_items', DEFAULT_BUY_ITEMS):
            raise ValueError(f"{account['name']} 请至少选择一项要购买的魔法物品")
        if home['enabled']:
            regular_enabled = bool(home.get('regular_enabled', True))
            ranked_enabled = bool(home.get('ranked_enabled', False))
            if not regular_enabled and not ranked_enabled:
                raise ValueError(f"{account['name']} 已开启家乡，请至少开启排位战或普通家乡进攻")
            cg_error = clan_games_issue(home.get('clan_games'))
            if cg_error:
                raise ValueError(f"{account['name']} {cg_error}")
            army_error = army_units_issue(home.get('deploy_units')) or army_styles_issue(home.get('army_styles'))
            if army_error:
                raise ValueError(f"{account['name']} {army_error}")
            if regular_enabled:
                adv_error = advanced_search_issue(home.get('advanced_search'))
                if adv_error:
                    raise ValueError(f"{account['name']} {adv_error}")
                has_normal = any(home[key] is not None for key in RESOURCES)
                if not has_normal and not has_active_advanced_search(home.get('advanced_search')):
                    raise ValueError(f"{account['name']} 请至少设置一项家乡资源门槛或启用高级条件")
        queue.append(dict(account, tasks=tasks, ordinal=len(queue) + 1))
    if not queue:
        raise ValueError('请先勾选账号')
    return queue
