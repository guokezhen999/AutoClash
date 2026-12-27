import {api, apiText, byId, copyText, downloadRunLog, element} from './api.js';
import {renderRunTable, renderTotalsChips, runTotals, updateRunRow} from './run_report.js';
import {accountLabel} from './account_names.js';
import {RUN_STATES, TASK_LABELS, stateTone} from './state.js';

let follow = true;
let textMode = false;
let stream = null;
let run = null;
let generation = 0;
let plainTextLines = [];
let callbacks = {};
let initialized = false;

function syncLogMode() {
    const logs = byId('logs');
    const logsText = byId('logs-text');
    byId('log-text-toggle').setAttribute('aria-pressed', String(textMode));
    logs.hidden = textMode;
    logsText.hidden = !textMode;
    if (textMode) {
        refreshPlainText();
    } else if (follow) {
        logs.scrollTop = logs.scrollHeight;
    }
}

function syncLogButtons() {
    const hasRun = Boolean(run?.run_id);
    byId('log-copy').disabled = !hasRun;
    byId('log-download').disabled = !hasRun;
}

async function refreshPlainText() {
    const logsText = byId('logs-text');
    if (!run?.run_id) {
        logsText.textContent = '暂无日志记录。';
        return;
    }
    const token = generation;
    try {
        const text = await apiText(`/runs/${encodeURIComponent(run.run_id)}/log`);
        if (token !== generation) return;
        logsText.textContent = text;
        if (follow) logsText.scrollTop = logsText.scrollHeight;
    } catch {
        if (token !== generation) return;
        logsText.textContent = plainTextLines.join('\n') || '暂无日志记录。';
    }
}

function formatInlineLine(data, name) {
    const time = new Date(data.timestamp).toLocaleTimeString('zh-CN', {hour12: false});
    const parts = [`[${time}]`];
    if (name) parts.push(`[${name}]`);
    if (data.task) parts.push(`[${TASK_LABELS[data.task] || data.task}]`);
    if (data.state) parts.push(`[${data.state}]`);
    parts.push(data.message || '');
    return parts.join(' ');
}

export function liveSummary() {
    if (!run) return null;
    const totals = runTotals(run);
    return {
        runId: run.run_id,
        kind: run.kind,
        status: run.status,
        total: totals.total,
        finished: totals.finished,
    };
}

export function renderRunView(actionPending = false) {
    syncLogButtons();
    byId('progress').textContent = '';
    const empty = byId('run-empty');
    const body = byId('run-body');
    const badge = byId('run-badge');
    const stopBtn = byId('run-stop');
    const historyLink = byId('run-history-link');

    if (!run) {
        byId('run-title').textContent = '当前运行';
        badge.hidden = true;
        stopBtn.hidden = true;
        historyLink.hidden = true;
        empty.hidden = false;
        body.hidden = true;
        callbacks.onLiveChange?.(null);
        return;
    }

    const isRunning = run.status === 'running';
    const totals = runTotals(run);

    empty.hidden = true;
    body.hidden = false;
    byId('run-title').textContent = isRunning ? '当前运行' : '上次运行';

    badge.hidden = false;
    badge.textContent = RUN_STATES[run.status] || run.status;
    badge.className = `badge ${stateTone(run.status)}`.trim();

    stopBtn.hidden = !isRunning;
    stopBtn.disabled = actionPending;

    historyLink.hidden = isRunning;

    const pct = run.kind === 'scan'
        ? (isRunning ? 50 : 100)
        : (totals.total ? Math.round((totals.finished / totals.total) * 100) : (isRunning ? 0 : 100));
    const fill = byId('run-progress-fill');
    fill.style.width = `${pct}%`;
    fill.classList.toggle('is-indeterminate', run.kind === 'scan' && isRunning);

    byId('run-progress-text').textContent = run.kind === 'scan'
        ? (isRunning ? '正在检测账号…' : `检测账号 · ${RUN_STATES[run.status] || run.status}`)
        : `${totals.finished} / ${totals.total} 账号 · ${RUN_STATES[run.status] || run.status}`;

    renderTotalsChips(byId('run-totals'), totals, run);

    const head = byId('run-head');
    const tbody = byId('run-rows');
    const tablePanel = tbody.closest('.panel');
    if (run.accounts?.length) {
        tablePanel.hidden = false;
        renderRunTable(head, tbody, run);
    } else {
        tablePanel.hidden = true;
        head.replaceChildren();
        tbody.replaceChildren();
    }

    callbacks.onLiveChange?.(liveSummary());
}

