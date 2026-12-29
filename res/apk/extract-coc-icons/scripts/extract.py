"""Extract categorized AutoClash icon assets from a local CoC APK. Run from res/apk."""

import argparse
import json
import re
import runpy
import tempfile
import zipfile
from pathlib import Path

from PIL import Image

from decoder import UI
from gallery import write_preview


WORK = Path(__file__).resolve().parents[2]
ROOT = WORK.parents[1]
GROUPS = [
    ("英雄", "heroes", "heroes", "HOME_HEROES"),
    ("兵种与攻城机器", "troops", "characters", "HOME_TROOPS"),
    ("英雄装备", "equipments", "character_items", "EQUIPMENTS"),
    ("超级兵种", "troops", "characters", "SUPER_TROOP_NAMES"),
    ("夜世界英雄", "builderHeroes", "heroes", "BUILDER_HEROES"),
    ("夜世界兵种", "builderTroops", "characters", "BUILDER_TROOPS"),
    ("战宠", "pets", "pets", "PETS"),
    ("法术", "spells", "spells", "SPELLS"),
]

# Curated core UI / war / profile icons outside ui/sc/icons.sc.
EXTRA_UI_ICONS = [
    ("sc/ui.sc", "icon_xp_level", "XP Level", "经验等级"),
    ("sc/ui.sc", "icon_clanwar", "Clan War", "部落战"),
    ("sc/ui.sc", "war_stats_clan_xp", "Clan XP", "部落经验"),
    ("sc/ui.sc", "icon_ores", "Hero Ores", "英雄矿石"),
    ("sc/ui.sc", "coc_shield_icon", "Village Shield", "村庄护盾"),
    ("sc/ui.sc", "icon_crown", "Crown", "皇冠"),
    ("sc/ui.sc", "icon_collection_book", "Collection Book", "收藏图鉴"),
    ("sc/ui.sc", "icon_builder_helper", "Builder Helper", "建筑工人助手"),
    ("sc/ui.sc", "icon_tag_donate", "Donation", "增援"),
    ("sc/ui.sc", "Home_Collect_War_Stars_Icon", "War Stars", "部落战星"),
    ("sc/ui.sc", "Home_Get_3Stars_Icon", "Three Stars", "三星胜利"),
    ("sc/ui.sc", "Home_Get_Desturction_Icon", "Destruction", "摧毁率"),
    ("sc/ui.sc", "friendly_challenge_icon", "Friendly Challenge", "友谊战"),
    ("sc/hud.sc", "home_village_star_separated", "Home Village Star", "家乡星星"),
    ("sc/ui_bb2.sc", "bb2_bronze_star_separated", "Builder Base Star", "夜世界星星"),
]

# System feature icons from sc/chiefs_journey.sc.
FEATURE_LABELS = {
    "icon_cj_alchemist": ("Alchemist", "炼金术士"),
    "icon_cj_battle_builders": ("Battle Builders", "战斗建筑工人"),
    "icon_cj_bob": ("B.O.B", "奥仔（B.O.B）"),
    "icon_cj_builder_assistant": ("Builder's Apprentice", "建筑工人学徒"),
    "icon_cj_builderbase": ("Builder Base", "建筑大师基地"),
    "icon_cj_clan": ("Clan", "部落"),
    "icon_cj_clan_capital": ("Clan Capital", "部落都城"),
    "icon_cj_clan_games": ("Clan Games", "部落竞赛"),
    "icon_cj_clan_wars": ("Clan Wars", "部落战"),
    "icon_cj_dark_elixir": ("Dark Elixir", "暗黑重油"),
    "icon_cj_goldpass": ("Gold Pass", "黄金令牌"),
    "icon_cj_guardians": ("Guardians", "大本营守护者"),
    "icon_cj_hero_gear": ("Hero Equipment", "英雄装备"),
    "icon_cj_heroes": ("Heroes", "英雄"),
    "icon_cj_lab_assistant": ("Lab Assistant", "实验助手"),
    "icon_cj_laboratory": ("Laboratory", "实验室"),
    "icon_cj_otto": ("O.T.T.O", "奥托"),
    "icon_cj_pets": ("Hero Pets", "英雄战宠"),
    "icon_cj_second_stage": ("Builder Base Stage 2", "夜世界第二阶段"),
    "icon_cj_sieges": ("Siege Machines", "攻城机器"),
    "icon_cj_spells": ("Spells", "法术"),
    "icon_cj_squad_abilities": ("Squad Abilities", "小队技能"),
    "icon_cj_squads": ("Squads", "小队兵种"),
    "icon_cj_supertroops": ("Super Troops", "超级兵种"),
    "icon_cj_th19_variants": ("TH19 Variants", "19本变体"),
    "icon_cj_trader": ("Trader", "商人"),
}

