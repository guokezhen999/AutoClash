import {element} from './api.js';
import {accountLabel} from './account_names.js';
import {RUN_STATES, TASKS} from './state.js';

const RESOURCE_META = [
    {key: 'gold', short: '金', label: '金币'},
    {key: 'elixir', short: '水', label: '圣水'},
    {key: 'dark_elixir', short: '黑', label: '黑油'},
];

const TASK_KEYS = Object.keys(TASKS);

export function runTotals(run) {
    const accounts = run?.accounts || [];
    let finished = 0;
    let measured = 0;
    let homeAttacks = 0;
    let capitalAttacks = 0;
    let clanWarAttacks = 0;
    let donations = 0;
    for (const item of accounts) {
        if (!['running', 'queued', 'cancelled'].includes(item.status)) finished++;
        if (item.resources) measured++;
        homeAttacks += Number(item.home_attacks || 0);
        capitalAttacks += Number(item.capital_attacks || 0);
        const donateResult = item.tasks?.find(task => task.task === 'donate')?.result;
        donations += Number(donateResult?.donations || 0);
        const cwResult = item.tasks?.find(task => task.task === 'clan_war')?.result;
        clanWarAttacks += Number(cwResult?.completed_attacks || 0);
    }
    return {
        total: accounts.length,
        finished,
        measured,
        homeAttacks,
        capitalAttacks,
        clanWarAttacks,
        donations,
        totalAttacks: homeAttacks + capitalAttacks,
    };
}

function formatNum(value) {
    return value == null ? '—' : Number(value).toLocaleString('en-US');
}

function buildResourceBars(resources, threshold) {
    if (!resources) return element('span', '—', 'muted');
    const hasAny = RESOURCE_META.some(({key}) => {
        const entry = resources[key];
        return entry && (entry.amount != null || entry.ratio != null);
    });
    if (!hasAny) return element('span', '—', 'muted');

    const wrap = element('div', null, 'res-mini-group');
    for (const {key, short, label} of RESOURCE_META) {
        const entry = resources[key];
        const amount = entry?.amount;
        const ratio = entry?.ratio;
        const item = element('div', null, 'res-mini');
        const pct = ratio != null ? Math.round(ratio) : null;
        const tipParts = [label, formatNum(amount)];
        if (pct != null) tipParts.push(`(${pct}%)`);
        item.title = tipParts.join(' ');

        item.append(element('span', short, 'res-mini-key'));
        const track = element('div', null, 'res-bar-track');
        const fill = element('div', null, `res-bar-fill ${key}`);
        fill.style.width = `${ratio != null ? Math.max(0, Math.min(100, ratio)) : 0}%`;
        track.append(fill);
        item.append(track);

        const hit = threshold != null && ratio != null && ratio >= threshold;
        const valText = pct != null ? `${pct}%` : formatNum(amount);
        item.append(element('span', valText, `res-mini-val${hit ? ' is-full' : ''}`));
        wrap.append(item);
    }
    return wrap;
}

function buildTaskCell(taskResult) {
    const cell = element('td', null, 'col-rt-task');
    if (!taskResult) {
        cell.append(element('span', '—', 'muted'));
        return cell;
    }
    const span = element('span', RUN_STATES[taskResult.status] || '—', 'rt-state');
    span.dataset.state = taskResult.status;
    if (taskResult.reason) span.title = taskResult.reason;
    if (taskResult.task === 'home' && taskResult.status === 'running') {
        span.textContent = `${taskResult.completed_battles}场 · 换${taskResult.skip_count}`;
    }
    cell.append(span);
    return cell;
}

function buildAttacksCell(item) {
    const cell = element('td', null, 'col-rt-atk');
    const homeAtk = Number(item.home_attacks || 0);
    const capAtk = Number(item.capital_attacks || 0);
    const sum = homeAtk + capAtk;
    if (!sum) {
        cell.append(element('span', '0', 'muted'));
        return cell;
    }
    cell.title = `家乡 ${homeAtk} 次 · 都城 ${capAtk} 次 · 合计 ${sum} 次`;
    const parts = [];
    if (homeAtk) parts.push(`家${homeAtk}`);
    if (capAtk) parts.push(`都${capAtk}`);
    cell.textContent = parts.join(' ');
    return cell;
}

