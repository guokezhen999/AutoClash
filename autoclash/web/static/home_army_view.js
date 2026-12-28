import {api, byId, checkbox, element} from './api.js';
import {
    ARMY_CATEGORY_ORDER, armyStylesIssue, armyUnitsIssue, defaultArmyUnits,
    getArmyCatalog, normalizeArmyUnits, setArmyCatalog,
} from './state.js';

let initialized = false;
let currentState = null;

function activePlan() {
    return currentState.styles[currentState.index] ?? currentState.fallback;
}

function showError(message) {
    const node = byId('ha-feedback');
    node.textContent = message || '';
    node.hidden = !message;
}

function portrait(unit) {
    const img = element('img');
    img.src = unit.icon_url;
    img.alt = '';
    img.draggable = false;
    return img;
}

function styleSummary(style) {
    if (!style.match_troops.length) return '待选择识别兵种';
    return (style.mode === 'any' ? '任一 · ' : '全部 · ') + style.match_troops.join('、');
}

function revealActivePlan() {
    byId('ha-style-list').querySelector('[aria-pressed=true]')?.scrollIntoView({
        block: 'nearest', inline: 'nearest',
    });
}

function renderSidebar() {
    const {styles, locked, index} = currentState;
    const list = byId('ha-style-list');
    list.replaceChildren();
    byId('ha-style-count').textContent = styles.length;
    byId('ha-add').disabled = locked;
    byId('ha-up').disabled = locked || index <= 0;
    byId('ha-down').disabled = locked || index < 0 || index >= styles.length - 1;
    byId('ha-remove').disabled = locked;
    function addPlan(i, name, summary) {
        const button = element('button', null, 'ha-plan');
        button.type = 'button';
        button.dataset.index = i;
        button.setAttribute('aria-pressed', String(i === index));
        const text = element('span', null, 'ha-plan-text');
        text.append(element('strong', name), element('small', summary));
        button.append(element('span', i < 0 ? '★' : String(i + 1), 'ha-number'), text);
        button.onclick = () => {
            if (currentState.index === i) return;
            renderPlan(i);
            byId('ha-style-list').querySelector('[aria-pressed=true]').focus({preventScroll: true});
        };
        list.append(button);
    }
    addPlan(-1, '默认方案', '未命中流派时使用');
    styles.forEach((style, i) => addPlan(i, style.name || '未命名流派', styleSummary(style)));
    if (!styles.length) list.append(element('p', '点击「新增流派」设置识别条件和出兵方案。', 'ha-empty'));
    revealActivePlan();
}

function renderPlan(index) {
    currentState.index = index;
    const {styles, locked} = currentState;
    const style = styles[index];
    renderSidebar();
    byId('ha-default').hidden = Boolean(style);
    byId('ha-rule').hidden = !style;
    if (style) {
        const name = byId('ha-name');
        const mode = byId('ha-mode');
        const active = byId('ha-style-list').querySelector('[aria-pressed=true]');
        name.disabled = mode.disabled = locked;
        name.value = style.name;
        mode.value = style.mode || 'all';
        name.oninput = () => {
            style.name = name.value;
            active.querySelector('strong').textContent = name.value.trim() || '未命名流派';
            revealActivePlan();
            showError('');
        };
        mode.onchange = () => {
            style.mode = mode.value;
            active.querySelector('small').textContent = styleSummary(style);
        };
        const conditions = byId('ha-troops');
        conditions.replaceChildren();
        for (const unit of getArmyCatalog().filter(unit => unit.category === 'troop')) {
            const label = element('label');
            const input = checkbox(`识别 ${unit.label}`, style.match_troops.includes(unit.id), checked => {
                const selected = new Set(style.match_troops);
                if (checked) selected.add(unit.id);
                else selected.delete(unit.id);
                style.match_troops = normalizeArmyUnits([...selected]);
                active.querySelector('small').textContent = styleSummary(style);
                showError('');
            });
            input.disabled = locked;
            label.append(input, portrait(unit), unit.label);
            conditions.append(label);
        }
    }
    showError('');
    renderUnitGrid();
    byId('ha-form').querySelector('.ha-editor').scrollTop = 0;
}

function moveStyle(offset) {
    const {styles, index} = currentState;
    const next = index + offset;
    styles.splice(next, 0, styles.splice(index, 1)[0]);
    renderPlan(next);
}

