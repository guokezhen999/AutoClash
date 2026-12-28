"""Clash of Clans game catalogs, Chinese labels, icon resolution, and API payload normalization."""

from __future__ import annotations

import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

ICONS_DIR = Path(__file__).resolve().parents[1] / 'web' / 'static' / 'search_icons'
_TAG_RE = re.compile(r'^#[0-9A-Z]{3,16}$')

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

HERO_LABELS = {
    'Barbarian King': '野蛮人之王',
    'Archer Queen': '弓箭女皇',
    'Minion Prince': '亡灵王子',
    'Grand Warden': '大守护者',
    'Royal Champion': '飞盾战神',
    'Dragon Duke': '飞龙公爵',
    'Battle Machine': '战争机器',
    'Battle Copter': '战斗直升机',
}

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

PET_LABELS = {
    'L.A.S.S.I': '莱希',
    'Electro Owl': '闪枭',
    'Mighty Yak': '大牦',
    'Unicorn': '独角',
    'Frosty': '冰牙',
    'Diggy': '地兽',
    'Poison Lizard': '猛毒蜥蜴',
    'Phoenix': '凤凰',
    'Spirit Fox': '灵狐',
    'Angry Jelly': '愤怒水母',
    'Sneezy': '喷嚏龙',
    'Greedy Raven': '贪婪渡鸦',
}

HOME_TROOPS = [
    'Barbarian', 'Archer', 'Goblin', 'Giant', 'Wall Breaker',
    'Balloon', 'Wizard', 'Healer', 'Dragon', 'P.E.K.K.A',
    'Baby Dragon', 'Miner', 'Electro Dragon', 'Yeti', 'Dragon Rider',
    'Electro Titan', 'Root Rider', 'Thrower', 'Meteor Golem',
    'Minion', 'Hog Rider', 'Valkyrie', 'Golem', 'Witch', 'Lava Hound',
    'Bowler', 'Ice Golem', 'Headhunter', 'Apprentice Warden', 'Druid', 'Furnace',
    'Wall Wrecker', 'Battle Blimp', 'Stone Slammer', 'Siege Barracks',
    'Log Launcher', 'Flame Flinger', 'Battle Drill', 'Troop Launcher', 'Sky Wagon',
]

TROOP_LABELS = {
    'Barbarian': '野蛮人', 'Archer': '弓箭手', 'Goblin': '哥布林', 'Giant': '巨人',
    'Wall Breaker': '炸弹人', 'Balloon': '气球兵', 'Wizard': '法师', 'Healer': '天使',
    'Dragon': '飞龙', 'P.E.K.K.A': '皮卡超人', 'Baby Dragon': '飞龙宝宝', 'Miner': '掘地矿工',
    'Electro Dragon': '雷电飞龙', 'Yeti': '大雪怪', 'Dragon Rider': '龙骑士',
    'Electro Titan': '雷霆泰坦', 'Root Rider': '根蔓骑士', 'Thrower': '投矛手',
    'Meteor Golem': '陨石戈仑', 'Minion': '亡灵', 'Hog Rider': '野猪骑士',
    'Valkyrie': '瓦基丽武神', 'Golem': '戈仑石人', 'Witch': '女巫', 'Lava Hound': '熔岩猎犬',
    'Bowler': '巨石投手', 'Ice Golem': '戈仑冰人', 'Headhunter': '英雄猎手',
    'Apprentice Warden': '守护者学徒', 'Druid': '德鲁伊', 'Furnace': '熔炉',
    'Wall Wrecker': '攻城战车', 'Battle Blimp': '攻城飞艇', 'Stone Slammer': '攻城气球',
    'Siege Barracks': '攻城训练营', 'Log Launcher': '攻城滚木车', 'Flame Flinger': '攻城烈焰车',
    'Battle Drill': '攻城钻机', 'Troop Launcher': '部队发射器', 'Sky Wagon': '空中战车',
}

