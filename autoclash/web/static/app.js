import {api, byId, devicePath, element} from './api.js';
import {MAX_INT, firstIssue, navigate, parseHash} from './state.js';
import {renderTasksView, syncTasksControls} from './tasks_view.js';
import {prefillBatchFromAccount, renderBatchView, resetBatchForDevice} from './batch_view.js';
import {renderAccountView} from './account_view.js';
import {renderRecordsView} from './records_view.js';
import {renderProgress, setOpenRecordsHandler, watch} from './logs.js';

const labels = {device: '空闲', unauthorized: '未授权', offline: '离线', disconnected: '已断开'};

let devices = [];
let current;
let refreshing = false;
let connecting = false;
let migrating = false;
let deleting = false;
let resolving = false;
let togglingScreenshots = false;
const loopConfigBySerial = new Map();
let discoveryError = '';

function getLoopConfig(serial) {
    if (!loopConfigBySerial.has(serial)) {
        loopConfigBySerial.set(serial, {count: '1', infinite: false});
    }
    return loopConfigBySerial.get(serial);
}

function parseLoopCount(cfg) {
    if (cfg.infinite) return {ok: true, value: null};
    const raw = String(cfg.count ?? '').trim();
    const parsed = Number(raw);
    if (!raw || !Number.isInteger(parsed) || parsed < 1 || parsed > MAX_INT) {
        return {ok: false, error: `循环次数需为 1 ~ ${MAX_INT} 的整数，或勾选「无限」`};
    }
    return {ok: true, value: parsed};
}
let revision = 0;

let route = parseHash();
let lastAccountId = route.accountId;
let renderedStateKey = '';

function setConnectFeedback(message, cls = '') {
    const node = byId('connect-feedback');
    node.textContent = message;
    node.className = `connect-feedback ${cls}`.trim();
    node.hidden = !message;
}

function closeSettingsDrawer() {
    byId('device-settings').hidden = true;
    byId('device-settings-toggle').setAttribute('aria-expanded', 'false');
}

function populateMigrate(reset = false) {
    const sourceSelect = byId('migrate-source');
    const targetSelect = byId('migrate-target');
    const previousSource = reset ? '' : sourceSelect.value;
    const previousTarget = reset ? '' : targetSelect.value;
    sourceSelect.replaceChildren();
    targetSelect.replaceChildren();
    for (const device of devices) {
        const text = `${device.model || 'Android 设备'} · ${device.serial} (${device.count} 个账号)`;
        sourceSelect.add(new Option(text, device.serial));
        targetSelect.add(new Option(text, device.serial));
    }
    const has = serial => devices.some(item => item.serial === serial);
    if (has(previousSource) && has(previousTarget)) {
        sourceSelect.value = previousSource;
        targetSelect.value = previousTarget;
    } else if (current && devices.length >= 2) {
        const others = devices.filter(item => item.serial !== current.device.serial);
        if (current.device.count > 0) {
            sourceSelect.value = current.device.serial;
            targetSelect.value = (others.find(item => item.state === 'device') || others[0]).serial;
        } else {
            sourceSelect.value = (others.find(item => item.count > 0) || others[0]).serial;
            targetSelect.value = current.device.serial;
        }
    }
    updateMigrateControls();
}

function updateMigrateControls() {
    const canMigrate = devices.length >= 2;
    const sourceSelect = byId('migrate-source');
    const targetSelect = byId('migrate-target');
    const sourceSerial = sourceSelect.value;
    const targetSerial = targetSelect.value;
    const source = devices.find(item => item.serial === sourceSerial);
    const target = devices.find(item => item.serial === targetSerial);
    const busy = migrating || deleting || current?.device.busy || current?.action || (current?.pending ?? 0) > 0;

    sourceSelect.disabled = !canMigrate || busy;
    targetSelect.disabled = !canMigrate || busy;
    byId('migrate-apply').disabled = !canMigrate || busy || !source || !target ||
        sourceSerial === targetSerial || source.busy || target.busy;
    byId('migrate-tip').textContent = canMigrate
        ? '按 Supercell ID 名称覆盖目标设备配置，不影响源设备。'
        : '至少需要两台已记录设备才能迁移配置。';
}

