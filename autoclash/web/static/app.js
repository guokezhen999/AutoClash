import {ICONS, api, byId, devicePath, element} from './api.js';
import {accountName, accountSubtitle, initAccountNames} from './account_names.js';
import {firstIssue, formatResolution, runKindLabel, navigate, parseHash, setClanGamesCatalog, setMagicItemCatalog} from './state.js';
import {DEFAULT_SPECIAL_MODE, renderSpecialView, resolveSpecialMode} from './special_view.js';
import {renderConfigView, syncConfigControls} from './config_view.js';
import {renderClanGamesView} from './clan_games_view.js';
import {initLaunchBar, launchParams, syncLaunchBar, syncLaunchLive} from './launch_bar.js';
import {hideDrawer, initDrawer} from './drawer.js';
import {renderAccountDrawer} from './account_view.js';
import {
    applyBatchClanGamesDraft, getBatchClanGamesDraft, markPreserveBatchDraft,
    prefillBatchFromAccount, prefillBatchFromExternal, renderBatchDrawer,
} from './batch_view.js';
import {initRunView, liveSummary, renderRunView, watch} from './run_view.js';
import {renderHistoryView} from './history_view.js';
import {renderStatisticsRows, showStatistics} from './statistics_view.js';
import {
    closeDeviceDialog, initDeviceDialog, isDeviceBusyAction,
    openDeviceDialog, syncDeviceDialog,
} from './device_dialog.js';
import {
    closeAccountsDialog, initAccountsDialog, isAccountsDialogBusy, openAccountsDialog,
} from './accounts_dialog.js';
import {
    closeImportConfigDialog, initImportConfigDialog, isImportConfigDialogBusy,
    openImportConfigDialog, syncImportConfigDialog,
} from './import_config_dialog.js';

const STATE_LABELS = {
    device: '空闲',
    unauthorized: '未授权',
    offline: '离线',
    disconnected: '已断开',
};

let devices = [];
let current = null;
let refreshing = false;
let connecting = false;
let discoveryError = '';
let revision = 0;

let route = parseHash();
let lastAccountId = route.accountId;
let lastSpecialMode = route.specialMode || DEFAULT_SPECIAL_MODE;
let renderedStateKey = '';

function deviceStateLabel(device) {
    return device.busy ? '运行中' : STATE_LABELS[device.state] || '不可用';
}

function deviceTone(device) {
    return device.busy ? 'busy' : device.state === 'device' ? 'online' : '';
}

function isOnline(device) {
    return device.state === 'device' && !discoveryError;
}

function setConnectFeedback(message, cls = '') {
    const node = byId('connect-feedback');
    node.textContent = message;
    node.className = `connect-feedback ${cls}`.trim();
    node.hidden = !message;
}

function syncListedDevice(serial, patch) {
    const item = devices.find(d => d.serial === serial);
    if (item) Object.assign(item, patch);
}

function progressLabel(summary) {
    if (!summary) return '运行中';
    if (summary.kind === 'scan') return '检测账号中';
    return `${runKindLabel(summary.kind)} · ${summary.finished}/${summary.total}`;
}

function syncDeviceHeader(live) {
    if (!current) return;
    const {device, data} = current;
    const status = byId('device-status');
    const running = live?.status === 'running' ? live : device.busy ? device.summary : null;
    byId('device-name').textContent = device.model || 'Android 设备';
    byId('device-serial').textContent = device.serial;
    byId('device-meta').textContent = [`${data.accounts.length} 个账号`, formatResolution(device)]
        .filter(Boolean).join(' · ');
    status.className = `badge ${deviceTone(device)}`;
    status.textContent = running ? progressLabel(running) : deviceStateLabel(device);
    byId('device-options').disabled = current.loading || current.action;
}

function syncNavLive(live) {
    syncDeviceHeader(live);
    const pill = byId('nav-live');
    const text = byId('nav-live-text');
    const busy = live?.status === 'running' || Boolean(current?.device.busy);
    pill.hidden = !busy;
    if (busy) {
        if (live?.status === 'running') {
            text.textContent = live.kind === 'scan' ? '检测中' : `${live.finished}/${live.total}`;
        } else {
            text.textContent = '运行中';
        }
    }
    syncLaunchLive(live);
}

