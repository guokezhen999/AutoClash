import {
    api, apiText, byId, copyText, devicePath, downloadRunLog,
    element, formatBytes, formatDateTime,
} from './api.js';
import {renderRunTable, renderTotalsChips, runTotals} from './run_report.js';
import {accountLabel, accountName} from './account_names.js';
import {RUN_STATES, TASK_LABELS, runKindLabel, stateTone} from './state.js';

let initialized = false;
let latestDevice = null;
let latestContext = null;
let latestRuns = [];
let filterMode = 'all'; // 'all' | 'captures'
let detailTab = 'overview'; // 'overview' | 'images' | 'log'
let selectedRunId = null;
let currentFiles = [];
let currentDirName = null;
let currentCapturesRoot = '';
let currentLogText = '';
let lightboxIndex = -1;
let listToken = 0;
let detailToken = 0;

function visibleRuns() {
    return filterMode === 'captures'
        ? latestRuns.filter(run => run.capture_exists)
        : latestRuns;
}

function selectedRun() {
    return latestRuns.find(item => item.run_id === selectedRunId) || null;
}

function closeLightbox() {
    lightboxIndex = -1;
    byId('lightbox').hidden = true;
    byId('lightbox-img').removeAttribute('src');
}

function showLightbox(index) {
    if (!currentFiles.length || index < 0 || index >= currentFiles.length) {
        closeLightbox();
        return;
    }
    lightboxIndex = index;
    const item = currentFiles[index];
    const run = selectedRun();
    byId('lightbox-name').textContent = `${index + 1} / ${currentFiles.length} · ${item.name}`;
    const metaParts = [
        accountName({name: item.account, village: item.village}),
        item.task ? (TASK_LABELS[item.task] || item.task) : null,
        item.state,
        item.time ? formatDateTime(item.time) : null,
        formatBytes(item.size_bytes),
    ].filter(Boolean);
    byId('lightbox-meta').textContent = metaParts.join(' · ');
    byId('lightbox-img').src = item.url;
    byId('lightbox-prev').disabled = index <= 0;
    byId('lightbox-next').disabled = index >= currentFiles.length - 1;
    byId('lightbox-delete').disabled = Boolean(run?.active);
    byId('lightbox').hidden = false;
}

function renderList() {
    const list = byId('records-list');
    list.replaceChildren();

    const captureRuns = latestRuns.filter(item => item.capture_exists);
    const totalImages = captureRuns.reduce((sum, item) => sum + (item.image_count || 0), 0);
    const totalSize = captureRuns.reduce((sum, item) => sum + (item.size_bytes || 0), 0);
    byId('records-summary').textContent = captureRuns.length
        ? `${totalImages} 张 · ${formatBytes(totalSize)}`
        : `${latestRuns.length} 条`;
    byId('records-clear-all').disabled = Boolean(latestDevice?.busy) || !captureRuns.length;

    byId('records-filter-all').setAttribute('aria-pressed', String(filterMode === 'all'));
    byId('records-filter-captures').setAttribute('aria-pressed', String(filterMode === 'captures'));

    const items = visibleRuns();
    if (!items.length) {
        list.append(element(
            'div',
            filterMode === 'captures'
                ? '暂无已保存的截图，在运行配置底部勾选「保留截图」后运行即可保存。'
                : '当前设备暂无运行记录。',
            'records-list-empty',
        ));
        return;
    }

    for (const run of items) {
        const btn = element('button', null, 'rail-item');
        btn.type = 'button';
        btn.setAttribute('role', 'option');
        btn.setAttribute('aria-selected', String(run.run_id === selectedRunId));
        btn.onclick = () => selectRun(run.run_id, true);

        const top = element('div', null, 'rail-item-top');
        top.append(element('span', runKindLabel(run.kind), 'rail-name'));
        const st = element('span', RUN_STATES[run.status] || run.status, 'mini-tag');
        st.dataset.state = run.status;
        top.append(st);

        const subParts = [formatDateTime(run.started_at)];
        if (run.capture_exists) subParts.push(`${run.image_count} 张截图`);
        else subParts.push('无截图');
        btn.append(top, element('span', subParts.join(' · '), 'record-item-time'));
        list.append(btn);
    }
}

function syncDetailTabs() {
    const tabs = [
        ['overview', 'rec-tab-overview', 'rec-overview-pane'],
        ['images', 'rec-tab-images', 'rec-images-pane'],
        ['log', 'rec-tab-log', 'rec-log-pane'],
    ];
    for (const [key, tabId, paneId] of tabs) {
        const active = detailTab === key;
        byId(tabId).setAttribute('aria-selected', String(active));
        byId(paneId).hidden = !active;
    }
}

