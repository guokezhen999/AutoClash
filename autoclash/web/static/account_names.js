import {byId, element} from './api.js';

const STORAGE_KEY = 'autoclash:accountNameMode';
let mode = 'id';

export function accountName({name, village}) {
    return mode === 'village' && village?.trim() || name;
}

function alternateName(account) {
    const village = account.village?.trim();
    if (!village || village === account.name) return '';
    return mode === 'village' ? account.name : village;
}

export function accountSubtitle(account) {
    const hall = account.town_hall ? `${account.town_hall} 本` : '大本营未知';
    return [alternateName(account), hall, account.tag].filter(Boolean).join(' · ');
}

function updateLabel(label) {
    label.textContent = accountName(label.dataset);
    label.title = alternateName(label.dataset);
}

export function accountLabel(name, village, className) {
    const label = element('span', name, className);
    if (village && village !== name) {
        label.dataset.name = name;
        label.dataset.village = village;
        updateLabel(label);
    }
    return label;
}

export function initAccountNames(onChange) {
    const buttons = byId('account-name-mode').querySelectorAll('button');
    const syncButtons = () => {
        for (const button of buttons) button.setAttribute('aria-pressed', String(mode === button.dataset.mode));
    };
    try {
        if (localStorage.getItem(STORAGE_KEY) === 'village') mode = 'village';
    } catch {}
    syncButtons();
    for (const button of buttons) {
        button.onclick = () => {
            if (mode === button.dataset.mode) return;
            mode = button.dataset.mode;
            try {
                localStorage.setItem(STORAGE_KEY, mode);
            } catch {}
            syncButtons();
            document.querySelectorAll('[data-name][data-village]').forEach(updateLabel);
            onChange();
        };
    }
}
