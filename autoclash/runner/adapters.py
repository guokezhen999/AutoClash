import logging
import time
from functools import lru_cache

from autoclash.device.jitter import sleep_jitter
from autoclash.runner.queue import RESOURCES, TASKS, has_active_advanced_search, normalize_advanced_search
from autoclash.vision.battle import load_templates
from autoclash.vision.clan_games_catalog import normalize_clan_games_config
from autoclash.vision.home import read_home_resources, resources_exceed_ratio
from autoclash.vision.magic_item_catalog import ITEM_LABELS
from autoclash.workflows.account import detect_accounts, detect_current_account, switch_account
from autoclash.workflows.buy_magic_item import buy_verified
from autoclash.workflows.capital import DEFAULT_DONATE_THRESHOLD, raid_once
from autoclash.workflows.clan_games import run_clan_games
from autoclash.workflows.cwl_medal import check_cwl_medals
from autoclash.workflows.interrupt import ReconnectedToHome
from autoclash.workflows.launcher import recover_home, wait_home
from autoclash.workflows.reinforcement import donate_loop
from autoclash.workflows.search_opponent import search_opponent
from autoclash.workflows.sell_magic_item import sell_magic_item
from autoclash.workflows.upgrade_wall import upgrade_walls


@lru_cache(maxsize=1)
def _templates():
    return load_templates()


def _error_recorder(device, capture, *, account=None, task=None):
    """Capture once per failure, even if the workflow reports it before cleanup."""
    saved = False

    def record(message, frame=None):
        nonlocal saved
        if not capture or saved:
            return
        try:
            if frame is None:
                frame = device.screenshot()
            saved = bool(capture.save(frame, account=account, task=task, state='ERROR',
                                      details={'reason': str(message)[:500]}))
        except Exception:
            # A failed screenshot must not mask the task failure or prevent recovery.
            logging.getLogger(__name__).warning('无法保存错误截图', exc_info=True)

    return record


def scan_accounts(device, report, capture=None):
    on_error = _error_recorder(device, capture, task='scan')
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
        result = detect_accounts(device, record=record, on_error=on_error)
        if result['state'] not in ('DONE', 'PARTIAL'):
            raise ValueError('未能检测账号')
    except Exception as error:
        on_error(error)
        raise
    finally:
        logger.removeHandler(handler)
    return result


def _read_home_snapshot(device, frame=None, *, attempts=3):
    current = frame
    for index in range(attempts):
        if current is None:
            current = device.screenshot()
        resources = read_home_resources(current)
        if resources is not None:
            return resources
        if index + 1 < attempts:
            sleep_jitter(0.35, 0.08)
            current = None
    return None


def _format_resources(resources):
    if not resources:
        return ''
    labels = (('gold', '金币'), ('elixir', '圣水'), ('dark_elixir', '黑油'))
    parts = []
    for key, label in labels:
        entry = resources.get(key) or {}
        amount = entry.get('amount')
        ratio = entry.get('ratio')
        if amount is None and ratio is None:
            continue
        amount_text = f'{amount:,}' if amount is not None else '?'
        ratio_text = f' ({round(ratio)}%)' if ratio is not None else ''
        parts.append(f'{label} {amount_text}{ratio_text}')
    return ' · '.join(parts)


