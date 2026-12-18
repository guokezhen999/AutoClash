export const byId = id => document.getElementById(id);

export function element(tag, text, className) {
    const node = document.createElement(tag);
    if (text != null) node.textContent = text;
    if (className) node.className = className;
    return node;
}

export function checkbox(title, checked, change) {
    const input = element('input');
    input.type = 'checkbox';
    input.setAttribute('aria-label', title);
    input.checked = Boolean(checked);
    input.onchange = () => change(input.checked);
    return input;
}

export function formatAmount(value) {
    if (value == null) return '';
    if (value >= 10000 && value % 10000 === 0) return `${value / 10000}万`;
    if (value >= 100000) return `${(value / 10000).toFixed(1).replace(/\.0$/, '')}万`;
    return value.toLocaleString('zh-CN');
}

export function formatBytes(bytes) {
    if (!bytes) return '0 B';
    if (bytes < 1024) return `${bytes} B`;
    if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
    return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
}

export function formatDateTime(iso) {
    if (!iso) return '';
    const date = new Date(iso);
    if (Number.isNaN(date.getTime())) return iso;
    return date.toLocaleString('zh-CN', {hour12: false});
}

export async function api(path, method = 'GET', body) {
    const options = {method};
    if (body) {
        options.headers = {'Content-Type': 'application/json'};
        options.body = JSON.stringify(body);
    }
    let response;
    try {
        response = await fetch('/api' + path, options);
    } catch {
        throw new Error('无法连接本机服务，请检查启动台是否正在运行');
    }
    if (!response.ok) {
        const error = await response.json().catch(() => ({}));
        throw new Error(error.detail || `请求失败 (${response.status})`);
    }
    return response.json();
}

export async function apiText(path) {
    let response;
    try {
        response = await fetch('/api' + path);
    } catch {
        throw new Error('无法连接本机服务，请检查启动台是否正在运行');
    }
    if (!response.ok) {
        const error = await response.json().catch(() => ({}));
        throw new Error(error.detail || `请求失败 (${response.status})`);
    }
    return response.text();
}

export const devicePath = serial => `/devices/${encodeURIComponent(serial)}`;

export function downloadRunLog(runId) {
    if (!runId) return;
    const link = document.createElement('a');
    link.href = `/api/runs/${encodeURIComponent(runId)}/log?download=1`;
    link.download = `autoclash_${runId.slice(0, 8)}.log`;
    document.body.append(link);
    link.click();
    link.remove();
}

export async function copyText(button, getText) {
    if (!button.dataset.label) button.dataset.label = button.textContent;
    try {
        const text = await getText();
        await navigator.clipboard.writeText(text);
        button.textContent = '已复制 ✓';
    } catch {
        button.textContent = '复制失败';
    }
    clearTimeout(button._copyTimer);
    button._copyTimer = setTimeout(() => {
        button.textContent = button.dataset.label;
    }, 1400);
}

export function formatDuration(fromIso, toIso) {
    const start = new Date(fromIso).getTime();
    const end = toIso ? new Date(toIso).getTime() : Date.now();
    if (Number.isNaN(start) || Number.isNaN(end) || end < start) return '';
    const minutes = Math.floor((end - start) / 60000);
    if (minutes < 1) return '不到 1 分钟';
    if (minutes < 60) return `${minutes} 分钟`;
    const hours = Math.floor(minutes / 60);
    return `${hours} 小时 ${minutes % 60} 分钟`;
}

export const ICONS = {
    gear: '<svg viewBox="0 0 24 24"><circle cx="12" cy="12" r="3"/><path d="M19.4 15a1.65 1.65 0 0 0 .33 1.82l.06.06a2 2 0 1 1-2.83 2.83l-.06-.06a1.65 1.65 0 0 0-1.82-.33 1.65 1.65 0 0 0-1 1.51V21a2 2 0 1 1-4 0v-.09a1.65 1.65 0 0 0-1-1.51 1.65 1.65 0 0 0-1.82.33l-.06.06a2 2 0 1 1-2.83-2.83l.06-.06a1.65 1.65 0 0 0 .33-1.82 1.65 1.65 0 0 0-1.51-1H3a2 2 0 1 1 0-4h.09a1.65 1.65 0 0 0 1.51-1 1.65 1.65 0 0 0-.33-1.82l-.06-.06a2 2 0 1 1 2.83-2.83l.06.06a1.65 1.65 0 0 0 1.82.33h.01a1.65 1.65 0 0 0 1-1.51V3a2 2 0 1 1 4 0v.09a1.65 1.65 0 0 0 1 1.51 1.65 1.65 0 0 0 1.82-.33l.06-.06a2 2 0 1 1 2.83 2.83l-.06.06a1.65 1.65 0 0 0-.33 1.82v.01a1.65 1.65 0 0 0 1.51 1H21a2 2 0 1 1 0 4h-.09a1.65 1.65 0 0 0-1.51 1z"/></svg>',
};
