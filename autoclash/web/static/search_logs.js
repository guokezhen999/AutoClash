import {api, byId, element} from './api.js';

const results = {
    success: ['成功', 'online'],
    partial: ['部分成功', 'warn'],
    failed: ['失败', 'error'],
    cancelled: ['已取消', ''],
};
const triggers = {manual: '手动更新', open: '每日首次打开', timed: '每日定时'};
const metrics = {players: '玩家', clans: '部落', members: '成员', war_logs: '战绩'};

let issuesOnly = false;
let page = 1;
let requestId = 0;

function logEntry(job) {
    const entry = element('details', null, 'cs-log-entry');
    const header = element('summary');
    const [label, color] = results[job.result];
    const heading = element('span', null, 'cs-log-heading');
    heading.append(element('span', label, 'badge ' + color), element('strong', job.label));
    const counts = Object.entries(metrics)
        .filter(([key]) => job['updated_' + key])
        .map(([key, name]) => name + ' ' + job['updated_' + key].toLocaleString('zh-CN'));
    if (job.cached_profiles) counts.push('复用本地资料 ' + job.cached_profiles);
    if (job.error_count) counts.push('失败 ' + job.error_count);
    const brief = element('span', counts.join(' · ') || job.message, 'cs-log-brief');
    const time = element('span', null, 'cs-log-time');
    time.append(element('time', job.started_at), element('span', triggers[job.trigger]));
    header.append(heading, brief, time);
    const detail = element('div', null, 'cs-log-detail');
    const duration = job.duration_seconds ? job.duration_seconds + ' 秒' : '不足 0.1 秒';
    detail.append(element('p', '结束时间 ' + job.finished_at + ' · 耗时 ' + duration));
    if (job.errors.length) {
        const errors = element('ul');
        for (const {tag, error} of job.errors) {
            const item = element('li');
            item.append(element('code', tag), document.createTextNode(' ' + error));
            errors.append(item);
        }
        detail.append(errors);
        if (job.error_count > job.errors.length) {
            detail.append(element('p', '共 ' + job.error_count + ' 项失败，仅保留前 ' + job.errors.length + ' 项详情。'));
        }
    }
    entry.append(header, detail);
    return entry;
}

function showPlaceholder(title, description) {
    const empty = byId('cfg-log-empty');
    empty.hidden = false;
    empty.querySelector('strong').textContent = title;
    empty.querySelector('p').textContent = description;
}

export async function loadSyncLogs(targetPage = 1) {
    const request = ++requestId;
    const list = byId('cfg-log-list');
    const pages = byId('cfg-log-pages');
    const count = byId('cfg-log-count');
    const limit = list.dataset.limit;
    byId('cfg-log-controls').hidden = !limit;
    byId('cfg-log-footer').hidden = !limit;
    if (!limit) {
        list.replaceChildren();
        showPlaceholder('更新日志尚未启用', '请重启本机控制台服务并刷新页面，开始记录更新日志。');
        return;
    }
    byId('cfg-log-refresh').disabled = true;
    list.setAttribute('aria-busy', 'true');
    try {
        const data = await api('/search/sync/logs?issues_only=' + issuesOnly + '&page=' + targetPage);
        if (request !== requestId) return;
        page = data.page;
        list.replaceChildren(...data.logs.map(logEntry));
        byId('cfg-log-empty').hidden = true;
        if (!data.total) {
            if (issuesOnly) showPlaceholder('暂无异常记录', '部分成功、失败和取消的任务会显示在这里。');
            else showPlaceholder('暂无更新日志', '手动或自动更新完成后，可在这里查看结果。');
        }
        count.textContent = (issuesOnly ? '异常 ' : '共 ') + data.total + ' 条 · 本机保留最近 ' + limit + ' 次更新';
        pages.hidden = data.pages <= 1;
        byId('cfg-log-page').textContent = page + ' / ' + data.pages;
        byId('cfg-log-prev').disabled = page <= 1;
        byId('cfg-log-next').disabled = page >= data.pages;
    } catch (err) {
        if (request !== requestId) return;
        list.replaceChildren();
        pages.hidden = true;
        count.textContent = '点击右上角刷新日志';
        showPlaceholder('日志加载失败', err.message);
    } finally {
        if (request === requestId) {
            list.removeAttribute('aria-busy');
            byId('cfg-log-refresh').disabled = false;
        }
    }
}

export function bindSyncLogs() {
    const filters = document.querySelectorAll('[data-log-filter]');
    for (const button of filters) {
        button.onclick = () => {
            issuesOnly = button.dataset.logFilter === 'issues';
            for (const filter of filters) filter.setAttribute('aria-pressed', String(filter === button));
            loadSyncLogs();
        };
    }
    byId('cfg-log-refresh').onclick = () => loadSyncLogs();
    byId('cfg-log-prev').onclick = () => loadSyncLogs(page - 1);
    byId('cfg-log-next').onclick = () => loadSyncLogs(page + 1);
}
