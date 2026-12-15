import {api, byId, element} from './api.js';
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
let stream;
let run;
let generation = 0;

const logs = byId('logs');
byId('follow').onclick = () => {
    follow = !follow;
    byId('follow').setAttribute('aria-pressed', String(follow));
    if (follow) logs.scrollTop = logs.scrollHeight;
};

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
    if (!run) return;
    const total = run.accounts.length;
    const finished = run.accounts.filter(item => !['running', 'queued', 'cancelled'].includes(item.status)).length;
    byId('progress').textContent = `${run.kind === 'scan' ? '检测账号' : `${finished}/${total} 账号`} · ${states[run.status]}`;
    for (const item of run.accounts) {
        status(`account-${item.account_id}`, item);
        for (const task of item.tasks) status(`${task.task}-${item.account_id}`, task);
    }
}

export async function watch(runId, finished) {
    const token = ++generation;
    stream?.close();
    run = null;
    byId('progress').textContent = '';
    updateLivePill();
    logs.replaceChildren();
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
        if (follow) logs.scrollTop = logs.scrollHeight;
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
