import {byId, checkbox, element} from './api.js';
import {TASKS, accountIssue, buildToggleOps, getField, homeChips} from './state.js';

let colScope = 'all'; // 'all' | 'selected'
let latestAccounts = [];
let latestContext = null;
let initialized = false;

function scopedAccounts(accounts) {
    return colScope === 'selected' ? accounts.filter(account => account.selected) : accounts;
}

export function initTasksView() {
    if (initialized) return;
    initialized = true;

    byId('sel-all').onclick = () => {
        if (!latestContext || latestContext.locked) return;
        const ops = buildToggleOps(latestAccounts, 'selected', 'all');
        if (ops.length) latestContext.onSaveBatch(ops, true);
    };
    byId('sel-invert').onclick = () => {
        if (!latestContext || latestContext.locked) return;
        const ops = buildToggleOps(latestAccounts, 'selected', 'invert');
        if (ops.length) latestContext.onSaveBatch(ops, true);
    };
    byId('sel-none').onclick = () => {
        if (!latestContext || latestContext.locked) return;
        const ops = buildToggleOps(latestAccounts, 'selected', 'none');
        if (ops.length) latestContext.onSaveBatch(ops, true);
    };

    const setScope = scope => {
        colScope = scope;
        if (latestContext) syncTasksControls(latestAccounts, latestContext.locked);
    };
    byId('scope-all').onclick = () => setScope('all');
    byId('scope-selected').onclick = () => setScope('selected');

    byId('go-batch').onclick = () => {
        if (latestContext) latestContext.onOpenBatch();
    };

    for (const btn of document.querySelectorAll('.col-btn[data-col][data-op]')) {
        btn.onclick = () => {
            if (!latestContext || latestContext.locked) return;
            const targets = scopedAccounts(latestAccounts);
            const ops = buildToggleOps(targets, btn.dataset.col, btn.dataset.op);
            if (ops.length) latestContext.onSaveBatch(ops, true);
        };
    }
}

export function syncTasksControls(accounts, locked) {
    latestAccounts = accounts;
    const total = accounts.length;
    const selectedCount = accounts.filter(account => account.selected).length;
    const allSelected = total > 0 && selectedCount === total;

    byId('selected').textContent = `已选 ${selectedCount} / ${total}`;
    byId('sel-all').disabled = locked || !total;
    byId('sel-all').setAttribute('aria-pressed', String(allSelected));
    byId('sel-all').textContent = allSelected ? '取消全选' : '一键全选';
    byId('sel-invert').disabled = locked || !total;
    byId('sel-none').disabled = locked || !selectedCount;

    byId('scope-all').setAttribute('aria-pressed', String(colScope === 'all'));
    byId('scope-selected').setAttribute('aria-pressed', String(colScope === 'selected'));
    byId('scope-all').disabled = !total;
    byId('scope-selected').disabled = !total;

    const targets = scopedAccounts(accounts);
    for (const btn of document.querySelectorAll('.col-btn[data-col][data-op]')) {
        const col = btn.dataset.col;
        const op = btn.dataset.op;
        btn.disabled = locked || !targets.length;
        if (op === 'all') {
            const allOn = targets.length > 0 && targets.every(account => getField(account, col));
            btn.setAttribute('aria-pressed', String(allOn));
            btn.textContent = allOn ? '取消' : '全选';
        }
    }

    for (const input of document.querySelectorAll('#rows input[type=checkbox]')) {
        input.disabled = locked;
    }
}

export function renderTasksView(accounts, context) {
    initTasksView();
    latestAccounts = accounts;
    latestContext = context;

    const rows = byId('rows');
    rows.replaceChildren();

    for (const account of accounts) {
        const row = rows.insertRow();
        const problem = account.selected ? accountIssue(account) : '';
        if (account.selected) row.classList.add('is-selected');
        if (problem) row.classList.add('has-issue');

        // 1. Account identity + selection checkbox
        const identity = element('label', null, 'account-cell');
        const selCheck = checkbox(`选择 ${account.name}`, account.selected, value => {
            context.onSaveBatch([{targets: [account], changes: {selected: value}}], true);
        });
        const nameWrap = element('span', null, 'account-name-wrap');
        nameWrap.append(element('span', account.name, 'account-name'));
        const hall = account.town_hall ? `${account.town_hall} 本` : '大本营未知';
        nameWrap.append(element('span', [account.village, hall].filter(Boolean).join(' · '), 'account-sub'));
        if (problem) {
            nameWrap.append(element('span', `⚠ ${problem}`, 'issue-inline'));
        }
        identity.append(selCheck, nameWrap);
        row.insertCell().append(identity);

        // 2-5. Task checkboxes (出售 / 购买 / 都城 / 家乡)
        for (const [key, title] of Object.entries(TASKS)) {
            const isHome = key === 'home';
            const checked = getField(account, key);
            const cell = row.insertCell();
            cell.append(checkbox(`${account.name} ${title}`, checked, value => {
                const changes = isHome ? {home: {enabled: value}} : {[key]: value};
                context.onSaveBatch([{targets: [account], changes}], true);
            }));
            const status = element('small', '', 'task-cell-status');
            status.id = `${key}-${account.id}`;
            cell.append(status);
        }

        // 6. Home settings summary + dedicated account settings link
        const summaryCell = row.insertCell();
        summaryCell.className = 'home-summary-cell';
        const summaryRow = element('div', null, 'home-summary-row');
        const chipsWrap = element('div', null, 'summary-chips');
        for (const item of homeChips(account.home)) {
            chipsWrap.append(element('span', item.text, `chip ${item.cls}`.trim()));
        }
        const editBtn = element('button', '设置 →', 'row-edit-btn');
        editBtn.type = 'button';
        editBtn.setAttribute('aria-label', `打开 ${account.name} 的独立设置页`);
        editBtn.onclick = () => context.onOpenAccount(account.id);
        summaryRow.append(chipsWrap, editBtn);
        summaryCell.append(summaryRow);

        // 7. Run outcome
        const outcome = row.insertCell();
        outcome.className = 'outcome';
        outcome.id = `account-${account.id}`;
        outcome.textContent = '—';
    }

    syncTasksControls(accounts, context.locked);
}
