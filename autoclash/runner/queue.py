import math

from autoclash.vision.clan_games_catalog import clan_games_issue
from autoclash.vision.magic_item_catalog import DEFAULT_BUY_ITEMS, DEFAULT_SELL_ITEMS

TASKS = {'sell': '出售', 'buy': '购买', 'capital': '都城进攻', 'home': '家乡进攻'}
RESOURCES = ('gold', 'elixir', 'dark_elixir')


def _clean_number(value, *, allow_float=False):
    if value is None or isinstance(value, bool):
        return None
    if allow_float:
        if isinstance(value, (int, float)) and math.isfinite(value) and value >= 0:
            return value
        return None
    if isinstance(value, int) and value >= 0:
        return value
    return None


def normalize_advanced_search(raw):
    data = raw if isinstance(raw, dict) else {}
    weighted = data.get('weighted') if isinstance(data.get('weighted'), dict) else {}
    combo = data.get('combo') if isinstance(data.get('combo'), dict) else {}
    return {
        'enabled': bool(data.get('enabled', False)),
        'weighted': {
            'enabled': bool(weighted.get('enabled', False)),
            'dark_weight': _clean_number(weighted.get('dark_weight'), allow_float=True),
            'threshold': _clean_number(weighted.get('threshold')),
        },
        'combo': {
            'enabled': bool(combo.get('enabled', False)),
            'gold_elixir_threshold': _clean_number(combo.get('gold_elixir_threshold')),
            'dark_elixir_threshold': _clean_number(combo.get('dark_elixir_threshold')),
        },
    }


def has_active_advanced_search(advanced_search):
    adv = normalize_advanced_search(advanced_search)
    if not adv['enabled']:
        return False
    w = adv['weighted']
    c = adv['combo']
    weighted_ok = w['enabled'] and w['dark_weight'] is not None and w['threshold'] is not None
    combo_ok = c['enabled'] and c['gold_elixir_threshold'] is not None and c['dark_elixir_threshold'] is not None
    return weighted_ok or combo_ok


def advanced_search_issue(advanced_search):
    adv = normalize_advanced_search(advanced_search)
    if not adv['enabled']:
        return None
    w = adv['weighted']
    c = adv['combo']
    if w['enabled'] and (w['dark_weight'] is None or w['threshold'] is None):
        return '高级条件 1 参数不完整'
    if c['enabled'] and (c['gold_elixir_threshold'] is None or c['dark_elixir_threshold'] is None):
        return '高级条件 2 参数不完整'
    if not w['enabled'] and not c['enabled']:
        return '已启用高级条件，请至少勾选并填写一项高级条件'
    return None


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
            adv_error = advanced_search_issue(home.get('advanced_search'))
            if adv_error:
                raise ValueError(f"{account['name']} {adv_error}")
            cg_error = clan_games_issue(home.get('clan_games'))
            if cg_error:
                raise ValueError(f"{account['name']} {cg_error}")
            has_normal = any(home[key] is not None for key in RESOURCES)
            if not has_normal and not has_active_advanced_search(home.get('advanced_search')):
                raise ValueError(f"{account['name']} 请至少设置一项家乡资源门槛或启用高级条件")
        queue.append(dict(account, tasks=tasks, ordinal=len(queue) + 1))
    if not queue:
        raise ValueError('请先勾选账号')
    return queue
