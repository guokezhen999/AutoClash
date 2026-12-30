"""Convert official API responses into the records used by search and snapshots."""

from __future__ import annotations

import re
from datetime import datetime, timezone
from typing import Any

from autoclash.search.catalog import PET_SET, SUPER_TROOP_NAMES, WAR_STATE_LABELS

_TAG_RE = re.compile(r'^#[0-9A-Z]{3,16}$')


def normalize_tag(raw: str) -> str:
    value = (raw or '').strip().upper()
    if not value:
        raise ValueError('标签不能为空')
    if not value.startswith('#'):
        value = '#' + value
    if not _TAG_RE.fullmatch(value):
        raise ValueError(f'标签格式无效：{raw}（应如 #QRYU2892P）')
    return value


def parse_coc_time(text: str | None) -> str | None:
    """Convert CoC API timestamp '20261225T155312.000Z' to ISO-8601 UTC."""
    if not text:
        return None
    try:
        dt = datetime.strptime(text, '%Y%m%dT%H%M%S.%fZ').replace(tzinfo=timezone.utc)
        return dt.isoformat()
    except ValueError:
        return text


def _optional_int(value: Any) -> int | None:
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, str) and not value.strip():
        return None
    return int(value)


def _optional_tag(value: Any) -> str | None:
    if not isinstance(value, str):
        return None
    cleaned = value.strip().upper()
    if not cleaned or cleaned in ('#0', '0'):
        return None
    return cleaned if cleaned.startswith('#') else f'#{cleaned}'


def _normalize_legend_season(raw_season: Any) -> dict[str, Any] | None:
    if not isinstance(raw_season, dict) or not raw_season:
        return None
    season: dict[str, Any] = {}
    season_id = raw_season.get('id')
    if season_id is not None and str(season_id).strip():
        season['id'] = str(season_id).strip()
    rank = _optional_int(raw_season.get('rank'))
    if rank is not None:
        season['rank'] = rank
    trophies = _optional_int(raw_season.get('trophies'))
    if trophies is not None:
        season['trophies'] = trophies
    return season or None


def _normalize_legend_statistics(raw: dict[str, Any]) -> dict[str, Any] | None:
    raw_stats = raw.get('legendStatistics')
    if not isinstance(raw_stats, dict) or not raw_stats:
        return None
    stats: dict[str, Any] = {}
    legend_trophies = _optional_int(raw_stats.get('legendTrophies'))
    if legend_trophies is not None:
        stats['legend_trophies'] = legend_trophies
    for dst_key, src_keys in (
        ('current_season', ('currentSeason',)),
        ('previous_season', ('previousSeason',)),
        ('best_season', ('bestSeason',)),
        ('previous_builder_base_season', ('previousBuilderBaseSeason', 'previousVersusSeason')),
        ('best_builder_base_season', ('bestBuilderBaseSeason', 'bestVersusSeason')),
    ):
        raw_season = next((raw_stats.get(k) for k in src_keys if raw_stats.get(k)), None)
        normalized = _normalize_legend_season(raw_season)
        if normalized is not None:
            stats[dst_key] = normalized
    return stats or None


def _normalize_ranked_league(raw: dict[str, Any]) -> dict[str, Any] | None:
    league_tier = raw.get('leagueTier') if isinstance(raw.get('leagueTier'), dict) else {}
    data: dict[str, Any] = {}
    tier_id = _optional_int(league_tier.get('id'))
    if tier_id is not None:
        data['tier_id'] = tier_id
    tier_name = league_tier.get('name')
    if isinstance(tier_name, str) and tier_name.strip():
        data['tier_name'] = tier_name.strip()
    for dst_key, src_key in (
        ('current_group_tag', 'currentLeagueGroupTag'),
        ('previous_group_tag', 'previousLeagueGroupTag'),
    ):
        tag = _optional_tag(raw.get(src_key))
        if tag is not None:
            data[dst_key] = tag
    for dst_key, src_key in (
        ('current_season_id', 'currentLeagueSeasonId'),
        ('previous_season_id', 'previousLeagueSeasonId'),
    ):
        season_id = _optional_int(raw.get(src_key))
        if season_id is not None:
            data[dst_key] = season_id
    return data or None


