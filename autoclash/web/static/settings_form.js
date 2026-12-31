import {openAdvancedSearchDialog} from './advanced_search_dialog.js';
import {openClanGamesDialog} from './clan_games_view.js';
import {openHomeArmyDialog} from './home_army_view.js';
import {checkbox, element} from './api.js';
import {
    ACCOUNT_THRESHOLDS, HOME_MODE_SWITCHES, HOME_SWITCH_DEFS, MAX_INT, NUMBERS, RESOURCES, TASKS,
    advancedSearchSummary, armyStylesIssue, armyUnitsIssue, armyUnitsSummary, clanGamesSummary, getField,
    getMagicItemCatalog, hasConfiguredAdvancedRules, normalizeAdvancedSearch,
    normalizeArmyUnits, normalizeClanGames,
} from './state.js';

export function settingsValues(account) {
    const switches = {};
    for (const key of ['selected', ...Object.keys(TASKS), ...HOME_MODE_SWITCHES, ...HOME_SWITCH_DEFS.map(def => def.key)]) {
        switches[key] = getField(account, key);
    }
    const numbers = {};
    for (const key of Object.keys(NUMBERS)) {
        const source = ACCOUNT_THRESHOLDS.includes(key) ? account : account.home;
        numbers[key] = String(source[key] ?? '');
    }
    return {
        switches,
        numbers,
        advanced_search: normalizeAdvancedSearch(account.home.advanced_search),
        clan_games: normalizeClanGames(account.home.clan_games),
        deploy_units: normalizeArmyUnits(account.home.deploy_units),
        army_styles: structuredClone(account.home.army_styles || []),
        siege_priority: [...(account.home.siege_priority || [])],
        sell_items: [...(account.sell_items || [])],
        buy_items: [...(account.buy_items || [])],
    };
}

