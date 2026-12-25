"""Extensible catalog and configuration helpers for Clan Games tasks."""

from dataclasses import dataclass
import json
from pathlib import Path
from urllib.parse import quote


CLAN_GAMES_DIR = Path(__file__).resolve().parents[2] / 'res/template/clan_games'
DEFAULT_THRESHOLD = 0.82
VALID_MODES = ('accept', 'abandon_only')
VALID_AFTER_MAX_SCORE = ('stop', 'abandon_only')
TASK_CATEGORIES: tuple[tuple[str, str], ...] = (
    ('destroy_building', '摧毁建筑'),
    ('kill_hero', '击杀英雄'),
    ('collect_resource', '获得资源'),
    ('attack', '进攻任务'),
)
TASK_CATEGORY_LABELS = dict(TASK_CATEGORIES)
TASK_CATEGORY_ALIASES = {
    **{key: key for key, _ in TASK_CATEGORIES},
    **{label: key for key, label in TASK_CATEGORIES},
}
DEFAULT_CATEGORY = 'other'
DEFAULT_CATEGORY_LABEL = '其他任务'


def normalize_task_category(raw: str | None) -> tuple[str, str]:
    text = str(raw or '').strip()
    if not text:
        return DEFAULT_CATEGORY, DEFAULT_CATEGORY_LABEL
    key = TASK_CATEGORY_ALIASES.get(text)
    if key is not None:
        return key, TASK_CATEGORY_LABELS[key]
    return text, TASK_CATEGORY_LABELS.get(text, text)


@dataclass(frozen=True)
class ClanGamesTaskSpec:
    id: str
    label: str
    icon_name: str
    icon_path: Path
    icon_paths: tuple[Path, ...] = ()
    threshold: float = DEFAULT_THRESHOLD
    default: bool = True
    order: int = 0
    ocr_aliases: tuple[str, ...] = ()
    category: str = DEFAULT_CATEGORY
    category_label: str = DEFAULT_CATEGORY_LABEL


_CACHE: dict[Path, tuple[tuple, dict[str, ClanGamesTaskSpec]]] = {}


def _catalog_signature(root: Path) -> tuple:
    manifest = root / 'tasks.json'
    tasks_dir = root / 'tasks'
    manifest_stat = manifest.stat() if manifest.is_file() else None
    manifest_key = (manifest_stat.st_mtime_ns, manifest_stat.st_size) if manifest_stat else None
    files_key = []
    if tasks_dir.is_dir():
        for entry in sorted(tasks_dir.glob('*.png')):
            try:
                st = entry.stat()
                files_key.append((entry.name, st.st_mtime_ns, st.st_size))
            except OSError:
                continue
    return (manifest_key, tuple(files_key))


def _resolve_icon_path(tasks_dir: Path, icon_name: str) -> Path | None:
    if not icon_name or '/' in icon_name or '\\' in icon_name or '..' in icon_name:
        return None
    candidate = (tasks_dir / icon_name).resolve()
    try:
        if candidate.parent != tasks_dir.resolve() or not candidate.is_file():
            return None
    except OSError:
        return None
    return candidate


