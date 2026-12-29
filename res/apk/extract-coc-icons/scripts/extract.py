"""Extract the AutoClash catalog from a local CoC APK. Run from res/apk."""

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


def collect(ui, catalog):
    en, cn = ui.locale("texts"), ui.locale("cn")
    items = []

    def add(category, folder, table, row, filename, **details):
        if not filename or any(c in filename for c in "/\\:\0"):
            raise ValueError(f"Unsafe icon filename {filename!r}")
        field = "SmallIconExportName" if table == "war_leagues" else "IconExportName"
        if row["IconSWF"] != "sc/ui.sc" or row[field] not in ui.exports:
            raise ValueError(f"Unsupported icon reference for {filename}: {row[field]}")
        items.append(
            dict(
                category=category,
                name=en[row["TID"]],
                zh=cn.get(row["TID"]) or filename,
                file=f"{folder}/{filename}.png",
                source_table=table,
                source_name=row["Name"],
                export=row[field],
                **details,
            )
        )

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

    if len({item["file"].casefold() for item in items}) != len(items):
        raise ValueError("Duplicate output paths in catalog")
    return items


def generate(apk, folder):
    catalog = runpy.run_path(str(ROOT / "autoclash/search/catalog.py"))
    with zipfile.ZipFile(apk) as archive:
        version = json.loads(archive.read("assets/fingerprint.json"))["version"]
        ui = UI(archive)
        items = collect(ui, catalog)
        for item in items:
            image = ui.render(item["export"], item.get("rendered_level"), item.get("tier"))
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
