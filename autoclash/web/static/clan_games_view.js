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
        ? '勾选要保留的目标任务；不在勾选范围内的任务将被随机接取并放弃。'
        : '勾选需要接收的竞赛任务；当前页面无匹配任务时，将随机点击一项并放弃。';

    const catalog = getClanGamesCatalog();
    const selectedCount = draft.tasks.length;
    byId('cg-tasks-count').textContent = `已选 ${selectedCount} / ${catalog.length} 项`;
    byId('cg-tasks-all').disabled = locked || !catalog.length;
    byId('cg-tasks-default').disabled = locked || !catalog.length;
    byId('cg-tasks-clear').disabled = locked || !catalog.length;
    byId('cg-save').disabled = locked;
}

function renderTaskGrid() {
    const grid = byId('cg-task-grid');
    const empty = byId('cg-tasks-empty');
    const catalog = getClanGamesCatalog();
    const locked = Boolean(currentState?.locked);
    const selected = new Set(draft?.tasks || []);

    grid.replaceChildren();
    empty.hidden = catalog.length > 0;

    for (const task of catalog) {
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

    byId('cg-back').onclick = () => currentState?.onBack();
    byId('cg-cancel').onclick = () => currentState?.onBack();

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
        draft.tasks = getClanGamesCatalog().filter(item => item.default).map(item => item.id);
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
        btn.disabled = true;
        try {
            const result = await api('/clan-games/catalog');
            if (Array.isArray(result?.tasks)) {
                setClanGamesCatalog(result.tasks);
                if (draft) {
                    const valid = new Set(result.tasks.map(item => item.id));
                    draft.tasks = draft.tasks.filter(id => valid.has(id));
                }
                renderTaskGrid();
            }
        } catch (error) {
            showError(error.message || '刷新任务列表失败');
        } finally {
            btn.disabled = false;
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
        currentState.onSave(value);
    };
}

export function renderClanGamesView({
    scopeLabel,
    subtitle,
    backLabel,
    submitLabel,
    value,
    locked = false,
    onSave,
    onBack,
}) {
    initClanGamesView();
    currentState = {locked, onSave, onBack};
    draft = normalizeClanGames(value);

    byId('cg-scope-badge').textContent = scopeLabel;
    byId('cg-sub').textContent = subtitle;
    byId('cg-back-label').textContent = backLabel;
    byId('cg-save').textContent = submitLabel;

    byId('cg-max-score').value = draft.max_score ?? '';
    byId('cg-after-max-score').value = draft.after_max_score;
    showError('');
    renderTaskGrid();
}