function state(device) {
    return device.busy ? '运行中' : labels[device.state] || '不可用';
}

function tone(device) {
    return device.busy ? 'busy' : device.state === 'device' ? 'online' : '';
}

function formatResolution(device) {
    return device.resolution_width && device.resolution_height
        ? `${device.resolution_width} × ${device.resolution_height}`
        : '';
}

function syncResolution(device) {
    byId('res-width').value = device.resolution_width ?? '';
    byId('res-height').value = device.resolution_height ?? '';
}

function sidebar() {
    byId('count').textContent = devices.length;
    const nav = byId('devices');
    nav.replaceChildren();
    for (const device of devices) {
        const button = element('button', null, tone(device));
        button.type = 'button';
        button.setAttribute('aria-current', String(current?.device.serial === device.serial));
        button.append(
            element('span', device.model || 'Android 设备', 'dev-name'),
            element('code', device.serial),
        );
        const res = formatResolution(device);
        const subtitle = element('small', `${state(device)} · ${device.count} 个账号${res ? ` · ${res}` : ''}`);
        subtitle.prepend(element('i'));
        button.append(subtitle);
        button.onclick = () => select(device);
        nav.append(button);
    }
}

function viewMeta() {
    const {device, data, fault, loading, action} = current;
    const online = device.state === 'device' && !discoveryError;
    const hasAccounts = data.accounts.length > 0;
    const busyUi = loading || action || migrating || deleting || resolving;
    const locked = !online || device.busy || busyUi || !!fault;
    const editLocked = locked || !hasAccounts;
    const emptyMessage = loading
        ? '正在读取账号…'
        : device.busy
            ? '正在检测账号，请切回「任务总览」查看运行日志…'
            : data.scan_state === 'done' || data.scan_state === 'partial'
                ? '没有识别到账号，请检查游戏界面后重新检测。'
                : '当前设备暂无账号记录，可点击右上角「检测账号」读取或从其他设备迁移配置。';
    return {online, hasAccounts, busyUi, locked, editLocked, emptyMessage};
}

function openAccount(accountId) {
    lastAccountId = accountId;
    if (!navigate('account', accountId)) {
        route = parseHash();
        renderActiveView(true);
        controls();
    }
}

function openBatch() {
    if (!navigate('batch')) {
        route = parseHash();
        renderActiveView(true);
        controls();
    }
}

function openTasks() {
    if (!navigate('tasks')) {
        route = parseHash();
        renderActiveView(true);
        controls();
    }
}

function openRecords(runId = null) {
    if (!navigate('records', runId)) {
        route = parseHash();
        renderActiveView(true);
        controls();
    }
}

function renderActiveView(force = false) {
    if (!current) return;
    const {data} = current;
    const accounts = data.accounts;
    const {editLocked, emptyMessage} = viewMeta();

    const activePage = route.page;
    byId('view-tasks').hidden = activePage !== 'tasks';
    byId('view-batch').hidden = activePage !== 'batch';
    byId('view-account').hidden = activePage !== 'account';
    byId('view-records').hidden = activePage !== 'records';

    for (const tab of document.querySelectorAll('.page-tab')) {
        if (tab.dataset.route === activePage) tab.setAttribute('aria-current', 'page');
        else tab.removeAttribute('aria-current');
    }

    const stateKey = `${current.device.serial}:${activePage}:${route.accountId ?? ''}:${route.runId ?? ''}:${editLocked}:${accounts.length}:${emptyMessage}`;
    if (!force && stateKey === renderedStateKey) {
        if (activePage === 'tasks') syncTasksControls(accounts, editLocked);
        return;
    }
    renderedStateKey = stateKey;

    if (activePage === 'tasks') {
        renderTasksView(accounts, {
            locked: editLocked,
            onSaveBatch: saveBatch,
            onOpenAccount: openAccount,
            onOpenBatch: openBatch,
        });
        renderProgress();
    } else if (activePage === 'batch') {
        renderBatchView(accounts, {
            locked: editLocked,
            emptyMessage,
            onSaveBatch: saveBatch,
            onBack: openTasks,
        });
    } else if (activePage === 'account') {
        const requested = route.accountId ?? lastAccountId;
        const resolved = renderAccountView(accounts, requested, {
            locked: editLocked,
            emptyMessage,
            onSaveBatch: saveBatch,
            onSelectAccount: openAccount,
            onBack: openTasks,
            onCopyToBatch: account => {
                prefillBatchFromAccount(account, accounts);
                if (current) current.info = `已将「${account.name}」的配置填入批量表单，请选择目标账号并应用。`;
                openBatch();
            },
        });
        if (resolved) {
            lastAccountId = resolved.id;
            if (route.accountId !== resolved.id) {
                navigate('account', resolved.id, true);
                route = parseHash();
            }
        }
    } else if (activePage === 'records') {
        renderRecordsView(current.device, route.runId, {
            onBack: openTasks,
            onSelectRun: runId => {
                if (route.runId !== runId) {
                    navigate('records', runId, true);
                    route = parseHash();
                }
            },
            onInfo: message => {
                if (current) {
                    current.error = '';
                    current.info = message;
                    controls();
                }
            },
            onError: message => {
                if (current) {
                    current.error = message;
                    controls();
                }
            },
        });
    }
}

