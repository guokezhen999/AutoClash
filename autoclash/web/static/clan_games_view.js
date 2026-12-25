import {api, byId, element} from './api.js';
import {
    MAX_INT,
    clanGamesIssue,
    getClanGamesCatalog,
    normalizeClanGames,
    setClanGamesCatalog,
} from './state.js';

let initialized = false;
let currentState = null;
let draft = null;

const CATEGORY_ORDER = [
    ['destroy_building', '摧毁建筑'],
    ['kill_hero', '击杀英雄'],
    ['collect_resource', '获得资源'],
    ['attack', '进攻任务'],
];

function groupCatalogTasks(catalog) {
    const groups = new Map();
    for (const [key, label] of CATEGORY_ORDER) {
        groups.set(key, {key, label, tasks: []});
    }
    for (const task of catalog) {
        const key = String(task.category || 'other').trim() || 'other';
        const label = String(task.category_label || '').trim() || (key === 'other' ? '其他任务' : key);
        if (!groups.has(key)) {
            groups.set(key, {key, label, tasks: []});
        }
        groups.get(key).tasks.push(task);
    }
    return [...groups.values()].filter(group => group.tasks.length > 0);
}

function showError(message) {
    const node = byId('cg-feedback');
    node.textContent = message || '';
    node.hidden = !message;
}

function parseOptionalScore(raw) {
    const text = String(raw ?? '').trim();
    if (text === '') return {empty: true, invalid: false, value: null};
    const num = Number(text);
    if (!Number.isInteger(num) || num < 0 || num > MAX_INT) {
        return {empty: false, invalid: true, value: null};
    }
    return {empty: false, invalid: false, value: num};
}

function syncModeUi() {
    if (!currentState || !draft) return;
    const locked = currentState.locked;
    const isAbandonOnly = draft.mode === 'abandon_only';
    const hasMaxScore = String(byId('cg-max-score').value ?? '').trim() !== '';

    byId('cg-enabled').checked = draft.enabled;
    byId('cg-enabled').disabled = locked;
    byId('cg-mode-accept').checked = !isAbandonOnly;
    byId('cg-mode-abandon').checked = isAbandonOnly;
    byId('cg-mode-accept').disabled = locked;
    byId('cg-mode-abandon').disabled = locked;
    byId('cg-mode-card-accept').classList.toggle('is-selected', !isAbandonOnly);
    byId('cg-mode-card-abandon').classList.toggle('is-selected', isAbandonOnly);

    const scoreSection = byId('cg-score-row');
    scoreSection.classList.toggle('is-inactive', isAbandonOnly);
    byId('cg-max-score').disabled = locked || isAbandonOnly;
    byId('cg-after-max-score').disabled = locked || isAbandonOnly || !hasMaxScore;

    byId('cg-tasks-desc').textContent = isAbandonOnly
        ? '勾选要保留的任务'
        : '勾选要接取的任务';

    const catalog = getClanGamesCatalog();
    const selectedCount = draft.tasks.length;
    byId('cg-tasks-count').textContent = `已选 ${selectedCount} / ${catalog.length} 项`;
    byId('cg-tasks-all').disabled = locked || !catalog.length;
    byId('cg-tasks-default').disabled = locked || !catalog.length;
    byId('cg-tasks-clear').disabled = locked || !catalog.length;
    byId('cg-save').disabled = locked;
}

function renderTaskGrid() {
    const container = byId('cg-task-grid');
    const empty = byId('cg-tasks-empty');
    const catalog = getClanGamesCatalog();
    const locked = Boolean(currentState?.locked);
    const selected = new Set(draft?.tasks || []);

    container.replaceChildren();
    empty.hidden = catalog.length > 0;

    for (const group of groupCatalogTasks(catalog)) {
        const section = element('section', null, 'cg-task-group');
        const head = element('div', null, 'cg-group-head');
        const titleWrap = element('div', null, 'cg-group-title');
        const title = element('h3', group.label);
        const countBadge = element('span', null, 'cg-group-count muted');
        titleWrap.append(title, countBadge);

        const toggleBtn = element('button', null, 'plain cg-group-toggle');
        toggleBtn.type = 'button';
        toggleBtn.disabled = locked;
        head.append(titleWrap, toggleBtn);

        const grid = element('div', null, 'cg-task-grid');

        const syncGroupHead = () => {
            const groupSelected = group.tasks.filter(task => selected.has(task.id)).length;
            const allSelected = groupSelected === group.tasks.length;
            countBadge.textContent = `${groupSelected} / ${group.tasks.length}`;
            toggleBtn.textContent = allSelected ? '取消全选' : '全选本类';
        };

        toggleBtn.onclick = () => {
            if (!draft || currentState?.locked) return;
            const allSelected = group.tasks.every(task => selected.has(task.id));
            for (const task of group.tasks) {
                if (allSelected) selected.delete(task.id);
                else selected.add(task.id);
            }
            draft.tasks = catalog.filter(item => selected.has(item.id)).map(item => item.id);
            showError('');
            renderTaskGrid();
        };

        for (const task of group.tasks) {
            const isChecked = selected.has(task.id);
            const card = element('label', null, `cg-task-card${isChecked ? ' is-selected' : ''}`);
            const input = element('input');
            input.type = 'checkbox';
            input.checked = isChecked;
            input.disabled = locked;
            input.setAttribute('aria-label', task.label);
            input.onchange = () => {
                if (input.checked) selected.add(task.id);
                else selected.delete(task.id);
                draft.tasks = catalog.filter(item => selected.has(item.id)).map(item => item.id);
                card.classList.toggle('is-selected', input.checked);
                showError('');
                syncGroupHead();
                syncModeUi();
            };

            const thumb = element('div', null, 'cg-task-thumb');
            const img = element('img');
            img.src = task.icon_url;
            img.alt = task.label;
            img.loading = 'lazy';
            thumb.append(img);

            const info = element('div', null, 'cg-task-info');
            info.append(
                element('strong', task.label),
                element('code', task.id),
            );

            card.append(input, thumb, info);
            grid.append(card);
        }

        syncGroupHead();
        section.append(head, grid);
        container.append(section);
    }
    syncModeUi();
}

