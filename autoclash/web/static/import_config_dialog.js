import {api, byId, checkbox, devicePath, element} from './api.js';
import {accountLabel, accountName} from './account_names.js';
import {
    HOME_SWITCH_DEFS, NUMBERS, RESOURCES, TASKS,
    advancedSearchSummary, armyUnitsSummary, clanGamesSummary, getField,
    magicItemSummary, normalizeClanGames,
} from './state.js';

let ctx = null;
let mode = 'template';
let sourceSerial = '';
let sourceAccounts = [];
let sourceAccountId = null;
let sourceLoading = false;
let sourceError = '';
let targetIds = new Set();
let includeSelected = false;
let includeSelectedTouched = false;
let submitting = false;
let loadSeq = 0;

function dialog() {
    return byId('import-config-dialog');
}

export function isImportConfigDialogBusy() {
    return submitting;
}

function setFeedback(text = '', tone = '') {
    const node = byId('ic-feedback');
    node.textContent = text;
    node.hidden = !text;
    node.className = `dialog-feedback${tone ? ` ${tone}` : ''}`;
}

function otherDevicesWithAccounts() {
    const currentSerial = ctx?.current()?.device.serial;
    return (ctx?.devices() || []).filter(
        device => device.serial !== currentSerial && (device.count || 0) > 0,
    );
}

function currentAccounts() {
    return ctx?.current()?.data.accounts || [];
}

function selectedSourceAccount() {
    return sourceAccounts.find(account => account.id === sourceAccountId) || null;
}

function matchedSourceByName() {
    return new Map(sourceAccounts.map(account => [account.name, account]));
}

function accountOptionLabel(account) {
    const primary = accountName(account);
    const parts = [primary];
    if (account.town_hall != null) parts.push(`${account.town_hall} 本`);
    if (account.name && primary !== account.name) parts.push(account.name);
    return parts.join(' · ');
}

function summaryRow(label, value, highlight = false) {
    const row = element('div', null, highlight ? 'is-on' : '');
    row.append(element('dt', label), element('dd', value));
    return row;
}

function renderPreview() {
    const box = byId('ic-preview');
    box.replaceChildren();

    if (sourceLoading) {
        box.append(element('p', '正在读取来源设备的账号配置…', 'muted import-preview-empty'));
        return;
    }
    if (sourceError) {
        box.append(element('p', sourceError, 'import-preview-empty error-text'));
        return;
    }
    if (!sourceAccounts.length) {
        box.append(element('p', '来源设备暂无可导入的账号配置。', 'muted import-preview-empty'));
        return;
    }

    if (mode === 'match_name') {
        const byName = matchedSourceByName();
        const accounts = currentAccounts();
        const matchedCount = accounts.filter(account => byName.has(account.name)).length;
        const msg = matchedCount
            ? `来源设备共 ${sourceAccounts.length} 个账号，当前设备中匹配到 ${matchedCount} / ${accounts.length} 个同名账号（按 Supercell ID 匹配）。`
            : `来源设备共 ${sourceAccounts.length} 个账号，当前设备没有找到同名账号；可切换到「按指定账号导入」套用模板。`;
        box.append(element('p', msg, `import-preview-empty${matchedCount ? '' : ' warn-text'}`));
        return;
    }

    const account = selectedSourceAccount();
    if (!account) {
        box.append(element('p', '请选择一个来源账号以预览配置。', 'muted import-preview-empty'));
        return;
    }

    const enabledTasks = Object.entries(TASKS)
        .filter(([key]) => getField(account, key))
        .map(([, label]) => label);
    const {home} = account;
    const resText = RESOURCES
        .map(key => `${NUMBERS[key].label.replace('最低', '')} ${home[key] != null ? home[key].toLocaleString('zh-CN') : '不限'}`)
        .join(' / ');
    const switches = HOME_SWITCH_DEFS
        .filter(({key}) => home[key])
        .map(({label}) => label);
    const cg = normalizeClanGames(home.clan_games);

    const dl = element('dl', null, 'import-preview-list');
    dl.append(
        summaryRow('开启任务', enabledTasks.length ? enabledTasks.join('、') : '未开启', enabledTasks.length > 0),
        summaryRow('魔法物品', `出售：${magicItemSummary('sell', account.sell_items)}；购买：${magicItemSummary('buy', account.buy_items)}`),
        summaryRow(
            '都城 / 满仓',
            `捐币 ${account.capital_donate_threshold == null ? '不捐献' : account.capital_donate_threshold.toLocaleString('zh-CN')} · 满仓跳过 ${account.skip_storage_ratio == null ? '关闭' : `${account.skip_storage_ratio}%`}`,
        ),
        summaryRow(
            '家乡策略',
            `${home.ranked_enabled ? `排位 ${home.restart_after_deploy ? 1 : (home.ranked_battles ?? 1)} 场` : '排位关'} · ${home.regular_enabled !== false ? `普通 ${home.restart_after_deploy ? 1 : home.battles} 场 · 换人 ${home.max_skips} 次 · ${resText}` : '普通关'}`,
        ),
        summaryRow(
            '高级条件',
            advancedSearchSummary(home.advanced_search, {forDetails: true}),
            Boolean(home.advanced_search?.enabled),
        ),
        summaryRow(
            '流派与出兵',
            armyUnitsSummary(home.deploy_units, home.army_styles),
        ),
        summaryRow(
            '部落竞赛',
            clanGamesSummary(cg, {forDetails: true}),
            cg.enabled,
        ),
        summaryRow(
            '城墙与开关',
            `${home.wall_threshold == null ? '不升墙' : `升墙 ≥ ${home.wall_threshold}%（消耗 ${home.wall_spend_percent}%）`} · ${switches.length ? switches.join('、') : '无附加开关'}`,
        ),
    );
    box.append(dl);
}