function controls() {
    if (!current) return;
    const {device, data, pending, fault, action, error, info} = current;
    const {online, hasAccounts, busyUi, locked, emptyMessage} = viewMeta();
    const accounts = data.accounts;
    const count = accounts.filter(account => account.selected).length;
    const problem = firstIssue(accounts);
    const tcp = device.serial.includes(':');
    const resLocked = device.busy || busyUi;
    const resText = formatResolution(device);

    byId('model').textContent = device.model || 'Android 设备';
    byId('serial').textContent = device.serial;
    byId('status').textContent = state(device);
    byId('status').className = `badge ${tone(device)}`;
    byId('res-summary').textContent = resText ? `分辨率 ${resText}` : '分辨率：自动适配';

    byId('res-width').disabled = resLocked;
    byId('res-height').disabled = resLocked;
    byId('res-save').disabled = resLocked;
    byId('res-detect').disabled = !online || resLocked;
    byId('res-auto').disabled = resLocked || !resText;
    byId('res-hint').textContent = resText
        ? `当前按 ${resText} 映射到 1600 × 900 模板`
        : '运行时自动识别横屏 16:9 分辨率并映射';

    byId('reconnect').hidden = online || device.busy || !tcp;
    byId('reconnect').disabled = connecting || busyUi;
    byId('delete-device').disabled = device.busy || busyUi || pending > 0;
    if (!byId('device-settings').hidden) updateMigrateControls();

    byId('scan').disabled = locked || pending > 0;
    const saveShot = byId('save-screenshots');
    saveShot.checked = Boolean(device.save_screenshots);
    saveShot.disabled = device.busy || busyUi || togglingScreenshots;
    saveShot.parentElement.classList.toggle('is-on', saveShot.checked);

    const loopCfg = getLoopConfig(device.serial);
    const loopCountInput = byId('loop-count');
    const loopInfinite = byId('loop-infinite');
    const loopControl = byId('loop-control');
    if (document.activeElement !== loopCountInput) {
        loopCountInput.value = loopCfg.count;
    }
    loopInfinite.checked = loopCfg.infinite;
    const loopLocked = device.busy || busyUi;
    loopCountInput.disabled = loopLocked || loopCfg.infinite;
    loopInfinite.disabled = loopLocked;
    loopControl.classList.toggle('is-on', loopCfg.infinite || Number(loopCfg.count) > 1);
    byId('start').hidden = device.busy;
    byId('start').disabled = locked || !hasAccounts || pending > 0 || !count || !!problem;
    byId('stop').hidden = !device.busy;
    byId('stop').disabled = action;

    byId('tab-selected').textContent = `${count} / ${accounts.length}`;
    const activeAcc = accounts.find(item => item.id === (route.accountId ?? lastAccountId));
    const tabAccName = byId('tab-account-name');
    if (route.page === 'account' && activeAcc) {
        tabAccName.textContent = activeAcc.name;
        tabAccName.hidden = false;
    } else {
        tabAccName.hidden = true;
    }

    byId('editor').hidden = !accounts.length;
    byId('account-empty').hidden = !!accounts.length;
    byId('account-empty').textContent = emptyMessage;

    byId('saved').textContent = fault
        ? '保存失败'
        : pending
            ? '正在保存…'
            : hasAccounts
                ? '✓ 已自动保存'
                : '';
    byId('saved').className = fault ? 'error' : 'ok';

    // Sync active view only when lock/page/accounts actually changed (never disrupts typing)
    renderActiveView(false);

    // Global notice banner
    let hint = '';
    if (!online) {
        hint = discoveryError || (device.state === 'unauthorized' ? '请在设备上允许 USB 调试。' : '设备未连接，请检查 ADB 连接。');
    } else if (data.scan_state === 'partial') {
        hint = '账号列表可能不完整，仅显示本次成功识别的账号。';
    }

    const activeProblem = hasAccounts && !device.busy ? problem : null;
    const message = [fault || error || info, hint, activeProblem?.message].filter(Boolean).join(' ');
    const notice = byId('notice');
    byId('notice-text').textContent = message;
    notice.hidden = !message;
    notice.className = `notice-bar${(fault || error) ? ' error' : (!hint && !activeProblem && info ? ' ok' : '')}`;

    const noticeAction = byId('notice-action');
    if (activeProblem && !(route.page === 'account' && route.accountId === activeProblem.account.id)) {
        noticeAction.textContent = `前往设置 ${activeProblem.account.name} →`;
        noticeAction.hidden = false;
        noticeAction.onclick = () => openAccount(activeProblem.account.id);
    } else {
        noticeAction.hidden = true;
        noticeAction.onclick = null;
    }
}