function machines() {
    return getArmyCatalog().filter(unit => unit.category === 'siege');
}

function machineOrder(plan) {
    const ids = machines().filter(unit => plan.deploy_units.includes(unit.id)).map(unit => unit.id);
    return [...new Set([...(plan.siege_priority || []).filter(id => ids.includes(id)), ...ids])];
}

function syncPriority(plan) {
    return plan.siege_priority?.length ? machineOrder(plan) : [];
}

function toggleUnits(ids, checked) {
    const plan = activePlan();
    const selected = new Set(plan.deploy_units);
    for (const id of ids) {
        if (checked) selected.add(id);
        else selected.delete(id);
    }
    plan.deploy_units = normalizeArmyUnits([...selected]);
    showError('');
    renderUnitGrid();
}

function moveMachine(from, to) {
    const plan = activePlan();
    const order = machineOrder(plan);
    if (currentState.locked || from === to || to < 0 || to >= order.length) return;
    const [id] = order.splice(from, 1);
    order.splice(to, 0, id);
    plan.siege_priority = order;
    renderMachines();
    byId('ha-announce').textContent = `${id}已移到第 ${to + 1} 位`;
    byId('ha-priority-list').children[to].querySelector('input').focus({preventScroll: true});
}

function renderMachines() {
    const {locked} = currentState;
    const plan = activePlan();
    const all = machines();
    const order = machineOrder(plan);
    const enabled = byId('ha-priority-enabled');
    const list = byId('ha-priority-list');
    plan.siege_priority = syncPriority(plan);
    enabled.disabled = locked || !order.length;
    enabled.checked = plan.siege_priority.length > 0;
    enabled.onchange = () => {
        plan.siege_priority = enabled.checked ? order : [];
        renderMachines();
    };
    byId('ha-machine-count').textContent = `${order.length} / ${all.length}`;
    byId('ha-priority-hint').textContent = !order.length
        ? '点击卡片选用攻城机器。每场最多使用一台。'
        : enabled.checked
            ? '拖动已选卡片调整优先级，按编号依次尝试。同型机器优先选择左侧。'
            : '按游戏面板从左到右选择。拖动已选卡片即可自定义优先级。';
    list.replaceChildren();
    const ranked = order.map(id => all.find(unit => unit.id === id));
    const available = all.filter(unit => !order.includes(unit.id));
    [...ranked, ...available].forEach((unit, i) => {
        const chosen = i < order.length;
        const row = element('li', null, 'ha-machine');
        const label = element('label');
        const input = checkbox(`攻城机器 ${unit.label}`, chosen, checked => {
            toggleUnits([unit.id], checked);
            const next = [...list.querySelectorAll('input')].find(item => item.value === unit.id);
            next?.focus({preventScroll: true});
        });
        input.value = unit.id;
        input.disabled = locked;
        if (chosen && !locked && order.length > 1) {
            row.dataset.position = i;
            label.title = '拖动排序，或聚焦后用方向键移动';
            input.setAttribute('aria-keyshortcuts', 'ArrowLeft ArrowRight ArrowUp ArrowDown');
            input.onkeydown = event => {
                const delta = {ArrowLeft: -1, ArrowRight: 1, ArrowUp: -1, ArrowDown: 1}[event.key];
                if (!delta) return;
                event.preventDefault();
                moveMachine(i, i + delta);
            };
        }
        const text = element('span', null, 'ha-machine-info');
        const rank = enabled.checked ? (i === 0 ? '1 · 首选' : `${i + 1} · 备选`) : '已选用';
        text.append(element('strong', unit.label), element('small', chosen ? rank : '未选用'));
        label.append(element('span', null, 'ha-grip'), portrait(unit), text, input);
        row.append(label);
        list.append(row);
    });
}

