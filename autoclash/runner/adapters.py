import logging
import time
from contextlib import contextmanager
from functools import lru_cache

from autoclash.device.jitter import sleep_jitter
from autoclash.runner.queue import RESOURCES, TASKS, has_active_advanced_search, normalize_advanced_search
from autoclash.vision.army_catalog import normalize_army_units
from autoclash.vision.battle import load_templates
from autoclash.vision.clan_games_catalog import normalize_clan_games_config
from autoclash.vision.home import read_home_gems, read_home_resources, resources_exceed_ratio
from autoclash.vision.magic_item_catalog import ITEM_LABELS
from autoclash.workflows.account import detect_accounts, detect_current_account, switch_account
from autoclash.workflows.buy_magic_item import buy_verified
from autoclash.workflows.capital import DEFAULT_DONATE_THRESHOLD, raid_once
from autoclash.workflows.clan_games import run_clan_games
from autoclash.workflows.clan_war import attack_clan_war
from autoclash.workflows.cwl_medal import check_cwl_medals
from autoclash.workflows.interrupt import ReconnectedToHome, account_reconnect_scope
from autoclash.workflows.launcher import recover_home, wait_home
from autoclash.workflows import reinforcement
from autoclash.workflows.reinforcement import donate_loop
from autoclash.workflows.search_opponent import attack_ranked, search_opponent
from autoclash.workflows.sell_magic_item import sell_magic_item
from autoclash.workflows.upgrade_wall import upgrade_walls


RESOURCE_LABELS = (('gold', '金币'), ('elixir', '圣水'), ('dark_elixir', '黑油'))
RESOURCE_LABEL_MAP = dict(RESOURCE_LABELS)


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


@contextmanager
def _workflow_logging(report):
    logger = logging.getLogger('autoclash.workflows')
    logger.setLevel(logging.INFO)
    handler = WorkflowLog(report)
    logger.addHandler(handler)
    try:
        yield
    finally:
        logger.removeHandler(handler)


def _iter_rounds(loop_count, emit, label_suffix):
    if loop_count is not None and loop_count < 1:
        raise ValueError('循环次数必须为正整数或无限循环')
    cycle = 0
    multi_round = loop_count is None or loop_count > 1
    while loop_count is None or cycle < loop_count:
        cycle += 1
        label = f'第 {cycle} 轮' if loop_count is None else f'第 {cycle}/{loop_count} 轮'
        if multi_round:
            emit('log', f'开始{label}{label_suffix}')
        yield cycle
        if multi_round:
            emit('log', f'{label}{label_suffix}结束')


def _recover_home_or_abort(device, task, *, account_name, ordinal, emit, capture):
    recover_record = capture.screen_recorder(account=account_name, task=task or 'switch') if capture else None
    if not recover_home(device, task, record=recover_record):
        raise ValueError('无法安全恢复家乡，已终止该设备任务')
    emit('log', '已确认回到家乡', ordinal=ordinal)


def _resource_ratios(resources):
    if resources is None:
        return None
    return tuple(
        round((resources.get(key) or {}).get('ratio'))
        if (resources.get(key) or {}).get('ratio') is not None else None
        for key in RESOURCES
    )


def scan_accounts(device, report, capture=None):
    on_error = _error_recorder(device, capture, task='scan')
    screen_record = capture.screen_recorder(task='scan') if capture else None

    def record(screen, frame):
        if screen_record:
            screen_record(screen, frame)
        if 'page' in screen and not screen.get('requested'):
            report('log', f"第 {screen['page']} 页 · 识别到 {len(screen['accounts'])} 个账号")

    with _workflow_logging(report):
        try:
            result = detect_accounts(device, record=record, on_error=on_error)
            if result['state'] not in ('DONE', 'PARTIAL'):
                raise ValueError('未能检测账号')
        except Exception as error:
            on_error(error)
            raise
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
    parts = []
    for key, label in RESOURCE_LABELS:
        entry = resources.get(key) or {}
        amount = entry.get('amount')
        ratio = entry.get('ratio')
        if amount is None and ratio is None:
            continue
        amount_text = f'{amount:,}' if amount is not None else '?'
        ratio_text = f' ({round(ratio)}%)' if ratio is not None else ''
        parts.append(f'{label} {amount_text}{ratio_text}')
    gems = (resources.get('gems') or {}).get('amount')
    if gems is not None:
        parts.append(f'宝石 {gems:,}')
    return ' · '.join(parts)