function renderSourceAccounts() {
    const select = byId('ic-source-account');
    select.replaceChildren();
    for (const account of sourceAccounts) {
        select.add(new Option(accountOptionLabel(account), String(account.id)));
    }
    if (sourceAccounts.length) {
        if (!sourceAccounts.some(account => account.id === sourceAccountId)) {
            sourceAccountId = sourceAccounts[0].id;
        }
        select.value = String(sourceAccountId);
    } else {
        sourceAccountId = null;
    }
}

function renderTargets() {
    const list = byId('ic-targets');
    list.replaceChildren();
    const accounts = currentAccounts();
    const byName = matchedSourceByName();

    for (const account of accounts) {
        const matched = mode !== 'match_name' || byName.has(account.name);
        if (!matched && targetIds.has(account.id)) targetIds.delete(account.id);

        const item = element('label', null, `target-item${matched ? '' : ' is-unmatched'}`);
        const input = checkbox(`选择导入目标 ${accountName(account)}`, targetIds.has(account.id), value => {
            if (value) targetIds.add(account.id);
            else targetIds.delete(account.id);
            syncControls();
        });
        input.disabled = submitting || !matched;

        item.append(input, accountLabel(account.name, account.village, 'target-name'));
        if (mode === 'match_name' && !sourceLoading && !sourceError) {
            item.append(element('span', matched ? '同名' : '无同名', `import-match-tag${matched ? ' ok' : ''}`));
        }
        list.append(item);
    }
}

function selectableAccounts() {
    const accounts = currentAccounts();
    if (mode !== 'match_name') return accounts;
    const byName = matchedSourceByName();
    return accounts.filter(account => byName.has(account.name));
}