// Pointer events allow the same card to work with a mouse, pen or touch screen.
// Only commit on release over another selected machine. Escape cancels the drag.
function initMachineDrag(dialog) {
    const list = byId('ha-priority-list');
    let drag = null;
    let suppressClick = false;
    function reset() {
        if (!drag) return;
        drag.ghost?.remove();
        drag.row.classList.remove('is-dragging');
        drag.target?.removeAttribute('data-drop');
        if (list.hasPointerCapture(drag.id)) list.releasePointerCapture(drag.id);
        drag = null;
    }
    list.addEventListener('pointerdown', event => {
        const row = event.target.closest('li[data-position]');
        if (!row || event.button !== 0 || !event.isPrimary || event.target.matches('input')) return;
        drag = {row, id: event.pointerId, x: event.clientX, y: event.clientY};
    });
    window.addEventListener('pointermove', event => {
        if (!drag || event.pointerId !== drag.id) return;
        const {row, x, y} = drag;
        if (!row.isConnected) return reset();
        const dx = event.clientX - x;
        const dy = event.clientY - y;
        if (!drag.ghost) {
            if (Math.hypot(dx, dy) < 5) return;
            list.setPointerCapture(drag.id);
            const box = row.getBoundingClientRect();
            const ghost = row.cloneNode(true);
            ghost.classList.add('ha-ghost');
            ghost.setAttribute('aria-hidden', 'true');
            ghost.inert = true;
            Object.assign(ghost.style, {left: box.left + 'px', top: box.top + 'px', width: box.width + 'px'});
            dialog.append(ghost);
            drag.ghost = ghost;
            row.classList.add('is-dragging');
        }
        drag.ghost.style.transform = `translate(${dx}px, ${dy}px) rotate(-2deg)`;
        drag.target?.removeAttribute('data-drop');
        const target = document.elementFromPoint(event.clientX, event.clientY)?.closest('li[data-position]');
        drag.target = target && target !== row && list.contains(target) ? target : null;
        if (drag.target) {
            drag.target.dataset.drop = Number(target.dataset.position) < Number(row.dataset.position) ? 'before' : 'after';
        }
    });
    window.addEventListener('pointerup', event => {
        if (!drag || event.pointerId !== drag.id) return;
        const {row, target, ghost} = drag;
        reset();
        if (!ghost) return;
        suppressClick = true;
        setTimeout(() => { suppressClick = false; }, 0);
        if (target) moveMachine(Number(row.dataset.position), Number(target.dataset.position));
    });
    list.addEventListener('click', event => {
        if (suppressClick) event.preventDefault();
    }, true);
    window.addEventListener('pointercancel', reset);
    window.addEventListener('blur', reset);
    dialog.addEventListener('close', reset);
    dialog.addEventListener('cancel', event => {
        if (drag) {
            event.preventDefault();
            reset();
        }
    });
}

function renderUnitGrid() {
    const container = byId('ha-unit-grid');
    const catalog = getArmyCatalog();
    const locked = currentState.locked;
    const selected = new Set(activePlan().deploy_units);
    container.replaceChildren();
    byId('ha-units-empty').hidden = catalog.length > 0;
    for (const [category, title] of ARMY_CATEGORY_ORDER) {
        if (category === 'siege') continue;
        const units = catalog.filter(unit => unit.category === category);
        if (!units.length) continue;
        const section = element('section', null, 'ha-group');
        const head = element('div', null, 'ha-group-head');
        const count = units.filter(unit => selected.has(unit.id)).length;
        const all = count === units.length;
        const toggle = element('button', all ? '取消全选' : '全选本类', 'plain');
        toggle.type = 'button';
        toggle.disabled = locked;
        toggle.setAttribute('aria-label', title + toggle.textContent);
        toggle.onclick = () => toggleUnits(units.map(unit => unit.id), !all);
        head.append(element('strong', title), element('small', `${count} / ${units.length}`), toggle);
        const grid = element('div', null, 'ha-unit-grid');
        for (const unit of units) {
            const label = element('label', null, 'ha-unit');
            const input = checkbox(`${title} ${unit.label}`, selected.has(unit.id), checked => {
                toggleUnits([unit.id], checked);
                byId('ha-unit-grid').querySelector(`input[value="${CSS.escape(unit.id)}"]`)?.focus({preventScroll: true});
            });
            input.value = unit.id;
            input.disabled = locked;
            label.append(input, portrait(unit), element('span', unit.label));
            grid.append(label);
        }
        section.append(head, grid);
        container.append(section);
    }
    byId('ha-units-count').textContent = `已选 ${selected.size} / ${catalog.length} 项（含攻城机器）`;
    for (const id of ['ha-units-all', 'ha-units-default', 'ha-units-clear']) {
        byId(id).disabled = locked || !catalog.length;
    }
    byId('ha-save').disabled = locked;
    renderMachines();
}