def _home(device, settings, report, *, account_name=None, capture=None,
          skip_storage_ratio=None, stats=None, deadline=None):
    ranked_enabled = bool(settings.get('ranked_enabled', False))
    regular_enabled = bool(settings.get('regular_enabled', True))
    minimums = {key: settings[key] for key in RESOURCES if settings[key] is not None}
    advanced_search = normalize_advanced_search(settings.get('advanced_search'))
    deploy_units = (
        normalize_army_units(settings['deploy_units'], strict=False)
        if settings.get('deploy_units') is not None else None
    )
    restart = bool(settings.get('restart_after_deploy'))
    ranked_total = (1 if restart else settings.get('ranked_battles', 1)) if ranked_enabled else 0
    regular_total = (1 if restart else settings['battles']) if regular_enabled else 0
    maximum = settings['max_skips']
    want_donate = bool(settings.get('donate_reinforcements', False))
    want_request = bool(settings.get('request_reinforcements', True))
    progress = dict(completed_battles=0, skip_count=0)
    record = capture.opponent_recorder(account=account_name, task='home') if capture else None

    threshold = settings.get('wall_threshold')
    if stats is None and threshold is not None:
        stats = dict(home_attacks=0, resources=None)
    wall_record = capture.screen_recorder(account=account_name, task='home') if threshold and capture else None
    clan_games = normalize_clan_games_config(settings.get('clan_games'))
    clan_games_record = capture.screen_recorder(account=account_name, task='clan_games') if clan_games['enabled'] and capture else None
    clan_games_stop = False
    need_post_reinforcement = False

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

    def build_details(*, refresh=False, increment_attacks=False):
        details = dict(progress)
        if stats is not None:
            if increment_attacks:
                stats['home_attacks'] += 1
            if refresh:
                stats['resources'] = _read_home_snapshot(device)
            details['home_attacks'] = stats['home_attacks']
            if stats.get('resources') is not None:
                details['resources'] = stats['resources']
        return details

    def flush_deferred_reinforcement():
        nonlocal need_post_reinforcement
        if not need_post_reinforcement or not (want_donate or want_request):
            return
        need_post_reinforcement = False
        home_record = (lambda s, img: record('HOME', s, img)) if record else None
        frame = wait_home(device, timeout=45, record=home_record, zoom_out=True)
        chat_record = (lambda s, img: record('REINFORCEMENT', s, img)) if record else None
        reinforcement.handle_reinforcements(
            device, frame, donate=want_donate, request=want_request, record=chat_record,
        )

    if stats is not None and stats.get('resources') is None:
        refresh_resources()

    def skipped(count):
        progress['skip_count'] = count
        report('running', f'换人 {count}/{maximum}', progress)

    if clan_games['enabled'] and clan_games['mode'] == 'abandon_only':
        maybe_run_clan_games()

    common_kwargs = dict(
        record=record,
        event_rewards=settings['event_rewards'],
        restart_after_deploy=restart,
    )
    if deploy_units is not None:
        common_kwargs['deploy_units'] = deploy_units
    if settings.get('siege_priority'):
        common_kwargs['siege_priority'] = settings['siege_priority']
    if settings.get('army_styles'):
        common_kwargs['army_styles'] = settings['army_styles']

    ranked_completed = 0
    ranked_skip_message = None
    defer_ranked_reinforcement = regular_total > 0
    for number in range(1, ranked_total + 1):
        if deadline is not None and time.monotonic() >= deadline:
            break
        if threshold is not None:
            frame = upgrade_walls(device, stats.get('resources'), threshold,
                                  settings['wall_spend_percent'], record=wall_record)
            if frame is not None:
                refresh_resources(frame)
        if clan_games['enabled'] and clan_games['mode'] != 'abandon_only':
            maybe_run_clan_games()
        progress['skip_count'] = 0
        report('running', f'排位战第 {number}/{ranked_total} 场 · 进入排位赛', progress)
        result = attack_ranked(
            device, _templates(), **common_kwargs,
            donate_reinforcements=False if defer_ranked_reinforcement else want_donate,
            request_reinforcements=False if defer_ranked_reinforcement else want_request,
        )
        if result['status'] == 'RANKED_REGISTERED':
            ranked_skip_message = '排位战已报名（锦标赛筹备中），跳过本轮排位赛'
            report('log', ranked_skip_message, build_details())
            break
        if result['status'] == 'RANKED_COOLDOWN':
            ranked_skip_message = '排位战进攻需等待，跳过本轮剩余排位赛'
            report('log', ranked_skip_message, build_details())
            break
        if result['status'] == 'RANKED_UNAVAILABLE':
            ranked_skip_message = '排位战当前不可进攻，跳过本轮排位赛'
            report('log', ranked_skip_message, build_details())
            break
        if result['status'] == 'RECONNECTED':
            details = build_details(refresh=True)
            report('log', f'排位战第 {number}/{ranked_total} 场中途掉线重连回营，跳过当前步骤', details)
            continue
        if result['status'] != 'DEPLOYED':
            raise ValueError(f"{result['phase']} · {result['status']} {result.get('reason', '')}")
        ranked_completed += 1
        progress['completed_battles'] += 1
        if defer_ranked_reinforcement:
            need_post_reinforcement = True
        details = build_details(refresh=True, increment_attacks=True)
        res_text = f" · {_format_resources(details.get('resources'))}" if details.get('resources') else ''
        report('running', f"排位战已回营 · 完成 {ranked_completed}/{ranked_total} 场{res_text}", details)

    regular_completed = 0
    for number in range(1, regular_total + 1):
        if deadline is not None and time.monotonic() >= deadline:
            break
        if threshold is not None:
            frame = upgrade_walls(device, stats.get('resources'), threshold,
                                  settings['wall_spend_percent'], record=wall_record)
            if frame is not None:
                refresh_resources(frame)
        if stats is not None and resources_exceed_ratio(stats.get('resources'), skip_storage_ratio):
            flush_deferred_reinforcement()
            summary = _format_resources(stats['resources'])
            prefix = f'完成 {ranked_completed} 场排位战；' if ranked_completed else ''
            message = f'{prefix}资源储量均 ≥ {skip_storage_ratio}%，跳过剩余家乡进攻（{summary}）'
            return 'full', message, build_details()
        if clan_games['enabled'] and clan_games['mode'] != 'abandon_only':
            maybe_run_clan_games()
        progress['skip_count'] = 0
        report('running', f'家乡第 {number}/{regular_total} 场 · 搜索对手', progress)
        search_kwargs = dict(
            common_kwargs,
            max_skips=maximum,
            on_skip=skipped,
            donate_reinforcements=want_donate,
            request_reinforcements=want_request,
            advanced_search=advanced_search,
        )
        result = search_opponent(device, minimums, _templates(), **search_kwargs)
        if result['status'] == 'ATTACK_COOLDOWN':
            flush_deferred_reinforcement()
            prefix = f'完成 {ranked_completed} 场排位战；' if ranked_completed else ''
            return 'skipped', f'{prefix}常规战进攻需等待，已回营，跳过本轮剩余家乡进攻', build_details()
        if result['status'] == 'LIMIT':
            flush_deferred_reinforcement()
            prefix = f'完成 {ranked_completed} 场排位战；' if ranked_completed else ''
            return 'limit', f'{prefix}换人达到上限，已回营，本轮完成 {number - 1}/{regular_total} 场', progress
        if result['status'] == 'RECONNECTED':
            details = build_details(refresh=True)
            report('log', f'家乡第 {number}/{regular_total} 场中途掉线重连回营，跳过当前步骤', details)
            continue
        if result['status'] != 'DEPLOYED':
            raise ValueError(f"{result['phase']} · {result['status']} {result.get('reason', '')}")
        need_post_reinforcement = False
        regular_completed += 1
        progress['completed_battles'] += 1
        details = build_details(refresh=True, increment_attacks=True)
        res_text = f" · {_format_resources(details.get('resources'))}" if details.get('resources') else ''
        report('running', f"已回营 · 完成 {regular_completed}/{regular_total} 场{res_text}", details)

    flush_deferred_reinforcement()
    if ranked_total > 0 and regular_total == 0:
        if ranked_completed == 0 and ranked_skip_message:
            return 'skipped', ranked_skip_message, build_details()
        return 'done', f'完成 {ranked_completed} 场排位战', build_details()
    if ranked_completed > 0:
        return 'done', f'完成 {ranked_completed} 场排位战、{regular_completed} 场家乡进攻', build_details()
    return 'done', f"完成 {progress['completed_battles']} 场家乡进攻", build_details()