# Friendly labels for ui/sc/icons.sc exports.
UI_ICON_LABELS = {
    "icon_arrow_green_up": ("Upgrade Arrow", "升级箭头"),
    "icon_arrow_white_left": ("Back Arrow", "返回箭头"),
    "icon_badge_green_checkmark": ("Checkmark Badge", "完成勾选"),
    "icon_badge_heart": ("Heart Badge", "爱心标记"),
    "icon_badge_info": ("Info Badge", "信息标记"),
    "icon_badge_upgrading": ("Upgrading Badge", "升级中标记"),
    "icon_bolt": ("Bolt", "闪电"),
    "icon_bolts": ("Bolts", "双闪电"),
    "icon_builder": ("Builder", "建筑工人"),
    "icon_builder_goblin": ("Goblin Builder", "哥布林建筑工人"),
    "icon_builder_master": ("Master Builder", "建筑大师"),
    "icon_builder_otto": ("O.T.T.O Builder", "奥托建筑工人"),
    "icon_clock": ("Clock", "时钟"),
    "icon_cosmetics_hanger": ("Cosmetics", "外观衣架"),
    "icon_edit": ("Edit", "编辑"),
    "icon_lock": ("Locked", "锁定"),
    "icon_research": ("Research", "研究"),
    "icon_trophy": ("Trophy", "奖杯"),
    "icon_simple_crown": ("Crown (Simple)", "简约皇冠"),
    "icon_simple_gear": ("Settings Gear", "设置齿轮"),
    "icon_simple_shield": ("Shield (Simple)", "简约盾牌"),
    "icon_simple_small_X": ("Close", "关闭"),
    "icon_simple_small_add": ("Add", "添加"),
    "icon_simple_small_edit": ("Edit (Small)", "小编辑"),
    "icon_simple_small_eye": ("View", "查看"),
    "icon_simple_small_share_android": ("Share (Android)", "安卓分享"),
    "icon_simple_small_share_ios": ("Share (iOS)", "iOS 分享"),
    "icon_simple_swap": ("Swap", "切换"),
    "icon_simple_sword": ("Sword (Simple)", "简约利剑"),
    "icon_resource_gold": ("Gold (HD)", "金币（新版）"),
    "icon_resource_elixir": ("Elixir (HD)", "圣水（新版）"),
    "icon_resource_elixir_dark": ("Dark Elixir (HD)", "暗黑重油（新版）"),
    "icon_resource_elixir_green": ("Sour Elixir (HD)", "活动圣水（新版）"),
    "icon_resource_builder_gold": ("Builder Gold (HD)", "建筑大师金币（新版）"),
    "icon_resource_elixir_builder": ("Builder Elixir (HD)", "建筑大师圣水（新版）"),
    "icon_resource_gem": ("Gems (HD)", "宝石（新版）"),
    "icon_resource_league_medal": ("League Medals (HD)", "联赛奖章（新版）"),
    "icon_resource_ore_shiny": ("Shiny Ore (HD)", "闪亮矿石（新版）"),
    "icon_resource_ore_glowy": ("Glowy Ore (HD)", "璀璨矿石（新版）"),
    "icon_resource_ore_starry": ("Starry Ore (HD)", "星辉矿石（新版）"),
    "icon_resource_sparky_stone": ("Sparky Stone (HD)", "电涌灵石（新版）"),
    "icon_item_book_of_building": ("Book of Building (HD)", "建筑之书（新版）"),
    "icon_item_book_of_everything": ("Book of Everything (HD)", "万能之书（新版）"),
    "icon_item_book_of_fighting": ("Book of Fighting (HD)", "战斗之书（新版）"),
    "icon_item_book_of_heroes": ("Book of Heroes (HD)", "英雄之书（新版）"),
    "icon_item_book_of_spells": ("Book of Spells (HD)", "法术之书（新版）"),
    "icon_item_consumable_builder_bite": ("Builder Bite (HD)", "建筑工人大餐（新版）"),
    "icon_item_consumable_cc_cake": ("Clan Castle Cake (HD)", "部落城堡蛋糕（新版）"),
    "icon_item_consumable_mighty_morsel": ("Mighty Morsel (HD)", "能量点心（新版）"),
    "icon_item_consumable_power_pancake": ("Power Pancakes (HD)", "战力煎饼（新版）"),
    "icon_item_consumable_study_soup": ("Study Soup (HD)", "研究浓汤（新版）"),
    "icon_item_consumable_training_treat": ("Training Treat (HD)", "训练甜点（新版）"),
    "icon_item_hammer_of_building": ("Hammer of Building (HD)", "建筑之锤（新版）"),
    "icon_item_hammer_of_fighting": ("Hammer of Fighting (HD)", "战斗之锤（新版）"),
    "icon_item_hammer_of_heroes": ("Hammer of Heroes (HD)", "英雄之锤（新版）"),
    "icon_item_hammer_of_spells": ("Hammer of Spells (HD)", "法术之锤（新版）"),
    "icon_item_jar_of_stars": ("Builder Star Jar (HD)", "建筑大师星瓶（新版）"),
    "icon_item_potion_builder": ("Builder Potion (HD)", "建筑工人药水（新版）"),
    "icon_item_potion_clock_tower": ("Clock Tower Potion (HD)", "时光钟楼药水（新版）"),
    "icon_item_potion_hero": ("Hero Potion (HD)", "英雄药水（新版）"),
    "icon_item_potion_pet": ("Pet Potion (HD)", "战宠药水（新版）"),
    "icon_item_potion_power": ("Power Potion (HD)", "力量药水（新版）"),
    "icon_item_potion_research": ("Research Potion (HD)", "研究药水（新版）"),
    "icon_item_potion_resource": ("Resource Potion (HD)", "资源药水（新版）"),
    "icon_item_potion_super": ("Super Potion (HD)", "超级药水（新版）"),
    "icon_item_resource_capital_gold": ("Capital Gold (HD)", "都城金币（新版）"),
    "icon_item_resource_capital_raid_medal": ("Raid Medals (HD)", "突袭奖章（新版）"),
    "icon_item_ring_wall": ("Wall Ring (HD)", "壁垒之戒（新版）"),
    "icon_item_rune_of_builder_elixir": ("Rune of Builder Elixir (HD)", "建筑大师圣水符石（新版）"),
    "icon_item_rune_of_builder_gold": ("Rune of Builder Gold (HD)", "建筑大师金币符石（新版）"),
    "icon_item_rune_of_dark_elixir": ("Rune of Dark Elixir (HD)", "暗黑重油符石（新版）"),
    "icon_item_rune_of_elixir": ("Rune of Elixir (HD)", "圣水符石（新版）"),
    "icon_item_rune_of_gold": ("Rune of Gold (HD)", "金币符石（新版）"),
    "icon_item_shovel_of_obstacles": ("Shovel of Obstacles (HD)", "移位任意铲（新版）"),
}

