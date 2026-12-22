import {byId} from './api.js';

let closeHandler = null;
let initialized = false;
let mode = null;

function requestClose() {
    closeHandler?.();
}

export function initDrawer(onClose) {
    closeHandler = onClose;
    if (initialized) return;
    initialized = true;
    byId('drawer-backdrop').onclick = requestClose;
    byId('drawer-close').onclick = requestClose;
    window.addEventListener('keydown', event => {
        if (event.key !== 'Escape' || byId('drawer').hidden) return;
        if (!byId('lightbox').hidden || document.querySelector('dialog[open]')) return;
        requestClose();
    });
}

export function showDrawer(kind) {
    const opening = byId('drawer').hidden || mode !== kind;
    mode = kind;
    byId('drawer').hidden = false;
    byId('account-detail').hidden = kind !== 'account';
    byId('account-nav').hidden = kind !== 'account';
    byId('batch-form').hidden = kind !== 'batch';
    byId('batch-footer').hidden = kind !== 'batch';
    document.body.classList.add('drawer-open');
    if (opening) {
        byId('drawer').querySelector('.drawer-body').scrollTop = 0;
        byId('drawer-close').focus({preventScroll: true});
    }
    return opening;
}

export function hideDrawer() {
    if (byId('drawer').hidden) return;
    mode = null;
    byId('drawer').hidden = true;
    document.body.classList.remove('drawer-open');
}

export function setDrawerHeader(title, subtitle = '', badge = null) {
    byId('drawer-title').textContent = title;
    byId('drawer-sub').textContent = subtitle;
    byId('drawer-sub').hidden = !subtitle;
    const node = byId('drawer-badge');
    node.hidden = !badge;
    if (badge) {
        node.textContent = badge.text;
        node.className = `badge ${badge.tone || ''}`.trim();
    }
}