function saveBatch(operations, redraw = true, options = {}) {
    const view = current;
    if (!view || view.fault) return;
    const validOps = operations.filter(op => op.targets?.length);
    if (!validOps.length) return;

    for (const {targets, changes} of validOps) {
        const {home, ...other} = changes;
        for (const account of targets) {
            Object.assign(account, other);
            if (home) Object.assign(account.home, home);
        }
    }

    view.pending += validOps.length;
    view.error = '';
    view.info = options.info || '';

    if (redraw) {
        renderActiveView(true);
    }
    controls();

    for (const {targets, changes} of validOps) {
        view.writes = view.writes.then(async () => {
            if (view.fault) return;
            const result = await api(`${view.path}/accounts`, 'PATCH', {
                config_version: view.data.config_version,
                account_ids: targets.map(item => item.id),
                changes,
            });
            view.data.config_version = result.config_version;
            view.device.config_version = result.config_version;
            revision++;
        }).catch(error => {
            view.fault = `${error.message}。更改未全部保存，请刷新页面重新读取配置。`;
        }).finally(() => {
            view.pending--;
            if (current === view) controls();
        });
    }
}

function observe(view) {
    watch(view.device.run_id, () => {
        if (current === view && view.device.busy) refresh();
    });
}

async function select(device, info = '') {
    if (current?.pending) await current.writes;
    closeSettingsDrawer();
    const view = {
        device,
        path: devicePath(device.serial),
        data: {accounts: []},
        loading: true,
        action: false,
        pending: 0,
        info,
        writes: Promise.resolve(),
    };
    current = view;
    renderedStateKey = '';
    revision++;
    byId('empty').hidden = true;
    byId('workspace').hidden = false;
    syncResolution(device);
    sidebar();
    controls();
    observe(view);
    try {
        view.data = await api(`${view.path}/accounts`);
        if (current !== view) return;
        resetBatchForDevice(device.serial, view.data.accounts);
        renderActiveView(true);
        renderProgress();
    } catch (error) {
        view.error = error.message;
    } finally {
        view.loading = false;
        if (current === view) controls();
    }
}

