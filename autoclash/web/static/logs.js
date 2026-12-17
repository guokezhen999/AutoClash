import {api, apiText, byId, element} from './api.js';
import {TASKS} from './state.js';

const states = {
    running: '运行中',
    done: '完成',
    queued: '排队中',
    failed: '失败',
    skipped: '已跳过',
    unverified: '未核实',
    partial: '部分完成',
    limit: '换人上限',
    interrupted: '已中断',
    cancelled: '已取消',
};

let follow = true;
let textMode = false;
let stream;
let run;
let generation = 0;
let openRecordsHandler = null;
let plainTextLines = [];

const logs = byId('logs');
const logsText = byId('logs-text');

function syncLogMode() {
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
    const capBtn = byId('log-open-captures');
    capBtn.hidden = !run?.capture_dir;
}

async function refreshPlainText() {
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

byId('follow').onclick = () => {
    follow = !follow;
    byId('follow').setAttribute('aria-pressed', String(follow));
    if (follow) {
        if (textMode) logsText.scrollTop = logsText.scrollHeight;
        else logs.scrollTop = logs.scrollHeight;
    }
};

byId('log-text-toggle').onclick = () => {
    textMode = !textMode;
    syncLogMode();
};

byId('log-copy').onclick = async () => {
    if (!run?.run_id) return;
    const btn = byId('log-copy');
    try {
        const text = await apiText(`/runs/${encodeURIComponent(run.run_id)}/log`);
        await navigator.clipboard.writeText(text);
        btn.textContent = '已复制 ✓';
        setTimeout(() => { btn.textContent = '复制文本'; }, 1400);
    } catch {
        btn.textContent = '复制失败';
        setTimeout(() => { btn.textContent = '复制文本'; }, 1400);
    }
};

byId('log-download').onclick = () => {
    if (!run?.run_id) return;
    const link = document.createElement('a');
    link.href = `/api/runs/${encodeURIComponent(run.run_id)}/log?download=1`;
    link.download = `autoclash_${run.run_id.slice(0, 8)}.log`;
    document.body.append(link);
    link.click();
    link.remove();
};

byId('log-open-captures').onclick = () => {
    if (run?.run_id && openRecordsHandler) {
        openRecordsHandler(run.run_id);
    }
};

export function setOpenRecordsHandler(handler) {
    openRecordsHandler = handler;
}

function updateLivePill() {
    const pill = byId('live-run-pill');
    const text = byId('live-run-text');
    if (!pill || !text) return;
    if (!run || run.status !== 'running') {
        pill.hidden = true;
        return;
    }
    const total = run.accounts.length;
    const finished = run.accounts.filter(item => !['running', 'queued', 'cancelled'].includes(item.status)).length;
    text.textContent = run.kind === 'scan'
        ? '正在检测账号…'
        : `任务运行中 · ${finished}/${total} 账号`;
    pill.hidden = false;
}

function status(id, result) {
    const node = byId(id);
    if (!node) return;
    node.dataset.state = result.status;
    node.title = result.reason || '';
    node.textContent = states[result.status] || '—';
    if (result.task === 'home' && result.status === 'running') {
        node.textContent = `完成 ${result.completed_battles} · 换 ${result.skip_count}`;
    }
}

export function renderProgress() {
    updateLivePill();
    syncLogButtons();
    if (!run) return;
    const total = run.accounts.length;
    const finished = run.accounts.filter(item => !['running', 'queued', 'cancelled'].includes(item.status)).length;
    byId('progress').textContent = `${run.kind === 'scan' ? '检测账号' : `${finished}/${total} 账号`} · ${states[run.status]}`;
    for (const item of run.accounts) {
        status(`account-${item.account_id}`, item);
        for (const task of item.tasks) status(`${task.task}-${item.account_id}`, task);
    }
}

function formatInlineLine(data, name) {
    const time = new Date(data.timestamp).toLocaleTimeString('zh-CN', {hour12: false});
    const parts = [`[${time}]`];
    if (name) parts.push(`[${name}]`);
    if (data.task) parts.push(`[${TASKS[data.task] || data.task}]`);
    if (data.state) parts.push(`[${data.state}]`);
    parts.push(data.message || '');
    return parts.join(' ');
}

export async function watch(runId, finished) {
    const token = ++generation;
    stream?.close();
    run = null;
    plainTextLines = [];
    byId('progress').textContent = '';
    updateLivePill();
    syncLogButtons();
    logs.replaceChildren();
    logsText.textContent = '';
    for (const node of document.querySelectorAll('#rows [data-state]')) {
        node.textContent = node.classList.contains('outcome') ? '—' : '';
        delete node.dataset.state;
        node.title = '';
    }
    if (!runId) return;
    const path = `/runs/${runId}`;

    async function update() {
        const snapshot = await api(path);
        if (generation !== token) return;
        if (!run || snapshot.latest_seq >= run.latest_seq) run = snapshot;
        renderProgress();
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
    let timer;
    stream.onmessage = event => {
        if (generation !== token) return;
        const data = JSON.parse(event.data);
        if (data.seq <= sequence) return;
        sequence = data.seq;
        const line = element('div');
        line.dataset.state = data.state;
        const name = run.accounts[data.ordinal - 1]?.target_name;
        const label = [name, TASKS[data.task], data.message].filter(Boolean).join(' · ');
        line.append(
            element('time', new Date(data.timestamp).toLocaleTimeString('zh-CN', {hour12: false})),
            element('span', label),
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
        if (generation === token) renderProgress();
    };
    stream.addEventListener('end', async () => {
        if (generation !== token) return;
        stream.close();
        clearTimeout(timer);
        try {
            await update();
        } finally {
            if (generation === token) finished();
        }
    });
}
