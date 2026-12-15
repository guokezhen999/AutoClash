import logging
from functools import lru_cache

from autoclash.runner.queue import RESOURCES, TASKS
from autoclash.vision.battle import load_templates
from autoclash.vision.sell_magic_item import ITEMS
from autoclash.workflows.account import detect_accounts, switch_account
from autoclash.workflows.buy_magic_item import buy_verified
from autoclash.workflows.capital import raid_once
from autoclash.workflows.launcher import recover_home, wait_home
from autoclash.workflows.search_opponent import search_opponent
from autoclash.workflows.sell_magic_item import sell_magic_item


@lru_cache(maxsize=1)
def _templates():
    return load_templates()


def scan_accounts(device, report):
    def record(screen, frame):
        if 'page' in screen:
            report('log', f"第 {screen['page']} 页 · 识别到 {len(screen['accounts'])} 个账号")

    result = detect_accounts(device, record=record)
    if result['state'] not in ('DONE', 'PARTIAL'):
        raise ValueError('未能检测账号')
    return result


def _home(device, settings, report):
    minimums = {key: settings[key] for key in RESOURCES if settings[key] is not None}
    total = settings['battles']
    maximum = settings['max_skips']
    progress = dict(completed_battles=0, skip_count=0)

    def skipped(count):
        progress['skip_count'] = count
        report('running', f'换人 {count}/{maximum}', progress)

    for number in range(1, total + 1):
        progress['skip_count'] = 0
        report('running', f'家乡第 {number}/{total} 场 · 搜索对手', progress)
        result = search_opponent(device, minimums, _templates(), max_skips=maximum,
                                 event_rewards=settings['event_rewards'], on_skip=skipped)
        if result['status'] == 'LIMIT':
            return 'limit', f'换人达到上限，已回营，本轮完成 {number - 1}/{total} 场', progress
        if result['status'] != 'DEPLOYED':
            raise ValueError(f"{result['phase']} · {result['status']} {result.get('reason', '')}")
        wait_home(device)
        progress['completed_battles'] = number
        report('running', f'已回营 · 完成 {number}/{total} 场', progress)
    return 'done', f'完成 {total} 场家乡进攻', progress


def _perform(device, task, account, report):
    if task == 'home':
        return _home(device, account['home'], report)
    if task == 'capital':
        result = raid_once(device)
        if result['status'] == 'NO_CHANCES':
            return 'done', '无剩余突袭次数', result
        if result['status'] != 'HOME':
            raise ValueError('都城未能正常回营')
        return 'done', f"已回营 · 突袭 {len(result['target_percents'])} 次", result
    result = {'sell': sell_magic_item, 'buy': buy_verified}[task](device)
    summary = '、'.join(f'{ITEMS[key]} × {value}' for key, value in result['submitted'].items())
    if result['state'] == 'UNVERIFIED':
        return 'unverified', f"奖章支出未核实：预计 {result['expected']}，实测 {result['spent']}", result
    if result['state'] != 'DONE':
        missing = '、'.join(ITEMS[key] for key in result.get('skipped', []))
        return 'failed', f'仅部分完成，未能确认：{missing}', result
    if task == 'buy':
        summary += f" · 花费 {result['spent']} 奖章"
    return 'done', f'已提交：{summary}', result


class WorkflowLog(logging.Handler):
    def __init__(self, report):
        super().__init__()
        self.report = report

    def emit(self, record):
        message = record.getMessage()
        if record.name.endswith(('.sell_magic_item', '.buy_magic_item', '.chest')) or message.startswith(
                ('突袭地图剩余', '兵种与法术', '都城结算', '选定随机', '战斗收尾', '选择摧毁率')):
            self.report('log', message)


def execute(device, queue, emit):
    partial = False
    for account in queue:
        ordinal = account['ordinal']
        name = account['name']
        task = None

        def report(state, message, details=None):
            emit(state, message, ordinal=ordinal, task=task, details=details)

        report('running', f'切换至 {name}')
        logger = logging.getLogger('autoclash.workflows')
        logger.setLevel(logging.INFO)
        handler = WorkflowLog(report)
        logger.addHandler(handler)
        try:
            switched = switch_account(device, name)
            if switched['state'] != 'SUBMITTED':
                raise ValueError(f"切号未提交：{switched['state']}")
            wait_home(device)
            report('log', '切号已提交，已进入家乡')
            for task in account['tasks']:
                report('running', f'开始{TASKS[task]}')
                state, message, details = _perform(device, task, account, report)
                report(state, message, details)
                if state not in ('done', 'limit'):
                    break
            else:
                partial |= state == 'limit'
                emit(state, '该账号执行结束', ordinal=ordinal)
                continue
        except Exception as error:
            message = str(error)[:500] or '执行异常'
            if task:
                report('failed', message)
        finally:
            logger.removeHandler(handler)
        partial = True
        emit('skipped', f'跳过该账号：{message}', ordinal=ordinal)
        if not recover_home(device, task):
            raise ValueError('无法安全恢复家乡，已终止该设备任务')
        emit('log', '已确认回到家乡', ordinal=ordinal)
    return 'partial' if partial else 'done'
