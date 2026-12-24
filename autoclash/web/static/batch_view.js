import {byId, checkbox, element} from './api.js';
import {accountLabel, accountName} from './account_names.js';
import {setDrawerHeader, showDrawer} from './drawer.js';
import {renderSettings, settingsValues} from './settings_form.js';
import {
    ACCOUNT_THRESHOLDS, HOME_SWITCH_DEFS, MAX_INT, NUMBERS,
    advancedSearchIssue, clanGamesIssue, normalizeAdvancedSearch, normalizeClanGames,
} from './state.js';

let draft = null;
let copySourceId = null;
let externalSourceAccount = null;
let externalTargetIds = null;
let preserveDraft = false;
let targetIds = new Set();
let latestAccounts = [];
let latestContext = null;
let initialized = false;

export function prefillBatchFromAccount(account) {
    copySourceId = account.id;
    externalSourceAccount = null;
    externalTargetIds = null;
    preserveDraft = false;
}

export function prefillBatchFromExternal(account, preferredTargetIds = null) {
    copySourceId = null;
    externalSourceAccount = account;
    externalTargetIds = preferredTargetIds ? [...preferredTargetIds] : null;
    preserveDraft = false;
}

export function getBatchClanGamesDraft(accounts) {
    if (!draft && accounts?.length) {
        draft = settingsValues(accounts[0]);
    }
    return normalizeClanGames(draft?.clan_games);
}

export function applyBatchClanGamesDraft(next) {
    if (draft) {
        draft.clan_games = normalizeClanGames(next);
    }
    preserveDraft = true;
}

export function markPreserveBatchDraft() {
    if (draft) preserveDraft = true;
}

function buildPayload() {
    const {selected, sell, buy, capital, home: enabled} = draft.switches;
    const home = {enabled};
    const changes = {
        selected, sell, buy, capital, home,
        sell_items: [...(draft.sell_items || [])],
        buy_items: [...(draft.buy_items || [])],
    };
    for (const {key} of HOME_SWITCH_DEFS) home[key] = draft.switches[key];
    for (const [key, meta] of Object.entries(NUMBERS)) {
        const target = ACCOUNT_THRESHOLDS.includes(key) ? changes : home;
        const value = draft.numbers[key];
        if (value === '' && !meta.required) {
            target[key] = null;
            continue;
        }
        const parsed = Number(value);
        const max = meta.max ?? MAX_INT;
        if (value === '' || !Number.isInteger(parsed) || parsed < meta.min || parsed > max) {
            return {error: `${meta.label}需为 ${meta.min} ~ ${max} 的整数`};
        }
        target[key] = parsed;
    }
    const advError = advancedSearchIssue(draft.advanced_search);
    if (advError) return {error: advError};
    home.advanced_search = normalizeAdvancedSearch(draft.advanced_search);
    const cgError = clanGamesIssue(draft.clan_games);
    if (cgError) return {error: cgError};
    home.clan_games = normalizeClanGames(draft.clan_games);
    return {changes};
}

function updatePreview() {
    const count = targetIds.size;
    const total = latestAccounts.length;
    const locked = latestContext?.locked ?? true;

    byId('batch-target-count').textContent = `${count} / ${total}`;
    byId('batch-sel-all').disabled = !total;
    byId('batch-sel-all').textContent = total && count === total ? '取消全选' : '全选';
    byId('batch-sel-invert').disabled = !total;
    const {error} = buildPayload();
    const preview = byId('batch-preview');
    const applyBtn = byId('batch-apply');
    preview.textContent = error || '';
    applyBtn.textContent = count ? `应用到 ${count} 个账号` : '应用到已选账号';
    applyBtn.disabled = locked || !count || Boolean(error);
}

function renderTargets(accounts) {
    const list = byId('batch-targets');
    list.replaceChildren();
    for (const account of accounts) {
        const checked = targetIds.has(account.id);
        const item = element('label', null, 'target-item');
        const input = checkbox(`选择批量目标 ${accountName(account)}`, checked, value => {
            if (value) targetIds.add(account.id);
            else targetIds.delete(account.id);
            updatePreview();
        });

        item.append(input, accountLabel(account.name, account.village, 'target-name'));
        list.append(item);
    }
}

function initBatchView() {
    if (initialized) return;
    initialized = true;

    byId('batch-sel-all').onclick = () => {
        const allChecked = latestAccounts.length > 0 && latestAccounts.every(a => targetIds.has(a.id));
        if (allChecked) targetIds.clear();
        else targetIds = new Set(latestAccounts.map(a => a.id));
        renderTargets(latestAccounts);
        updatePreview();
    };
    byId('batch-sel-invert').onclick = () => {
        const next = new Set();
        for (const account of latestAccounts) {
            if (!targetIds.has(account.id)) next.add(account.id);
        }
        targetIds = next;
        renderTargets(latestAccounts);
        updatePreview();
    };
    byId('batch-form').onsubmit = event => {
        event.preventDefault();
        if (!latestContext || latestContext.locked) return;
        const targets = latestAccounts.filter(account => targetIds.has(account.id));
        if (!targets.length) return;
        const {changes, error} = buildPayload();
        if (error) return;
        latestContext.onSaveBatch(
            [{targets, changes}],
            true,
            {info: `已将批量配置应用到 ${targets.length} 个账号。`},
        );
    };
}

export function renderBatchDrawer(accounts, context) {
    initBatchView();
    latestAccounts = accounts;
    latestContext = context;

    if (!accounts.length) return false;
    if (showDrawer('batch') || externalSourceAccount) {
        setDrawerHeader('批量编辑');
        if (preserveDraft && draft && !externalSourceAccount) {
            preserveDraft = false;
        } else if (externalSourceAccount) {
            draft = settingsValues(externalSourceAccount);
            externalSourceAccount = null;
            const validIds = new Set(accounts.map(account => account.id));
            const preferred = (externalTargetIds || []).filter(id => validIds.has(id));
            externalTargetIds = null;
            const targets = preferred.length
                ? preferred
                : accounts.filter(account => account.selected).map(account => account.id);
            targetIds = new Set(targets);
        } else {
            const source = accounts.find(account => account.id === copySourceId);
            copySourceId = null;
            draft = settingsValues(source || accounts[0]);
            let targets = accounts.filter(account => account.selected);
            if (source && !targets.length) targets = accounts.filter(account => account !== source);
            targetIds = new Set(targets.map(account => account.id));
        }
    }
    renderTargets(accounts);
    renderSettings(byId('batch-sections'), draft, context.locked, {
        batch: true,
        onSwitch: (key, value) => {
            draft.switches[key] = value;
            updatePreview();
        },
        onNumber: (key, value) => {
            draft.numbers[key] = value;
            updatePreview();
        },
        onItems: (key, items) => {
            draft[key] = items;
            updatePreview();
        },
        onAdvanced: next => {
            draft.advanced_search = normalizeAdvancedSearch(next);
            updatePreview();
        },
        onClanGames: next => {
            draft.clan_games = normalizeClanGames(next);
            updatePreview();
        },
        onOpenClanGames: () => {
            preserveDraft = true;
            context.onOpenClanGames?.();
        },
    });
    updatePreview();
    return true;
}