function initSidebarToggle() {
    const key = 'autoclash:sidebarCollapsed';
    const button = byId('sidebar-toggle');
    const content = byId('sidebar-content');
    const setCollapsed = collapsed => {
        byId('device-layout').classList.toggle('sidebar-collapsed', collapsed);
        content.hidden = collapsed;
        button.setAttribute('aria-expanded', String(!collapsed));
        button.title = collapsed ? '展开 ADB 设备栏' : '收起 ADB 设备栏';
        button.setAttribute('aria-label', button.title);
    };
    try {
        setCollapsed(localStorage.getItem(key) === 'true');
    } catch {}
    button.onclick = () => {
        setCollapsed(!content.hidden);
        try {
            localStorage.setItem(key, String(content.hidden));
        } catch {}
    };
}

function sidebar() {
    byId('count').textContent = devices.length;
    const nav = byId('devices');
    nav.replaceChildren();

    for (const device of devices) {
        const selected = current?.device.serial === device.serial;
        const card = element('div', null, `device-card ${deviceTone(device)}${selected ? ' is-active' : ''}`.trim());

        const btn = element('button', null, 'device-btn');
        btn.type = 'button';
        btn.setAttribute('aria-current', String(selected));
        btn.append(
            element('span', device.model || 'Android 设备', 'dev-name'),
            element('code', device.serial),
        );
        const subtitle = element('small', device.busy
            ? progressLabel(device.summary)
            : `${deviceStateLabel(device)} · ${device.count} 个账号`);
        subtitle.prepend(element('i'));
        btn.append(subtitle);
        if (device.summary?.issues) {
            btn.append(element('span', `${device.summary.issues} 个账号异常`, 'device-warning'));
        } else if (!device.busy && ['failed', 'interrupted', 'partial'].includes(device.last_status)) {
            btn.append(element('span', '上次运行异常', 'device-warning'));
        }
        btn.onclick = () => {
            if (selected) return;
            if (route.page === 'clan-games' || route.drawer) openConfig();
            if (route.page === 'history' && route.runId) openHistory();
            select(device);
        };
        card.append(btn);

        if (selected) {
            const gear = element('button', null, 'device-gear');
            gear.type = 'button';
            gear.title = '设备设置';
            gear.setAttribute('aria-label', `打开 ${device.model || device.serial} 的设备设置`);
            gear.innerHTML = ICONS.gear;
            gear.onclick = openDeviceDialog;
            card.append(gear);
        }
        nav.append(card);
    }
}

function viewMeta() {
    const {device, data, fault, loading, action} = current;
    const online = isOnline(device);
    const hasAccounts = data.accounts.length > 0;
    const busyUi = loading || action || isDeviceBusyAction() || isAccountsDialogBusy() || isImportConfigDialogBusy();
    const unavailable = !online || busyUi || Boolean(fault);
    const locked = unavailable || device.busy;
    const editLocked = busyUi || Boolean(fault) || !hasAccounts;
    const emptyMessage = loading
        ? '正在读取账号…'
        : device.busy
            ? '正在检测账号，可前往「当前运行」查看进度…'
            : data.scan_state === 'done' || data.scan_state === 'partial'
                ? '没有识别到账号，请检查游戏界面后重新检测，或点击「编辑账号」手动添加。'
                : '当前设备暂无账号，点击右上角「检测账号」、「编辑账号」手动添加，或打开左侧设备 ⚙ 迁移配置。';
    return {online, hasAccounts, busyUi, locked, editLocked, emptyMessage};
}

function go(nextRoute, replace = false) {
    if (!navigate(nextRoute, replace)) {
        route = parseHash();
        renderActiveView(true);
        controls();
    }
}

function openAccount(accountId) {
    lastAccountId = accountId;
    go({page: 'config', drawer: 'account', accountId});
}

function openBatch() {
    go({page: 'config', drawer: 'batch'});
}

function openClanGamesAccount(accountId) {
    lastAccountId = accountId;
    go({page: 'clan-games', clanGamesScope: 'account', accountId});
}

function openClanGamesBatch() {
    go({page: 'clan-games', clanGamesScope: 'batch'});
}

function openConfig() {
    go({page: 'config'});
}

