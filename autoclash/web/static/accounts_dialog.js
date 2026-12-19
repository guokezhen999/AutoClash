import {api, byId, element} from './api.js';

let ctx = null;
let draft = [];
let saving = false;
let feedback = {text: '', tone: ''};

function dialog() {
    return byId('accounts-dialog');
}

export function isAccountsDialogBusy() {
    return saving;
}

function setFeedback(text = '', tone = '') {
    feedback = {text, tone};
    const node = byId('ad-feedback');
    node.textContent = text;
    node.hidden = !text;
    node.className = `dialog-feedback${tone ? ` ${tone}` : ''}`;
}

function renderRows() {
    const list = byId('ad-list');
    list.replaceChildren();
    byId('ad-empty').hidden = draft.length > 0;

    draft.forEach((item, index) => {
        const row = element('div', null, 'account-edit-row');

        const order = element('div', null, 'account-edit-order');
        const up = element('button', '↑', 'mini-btn');
        up.type = 'button';
        up.title = '上移';
        up.setAttribute('aria-label', `上移第 ${index + 1} 个账号`);
        up.disabled = saving || index === 0;
        up.onclick = () => {
            if (index <= 0 || saving) return;
            [draft[index - 1], draft[index]] = [draft[index], draft[index - 1]];
            renderRows();
        };
        const down = element('button', '↓', 'mini-btn');
        down.type = 'button';
        down.title = '下移';
        down.setAttribute('aria-label', `下移第 ${index + 1} 个账号`);
        down.disabled = saving || index === draft.length - 1;
        down.onclick = () => {
            if (index >= draft.length - 1 || saving) return;
            [draft[index], draft[index + 1]] = [draft[index + 1], draft[index]];
            renderRows();
        };
        order.append(up, down);

        const nameInput = element('input');
        nameInput.type = 'text';
        nameInput.className = 'ae-name';
        nameInput.placeholder = 'Supercell ID 名称（必填）';
        nameInput.maxLength = 128;
        nameInput.required = true;
        nameInput.disabled = saving;
        nameInput.value = item.name;
        nameInput.oninput = () => {
            item.name = nameInput.value;
        };

        const villageInput = element('input');
        villageInput.type = 'text';
        villageInput.className = 'ae-village';
        villageInput.placeholder = '村庄名（可选）';
        villageInput.maxLength = 128;
        villageInput.disabled = saving;
        villageInput.value = item.village;
        villageInput.oninput = () => {
            item.village = villageInput.value;
        };

        const hallInput = element('input');
        hallInput.type = 'number';
        hallInput.className = 'ae-hall';
        hallInput.placeholder = '大本';
        hallInput.min = 1;
        hallInput.max = 99;
        hallInput.step = 1;
        hallInput.disabled = saving;
        hallInput.value = item.town_hall;
        hallInput.oninput = () => {
            item.town_hall = hallInput.value;
        };

        const remove = element('button', '删除', 'mini-btn danger-ghost');
        remove.type = 'button';
        remove.disabled = saving;
        remove.onclick = () => {
            if (saving) return;
            draft.splice(index, 1);
            renderRows();
        };

        row.append(order, nameInput, villageInput, hallInput, remove);
        list.append(row);
    });

    byId('ad-count').textContent = `共 ${draft.length} 个账号`;
    byId('ad-add').disabled = saving;
    byId('ad-save').disabled = saving;
    byId('ad-cancel').disabled = saving;
}

function addRow() {
    if (saving) return;
    draft.push({id: null, name: '', village: '', town_hall: ''});
    renderRows();
    const inputs = byId('ad-list').querySelectorAll('input.ae-name');
    inputs[inputs.length - 1]?.focus();
}

function validateAndBuild() {
    const seen = new Set();
    const accounts = [];
    for (let i = 0; i < draft.length; i++) {
        const raw = draft[i];
        const name = raw.name.trim();
        if (!name) {
            return {ok: false, error: `第 ${i + 1} 行账号名称不能为空`};
        }
        if (seen.has(name)) {
            return {ok: false, error: `账号名称重复：${name}`};
        }
        seen.add(name);
        const village = raw.village.trim() || null;
        let townHall = null;
        const hallText = String(raw.town_hall ?? '').trim();
        if (hallText) {
            const parsed = Number(hallText);
            if (!Number.isInteger(parsed) || parsed < 1 || parsed > 99) {
                return {ok: false, error: `「${name}」的大本等级需为 1 ~ 99 的整数`};
            }
            townHall = parsed;
        }
        accounts.push({
            id: raw.id ?? null,
            name,
            village,
            town_hall: townHall,
        });
    }
    return {ok: true, accounts};
}

async function save(event) {
    event.preventDefault();
    const view = ctx.current();
    if (!view || saving || view.device.busy || view.action || view.pending > 0) return;

    const built = validateAndBuild();
    if (!built.ok) {
        setFeedback(built.error, 'error');
        return;
    }

    saving = true;
    ctx.bump();
    setFeedback('');
    renderRows();
    ctx.refreshUi();
    try {
        const result = await api(`${view.path}/accounts`, 'PUT', {
            config_version: view.data.config_version ?? 0,
            accounts: built.accounts,
        });
        dialog().close();
        ctx.afterSave(view, result);
    } catch (error) {
        setFeedback(error.message, 'error');
    } finally {
        saving = false;
        ctx.bump();
        if (dialog().open) renderRows();
        ctx.refreshUi();
    }
}

export function openAccountsDialog() {
    const view = ctx?.current();
    if (!view || view.device.busy || view.action || view.pending > 0 || view.loading) return;
    draft = (view.data.accounts || []).map(item => ({
        id: item.id,
        name: item.name || '',
        village: item.village || '',
        town_hall: item.town_hall != null ? String(item.town_hall) : '',
    }));
    setFeedback('');
    renderRows();
    if (!dialog().open) dialog().showModal();
    if (!draft.length) addRow();
}

export function closeAccountsDialog() {
    if (dialog().open) dialog().close();
}

export function initAccountsDialog(context) {
    ctx = context;
    const dlg = dialog();
    byId('ad-close').onclick = () => dlg.close();
    byId('ad-cancel').onclick = () => dlg.close();
    dlg.onclick = event => {
        if (event.target === dlg && !saving) dlg.close();
    };
    byId('ad-add').onclick = addRow;
    byId('accounts-form').onsubmit = save;
}