function buildValidatedConfig() {
    const parsed = parseOptionalScore(byId('cg-max-score').value);
    if (parsed.invalid) {
        return {error: `积分上限需为 0 ~ ${MAX_INT} 的整数`};
    }
    const next = normalizeClanGames({
        enabled: byId('cg-enabled').checked,
        mode: byId('cg-mode-abandon').checked ? 'abandon_only' : 'accept',
        max_score: parsed.value,
        after_max_score: byId('cg-after-max-score').value,
        tasks: draft.tasks,
    });
    const issue = clanGamesIssue(next);
    if (issue) return {error: issue};
    return {value: next};
}

function initClanGamesView() {
    if (initialized) return;
    initialized = true;

    const dialog = byId('clan-games-dialog');
    byId('cg-close').onclick = byId('cg-cancel').onclick = () => dialog.close();
    dialog.addEventListener('close', () => {
        if (dialog.open) return;
        currentState = null;
        draft = null;
    });

    byId('cg-enabled').onchange = () => {
        if (!draft) return;
        draft.enabled = byId('cg-enabled').checked;
        showError('');
        syncModeUi();
    };
    byId('cg-mode-accept').onchange = () => {
        if (!draft || !byId('cg-mode-accept').checked) return;
        draft.mode = 'accept';
        showError('');
        syncModeUi();
    };
    byId('cg-mode-abandon').onchange = () => {
        if (!draft || !byId('cg-mode-abandon').checked) return;
        draft.mode = 'abandon_only';
        showError('');
        syncModeUi();
    };
    byId('cg-max-score').oninput = () => {
        showError('');
        syncModeUi();
    };
    byId('cg-after-max-score').onchange = () => {
        if (!draft) return;
        draft.after_max_score = byId('cg-after-max-score').value;
        showError('');
    };

    byId('cg-tasks-all').onclick = () => {
        if (!draft || currentState?.locked) return;
        draft.tasks = getClanGamesCatalog().map(item => item.id);
        showError('');
        renderTaskGrid();
    };
    byId('cg-tasks-default').onclick = () => {
        if (!draft || currentState?.locked) return;
        draft.tasks = getClanGamesCatalog().filter(item => item.default !== false).map(item => item.id);
        showError('');
        renderTaskGrid();
    };
    byId('cg-tasks-clear').onclick = () => {
        if (!draft || currentState?.locked) return;
        draft.tasks = [];
        showError('');
        renderTaskGrid();
    };
    byId('cg-tasks-refresh').onclick = async () => {
        const btn = byId('cg-tasks-refresh');
        const session = currentState;
        btn.disabled = true;
        try {
            const result = await api('/clan-games/catalog');
            if (session !== currentState || !dialog.open) return;
            if (Array.isArray(result?.tasks)) {
                const prevIds = new Set(getClanGamesCatalog().map(item => item.id));
                const wasAllSelected = prevIds.size > 0 && draft && draft.tasks.length === prevIds.size;
                setClanGamesCatalog(result.tasks);
                if (draft) {
                    const valid = new Set(result.tasks.map(item => item.id));
                    const kept = new Set(draft.tasks.filter(id => valid.has(id)));
                    for (const item of result.tasks) {
                        if (item.default !== false && (!prevIds.has(item.id) || wasAllSelected)) {
                            kept.add(item.id);
                        }
                    }
                    draft.tasks = result.tasks.filter(item => kept.has(item.id)).map(item => item.id);
                }
                renderTaskGrid();
            }
        } catch (error) {
            if (session === currentState) showError(error.message || '刷新任务列表失败');
        } finally {
            if (session === currentState) btn.disabled = false;
        }
    };

    byId('cg-form').onsubmit = event => {
        event.preventDefault();
        if (!currentState || currentState.locked) return;
        const {value, error} = buildValidatedConfig();
        if (error) {
            showError(error);
            return;
        }
        const {onSave} = currentState;
        dialog.close();
        onSave(value);
    };
}

export function openClanGamesDialog({
    scopeLabel,
    submitLabel,
    value,
    locked = false,
    onSave,
}) {
    initClanGamesView();
    currentState = {locked, onSave};
    draft = normalizeClanGames(value);

    byId('cg-scope-badge').textContent = scopeLabel;
    byId('cg-tasks-refresh').disabled = false;
    byId('cg-save').textContent = submitLabel;

    byId('cg-max-score').value = draft.max_score ?? '';
    byId('cg-after-max-score').value = draft.after_max_score;
    showError('');
    renderTaskGrid();
    const dialog = byId('clan-games-dialog');
    dialog.showModal();
    dialog.querySelector('.dialog-body').scrollTop = 0;
}