STAT_ICON_LABELS = {
    "icon_info_attack_speed": ("Attack Speed", "攻击速度"),
    "icon_info_brewing_capacity": ("Brewing Capacity", "配制容量"),
    "icon_info_burst_amount": ("Burst Amount", "连发次数"),
    "icon_info_capacity_elixir": ("Elixir Capacity", "圣水容量"),
    "icon_info_capacity_elixir_builder": ("Builder Elixir Capacity", "夜世界圣水容量"),
    "icon_info_capacity_elixir_dark": ("Dark Elixir Capacity", "暗黑重油容量"),
    "icon_info_capacity_gem": ("Gem Capacity", "宝石容量"),
    "icon_info_capacity_gold": ("Gold Capacity", "金币容量"),
    "icon_info_capacity_gold_builder": ("Builder Gold Capacity", "夜世界金币容量"),
    "icon_info_capacity_housing": ("Housing Space", "部队容量"),
    "icon_info_capacity_siege": ("Siege Capacity", "攻城机器容量"),
    "icon_info_capacity_spell": ("Spell Capacity", "法术容量"),
    "icon_info_capacity_spell_storage": ("Spell Storage", "法术存储"),
    "icon_info_convert_arrows": ("Convert Rate", "转换效率"),
    "icon_info_damage": ("Damage", "伤害"),
    "icon_info_damage_radius": ("Splash Radius", "溅射范围"),
    "icon_info_freeze_percentage": ("Freeze Effect", "减速/冰冻效果"),
    "icon_info_gem": ("Gem Cost", "宝石消耗"),
    "icon_info_heal_hero": ("Hero Healing", "英雄治疗"),
    "icon_info_heal_time": ("Recovery Time", "恢复时间"),
    "icon_info_heal_troop": ("Troop Healing", "部队治疗"),
    "icon_info_hero": ("Hero", "英雄属性"),
    "icon_info_hp": ("Hitpoints", "生命值"),
    "icon_info_hp_percentage": ("HP Percentage", "生命值比例"),
    "icon_info_invisibility": ("Invisibility", "隐身时长"),
    "icon_info_magnifying_glass": ("Inspect", "侦察/详情"),
    "icon_info_max_resources": ("Max Resources", "最大资源"),
    "icon_info_poison_damage": ("Poison Damage", "持续伤害"),
    "icon_info_range": ("Attack Range", "射程"),
    "icon_info_rate_dark_elixir": ("Dark Elixir Rate", "暗黑重油产量"),
    "icon_info_rate_elixir": ("Elixir Rate", "圣水产量"),
    "icon_info_rate_gold": ("Gold Rate", "金币产量"),
    "icon_info_repair_per_second": ("Repair Per Second", "每秒修复"),
    "icon_info_research_speed": ("Research Speed", "研究速度"),
    "icon_info_skeleton": ("Skeletons", "召唤骷髅"),
    "icon_info_spawntroops": ("Spawned Troops", "召唤部队"),
    "icon_info_spring_housing": ("Spring Capacity", "弹射容量"),
    "icon_info_stun_duration": ("Stun Duration", "眩晕时长"),
    "icon_info_targets": ("Target Type", "攻击目标"),
    "icon_info_time_boosted": ("Boost Duration", "加速时长"),
    "icon_info_wind_power": ("Push Strength", "击退强度"),
}