SPELLS = [
    'Lightning Spell', 'Healing Spell', 'Rage Spell', 'Jump Spell',
    'Freeze Spell', 'Clone Spell', 'Invisibility Spell', 'Recall Spell',
    'Revive Spell', 'Totem Spell',
    'Poison Spell', 'Earthquake Spell', 'Haste Spell', 'Skeleton Spell',
    'Bat Spell', 'Overgrowth Spell', 'Ice Block Spell',
]

SPELL_LABELS = {
    'Lightning Spell': '雷电法术', 'Healing Spell': '疗伤法术', 'Rage Spell': '狂暴法术',
    'Jump Spell': '弹跳法术', 'Freeze Spell': '冰冻法术', 'Clone Spell': '镜像法术',
    'Invisibility Spell': '隐形法术', 'Recall Spell': '回归法术', 'Revive Spell': '复苏法术',
    'Totem Spell': '图腾法术', 'Poison Spell': '毒药法术', 'Earthquake Spell': '地震法术',
    'Haste Spell': '急速法术', 'Skeleton Spell': '骷髅法术', 'Bat Spell': '蝙蝠法术',
    'Overgrowth Spell': '蔓生法术', 'Ice Block Spell': '冰块法术',
}

EQUIPMENT_BY_HERO: list[tuple[str, list[str]]] = [
    ('Barbarian King', [
        'Barbarian Puppet', 'Rage Vial', 'Earthquake Boots', 'Vampstache',
        'Giant Gauntlet', 'Spiky Ball', 'Snake Bracelet', 'Stick Horse',
    ]),
    ('Archer Queen', [
        'Archer Puppet', 'Invisibility Vial', 'Giant Arrow', 'Healer Puppet',
        'Frozen Arrow', 'Magic Mirror', 'Action Figure',
    ]),
    ('Minion Prince', [
        'Henchmen Puppet', 'Dark Orb', 'Metal Pants', 'Noble Iron',
        'Dark Crown', 'Meteor Staff',
    ]),
    ('Grand Warden', [
        'Eternal Tome', 'Life Gem', 'Rage Gem', 'Healing Tome',
        'Fireball', 'Lavaloon Puppet', 'Heroic Torch',
    ]),
    ('Royal Champion', [
        'Seeking Shield', 'Royal Gem', 'Hog Rider Puppet', 'Haste Vial',
        'Rocket Spear', 'Electro Boots', 'Electro Fangs',
    ]),
    ('Dragon Duke', [
        'Fire Heart', 'Stun Blaster', 'Flame Blower', 'Revenge Deck', 'Blizzard Axe',
    ]),
]

EQUIPMENTS = [name for _, items in EQUIPMENT_BY_HERO for name in items]

EQUIPMENT_LABELS = {
    'Barbarian Puppet': '野蛮人人偶', 'Rage Vial': '狂暴药水瓶', 'Earthquake Boots': '地震战靴',
    'Vampstache': '吸血胡须', 'Giant Gauntlet': '巨人手套', 'Spiky Ball': '尖刺足球',
    'Snake Bracelet': '灵蛇手镯', 'Stick Horse': '木马杖',
    'Archer Puppet': '弓箭手人偶', 'Invisibility Vial': '隐形药水瓶', 'Giant Arrow': '巨型箭矢',
    'Healer Puppet': '天使人偶', 'Frozen Arrow': '冰冻箭矢', 'Magic Mirror': '魔镜',
    'Action Figure': '动作手办',
    'Henchmen Puppet': '跟班人偶', 'Dark Orb': '暗黑法球', 'Metal Pants': '金属短裤',
    'Noble Iron': '贵族铁哑铃', 'Dark Crown': '暗黑王冠', 'Meteor Staff': '陨石法杖',
    'Eternal Tome': '永恒书卷', 'Life Gem': '生命宝石', 'Rage Gem': '狂暴宝石',
    'Healing Tome': '治疗书卷', 'Fireball': '大火球', 'Lavaloon Puppet': '熔岩气球人偶',
    'Heroic Torch': '英雄火炬',
    'Seeking Shield': '飞盾寻踪', 'Royal Gem': '皇家宝石', 'Hog Rider Puppet': '野猪骑士人偶',
    'Haste Vial': '急速药水瓶', 'Rocket Spear': '火箭长矛', 'Electro Boots': '雷电战靴',
    'Electro Fangs': '雷电獠牙',
    'Fire Heart': '烈焰之心', 'Stun Blaster': '震荡冲击炮', 'Flame Blower': '喷火器',
    'Revenge Deck': '复仇卡组', 'Blizzard Axe': '暴雪战斧',
}