function renderOverview(snapshot) {
    const summaryEl = byId('rec-overview-summary');
    const emptyEl = byId('rec-overview-empty');
    const head = byId('rec-run-head');
    const tbody = byId('rec-run-rows');
    summaryEl.replaceChildren();
    head.replaceChildren();
    tbody.replaceChildren();

    if (!snapshot || !snapshot.accounts?.length) {
        summaryEl.hidden = true;
        emptyEl.textContent = snapshot?.kind === 'scan'
            ? '此次为账号检测运行，可在「日志」中查看详细过程。'
            : '本次运行暂无账号级统计数据。';
        emptyEl.hidden = false;
        return;
    }

    emptyEl.hidden = true;
    const totals = runTotals(snapshot);
    summaryEl.hidden = false;
    summaryEl.append(element('span', `完成 ${totals.finished} / ${totals.total} 个账号`, 'muted'));
    const chips = element('span', null, 'summary-chips');
    renderTotalsChips(chips, totals, snapshot);
    summaryEl.append(chips);
    renderRunTable(head, tbody, snapshot);
}

function renderFiles(run, files) {
    currentFiles = files;
    const grid = byId('rec-images-grid');
    const empty = byId('rec-images-empty');
    grid.replaceChildren();
    byId('rec-tab-images').textContent = `截图 (${files.length})`;

    if (!run.capture_exists) {
        empty.textContent = '本次运行未开启「保留截图」或截图目录已被删除。';
        empty.hidden = false;
        return;
    }
    if (!files.length) {
        empty.textContent = run.active ? '任务正在运行，尚未生成截图…' : '该截图目录中暂无 PNG 文件。';
        empty.hidden = false;
        return;
    }
    empty.hidden = true;

    files.forEach((file, index) => {
        const card = element('article', null, 'capture-card');

        const thumbBtn = element('button', null, 'capture-thumb');
        thumbBtn.type = 'button';
        thumbBtn.setAttribute('aria-label', `查看大图 ${file.name}`);
        thumbBtn.onclick = () => showLightbox(index);
        const img = element('img');
        img.src = file.url;
        img.alt = file.name;
        img.loading = 'lazy';
        thumbBtn.append(img);

        const body = element('div', null, 'capture-card-body');
        const nameRow = element('div', null, 'capture-card-top');
        const nameEl = element('span', file.name, 'capture-name');
        nameEl.title = file.name;
        const delBtn = element('button', '删除', 'capture-del-btn');
        delBtn.type = 'button';
        delBtn.disabled = Boolean(run.active);
        delBtn.onclick = async event => {
            event.stopPropagation();
            await deleteFile(run.capture_dir, file.name);
        };
        nameRow.append(nameEl, delBtn);

        const tags = element('div', null, 'rail-badges');
        if (file.account) tags.append(accountLabel(file.account, file.village, 'mini-tag on'));
        if (file.task) tags.append(element('span', TASK_LABELS[file.task] || file.task, 'mini-tag'));
        if (file.state) tags.append(element('span', file.state, 'mini-tag'));

        const meta = element('div', [
            file.time ? formatDateTime(file.time) : '',
            formatBytes(file.size_bytes),
        ].filter(Boolean).join(' · '), 'capture-meta');

        body.append(nameRow, tags, meta);
        card.append(thumbBtn, body);
        grid.append(card);
    });
}

