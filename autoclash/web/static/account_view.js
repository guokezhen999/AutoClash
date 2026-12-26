import {byId, element} from './api.js';
import {accountName, accountSubtitle} from './account_names.js';
import {setDrawerHeader, showDrawer} from './drawer.js';
import {renderSettings, settingsValues} from './settings_form.js';
import {ACCOUNT_THRESHOLDS, accountIssue, makeChange} from './state.js';

let latestAccounts = [];
let latestAccountId = null;
let latestContext = null;
let initialized = false;

function initAccountView() {
    if (initialized) return;
    initialized = true;

    byId('account-prev').onclick = () => {
        const idx = latestAccounts.findIndex(item => item.id === latestAccountId);
        if (idx > 0) latestContext?.onSelectAccount(latestAccounts[idx - 1].id);
    };
    byId('account-next').onclick = () => {
        const idx = latestAccounts.findIndex(item => item.id === latestAccountId);
        if (idx >= 0 && idx < latestAccounts.length - 1) {
            latestContext?.onSelectAccount(latestAccounts[idx + 1].id);
        }
    };
}

function renderDetail(account, locked) {
    const detail = byId('account-detail');
    const save = changes => latestContext.onSaveBatch([{targets: [account], changes}], true);
    renderSettings(detail, settingsValues(account), locked, {
        onSwitch: (key, value) => save(makeChange(key, value)),
        onNumber: (key, value) => {
            const change = {[key]: value};
            save(ACCOUNT_THRESHOLDS.includes(key) ? change : {home: change});
        },
        onItems: (key, items) => save({[key]: items}),
        onAdvanced: next => save({home: {advanced_search: next}}),
        onClanGames: next => save({home: {clan_games: next}}),
        onDeployUnits: (deploy_units, army_styles, siege_priority) => save({home: {deploy_units, army_styles, siege_priority}}),
        accountLabel: accountName(account),
    });

    const footerActions = element('div', null, 'account-detail-actions');
    const importBtn = element('button', '从其他设备导入', 'plain copy-settings');
    importBtn.type = 'button';
    importBtn.disabled = locked;
    importBtn.onclick = () => latestContext.onImportToAccount?.(account);
    const copy = element('button', '复制到批量编辑', 'plain copy-settings');
    copy.type = 'button';
    copy.onclick = () => latestContext.onCopyToBatch(account);
    footerActions.append(importBtn, copy);
    detail.append(footerActions);
}

export function renderAccountDrawer(accounts, requestedId, context) {
    initAccountView();
    latestAccounts = accounts;
    latestContext = context;

    if (!accounts.length) {
        latestAccountId = null;
        return null;
    }

    const account = accounts.find(item => item.id === requestedId) || accounts[0];
    latestAccountId = account.id;
    const idx = accounts.findIndex(item => item.id === account.id);

    const problem = accountIssue(account);
    const badge = problem ? {text: '待完善', tone: 'warn'} : null;

    showDrawer('account');
    setDrawerHeader(accountName(account), accountSubtitle(account), badge);
    byId('account-prev').disabled = idx <= 0;
    byId('account-next').disabled = idx >= accounts.length - 1;

    renderDetail(account, context.locked);
    return account;
}