def normalize_player_payload(raw: dict[str, Any]) -> dict[str, Any]:
    """Normalize raw CoC Official API v1 /players/{tag} response."""
    heroes: dict[str, dict[str, Any]] = {}
    builder_heroes: dict[str, dict[str, Any]] = {}
    equipped_by_hero: dict[str, list[str]] = {}
    home_heroes_sum = 0
    builder_heroes_sum = 0

    for item in raw.get('heroes') or []:
        name = item.get('name')
        if not name:
            continue
        level = int(item.get('level') or 0)
        max_level = int(item.get('maxLevel') or 0)
        village = item.get('village') or 'home'
        entry = {'level': level, 'max_level': max_level}
        if village == 'builderBase':
            builder_heroes[name] = entry
            builder_heroes_sum += level
        else:
            heroes[name] = entry
            home_heroes_sum += level
            equipped_by_hero[name] = [
                eq['name'] for eq in (item.get('equipment') or []) if isinstance(eq, dict) and eq.get('name')
            ]

    troops: dict[str, dict[str, Any]] = {}
    pets: dict[str, dict[str, Any]] = {}
    super_troops: dict[str, dict[str, Any]] = {}
    builder_troops: dict[str, dict[str, Any]] = {}

    for item in raw.get('troops') or []:
        name = item.get('name')
        if not name:
            continue
        level = int(item.get('level') or 0)
        max_level = int(item.get('maxLevel') or 0)
        village = item.get('village') or 'home'
        entry = {'level': level, 'max_level': max_level}
        if village == 'builderBase':
            builder_troops[name] = entry
        elif name in PET_SET:
            pets[name] = entry
        elif 'superTroopIsActive' in item or name in SUPER_TROOP_NAMES:
            entry['active'] = bool(item.get('superTroopIsActive'))
            super_troops[name] = entry
        else:
            troops[name] = entry

    spells: dict[str, dict[str, Any]] = {}
    for item in raw.get('spells') or []:
        name = item.get('name')
        if not name:
            continue
        spells[name] = {
            'level': int(item.get('level') or 0),
            'max_level': int(item.get('maxLevel') or 0),
        }

    equipments: dict[str, dict[str, Any]] = {}
    for item in raw.get('heroEquipment') or []:
        name = item.get('name')
        if not name:
            continue
        equipments[name] = {
            'level': int(item.get('level') or 0),
            'max_level': int(item.get('maxLevel') or 0),
        }

    achievements: dict[str, dict[str, Any]] = {}
    capital_from_ach = 0
    for item in raw.get('achievements') or []:
        name = item.get('name')
        if not name:
            continue
        val = int(item.get('value') or 0)
        achievements[name] = {
            'value': val,
            'target': int(item.get('target') or 0),
            'stars': int(item.get('stars') or 0),
            'village': item.get('village') or 'home',
        }
        if name == 'Most Valuable Clanmate':
            capital_from_ach = val

    clan = raw.get('clan') or {}
    clan_badge = (clan.get('badgeUrls') or {}).get('medium') or (clan.get('badgeUrls') or {}).get('small')
    league_name, league_icon = _extract_league(raw)
    legend_statistics = _normalize_legend_statistics(raw)
    ranked_league = _normalize_ranked_league(raw)
    capital_gold = int(raw.get('clanCapitalContributions') or capital_from_ach or 0)

    payload = {
        'heroes': heroes,
        'troops': troops,
        'super_troops': super_troops,
        'spells': spells,
        'pets': pets,
        'equipments': equipments,
        'equipped': equipped_by_hero,
        'builder_heroes': builder_heroes,
        'builder_troops': builder_troops,
        'achievements': achievements,
        'legend_statistics': legend_statistics,
        'ranked_league': ranked_league,
        'war_preference': raw.get('warPreference'),
        'builder_league': (raw.get('builderBaseLeague') or {}).get('name'),
        'labels': [
            {'name': lb.get('name'), 'icon': (lb.get('iconUrls') or {}).get('small')}
            for lb in (raw.get('labels') or []) if isinstance(lb, dict)
        ],
    }

    return {
        'tag': normalize_tag(raw.get('tag', '')),
        'name': raw.get('name') or '',
        'exp_level': int(raw.get('expLevel') or 0),
        'town_hall': int(raw.get('townHallLevel') or 0),
        'town_hall_weapon': int(raw.get('townHallWeaponLevel') or 0),
        'builder_hall': int(raw.get('builderHallLevel') or 0),
        'clan_name': clan.get('name') or None,
        'clan_tag': clan.get('tag') or None,
        'clan_badge_url': clan_badge,
        'role': raw.get('role') or None,
        'war_stars': int(raw.get('warStars') or 0),
        'trophies': int(raw.get('trophies') or 0),
        'best_trophies': int(raw.get('bestTrophies') or 0),
        'legend_trophies': int((legend_statistics or {}).get('legend_trophies') or 0),
        'league_name': league_name,
        'league_icon_url': league_icon,
        'builder_base_trophies': int(raw.get('builderBaseTrophies') or 0),
        'best_builder_base_trophies': int(raw.get('bestBuilderBaseTrophies') or 0),
        'donations': int(raw.get('donations') or 0),
        'received': int(raw.get('donationsReceived') or 0),
        'attack_wins': int(raw.get('attackWins') or 0),
        'defense_wins': int(raw.get('defenseWins') or 0),
        'capital_gold': capital_gold,
        'home_heroes_sum': home_heroes_sum,
        'builder_heroes_sum': builder_heroes_sum,
        'payload': payload,
    }