function buildRow(item, kind) {
    const row = element('tr');
    row.dataset.ordinal = String(item.ordinal);
    if (item.status === 'running') row.classList.add('is-running');

    const nameCell = element('td', null, 'col-rt-account');
    nameCell.append(accountLabel(item.target_name || `账号 #${item.ordinal}`, item.village, 'rt-name'));
    row.append(nameCell);

    const statusCell = element('td', null, 'col-rt-status');
    const badge = element('span', RUN_STATES[item.status] || item.status || '—', 'rt-state');
    badge.dataset.state = item.status || '';
    if (item.reason) badge.title = item.reason;
    statusCell.append(badge);
    row.append(statusCell);

    if (kind === 'scan') return row;
    if (kind === 'cwl_medals') {
        const balance = item.tasks.find(task => task.task === 'cwl_medals')?.result?.cwl_medals;
        row.append(element('td', formatNum(balance), 'col-rt-atk'));
        return row;
    }
    if (kind === 'clan_war') {
        const cwResult = item.tasks.find(task => task.task === 'clan_war')?.result;
        const attacks = cwResult?.completed_attacks;
        row.append(element('td', attacks != null ? `${attacks} 次` : '—', 'col-rt-atk'));
        const attacked = cwResult?.attacked_targets || [];
        const stopReason = {NO_CLEANUP_TARGET: '范围内未找到可补星目标', UNKNOWN_SCORE: '无法识别我方战况'}[cwResult?.status];
        const detail = attacked.length
            ? attacked.map(t => `${t.index}号(${t.direction})`).join('、')
            : stopReason || (cwResult?.status === 'NO_WAR_ENTRANCE' ? '无部落战入口'
                : cwResult?.status === 'NOT_BATTLE_DAY' ? '非战斗日'
                : cwResult?.status === 'NO_CHANCES' ? '无剩余次数' : '—');
        row.append(element('td', detail, 'col-rt-res'));
        return row;
    }
    if (kind === 'donate') {
        const durText = item.duration_minutes != null ? `${item.duration_minutes} 分钟` : '—';
        row.append(element('td', durText, 'col-rt-atk'));
        const donateResult = item.tasks.find(task => task.task === 'donate')?.result;
        const donations = Number(donateResult?.donations || 0);
        const taps = Number(donateResult?.donation_taps || 0);
        const donateTd = element('td', donations ? `${donations} 次` : '0', 'col-rt-atk');
        if (taps) donateTd.title = `捐兵 ${donations} 次 · 点击卡片 ${taps} 次`;
        row.append(donateTd);
        const resCell = element('td', null, 'col-rt-res');
        resCell.append(buildResourceBars(item.resources, item.skip_storage_ratio));
        row.append(resCell);
        const homeAtk = Number(item.home_attacks || 0);
        const atkTd = element('td', homeAtk ? `${homeAtk} 次` : '0', 'col-rt-atk');
        row.append(atkTd);
        return row;
    }

    const byTask = new Map((item.tasks || []).map(task => [task.task, task]));
    for (const key of TASK_KEYS) {
        const cell = buildTaskCell(byTask.get(key));
        if (key === 'capital' && byTask.has(key)) {
            cell.title = item.capital_donate_threshold == null ? '不捐币' : `都城币超过 ${item.capital_donate_threshold} 时捐献`;
        }
        row.append(cell);
    }

    const resCell = element('td', null, 'col-rt-res');
    resCell.append(buildResourceBars(item.resources, item.skip_storage_ratio));
    row.append(resCell);

    row.append(buildAttacksCell(item));
    return row;
}

export function renderRunTable(headEl, tbodyEl, run) {
    headEl.replaceChildren();
    tbodyEl.replaceChildren();
    if (!run || !run.accounts?.length) return;

    const headerRow = element('tr');
    const cols = [
        {label: '账号', cls: 'col-rt-account'},
        {label: '状态', cls: 'col-rt-status'},
    ];
    if (run.kind === 'cwl_medals') {
        cols.push({label: '联赛奖章', cls: 'col-rt-atk'});
    } else if (run.kind === 'clan_war') {
        cols.push(
            {label: '完成进攻', cls: 'col-rt-atk'},
            {label: '进攻详情', cls: 'col-rt-res'},
        );
    } else if (run.kind === 'donate') {
        cols.push(
            {label: '计划时长', cls: 'col-rt-atk'},
            {label: '捐兵', cls: 'col-rt-atk'},
            {label: '资源 金/水/黑', cls: 'col-rt-res'},
            {label: '补资源进攻', cls: 'col-rt-atk'},
        );
    } else if (run.kind === 'run') {
        cols.push(
            ...TASK_KEYS.map(key => ({label: TASKS[key], cls: 'col-rt-task'})),
            {label: '资源 金/水/黑', cls: 'col-rt-res'},
            {label: '进攻', cls: 'col-rt-atk'},
        );
    }
    for (const col of cols) {
        headerRow.append(element('th', col.label, col.cls));
    }
    headEl.append(headerRow);

    for (const item of run.accounts) {
        tbodyEl.append(buildRow(item, run.kind));
    }
}

export function updateRunRow(tbodyEl, item, run) {
    if (!tbodyEl || !item || !run) return;
    const existing = tbodyEl.querySelector(`tr[data-ordinal="${item.ordinal}"]`);
    if (!existing) return;
    existing.replaceWith(buildRow(item, run.kind));
}

export function renderTotalsChips(container, totals, run) {
    container.replaceChildren();
    if (!run) return;
    if (run.kind === 'donate') {
        container.append(
            element('span', `捐兵 ${totals.donations} 次`, 'chip chip-accent'),
            element('span', `补资源进攻 ${totals.homeAttacks} 次`, 'chip'),
        );
        if (run.resource_threshold != null) {
            container.append(element('span', `补给阈值 < ${run.resource_threshold}%`, 'chip chip-muted'));
        } else {
            container.append(element('span', '不自动进攻', 'chip chip-muted'));
        }
        return;
    }
    if (run.kind === 'clan_war') {
        container.append(element('span', `部落战进攻 ${totals.clanWarAttacks} 次`, 'chip chip-accent'));
        if (Array.isArray(run.targets) && run.targets.length) {
            const desc = run.targets.map(t => `${t.index}号(${t.direction})`).join(' · ');
            container.append(element('span', `目标：${desc}`, 'chip chip-muted'));
        }
        return;
    }
    if (run.kind !== 'run') return;
    container.append(
        element('span', `家乡 ${totals.homeAttacks} 次`, 'chip'),
        element('span', `都城 ${totals.capitalAttacks} 次`, 'chip'),
        element('span', `共 ${totals.totalAttacks} 次`, 'chip chip-accent'),
    );
    if (run.skip_storage_ratio != null) {
        container.append(element('span', `满仓 ≥ ${run.skip_storage_ratio}%`, 'chip chip-muted'));
    }
    if (run.capital_donate_threshold != null) {
        container.append(element('span', `都城捐币 > ${run.capital_donate_threshold}`, 'chip chip-muted'));
    }
}