def _home(device, settings, report, *, account_name=None, capture=None,
          skip_storage_ratio=None, stats=None, deadline=None):
    minimums = {key: settings[key] for key in RESOURCES if settings[key] is not None}
    advanced_search = normalize_advanced_search(settings.get('advanced_search'))
    restart = bool(settings.get('restart_after_deploy'))
    total = 1 if restart else settings['battles']
    maximum = settings['max_skips']
    progress = dict(completed_battles=0, skip_count=0)
    record = capture.opponent_recorder(account=account_name, task='home') if capture else None

    threshold = settings.get('wall_threshold')
    if stats is None and threshold is not None:
        stats = dict(home_attacks=0, resources=None)
    wall_record = capture.screen_recorder(account=account_name, task='home') if threshold and capture else None
    clan_games = normalize_clan_games_config(settings.get('clan_games'))
    clan_games_record = capture.screen_recorder(account=account_name, task='clan_games') if clan_games['enabled'] and capture else None
    clan_games_stop = False

    def maybe_run_clan_games():
        nonlocal clan_games_stop
        if not clan_games['enabled'] or clan_games_stop:
            return
        report('running', '检查部落竞赛任务', progress)
        cg_result = run_clan_games(device, clan_games, record=clan_games_record)
        cg_status = cg_result.get('status')
        if cg_status in ('SCORE_REACHED', 'MAX_SCORE', 'COOLDOWN', 'ABANDONED', 'NO_ENTRANCE', 'ALL_IN_RANGE'):
            clan_games_stop = True

    def refresh_resources(frame=None):
        fresh = _read_home_snapshot(device, frame)
        stats['resources'] = fresh
        if fresh is not None:
            report('log', f'当前资源：{_format_resources(fresh)}', {'resources': fresh})

    if stats is not None and stats.get('resources') is None:
        refresh_resources()

    def skipped(count):
        progress['skip_count'] = count
        report('running', f'换人 {count}/{maximum}', progress)

    if clan_games['enabled'] and clan_games['mode'] == 'abandon_only':
        maybe_run_clan_games()

    for number in range(1, total + 1):
        if deadline is not None and time.monotonic() >= deadline:
            break
        if threshold is not None:
            frame = upgrade_walls(device, stats.get('resources'), threshold,
                                  settings['wall_spend_percent'], record=wall_record)
            if frame is not None:
                refresh_resources(frame)
        if stats is not None and resources_exceed_ratio(stats.get('resources'), skip_storage_ratio):
            summary = _format_resources(stats['resources'])
            message = f'资源储量均 ≥ {skip_storage_ratio}%，跳过剩余家乡进攻（{summary}）'
            return 'full', message, {**progress, 'resources': stats['resources'], 'home_attacks': stats['home_attacks']}
        if clan_games['enabled'] and clan_games['mode'] != 'abandon_only':
            maybe_run_clan_games()
        progress['skip_count'] = 0
        report('running', f'家乡第 {number}/{total} 场 · 搜索对手', progress)
        result = search_opponent(device, minimums, _templates(), record=record, max_skips=maximum,
                                 event_rewards=settings['event_rewards'], on_skip=skipped,
                                 donate_reinforcements=settings.get('donate_reinforcements', False),
                                 request_reinforcements=settings.get('request_reinforcements', True),
                                 restart_after_deploy=restart,
                                 advanced_search=advanced_search)
        if result['status'] == 'LIMIT':
            return 'limit', f'换人达到上限，已回营，本轮完成 {number - 1}/{total} 场', progress
        if result['status'] == 'RECONNECTED':
            details = dict(progress)
            if stats is not None:
                fresh = _read_home_snapshot(device)
                stats['resources'] = fresh
                if fresh is not None:
                    details['resources'] = fresh
                details['home_attacks'] = stats['home_attacks']
            report('log', f'家乡第 {number}/{total} 场中途掉线重连回营，跳过当前步骤', details)
            continue
        if result['status'] != 'DEPLOYED':
            raise ValueError(f"{result['phase']} · {result['status']} {result.get('reason', '')}")
        progress['completed_battles'] += 1
        details = dict(progress)
        if stats is not None:
            stats['home_attacks'] += 1
            details['home_attacks'] = stats['home_attacks']
            fresh = _read_home_snapshot(device)
            stats['resources'] = fresh
            if fresh is not None:
                details['resources'] = fresh
        res_text = f" · {_format_resources(details.get('resources'))}" if details.get('resources') else ''
        report('running', f"已回营 · 完成 {progress['completed_battles']}/{total} 场{res_text}", details)
    final_details = dict(progress)
    if stats is not None:
        final_details['home_attacks'] = stats['home_attacks']
        if stats.get('resources') is not None:
            final_details['resources'] = stats['resources']
    return 'done', f"完成 {progress['completed_battles']} 场家乡进攻", final_details