async function refresh() {
    if (refreshing) return;
    refreshing = true;
    const before = revision;
    byId('refresh').disabled = true;
    try {
        const result = await api('/devices');
        if (before !== revision) return;
        devices = result;
        discoveryError = '';
        const device = devices.find(item => item.serial === current?.device.serial);
        if (!devices.length) {
            current = null;
            closeSettingsDrawer();
            watch(null);
            byId('workspace').hidden = true;
            byId('empty').hidden = false;
        } else if (!device) {
            await select(devices.find(item => item.state === 'device') || devices[0]);
        } else if (device && !current.action && !current.pending && !current.loading) {
            const previous = current.device;
            if (previous.run_id !== device.run_id || previous.busy !== device.busy ||
                (!current.fault && (current.data.config_version !== device.config_version || current.data.scan_state !== device.scan_state))) {
                await select(device);
            } else {
                current.device = device;
            }
        }
    } catch (error) {
        discoveryError = error.message;
    } finally {
        byId('refresh').disabled = false;
        refreshing = false;
        byId('discovery').textContent = discoveryError || (!devices.length ? '未发现 ADB 设备' : '');
        byId('empty-title').textContent = discoveryError ? '设备检测失败' : '尚未连接设备';
        byId('empty-message').textContent = discoveryError || '请连接模拟器、开启 USB 调试，或在左侧输入 ADB 端口（如 16384）连接。';
        sidebar();
        controls();
    }
}

async function connect(raw, fromForm = false) {
    if (connecting) return;
    const address = (raw ?? '').trim();
    if (!address) {
        setConnectFeedback('请输入端口或 IP:端口（如 16384）', 'error');
        byId('address').focus();
        return;
    }
    connecting = true;
    revision++;
    byId('address').disabled = true;
    byId('connect-btn').disabled = true;
    setConnectFeedback(`正在连接 ${address}…`);
    controls();
    try {
        const result = await api('/devices/connect', 'POST', {address});
        devices = result.devices;
        discoveryError = '';
        if (fromForm) byId('address').value = '';
        const target = devices.find(item => item.serial === result.serial) ||
            devices.find(item => item.state === 'device') || devices[0];
        const online = target && target.state === 'device';
        setConnectFeedback(
            online ? `已连接 ${target.serial}` : result.message || `已连接 ${result.serial}`,
            online ? 'ok' : '',
        );
        if (target) await select(target);
    } catch (error) {
        setConnectFeedback(error.message, 'error');
    } finally {
        revision++;
        connecting = false;
        byId('address').disabled = false;
        byId('connect-btn').disabled = false;
        byId('discovery').textContent = discoveryError || (!devices.length ? '未发现 ADB 设备' : '');
        sidebar();
        controls();
    }
}

async function migrateConfig(event) {
    event.preventDefault();
    if (migrating || deleting || !current) return;
    const source_serial = byId('migrate-source').value;
    const target_serial = byId('migrate-target').value;
    if (!source_serial || !target_serial || source_serial === target_serial) {
        current.error = '请选择两台不同的设备进行迁移';
        controls();
        return;
    }
    migrating = true;
    revision++;
    current.error = '';
    current.info = '';
    controls();
    try {
        const result = await api('/devices/migrate', 'POST', {source_serial, target_serial});
        if (result.devices) {
            devices = result.devices;
            discoveryError = '';
        }
        closeSettingsDrawer();
        const target = devices.find(item => item.serial === target_serial);
        const summary = `已从 ${source_serial} 迁移 ${result.total} 个账号配置到 ${target_serial}（已更新当前列表中的 ${result.matched} 个账号）。`;
        setConnectFeedback(`已迁移 ${result.total} 个账号配置`, 'ok');
        if (target) await select(target, summary);
    } catch (error) {
        if (current) current.error = error.message;
    } finally {
        revision++;
        migrating = false;
        sidebar();
        controls();
    }
}