def load_clan_games_catalog(root: Path | None = None) -> dict[str, ClanGamesTaskSpec]:
    """Load Clan Games task specs from tasks.json and auto-discover extra PNGs in tasks/."""
    base = Path(root).resolve() if root is not None else CLAN_GAMES_DIR.resolve()
    sig = _catalog_signature(base)
    cached = _CACHE.get(base)
    if cached is not None and cached[0] == sig:
        return cached[1]

    tasks_dir = base / 'tasks'
    manifest = base / 'tasks.json'
    specs: dict[str, ClanGamesTaskSpec] = {}
    used_icons: set[str] = set()
    order = 0

    if manifest.is_file():
        data = json.loads(manifest.read_text(encoding='utf-8'))
        entries = data.get('tasks', []) if isinstance(data, dict) else []
        for entry in entries:
            if not isinstance(entry, dict):
                continue
            task_id = str(entry.get('id') or '').strip()
            label = str(entry.get('label') or task_id).strip()
            raw_icons = entry.get('icons')
            icon_names: list[str] = []
            primary_name = str(entry.get('icon') or '').strip()
            if primary_name:
                icon_names.append(primary_name)
            if isinstance(raw_icons, list):
                for item in raw_icons:
                    name = str(item or '').strip()
                    if name and name not in icon_names:
                        icon_names.append(name)
            if not icon_names and task_id:
                icon_names.append(f'{task_id}.png')
            if not task_id or task_id in specs:
                continue
            resolved: list[tuple[str, Path]] = []
            for name in icon_names:
                path = _resolve_icon_path(tasks_dir, name)
                if path is not None:
                    resolved.append((name, path))
            if not resolved:
                continue
            icon_name, icon_path = resolved[0]
            icon_paths = tuple(path for _, path in resolved)
            threshold = float(entry.get('threshold', DEFAULT_THRESHOLD))
            aliases = tuple(
                str(alias).strip()
                for alias in (entry.get('ocr_aliases') or ())
                if str(alias).strip()
            )
            category, category_label = normalize_task_category(entry.get('category'))
            order += 10
            specs[task_id] = ClanGamesTaskSpec(
                id=task_id,
                label=label,
                icon_name=icon_name,
                icon_path=icon_path,
                icon_paths=icon_paths,
                threshold=threshold,
                default=bool(entry.get('default', True)),
                order=int(entry.get('order', order)),
                ocr_aliases=aliases,
                category=category,
                category_label=category_label,
            )
            for name, _ in resolved:
                used_icons.add(name)

    if tasks_dir.is_dir():
        for png in sorted(tasks_dir.glob('*.png')):
            if png.name in used_icons:
                continue
            task_id = png.stem.strip()
            if not task_id or task_id in specs:
                continue
            order += 10
            resolved_path = png.resolve()
            specs[task_id] = ClanGamesTaskSpec(
                id=task_id,
                label=task_id,
                icon_name=png.name,
                icon_path=resolved_path,
                icon_paths=(resolved_path,),
                threshold=DEFAULT_THRESHOLD,
                default=True,
                order=order,
            )

    ordered = dict(sorted(specs.items(), key=lambda item: (item[1].order, item[0])))
    _CACHE[base] = (sig, ordered)
    return ordered


def default_clan_games_tasks(root: Path | None = None) -> tuple[str, ...]:
    catalog = load_clan_games_catalog(root)
    return tuple(spec.id for spec in catalog.values() if spec.default)


def get_task_icon_path(task_id: str, root: Path | None = None) -> Path | None:
    spec = load_clan_games_catalog(root).get(task_id)
    return spec.icon_path if spec is not None else None


def normalize_clan_games_tasks(tasks, *, root: Path | None = None, strict: bool = True) -> tuple[str, ...]:
    catalog = load_clan_games_catalog(root)
    if tasks is None:
        return default_clan_games_tasks(root)
    seen = set()
    invalid = []
    for item in tasks:
        if not isinstance(item, str) or item not in catalog:
            invalid.append(item)
        else:
            seen.add(item)
    if invalid and strict:
        names = '、'.join(str(x) for x in invalid)
        raise ValueError(f'不支持的部落竞赛任务：{names}')
    return tuple(task_id for task_id in catalog if task_id in seen)


def _clean_score(value):
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, int) and value >= 0:
        return value
    return None


def normalize_clan_games_config(raw, *, root: Path | None = None, strict: bool = False) -> dict:
    data = raw if isinstance(raw, dict) else {}
    mode = data.get('mode', 'accept')
    if mode not in VALID_MODES:
        if strict:
            raise ValueError(f'不支持的部落竞赛模式：{mode}')
        mode = 'accept'
    after_max = data.get('after_max_score', 'stop')
    if after_max not in VALID_AFTER_MAX_SCORE:
        if strict:
            raise ValueError(f'不支持的达标后操作：{after_max}')
        after_max = 'stop'
    tasks = normalize_clan_games_tasks(data.get('tasks'), root=root, strict=strict)
    return {
        'enabled': bool(data.get('enabled', False)),
        'mode': mode,
        'max_score': _clean_score(data.get('max_score')),
        'after_max_score': after_max,
        'tasks': list(tasks),
    }


def clan_games_issue(raw, *, root: Path | None = None) -> str | None:
    cfg = normalize_clan_games_config(raw, root=root, strict=False)
    if not cfg['enabled']:
        return None
    if cfg['mode'] == 'accept' and not cfg['tasks']:
        return '已启用部落竞赛，请至少选择一项要接收的任务'
    return None


def clan_games_catalog_payload(root: Path | None = None) -> list[dict]:
    catalog = load_clan_games_catalog(root)
    return [
        {
            'id': spec.id,
            'label': spec.label,
            'category': spec.category,
            'category_label': spec.category_label,
            'icon_url': f'/api/clan-games/tasks/{quote(spec.id, safe="")}/icon',
            'default': spec.default,
        }
        for spec in catalog.values()
    ]
