import logging
from functools import lru_cache

from autoclash.runner.queue import RESOURCES, TASKS
from autoclash.vision.battle import load_templates
from autoclash.vision.sell_magic_item import ITEMS
from autoclash.workflows.account import detect_accounts, detect_current_account, switch_account
from autoclash.workflows.buy_magic_item import buy_verified
from autoclash.workflows.capital import raid_once
from autoclash.workflows.launcher import recover_home, wait_home
from autoclash.workflows.search_opponent import search_opponent
from autoclash.workflows.sell_magic_item import sell_magic_item


@lru_cache(maxsize=1)
def _templates():
    return load_templates()


def _capture_error(device, capture, *, account=None, task=None, message=None):
    if not capture:
        return
    try:
        frame = device.screenshot()
    except Exception:
        return
    capture.save(frame, account=account, task=task, state='ERROR',
                 details={'reason': message} if message else None)


def scan_accounts(device, report, capture=None):
    screen_record = capture.screen_recorder(task='scan') if capture else None

    def record(screen, frame):
        if screen_record:
            screen_record(screen, frame)
        if 'page' in screen:
            report('log', f"第 {screen['page']} 页 · 识别到 {len(screen['accounts'])} 个账号")

    logger = logging.getLogger('autoclash.workflows')
    logger.setLevel(logging.INFO)
    handler = WorkflowLog(report)
    logger.addHandler(handler)
    try:
        result = detect_accounts(device, record=record)
    except Exception as error:
        _capture_error(device, capture, task='scan', message=str(error)[:200])
        raise
    finally:
        logger.removeHandler(handler)
    if result['state'] not in ('DONE', 'PARTIAL'):
        raise ValueError('未能检测账号')
    return result


def _home(device, settings, report, *, account_name=None, capture=None):
    minimums = {key: settings[key] for key in RESOURCES if settings[key] is not None}
    restart = bool(settings.get('restart_after_deploy'))
    total = 1 if restart else settings['battles']
    maximum = settings['max_skips']
    progress = dict(completed_battles=0, skip_count=0)
    record = capture.opponent_recorder(account=account_name, task='home') if capture else None

    def skipped(count):
        progress['skip_count'] = count
        report('running', f'换人 {count}/{maximum}', progress)

    for number in range(1, total + 1):
        progress['skip_count'] = 0
        report('running', f'家乡第 {number}/{total} 场 · 搜索对手', progress)
        result = search_opponent(device, minimums, _templates(), record=record, max_skips=maximum,
                                 event_rewards=settings['event_rewards'], on_skip=skipped,
                                 restart_after_deploy=restart)
        if result['status'] == 'LIMIT':
            return 'limit', f'换人达到上限，已回营，本轮完成 {number - 1}/{total} 场', progress
        if result['status'] != 'DEPLOYED':
            raise ValueError(f"{result['phase']} · {result['status']} {result.get('reason', '')}")
        home_record = capture.screen_recorder(account=account_name, task='home') if capture else None
        wait_home(device, timeout=90 if restart else 45, record=home_record)
        progress['completed_battles'] = number
        report('running', f'已回营 · 完成 {number}/{total} 场', progress)
    return 'done', f'完成 {total} 场家乡进攻', progress


def _perform(device, task, account, report, capture=None):
    name = account['name']
    if task == 'home':
        return _home(device, account['home'], report, account_name=name, capture=capture)
    if task == 'capital':
        record = capture.screen_recorder(account=name, task='capital') if capture else None
        result = raid_once(device, record=record)
        if result['status'] == 'NO_CHANCES':
            return 'done', '无剩余突袭次数', result
        if result['status'] != 'HOME':
            raise ValueError('都城未能正常回营')
        return 'done', f"已回营 · 突袭 {len(result['target_percents'])} 次", result
    record = capture.screen_recorder(account=name, task=task) if capture else None
    result = {'sell': sell_magic_item, 'buy': buy_verified}[task](device, record=record)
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
        if record.name.endswith(('.sell_magic_item', '.buy_magic_item', '.chest', '.welcome', '.interrupt', '.reconnect', '.search_opponent')) or message.startswith(
                ('突袭地图剩余', '兵种与法术', '兵种、法术', '都城结算', '选定随机', '战斗收尾', '选择摧毁率',
                 '点击地图触发部署区域', '全部兵种', '施放', '跳过')) or '轮下兵：' in message:
            self.report('log', message)


def _order_queue(queue, current_name):
    if not current_name:
        return list(queue), False
    for index, account in enumerate(queue):
        if account['name'] == current_name:
            return queue[index:] + queue[:index], True
    return list(queue), False


