import {byId} from './api.js';
import {MAX_INT, normalizeAdvancedSearch} from './state.js';

let initialized = false;
let session = null;
let saving = false;

function showError(message) {
    const feedback = byId('adv-feedback');
    feedback.textContent = message || '';
    feedback.hidden = !message;
}

function parseNonNegNumber(raw, {allowFloat = false} = {}) {
    const text = String(raw ?? '').trim();
    if (text === '') return {empty: true, value: null};
    const num = Number(text);
    if (!Number.isFinite(num) || num < 0 || num > MAX_INT) {
        return {empty: false, invalid: true, value: null};
    }
    if (!allowFloat && !Number.isInteger(num)) {
        return {empty: false, invalid: true, value: null};
    }
    return {empty: false, invalid: false, value: num};
}

function syncRuleState(locked) {
    const wChecked = byId('adv-weighted-enabled').checked;
    const cChecked = byId('adv-combo-enabled').checked;
    byId('adv-weighted-enabled').disabled = locked;
    byId('adv-combo-enabled').disabled = locked;

    byId('adv-rule-weighted').classList.toggle('is-on', wChecked);
    byId('adv-rule-weighted').classList.toggle('is-inactive', !wChecked);
    byId('adv-weighted-k').disabled = locked || !wChecked;
    byId('adv-weighted-threshold').disabled = locked || !wChecked;

    byId('adv-rule-combo').classList.toggle('is-on', cChecked);
    byId('adv-rule-combo').classList.toggle('is-inactive', !cChecked);
    byId('adv-combo-ge').disabled = locked || !cChecked;
    byId('adv-combo-dark').disabled = locked || !cChecked;

    byId('adv-save').disabled = locked;
}

function validateAndBuild() {
    const wEnabled = byId('adv-weighted-enabled').checked;
    const cEnabled = byId('adv-combo-enabled').checked;

    const kParsed = parseNonNegNumber(byId('adv-weighted-k').value, {allowFloat: true});
    const wThresholdParsed = parseNonNegNumber(byId('adv-weighted-threshold').value);
    const geParsed = parseNonNegNumber(byId('adv-combo-ge').value);
    const deParsed = parseNonNegNumber(byId('adv-combo-dark').value);

    if (wEnabled) {
        if (kParsed.empty || kParsed.invalid) {
            return {error: '第 1 行系数需为 0 ~ 2147483647 的数字'};
        }
        if (wThresholdParsed.empty || wThresholdParsed.invalid) {
            return {error: '第 1 行右侧需为 0 ~ 2147483647 的整数'};
        }
    }
    if (cEnabled) {
        if (geParsed.empty || geParsed.invalid) {
            return {error: '第 2 行金+水需为 0 ~ 2147483647 的整数'};
        }
        if (deParsed.empty || deParsed.invalid) {
            return {error: '第 2 行黑油需为 0 ~ 2147483647 的整数'};
        }
    }
    if (session?.forceEnable && !wEnabled && !cEnabled) {
        return {error: '请至少勾选一项高级条件'};
    }
    const enabled = (wEnabled || cEnabled)
        ? (session?.forceEnable ? true : Boolean(session?.initialEnabled))
        : false;

    return {
        value: normalizeAdvancedSearch({
            enabled,
            weighted: {
                enabled: wEnabled,
                dark_weight: kParsed.invalid ? null : kParsed.value,
                threshold: wThresholdParsed.invalid ? null : wThresholdParsed.value,
            },
            combo: {
                enabled: cEnabled,
                gold_elixir_threshold: geParsed.invalid ? null : geParsed.value,
                dark_elixir_threshold: deParsed.invalid ? null : deParsed.value,
            },
        }),
    };
}

function initDialog() {
    if (initialized) return;
    initialized = true;

    const dialog = byId('advanced-search-dialog');
    const closeWithoutSave = () => {
        if (dialog.open) dialog.close();
    };

    byId('adv-close').onclick = closeWithoutSave;
    byId('adv-cancel').onclick = closeWithoutSave;
    byId('adv-weighted-enabled').onchange = () => syncRuleState(Boolean(session?.locked));
    byId('adv-combo-enabled').onchange = () => syncRuleState(Boolean(session?.locked));

    dialog.addEventListener('close', () => {
        const current = session;
        const wasSaving = saving;
        session = null;
        saving = false;
        showError('');
        if (!wasSaving && current?.onCancel) current.onCancel();
    });

    byId('adv-form').onsubmit = event => {
        event.preventDefault();
        if (!session || session.locked) return;
        const {value, error} = validateAndBuild();
        if (error) {
            showError(error);
            return;
        }
        const onSave = session.onSave;
        saving = true;
        dialog.close();
        onSave?.(value);
    };
}

export function openAdvancedSearchDialog({
    value,
    locked = false,
    forceEnable = false,
    submitLabel = '保存',
    onSave,
    onCancel,
}) {
    initDialog();
    const adv = normalizeAdvancedSearch(value);
    session = {locked, forceEnable, initialEnabled: adv.enabled, onSave, onCancel};
    saving = false;

    byId('adv-weighted-enabled').checked = adv.weighted.enabled;
    byId('adv-weighted-k').value = adv.weighted.dark_weight ?? '';
    byId('adv-weighted-threshold').value = adv.weighted.threshold ?? '';
    byId('adv-combo-enabled').checked = adv.combo.enabled;
    byId('adv-combo-ge').value = adv.combo.gold_elixir_threshold ?? '';
    byId('adv-combo-dark').value = adv.combo.dark_elixir_threshold ?? '';
    byId('adv-save').textContent = submitLabel;
    showError('');
    syncRuleState(locked);

    const dialog = byId('advanced-search-dialog');
    if (!dialog.open) dialog.showModal();
}
