import {api, apiText, byId, devicePath, element, formatBytes, formatDateTime} from './api.js';
import {TASKS} from './state.js';

const STATE_LABELS = {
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

const TASK_LABELS = {
    ...TASKS,
    scan: '检测账号',
    account: '识别账号',
    switch: '切换账号',
};

let initialized = false;
let latestDevice = null;
let latestContext = null;
let latestRuns = [];
let latestRoot = '';
let filterMode = 'all'; // 'all' | 'captures'
let detailTab = 'images'; // 'images' | 'log'
let selectedRunId = null;
let currentFiles = [];
let currentDirName = null;
let currentLogText = '';
let lightboxIndex = -1;
let listToken = 0;
let detailToken = 0;

function visibleRuns() {
    if (filterMode === 'captures') {
        return latestRuns.filter(run => run.capture_exists);
    }
    return latestRuns;
}

function selectedRun() {
    return latestRuns.find(item => item.run_id === selectedRunId) || null;
}

function badgeClass(status) {
    if (status === 'done') return 'badge online';
    if (status === 'running') return 'badge busy';
    if (['failed', 'unverified', 'interrupted'].includes(status)) return 'badge err';
    if (['partial', 'limit', 'skipped'].includes(status)) return 'badge warn';
    return 'badge';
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
        item.account,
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
    byId('records-summary').textContent = `${captureRuns.length} 个目录 · ${totalImages} 张 · ${formatBytes(totalSize)}`;
    byId('records-clear-all').disabled = Boolean(latestDevice?.busy) || !captureRuns.length;

    byId('records-filter-all').setAttribute('aria-pressed', String(filterMode === 'all'));
    byId('records-filter-captures').setAttribute('aria-pressed', String(filterMode === 'captures'));

    const items = visibleRuns();
    if (!items.length) {
        const empty = element('div', filterMode === 'captures'
            ? '暂无已保存的截图目录，勾选「保留截图」后再运行即可保存。'
            : '当前设备暂无运行记录。', 'records-list-empty');
        list.append(empty);
        return;
    }

    for (const run of items) {
        const btn = element('button', null, 'rail-item');
        btn.type = 'button';
        btn.setAttribute('role', 'option');
        btn.setAttribute('aria-selected', String(run.run_id === selectedRunId));
        btn.onclick = () => selectRun(run.run_id, true);

        const top = element('div', null, 'rail-item-top');
        const label = `${run.kind === 'scan' ? '检测账号' : '任务运行'} · ${run.run_id.slice(0, 8)}`;
        top.append(element('span', label, 'rail-name'));
        const st = element('span', STATE_LABELS[run.status] || run.status, 'mini-tag');
        st.dataset.state = run.status;
        top.append(st);

        const sub = element('span', formatDateTime(run.started_at), 'record-item-time');

        const badges = element('div', null, 'rail-badges');
        if (run.capture_exists) {
            badges.append(element('span', `${run.image_count} 张截图`, 'mini-tag on'));
            badges.append(element('span', formatBytes(run.size_bytes), 'mini-tag'));
        } else {
            badges.append(element('span', '无截图', 'mini-tag'));
        }
        badges.append(element('span', `${run.event_count || 0} 条日志`, 'mini-tag'));

        btn.append(top, sub, badges);
        list.append(btn);
    }
}

function syncDetailTabs() {
    byId('rec-tab-images').setAttribute('aria-pressed', String(detailTab === 'images'));
    byId('rec-tab-log').setAttribute('aria-pressed', String(detailTab === 'log'));
    byId('rec-images-pane').hidden = detailTab !== 'images';
    byId('rec-log-pane').hidden = detailTab !== 'log';
}

function renderFiles(run, files) {
    currentFiles = files;
    const grid = byId('rec-images-grid');
    const empty = byId('rec-images-empty');
    grid.replaceChildren();
    byId('rec-tab-images').textContent = `截图 (${files.length})`;

    if (!run.capture_exists) {
        empty.textContent = '本次运行未开启「保留截图」或截图目录已被删除，可切换到「文本日志」查看完整记录。';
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
        if (file.account) tags.append(element('span', file.account, 'mini-tag on'));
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

    byId('rec-title').textContent = `${run.kind === 'scan' ? '检测账号' : '任务运行'} · ${run.run_id.slice(0, 8)}`;
    const badge = byId('rec-badge');
    badge.textContent = STATE_LABELS[run.status] || run.status;
    badge.className = badgeClass(run.status);

    const timeParts = [`开始 ${formatDateTime(run.started_at)}`];
    if (run.ended_at) timeParts.push(`结束 ${formatDateTime(run.ended_at)}`);
    if (run.reason) timeParts.push(run.reason);
    byId('rec-meta').textContent = timeParts.join(' · ');

    const dirPathEl = byId('rec-dir-path');
    if (run.capture_exists && run.capture_path) {
        dirPathEl.textContent = `目录：${run.capture_path}（${run.image_count} 张 · ${formatBytes(run.size_bytes)}）`;
        dirPathEl.hidden = false;
    } else {
        dirPathEl.hidden = true;
    }

    const delDirBtn = byId('rec-delete-dir');
    delDirBtn.hidden = !run.capture_exists;
    delDirBtn.disabled = Boolean(run.active);

    byId('rec-tab-images').textContent = `截图 (${run.image_count || 0})`;
    syncDetailTabs();

    byId('rec-images-grid').replaceChildren();
    byId('rec-images-empty').textContent = run.capture_exists ? '正在加载截图…' : '';
    byId('rec-images-empty').hidden = !run.capture_exists;
    byId('rec-log-text').textContent = '正在加载文本日志…';

    try {
        const [captureData, logText] = await Promise.all([
            run.capture_exists ? api(`/captures/${encodeURIComponent(run.capture_dir)}`) : Promise.resolve(null),
            apiText(`/runs/${encodeURIComponent(run.run_id)}/log`),
        ]);
        if (token !== detailToken) return;
        currentLogText = logText;
        byId('rec-log-text').textContent = logText || '暂无日志内容';
        renderFiles(run, captureData ? captureData.files : []);
    } catch (error) {
        if (token !== detailToken) return;
        byId('rec-log-text').textContent = `加载失败：${error.message}`;
        byId('rec-images-empty').textContent = `加载失败：${error.message}`;
        byId('rec-images-empty').hidden = false;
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
    detailTab = run.capture_exists ? 'images' : 'log';
    renderList();
    if (updateRoute) {
        latestContext?.onSelectRun?.(run.run_id);
    }
    await loadDetail(run);
}

async function deleteFile(dirName, filename) {
    if (!window.confirm(`确定删除截图 ${filename} 吗？`)) return;
    try {
        await api(`/captures/${encodeURIComponent(dirName)}/files/${encodeURIComponent(filename)}`, 'DELETE');
        const wasOpen = !byId('lightbox').hidden;
        const prevIndex = lightboxIndex;
        await reloadRecords(selectedRunId);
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
    if (!window.confirm(`确定删除截图目录 ${run.capture_dir}（含 ${run.image_count} 张截图）吗？文本日志记录仍会保留。`)) {
        return;
    }
    try {
        await api(`/captures/${encodeURIComponent(run.capture_dir)}`, 'DELETE');
        closeLightbox();
        latestContext?.onInfo?.(`已删除截图目录 ${run.capture_dir}`);
        await reloadRecords(run.run_id);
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
        await reloadRecords(selectedRunId);
    } catch (error) {
        latestContext?.onError?.(error.message);
    }
}

async function copyLog() {
    if (!currentLogText) return;
    const btn = byId('rec-copy-log');
    try {
        await navigator.clipboard.writeText(currentLogText);
        btn.textContent = '已复制 ✓';
        setTimeout(() => { btn.textContent = '复制日志'; }, 1400);
    } catch {
        latestContext?.onError?.('复制失败，请手动选中文本日志复制');
    }
}

function downloadLog() {
    const run = selectedRun();
    if (!run) return;
    const link = document.createElement('a');
    link.href = `/api/runs/${encodeURIComponent(run.run_id)}/log?download=1`;
    link.download = `autoclash_${run.run_id.slice(0, 8)}.log`;
    document.body.append(link);
    link.click();
    link.remove();
}

export async function reloadRecords(requestedRunId = null) {
    if (!latestDevice) return;
    const token = ++listToken;
    const empty = byId('records-empty');
    const body = byId('records-body');
    try {
        const data = await api(`${devicePath(latestDevice.serial)}/runs?limit=80`);
        if (token !== listToken) return;
        latestRoot = data.captures_root || '';
        latestRuns = data.runs || [];
        byId('records-root').textContent = latestRoot
            ? `截图保存目录：${latestRoot}`
            : '管理当前设备的历史截图目录，并查看或导出文本日志。';

        if (!latestRuns.length) {
            empty.textContent = '当前设备暂无运行记录。启动任务或检测账号后，可在此管理截图并查看文本日志。';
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
            detailTab = resolved.capture_exists ? 'images' : 'log';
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

export function initRecordsView() {
    if (initialized) return;
    initialized = true;

    byId('records-back').onclick = () => latestContext?.onBack?.();
    byId('records-refresh').onclick = () => reloadRecords(selectedRunId);
    byId('records-clear-all').onclick = clearAllCaptures;

    byId('records-filter-all').onclick = () => {
        filterMode = 'all';
        renderList();
    };
    byId('records-filter-captures').onclick = () => {
        filterMode = 'captures';
        renderList();
    };

    byId('rec-tab-images').onclick = () => {
        detailTab = 'images';
        syncDetailTabs();
    };
    byId('rec-tab-log').onclick = () => {
        detailTab = 'log';
        syncDetailTabs();
    };
    byId('rec-copy-log').onclick = copyLog;
    byId('rec-download-log').onclick = downloadLog;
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

export function renderRecordsView(device, requestedRunId, context) {
    initRecordsView();
    latestDevice = device;
    latestContext = context;
    reloadRecords(requestedRunId);
}
