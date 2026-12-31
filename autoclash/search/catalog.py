"""Clash of Clans game catalogs, Chinese labels and icon resolution."""

from __future__ import annotations

import csv
import json
from pathlib import Path
from typing import Any

ICONS_DIR = Path(__file__).resolve().parents[1] / 'web' / 'static' / 'search_icons'
APK_ICONS_DIR = Path(__file__).resolve().parents[2] / 'res' / 'apk' / 'icons'
APK_ICON_FOLDERS = (
    'army', 'leagueTier', 'warLeague', 'builderLeague', 'capitalLeague',
    'playerLabels', 'clanLabels', 'halls', 'uiIcons',
)

DEFAULT_PLAYER_GROUPS = (
    ('my_player', '我的玩家'),
    ('focus_player', '关注玩家'),
)
PLAYER_GROUPS = tuple(k for k, _ in DEFAULT_PLAYER_GROUPS)
PLAYER_GROUP_LABELS = dict(DEFAULT_PLAYER_GROUPS)

ROLE_LABELS = {
    'leader': '首领',
    'coLeader': '副首领',
    'co_leader': '副首领',
    'admin': '长老',
    'elder': '长老',
    'member': '成员',
}

CLAN_TYPE_LABELS = {
    'open': '任何人可加入',
    'inviteOnly': '只有批准才可加入',
    'closed': '不可加入',
}

WAR_FREQUENCY_LABELS = {
    'always': '始终',
    'moreThanOncePerWeek': '一周两次',
    'oncePerWeek': '一周一次',
    'lessThanOncePerWeek': '很少',
    'never': '从不',
    'unknown': '未设置',
}

WAR_STATE_LABELS = {
    'inWar': '对战日',
    'preparation': '准备日',
    'warEnded': '对战结束',
    'notInWar': '未在部落战',
}

HOME_HEROES = [
    'Barbarian King',
    'Archer Queen',
    'Minion Prince',
    'Grand Warden',
    'Royal Champion',
    'Dragon Duke',
]

BUILDER_HEROES = [
    'Battle Machine',
    'Battle Copter',
]

PETS = [
    'L.A.S.S.I',
    'Electro Owl',
    'Mighty Yak',
    'Unicorn',
    'Frosty',
    'Diggy',
    'Poison Lizard',
    'Phoenix',
    'Spirit Fox',
    'Angry Jelly',
    'Sneezy',
    'Greedy Raven',
]
PET_SET = frozenset(PETS)

HOME_TROOPS = [
    'Barbarian', 'Archer', 'Goblin', 'Giant', 'Wall Breaker',
    'Balloon', 'Wizard', 'Healer', 'Dragon', 'P.E.K.K.A',
    'Baby Dragon', 'Miner', 'Electro Dragon', 'Yeti', 'Dragon Rider',
    'Electro Titan', 'Root Rider', 'Thrower', 'Meteor Golem',
    'Minion', 'Hog Rider', 'Valkyrie', 'Golem', 'Witch', 'Lava Hound',
    'Bowler', 'Ice Golem', 'Headhunter', 'Apprentice Warden', 'Druid', 'Furnace',
    'Ruin Witch',
    'Barch Squad', 'Giant Wizard Squad', 'Wall Breaker Squad', 'Minion Squad',
    'Balloon Squad', 'Golem Witch Squad', 'Hog Rider Squad', 'Miner Squad',
    'Healer Squad', 'P.E.K.K.A Titan Squad', 'Dragons Squad', 'Baby Dragon Squad',
    'Wall Wrecker', 'Battle Blimp', 'Stone Slammer', 'Siege Barracks',
    'Log Launcher', 'Flame Flinger', 'Battle Drill', 'Troop Launcher', 'Sky Wagon',
]

SPELLS = [
    'Lightning Spell', 'Healing Spell', 'Rage Spell', 'Jump Spell',
    'Freeze Spell', 'Clone Spell', 'Invisibility Spell', 'Recall Spell',
    'Revive Spell', 'Totem Spell', 'Heroic Spell',
    'Poison Spell', 'Earthquake Spell', 'Haste Spell', 'Skeleton Spell',
    'Bat Spell', 'Overgrowth Spell', 'Ice Block Spell', 'Angry Spell',
]