def _extract_league(raw: dict[str, Any]) -> tuple[str, str | None]:
    league_tier = raw.get('leagueTier') or {}
    league = raw.get('league') or {}
    league_name = league_tier.get('name') or league.get('name') or ''
    league_icon = (
        (league_tier.get('iconUrls') or {}).get('small')
        or (league.get('iconUrls') or {}).get('small')
        or (league.get('iconUrls') or {}).get('tiny')
    )
    return league_name, league_icon


def _normalize_member_summary(m: dict[str, Any]) -> dict[str, Any]:
    league_name, league_icon = _extract_league(m)
    return {
        'tag': m.get('tag'),
        'name': m.get('name'),
        'role': m.get('role'),
        'town_hall': int(m.get('townHallLevel') or 0),
        'exp_level': int(m.get('expLevel') or 0),
        'league_name': league_name,
        'league_icon_url': league_icon,
        'trophies': int(m.get('trophies') or 0),
        'donations': int(m.get('donations') or 0),
        'received': int(m.get('donationsReceived') or 0),
        'clan_rank': int(m.get('clanRank') or 0),
    }


def _normalize_required_league_tier(raw: dict[str, Any]) -> dict[str, Any] | None:
    tier = raw.get('requiredLeagueTier')
    if not isinstance(tier, dict):
        return None
    tier_id = _optional_int(tier.get('id'))
    name = tier.get('name') or None
    icons = tier.get('iconUrls') if isinstance(tier.get('iconUrls'), dict) else {}
    icon = icons.get('small') or icons.get('large') or None
    result = {
        k: v for k, v in (
            ('id', tier_id),
            ('name', name),
            ('icon', icon),
        ) if v is not None
    }
    return result or None