SKIN_LABELS = {
    "aq_original": ("Archer Queen (Default)", "弓箭女皇（默认）"),
    "bc_original": ("Battle Copter (Default)", "战斗直升机（默认）"),
    "bk_original": ("Barbarian King (Default)", "野蛮人之王（默认）"),
    "bm_original": ("Battle Machine (Default)", "战争机器（默认）"),
    "builder_original": ("Builder (Default)", "建筑工人（默认）"),
    "dd_original": ("Dragon Duke (Default)", "飞龙公爵（默认）"),
    "guardian_longshot": ("Longshot Guardian", "远袭者守护者"),
    "guardian_smasher": ("Smasher Guardian", "粉碎者守护者"),
    "gw_original": ("Grand Warden (Default)", "大守护者（默认）"),
    "mp_original": ("Minion Prince (Default)", "亡灵王子（默认）"),
    "rc_original": ("Royal Champion (Default)", "飞盾战神（默认）"),
}

SCENERY_LABELS = {
    "scenery_homevillage": ("Classic Home Village", "经典家乡场景"),
    "scenery_basic_jungle": ("Jungle Scenery", "幽静丛林场景"),
    "scenery_warbase_original": ("Classic War Base", "经典部落战场景"),
    "scenery_builderbase_stage01": ("Builder Base Stage 1", "夜世界第一阶段场景"),
    "scenery_builderbase_stage02": ("Builder Base Stage 2", "夜世界第二阶段场景"),
    "scenery_builderbase_ofthenorth": ("Of the North Scenery", "北境雪原场景"),
    "village_bgr_image": ("Home Village Preview", "家乡背景预览"),
    "war_bgr_image": ("War Base Preview", "部落战背景预览"),
    "bb_stage1_bgr_image": ("Builder Base 1 Preview", "夜世界1阶段背景预览"),
    "bb_stage2_bgr_image": ("Builder Base 2 Preview", "夜世界2阶段背景预览"),
    "clan_capital_core_bgr_image": ("Clan Capital Core Preview", "部落都城核心背景预览"),
    "clan_capital_layout2_1_bgr_image": ("Clan Capital District Preview", "部落都城子城区背景预览"),
    "book_of_clash_01_bgr_image": ("Books of Clash Preview", "冲突与战争背景预览"),
    "war_league_23_bgr_image": ("War Arena Scenery Preview", "部落联赛背景预览"),
}


def safe_filename(name):
    if not name or any(c in name for c in "/\\:\0"):
        raise ValueError(f"Unsafe icon filename {name!r}")
    return name


def title_from_slug(slug, strip_prefix=""):
    raw = slug.removeprefix(strip_prefix) if strip_prefix else slug
    return " ".join(part.capitalize() for part in raw.split("_") if part)