BUILDER_TROOPS = [
    'Raged Barbarian', 'Sneaky Archer', 'Boxer Giant', 'Beta Minion',
    'Bomber', 'Baby Dragon', 'Cannon Cart', 'Night Witch',
    'Drop Ship', 'Power P.E.K.K.A', 'Hog Glider', 'Electrofire Wizard',
]

BUILDER_TROOP_LABELS = {
    'Raged Barbarian': '狂暴野蛮人', 'Sneaky Archer': '隐秘弓箭手', 'Boxer Giant': '巨人拳击手',
    'Beta Minion': '异变亡灵', 'Bomber': '炸弹兵', 'Baby Dragon': '飞龙宝宝(夜)',
    'Cannon Cart': '加农炮战车', 'Night Witch': '暗夜女巫', 'Drop Ship': '骷髅气球',
    'Power P.E.K.K.A': '超级皮卡', 'Hog Glider': '野猪飞骑', 'Electrofire Wizard': '电火法师',
}

SUPER_TROOP_NAMES = frozenset({
    'Super Barbarian', 'Super Archer', 'Super Giant', 'Sneaky Goblin',
    'Super Wall Breaker', 'Rocket Balloon', 'Super Wizard', 'Super Dragon',
    'Inferno Dragon', 'Super Miner', 'Super Minion', 'Super Hog Rider',
    'Super Valkyrie', 'Super Witch', 'Ice Hound', 'Super Bowler', 'Super Yeti',
})