def normalize_clan_payload(raw: dict[str, Any]) -> dict[str, Any]:
    """Normalize raw CoC Official API v1 /clans/{tag} response."""
    badge = (raw.get('badgeUrls') or {}).get('medium') or (raw.get('badgeUrls') or {}).get('small')
    war_league = (raw.get('warLeague') or {}).get('name') or '未排名'
    location = (raw.get('location') or {}).get('name') or '未设置'
    capital = raw.get('clanCapital') or {}
    districts = capital.get('districts') or []
    peak_level = int(capital.get('capitalHallLevel') or (districts[0].get('districtHallLevel') if districts else 0) or 0)
    member_tags = [m.get('tag') for m in (raw.get('memberList') or []) if isinstance(m, dict) and m.get('tag')]

    return {
        'tag': normalize_tag(raw.get('tag', '')),
        'name': raw.get('name') or '',
        'level': int(raw.get('clanLevel') or 0),
        'member_count': int(raw.get('members') or len(member_tags)),
        'war_league': war_league,
        'points': int(raw.get('clanPoints') or 0),
        'builder_base_points': int(raw.get('clanBuilderBasePoints') or 0),
        'capital_peak_level': peak_level,
        'capital_points': int(raw.get('clanCapitalPoints') or 0),
        'war_frequency': raw.get('warFrequency') or 'unknown',
        'war_win_streak': int(raw.get('warWinStreak') or 0),
        'war_wins': int(raw.get('warWins') or 0),
        'war_losses': int(raw.get('warLosses') or 0),
        'war_ties': int(raw.get('warTies') or 0),
        'location': location,
        'clan_type': raw.get('type') or 'open',
        'required_trophies': int(raw.get('requiredTrophies') or 0),
        'required_builder_base_trophies': int(raw.get('requiredBuilderBaseTrophies') or 0),
        'required_townhall': int(raw.get('requiredTownhallLevel') or 0),
        'public_war_log': bool(raw.get('isWarLogPublic')),
        'description': raw.get('description') or '',
        'badge_url': badge,
        'member_tags': member_tags,
        'payload': {
            'districts': [
                {'name': d.get('name'), 'level': int(d.get('districtHallLevel') or 0)}
                for d in districts if isinstance(d, dict)
            ],
            'capital_league': (raw.get('capitalLeague') or {}).get('name'),
            'required_league_tier': _normalize_required_league_tier(raw),
            'labels': [
                {'name': lb.get('name'), 'icon': (lb.get('iconUrls') or {}).get('small')}
                for lb in (raw.get('labels') or []) if isinstance(lb, dict)
            ],
            'member_summary': [
                _normalize_member_summary(m)
                for m in raw['memberList'] if isinstance(m, dict)
            ] if isinstance(raw.get('memberList'), list) else None,
        },
    }