def collect(ui, catalog):
    en, cn = ui.locale("texts"), ui.locale("cn")
    items = []

    def add(category, folder, table, row, filename, field="IconExportName", swf_field="IconSWF", **details):
        safe_filename(filename)
        swf = row.get(swf_field) or "sc/ui.sc"
        export = row[field]
        pkg = ui.package(swf)
        if export not in pkg.exports:
            raise ValueError(f"Unsupported icon reference for {filename}: {swf}:{export}")
        tid = row.get("TID", "")
        entry = dict(
            category=category,
            name=en.get(tid) or filename,
            zh=cn.get(tid) or filename,
            file=f"{folder}/{filename}.png",
            source_table=table,
            source_name=row["Name"],
            export=export,
            **details,
        )
        if swf != "sc/ui.sc":
            entry["swf"] = swf
        items.append(entry)

    # ------------------------------------------------------------------
    # 1. Existing core catalog (356 icons — keep paths/categories intact)
    # ------------------------------------------------------------------
    for group, folder, table, key in GROUPS:
        lookup = {}
        for row in ui.table(table):
            if not row["IconExportName"] or row.get("Deprecated") == "TRUE" or row["Name"].upper().startswith("UNUSED"):
                continue
            if table == "characters" and row["Name"].startswith("BB ") != (key == "BUILDER_TROOPS"):
                continue
            # The canonical record precedes equivalent event/defensive units.
            lookup.setdefault(en.get(row["TID"]), row)
        names = catalog[key]
        for name in sorted(names) if isinstance(names, frozenset) else names:
            if name not in lookup:
                raise ValueError(f"Cannot map {key} / {name} in {table}.csv")
            row = lookup[name]
            filename = (
                "Baby Dragon Builder" if key == "BUILDER_TROOPS" and name == "Baby Dragon" else name
            )
            existing = catalog["ICONS_DIR"] / "army" / folder / f"{filename}.png"
            details = {"present_in_project": existing.is_file()}
            if table == "character_items":
                details["allowed_heroes"] = row["AllowedCharacters"].strip(";").split(";")
            add(group, "army/" + folder, table, row, filename, **details)

    core_exports = {item["export"] for item in items}

    for row in ui.table("league_tiers"):
        name = en[row["TID"]]
        rank = None
        if "_rank" in row["IconExportName"]:
            # Internal suffixes 3/2/1 run backwards within each group.
            suffix = re.search(r"(\d+)$", name)
            if not suffix:
                raise ValueError(f"No display rank for {name}")
            rank = int(suffix[1])
        add("玩家联赛", "leagueTier", "league_tiers", row, name, rendered_level=rank)

    for row in ui.table("war_leagues"):
        add(
            "部落战联赛",
            "warLeague",
            "war_leagues",
            row,
            en[row["TID"]],
            field="SmallIconExportName",
            tier=int(row["Tier"] or 0),
        )

    for group, folder, table in [
        ("夜世界联赛", "builderLeague", "leagues2"),
        ("都城联赛", "capitalLeague", "capital_leagues"),
        ("玩家标签", "playerLabels", "player_tags"),
        ("部落标签", "clanLabels", "clan_tags"),
    ]:
        for row in ui.table(table):
            details = {}
            if table in ("leagues2", "capital_leagues"):
                tid = ui.badge_tid(row["IconExportName"])
                if tid:
                    details["rendered_level"] = cn[tid] if table == "leagues2" else en[tid]
            add(group, folder, table, row, en[row["TID"]], **details)

    # Hall icons are level-specific UI symbols. buildings.csv points to the in-village models.
    for prefix, name, zh in [("th", "Town Hall", "大本营"), ("bh", "Builder Hall", "建筑大师大本营")]:
        levels = sorted(int(m[1]) for key in ui.exports if (m := re.fullmatch(rf"{prefix}_lvl(\d+)_icon", key)))
        for level in levels:
            items.append(dict(
                category=zh, name=f"{name} {level}", zh=f"{level}级{zh}", level=level,
                file=f"halls/{prefix}-{level}.png", export=f"{prefix}_lvl{level}_icon",
            ))

    # ------------------------------------------------------------------
    # 2. Additional categorized icon sets
    # ------------------------------------------------------------------

    # Capital Peak & District Hall levels from sc/buildings_cc.sc
    cc_buildings = ui.package("sc/buildings_cc.sc")
    for prefix, symbol_prefix, name, zh in [
        ("ch", "d0_HQ", "Capital Hall", "都城之巅"),
        ("dh", "d1_HQ", "District Hall", "都城子城区大本营"),
    ]:
        levels = sorted(
            int(m[1])
            for key in cc_buildings.exports
            if (m := re.fullmatch(rf"{symbol_prefix}_lvl(\d+)", key))
        )
        for level in levels:
            items.append(
                dict(
                    category=zh,
                    name=f"{name} {level}",
                    zh=f"{level}级{zh}",
                    level=level,
                    file=f"halls/{prefix}-{level}.png",
                    swf="sc/buildings_cc.sc",
                    export=f"{symbol_prefix}_lvl{level:02d}",
                )
            )

    # Legacy trophy leagues (HD HUD badge + roman numeral)
    for row in ui.table("leagues"):
        details = {}
        tid = ui.badge_tid(row["IconExportName"])
        if tid:
            details["rendered_level"] = en[tid]
        add(
            "经典联赛",
            "legacyLeague",
            "leagues",
            row,
            en[row["TID"]],
            field="LeagueBannerIconHUD",
            **details,
        )

    # Clan War League large badges
    for row in ui.table("war_leagues"):
        add(
            "部落战联赛大图",
            "warLeagueLarge",
            "war_leagues",
            row,
            en[row["TID"]],
            field="IconExportName",
            tier=int(row["Tier"] or 0),
        )

    # Resources & currencies (deduplicated by visual export)
    seen_resources = set()
    for row in ui.table("resources"):
        exp = row.get("IconExportName", "")
        swf = row.get("IconSWF", "")
        if not exp or not swf or row["Name"].startswith(("War", "Banked", "ClanEvent", "Crafting")):
            continue
        key = (swf, exp)
        if key in seen_resources:
            continue
        seen_resources.add(key)
        add("资源与货币", "resources", "resources", row, en.get(row["TID"]) or row["Name"])

    # Magic items & Magic snacks
    for row in ui.table("boosters"):
        add("魔法物品", "magicItems", "boosters", row, en[row["TID"]])
    for row in ui.table("consumables"):
        add("魔法零食", "consumables", "consumables", row, en[row["TID"]])

    # Clan Capital troops & spells
    seen_cc_troops = set()
    used_cc_files = set()
    for row in ui.table("capital_characters"):
        exp = row.get("IconExportName", "")
        if not exp or row["Name"].startswith(("Unused", "Defensive")) or exp in seen_cc_troops:
            continue
        if exp not in ui.exports:
            continue
        seen_cc_troops.add(exp)
        fname = en.get(row["TID"]) or row["Name"]
        if fname.casefold() in used_cc_files:
            fname = row["Name"]
        used_cc_files.add(fname.casefold())
        add("都城兵种", "capitalArmy/troops", "capital_characters", row, fname)

    for row in ui.table("capital_spells"):
        if not row.get("IconExportName") or row["IconExportName"] not in ui.exports:
            continue
        add("都城法术", "capitalArmy/spells", "capital_spells", row, en[row["TID"]])

    # Event / temporary troops & spells (only unique icons not already in core army)
    seen_event_troops = set()
    used_event_files = set()
    for row in ui.table("characters"):
        exp = row.get("IconExportName", "")
        name = row["Name"]
        if (
            not exp
            or exp in core_exports
            or exp in seen_event_troops
            or exp not in ui.exports
            or row.get("Deprecated") == "TRUE"
            or name.startswith(
                (
                    "UNUSED",
                    "Unused",
                    "Prototype",
                    "Tutorial",
                    "Defensive",
                    "DEPRECATED",
                    "Event ",
                    "MP Equipment",
                    "GW Equipment",
                    "Seasonal Defense",
                    "BB MovingCannon",
                )
            )
        ):
            continue
        seen_event_troops.add(exp)
        # Prefer explicit display name for Golden Dragon / Elephant Rider variants.
        fname = "Golden Dragon" if name == "Golden Dragon" else (
            "Elephant Rider" if exp == "icon_unit_elephant_rider" else (en.get(row["TID"]) or name)
        )
        if fname.casefold() in used_event_files:
            fname = name
        used_event_files.add(fname.casefold())
        details = {}
        if name == "Golden Dragon":
            details = {}
        add("活动与衍生兵种", "eventArmy/troops", "characters", row, fname, **details)
        if name == "Golden Dragon":
            items[-1]["name"] = "Golden Dragon"
            items[-1]["zh"] = "黄金飞龙"
        elif exp == "icon_unit_elephant_rider":
            items[-1]["name"] = "Elephant Rider"
            items[-1]["zh"] = "大象骑士"

    seen_event_spells = set()
    cc_spell_exports = {
        r["IconExportName"] for r in ui.table("capital_spells") if r.get("IconExportName")
    }
    for row in ui.table("spells"):
        exp = row.get("IconExportName", "")
        if (
            not exp
            or exp in core_exports
            or exp in cc_spell_exports
            or exp in seen_event_spells
            or exp not in ui.exports
            or row.get("Deprecated") == "TRUE"
            or exp.startswith("icon_unit_")
        ):
            continue
        seen_event_spells.add(exp)
        add("活动法术", "eventArmy/spells", "spells", row, en.get(row["TID"]) or row["Name"])

    # Guardians (active non-deprecated Town Hall guardians)
    for row in ui.table("guardians"):
        if row.get("Deprecated") == "TRUE" or not row.get("IconExportName"):
            continue
        add("大本营守护者", "guardians", "guardians", row, en.get(row["TID"]) or row["Name"])

    # Village Helpers (dedicated select portrait for each helper)
    for row in ui.table("villager_apprentices"):
        add(
            "村庄助手",
            "helpers",
            "villager_apprentices",
            row,
            en.get(row["TID"]) or row["Name"],
            field="IconExportNameSelect",
        )

    # Chests & Card Packs (deduplicated by visual export)
    seen_chests = set()
    used_chest_files = set()
    for row in ui.table("random_reward_boxes"):
        exp = row.get("IconExportName", "")
        if not exp or exp in seen_chests or exp not in ui.exports:
            continue
        seen_chests.add(exp)
        en_name = en.get(row["TID"]) or row["Name"]
        fname = en_name if en_name.casefold() not in used_chest_files else row["Name"]
        used_chest_files.add(fname.casefold())
        add("宝箱与卡包", "chests", "random_reward_boxes", row, fname)

    # Shields from sc/shop.sc (deduplicated by visual export)
    seen_shields = set()
    used_shield_files = set()
    for row in ui.table("shields"):
        exp = row.get("IconExportName", "")
        swf = row.get("IconSWF", "")
        if not exp or not swf or (swf, exp) in seen_shields:
            continue
        seen_shields.add((swf, exp))
        en_name = en.get(row["TID"]) or row["Name"]
        fname = en_name if en_name.casefold() not in used_shield_files else row["Name"]
        used_shield_files.add(fname.casefold())
        add("村庄护盾", "shields", "shields", row, fname)

    # Emotes from sc/emotes.sc (deduplicated by visual export)
    seen_emotes = set()
    used_emote_files = set()
    for row in ui.table("emotes"):
        exp = row.get("IconExportName", "")
        swf = row.get("IconSWF", "")
        if not exp or not swf or (swf, exp) in seen_emotes:
            continue
        seen_emotes.add((swf, exp))
        en_name = en.get(row["TID"]) or row["Name"]
        fname = re.sub(r'[<>:"/\\|?*]', "", en_name).strip() or row["Name"]
        if fname.casefold() in used_emote_files:
            fname = row["Name"]
        used_emote_files.add(fname.casefold())
        add("表情", "emotes", "emotes", row, fname)

    # Chief's Journey feature icons from sc/chiefs_journey.sc
    cj_pkg = ui.package("sc/chiefs_journey.sc")
    for exp in sorted(k for k in cj_pkg.exports if k.startswith("icon_cj_")):
        en_name, zh_name = FEATURE_LABELS.get(exp, (title_from_slug(exp, "icon_cj_"), exp))
        items.append(
            dict(
                category="系统功能图标",
                name=en_name,
                zh=zh_name,
                file=f"features/{exp}.png",
                swf="sc/chiefs_journey.sc",
                export=exp,
            )
        )

    # Modern UI icons & stat icons from ui/sc/icons.sc + curated HUD/UI icons
    ui_icons_pkg = ui.package("ui/sc/icons.sc")
    for exp in sorted(ui_icons_pkg.exports):
        if exp.startswith("icon_info_"):
            en_name, zh_name = STAT_ICON_LABELS.get(exp, (title_from_slug(exp, "icon_info_"), exp))
            items.append(
                dict(
                    category="属性面板图标",
                    name=en_name,
                    zh=zh_name,
                    file=f"statIcons/{exp}.png",
                    swf="ui/sc/icons.sc",
                    export=exp,
                    min_size=8,
                )
            )
        else:
            en_name, zh_name = UI_ICON_LABELS.get(exp, (title_from_slug(exp, "icon_"), exp))
            items.append(
                dict(
                    category="通用 UI 图标",
                    name=en_name,
                    zh=zh_name,
                    file=f"uiIcons/{exp}.png",
                    swf="ui/sc/icons.sc",
                    export=exp,
                    min_size=8,
                )
            )

    for swf, exp, en_name, zh_name in EXTRA_UI_ICONS:
        pkg = ui.package(swf)
        if exp not in pkg.exports:
            raise ValueError(f"Missing curated UI icon {swf}:{exp}")
        entry = dict(
            category="通用 UI 图标",
            name=en_name,
            zh=zh_name,
            file=f"uiIcons/{exp}.png",
            export=exp,
            min_size=8,
        )
        if swf != "sc/ui.sc":
            entry["swf"] = swf
        items.append(entry)

    # Clan badge borders from sc/ui.sc
    for exp in sorted(k for k in ui.exports if k.startswith("badge_border_")):
        suffix = exp.removeprefix("badge_border_")
        items.append(
            dict(
                category="部落徽章边框",
                name=f"Clan Badge Border {suffix.upper()}",
                zh=f"部落徽章边框 {suffix.upper()}",
                file=f"clanBadges/{exp}.png",
                export=exp,
                min_size=8,
            )
        )

    # Bundled default skin portraits & scenery icons (standalone .sctx files)
    for asset in sorted(n for n in ui.apk.namelist() if n.startswith("assets/image/skin_icons/") and n.endswith(".sctx")):
        stem = Path(asset).stem
        en_name, zh_name = SKIN_LABELS.get(stem, (title_from_slug(stem), stem))
        items.append(
            dict(
                category="基础皮肤头像",
                name=en_name,
                zh=zh_name,
                file=f"skins/{stem}.png",
                asset=asset,
            )
        )

    for asset in sorted(n for n in ui.apk.namelist() if n.startswith("assets/image/background_icons/") and n.endswith(".sctx")):
        stem = Path(asset).stem
        en_name, zh_name = SCENERY_LABELS.get(stem, (title_from_slug(stem), stem))
        items.append(
            dict(
                category="基础场景缩略图",
                name=en_name,
                zh=zh_name,
                file=f"sceneries/{stem}.png",
                asset=asset,
            )
        )

    if len({item["file"].casefold() for item in items}) != len(items):
        seen = set()
        dups = [i["file"] for i in items if i["file"].casefold() in seen or seen.add(i["file"].casefold())]
        raise ValueError(f"Duplicate output paths in catalog: {dups[:5]}")
    return items