EQUIPMENT_BY_HERO: list[tuple[str, list[str]]] = [
    ('Barbarian King', [
        'Barbarian Puppet', 'Rage Vial', 'Earthquake Boots', 'Vampstache',
        'Giant Gauntlet', 'Spiky Ball', 'Snake Bracelet', 'Stick Horse', 'Blizzard Axe',
    ]),
    ('Archer Queen', [
        'Archer Puppet', 'Invisibility Vial', 'Giant Arrow', 'Healer Puppet',
        'Frozen Arrow', 'Magic Mirror', 'Action Figure', 'Monolith Arrow',
    ]),
    ('Minion Prince', [
        'Henchmen Puppet', 'Dark Orb', 'Metal Pants', 'Noble Iron',
        'Dark Crown', 'Meteor Staff', 'Portal Pendant',
    ]),
    ('Grand Warden', [
        'Eternal Tome', 'Life Gem', 'Rage Gem', 'Healing Tome',
        'Fireball', 'Lavaloon Puppet', 'Heroic Torch',
    ]),
    ('Royal Champion', [
        'Seeking Shield', 'Royal Gem', 'Hog Rider Puppet', 'Haste Vial',
        'Rocket Spear', 'Electro Boots', 'Frost Flake', 'Shield Brooch',
    ]),
    ('Dragon Duke', [
        'Fire Heart', 'Stun Blaster', 'Flame Blower', 'Revenge Deck', 'Electro Fangs', 'Rocket Backpack',
    ]),
]

EQUIPMENTS = [name for _, items in EQUIPMENT_BY_HERO for name in items]

BUILDER_TROOPS = [
    'Raged Barbarian', 'Sneaky Archer', 'Boxer Giant', 'Beta Minion',
    'Bomber', 'Baby Dragon', 'Cannon Cart', 'Night Witch',
    'Drop Ship', 'Power P.E.K.K.A', 'Hog Glider', 'Electrofire Wizard',
]

SUPER_TROOP_NAMES = frozenset({
    'Super Barbarian', 'Super Archer', 'Super Giant', 'Sneaky Goblin',
    'Super Wall Breaker', 'Rocket Balloon', 'Super Wizard', 'Super Dragon',
    'Inferno Dragon', 'Super Miner', 'Super Minion', 'Super Hog Rider',
    'Super Valkyrie', 'Super Witch', 'Ice Hound', 'Super Bowler', 'Super Yeti',
})

# Keep API names as keys. The same English name can have different translations
# and icons in different villages, leagues or label categories.
_APK_CATEGORIES = {
    '英雄': 'heroes', '兵种与攻城机器': 'troops', '英雄装备': 'equipments',
    '超级兵种': 'super_troops', '夜世界英雄': 'builder_heroes', '夜世界兵种': 'builder_troops',
    '战宠': 'pets', '法术': 'spells', '大本营': 'town_hall', '建筑大师大本营': 'builder_hall',
    '都城之巅': 'capital_peak', '都城子城区大本营': 'district_hall', '通用 UI 图标': 'ui_icons',
    '玩家联赛': 'league_tier', '部落战联赛': 'war_league', '夜世界联赛': 'builder_league',
    '都城联赛': 'capital_league', '玩家标签': 'player_labels', '部落标签': 'clan_labels',
    '地区': 'locations', '都城子城区': 'districts', '成就': 'achievements',
}


def _load_apk_catalog() -> tuple[dict[str, dict[str, str]], dict[str, dict[str, str]]]:
    labels = {key: {} for key in _APK_CATEGORIES.values()}
    files: dict[str, dict[str, str]] = {}
    translations = APK_ICONS_DIR / 'translations-en-zh-CN.csv'
    if translations.is_file():
        with translations.open(encoding='utf-8-sig', newline='') as stream:
            for row in csv.DictReader(stream):
                key = _APK_CATEGORIES.get(row['类别'])
                name = row['英文名']
                zh = row['APK 简体中文'] or row['项目标签（catalog.py）']
                if key and name and zh:
                    labels[key][name] = zh

    # The extractor imports the ordered unit lists even before the first export.
    manifest = APK_ICONS_DIR / 'manifest.json'
    if manifest.is_file():
        for item in json.loads(manifest.read_text(encoding='utf-8'))['items']:
            key = _APK_CATEGORIES.get(item['category'])
            if not key:
                continue
            name = str(item['level']) if 'level' in item else item['name']
            files.setdefault(key, {})[name] = item['file']
            labels[key][name] = item['zh']
    return labels, files