def normalize_war_payload(raw: dict[str, Any], *, is_cwl: bool = False, cwl_round: int | None = None) -> dict[str, Any]:
    """Normalize raw CoC Official API v1 currentwar or CWL war response."""
    state = raw.get('state') or 'notInWar'
    clan = raw.get('clan') or {}
    opponent = raw.get('opponent') or {}
    team_size = int(raw.get('teamSize') or 0)
    attacks_per_member = int(raw.get('attacksPerMember') or (1 if is_cwl else 2))

    # Build lookup across both sides so each attack includes defender name/TH/mapPosition
    member_lookup: dict[str, dict[str, Any]] = {}
    for side in (clan, opponent):
        for m in side.get('members') or []:
            if m.get('tag'):
                member_lookup[m['tag']] = {
                    'tag': m['tag'],
                    'name': m.get('name') or '',
                    'town_hall': int(m.get('townhallLevel') or m.get('townHallLevel') or 0),
                    'map_position': int(m.get('mapPosition') or 0),
                }

    def _side_members(side: dict[str, Any]) -> list[dict[str, Any]]:
        members = []
        for m in sorted(side.get('members') or [], key=lambda x: int(x.get('mapPosition') or 0)):
            attacks = []
            for atk in m.get('attacks') or []:
                d_tag = atk.get('defenderTag') or ''
                defender = member_lookup.get(d_tag, {})
                attacks.append({
                    'defender_tag': d_tag,
                    'defender_name': defender.get('name') or d_tag,
                    'defender_town_hall': defender.get('town_hall') or 0,
                    'defender_position': defender.get('map_position') or 0,
                    'stars': int(atk.get('stars') or 0),
                    'destruction': float(atk.get('destructionPercentage') or 0),
                    'order': int(atk.get('order') or 0),
                    'duration': int(atk.get('duration') or 0),
                })
            best_def = m.get('bestOpponentAttack') or None
            members.append({
                'tag': m.get('tag') or '',
                'name': m.get('name') or '',
                'town_hall': int(m.get('townhallLevel') or m.get('townHallLevel') or 0),
                'map_position': int(m.get('mapPosition') or 0),
                'opponent_attacks': int(m.get('opponentAttacks') or 0),
                'best_opponent_stars': int(best_def.get('stars') or 0) if best_def else 0,
                'best_opponent_destruction': float(best_def.get('destructionPercentage') or 0) if best_def else 0.0,
                'attacks': attacks,
            })
        return members

    def _side_summary(side: dict[str, Any]) -> dict[str, Any]:
        return {
            'tag': side.get('tag') or '',
            'name': side.get('name') or '',
            'level': int(side.get('clanLevel') or 0),
            'badge_url': (side.get('badgeUrls') or {}).get('medium') or (side.get('badgeUrls') or {}).get('small'),
            'attacks': int(side.get('attacks') or 0),
            'stars': int(side.get('stars') or 0),
            'destruction': round(float(side.get('destructionPercentage') or 0), 2),
            'members': _side_members(side),
        }

    return {
        'state': state,
        'state_label': WAR_STATE_LABELS.get(state, state),
        'is_cwl': is_cwl,
        'cwl_round': cwl_round,
        'team_size': team_size,
        'attacks_per_member': attacks_per_member,
        'preparation_start_time': parse_coc_time(raw.get('preparationStartTime')),
        'start_time': parse_coc_time(raw.get('startTime')),
        'end_time': parse_coc_time(raw.get('endTime')),
        'clan': _side_summary(clan),
        'opponent': _side_summary(opponent),
    }


def normalize_war_log_item(raw: dict[str, Any], clan_tag: str) -> dict[str, Any]:
    """Normalize one entry from /clans/{tag}/warlog."""
    clan = raw.get('clan') or {}
    opponent = raw.get('opponent') or {}
    end_time_iso = parse_coc_time(raw.get('endTime')) or ''
    end_date = end_time_iso[:10] if len(end_time_iso) >= 10 else ''
    return {
        'clan_tag': normalize_tag(clan.get('tag') or clan_tag),
        'end_time': end_time_iso,
        'end_date': end_date,
        'clan_name': clan.get('name') or '',
        'clan_level': int(clan.get('clanLevel') or 0),
        'clan_badge_url': (clan.get('badgeUrls') or {}).get('medium') or (clan.get('badgeUrls') or {}).get('small'),
        'opponent_name': opponent.get('name') or '',
        'opponent_tag': opponent.get('tag') or '',
        'opponent_level': int(opponent.get('clanLevel') or 0),
        'opponent_badge_url': (opponent.get('badgeUrls') or {}).get('medium') or (opponent.get('badgeUrls') or {}).get('small'),
        'result': raw.get('result') or 'unknown',
        'team_size': int(raw.get('teamSize') or 0),
        'attacks_per_member': int(raw.get('attacksPerMember') or 2),
        'attacks': int(clan.get('attacks') or 0),
        'stars': int(clan.get('stars') or 0),
        'destruction': round(float(clan.get('destructionPercentage') or 0), 2),
        'opponent_stars': int(opponent.get('stars') or 0),
        'opponent_destruction': round(float(opponent.get('destructionPercentage') or 0), 2),
        'exp_earned': int(clan.get('expEarned') or 0),
    }


