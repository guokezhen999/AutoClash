import {byId, checkbox, element} from './api.js';
import {setDrawerHeader, showDrawer} from './drawer.js';
import {MAX_INT, NUMBERS, RESOURCES, TASKS, TASK_HINTS, accountIssue, getField} from './state.js';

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
    detail.replaceChildren();

    const saveAccount = changes => {
        latestContext.onSaveBatch([{targets: [account], changes}], true);
    };

    // Card 1: Running state & task toggles
    const taskCard = element('section', null, 'form-card');
    const taskHead = element('div', null, 'card-head');
    const taskHeadText = element('div', null, 'card-head-text');
    taskHeadText.append(
        element('h3', '运行状态与任务开关'),
        element('p', '修改后即时自动保存，顺序：出售 → 购买 → 都城 → 家乡。', 'muted'),
    );

    const allTasksOn = Object.keys(TASKS).every(key => getField(account, key));
    const taskActions = element('div', null, 'card-actions');
    const btnAll = element('button', allTasksOn ? '取消全选' : '全选任务', 'mini-btn');
    btnAll.type = 'button';
    btnAll.disabled = locked;
    btnAll.setAttribute('aria-pressed', String(allTasksOn));
    btnAll.onclick = () => {
        const next = !allTasksOn;
        saveAccount({sell: next, buy: next, capital: next, home: {enabled: next}});
    };
    taskActions.append(btnAll);
    taskHead.append(taskHeadText, taskActions);

    const selBanner = element('label', null, `selected-banner${account.selected ? ' is-on' : ''}`);
    const selInfo = element('div');
    selInfo.append(
        element('span', '参与本轮运行', 'switch-row-label'),
        element('span', '开启后点击「启动任务」将依次执行已勾选任务', 'switch-row-sub'),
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
    const strategyCard = element('section', null, `form-card${homeEnabled ? '' : ' home-card-muted'}`);
    const strategyHead = element('div', null, 'card-head');
    const strategyHeadText = element('div', null, 'card-head-text');
    strategyHeadText.append(
        element('h3', '家乡进攻策略'),
        element('p', homeEnabled ? '当前账号已开启家乡进攻，以下参数将在运行时生效。' : '家乡进攻当前未开启，仍可预先配置参数。', 'muted'),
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
            ? '已开启「进攻后重进」，运行时强制只进攻 1 场'
            : meta.hint;
        box.append(label, element('small', hint, 'muted'));
        strategyGrid.append(box);
    }

    const switches = element('div', null, 'switch-stack');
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

    const restartRow = element('label', null, 'switch-row');
    const restartText = element('span');
    restartText.append(
        element('span', '进攻后重进', 'switch-row-label'),
        element('span', '释放完毕后重启游戏，运行时强制只进攻 1 场', 'switch-row-sub'),
    );
    const restartCheck = checkbox(`${account.name} 进攻后重进`, restartOn, value => {
        saveAccount({home: {restart_after_deploy: value}});
    });
    restartCheck.disabled = locked;
    restartRow.append(restartText, restartCheck);
    switches.append(rewardRow, restartRow);

    strategyCard.append(strategyHead, strategyGrid, switches);

    // Card 3: Resource thresholds
    const resCard = element('section', null, `form-card${homeEnabled ? '' : ' home-card-muted'}`);
    const resHead = element('div', null, 'card-head');
    const resHeadText = element('div', null, 'card-head-text');
    resHeadText.append(
        element('h3', '家乡资源门槛'),
        element('p', '实际门槛 = 填写的基础值 × 战利品倍数。至少填写一项，已填项须同时达标；留空不限。', 'muted'),
    );
    resHead.append(resHeadText);

    const resGrid = element('div', null, 'field-grid field-grid-3');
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
        const clearBtn = element('button', '×', 'field-clear-btn');
        clearBtn.type = 'button';
        clearBtn.title = `清空${meta.label}`;
        clearBtn.setAttribute('aria-label', `清空${meta.label}`);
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
    const syncCard = element('section', null, 'form-card account-copy-card');
    const syncText = element('div');
    syncText.append(
        element('strong', '同步到其他账号'),
        element('p', '将此账号配置预填到批量编辑抽屉中。', 'muted'),
    );
    const copyBtn = element('button', '复制到批量编辑 →', 'accent-outline');
    copyBtn.type = 'button';
    copyBtn.onclick = () => latestContext.onCopyToBatch(account);
    syncCard.append(syncText, copyBtn);

    detail.append(taskCard, strategyCard, resCard, syncCard);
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

    const hall = account.town_hall ? `${account.town_hall} 本` : '大本营未知';
    const sub = [account.village, hall].filter(Boolean).join(' · ');
    const problem = accountIssue(account);
    const badge = problem
        ? {text: '待完善', tone: 'warn'}
        : account.selected
            ? {text: '已选运行', tone: 'online'}
            : {text: '未参与', tone: ''};

    showDrawer('account');
    setDrawerHeader(account.name, sub, badge);
    byId('account-prev').disabled = idx <= 0;
    byId('account-next').disabled = idx >= accounts.length - 1;

    renderDetail(account, context.locked);
    return account;
}