export function renderSettings(
    container, draft, locked,
    {onSwitch, onNumber, onItems, onAdvanced, onClanGames, onDeployUnits, batch = false, accountLabel = ''},
) {
    const {switches, numbers} = draft;
    const catalog = getMagicItemCatalog();

    function section(title, ...controls) {
        const block = element('section', null, 'settings-section');
        const heading = element('div', null, 'settings-heading');
        heading.append(element('h3', title), ...controls);
        block.append(heading);
        return block;
    }

    function toggle(key, label) {
        const row = element('label');
        const input = checkbox(label, switches[key], value => {
            if (key === 'restart_after_deploy') syncBattles(value);
            onSwitch(key, value);
        });
        input.disabled = locked;
        row.append(input, label);
        return row;
    }

    function magicItemsSection(fieldKey, title, items, showPrice = false) {
        const selected = new Set(draft[fieldKey] || []);
        const block = section(title);
        const list = element('div', null, 'magic-item-options');
        for (const item of items) {
            const row = element('label');
            const input = checkbox(`${title} ${item.label}`, selected.has(item.id), value => {
                if (value) selected.add(item.id);
                else selected.delete(item.id);
                const ordered = items.filter(entry => selected.has(entry.id)).map(entry => entry.id);
                onItems?.(fieldKey, ordered);
            });
            input.disabled = locked;
            row.append(input, element('span', item.label));
            if (showPrice && item.price != null) {
                row.append(element('small', `${item.price} 奖章`, 'item-price'));
            }
            list.append(row);
        }
        block.append(list);
        return block;
    }

    function numberField(key) {
        const meta = NUMBERS[key];
        const label = element('label', meta.label, 'field-label');
        const input = element('input');
        input.name = key;
        input.type = 'number';
        input.min = meta.min;
        input.max = meta.max ?? MAX_INT;
        input.step = 1;
        input.required = meta.required;
        if (!meta.required) input.placeholder = meta.placeholder ?? '不限';
        input.disabled = locked;
        input.value = numbers[key];
        if (batch) {
            input.oninput = () => onNumber(key, input.value);
        } else {
            input.onchange = () => {
                if (!input.reportValidity()) {
                    input.value = numbers[key];
                    return;
                }
                onNumber(key, input.value === '' ? null : input.valueAsNumber);
            };
        }
        label.append(input);
        return label;
    }

    function fields(keys) {
        const grid = element('div', null, 'field-grid');
        grid.append(...keys.map(numberField));
        return grid;
    }

    const tasks = section('任务开关', toggle('selected', '参与下次运行'));
    const taskList = element('div', null, 'task-options');
    for (const [key, title] of Object.entries(TASKS)) taskList.append(toggle(key, title));
    tasks.append(taskList);

    const sellItems = magicItemsSection('sell_items', '出售魔法物品', catalog.sell || [], false);
    const buyItems = magicItemsSection('buy_items', '购买魔法物品', catalog.buy || [], true);

    const capital = section('都城设置');
    capital.append(numberField('capital_donate_threshold'));

    let currentAdvanced = normalizeAdvancedSearch(draft.advanced_search);
    const advBar = element('div', null, 'advanced-search-bar');
    const advLeft = element('div', null, 'advanced-search-info');
    const advToggleRow = element('label');
    const advSummary = element('span', '', 'advanced-search-summary');
    const advBtn = element('button', '设置', 'row-edit-btn');
    advBtn.type = 'button';
    advBtn.disabled = locked;
    advBtn.setAttribute('aria-haspopup', 'dialog');

    const advCheckbox = checkbox('启用高级条件', currentAdvanced.enabled, value => {
        if (!value) {
            const next = {...currentAdvanced, enabled: false};
            syncAdvancedBar(next);
            onAdvanced?.(next);
            return;
        }
        if (hasConfiguredAdvancedRules(currentAdvanced)) {
            const next = {...currentAdvanced, enabled: true};
            syncAdvancedBar(next);
            onAdvanced?.(next);
            return;
        }
        openAdvancedSearchDialog({
            value: currentAdvanced,
            locked,
            forceEnable: true,
            submitLabel: batch ? '确定' : '保存',
            onSave: next => {
                syncAdvancedBar(next);
                onAdvanced?.(next);
            },
            onCancel: () => {
                advCheckbox.checked = false;
            },
        });
    });
    advCheckbox.disabled = locked;

    function syncAdvancedBar(value) {
        currentAdvanced = normalizeAdvancedSearch(value);
        advCheckbox.checked = currentAdvanced.enabled;
        advSummary.textContent = advancedSearchSummary(currentAdvanced);
        advBar.classList.toggle('is-on', currentAdvanced.enabled);
    }

    advBtn.onclick = () => {
        openAdvancedSearchDialog({
            value: currentAdvanced,
            locked,
            submitLabel: batch ? '确定' : '保存',
            onSave: next => {
                syncAdvancedBar(next);
                onAdvanced?.(next);
            },
        });
    };

    advToggleRow.append(advCheckbox, '启用高级条件');
    advLeft.append(advToggleRow, advSummary);
    advBar.append(advLeft, advBtn);
    syncAdvancedBar(currentAdvanced);

    let currentDeployUnits = normalizeArmyUnits(draft.deploy_units);
    let currentStyles = draft.army_styles;
    let currentPriority = draft.siege_priority;
    const armyBar = element('div', null, 'advanced-search-bar');
    const armyLeft = element('div', null, 'advanced-search-info');
    const armyTitle = element('span', '流派与出兵', 'advanced-search-title');
    const armySummary = element('span', '', 'advanced-search-summary');
    const armyBtn = element('button', '详细配置', 'row-edit-btn');
    armyBtn.type = 'button';
    armyBtn.setAttribute('aria-haspopup', 'dialog');
    armyBtn.setAttribute('aria-controls', 'home-army-dialog');
    armyBtn.disabled = locked;

    function syncArmyBar(value) {
        currentDeployUnits = normalizeArmyUnits(value);
        const issue = armyUnitsIssue(currentDeployUnits) || armyStylesIssue(currentStyles);
        armySummary.textContent = issue || armyUnitsSummary(currentDeployUnits, currentStyles);
        armyBar.classList.toggle('is-on', !issue && currentDeployUnits.length > 0);
        armyBar.classList.toggle('has-error', Boolean(issue));
    }

    armyBtn.onclick = () => openHomeArmyDialog({
        value: currentDeployUnits,
        styles: currentStyles,
        siegePriority: currentPriority,
        scopeLabel: batch ? '批量编辑草稿' : accountLabel,
        submitLabel: batch ? '确定' : '保存',
        locked,
        onSave: (next, styles, priority) => {
            currentPriority = priority;
            currentStyles = styles;
            syncArmyBar(next);
            onDeployUnits?.(next, styles, priority);
        },
    });

    armyLeft.append(armyTitle, armySummary);
    armyBar.append(armyLeft, armyBtn);
    syncArmyBar(currentDeployUnits);

    let currentClanGames = normalizeClanGames(draft.clan_games);
    const cgBar = element('div', null, 'advanced-search-bar');
    const cgLeft = element('div', null, 'advanced-search-info');
    const cgToggleRow = element('label');
    const cgSummary = element('span', '', 'advanced-search-summary');
    const cgBtn = element('button', '详细配置', 'row-edit-btn');
    cgBtn.type = 'button';
    cgBtn.setAttribute('aria-haspopup', 'dialog');
    cgBtn.setAttribute('aria-controls', 'clan-games-dialog');
    cgBtn.disabled = locked;

    const cgCheckbox = checkbox('启用部落竞赛', currentClanGames.enabled, value => {
        const next = {...currentClanGames, enabled: value};
        syncClanGamesBar(next);
        onClanGames?.(next);
    });
    cgCheckbox.disabled = locked;

    function syncClanGamesBar(value) {
        currentClanGames = normalizeClanGames(value);
        cgCheckbox.checked = currentClanGames.enabled;
        cgSummary.textContent = clanGamesSummary(currentClanGames);
        cgBar.classList.toggle('is-on', currentClanGames.enabled);
    }

    cgBtn.onclick = () => openClanGamesDialog({
        value: currentClanGames,
        scopeLabel: batch ? '批量编辑草稿' : accountLabel,
        submitLabel: batch ? '确定' : '保存',
        onSave: next => {
            syncClanGamesBar(next);
            onClanGames(next);
        },
    });

    cgToggleRow.append(cgCheckbox, '启用部落竞赛');
    cgLeft.append(cgToggleRow, cgSummary);
    cgBar.append(cgLeft, cgBtn);
    syncClanGamesBar(currentClanGames);

    const home = section('家乡设置');

    function modeCard(key, title, hint, ...children) {
        const card = element('div', null, `home-mode-card${switches[key] ? ' is-on' : ''}`);
        const head = element('div', null, 'home-mode-head');
        const label = element('label');
        const input = checkbox(title, switches[key], value => {
            card.classList.toggle('is-on', value);
            onSwitch(key, value);
        });
        input.disabled = locked;
        label.append(input, element('span', title, 'home-mode-title'));
        head.append(label, element('span', hint, 'home-mode-hint'));
        card.append(head, ...children);
        return card;
    }

    const rankedCard = modeCard(
        'ranked_enabled', '排位战', '优先执行，无需搜索对手',
        fields(['ranked_battles']),
    );
    const regularCard = modeCard(
        'regular_enabled', '普通家乡进攻', '排位战后执行，完成后请求援兵',
        fields(['battles', 'max_skips', 'skip_storage_ratio']),
        fields(RESOURCES),
        advBar,
    );

    const options = element('div', null, 'home-options');
    for (const {key, label} of HOME_SWITCH_DEFS) options.append(toggle(key, label));
    home.append(
        rankedCard,
        regularCard,
        armyBar,
        cgBar,
        fields(['wall_threshold', 'wall_spend_percent']),
        options,
    );

    const battles = home.querySelector('[name=battles]');
    const rankedBattles = home.querySelector('[name=ranked_battles]');
    function syncBattles(restart) {
        for (const [key, input] of [['battles', battles], ['ranked_battles', rankedBattles]]) {
            if (batch && restart && !input.validity.valid) onNumber(key, '1');
            input.disabled = locked || restart;
            input.value = restart ? 1 : numbers[key];
        }
    }
    syncBattles(switches.restart_after_deploy);
    container.replaceChildren(tasks, sellItems, buyItems, capital, home);
}