def generate(apk, folder):
    catalog = runpy.run_path(str(ROOT / "autoclash/search/catalog.py"))
    with zipfile.ZipFile(apk) as archive:
        version = json.loads(archive.read("assets/fingerprint.json"))["version"]
        ui = UI(archive)
        items = collect(ui, catalog)
        for item in items:
            if "asset" in item:
                image = ui.render_sctx(item["asset"])
            else:
                min_size = item.pop("min_size", 30)
                image = ui.render(
                    item["export"],
                    item.get("rendered_level"),
                    item.get("tier"),
                    sc_path=item.get("swf", "sc/ui.sc"),
                    min_size=min_size,
                )
            path = folder / item["file"]
            path.parent.mkdir(parents=True, exist_ok=True)
            image.save(path)
            with Image.open(path) as check:
                if check.mode != "RGBA" or check.size != image.size:
                    raise ValueError(f"Invalid output: {path}")
                check.verify()
            item.update(width=image.width, height=image.height)

    manifest = dict(apk=apk.name, asset_version=version, items=items)
    (folder / "manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    write_preview(folder, manifest)
    missing = sum(i.get("present_in_project") is False for i in items)
    print(f"{apk.name} · 素材版本 {version} · {len(items)} 个 PNG · 旧版静态目录 army 缺少 {missing} 个")
    expected = {name: hero for hero, names in catalog["EQUIPMENT_BY_HERO"] for name in names}
    for item in items:
        if "allowed_heroes" in item and expected[item["name"]] not in item["allowed_heroes"]:
            print(
                f"装备分组差异 {item['name']} · APK {item['allowed_heroes']} · 项目 {expected[item['name']]}"
            )


def publish(stage, target, check):
    generated = {p.relative_to(stage) for p in stage.rglob("*") if p.is_file()}
    existing = {p.relative_to(target) for p in target.rglob("*.png")}
    extra = existing - generated
    if extra:
        raise ValueError(
            f"Output contains obsolete or unrelated PNGs. Review before refreshing: {sorted(extra)[:5]}"
        )
    changed = []
    for rel in sorted(generated):
        dest = target / rel
        if dest.resolve() != dest:
            raise ValueError(f"Refusing to write through a symlink: {dest}")
        if not dest.exists() or dest.read_bytes() != (stage / rel).read_bytes():
            changed.append(rel)
    if check and changed:
        raise ValueError(f"{len(changed)} files differ, including {changed[:5]}")
    for rel in changed:
        dest = target / rel
        dest.parent.mkdir(parents=True, exist_ok=True)
        (stage / rel).replace(dest)
    print(f"{target} · {'核对通过' if check else f'更新 {len(changed)} 个文件'}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "apk", nargs="?", type=Path, help="Local APK (default: the only APK in res/apk)"
    )
    parser.add_argument(
        "--check",
        action="store_true",
        help="Rebuild temporarily and compare without writing icons/",
    )
    args = parser.parse_args()
    apk = args.apk
    if not apk:
        candidates = sorted(WORK.glob("*.apk"))
        if len(candidates) != 1:
            parser.error("Specify one APK path when res/apk contains zero or multiple APKs.")
        apk = candidates[0]
    if not apk.is_file() or not zipfile.is_zipfile(apk):
        parser.error(f"Invalid APK: {apk}")
    try:
        with tempfile.TemporaryDirectory(prefix=".extract-", dir=WORK) as tmp:
            stage = Path(tmp)
            generate(apk, stage)
            publish(stage, WORK / "icons", args.check)
    except (KeyError, ValueError, zipfile.BadZipFile) as exc:
        parser.exit(1, f"Extraction failed: {exc}\n")


if __name__ == "__main__":
    main()
