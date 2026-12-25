"""Shared resource keys and advanced opponent-search configuration validation."""

import math

RESOURCES = ('gold', 'elixir', 'dark_elixir')


def clean_non_neg_number(value, *, allow_float=False):
    if value is None or isinstance(value, bool):
        return None
    if allow_float:
        if isinstance(value, (int, float)) and math.isfinite(value) and value >= 0:
            return value
        return None
    if isinstance(value, int) and value >= 0:
        return value
    return None


def weighted_condition_issue(enabled, dark_weight, threshold):
    if enabled and (clean_non_neg_number(dark_weight, allow_float=True) is None
                    or clean_non_neg_number(threshold) is None):
        return '启用条件 1 时请填写黑油系数 k 和总资源阈值'
    return None


def combo_condition_issue(enabled, gold_elixir_threshold, dark_elixir_threshold):
    if enabled and (clean_non_neg_number(gold_elixir_threshold) is None
                    or clean_non_neg_number(dark_elixir_threshold) is None):
        return '启用条件 2 时请填写金+水阈值和黑油阈值'
    return None


def normalize_advanced_search(raw):
    data = raw if isinstance(raw, dict) else {}
    weighted = data.get('weighted') if isinstance(data.get('weighted'), dict) else {}
    combo = data.get('combo') if isinstance(data.get('combo'), dict) else {}
    return {
        'enabled': bool(data.get('enabled', False)),
        'weighted': {
            'enabled': bool(weighted.get('enabled', False)),
            'dark_weight': clean_non_neg_number(weighted.get('dark_weight'), allow_float=True),
            'threshold': clean_non_neg_number(weighted.get('threshold')),
        },
        'combo': {
            'enabled': bool(combo.get('enabled', False)),
            'gold_elixir_threshold': clean_non_neg_number(combo.get('gold_elixir_threshold')),
            'dark_elixir_threshold': clean_non_neg_number(combo.get('dark_elixir_threshold')),
        },
    }


def has_active_advanced_search(advanced_search):
    adv = normalize_advanced_search(advanced_search)
    if not adv['enabled']:
        return False
    w = adv['weighted']
    c = adv['combo']
    weighted_ok = w['enabled'] and w['dark_weight'] is not None and w['threshold'] is not None
    combo_ok = c['enabled'] and c['gold_elixir_threshold'] is not None and c['dark_elixir_threshold'] is not None
    return weighted_ok or combo_ok


def advanced_search_issue(advanced_search):
    adv = normalize_advanced_search(advanced_search)
    if not adv['enabled']:
        return None
    w = adv['weighted']
    c = adv['combo']
    issue = weighted_condition_issue(w['enabled'], w['dark_weight'], w['threshold'])
    if issue:
        return issue
    issue = combo_condition_issue(c['enabled'], c['gold_elixir_threshold'], c['dark_elixir_threshold'])
    if issue:
        return issue
    if not w['enabled'] and not c['enabled']:
        return '已启用高级条件，请至少勾选并填写一项高级条件'
    return None


def prepare_advanced_search(advanced_search):
    adv = normalize_advanced_search(advanced_search)
    if not adv['enabled']:
        return None
    issue = advanced_search_issue(adv)
    if issue:
        raise ValueError(issue)
    active = {}
    if adv['weighted']['enabled']:
        active['weighted'] = {
            'dark_weight': adv['weighted']['dark_weight'],
            'threshold': adv['weighted']['threshold'],
        }
    if adv['combo']['enabled']:
        active['combo'] = {
            'gold_elixir_threshold': adv['combo']['gold_elixir_threshold'],
            'dark_elixir_threshold': adv['combo']['dark_elixir_threshold'],
        }
    return active
