import {byId, checkbox, element} from './api.js';
import {TASKS, accountIssue, buildToggleOps, getField, homeChips} from './state.js';

const COLUMN_KEYS = ['selected', ...Object.keys(TASKS)];

let latestAccounts = [];
let latestContext = null;
let initialized = false;

function headInput(key) {
    return key === 'selected'
        ? byId('head-selected')
        : document.querySelector(`.head-toggle input[data-col="${key}"]`);
}

function initConfigView() {
    if (initialized) return;
    initialized = true;

    for (const key of COLUMN_KEYS) {
        headInput(key).onchange = () => {
            if (!latestContext || latestContext.locked) {
                syncConfigControls(latestAccounts, true);
                return;
            }
            // 未全开则全开，已全开则全关（作用于全部账号）
            const ops = buildToggleOps(latestAccounts, key, 'all');
            if (ops.length) latestContext.onSaveBatch(ops, true);
        };
    }
    byId('open-batch').onclick = () => latestContext?.onOpenBatch();
}

export function syncConfigControls(accounts, locked) {
    latestAccounts = accounts;
    if (latestContext) latestContext.locked = locked;
    const total = accounts.length;
    const selected = accounts.filter(account => account.selected).length;
    byId('config-selected').textContent = `已选 ${selected} / ${total} 个账号`;

    for (const key of COLUMN_KEYS) {
        const input = headInput(key);
        const on = accounts.filter(account => getField(account, key)).length;
        input.checked = total > 0 && on === total;
        input.indeterminate = on > 0 && on < total;
        input.disabled = locked || !total;
    }
    for (const input of document.querySelectorAll('#rows input[type=checkbox]')) {
        input.disabled = locked;
    }
    byId('open-batch').disabled = !total;
}

export function renderConfigView(accounts, context) {
    initConfigView();
    latestAccounts = accounts;
    latestContext = context;

    const rows = byId('rows');
    rows.replaceChildren();
    const save = (account, changes) => context.onSaveBatch([{targets: [account], changes}], true);

    for (const account of accounts) {
        const row = rows.insertRow();
        const problem = account.selected ? accountIssue(account) : '';
        row.classList.toggle('is-selected', account.selected);
        row.classList.toggle('has-issue', Boolean(problem));

        const selectCell = row.insertCell();
        selectCell.className = 'col-check';
        selectCell.append(checkbox(`${account.name} 参与运行`, account.selected, value => save(account, {selected: value})));

        const nameCell = row.insertCell();
        nameCell.className = 'col-account';
        const hall = account.town_hall ? `${account.town_hall} 本` : '大本营未知';
        nameCell.append(
            element('span', account.name, 'account-name'),
            element('span', [account.village, hall].filter(Boolean).join(' · '), 'account-sub'),
        );
        if (problem) nameCell.append(element('span', `⚠ ${problem}`, 'issue-inline'));

        for (const [key, title] of Object.entries(TASKS)) {
            const cell = row.insertCell();
            cell.className = 'col-task';
            cell.append(checkbox(`${account.name} ${title}`, getField(account, key), value => {
                save(account, key === 'home' ? {home: {enabled: value}} : {[key]: value});
            }));
        }

        const homeCell = row.insertCell();
        homeCell.className = 'col-home';
        const chips = element('div', null, 'summary-chips');
        for (const item of homeChips(account.home)) {
            chips.append(element('span', item.text, `chip ${item.cls}`.trim()));
        }
        homeCell.append(chips);

        const editCell = row.insertCell();
        editCell.className = 'col-edit';
        const edit = element('button', '设置', 'row-edit-btn');
        edit.type = 'button';
        edit.setAttribute('aria-label', `编辑 ${account.name} 的设置`);
        edit.onclick = () => context.onOpenAccount(account.id);
        editCell.append(edit);
    }

    syncConfigControls(accounts, context.locked);
}