def normalize_cwl_war_item(
    raw: dict[str, Any],
    clan_tag: str,
    *,
    war_tag: str = '',
    season: str = '',
    round_num: int = 0,
) -> dict[str, Any]:
    """Normalize one individual CWL round war from /clanwarleagues/wars/{warTag}."""
    clean_clan = normalize_tag(clan_tag)
    clan = raw.get('clan') or {}
    opponent = raw.get('opponent') or {}
    opp_tag_raw = opponent.get('tag') or ''
    if opp_tag_raw and normalize_tag(opp_tag_raw) == clean_clan:
        clan, opponent = opponent, clan

    start_time_iso = parse_coc_time(raw.get('startTime')) or ''
    end_time_iso = parse_coc_time(raw.get('endTime')) or ''
    end_date = end_time_iso[:10] if len(end_time_iso) >= 10 else ''
    season_val = str(season or raw.get('_cwl_season') or '').strip()
    if not season_val and len(end_date) >= 7:
        season_val = end_date[:7]
    raw_war_tag = war_tag or raw.get('_war_tag') or ''
    clean_war_tag = normalize_tag(raw_war_tag) if raw_war_tag else ''

    state = str(raw.get('state') or '')
    stars = int(clan.get('stars') or 0)
    opp_stars = int(opponent.get('stars') or 0)
    raw_destr = float(clan.get('destructionPercentage') or 0)
    raw_opp_destr = float(opponent.get('destructionPercentage') or 0)

    if state == 'warEnded':
        if stars > opp_stars:
            result = 'win'
        elif stars < opp_stars:
            result = 'lose'
        elif round(raw_destr, 4) > round(raw_opp_destr, 4):
            result = 'win'
        elif round(raw_destr, 4) < round(raw_opp_destr, 4):
            result = 'lose'
        else:
            result = 'tie'
    else:
        result = ''

    return {
        'clan_tag': normalize_tag(clan.get('tag') or clean_clan),
        'war_tag': clean_war_tag,
        'season': season_val,
        'round_num': int(round_num or raw.get('_cwl_round') or 0),
        'state': state,
        'result': result,
        'team_size': int(raw.get('teamSize') or 0),
        'start_time': start_time_iso,
        'end_time': end_time_iso,
        'end_date': end_date,
        'clan_name': clan.get('name') or '',
        'clan_level': int(clan.get('clanLevel') or 0),
        'clan_badge_url': (clan.get('badgeUrls') or {}).get('medium') or (clan.get('badgeUrls') or {}).get('small'),
        'attacks': int(clan.get('attacks') or 0),
        'stars': stars,
        'destruction': round(raw_destr, 2),
        'opponent_tag': normalize_tag(opponent.get('tag')) if opponent.get('tag') else '',
        'opponent_name': opponent.get('name') or '',
        'opponent_level': int(opponent.get('clanLevel') or 0),
        'opponent_badge_url': (opponent.get('badgeUrls') or {}).get('medium') or (opponent.get('badgeUrls') or {}).get('small'),
        'opponent_attacks': int(opponent.get('attacks') or 0),
        'opponent_stars': opp_stars,
        'opponent_destruction': round(raw_opp_destr, 2),
    }


def extract_metric_value(record: dict[str, Any], metric: str) -> int | float | None:
    """Extract a numeric metric from a stored player or snapshot row (supporting dot-path payload metrics)."""
    if '.' not in metric:
        val = record.get(metric)
        return val if isinstance(val, (int, float)) else None
    category, name = metric.split('.', 1)
    payload = record.get('payload') or {}
    section = payload.get(category)
    if not isinstance(section, dict):
        return None
    if category == 'legend_statistics':
        if '.' in name:
            season_key, field = name.split('.', 1)
            season = section.get(season_key)
            if not isinstance(season, dict):
                return None
            val = season.get(field)
        else:
            val = section.get(name)
        return val if isinstance(val, (int, float)) and not isinstance(val, bool) else None
    item = section.get(name)
    if item is None:
        return 0
    if isinstance(item, dict):
        if category == 'achievements':
            return int(item.get('value') or 0)
        return int(item.get('level') or 0)
    return item if isinstance(item, (int, float)) else 0