async function loadDetail(run) {
    const token = ++detailToken;
    currentFiles = [];
    currentDirName = run.capture_dir || null;
    currentLogText = '';

    byId('records-detail-empty').hidden = true;
    byId('records-detail').hidden = false;

    byId('rec-title').textContent = `${runKindLabel(run.kind)} · ${run.run_id.slice(0, 8)}`;
    const badge = byId('rec-badge');
    badge.textContent = RUN_STATES[run.status] || run.status;
    badge.className = `badge ${stateTone(run.status)}`.trim();

    const metaParts = [formatDateTime(run.started_at)];
    if (run.ended_at) metaParts.push(`结束 ${formatDateTime(run.ended_at)}`);
    if (run.account_count) metaParts.push(`${run.account_count} 个账号`);
    if (run.capture_exists) metaParts.push(`${run.image_count} 张截图 (${formatBytes(run.size_bytes)})`);
    if (run.reason) metaParts.push(run.reason);
    byId('rec-meta').textContent = metaParts.join(' · ');

    const dirRowEl = byId('rec-dir-row');
    const dirPathEl = byId('rec-dir-path');
    if (run.capture_exists && run.capture_path) {
        dirPathEl.textContent = run.capture_path;
        dirPathEl.title = run.capture_path;
        dirRowEl.hidden = false;
    } else {
        dirRowEl.hidden = true;
    }

    const delDirBtn = byId('rec-delete-dir');
    delDirBtn.hidden = !run.capture_exists;
    delDirBtn.disabled = Boolean(run.active);

    byId('rec-tab-images').textContent = `截图 (${run.image_count || 0})`;
    syncDetailTabs();

    byId('rec-overview-summary').hidden = true;
    byId('rec-overview-empty').textContent = '正在加载概览…';
    byId('rec-overview-empty').hidden = false;
    byId('rec-run-head').replaceChildren();
    byId('rec-run-rows').replaceChildren();

    byId('rec-images-grid').replaceChildren();
    byId('rec-images-empty').textContent = run.capture_exists ? '正在加载截图…' : '';
    byId('rec-images-empty').hidden = !run.capture_exists;
    byId('rec-log-text').textContent = '正在加载日志…';

    try {
        const [snapshot, captureData, logText] = await Promise.all([
            api(`/runs/${encodeURIComponent(run.run_id)}`),
            run.capture_exists ? api(`/captures/${encodeURIComponent(run.capture_dir)}`) : Promise.resolve(null),
            apiText(`/runs/${encodeURIComponent(run.run_id)}/log`),
        ]);
        if (token !== detailToken) return;
        currentLogText = logText;
        renderOverview(snapshot);
        const villages = new Map(snapshot.accounts.map(item => [item.target_name, item.village]));
        const files = captureData?.files || [];
        for (const file of files) file.village = villages.get(file.account);
        renderFiles(run, files);
        byId('rec-log-text').textContent = logText || '暂无日志内容';
    } catch (error) {
        if (token !== detailToken) return;
        byId('rec-overview-empty').textContent = `加载失败：${error.message}`;
        byId('rec-overview-empty').hidden = false;
        byId('rec-images-empty').textContent = `加载失败：${error.message}`;
        byId('rec-images-empty').hidden = false;
        byId('rec-log-text').textContent = `加载失败：${error.message}`;
    }
}

async function selectRun(runId, updateRoute = false) {
    selectedRunId = runId;
    const run = selectedRun();
    if (!run) {
        byId('records-detail-empty').hidden = false;
        byId('records-detail').hidden = true;
        renderList();
        return;
    }
    detailTab = run.kind !== 'scan' ? 'overview' : (run.capture_exists ? 'images' : 'log');
    renderList();
    if (updateRoute) latestContext?.onSelectRun?.(run.run_id);
    await loadDetail(run);
}

async function deleteFile(dirName, filename) {
    if (!window.confirm(`确定删除截图 ${filename} 吗？`)) return;
    try {
        await api(`/captures/${encodeURIComponent(dirName)}/files/${encodeURIComponent(filename)}`, 'DELETE');
        const wasOpen = !byId('lightbox').hidden;
        const prevIndex = lightboxIndex;
        await reloadHistory(selectedRunId);
        if (wasOpen) {
            if (currentFiles.length) showLightbox(Math.min(prevIndex, currentFiles.length - 1));
            else closeLightbox();
        }
    } catch (error) {
        latestContext?.onError?.(error.message);
    }
}

async function deleteCurrentDir() {
    const run = selectedRun();
    if (!run || !run.capture_exists || run.active) return;
    if (!window.confirm(`确定删除截图目录 ${run.capture_dir}（含 ${run.image_count} 张截图）吗？运行记录和文本日志仍会保留。`)) {
        return;
    }
    try {
        await api(`/captures/${encodeURIComponent(run.capture_dir)}`, 'DELETE');
        closeLightbox();
        latestContext?.onInfo?.(`已删除截图目录 ${run.capture_dir}`);
        await reloadHistory(run.run_id);
    } catch (error) {
        latestContext?.onError?.(error.message);
    }
}

async function clearAllCaptures() {
    if (!latestDevice || latestDevice.busy) return;
    const count = latestRuns.filter(item => item.capture_exists).length;
    if (!count) return;
    if (!window.confirm(`确定清空设备 ${latestDevice.serial} 的全部 ${count} 个截图目录吗？`)) return;
    try {
        const result = await api(`${devicePath(latestDevice.serial)}/captures`, 'DELETE');
        closeLightbox();
        latestContext?.onInfo?.(`已清空 ${result.deleted_count} 个截图目录`);
        await reloadHistory(selectedRunId);
    } catch (error) {
        latestContext?.onError?.(error.message);
    }
}