ACHIEVEMENT_LABELS = {
    'Gold Grab': '抢夺金币',
    'Elixir Escapade': '抢夺圣水',
    'Heroic Heist': '抢夺黑油',
    'Well Seasoned': '月度挑战',
    'Nice and Tidy': '挖树',
    'Clan War Wealth': '城堡金币',
    'Friend in Need': '捐兵总数',
    'Sharing is caring': '捐法术数',
    'Siege Sharer': '攻城机器',
    'War League Legend': '联赛星',
    'Games Champion': '竞赛积分',
    'Unbreakable': '防守胜利',
    'Conqueror': '进攻胜利',
    'Humiliator': '摧毁大本',
    'Not So Easy This Time': '摧毁大本武器',
    'Union Buster': '建筑小屋',
    'Bust This!': '武器小屋',
    'Wall Buster': '摧毁城墙',
    'Mortar Mauler': '迫击炮',
    'X-Bow Exterminator': 'X连弩',
    'Firefighter': '地狱之塔',
    'Anti-Artillery': '天鹰火炮',
    'Shattered and Scattered': '投石炮',
    'Counterspell': '法术塔',
    'Monolith Masher': '擎天柱',
    'Superb Work': '超级兵',
    'Get even more Goblins!': '单人模式',
    'Un-Build It': '建筑大师大本',
    'Aggressive Capitalism': '都城掠夺',
    'Most Valuable Clanmate': '都城贡献',
    'War Hero': '部落战星',
    'Spoils of War': '部落战奖励',
    'Sweet Victory!': '最高杯段',
    'Empire Builder': '重建城堡',
    'Bigger Coffers': '圣水瓶等级',
    'Bigger & Better': '大本营等级',
    'Master Engineering': '建筑大师大本等级',
    'Champion Builder': '夜世界杯段',
    'High Gear': '改装建筑',
    'Hidden Treasures': '重建时光钟楼',
    'Keep Your Account Safe!': '绑定 Supercell ID',
    'Multi-Archer Tower Terminator': '多管箭塔',
    'Ricochet Cannon Crusher': '弹跳加农炮',
    'Firespitter Finisher': '喷火塔',
    'Multi-Gear Tower Trampler': '复合防御塔',
}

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
    {'key': 'required_trophies', 'label': '需要奖杯', 'type': 'int'},
    {'key': 'required_builder_base_trophies', 'label': '需要夜杯', 'type': 'int'},
    {'key': 'required_townhall', 'label': '需要大本', 'type': 'int'},
    {'key': 'public_war_log', 'label': '公开日志', 'type': 'bool'},
]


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
    icons: dict[str, dict[str, str]] = {
        'heroes': {},
        'troops': {},
        'spells': {},
        'pets': {},
        'equipments': {},
        'builder_heroes': {},
        'builder_troops': {},
        'town_hall': {},
        'builder_hall': {},
        'capital_peak': {},
        'league': {},
    }
    for name in HOME_HEROES:
        url = _static_icon_url(f'army/heroes/{name}.png')
        if url:
            icons['heroes'][name] = url
    for name in HOME_TROOPS:
        url = _static_icon_url(f'army/troops/{name}.png')
        if url:
            icons['troops'][name] = url
    for name in SPELLS:
        url = _static_icon_url(f'army/spells/{name}.png')
        if url:
            icons['spells'][name] = url
    for name in PETS:
        url = _static_icon_url(f'army/pets/{name}.png')
        if url:
            icons['pets'][name] = url
    for name in EQUIPMENTS:
        url = _static_icon_url(f'army/equipments/{name}.png')
        if url:
            icons['equipments'][name] = url
    for name in BUILDER_HEROES:
        url = _static_icon_url(f'army/builderHeroes/{name}.png')
        if url:
            icons['builder_heroes'][name] = url
    for name in BUILDER_TROOPS:
        file_name = 'Baby Dragon Builder.png' if name == 'Baby Dragon' else f'{name}.png'
        url = _static_icon_url(f'army/builderTroops/{file_name}')
        if url:
            icons['builder_troops'][name] = url
    for lvl in range(1, 25):
        url = _static_icon_url(f'player/townHall/th-{lvl}.png')
        if url:
            icons['town_hall'][str(lvl)] = url
    for lvl in range(1, 15):
        url = _static_icon_url(f'player/builderHall/bh-{lvl}.png')
        if url:
            icons['builder_hall'][str(lvl)] = url
    for lvl in range(1, 15):
        url = _static_icon_url(f'clan/capitalPeak/Capital_Hall{lvl}.png')
        if url:
            icons['capital_peak'][str(lvl)] = url
    league_dir = ICONS_DIR / 'league'
    if league_dir.is_dir():
        for f in league_dir.glob('*.png'):
            icons['league'][f.stem] = f'/search_icons/league/{f.name}'
    return icons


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
    legend_stats = raw.get('legendStatistics') or {}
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
        'war_preference': raw.get('warPreference'),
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
        'legend_trophies': int(legend_stats.get('legendTrophies') or 0),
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
            'labels': [
                {'name': lb.get('name'), 'icon': (lb.get('iconUrls') or {}).get('small')}
                for lb in (raw.get('labels') or []) if isinstance(lb, dict)
            ],
            'member_summary': [
                _normalize_member_summary(m)
                for m in (raw.get('memberList') or []) if isinstance(m, dict)
            ],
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
    item = section.get(name)
    if item is None:
        return 0
    if isinstance(item, dict):
        if category == 'achievements':
            return int(item.get('value') or 0)
        return int(item.get('level') or 0)
    return item if isinstance(item, (int, float)) else 0


def catalog_payload() -> dict[str, Any]:
    """Metadata payload returned to frontend for table columns, detail views, and trend charts."""
    return {
        'groups': [{'key': k, 'label': PLAYER_GROUP_LABELS[k]} for k in PLAYER_GROUPS],
        'player_info_fields': PLAYER_INFO_FIELDS,
        'clan_info_fields': CLAN_INFO_FIELDS,
        'roles': ROLE_LABELS,
        'clan_types': CLAN_TYPE_LABELS,
        'war_frequencies': WAR_FREQUENCY_LABELS,
        'war_states': WAR_STATE_LABELS,
        'heroes': [{'key': k, 'label': HERO_LABELS.get(k, k)} for k in HOME_HEROES],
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
