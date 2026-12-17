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