def _perform(device, task, account, report, capture=None, *, stats=None, on_error=None):
    name = account['name']
    if task == 'home':
        return _home(
            device, account['home'], report, account_name=name, capture=capture,
            skip_storage_ratio=account.get('skip_storage_ratio'), stats=stats,
        )
    if task == 'capital':
        base_capital = stats['capital_attacks'] if stats is not None else 0
        if stats is not None and stats.get('capital_finished'):
            return 'done', '本次运行已完成都城突袭', {'status': 'NO_CHANCES', 'capital_attacks': base_capital}
        record = capture.screen_recorder(account=name, task='capital') if capture else None

        def on_raid(count):
            if stats is not None:
                stats['capital_attacks'] = base_capital + count
                report('running', f'都城已完成第 {count} 次突袭', {'capital_attacks': stats['capital_attacks']})

        result = raid_once(device, record=record, on_attack=on_raid,
                           donate_threshold=account.get('capital_donate_threshold', DEFAULT_DONATE_THRESHOLD))
        if result['status'] == 'NO_CHANCES':
            return 'done', '无剩余突袭次数', result
        if result['status'] not in ('RECONNECTED', 'HOME'):
            raise ValueError('都城未能正常回营')
        raids = len(result['target_percents'])
        if stats is not None:
            stats['capital_attacks'] = max(stats['capital_attacks'], base_capital + raids)
            result = dict(result, capital_attacks=stats['capital_attacks'])
        if result['status'] == 'RECONNECTED':
            return 'skipped', f'都城进攻中途掉线重连回营，已跳过（已完成 {raids} 次突袭）', result
        if stats is not None and raids:
            stats['capital_finished'] = True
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


