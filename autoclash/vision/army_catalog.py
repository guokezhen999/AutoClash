"""Extensible catalog and configuration helpers for Home Village army deployment."""

from dataclasses import dataclass
from pathlib import Path
from urllib.parse import quote


ARMY_DIR = Path(__file__).resolve().parents[2] / 'res' / 'template' / 'army'
DEFAULT_DEPLOYABLE_SPELLS = frozenset({'克隆法术', '狂暴法术', '图腾法术'})
ARMY_CATEGORIES: tuple[tuple[str, str], ...] = (
    ('troop', '兵种'),
    ('spell', '法术'),
    ('hero', '英雄'),
    ('siege', '攻城机器'),
    ('limited_troop', '限时兵种'),
)
DEPLOY_ENTRY_CATEGORIES = frozenset({'troop', 'limited_troop', 'hero', 'siege'})


@dataclass(frozen=True)
class ArmyUnitSpec:
    id: str
    label: str
    category: str
    category_label: str
    icon_path: Path
    default: bool = True


_CACHE: dict[Path, tuple[tuple, dict[str, ArmyUnitSpec]]] = {}


def _catalog_signature(root: Path) -> tuple:
    entries = []
    for category, folder_name in ARMY_CATEGORIES:
        folder = root / folder_name
        if not folder.is_dir():
            entries.append((category, ()))
            continue
        files = []
        for path in sorted(folder.glob('*.png')):
            try:
                st = path.stat()
                files.append((path.name, st.st_mtime_ns, st.st_size))
            except OSError:
                continue
        entries.append((category, tuple(files)))
    return tuple(entries)


def load_army_catalog(root: Path | None = None) -> dict[str, ArmyUnitSpec]:
    """Discover deployable Home Village units from res/template/army/{兵种,限时兵种,法术,英雄,攻城机器}."""
    base = Path(root).resolve() if root is not None else ARMY_DIR.resolve()
    sig = _catalog_signature(base)
    cached = _CACHE.get(base)
    if cached is not None and cached[0] == sig:
        return cached[1]

    specs: dict[str, ArmyUnitSpec] = {}
    for category, category_label in ARMY_CATEGORIES:
        folder = base / category_label
        if not folder.is_dir():
            continue
        for path in sorted(folder.glob('*.png')):
            unit_id = path.stem.strip()
            if not unit_id:
                continue
            if unit_id in specs:
                raise ValueError(f'不同分类的模板名称重复：{unit_id}')
            is_default = True if category != 'spell' else (unit_id in DEFAULT_DEPLOYABLE_SPELLS)
            specs[unit_id] = ArmyUnitSpec(
                id=unit_id,
                label=unit_id,
                category=category,
                category_label=category_label,
                icon_path=path.resolve(),
                default=is_default,
            )

    _CACHE[base] = (sig, specs)
    return specs


def default_army_units(root: Path | None = None) -> tuple[str, ...]:
    catalog = load_army_catalog(root)
    return tuple(spec.id for spec in catalog.values() if spec.default)


def limited_troop_units(root: Path | None = None) -> tuple[str, ...]:
    catalog = load_army_catalog(root)
    return tuple(spec.id for spec in catalog.values() if spec.category == 'limited_troop')


def get_army_unit_icon_path(unit_id: str, root: Path | None = None) -> Path | None:
    spec = load_army_catalog(root).get(unit_id)
    return spec.icon_path if spec is not None else None


def normalize_army_units(units, *, root: Path | None = None, strict: bool = True) -> tuple[str, ...]:
    catalog = load_army_catalog(root)
    if units is None:
        return default_army_units(root)
    seen = set()
    invalid = []
    for item in units:
        if not isinstance(item, str) or item not in catalog:
            invalid.append(item)
        else:
            seen.add(item)
    if invalid and strict:
        names = '、'.join(str(x) for x in invalid)
        raise ValueError(f'不支持的家乡进攻单位：{names}')
    return tuple(unit_id for unit_id in catalog if unit_id in seen)


def army_units_issue(units, *, root: Path | None = None) -> str | None:
    catalog = load_army_catalog(root)
    if not catalog:
        return None
    selected = normalize_army_units(units, root=root, strict=False)
    if not selected:
        return '请至少选择一项要放置的兵种、英雄或攻城机器'
    if not any(catalog[unit_id].category in DEPLOY_ENTRY_CATEGORIES for unit_id in selected):
        return '请至少选择一项要放置的兵种、英雄或攻城机器（不能仅勾选法术）'
    return None


def army_catalog_payload(root: Path | None = None) -> list[dict]:
    catalog = load_army_catalog(root)
    return [
        {
            'id': spec.id,
            'label': spec.label,
            'category': spec.category,
            'category_label': spec.category_label,
            'icon_url': f'/api/home-army/units/{quote(spec.id, safe="")}/icon',
            'default': spec.default,
        }
        for spec in catalog.values()
    ]


def army_styles_issue(styles) -> str | None:
    """Validate saved rules again at queue time in case the template library changed."""
    catalog = load_army_catalog()
    names = set()
    for index, style in enumerate(styles or (), 1):
        name = style['name'].strip()
        if not name or name in names:
            return f'第 {index} 个流派名称为空或重复'
        names.add(name)
        required = style['match_troops']
        if not required or any(unit not in catalog or catalog[unit].category != 'troop' for unit in required):
            return f'流派「{name}」请选择有效的识别兵种'
        deploy = style['deploy_units']
        if any(unit not in catalog for unit in deploy):
            return f'流派「{name}」包含已失效的放置单位'
        issue = army_units_issue(deploy)
        if issue:
            return f'流派「{name}」{issue}'
    return None


def match_army_style(styles, detected_troops):
    """Return the first matching rule, before filtering the army for deployment."""
    detected = set(detected_troops)
    for style in styles or ():
        required = set(style['match_troops'])
        if not required:
            continue
        if style.get('mode', 'all') == 'any':
            if required & detected:
                return style
        elif required <= detected:
            return style
    return None
