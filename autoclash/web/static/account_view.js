import {byId, checkbox, element} from './api.js';
import {MAX_INT, NUMBERS, RESOURCES, TASKS, TASK_HINTS, TASK_SHORT, accountIssue, getField} from './state.js';

let latestAccounts = [];
let latestAccountId = null;
let latestContext = null;
let initialized = false;

export function initAccountView() {
    if (initialized) return;
    initialized = true;

    byId('account-back').onclick = () => latestContext?.onBack();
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

function renderRail(accounts, activeId) {
    const rail = byId('account-rail');
    rail.replaceChildren();
    byId('account-rail-count').textContent = `${accounts.length} 个`;

    for (const account of accounts) {
        const btn = element('button', null, 'rail-item');
        btn.type = 'button';
        btn.setAttribute('role', 'option');
        btn.setAttribute('aria-selected', String(account.id === activeId));
        btn.onclick = () => latestContext?.onSelectAccount(account.id);

        const top = element('div', null, 'rail-item-top');
        top.append(element('span', account.name, 'rail-name'));
        const hall = account.town_hall ? `${account.town_hall}本` : '未知';
        top.append(element('span', hall, 'mini-tag'));

        const badges = element('div', null, 'rail-badges');
        if (account.selected) badges.append(element('span', '已选运行', 'mini-tag on'));
        for (const [key, short] of Object.entries(TASK_SHORT)) {
            if (getField(account, key)) badges.append(element('span', short, 'mini-tag on'));
        }
        if (account.selected && accountIssue(account)) {
            badges.append(element('span', '待完善', 'mini-tag warn'));
        }
        btn.append(top, badges);
        rail.append(btn);
    }
}

function renderDetail(account, locked) {
    const detail = byId('account-detail');
    detail.replaceChildren();

    const saveAccount = changes => {
        latestContext.onSaveBatch([{targets: [account], changes}], true);
    };

    // Card 1: Running state & task toggles
    const taskCard = element('section', null, 'panel form-card');
    const taskHead = element('div', null, 'card-head');
    const taskHeadText = element('div', null, 'card-head-text');
    taskHeadText.append(
        element('h3', '运行状态与任务开关'),
        element('p', '修改后即时自动保存，按顺序执行：出售 → 购买 → 都城 → 家乡。', 'muted'),
    );

    const allTasksOn = Object.keys(TASKS).every(key => getField(account, key));
    const taskActions = element('div', null, 'card-actions');
    const btnAll = element('button', allTasksOn ? '取消全选任务' : '一键全选任务', 'mini-btn');
    btnAll.type = 'button';
    btnAll.disabled = locked;
    btnAll.setAttribute('aria-pressed', String(allTasksOn));
    btnAll.onclick = () => {
        const next = !allTasksOn;
        saveAccount({sell: next, buy: next, capital: next, home: {enabled: next}});
    };
    const btnInvert = element('button', '一键反选任务', 'mini-btn');
    btnInvert.type = 'button';
    btnInvert.disabled = locked;
    btnInvert.onclick = () => {
        saveAccount({
            sell: !account.sell,
            buy: !account.buy,
            capital: !account.capital,
            home: {enabled: !account.home.enabled},
        });
    };
    taskActions.append(btnAll, btnInvert);
    taskHead.append(taskHeadText, taskActions);

    const selBanner = element('label', null, `selected-banner${account.selected ? ' is-on' : ''}`);
    const selInfo = element('div');
    selInfo.append(
        element('span', '参与本轮运行', 'switch-row-label'),
        element('span', '开启后点击「启动任务」将依次执行此账号勾选的任务', 'switch-row-sub'),
    );
    const selInput = checkbox(`参与本轮运行 ${account.name}`, account.selected, value => {
        saveAccount({selected: value});
    });
    selInput.disabled = locked;
    selBanner.append(selInfo, selInput);

    const grid = element('div', null, 'task-cards-grid');
    for (const [key, title] of Object.entries(TASKS)) {
        const isOn = getField(account, key);
        const card = element('label', null, `task-card${isOn ? ' is-on' : ''}`);
        const text = element('span');
        text.append(
            element('span', title, 'task-card-title'),
            element('span', TASK_HINTS[key], 'task-card-desc'),
        );
        const input = checkbox(`${account.name} ${title}`, isOn, value => {
            saveAccount(key === 'home' ? {home: {enabled: value}} : {[key]: value});
        });
        input.disabled = locked;
        card.append(text, input);
        grid.append(card);
    }

    taskCard.append(taskHead, selBanner, grid);

    // Card 2: Home attack strategy
    const homeEnabled = account.home.enabled;
    const strategyCard = element('section', null, `panel form-card${homeEnabled ? '' : ' home-card-muted'}`);
    const strategyHead = element('div', null, 'card-head');
    const strategyHeadText = element('div', null, 'card-head-text');
    strategyHeadText.append(
        element('h3', '家乡进攻策略'),
        element('p', homeEnabled ? '当前账号已开启家乡进攻，以下参数将在运行时生效。' : '家乡进攻当前未开启，您仍可预先配置参数。', 'muted'),
    );
    strategyHead.append(strategyHeadText);

    const strategyGrid = element('div', null, 'field-grid');
    const restartOn = Boolean(account.home.restart_after_deploy);
    for (const key of ['battles', 'max_skips']) {
        const meta = NUMBERS[key];
        const lockedByRestart = key === 'battles' && restartOn;
        const box = element('div', null, 'field-box');
        const label = element('label', meta.label, 'field-label');
        const input = element('input');
        input.type = 'number';
        input.min = meta.min;
        input.max = MAX_INT;
        input.step = 1;
        input.required = true;
        input.disabled = locked || lockedByRestart;
        input.value = account.home[key] ?? '';
        input.onchange = () => {
            if (!input.reportValidity()) {
                input.value = account.home[key] ?? '';
                return;
            }
            saveAccount({home: {[key]: input.valueAsNumber}});
        };
        label.append(input);
        const hint = lockedByRestart
            ? '已开启「进攻后重进」，运行时强制只进攻 1 场（关闭后恢复使用此处场数）'
            : meta.hint;
        box.append(label, element('small', hint, 'muted'));
        strategyGrid.append(box);
    }

    const rewardBox = element('div', null, 'field-box');
    rewardBox.append(element('span', '活动奖励', 'field-label'));
    const rewardRow = element('label', null, 'switch-row');
    const rewardText = element('span');
    rewardText.append(
        element('span', '自动领取活动奖励', 'switch-row-label'),
        element('span', '家乡进攻结束后自动检查领取', 'switch-row-sub'),
    );
    const rewardCheck = checkbox(`${account.name} 活动奖励`, account.home.event_rewards, value => {
        saveAccount({home: {event_rewards: value}});
    });
    rewardCheck.disabled = locked;
    rewardRow.append(rewardText, rewardCheck);
    rewardBox.append(rewardRow);
    strategyGrid.append(rewardBox);

    const restartBox = element('div', null, 'field-box');
    restartBox.append(element('span', '进攻后重进', 'field-label'));
    const restartRow = element('label', null, 'switch-row');
    const restartText = element('span');
    restartText.append(
        element('span', '释放完毕后退后台重进', 'switch-row-label'),
        element('span', '下完兵、法术与英雄技能后重启游戏，运行时强制只进攻 1 场', 'switch-row-sub'),
    );
    const restartCheck = checkbox(`${account.name} 进攻后重进`, restartOn, value => {
        saveAccount({home: {restart_after_deploy: value}});
    });
    restartCheck.disabled = locked;
    restartRow.append(restartText, restartCheck);
    restartBox.append(restartRow);
    strategyGrid.append(restartBox);

    strategyCard.append(strategyHead, strategyGrid);

    // Card 3: Resource thresholds
    const resCard = element('section', null, `panel form-card${homeEnabled ? '' : ' home-card-muted'}`);
    const resHead = element('div', null, 'card-head');
    const resHeadText = element('div', null, 'card-head-text');
    resHeadText.append(
        element('h3', '家乡资源门槛'),
        element('p', '至少填写一项资源门槛，所有已填项须同时达标才会发起进攻；留空表示该项不限。', 'muted'),
    );
    resHead.append(resHeadText);

    const resGrid = element('div', null, 'field-grid');
    for (const key of RESOURCES) {
        const meta = NUMBERS[key];
        const box = element('div', null, 'field-box');
        const label = element('label', meta.label, 'field-label');
        const row = element('div', null, 'field-input-row');
        const input = element('input');
        input.type = 'number';
        input.min = meta.min;
        input.max = MAX_INT;
        input.step = 1;
        input.placeholder = '不限';
        input.disabled = locked;
        input.value = account.home[key] ?? '';
        input.onchange = () => {
            if (!input.reportValidity()) {
                input.value = account.home[key] ?? '';
                return;
            }
            const nextVal = input.value === '' ? null : input.valueAsNumber;
            saveAccount({home: {[key]: nextVal}});
        };
        const clearBtn = element('button', '清空', 'field-clear-btn');
        clearBtn.type = 'button';
        clearBtn.disabled = locked || account.home[key] == null;
        clearBtn.onclick = () => saveAccount({home: {[key]: null}});
        row.append(input, clearBtn);
        label.append(row);
        box.append(label);
        resGrid.append(box);
    }

    resCard.append(resHead, resGrid);
    if (homeEnabled && RESOURCES.every(key => account.home[key] == null)) {
        resCard.append(element('div', '⚠ 已开启家乡进攻，但尚未设置任何资源门槛，请在上方至少填写一项。', 'inline-alert'));
    }

    // Card 4: Shortcut to copy to batch config
    const syncCard = element('section', null, 'panel account-footer-bar');
    const syncText = element('div');
    syncText.append(
        element('strong', '同步到其他账号'),
        element('p', '将此账号的任务开关与家乡参数作为模板预填到「批量配置」页。', 'muted'),
    );
    const copyBtn = element('button', '复制到批量配置 →', 'accent-outline');
    copyBtn.type = 'button';
    copyBtn.onclick = () => latestContext.onCopyToBatch(account);
    syncCard.append(syncText, copyBtn);

    detail.append(taskCard, strategyCard, resCard, syncCard);
}

export function renderAccountView(accounts, requestedId, context) {
    initAccountView();
    latestAccounts = accounts;
    latestContext = context;

    const empty = byId('account-view-empty');
    const body = byId('account-view-body');
    const prevBtn = byId('account-prev');
    const nextBtn = byId('account-next');
    const badge = byId('account-status-badge');

    if (!accounts.length) {
        latestAccountId = null;
        empty.hidden = false;
        body.hidden = true;
        empty.textContent = context.emptyMessage;
        byId('account-title').textContent = '账号设置';
        byId('account-meta').textContent = '';
        badge.hidden = true;
        prevBtn.disabled = true;
        nextBtn.disabled = true;
        return null;
    }

    const account = accounts.find(item => item.id === requestedId) || accounts[0];
    latestAccountId = account.id;
    const idx = accounts.findIndex(item => item.id === account.id);

    empty.hidden = true;
    body.hidden = false;

    byId('account-title').textContent = account.name;
    const hall = account.town_hall ? `${account.town_hall} 本` : '大本营未知';
    byId('account-meta').textContent = [account.village, hall].filter(Boolean).join(' · ');

    const problem = accountIssue(account);
    badge.hidden = false;
    if (problem) {
        badge.textContent = problem;
        badge.className = 'badge warn';
    } else if (account.selected) {
        badge.textContent = '配置就绪 · 已选运行';
        badge.className = 'badge online';
    } else {
        badge.textContent = '未参与运行';
        badge.className = 'badge';
    }

    prevBtn.disabled = idx <= 0;
    nextBtn.disabled = idx >= accounts.length - 1;

    renderRail(accounts, account.id);
    renderDetail(account, context.locked);
    return account;
}