def _prepare_queue(device, queue, emit, capture, account_directory=None, *, preserve_order=False):
    on_error = _error_recorder(device, capture, task='account')
    detect_record = capture.screen_recorder(task='account') if capture else None
    with _workflow_logging(lambda state, message: emit(state, message)):
        try:
            emit('log', '正在识别当前登录账号')
            current_name = detect_current_account(device, account_directory or queue, record=detect_record,
                                                  on_error=on_error)
        except Exception as error:
            on_error(error)
            raise
    if preserve_order:
        ordered = list(queue)
        start_in_place = bool(current_name and ordered and ordered[0]['name'] == current_name)
    else:
        ordered, start_in_place = _order_queue(queue, current_name)
    if start_in_place:
        emit('log', f'当前已登录 {current_name}，从该账号开始执行')
    elif current_name:
        if preserve_order:
            emit('log', f'当前已登录 {current_name}，按指定顺序从 {ordered[0]["name"]} 开始执行')
        else:
            emit('log', f'当前已登录 {current_name}（未在本次队列中），从 {ordered[0]["name"]} 开始执行')

    return ordered, current_name if start_in_place else None


def _enter_account(device, name, already_here, report, capture, on_error):
    record = capture.screen_recorder(account=name, task='switch') if capture else None
    if already_here:
        frame = wait_home(device, record=record, zoom_out=True)
    else:
        switched = switch_account(device, name, record=record, wait_for_home=True, on_error=on_error)
        if switched['state'] == 'RECONNECTED':
            raise ReconnectedToHome('切号中途掉线重连已回到家乡，跳过当前账号')
        if switched['state'] != 'SUBMITTED':
            raise ValueError(f"切号未提交：{switched['state']}")
        frame = switched['frame']
    report('log', '当前已在目标账号，直接执行' if already_here else '切号已提交，已进入家乡')
    return frame