_LABELS, _APK_FILES = _load_apk_catalog()
HERO_LABELS = {**_LABELS['heroes'], **_LABELS['builder_heroes']}
TROOP_LABELS = _LABELS['troops']
SUPER_TROOP_LABELS = _LABELS['super_troops']
PET_LABELS = _LABELS['pets']
SPELL_LABELS = _LABELS['spells']
EQUIPMENT_LABELS = _LABELS['equipments']
BUILDER_TROOP_LABELS = _LABELS['builder_troops']
ACHIEVEMENT_LABELS = _LABELS['achievements']

PLAYER_INFO_FIELDS: list[dict[str, Any]] = [
    {'key': 'name', 'label': '名称', 'type': 'str', 'default': True, 'chartable': False},
    {'key': 'tag', 'label': '标签', 'type': 'str', 'default': True, 'chartable': False},
    {'key': 'exp_level', 'label': '等级', 'type': 'int', 'default': True, 'chartable': True},
    {'key': 'town_hall', 'label': '大本', 'type': 'int', 'default': True, 'chartable': True},
    {'key': 'town_hall_weapon', 'label': '大本武器', 'type': 'int', 'default': False, 'chartable': True},
    {'key': 'builder_hall', 'label': '夜本', 'type': 'int', 'default': False, 'chartable': True},
    {'key': 'clan_name', 'label': '部落名', 'type': 'str', 'default': True, 'chartable': False},
    {'key': 'clan_tag', 'label': '部落标签', 'type': 'str', 'default': False, 'chartable': False},
    {'key': 'role', 'label': '职位', 'type': 'str', 'default': False, 'chartable': False},
    {'key': 'war_stars', 'label': '战星', 'type': 'int', 'default': True, 'chartable': True},
    {'key': 'league_name', 'label': '联赛等级', 'type': 'str', 'default': True, 'chartable': False},
    {'key': 'trophies', 'label': '奖杯', 'type': 'int', 'default': True, 'chartable': True},
    {'key': 'best_trophies', 'label': '最高奖杯', 'type': 'int', 'default': False, 'chartable': True},
    {'key': 'legend_trophies', 'label': '传奇奖杯', 'type': 'int', 'default': False, 'chartable': True},
    {'key': 'builder_base_trophies', 'label': '夜奖杯', 'type': 'int', 'default': False, 'chartable': True},
    {'key': 'best_builder_base_trophies', 'label': '夜最高奖杯', 'type': 'int', 'default': False, 'chartable': True},
    {'key': 'donations', 'label': '增援', 'type': 'int', 'default': True, 'chartable': True},
    {'key': 'received', 'label': '接收', 'type': 'int', 'default': True, 'chartable': True},
    {'key': 'attack_wins', 'label': '胜场', 'type': 'int', 'default': True, 'chartable': True},
    {'key': 'defense_wins', 'label': '防守', 'type': 'int', 'default': False, 'chartable': True},
    {'key': 'capital_gold', 'label': '都城贡献', 'type': 'int', 'default': True, 'chartable': True},
    {'key': 'home_heroes_sum', 'label': '英雄总和', 'type': 'int', 'default': True, 'chartable': True},
    {'key': 'builder_heroes_sum', 'label': '夜英雄总和', 'type': 'int', 'default': False, 'chartable': True},
    {'key': 'email', 'label': '邮箱', 'type': 'str', 'default': True, 'chartable': False, 'my_only': True},
    {'key': 'bind_date', 'label': '绑定日期', 'type': 'str', 'default': False, 'chartable': False, 'my_only': True},
    {'key': 'note', 'label': '备注', 'type': 'str', 'default': False, 'chartable': False, 'my_only': True},
    {'key': 'created_at', 'label': '首次收录', 'type': 'str', 'default': True, 'chartable': False, 'history_only': True},
    {'key': 'updated_at', 'label': '最近更新', 'type': 'str', 'default': True, 'chartable': False, 'history_only': True},
]

