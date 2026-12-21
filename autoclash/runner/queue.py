from autoclash.vision.magic_item_catalog import DEFAULT_BUY_ITEMS, DEFAULT_SELL_ITEMS

TASKS = {'sell': '出售', 'buy': '购买', 'capital': '都城进攻', 'home': '家乡进攻'}
RESOURCES = ('gold', 'elixir', 'dark_elixir')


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
        if home['enabled'] and all(home[key] is None for key in RESOURCES):
            raise ValueError(f"{account['name']} 请至少设置一项家乡资源门槛")
        queue.append(dict(account, tasks=tasks, ordinal=len(queue) + 1))
    if not queue:
        raise ValueError('请先勾选账号')
    return queue