def _perform(device, task, account, report, capture=None, *, stats=None, on_error=None):
    name = account['name']
    if task == 'home':
        return _home(
            device, account['home'], report, account_name=name, capture=capture,
            skip_storage_ratio=account.get('skip_storage_ratio'), stats=stats,
        )
    if task == 'capital':
        record = capture.screen_recorder(account=name, task='capital') if capture else None
        base_capital = stats['capital_attacks'] if stats is not None else 0

        def on_raid(count):
            if stats is not None:
                stats['capital_attacks'] = base_capital + count
                report('running', f'都城已完成第 {count} 次突袭', {'capital_attacks': stats['capital_attacks']})

        result = raid_once(device, record=record, on_attack=on_raid,
                           donate_threshold=account.get('capital_donate_threshold', DEFAULT_DONATE_THRESHOLD))
        if result['status'] == 'NO_CHANCES':
            return 'done', '无剩余突袭次数', result
        if result['status'] == 'RECONNECTED':
            raids = len(result['target_percents'])
            if stats is not None:
                stats['capital_attacks'] = max(stats['capital_attacks'], base_capital + raids)
                result = dict(result, capital_attacks=stats['capital_attacks'])
            return 'skipped', f'都城进攻中途掉线重连回营，已跳过（已完成 {raids} 次突袭）', result
        if result['status'] != 'HOME':
            raise ValueError('都城未能正常回营')
        raids = len(result['target_percents'])
        if stats is not None:
            stats['capital_attacks'] = max(stats['capital_attacks'], base_capital + raids)
            result = dict(result, capital_attacks=stats['capital_attacks'])
        return 'done', f'已回营 · 突袭 {raids} 次', result
    record = capture.screen_recorder(account=name, task=task) if capture else None
    if task == 'sell':
        result = sell_magic_item(device, record=record, items=account.get('sell_items'), on_error=on_error)
    else:
        result = buy_verified(device, record=record, items=account.get('buy_items'), on_error=on_error)
    if result['state'] == 'RECONNECTED':
        return 'skipped', f'{TASKS[task]}中途掉线重连回营，已跳过', result
    summary = '、'.join(f'{ITEM_LABELS[key]} × {value}' for key, value in result['submitted'].items())
    if result['state'] == 'UNVERIFIED':
        return 'unverified', f"奖章支出未核实：预计 {result['expected']}，实测 {result['spent']}", result
    if result['state'] != 'DONE':
        missing = '、'.join(ITEM_LABELS[key] for key in result.get('skipped', []))
        return 'failed', f'仅部分完成，未能确认：{missing}', result
    if task == 'buy':
        summary += f" · 花费 {result['spent']} 奖章"
    return 'done', f'已提交：{summary}', result


class WorkflowLog(logging.Handler):
    def __init__(self, report):
        super().__init__()
        self.report = report

    def emit(self, record):
        self.report('log', record.getMessage())


def _order_queue(queue, current_name):
    if not current_name:
        return list(queue), False
    for index, account in enumerate(queue):
        if account['name'] == current_name:
            return queue[index:] + queue[:index], True
    return list(queue), False


def _account_outcome(outcomes):
    issues = [(task, state, message) for task, state, message in outcomes if state not in ('done', 'limit', 'full')]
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