async function removeDevice() {
    const view = current;
    if (!view || view.device.busy || view.action || view.pending || deleting || migrating) return;
    const {serial} = view.device;
    const tip = serial.includes(':') ? '，并断开其 ADB 连接' : '';
    if (!window.confirm(`确定删除设备 ${serial} 及其保存的账号配置和运行记录${tip}吗？`)) return;
    deleting = true;
    revision++;
    view.error = '';
    view.info = '';
    controls();
    try {
        const result = await api(view.path, 'DELETE');
        if (result.devices) {
            devices = result.devices;
            discoveryError = '';
        } else {
            devices = devices.filter(item => item.serial !== serial);
        }
        closeSettingsDrawer();
        const reappeared = devices.find(item => item.serial === serial);
        if (reappeared) {
            setConnectFeedback(`已清除 ${serial} 的配置记录（设备仍在线）`, 'ok');
            await select(reappeared);
        } else if (devices.length) {
            setConnectFeedback(`已删除设备 ${serial}`, 'ok');
            await select(devices.find(item => item.state === 'device') || devices[0]);
        } else {
            current = null;
            watch(null);
            byId('workspace').hidden = true;
            byId('empty').hidden = false;
            setConnectFeedback(`已删除设备 ${serial}`, 'ok');
        }
    } catch (error) {
        if (current === view) view.error = error.message;
    } finally {
        revision++;
        deleting = false;
        byId('discovery').textContent = discoveryError || (!devices.length ? '未发现 ADB 设备' : '');
        sidebar();
        controls();
    }
}

async function saveResolution(width, height, message) {
    const view = current;
    if (!view || resolving || view.device.busy || view.action) return;
    resolving = true;
    revision++;
    view.error = '';
    view.info = '';
    controls();
    try {
        const result = await api(`${view.path}/resolution`, 'PATCH', {width, height});
        view.device.resolution_width = result.resolution_width;
        view.device.resolution_height = result.resolution_height;
        const listed = devices.find(item => item.serial === view.device.serial);
        if (listed) {
            listed.resolution_width = result.resolution_width;
            listed.resolution_height = result.resolution_height;
        }
        syncResolution(view.device);
        view.info = message || (result.resolution_width
            ? `已保存分辨率 ${result.resolution_width} × ${result.resolution_height}`
            : '已切换为运行时自动识别分辨率');
    } catch (error) {
        if (current === view) view.error = error.message;
    } finally {
        revision++;
        resolving = false;
        sidebar();
        controls();
    }
}

async function detectResolution() {
    const view = current;
    if (!view || resolving || view.device.busy || view.action) return;
    resolving = true;
    revision++;
    view.error = '';
    view.info = '';
    controls();
    try {
        const result = await api(`${view.path}/resolution/detect`, 'POST');
        view.device.resolution_width = result.resolution_width;
        view.device.resolution_height = result.resolution_height;
        const listed = devices.find(item => item.serial === view.device.serial);
        if (listed) {
            listed.resolution_width = result.resolution_width;
            listed.resolution_height = result.resolution_height;
        }
        syncResolution(view.device);
        view.info = `已自动获取设备分辨率 ${result.resolution_width} × ${result.resolution_height}`;
    } catch (error) {
        if (current === view) view.error = error.message;
    } finally {
        revision++;
        resolving = false;
        sidebar();
        controls();
    }
}

async function toggleScreenshots(enabled) {
    const view = current;
    if (!view || togglingScreenshots || view.device.busy || view.action) return;
    togglingScreenshots = true;
    revision++;
    view.error = '';
    view.info = '';
    controls();
    try {
        const result = await api(`${view.path}/screenshots`, 'PATCH', {save_screenshots: enabled});
        view.device.save_screenshots = result.save_screenshots;
        const listed = devices.find(item => item.serial === view.device.serial);
        if (listed) listed.save_screenshots = result.save_screenshots;
        view.info = result.save_screenshots ? '已开启「保留截图」，下次运行将保存截图与文本日志' : '已关闭「保留截图」';
    } catch (error) {
        if (current === view) view.error = error.message;
    } finally {
        revision++;
        togglingScreenshots = false;
        controls();
    }
}

async function act(kind) {
    const view = current;
    if (!view || view.action || view.pending) return;
    view.action = true;
    view.error = '';
    view.info = '';
    revision++;
    controls();
    try {
        if (kind === 'stop') {
            await api(`/runs/${view.device.run_id}/stop`, 'POST');
        } else {
            const {scan_id, config_version} = view.data;
            let body;
            if (kind === 'runs') {
                const parsedLoop = parseLoopCount(getLoopConfig(view.device.serial));
                if (!parsedLoop.ok) {
                    view.error = parsedLoop.error;
                    return;
                }
                body = {scan_id, config_version, loop_count: parsedLoop.value};
            }
            const result = await api(`${view.path}/${kind}`, 'POST', body);
            view.device.run_id = result.run_id;
            view.device.busy = true;
            if (current === view) observe(view);
            if (route.page !== 'tasks') openTasks();
        }
    } catch (error) {
        view.error = error.message;
    } finally {
        revision++;
        view.action = false;
        sidebar();
        controls();
        refresh();
    }
}