function syncControls() {
    const view = ctx?.current();
    const devices = otherDevicesWithAccounts();
    const hasSources = devices.length > 0;
    const selectable = selectableAccounts();
    const selectableIds = new Set(selectable.map(account => account.id));
    for (const id of [...targetIds]) {
        if (!selectableIds.has(id)) targetIds.delete(id);
    }
    const count = targetIds.size;
    const total = selectable.length;
    const pendingWrites = (view?.pending ?? 0) > 0;
    const locked = submitting || pendingWrites || Boolean(view?.fault);

    byId('ic-empty').hidden = hasSources;
    byId('import-config-form').hidden = !hasSources;
    byId('ic-source-account-row').hidden = mode !== 'template';

    for (const btn of byId('ic-mode').querySelectorAll('.seg-btn')) {
        btn.setAttribute('aria-pressed', String(btn.dataset.mode === mode));
        btn.disabled = submitting;
    }

    byId('ic-source-device').disabled = submitting || !hasSources;
    byId('ic-source-account').disabled = submitting || sourceLoading || !sourceAccounts.length;
    byId('ic-include-selected').checked = includeSelected;
    byId('ic-include-selected').disabled = submitting;

    byId('ic-target-count').textContent = mode === 'match_name'
        ? `已选 ${count} / ${total} 个可匹配账号`
        : `${count} / ${total}`;
    byId('ic-sel-all').disabled = submitting || !total;
    byId('ic-sel-all').textContent = total && count === total ? '取消全选' : '全选';
    byId('ic-sel-invert').disabled = submitting || !total;

    const readySource = !sourceLoading && !sourceError && sourceAccounts.length > 0
        && (mode === 'match_name' || Boolean(selectedSourceAccount()));

    const toBatch = byId('ic-to-batch');
    toBatch.hidden = mode !== 'template';
    toBatch.disabled = locked || !readySource || !count;

    const applyBtn = byId('ic-apply');
    applyBtn.disabled = locked || !readySource || !count;
    if (submitting) {
        applyBtn.textContent = '正在导入…';
    } else if (mode === 'match_name') {
        applyBtn.textContent = count ? `导入 ${count} 个同名账号配置` : '导入同名账号配置';
    } else {
        applyBtn.textContent = count ? `应用到 ${count} 个账号` : '应用到已选账号';
    }
    byId('ic-cancel').disabled = submitting;
    byId('ic-close').disabled = submitting;
}

async function loadSourceAccounts(serial) {
    const seq = ++loadSeq;
    sourceSerial = serial;
    sourceAccounts = [];
    sourceAccountId = null;
    sourceLoading = Boolean(serial);
    sourceError = '';
    renderSourceAccounts();
    renderPreview();
    renderTargets();
    syncControls();
    if (!serial) return;

    try {
        const result = await api(`${devicePath(serial)}/accounts`);
        if (seq !== loadSeq) return;
        sourceAccounts = result.accounts || [];
        sourceAccountId = sourceAccounts[0]?.id ?? null;
        if (mode === 'match_name') {
            const byName = matchedSourceByName();
            targetIds = new Set(
                currentAccounts()
                    .filter(account => byName.has(account.name))
                    .map(account => account.id),
            );
        }
    } catch (error) {
        if (seq !== loadSeq) return;
        sourceError = error.message;
    } finally {
        if (seq !== loadSeq) return;
        sourceLoading = false;
        renderSourceAccounts();
        renderPreview();
        renderTargets();
        syncControls();
    }
}

function setMode(nextMode) {
    if (mode === nextMode || submitting) return;
    mode = nextMode;
    setFeedback('');
    if (!includeSelectedTouched) {
        includeSelected = mode === 'match_name';
    }
    if (mode === 'match_name') {
        const byName = matchedSourceByName();
        targetIds = new Set(
            currentAccounts()
                .filter(account => byName.has(account.name))
                .map(account => account.id),
        );
    } else if (!targetIds.size) {
        const accounts = currentAccounts();
        const selected = accounts.filter(account => account.selected);
        targetIds = new Set((selected.length ? selected : accounts).map(account => account.id));
    }
    renderPreview();
    renderTargets();
    syncControls();
}

