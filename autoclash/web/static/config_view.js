import {byId, checkbox, element} from './api.js';
import {accountName, accountSubtitle} from './account_names.js';
import {
    HOME_SWITCH_DEFS, NUMBERS, RESOURCES, TASKS,
    accountIssue, advancedSearchSummary, armyStylesIssue, armyUnitsIssue, armyUnitsSummary, buildToggleOps,
    clanGamesSummary, getField, hasActiveAdvancedSearch, magicItemSummary, normalizeClanGames,
} from './state.js';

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
    byId('details-close').onclick = () => byId('config-details').close();
    byId('open-import-config').onclick = () => latestContext?.onOpenImportConfig?.();
    byId('open-batch').onclick = () => latestContext?.onOpenBatch();
}

function detailValue(label, value, className = '') {
    const item = element('div', null, className);
    item.append(element('dt', label), element('dd', value));
    return item;
}

function openDetails(account) {
    const dialog = byId('config-details');
    const {home, selected} = account;
    byId('details-name').textContent = accountName(account);
    byId('details-sub').textContent = accountSubtitle(account);
    const status = byId('details-selected');
    status.textContent = selected ? '参与下次运行' : '未参与下次运行';
    status.classList.toggle('online', selected);

    const issue = accountIssue(account);
    byId('details-issue').textContent = issue;
    byId('details-issue').hidden = !issue;
    const tasks = byId('details-tasks');
    tasks.replaceChildren();
    for (const [key, label] of Object.entries(TASKS)) {
        const enabled = getField(account, key);
        const task = element('li', null, enabled ? 'is-on' : '');
        task.append(element('strong', label), element('span', enabled ? '开启' : '关闭'));
        tasks.append(task);
    }

    byId('details-magic').replaceChildren(
        detailValue('出售物品', magicItemSummary('sell', account.sell_items), account.sell_items?.length ? 'is-on' : ''),
        detailValue('购买物品', magicItemSummary('buy', account.buy_items), account.buy_items?.length ? 'is-on' : ''),
    );
    byId('details-capital').replaceChildren(
        detailValue(NUMBERS.capital_donate_threshold.label, account.capital_donate_threshold == null
            ? '不捐献' : account.capital_donate_threshold.toLocaleString('zh-CN')),
    );
    byId('details-strategy').replaceChildren(
        detailValue(NUMBERS.battles.label, `${home.restart_after_deploy ? 1 : home.battles} 场`),
        detailValue(NUMBERS.max_skips.label, `${home.max_skips} 次`),
        detailValue('满仓跳过', account.skip_storage_ratio == null ? '关闭' : `${account.skip_storage_ratio}%`),
    );
    byId('details-walls').replaceChildren(
        detailValue('城墙升级阈值', home.wall_threshold == null ? '关闭' : `${home.wall_threshold}%`),
        detailValue('城墙资源消耗上限', `${home.wall_spend_percent}%`),
    );
    byId('details-switches').replaceChildren(...HOME_SWITCH_DEFS.map(({key, label}) =>
        detailValue(label, home[key] ? '开启' : '关闭', home[key] ? 'is-on' : '')
    ));
    byId('details-resources').replaceChildren(...RESOURCES.map(key =>
        detailValue(NUMBERS[key].label, home[key]?.toLocaleString('zh-CN') ?? '不限', key)
    ));
    const cg = normalizeClanGames(home.clan_games);
    byId('details-advanced').replaceChildren(
        detailValue(
            '高级搜索条件',
            advancedSearchSummary(home.advanced_search, {forDetails: true}),
            hasActiveAdvancedSearch(home.advanced_search) ? 'is-on' : '',
        ),
        detailValue(
            '流派与出兵',
            armyUnitsSummary(home.deploy_units, home.army_styles),
            armyUnitsIssue(home.deploy_units) || armyStylesIssue(home.army_styles) ? '' : 'is-on',
        ),
        detailValue(
            '部落竞赛',
            clanGamesSummary(cg, {forDetails: true}),
            cg.enabled ? 'is-on' : '',
        ),
    );

    byId('details-edit').onclick = () => {
        dialog.close();
        latestContext.onOpenAccount(account.id);
    };
    dialog.showModal();
    dialog.querySelector('.dialog-body').scrollTop = 0;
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
    byId('open-import-config').disabled = locked || !total;
    byId('open-batch').disabled = !total;
    byId('details-edit').disabled = locked;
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

        const name = accountName(account);
        const selectCell = row.insertCell();
        selectCell.className = 'col-check';
        selectCell.append(checkbox(`${name} 参与运行`, account.selected, value => save(account, {selected: value})));

        const nameCell = row.insertCell();
        nameCell.className = 'col-account';
        nameCell.append(
            element('span', name, 'account-name'),
            element('span', accountSubtitle(account), 'account-sub'),
        );
        if (problem) nameCell.append(element('span', `⚠ ${problem}`, 'issue-inline'));

        for (const [key, title] of Object.entries(TASKS)) {
            const cell = row.insertCell();
            cell.className = 'col-task';
            cell.append(checkbox(`${name} ${title}`, getField(account, key), value => {
                save(account, key === 'home' ? {home: {enabled: value}} : {[key]: value});
            }));
        }

        const actionsCell = row.insertCell();
        actionsCell.className = 'col-actions';
        const actions = element('div', null, 'row-actions');
        const details = element('button', '详情', 'row-edit-btn');
        details.type = 'button';
        details.setAttribute('aria-label', `查看 ${name} 的配置详情`);
        details.setAttribute('aria-haspopup', 'dialog');
        details.onclick = () => openDetails(account);
        const edit = element('button', '设置', 'row-edit-btn');
        edit.type = 'button';
        edit.setAttribute('aria-label', `编辑 ${name} 的设置`);
        edit.onclick = () => context.onOpenAccount(account.id);
        actions.append(details, edit);
        actionsCell.append(actions);
    }

    syncConfigControls(accounts, context.locked);
}