function initHomeArmyView() {
    if (initialized) return;
    initialized = true;

    const dialog = byId('home-army-dialog');
    byId('ha-close').onclick = byId('ha-cancel').onclick = () => dialog.close();
    dialog.addEventListener('close', () => {
        if (dialog.open) return;
        currentState = null;
    });

    initMachineDrag(dialog);
    new ResizeObserver(revealActivePlan).observe(byId('ha-style-list'));
    byId('ha-add').onclick = () => {
        const {styles} = currentState;
        const limited = getArmyCatalog().filter(unit => unit.category === 'limited_troop').map(unit => unit.id);
        styles.push({name: '', mode: 'all', match_troops: [], deploy_units: limited});
        renderPlan(styles.length - 1);
        byId('ha-name').focus();
    };
    byId('ha-up').onclick = () => moveStyle(-1);
    byId('ha-down').onclick = () => moveStyle(1);
    byId('ha-remove').onclick = () => {
        const {styles, index} = currentState;
        styles.splice(index, 1);
        renderPlan(Math.min(index, styles.length - 1));
    };
    byId('ha-units-all').onclick = () => {
        if (!currentState || currentState.locked) return;
        activePlan().deploy_units = getArmyCatalog().map(item => item.id);
        showError('');
        renderUnitGrid();
    };
    byId('ha-units-default').onclick = () => {
        if (!currentState || currentState.locked) return;
        activePlan().deploy_units = defaultArmyUnits();
        activePlan().siege_priority = [];
        showError('');
        renderUnitGrid();
    };
    byId('ha-units-clear').onclick = () => {
        if (!currentState || currentState.locked) return;
        activePlan().deploy_units = [];
        showError('');
        renderUnitGrid();
    };
    byId('ha-units-refresh').onclick = async () => {
        const btn = byId('ha-units-refresh');
        const session = currentState;
        btn.disabled = true;
        try {
            const result = await api('/home-army/catalog');
            if (session !== currentState || !dialog.open) return;
            if (Array.isArray(result?.units)) {
                const prevIds = new Set(getArmyCatalog().map(item => item.id));
                const fallback = session.fallback;
                const defaults = defaultArmyUnits();
                const wasDefault = fallback.deploy_units.length === defaults.length
                    && defaults.every((id, i) => fallback.deploy_units[i] === id);
                setArmyCatalog(result.units);
                const newLimited = result.units
                    .filter(item => item.category === 'limited_troop' && !prevIds.has(item.id))
                    .map(item => item.id);
                fallback.deploy_units = wasDefault
                    ? defaultArmyUnits()
                    : normalizeArmyUnits([...fallback.deploy_units, ...newLimited]);
                for (const style of session.styles) {
                    style.deploy_units = normalizeArmyUnits([...style.deploy_units, ...newLimited]);
                }
                renderPlan(session.index);
            }
        } catch (error) {
            if (session === currentState) showError(error.message || '刷新单位库失败');
        } finally {
            if (session === currentState) btn.disabled = false;
        }
    };

    byId('ha-form').onsubmit = event => {
        event.preventDefault();
        if (!currentState || currentState.locked) return;
        const next = normalizeArmyUnits(currentState.fallback.deploy_units);
        const styles = currentState.styles.map(style => ({
            ...style, name: style.name.trim(), siege_priority: syncPriority(style),
        }));
        const fallbackError = armyUnitsIssue(next);
        const issue = fallbackError ? `默认方案：${fallbackError}` : armyStylesIssue(styles);
        if (issue) {
            showError(issue);
            return;
        }
        const {onSave, fallback} = currentState;
        dialog.close();
        onSave(next, styles, syncPriority(fallback));
    };
}

export function openHomeArmyDialog({
    title = '家乡出兵配置',
    scopeLabel,
    submitLabel,
    value,
    styles = [],
    siegePriority = [],
    locked = false,
    onSave,
}) {
    initHomeArmyView();
    currentState = {
        locked, onSave, styles: structuredClone(styles),
        fallback: {deploy_units: normalizeArmyUnits(value), siege_priority: [...siegePriority]},
    };

    byId('ha-title').textContent = title;
    byId('ha-scope-badge').textContent = scopeLabel;
    byId('ha-units-refresh').disabled = false;
    byId('ha-save').textContent = submitLabel;

    renderPlan(styles.length ? 0 : -1);
    const dialog = byId('home-army-dialog');
    dialog.showModal();
    revealActivePlan();
}