async function submitImport(event) {
    event.preventDefault();
    const view = ctx?.current();
    if (!view || submitting || view.fault || view.pending > 0) return;
    const ids = [...targetIds];
    if (!ids.length) {
        setFeedback('请至少选择一个目标账号', 'error');
        return;
    }
    if (mode === 'template' && !selectedSourceAccount()) {
        setFeedback('请选择来源账号', 'error');
        return;
    }

    submitting = true;
    ctx.bump();
    setFeedback('');
    renderTargets();
    syncControls();
    ctx.refreshUi();
    try {
        const payload = {
            config_version: view.data.config_version ?? 0,
            source_serial: sourceSerial,
            mode,
            source_account_id: mode === 'template' ? sourceAccountId : null,
            target_account_ids: ids,
            include_selected: includeSelected,
        };
        const result = await api(`${view.path}/accounts/import-config`, 'POST', payload);
        dialog().close();
        ctx.afterImport(view, result);
    } catch (error) {
        setFeedback(error.message, 'error');
    } finally {
        submitting = false;
        ctx.bump();
        if (dialog().open) {
            renderTargets();
            syncControls();
        }
        ctx.refreshUi();
    }
}

export function openImportConfigDialog({targetIds: preferredTargetIds = null} = {}) {
    const view = ctx?.current();
    const accounts = view?.data.accounts || [];
    if (!view || !accounts.length || view.loading || view.action || view.fault) return;

    mode = 'template';
    includeSelected = false;
    includeSelectedTouched = false;
    setFeedback('');

    const validIds = new Set(accounts.map(account => account.id));
    const preferred = (preferredTargetIds || []).filter(id => validIds.has(id));
    if (preferred.length) {
        targetIds = new Set(preferred);
    } else {
        const selected = accounts.filter(account => account.selected);
        targetIds = new Set((selected.length ? selected : accounts).map(account => account.id));
    }

    const devices = otherDevicesWithAccounts();
    const deviceSelect = byId('ic-source-device');
    deviceSelect.replaceChildren();
    for (const device of devices) {
        const label = `${device.model || 'Android 设备'} · ${device.serial} (${device.count} 个账号)`;
        deviceSelect.add(new Option(label, device.serial));
    }

    const nextSource = devices.some(device => device.serial === sourceSerial)
        ? sourceSerial
        : (devices[0]?.serial || '');
    if (nextSource) deviceSelect.value = nextSource;

    if (!dialog().open) dialog().showModal();
    loadSourceAccounts(nextSource);
}

export function closeImportConfigDialog() {
    if (dialog()?.open) dialog().close();
}

export function syncImportConfigDialog() {
    if (dialog()?.open) syncControls();
}

export function initImportConfigDialog(context) {
    ctx = context;
    const dlg = dialog();

    byId('ic-close').onclick = () => { if (!submitting) dlg.close(); };
    byId('ic-cancel').onclick = () => { if (!submitting) dlg.close(); };
    dlg.onclick = event => {
        if (event.target === dlg && !submitting) dlg.close();
    };

    for (const btn of byId('ic-mode').querySelectorAll('.seg-btn')) {
        btn.onclick = () => setMode(btn.dataset.mode);
    }

    byId('ic-source-device').onchange = event => {
        setFeedback('');
        loadSourceAccounts(event.target.value);
    };

    byId('ic-source-account').onchange = event => {
        sourceAccountId = Number(event.target.value) || null;
        setFeedback('');
        renderPreview();
        syncControls();
    };

    byId('ic-include-selected').onchange = event => {
        includeSelected = event.target.checked;
        includeSelectedTouched = true;
    };

    byId('ic-sel-all').onclick = () => {
        const selectable = selectableAccounts();
        const allChecked = selectable.length > 0 && selectable.every(account => targetIds.has(account.id));
        if (allChecked) targetIds.clear();
        else targetIds = new Set(selectable.map(account => account.id));
        renderTargets();
        syncControls();
    };

    byId('ic-sel-invert').onclick = () => {
        const selectable = selectableAccounts();
        const next = new Set();
        for (const account of selectable) {
            if (!targetIds.has(account.id)) next.add(account.id);
        }
        targetIds = next;
        renderTargets();
        syncControls();
    };

    byId('ic-to-batch').onclick = () => {
        const account = selectedSourceAccount();
        if (!account || !targetIds.size || submitting) return;
        const ids = [...targetIds];
        dlg.close();
        ctx.onLoadToBatch(account, ids);
    };

    byId('import-config-form').onsubmit = submitImport;
}