def _run_single_task_account(device, account, *, active_name, start_label, reconnect_fallback,
                             emit, capture, body, details_fn=None):
    name, ordinal = account['name'], account['ordinal']
    already_here = active_name == name
    task = None

    def report(state, message, details=None):
        emit(state, message, ordinal=ordinal, task=task, details=details)

    report('running', f'当前已在 {name}，{start_label}' if already_here else f'切换至 {name}')
    on_error = _error_recorder(device, capture, account=name, task='switch')

    def begin_task(task_name):
        nonlocal task, on_error
        task = task_name
        on_error = _error_recorder(device, capture, account=name, task=task)
        record = capture.screen_recorder(account=name, task=task) if capture else None
        return record, on_error

    with _workflow_logging(report), account_reconnect_scope():
        try:
            home_frame = _enter_account(device, name, already_here, report, capture, on_error)
            active_name = name
            body(home_frame, report, begin_task)
            return active_name, False
        except ReconnectedToHome as error:
            message = str(error)[:500] or reconnect_fallback
            if task:
                report('skipped', message, details_fn() if details_fn else None)
            emit('skipped', message, ordinal=ordinal)
            return None, True
        except Exception as error:
            message = str(error)[:500] or '执行异常'
            on_error(message)
            if task:
                report('failed', message, details_fn() if details_fn else None)
            emit('failed' if task else 'skipped', message, ordinal=ordinal)
            _recover_home_or_abort(device, task, account_name=name, ordinal=ordinal, emit=emit, capture=capture)
            return None, True


def execute_cwl_medals(device, queue, emit, capture=None, *, account_directory=None):
    ordered, active_name = _prepare_queue(device, queue, emit, capture, account_directory)
    partial = False
    for account in ordered:
        ordinal = account['ordinal']

        def body(home_frame, report, begin_task):
            gems = read_home_gems(home_frame)
            if gems is not None:
                report('log', f'当前宝石：{gems:,}', {'gems': gems})
            record, on_error = begin_task('cwl_medals')
            report('running', '查看联赛奖章')
            balance = check_cwl_medals(device, record=record, on_error=on_error)
            report('done', f'联赛奖章 {balance}/2500', {'cwl_medals': balance})
            emit('done', '已返回家乡', ordinal=ordinal)

        active_name, had_issue = _run_single_task_account(
            device, account, active_name=active_name,
            start_label='准备查看奖章', reconnect_fallback='掉线重连已回到家乡，跳过当前步骤',
            emit=emit, capture=capture, body=body,
        )
        partial |= had_issue
    return 'partial' if partial else 'done'