def _prepare_queue(device, queue, emit, capture, account_directory=None):
    on_error = _error_recorder(device, capture, task='account')
    detect_record = capture.screen_recorder(task='account') if capture else None
    detect_logger = logging.getLogger('autoclash.workflows')
    detect_logger.setLevel(logging.INFO)
    detect_handler = WorkflowLog(lambda state, message: emit(state, message))
    detect_logger.addHandler(detect_handler)
    try:
        emit('log', '正在识别当前登录账号')
        current_name = detect_current_account(device, account_directory or queue, record=detect_record,
                                              on_error=on_error)
    except Exception as error:
        on_error(error)
        raise
    finally:
        detect_logger.removeHandler(detect_handler)
    ordered, start_in_place = _order_queue(queue, current_name)
    if start_in_place:
        emit('log', f'当前已登录 {current_name}，从该账号开始执行')
    elif current_name:
        emit('log', f'当前已登录 {current_name}（未在本次队列中），从 {ordered[0]["name"]} 开始执行')

    return ordered, current_name if start_in_place else None


def _enter_account(device, name, already_here, report, capture, on_error):
    record = capture.screen_recorder(account=name, task='switch') if capture else None
    if already_here:
        frame = wait_home(device, record=record)
    else:
        switched = switch_account(device, name, record=record, wait_for_home=True, on_error=on_error)
        if switched['state'] == 'RECONNECTED':
            raise ReconnectedToHome('切号中途掉线重连已回到家乡，跳过当前账号')
        if switched['state'] != 'SUBMITTED':
            raise ValueError(f"切号未提交：{switched['state']}")
        frame = switched['frame']
    report('log', '当前已在目标账号，直接执行' if already_here else '切号已提交，已进入家乡')
    return frame


def execute_cwl_medals(device, queue, emit, capture=None, *, account_directory=None):
    ordered, active_name = _prepare_queue(device, queue, emit, capture, account_directory)
    partial = False
    for account in ordered:
        name, ordinal = account['name'], account['ordinal']
        task = None

        def report(state, message, details=None):
            emit(state, message, ordinal=ordinal, task=task, details=details)

        report('running', f'当前已在 {name}，准备查看奖章' if active_name == name else f'切换至 {name}')
        logger = logging.getLogger('autoclash.workflows')
        handler = WorkflowLog(report)
        logger.addHandler(handler)
        on_error = _error_recorder(device, capture, account=name, task='switch')
        try:
            _enter_account(device, name, active_name == name, report, capture, on_error)
            active_name = name
            task = 'cwl_medals'
            report('running', '查看联赛奖章')
            record = capture.screen_recorder(account=name, task=task) if capture else None
            on_error = _error_recorder(device, capture, account=name, task=task)
            balance = check_cwl_medals(device, record=record, on_error=on_error)
            report('done', f'联赛奖章 {balance}/2500', {'cwl_medals': balance})
            emit('done', '已返回家乡', ordinal=ordinal)
        except ReconnectedToHome as error:
            partial = True
            message = str(error)[:500] or '掉线重连已回到家乡，跳过当前步骤'
            if task:
                report('skipped', message)
            else:
                active_name = None
            emit('skipped', message, ordinal=ordinal)
        except Exception as error:
            partial = True
            active_name = None
            message = str(error)[:500] or '执行异常'
            on_error(message)
            if task:
                report('failed', message)
            emit('failed' if task else 'skipped', message, ordinal=ordinal)
            record = capture.screen_recorder(account=name, task=task or 'switch') if capture else None
            if not recover_home(device, task, record=record):
                raise ValueError('无法安全恢复家乡，已终止该设备任务')
        finally:
            logger.removeHandler(handler)
    return 'partial' if partial else 'done'