def _account_outcome(outcomes):
    issues = [(task, state, message) for task, state, message in outcomes if state not in ('done', 'limit')]
    if not issues:
        state = 'limit' if any(state == 'limit' for _, state, _ in outcomes) else 'done'
        return state, '该账号执行结束'
    if len(issues) < len(outcomes):
        names = '、'.join(TASKS[task] for task, _, _ in issues)
        return 'partial', f'部分任务未完成：{names}'
    if len(issues) == 1:
        _, state, message = issues[0]
        return state, message
    names = '、'.join(TASKS[task] for task, _, _ in issues)
    if all(state == 'unverified' for _, state, _ in issues):
        return 'unverified', f'未核实：{names}'
    return 'failed', f'任务失败：{names}'


def execute(device, queue, emit, capture=None, *, loop_count=1):
    if loop_count is not None and loop_count < 1:
        raise ValueError('循环次数必须为正整数或无限循环')
    partial = False
    current_name = None
    detect_record = capture.screen_recorder(task='account') if capture else None
    detect_logger = logging.getLogger('autoclash.workflows')
    detect_logger.setLevel(logging.INFO)
    detect_handler = WorkflowLog(lambda state, message: emit(state, message))
    detect_logger.addHandler(detect_handler)
    try:
        emit('log', '正在识别当前登录账号')
        current_name = detect_current_account(device, record=detect_record)
    except Exception as error:
        emit('log', f'未能识别当前登录账号，按列表顺序执行：{str(error)[:200]}')
        recover_home(device, None, record=detect_record)
    finally:
        detect_logger.removeHandler(detect_handler)
    ordered, start_in_place = _order_queue(queue, current_name)
    if start_in_place:
        emit('log', f'当前已登录 {current_name}，从该账号开始执行')
    elif current_name:
        emit('log', f'当前已登录 {current_name}（未在本次队列中），从 {ordered[0]["name"]} 开始执行')

    active_name = current_name if start_in_place else None
    cycle = 0
    multi_round = loop_count is None or loop_count > 1
    while loop_count is None or cycle < loop_count:
        cycle += 1
        if multi_round:
            label = f'第 {cycle} 轮' if loop_count is None else f'第 {cycle}/{loop_count} 轮'
            emit('log', f'开始{label}循环')
        for account in ordered:
            ordinal = account['ordinal']
            name = account['name']
            task = None
            already_here = active_name == name

            def report(state, message, details=None):
                emit(state, message, ordinal=ordinal, task=task, details=details)

            report('running', f'当前已在 {name}，准备执行' if already_here else f'切换至 {name}')
            logger = logging.getLogger('autoclash.workflows')
            logger.setLevel(logging.INFO)
            handler = WorkflowLog(report)
            logger.addHandler(handler)
            try:
                try:
                    switch_record = capture.screen_recorder(account=name, task='switch') if capture else None
                    if already_here:
                        wait_home(device, record=switch_record)
                        report('log', '当前已在目标账号，直接执行')
                    else:
                        switched = switch_account(device, name, record=switch_record)
                        if switched['state'] != 'SUBMITTED':
                            raise ValueError(f"切号未提交：{switched['state']}")
                        wait_home(device, record=switch_record)
                        active_name = name
                        report('log', '切号已提交，已进入家乡')
                except Exception as error:
                    active_name = None
                    message = str(error)[:500] or '执行异常'
                    _capture_error(device, capture, account=name, task='switch', message=message)
                    partial = True
                    emit('skipped', f'跳过该账号：{message}', ordinal=ordinal)
                    recover_record = capture.screen_recorder(account=name, task='switch') if capture else None
                    if not recover_home(device, None, record=recover_record):
                        raise ValueError('无法安全恢复家乡，已终止该设备任务')
                    emit('log', '已确认回到家乡', ordinal=ordinal)
                    continue

                outcomes = []
                for current_task in account['tasks']:
                    task = current_task
                    report('running', f'开始{TASKS[task]}')
                    try:
                        state, message, details = _perform(device, task, account, report, capture=capture)
                        report(state, message, details)
                    except Exception as error:
                        state = 'failed'
                        message = str(error)[:500] or '执行异常'
                        _capture_error(device, capture, account=name, task=current_task, message=message)
                        report('failed', message)
                    outcomes.append((current_task, state, message))
                    task = None
                    if state not in ('done', 'limit'):
                        recover_record = capture.screen_recorder(account=name, task=current_task) if capture else None
                        if not recover_home(device, current_task, record=recover_record):
                            raise ValueError('无法安全恢复家乡，已终止该设备任务')
                        emit('log', '已确认回到家乡', ordinal=ordinal)

                account_state, account_message = _account_outcome(outcomes)
                partial |= account_state != 'done'
                emit(account_state, account_message, ordinal=ordinal)
            finally:
                logger.removeHandler(handler)
        if multi_round:
            label = f'第 {cycle} 轮' if loop_count is None else f'第 {cycle}/{loop_count} 轮'
            emit('log', f'{label}循环结束')
    return 'partial' if partial else 'done'