// Event bindings
byId('refresh').onclick = refresh;
byId('retry').onclick = refresh;
byId('connect').onsubmit = event => {
    event.preventDefault();
    connect(byId('address').value, true);
};
byId('reconnect').onclick = () => current && connect(current.device.serial);

byId('device-settings-toggle').onclick = () => {
    const drawer = byId('device-settings');
    const open = drawer.hidden;
    drawer.hidden = !open;
    byId('device-settings-toggle').setAttribute('aria-expanded', String(open));
    if (open) populateMigrate(true);
};

byId('migrate-source').onchange = updateMigrateControls;
byId('migrate-target').onchange = updateMigrateControls;
byId('migrate').onsubmit = migrateConfig;
byId('delete-device').onclick = removeDevice;

byId('resolution-form').onsubmit = event => {
    event.preventDefault();
    const rawW = byId('res-width').value.trim();
    const rawH = byId('res-height').value.trim();
    if (!rawW && !rawH) {
        saveResolution(null, null);
        return;
    }
    const width = Number(rawW);
    const height = Number(rawH);
    if (!Number.isInteger(width) || !Number.isInteger(height) || width <= 0 || height <= 0) {
        if (current) {
            current.error = '请输入有效的正整数宽度和高度（如 1600 × 900）';
            controls();
        }
        return;
    }
    saveResolution(width, height);
};
byId('res-detect').onclick = detectResolution;
byId('res-auto').onclick = () => saveResolution(null, null);

byId('save-screenshots').onchange = event => toggleScreenshots(event.target.checked);
byId('loop-count').oninput = event => {
    if (!current) return;
    const cfg = getLoopConfig(current.device.serial);
    cfg.count = event.target.value;
    byId('loop-control').classList.toggle('is-on', cfg.infinite || Number(cfg.count) > 1);
};
byId('loop-count').onchange = event => {
    if (!current) return;
    const cfg = getLoopConfig(current.device.serial);
    cfg.count = event.target.value.trim();
    const parsed = parseLoopCount(cfg);
    if (!parsed.ok) {
        current.error = parsed.error;
    } else {
        cfg.count = String(parsed.value);
        current.error = '';
    }
    controls();
};
byId('loop-infinite').onchange = event => {
    if (!current || current.device.busy || current.action) return;
    const cfg = getLoopConfig(current.device.serial);
    cfg.infinite = Boolean(event.target.checked);
    current.error = '';
    current.info = cfg.infinite
        ? '已开启「无限循环」，点击启动后将持续循环执行已选账号队列直至手动停止'
        : `已关闭「无限循环」，将执行 ${cfg.count || 1} 轮账号队列`;
    controls();
};
byId('scan').onclick = () => act('scan');
byId('start').onclick = () => act('runs');
byId('stop').onclick = () => act('stop');

byId('tab-tasks').onclick = openTasks;
byId('tab-batch').onclick = openBatch;
byId('tab-records').onclick = () => openRecords();
setOpenRecordsHandler(runId => openRecords(runId));
byId('tab-account').onclick = () => {
    const accounts = current?.data.accounts || [];
    const targetId = accounts.find(item => item.id === lastAccountId)?.id ?? accounts[0]?.id ?? null;
    if (targetId != null) openAccount(targetId);
    else if (!navigate('account')) {
        route = parseHash();
        renderActiveView(true);
        controls();
    }
};

byId('live-run-pill').onclick = () => {
    openTasks();
    byId('log-panel')?.scrollIntoView({behavior: 'smooth', block: 'nearest'});
};

window.addEventListener('hashchange', () => {
    route = parseHash();
    if (route.accountId != null) lastAccountId = route.accountId;
    renderActiveView(true);
    controls();
});

window.addEventListener('beforeunload', event => {
    if (current?.pending) {
        event.preventDefault();
        event.returnValue = '';
    }
});

refresh();
setInterval(refresh, 5000);