export async function reloadHistory(requestedRunId = null) {
    if (!latestDevice) return;
    const token = ++listToken;
    const empty = byId('records-empty');
    const body = byId('records-body');
    try {
        const data = await api(`${devicePath(latestDevice.serial)}/runs?limit=80`);
        if (token !== listToken) return;
        latestRuns = data.runs || [];
        const rootEl = byId('records-root');
        currentCapturesRoot = data.captures_root || '';
        rootEl.textContent = currentCapturesRoot
            ? `截图目录：${currentCapturesRoot}`
            : '查看设备的历史运行、截图与日志。';
        rootEl.title = currentCapturesRoot;
        byId('records-root-actions').hidden = !currentCapturesRoot;

        if (!latestRuns.length) {
            empty.textContent = '当前设备暂无运行记录。启动任务或检测账号后将在此保留记录。';
            empty.hidden = false;
            body.hidden = true;
            byId('records-clear-all').disabled = true;
            return;
        }
        empty.hidden = true;
        body.hidden = false;

        const items = visibleRuns();
        const preferred = requestedRunId || selectedRunId;
        const resolved = items.find(item => item.run_id === preferred)
            || latestRuns.find(item => item.run_id === preferred)
            || items[0]
            || latestRuns[0];
        if (resolved && filterMode === 'captures' && !resolved.capture_exists) {
            filterMode = 'all';
        }
        selectedRunId = resolved ? resolved.run_id : null;
        renderList();
        if (resolved) {
            detailTab = resolved.kind !== 'scan' ? 'overview' : (resolved.capture_exists ? 'images' : 'log');
            await loadDetail(resolved);
        } else {
            byId('records-detail-empty').hidden = false;
            byId('records-detail').hidden = true;
        }
    } catch (error) {
        if (token !== listToken) return;
        empty.textContent = `加载记录失败：${error.message}`;
        empty.hidden = false;
        body.hidden = true;
    }
}

function initHistoryView() {
    if (initialized) return;
    initialized = true;

    byId('records-refresh').onclick = () => reloadHistory(selectedRunId);
    byId('records-clear-all').onclick = clearAllCaptures;
    byId('records-copy-root').onclick = () => {
        if (!currentCapturesRoot) return;
        copyText(byId('records-copy-root'), () => currentCapturesRoot);
    };
    byId('records-reveal-root').onclick = async () => {
        if (!currentCapturesRoot) return;
        try {
            await api('/captures/reveal', 'POST');
        } catch (error) {
            latestContext?.onError?.(error.message);
        }
    };
    byId('rec-copy-dir').onclick = () => {
        const run = selectedRun();
        if (!run?.capture_path) return;
        copyText(byId('rec-copy-dir'), () => run.capture_path);
    };
    byId('rec-reveal-dir').onclick = async () => {
        const run = selectedRun();
        if (!run?.capture_dir || !run.capture_exists) return;
        try {
            await api(`/captures/${encodeURIComponent(run.capture_dir)}/reveal`, 'POST');
        } catch (error) {
            latestContext?.onError?.(error.message);
        }
    };

    byId('records-filter-all').onclick = () => {
        filterMode = 'all';
        renderList();
    };
    byId('records-filter-captures').onclick = () => {
        filterMode = 'captures';
        renderList();
    };

    byId('rec-tab-overview').onclick = () => {
        detailTab = 'overview';
        syncDetailTabs();
    };
    byId('rec-tab-images').onclick = () => {
        detailTab = 'images';
        syncDetailTabs();
    };
    byId('rec-tab-log').onclick = () => {
        detailTab = 'log';
        syncDetailTabs();
    };

    byId('rec-copy-log').onclick = () => {
        if (!currentLogText) return;
        copyText(byId('rec-copy-log'), () => currentLogText);
    };
    byId('rec-download-log').onclick = () => {
        const run = selectedRun();
        if (run) downloadRunLog(run.run_id);
    };
    byId('rec-delete-dir').onclick = deleteCurrentDir;

    byId('lightbox-backdrop').onclick = closeLightbox;
    byId('lightbox-close').onclick = closeLightbox;
    byId('lightbox-prev').onclick = () => showLightbox(lightboxIndex - 1);
    byId('lightbox-next').onclick = () => showLightbox(lightboxIndex + 1);
    byId('lightbox-delete').onclick = () => {
        if (currentDirName && currentFiles[lightboxIndex]) {
            deleteFile(currentDirName, currentFiles[lightboxIndex].name);
        }
    };
    window.addEventListener('keydown', event => {
        if (byId('lightbox').hidden) return;
        if (event.key === 'Escape') closeLightbox();
        else if (event.key === 'ArrowLeft') showLightbox(lightboxIndex - 1);
        else if (event.key === 'ArrowRight') showLightbox(lightboxIndex + 1);
    });
}

export function renderHistoryView(device, requestedRunId, context) {
    initHistoryView();
    if (latestDevice?.serial !== device.serial) selectedRunId = null;
    latestDevice = device;
    latestContext = context;
    reloadHistory(requestedRunId);
}