def execute_clan_war(device, queue, emit, capture=None, *, account_directory=None, preserve_order=False):
    ordered, active_name = _prepare_queue(
        device, queue, emit, capture, account_directory, preserve_order=preserve_order,
    )
    partial = False
    for account in ordered:
        ordinal = account['ordinal']
        targets = account['targets']
        deploy_units = (
            normalize_army_units(account['deploy_units'], strict=False)
            if account.get('deploy_units') is not None else None
        )
        army_styles = account.get('army_styles') or None
        siege_priority = account.get('siege_priority') or None
        restart = bool(account.get('restart_after_deploy'))

        def body(home_frame, report, begin_task):
            gems = read_home_gems(home_frame)
            if gems is not None:
                report('log', f'当前宝石：{gems:,}', {'gems': gems})
            record, _ = begin_task('clan_war')
            target_desc = '、'.join(f"{t['index']}号({t['direction']})" for t in targets)
            start = account.get('auto_start_index')
            mode = f'从 {start} 号自动补星，满星后' if start else ''
            report('running', f'开始部落战（{mode}固定目标：{target_desc}）')
            result = attack_clan_war(
                device, targets, _templates(),
                auto_start_index=start, deploy_units=deploy_units,
                army_styles=army_styles, siege_priority=siege_priority,
                restart_after_deploy=restart, record=record,
            )
            status = result.get('status')
            attacks = result.get('completed_attacks', 0)
            if status == 'NO_WAR_ENTRANCE':
                msg = '无部落战入口或无剩余进攻次数'
            elif status == 'NOT_BATTLE_DAY':
                msg = '当前不在战斗日'
            elif status == 'NO_CHANCES':
                msg = '无剩余进攻次数'
            else:
                attacked = result.get('attacked_targets') or []
                attacked_desc = '、'.join(f"{t['index']}号({t['direction']})" for t in attacked)
                msg = f'完成 {attacks} 次进攻（{attacked_desc}）' if attacked else '未执行进攻（目标均不可攻打）'
                if status in ('NO_CLEANUP_TARGET', 'UNKNOWN_SCORE'):
                    reason = '范围内未找到可补星目标' if status == 'NO_CLEANUP_TARGET' else '无法识别我方战况，停止进攻'
                    msg = f'{msg}，{reason}' if attacked else reason
            report('done', msg, result)
            emit('done', msg, ordinal=ordinal)

        active_name, had_issue = _run_single_task_account(
            device, account, active_name=active_name,
            start_label='准备部落战', reconnect_fallback='掉线重连已回到家乡，跳过当前账号',
            emit=emit, capture=capture, body=body,
        )
        partial |= had_issue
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
    for _ in _iter_rounds(loop_count, emit, '捐兵循环'):
        for account in ordered:
            ordinal = account['ordinal']
            name = account['name']
            duration_minutes = account['duration_minutes']
            threshold = account.get('resource_threshold')
            stats = account_stats[ordinal]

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

            def body(home_frame, report, begin_task):
                resources = _read_home_snapshot(device, home_frame)
                stats['resources'] = resources
                last_ratios = _resource_ratios(resources)
                if resources is not None:
                    report('log', f'当前资源：{_format_resources(resources)}', merged_details())

                record, _ = begin_task('donate')
                deadline = time.monotonic() + duration_minutes * 60
                report('running', f'开始捐兵（计划 {duration_minutes} 分钟）', merged_details())

                home_settings = dict(
                    account['home'],
                    ranked_enabled=False,
                    regular_enabled=True,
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
                    ratios = _resource_ratios(fresh)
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
                    low_text = '、'.join(RESOURCE_LABEL_MAP.get(key, key) for key in low_keys)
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

            active_name, had_issue = _run_single_task_account(
                device, account, active_name=active_name,
                start_label='准备捐兵', reconnect_fallback='掉线重连已回到家乡，跳过当前账号',
                emit=emit, capture=capture, body=body, details_fn=merged_details,
            )
            partial |= had_issue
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
    for _ in _iter_rounds(loop_count, emit, '循环'):
        for account in ordered:
            ordinal = account['ordinal']
            name = account['name']
            task = None
            already_here = active_name == name

            def report(state, message, details=None):
                emit(state, message, ordinal=ordinal, task=task, details=details)

            report('running', f'当前已在 {name}，准备执行' if already_here else f'切换至 {name}')
            with _workflow_logging(report), account_reconnect_scope():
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
                    _recover_home_or_abort(device, None, account_name=name, ordinal=ordinal,
                                           emit=emit, capture=capture)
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
                        _recover_home_or_abort(device, current_task, account_name=name, ordinal=ordinal,
                                               emit=emit, capture=capture)

                account_state, account_message = _account_outcome(outcomes)
                partial |= account_state != 'done'
                emit(account_state, account_message, ordinal=ordinal)
    return 'partial' if partial else 'done'