def execute_donate(device, queue, emit, capture=None, *, account_directory=None, loop_count=None):
    if loop_count is not None and loop_count < 1:
        raise ValueError('循环次数必须为正整数或无限循环')
    partial = False
    account_stats = {
        account['ordinal']: {'home_attacks': 0, 'donations': 0, 'donation_taps': 0, 'resources': None}
        for account in queue
    }
    ordered, active_name = _prepare_queue(device, queue, emit, capture, account_directory)
    resource_labels = {'gold': '金币', 'elixir': '圣水', 'dark_elixir': '黑油'}
    cycle = 0
    multi_round = loop_count is None or loop_count > 1
    while loop_count is None or cycle < loop_count:
        cycle += 1
        if multi_round:
            label = f'第 {cycle} 轮' if loop_count is None else f'第 {cycle}/{loop_count} 轮'
            emit('log', f'开始{label}捐兵循环')
        for account in ordered:
            ordinal = account['ordinal']
            name = account['name']
            duration_minutes = account['duration_minutes']
            threshold = account.get('resource_threshold')
            already_here = active_name == name
            task = None
            stats = account_stats[ordinal]

            def report(state, message, details=None):
                emit(state, message, ordinal=ordinal, task=task, details=details)

            def merged_details(extra=None):
                base = {
                    'donations': stats['donations'],
                    'donation_taps': stats['donation_taps'],
                    'home_attacks': stats['home_attacks'],
                }
                if stats.get('resources') is not None:
                    base['resources'] = stats['resources']
                if extra:
                    base.update(extra)
                return base

            report('running', f'当前已在 {name}，准备捐兵' if already_here else f'切换至 {name}')
            logger = logging.getLogger('autoclash.workflows')
            logger.setLevel(logging.INFO)
            handler = WorkflowLog(report)
            logger.addHandler(handler)
            on_error = _error_recorder(device, capture, account=name, task='switch')
            try:
                home_frame = _enter_account(device, name, already_here, report, capture, on_error)
                active_name = name
                resources = _read_home_snapshot(device, home_frame)
                stats['resources'] = resources
                last_ratios = None
                if resources is not None:
                    last_ratios = tuple(
                        round((resources.get(key) or {}).get('ratio'))
                        if (resources.get(key) or {}).get('ratio') is not None else None
                        for key in RESOURCES
                    )
                    report('log', f'当前资源：{_format_resources(resources)}', merged_details())

                task = 'donate'
                on_error = _error_recorder(device, capture, account=name, task=task)
                record = capture.screen_recorder(account=name, task=task) if capture else None
                deadline = time.monotonic() + duration_minutes * 60
                report('running', f'开始捐兵（计划 {duration_minutes} 分钟）', merged_details())

                home_settings = dict(
                    account['home'],
                    wall_threshold=None,
                    donate_reinforcements=False,
                    request_reinforcements=False,
                    clan_games={'enabled': False},
                )
                if (all(home_settings[key] is None for key in RESOURCES)
                        and not has_active_advanced_search(home_settings.get('advanced_search'))):
                    home_settings['elixir'] = 0
                effective_skip_ratio = account.get('skip_storage_ratio')
                if effective_skip_ratio is not None and threshold is not None:
                    effective_skip_ratio = max(effective_skip_ratio, threshold)

                def on_resources(fresh):
                    nonlocal last_ratios
                    stats['resources'] = fresh
                    ratios = tuple(
                        round((fresh.get(key) or {}).get('ratio'))
                        if (fresh.get(key) or {}).get('ratio') is not None else None
                        for key in RESOURCES
                    )
                    if ratios != last_ratios:
                        last_ratios = ratios
                        report('log', f'当前资源：{_format_resources(fresh)}', merged_details())

                def on_donated(donate_stats):
                    stats['donations'] += donate_stats['requests']
                    stats['donation_taps'] += donate_stats['taps']
                    report(
                        'running',
                        f"已捐兵 {stats['donations']} 次（点击卡片 {stats['donation_taps']} 次）",
                        merged_details(),
                    )

                def on_need_farm(low_keys, _res):
                    low_text = '、'.join(resource_labels.get(key, key) for key in low_keys)
                    report('running', f'{low_text}低于阈值 {threshold}%，开始家乡进攻补充资源', merged_details())

                    def farm_report(state, msg, details=None):
                        report(state, msg, merged_details(details))

                    state, msg, details = _home(
                        device, home_settings, farm_report, account_name=name, capture=capture,
                        skip_storage_ratio=effective_skip_ratio, stats=stats, deadline=deadline,
                    )
                    report('log', f'补资源进攻结束：{msg}', merged_details(details))
                    return state

                donate_loop(
                    device,
                    deadline=deadline,
                    resource_threshold=threshold,
                    on_resources=on_resources,
                    on_need_farm=on_need_farm,
                    on_donated=on_donated,
                    record=record,
                )
                summary = f"运行满 {duration_minutes} 分钟 · 捐兵 {stats['donations']} 次 · 补资源进攻 {stats['home_attacks']} 次"
                report('done', summary, merged_details())
                emit('done', summary, ordinal=ordinal)
            except ReconnectedToHome as error:
                partial = True
                active_name = None
                message = str(error)[:500] or '掉线重连已回到家乡，跳过当前账号'
                if task:
                    report('skipped', message, merged_details())
                emit('skipped', message, ordinal=ordinal)
            except Exception as error:
                partial = True
                active_name = None
                message = str(error)[:500] or '执行异常'
                on_error(message)
                if task:
                    report('failed', message, merged_details())
                emit('failed' if task else 'skipped', message, ordinal=ordinal)
                recover_record = capture.screen_recorder(account=name, task=task or 'switch') if capture else None
                if not recover_home(device, task, record=recover_record):
                    raise ValueError('无法安全恢复家乡，已终止该设备任务')
                emit('log', '已确认回到家乡', ordinal=ordinal)
            finally:
                logger.removeHandler(handler)
        if multi_round:
            label = f'第 {cycle} 轮' if loop_count is None else f'第 {cycle}/{loop_count} 轮'
            emit('log', f'{label}捐兵循环结束')
    return 'partial' if partial else 'done'