function openRun() {
    go({page: 'run'});
}

function openHistory(runId = null) {
    go({page: 'history', runId});
}

function renderActiveView(force = false) {
    const activePage = route.page;
    if (activePage !== 'config' || route.drawer || !current?.data.accounts.length) {
        byId('config-details').close();
    }
    const navPage = activePage === 'clan-games' ? 'config' : activePage;
    for (const link of document.querySelectorAll('.nav-link')) {
        const active = link.dataset.page === 'workbench' ? navPage !== 'statistics' : link.dataset.page === navPage;
        if (active) link.setAttribute('aria-current', 'page');
        else link.removeAttribute('aria-current');
    }
    if (activePage !== 'statistics') {
        const page = ['config', 'run', 'special', 'history'].includes(activePage) ? activePage : 'config';
        document.querySelector('[data-page="workbench"]').href = `#/${page}`;
    }
    showStatistics(activePage === 'statistics');
    if (activePage === 'statistics') {
        hideDrawer();
        return;
    }
    if (!current) return;
    const accounts = current.data.accounts;
    const {editLocked, locked} = viewMeta();
    byId('view-config').hidden = activePage !== 'config';
    byId('view-clan-games').hidden = activePage !== 'clan-games';
    byId('view-special').hidden = activePage !== 'special';
    byId('view-run').hidden = activePage !== 'run';
    byId('view-history').hidden = activePage !== 'history';

    const specialLocked = locked || !accounts.length || current.pending > 0;
    const specialMode = resolveSpecialMode(route.specialMode || lastSpecialMode).id;
    const drawerKind = activePage === 'config' ? route.drawer : null;
    if (!drawerKind || !accounts.length) hideDrawer();

    const stateKey = [
        current.device.serial,
        activePage,
        activePage === 'clan-games' ? (route.clanGamesScope || '') : '',
        activePage === 'special' ? specialMode : '',
        drawerKind || '',
        route.accountId ?? '',
        editLocked,
        activePage === 'special' && specialLocked,
        activePage === 'special' && Boolean(current.device.busy),
        activePage === 'special' && current.action,
        accounts.length,
    ].join(':');

    if (!force && stateKey === renderedStateKey) {
        if (activePage === 'config') syncConfigControls(accounts, editLocked);
        return;
    }
    renderedStateKey = stateKey;

    if (activePage === 'config') {
        renderConfigView(accounts, {
            locked: editLocked,
            onSaveBatch: saveBatch,
            onOpenAccount: openAccount,
            onOpenImportConfig: () => openImportConfigDialog(),
            onOpenBatch: openBatch,
        });
        if (drawerKind === 'account' && accounts.length) {
            const resolved = renderAccountDrawer(accounts, route.accountId ?? lastAccountId, {
                locked: editLocked,
                onSaveBatch: saveBatch,
                onSelectAccount: openAccount,
                onOpenClanGames: openClanGamesAccount,
                onImportToAccount: account => openImportConfigDialog({targetIds: [account.id]}),
                onCopyToBatch: account => {
                    prefillBatchFromAccount(account);
                    openBatch();
                },
            });
            if (resolved) {
                lastAccountId = resolved.id;
                if (route.accountId !== resolved.id) {
                    navigate({page: 'config', drawer: 'account', accountId: resolved.id}, true);
                    route = parseHash();
                }
            }
        } else if (drawerKind === 'batch' && accounts.length) {
            renderBatchDrawer(accounts, {
                locked: editLocked,
                onSaveBatch: saveBatch,
                onOpenClanGames: openClanGamesBatch,
            });
        }
    } else if (activePage === 'clan-games') {
        if (!accounts.length) {
            openConfig();
            return;
        }
        if (route.clanGamesScope === 'batch') {
            renderClanGamesView({
                scopeLabel: '批量编辑草稿',
                subtitle: '确认后返回批量编辑抽屉，再点击「应用到已选账号」统一保存。',
                backLabel: '返回批量编辑',
                submitLabel: '确定并返回',
                value: getBatchClanGamesDraft(accounts),
                locked: editLocked,
                onSave: next => {
                    applyBatchClanGamesDraft(next);
                    openBatch();
                },
                onBack: () => {
                    markPreserveBatchDraft();
                    openBatch();
                },
            });
        } else {
            const account = accounts.find(item => item.id === (route.accountId ?? lastAccountId)) || accounts[0];
            lastAccountId = account.id;
            if (route.accountId !== account.id) {
                navigate({page: 'clan-games', clanGamesScope: 'account', accountId: account.id}, true);
                route = parseHash();
            }
            renderClanGamesView({
                scopeLabel: accountName(account),
                subtitle: accountSubtitle(account) || '配置该账号在家乡进攻时的部落竞赛策略与接收任务。',
                backLabel: '返回账号设置',
                submitLabel: '保存并返回',
                value: account.home.clan_games,
                locked: editLocked,
                onSave: next => {
                    saveBatch([{targets: [account], changes: {home: {clan_games: next}}}], false, {
                        info: `已保存 ${accountName(account)} 的部落竞赛配置。`,
                    });
                    openAccount(account.id);
                },
                onBack: () => openAccount(account.id),
            });
        }
    } else if (activePage === 'special') {
        lastSpecialMode = specialMode;
        if (route.specialMode !== specialMode) {
            navigate({page: 'special', specialMode}, true);
            route = parseHash();
        }
        if (accounts.length && !current.specialIds) {
            current.specialIds = new Set(accounts.filter(account => account.selected).map(account => account.id));
        }
        renderSpecialView({
            accounts,
            device: current.device,
            mode: specialMode,
            locked: specialLocked,
            busy: Boolean(current.device.busy),
            action: Boolean(current.action),
            live: liveSummary(),
            cwlIds: current.specialIds || new Set(),
            onSelectMode: nextMode => {
                lastSpecialMode = nextMode;
                go({page: 'special', specialMode: nextMode});
            },
            onLaunch: (endpoint, payload) => act(endpoint, payload),
            onStop: () => act('stop'),
        });
    } else if (activePage === 'run') {
        renderRunView(current.action);
    } else if (activePage === 'history') {
        renderHistoryView(current.device, route.runId, {
            onSelectRun: runId => {
                // 历史页已同步详情，更新地址时无需在下一轮设备刷新中重载。
                if (route.page === 'history' && route.runId !== runId) {
                    navigate({page: 'history', runId}, true);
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
    if (!current) {
        byId('config-details').close();
        syncNavLive(null);
        return;
    }
    const {device, data, pending, fault, action, error, info} = current;
    const {online, hasAccounts, busyUi, locked, emptyMessage} = viewMeta();
    const accounts = data.accounts;
    const count = accounts.filter(account => account.selected).length;
    const problem = firstIssue(accounts);

    byId('config-next').hidden = !device.busy;
    byId('scan').disabled = locked || pending > 0;
    byId('open-accounts-editor').disabled = Boolean(device.busy) || busyUi || pending > 0;
    byId('config-table').hidden = !accounts.length;
    byId('account-empty').hidden = Boolean(accounts.length);
    byId('account-empty').textContent = emptyMessage;

    const saved = byId('saved');
    saved.textContent = fault
        ? '保存失败'
        : pending
            ? '正在保存…'
            : hasAccounts
                ? '✓ 已自动保存'
                : '';
    saved.className = fault ? 'error' : 'ok';

    const live = liveSummary();
    syncLaunchBar({device, locked, busyUi, hasAccounts, pending, count, problem, action, live});
    syncNavLive(live);
    syncDeviceDialog();
    syncImportConfigDialog();

    renderActiveView(false);

    let hint = '';
    if (!online) {
        hint = discoveryError || (device.state === 'unauthorized'
            ? '请在设备上允许 USB 调试（当前仍可修改配置）。'
            : '设备未连接，当前仍可修改配置，连接 ADB 后即可启动任务。');
    } else if (data.scan_state === 'partial') {
        hint = '账号列表可能不完整，仅显示本次成功识别的账号。';
    }

    const activeProblem = route.page === 'config' && hasAccounts && !device.busy ? problem : null;
    const message = [fault || error || info, hint, activeProblem?.message].filter(Boolean).join(' ');
    const notice = byId('notice');
    byId('notice-text').textContent = message;
    notice.hidden = !message;
    notice.className = `notice-bar${(fault || error) ? ' error' : (!hint && !activeProblem && info ? ' ok' : '')}`;

    const noticeAction = byId('notice-action');
    const viewingProblem = route.page === 'config' && route.drawer === 'account'
        && route.accountId === activeProblem?.account.id;
    if (activeProblem && !viewingProblem) {
        noticeAction.textContent = `设置 ${accountName(activeProblem.account)} →`;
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
        const {home, sell_items: sellItems, buy_items: buyItems, ...other} = changes;
        for (const account of targets) {
            Object.assign(account, other);
            if (Array.isArray(sellItems)) account.sell_items = [...sellItems];
            if (Array.isArray(buyItems)) account.buy_items = [...buyItems];
            if (home) Object.assign(account.home, home);
        }
    }

    view.pending += validOps.length;
    view.error = '';
    view.info = options.info || '';

    if (redraw) renderActiveView(true);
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
    closeDeviceDialog();
    closeAccountsDialog();
    closeImportConfigDialog();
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
    sidebar();
    controls();
    observe(view);
    try {
        view.data = await api(`${view.path}/accounts`);
        if (current !== view) return;
        setMagicItemCatalog(view.data.magic_items);
        setClanGamesCatalog(view.data.clan_games_tasks);
        renderActiveView(true);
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
            closeDeviceDialog();
            closeAccountsDialog();
            closeImportConfigDialog();
            hideDrawer();
            watch(null);
            byId('workspace').hidden = true;
            byId('empty').hidden = false;
        } else if (!device) {
            await select(devices.find(item => item.state === 'device') || devices[0]);
        } else if (!current.action && !current.pending && !current.loading) {
            const previous = current.device;
            const runChanged = previous.run_id !== device.run_id || previous.busy !== device.busy;
            const configChanged = current.data.config_version !== device.config_version
                || current.data.scan_state !== device.scan_state;
            // 仅运行状态变化时保留配置页、部落竞赛配置页与特殊功能页正在输入的内容和草稿。
            if ((!current.fault && configChanged) || (runChanged && !['config', 'clan-games', 'special'].includes(route.page))) {
                await select(device);
            } else {
                current.device = device;
                if (runChanged) observe(current);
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
        const target = devices.find(item => item.serial === result.serial)
            || devices.find(item => item.state === 'device') || devices[0];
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

async function act(kind, payload) {
    const view = current;
    if (!view || view.action) return;
    if (kind !== 'stop' && (view.device.busy || view.pending)) return;
    view.action = true;
    view.error = '';
    view.info = '';
    revision++;
    controls();
    try {
        if (kind === 'stop') {
            await api(`/runs/${view.device.run_id}/stop`, 'POST');
        } else {
            let body;
            if (kind === 'runs') {
                const params = launchParams(view.device.serial);
                if (!params.ok) {
                    view.error = params.error;
                    return;
                }
                body = {
                    scan_id: view.data.scan_id,
                    config_version: view.data.config_version,
                    loop_count: params.loop_count,
                };
            } else if (payload && typeof payload === 'object') {
                body = {
                    scan_id: view.data.scan_id,
                    config_version: view.data.config_version,
                    ...payload,
                };
            }
            const result = await api(`${view.path}/${kind}`, 'POST', body);
            view.device.run_id = result.run_id;
            view.device.busy = true;
            if (current === view) observe(view);
            openRun();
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

// Initialize modules
initSidebarToggle();
initAccountNames(() => {
    if (['config', 'clan-games', 'special'].includes(route.page)) renderActiveView(true);
    if (route.page === 'statistics') renderStatisticsRows();
    controls();
});

initDrawer(() => {
    if (route.page === 'config' && route.drawer) openConfig();
    else hideDrawer();
});

initLaunchBar({
    current: () => current,
    bump: () => { revision++; },
    syncListedDevice,
    refreshUi: () => { sidebar(); controls(); },
    act,
});

initRunView({
    onLiveChange: syncNavLive,
    onStop: () => act('stop'),
    onGoConfig: openConfig,
    onOpenHistory: openHistory,
});

initAccountsDialog({
    current: () => current,
    bump: () => { revision++; },
    refreshUi: () => { sidebar(); controls(); },
    afterSave: (view, result) => {
        if (current !== view) return;
        view.data = result;
        view.specialIds = null;
        view.fault = '';
        view.error = '';
        view.info = `已保存账号列表，共 ${result.accounts.length} 个账号。`;
        syncListedDevice(view.device.serial, {
            config_version: result.config_version,
            scan_state: result.scan_state,
            count: result.accounts.length,
        });
        if (route.drawer === 'account' && !result.accounts.some(item => item.id === route.accountId)) {
            openConfig();
        }
        renderActiveView(true);
        sidebar();
        controls();
    },
});

byId('open-accounts-editor').onclick = () => openAccountsDialog();

initImportConfigDialog({
    current: () => current,
    devices: () => devices,
    bump: () => { revision++; },
    refreshUi: () => { sidebar(); controls(); },
    onLoadToBatch: (sourceAccount, targetIds) => {
        prefillBatchFromExternal(sourceAccount, targetIds);
        openBatch();
    },
    afterImport: (view, result) => {
        if (current !== view) return;
        view.data = result;
        view.fault = '';
        view.error = '';
        view.info = result.mode === 'template'
            ? `已从 ${result.source_serial} 的「${result.source_account_name}」导入配置，应用到 ${result.updated} 个账号。`
            : `已从 ${result.source_serial} 按同名匹配导入 ${result.updated} 个账号配置。`;
        syncListedDevice(view.device.serial, {
            config_version: result.config_version,
            scan_state: result.scan_state,
            count: result.accounts.length,
        });
        renderActiveView(true);
        sidebar();
        controls();
    },
});

initDeviceDialog({
    current: () => current,
    devices: () => devices,
    isOnline,
    isConnecting: () => connecting,
    deviceStateLabel,
    deviceTone,
    bump: () => { revision++; },
    syncListedDevice,
    refreshUi: () => { sidebar(); controls(); },
    reconnect: serial => connect(serial),
    afterMigrate: async (result, sourceSerial, targetSerial) => {
        if (result.devices) {
            devices = result.devices;
            discoveryError = '';
        }
        const target = devices.find(item => item.serial === targetSerial);
        const summary = `已从 ${sourceSerial} 迁移 ${result.total} 个账号配置到 ${targetSerial}（已更新当前列表中的 ${result.matched} 个账号）。`;
        setConnectFeedback(`已迁移 ${result.total} 个账号配置`, 'ok');
        if (target) await select(target, summary);
    },
    afterRemove: async (result, serial) => {
        if (result.devices) {
            devices = result.devices;
            discoveryError = '';
        } else {
            devices = devices.filter(item => item.serial !== serial);
        }
        const reappeared = devices.find(item => item.serial === serial);
        if (reappeared) {
            setConnectFeedback(`已清除 ${serial} 的配置记录（设备仍在线）`, 'ok');
            await select(reappeared);
        } else if (devices.length) {
            setConnectFeedback(`已删除设备 ${serial}`, 'ok');
            await select(devices.find(item => item.state === 'device') || devices[0]);
        } else {
            current = null;
            hideDrawer();
            watch(null);
            byId('workspace').hidden = true;
            byId('empty').hidden = false;
            setConnectFeedback(`已删除设备 ${serial}`, 'ok');
        }
        byId('discovery').textContent = discoveryError || (!devices.length ? '未发现 ADB 设备' : '');
    },
});

// Event bindings
byId('device-options').onclick = openDeviceDialog;
byId('refresh').onclick = refresh;
byId('retry').onclick = refresh;
byId('connect').onsubmit = event => {
    event.preventDefault();
    connect(byId('address').value, true);
};
byId('scan').onclick = () => act('scan');

window.addEventListener('hashchange', () => {
    const prevPage = route.page;
    route = parseHash();
    navigate(route, true);
    if (route.accountId != null) lastAccountId = route.accountId;
    if (route.specialMode) lastSpecialMode = route.specialMode;
    if (route.page !== prevPage) window.scrollTo(0, 0);
    renderActiveView(true);
    controls();
});

window.addEventListener('beforeunload', event => {
    if (current?.pending) {
        event.preventDefault();
        event.returnValue = '';
    }
});

// Normalize legacy hash URLs on load
navigate(route, true);
renderActiveView();
refresh();
setInterval(refresh, 5000);
