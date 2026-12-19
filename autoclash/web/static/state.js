import {formatAmount} from './api.js';

export const TASKS = {sell: '出售', buy: '购买', capital: '都城', home: '家乡'};
export const TASK_SHORT = {sell: '售', buy: '买', capital: '都', home: '家'};
export const TASK_HINTS = {
    sell: '出售三种配置魔法物品，先卖后买',
    buy: '购买三种配置魔法物品',
    capital: '消耗当前账号剩余都城突袭次数',
    home: '按下方进攻参数与资源门槛搜索并进攻',
};
export const TASK_LABELS = {
    ...TASKS,
    scan: '检测账号',
    account: '识别账号',
    switch: '切换账号',
};
export const RUN_STATES = {
    running: '运行中',
    done: '完成',
    full: '满仓跳过',
    queued: '排队中',
    failed: '失败',
    skipped: '已跳过',
    unverified: '未核实',
    partial: '部分完成',
    limit: '换人上限',
    interrupted: '已中断',
    cancelled: '已取消',
};
export const NUMBERS = {
    battles: {label: '目标场数', min: 1, required: true, hint: '本轮至少完成的有效进攻场数'},
    max_skips: {label: '每场最大换人', min: 0, required: true, hint: '为 0 时只看首个对手；未达标则结束该账号本轮家乡进攻'},
    gold: {label: '最低金币', min: 0, required: false, short: '金'},
    elixir: {label: '最低圣水', min: 0, required: false, short: '水'},
    dark_elixir: {label: '最低黑油', min: 0, required: false, short: '黑'},
};
export const RESOURCES = ['gold', 'elixir', 'dark_elixir'];
export const MAX_INT = 2147483647;

export function stateTone(status) {
    if (status === 'done' || status === 'full') return 'online';
    if (status === 'running') return 'busy';
    if (['failed', 'unverified', 'interrupted'].includes(status)) return 'error';
    if (['partial', 'limit', 'skipped'].includes(status)) return 'warn';
    return '';
}

export const runKindLabel = kind => (kind === 'scan' ? '检测账号' : '任务运行');

export function formatResolution(device) {
    return device?.resolution_width && device?.resolution_height
        ? `${device.resolution_width} × ${device.resolution_height}`
        : '';
}

export function getField(account, key) {
    if (key === 'home') return Boolean(account.home.enabled);
    if (key === 'event_rewards') return Boolean(account.home.event_rewards);
    if (key === 'restart_after_deploy') return Boolean(account.home.restart_after_deploy);
    return Boolean(account[key]);
}

export function makeChange(key, value) {
    if (key === 'home') return {home: {enabled: value}};
    if (key === 'event_rewards') return {home: {event_rewards: value}};
    if (key === 'restart_after_deploy') return {home: {restart_after_deploy: value}};
    return {[key]: value};
}

export function buildToggleOps(targets, key, mode) {
    if (!targets.length) return [];
    const on = targets.filter(account => getField(account, key));
    const off = targets.filter(account => !getField(account, key));
    if (mode === 'all') {
        if (off.length) return [{targets: off, changes: makeChange(key, true)}];
        if (on.length) return [{targets: on, changes: makeChange(key, false)}];
        return [];
    }
    if (mode === 'none') {
        return on.length ? [{targets: on, changes: makeChange(key, false)}] : [];
    }
    if (mode === 'invert') {
        const ops = [];
        if (on.length) ops.push({targets: on, changes: makeChange(key, false)});
        if (off.length) ops.push({targets: off, changes: makeChange(key, true)});
        return ops;
    }
    return [];
}

export function accountIssue(account) {
    const home = account.home;
    if (account.selected && !account.sell && !account.buy && !account.capital && !home.enabled) {
        return '尚未开启任务，请勾选至少一项任务';
    }
    if (home.enabled && RESOURCES.every(key => home[key] == null)) {
        return '已开启家乡进攻，请至少填写一项资源门槛';
    }
    return '';
}

export function firstIssue(accounts) {
    for (const account of accounts) {
        if (!account.selected) continue;
        const detail = accountIssue(account);
        if (detail) {
            return {account, message: `${account.name}：${detail}`};
        }
    }
    return null;
}

export function homeChips(home) {
    const battles = home.restart_after_deploy ? 1 : home.battles;
    const chips = [
        {text: `${battles} 场`, cls: ''},
        {text: `换 ${home.max_skips}`, cls: ''},
    ];
    const thresholds = RESOURCES
        .filter(key => home[key] != null)
        .map(key => `${NUMBERS[key].short} ${formatAmount(home[key])}`);
    if (thresholds.length) {
        chips.push({text: thresholds.join(' / '), cls: home.enabled ? 'chip-accent' : 'chip-muted'});
    } else if (home.enabled) {
        chips.push({text: '未设门槛', cls: 'chip-warn'});
    }
    if (home.restart_after_deploy) {
        chips.push({text: '进攻后重进', cls: home.enabled ? 'chip-accent' : 'chip-muted'});
    }
    if (home.event_rewards) {
        chips.push({text: '活动奖励', cls: 'chip-muted'});
    }
    return chips;
}

// Routes:
//   #/config                → 运行配置
//   #/config/account/<id>   → 运行配置 + 单账号抽屉
//   #/config/batch          → 运行配置 + 批量编辑抽屉
//   #/run                   → 当前运行
//   #/history[/<runId>]     → 历史记录
// Legacy: #/tasks, #/batch, #/account/<id>, #/records/<id>
const RUN_ID = /^[A-Za-z0-9_-]+$/;
const ACCOUNT_ID = /^\d+$/;

export function parseHash() {
    const raw = window.location.hash.replace(/^#\/?/, '').trim();
    const [head, first, second] = raw.split('/').filter(Boolean);
    const base = {page: 'config', drawer: null, accountId: null, runId: null};
    const accountId = value => (ACCOUNT_ID.test(value || '') ? Number(value) : null);

    if (head === 'config') {
        if (first === 'batch') return {...base, drawer: 'batch'};
        if (first === 'account') return {...base, drawer: 'account', accountId: accountId(second)};
        return base;
    }
    if (head === 'batch') return {...base, drawer: 'batch'};
    if (head === 'account') return {...base, drawer: 'account', accountId: accountId(first)};
    if (head === 'run') return {...base, page: 'run'};
    if (head === 'statistics') return {...base, page: 'statistics'};
    if (head === 'history' || head === 'records') {
        return {...base, page: 'history', runId: RUN_ID.test(first || '') ? first : null};
    }
    return base;
}

export function routeHash(route) {
    if (route.page === 'run') return '#/run';
    if (route.page === 'statistics') return '#/statistics';
    if (route.page === 'history') return route.runId ? `#/history/${route.runId}` : '#/history';
    if (route.drawer === 'batch') return '#/config/batch';
    if (route.drawer === 'account') {
        return route.accountId != null ? `#/config/account/${route.accountId}` : '#/config/account';
    }
    return '#/config';
}

export function navigate(route, replace = false) {
    const target = routeHash({page: 'config', drawer: null, accountId: null, runId: null, ...route});
    if (window.location.hash === target) return false;
    if (replace) {
        window.history.replaceState(null, '', target);
        return true;
    }
    window.location.hash = target;
    return true;
}