def execute(device, queue, emit, capture=None, *, loop_count=1):
    if loop_count is not None and loop_count < 1:
        raise ValueError('循环次数必须为正整数或无限循环')
    partial = False
    account_stats = {
        account['ordinal']: {'home_attacks': 0, 'capital_attacks': 0, 'resources': None}
        for account in queue
    }
    ordered, active_name = _prepare_queue(device, queue, emit, capture)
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
                on_error = _error_recorder(device, capture, account=name, task='switch')
                try:
                    home_frame = _enter_account(device, name, already_here, report, capture, on_error)
                    active_name = name
                    stats = account_stats[ordinal]
                    resources = _read_home_snapshot(device, home_frame)
                    stats['resources'] = resources
                    if resources is not None:
                        report('log', f'当前资源：{_format_resources(resources)}', {'resources': resources})
                except ReconnectedToHome as error:
                    active_name = None
                    message = str(error)[:500] or '切号中途掉线重连已回到家乡'
                    partial = True
                    emit('skipped', f'跳过该账号：{message}', ordinal=ordinal)
                    continue
                except Exception as error:
                    active_name = None
                    message = str(error)[:500] or '执行异常'
                    on_error(message)
                    partial = True
                    emit('skipped', f'跳过该账号：{message}', ordinal=ordinal)
                    recover_record = capture.screen_recorder(account=name, task='switch') if capture else None
                    if not recover_home(device, None, record=recover_record):
                        raise ValueError('无法安全恢复家乡，已终止该设备任务')
                    emit('log', '已确认回到家乡', ordinal=ordinal)
                    continue

                outcomes = []
                stats = account_stats[ordinal]
                for current_task in account['tasks']:
                    task = current_task
                    report('running', f'开始{TASKS[task]}')
                    on_error = _error_recorder(device, capture, account=name, task=task)
                    try:
                        state, message, details = _perform(
                            device, task, account, report, capture=capture, stats=stats, on_error=on_error,
                        )
                    except ReconnectedToHome as error:
                        state, message, details = 'skipped', str(error)[:500] or '掉线重连回营，已跳过', None
                    except Exception as error:
                        state, message, details = 'failed', str(error)[:500] or '执行异常', None
                    if state in ('failed', 'unverified'):
                        on_error(message)
                    report(state, message, details)
                    outcomes.append((current_task, state, message))
                    task = None
                    if state not in ('done', 'limit', 'full', 'skipped'):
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