LEGEND_STATISTICS_FIELDS: list[dict[str, Any]] = [
    {'key': 'current_season.trophies', 'label': '当前传奇杯数', 'type': 'int', 'chartable': True},
    {'key': 'current_season.rank', 'label': '当前传奇排名', 'type': 'int', 'chartable': True},
    {'key': 'previous_season.id', 'label': '上赛季周期', 'type': 'str', 'chartable': False},
    {'key': 'previous_season.trophies', 'label': '上赛季传奇杯数', 'type': 'int', 'chartable': True},
    {'key': 'previous_season.rank', 'label': '上赛季传奇排名', 'type': 'int', 'chartable': True},
    {'key': 'best_season.id', 'label': '最佳传奇赛季', 'type': 'str', 'chartable': False},
    {'key': 'best_season.trophies', 'label': '最佳传奇杯数', 'type': 'int', 'chartable': True},
    {'key': 'best_season.rank', 'label': '最佳传奇排名', 'type': 'int', 'chartable': True},
    {'key': 'previous_builder_base_season.id', 'label': '上赛季夜世界周期', 'type': 'str', 'chartable': False},
    {'key': 'previous_builder_base_season.trophies', 'label': '上赛季夜世界杯数', 'type': 'int', 'chartable': True},
    {'key': 'previous_builder_base_season.rank', 'label': '上赛季夜世界排名', 'type': 'int', 'chartable': True},
    {'key': 'best_builder_base_season.id', 'label': '最佳夜世界赛季', 'type': 'str', 'chartable': False},
    {'key': 'best_builder_base_season.trophies', 'label': '最佳夜世界杯数', 'type': 'int', 'chartable': True},
    {'key': 'best_builder_base_season.rank', 'label': '最佳夜世界排名', 'type': 'int', 'chartable': True},
]

CLAN_INFO_FIELDS: list[dict[str, Any]] = [
    {'key': 'name', 'label': '名称', 'type': 'str'},
    {'key': 'tag', 'label': '标签', 'type': 'str'},
    {'key': 'level', 'label': '等级', 'type': 'int'},
    {'key': 'member_count', 'label': '人数', 'type': 'int'},
    {'key': 'war_league', 'label': '联赛', 'type': 'str'},
    {'key': 'points', 'label': '积分', 'type': 'int'},
    {'key': 'builder_base_points', 'label': '夜世界积分', 'type': 'int'},
    {'key': 'capital_peak_level', 'label': '都城之巅', 'type': 'int'},
    {'key': 'capital_points', 'label': '都城积分', 'type': 'int'},
    {'key': 'war_frequency', 'label': '对战频率', 'type': 'str'},
    {'key': 'war_win_streak', 'label': '连胜', 'type': 'int'},
    {'key': 'war_wins', 'label': '胜利', 'type': 'int'},
    {'key': 'war_losses', 'label': '失败', 'type': 'int'},
    {'key': 'war_ties', 'label': '平局', 'type': 'int'},
    {'key': 'location', 'label': '位置', 'type': 'str'},
    {'key': 'clan_type', 'label': '类型', 'type': 'str'},
    {'key': 'required_league', 'label': '需要联赛', 'type': 'str'},
    {'key': 'required_builder_base_trophies', 'label': '需要夜杯', 'type': 'int'},
    {'key': 'required_townhall', 'label': '需要大本', 'type': 'int'},
    {'key': 'public_war_log', 'label': '公开日志', 'type': 'bool'},
    {'key': 'created_at', 'label': '首次收录', 'type': 'str', 'history_only': True},
    {'key': 'updated_at', 'label': '最近更新', 'type': 'str', 'history_only': True},
]


def calculate_league_icon_key(trophies: int | None) -> str:
    t = int(trophies or 0)
    if t < 400:
        return 'noLeague'
    if t < 800:
        return f'bronze{3 - (t - 400) // 100}' if t < 700 else 'bronze1'
    if t < 1400:
        return f'silver{3 - (t - 800) // 200}'
    if t < 2000:
        return f'gold{3 - (t - 1400) // 200}'
    if t < 2600:
        return f'crystal{3 - (t - 2000) // 200}'
    if t < 3200:
        return f'master{3 - (t - 2600) // 200}'
    if t < 4100:
        return f'champion{3 - (t - 3200) // 300}'
    if t < 5000:
        return f'titan{3 - (t - 4100) // 300}'
    return 'legend'


def _static_icon_url(rel_path: str) -> str | None:
    if (ICONS_DIR / rel_path).is_file():
        return f'/search_icons/{rel_path}'
    return None


