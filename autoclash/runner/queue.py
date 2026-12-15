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
        if home['enabled'] and all(home[key] is None for key in RESOURCES):
            raise ValueError(f"{account['name']} 请至少设置一项家乡资源门槛")
        queue.append(dict(account, tasks=tasks, ordinal=len(queue) + 1))
    if not queue:
        raise ValueError('请先勾选账号')
    return queue