export function initRunView(cbs) {
    callbacks = cbs || {};
    if (initialized) return;
    initialized = true;

    byId('follow').onclick = () => {
        follow = !follow;
        byId('follow').setAttribute('aria-pressed', String(follow));
        if (follow) {
            const target = textMode ? byId('logs-text') : byId('logs');
            target.scrollTop = target.scrollHeight;
        }
    };
    byId('log-text-toggle').onclick = () => {
        textMode = !textMode;
        syncLogMode();
    };
    byId('log-copy').onclick = () => {
        if (!run?.run_id) return;
        copyText(byId('log-copy'), () => apiText(`/runs/${encodeURIComponent(run.run_id)}/log`));
    };
    byId('log-download').onclick = () => {
        if (run?.run_id) downloadRunLog(run.run_id);
    };
    byId('run-stop').onclick = () => callbacks.onStop?.();
    byId('run-go-config').onclick = () => callbacks.onGoConfig?.();
    byId('run-history-link').onclick = () => {
        if (run?.run_id) callbacks.onOpenHistory?.(run.run_id);
    };
}

export async function watch(runId, finished) {
    const token = ++generation;
    stream?.close();
    stream = null;
    run = null;
    plainTextLines = [];

    const logs = byId('logs');
    const logsText = byId('logs-text');
    logs.replaceChildren();
    logsText.textContent = '';
    renderRunView();

    if (!runId) return;
    const path = `/runs/${encodeURIComponent(runId)}`;

    async function update() {
        const snapshot = await api(path);
        if (generation !== token) return;
        if (!run || snapshot.latest_seq >= run.latest_seq) run = snapshot;
        renderRunView();
        if (textMode) refreshPlainText();
    }

    try {
        await update();
    } catch (error) {
        if (generation === token) byId('progress').textContent = error.message;
        return;
    }
    if (generation !== token) return;

    stream = new EventSource(`/api${path}/events`);
    let sequence = 0;
    let timer = null;
    stream.onmessage = event => {
        if (generation !== token) return;
        const data = JSON.parse(event.data);
        if (data.seq <= sequence) return;
        sequence = data.seq;

        const accountItem = data.ordinal ? run.accounts[data.ordinal - 1] : null;
        const name = accountItem?.target_name;
        if (accountItem && data.details) {
            let changed = false;
            if (data.details.resources) {
                accountItem.resources = data.details.resources;
                changed = true;
            }
            if (typeof data.details.home_attacks === 'number') {
                accountItem.home_attacks = data.details.home_attacks;
                changed = true;
            }
            if (typeof data.details.capital_attacks === 'number') {
                accountItem.capital_attacks = data.details.capital_attacks;
                changed = true;
            }
            if (typeof data.details.donations === 'number' || typeof data.details.donation_taps === 'number') {
                const donateTask = accountItem.tasks?.find(task => task.task === 'donate');
                if (donateTask) {
                    donateTask.result = donateTask.result || {};
                    if (typeof data.details.donations === 'number') {
                        donateTask.result.donations = data.details.donations;
                    }
                    if (typeof data.details.donation_taps === 'number') {
                        donateTask.result.donation_taps = data.details.donation_taps;
                    }
                    changed = true;
                }
            }
            if (changed) {
                updateRunRow(byId('run-rows'), accountItem, run);
                renderTotalsChips(byId('run-totals'), runTotals(run), run);
            }
        }

        const line = element('div');
        line.dataset.state = data.state;
        const label = element('span');
        const message = [TASK_LABELS[data.task], data.message].filter(Boolean).join(' · ');
        if (name) label.append(accountLabel(name, accountItem.village), message ? ' · ' : '');
        label.append(message);
        line.append(
            element('time', new Date(data.timestamp).toLocaleTimeString('zh-CN', {hour12: false})),
            label,
        );
        logs.append(line);
        plainTextLines.push(formatInlineLine(data, name));

        if (textMode) {
            logsText.textContent = plainTextLines.join('\n');
            if (follow) logsText.scrollTop = logsText.scrollHeight;
        } else if (follow) {
            logs.scrollTop = logs.scrollHeight;
        }

        if (sequence > run.latest_seq && !timer) {
            timer = setTimeout(() => {
                timer = null;
                if (generation === token) update().catch(() => {});
            }, 200);
        }
    };
    stream.onerror = () => {
        if (generation === token) byId('progress').textContent = '日志连接中断，正在重连…';
    };
    stream.onopen = () => {
        if (generation === token) renderRunView();
    };
    stream.addEventListener('end', async () => {
        if (generation !== token) return;
        stream.close();
        clearTimeout(timer);
        try {
            await update();
        } finally {
            if (generation === token) finished?.();
        }
    });
}