def icon_map() -> dict[str, dict[str, str]]:
    """Build URL mapping for bundled static icons so the frontend can gracefully degrade when missing."""
    icons: dict[str, dict[str, str]] = {key: {} for key in (
        'heroes', 'troops', 'super_troops', 'pets', 'spells', 'equipments', 'builder_heroes',
        'builder_troops', 'town_hall', 'builder_hall', 'capital_peak', 'district_hall', 'ui_icons', 'league',
    )}
    for key, files in _APK_FILES.items():
        icons[key] = {
            name: f'/search_icons/apk/{rel_path}'
            for name, rel_path in files.items() if (APK_ICONS_DIR / rel_path).is_file()
        }
    # Older installations may still have just the original bundled artwork.
    for key, folder, names in (
        ('heroes', 'heroes', HOME_HEROES), ('troops', 'troops', HOME_TROOPS),
        ('super_troops', 'troops', SUPER_TROOP_NAMES), ('pets', 'pets', PETS),
        ('spells', 'spells', SPELLS), ('equipments', 'equipments', EQUIPMENTS),
        ('builder_heroes', 'builderHeroes', BUILDER_HEROES),
        ('builder_troops', 'builderTroops', BUILDER_TROOPS),
    ):
        for name in names:
            if name in icons[key]:
                continue
            stem = 'Baby Dragon Builder' if key == 'builder_troops' and name == 'Baby Dragon' else name
            url = _static_icon_url(f'army/{folder}/{stem}.png')
            if url:
                icons[key][name] = url
    for lvl in range(1, 25):
        url = _static_icon_url(f'player/townHall/th-{lvl}.png')
        if url:
            icons['town_hall'].setdefault(str(lvl), url)
    for lvl in range(1, 15):
        url = _static_icon_url(f'player/builderHall/bh-{lvl}.png')
        if url:
            icons['builder_hall'].setdefault(str(lvl), url)
    for lvl in range(1, 15):
        url = _static_icon_url(f'clan/capitalPeak/Capital_Hall{lvl}.png')
        if url:
            icons['capital_peak'].setdefault(str(lvl), url)
    league_dir = ICONS_DIR / 'league'
    if league_dir.is_dir():
        for f in league_dir.glob('*.png'):
            icons['league'][f.stem] = f'/search_icons/league/{f.name}'
    return icons


def catalog_payload() -> dict[str, Any]:
    """Metadata payload returned to frontend for table columns, detail views, and trend charts."""
    return {
        'groups': [{'key': k, 'label': PLAYER_GROUP_LABELS[k]} for k in PLAYER_GROUPS],
        'player_info_fields': PLAYER_INFO_FIELDS,
        'legend_statistics_fields': LEGEND_STATISTICS_FIELDS,
        'clan_info_fields': CLAN_INFO_FIELDS,
        'roles': ROLE_LABELS,
        'clan_types': CLAN_TYPE_LABELS,
        'war_frequencies': WAR_FREQUENCY_LABELS,
        'war_states': WAR_STATE_LABELS,
        'heroes': [{'key': k, 'label': HERO_LABELS.get(k, k)} for k in HOME_HEROES],
        'translations': {key: _LABELS[key] for key in (
            'league_tier', 'war_league', 'builder_league', 'capital_league',
            'player_labels', 'clan_labels', 'locations', 'districts',
        )},
        'super_troops': [{'key': k, 'label': SUPER_TROOP_LABELS.get(k, k)} for k in sorted(SUPER_TROOP_NAMES)],
        'troops': [{'key': k, 'label': TROOP_LABELS.get(k, k)} for k in HOME_TROOPS],
        'spells': [{'key': k, 'label': SPELL_LABELS.get(k, k)} for k in SPELLS],
        'pets': [{'key': k, 'label': PET_LABELS.get(k, k)} for k in PETS],
        'equipments': [{'key': k, 'label': EQUIPMENT_LABELS.get(k, k)} for k in EQUIPMENTS],
        'equipment_by_hero': [
            {
                'hero': hero,
                'hero_label': HERO_LABELS.get(hero, hero),
                'items': [{'key': name, 'label': EQUIPMENT_LABELS.get(name, name)} for name in names],
            }
            for hero, names in EQUIPMENT_BY_HERO
        ],
        'builder_heroes': [{'key': k, 'label': HERO_LABELS.get(k, k)} for k in BUILDER_HEROES],
        'builder_troops': [{'key': k, 'label': BUILDER_TROOP_LABELS.get(k, k)} for k in BUILDER_TROOPS],
        'achievements': [{'key': k, 'label': v} for k, v in ACHIEVEMENT_LABELS.items()],
        'icons': icon_map(),
    }


def __getattr__(name: str):
    # Older callers imported these helpers here. Keep catalog.py executable
    # via runpy from the APK extractor without importing the application.
    if name in {
        'normalize_tag', 'parse_coc_time', 'normalize_player_payload', 'normalize_clan_payload',
        'normalize_war_payload', 'normalize_war_log_item', 'extract_metric_value',
    }:
        from autoclash.search import normalize
        return getattr(normalize, name)
    raise AttributeError(f'module {__name__!r} has no attribute {name!r}')
