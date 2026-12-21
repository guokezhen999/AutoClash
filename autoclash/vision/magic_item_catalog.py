"""Unified catalog for supported buy/sell magic items."""

from dataclasses import dataclass


@dataclass(frozen=True)
class SellSpec:
    order: int
    threshold: float = 0.90
    stock_dx: int = 6
    default: bool = False


@dataclass(frozen=True)
class BuySpec:
    price: int
    order: int
    threshold: float = 0.86
    card_dx: int = 9
    max_count: int = 3
    default: bool = False


@dataclass(frozen=True)
class MagicItemSpec:
    id: str
    label: str
    ocr_aliases: tuple[str, ...] = ()
    sell: SellSpec | None = None
    buy: BuySpec | None = None


_SPECS = (
    MagicItemSpec(
        id='power_potion',
        label='力量药水',
        sell=SellSpec(order=10, stock_dx=6),
        buy=BuySpec(price=150, order=30, card_dx=6),
    ),
    MagicItemSpec(
        id='resource_potion',
        label='资源药水',
        sell=SellSpec(order=20, stock_dx=6, default=True),
        buy=BuySpec(price=115, order=50, card_dx=9, default=True),
    ),
    MagicItemSpec(
        id='clock_tower_potion',
        label='时光钟楼药水',
        sell=SellSpec(order=30, stock_dx=6, default=True),
        buy=BuySpec(price=100, order=10, card_dx=9, default=True),
    ),
    MagicItemSpec(
        id='hero_potion',
        label='英雄药水',
        sell=SellSpec(order=40, stock_dx=4),
        buy=BuySpec(price=150, order=40, card_dx=8),
    ),
    MagicItemSpec(
        id='research_potion',
        label='研究药水',
        sell=SellSpec(order=50, stock_dx=4),
        buy=BuySpec(price=200, order=60, card_dx=12),
    ),
    MagicItemSpec(
        id='pet_potion',
        label='战宠药水',
        sell=SellSpec(order=60, stock_dx=4),
        buy=BuySpec(price=200, order=70, card_dx=2),
    ),
    MagicItemSpec(
        id='builder_star_jar',
        label='建筑大师星瓶',
        sell=SellSpec(order=70, stock_dx=0),
        buy=BuySpec(price=150, order=20, card_dx=0),
    ),
    MagicItemSpec(
        id='wall_ring',
        label='壁垒之戒',
        ocr_aliases=('壁垒之式',),
        sell=SellSpec(order=80, threshold=0.84, stock_dx=20, default=True),
        buy=BuySpec(price=225, order=80, card_dx=23, default=True),
    ),
)

CATALOG: dict[str, MagicItemSpec] = {spec.id: spec for spec in _SPECS}
ITEM_LABELS: dict[str, str] = {spec.id: spec.label for spec in _SPECS}
SELL_ITEMS: dict[str, MagicItemSpec] = {
    spec.id: spec
    for spec in sorted((s for s in _SPECS if s.sell is not None), key=lambda s: s.sell.order)
}
BUY_ITEMS: dict[str, MagicItemSpec] = {
    spec.id: spec
    for spec in sorted((s for s in _SPECS if s.buy is not None), key=lambda s: s.buy.order)
}
DEFAULT_SELL_ITEMS = ('resource_potion', 'clock_tower_potion', 'wall_ring')
DEFAULT_BUY_ITEMS = ('clock_tower_potion', 'resource_potion', 'wall_ring')


def normalize_item_text(text: str) -> str:
    return ''.join((text or '').split()).replace('约水', '药水')


def match_item_text(text: str, candidates, *, exact: bool = True) -> str | None:
    cleaned = normalize_item_text(text)
    if not cleaned:
        return None
    for name in candidates:
        spec = CATALOG.get(name)
        if spec is None:
            continue
        names = (spec.label, *spec.ocr_aliases)
        if exact:
            if any(cleaned == candidate for candidate in names):
                return name
        else:
            if any(candidate in cleaned for candidate in names):
                return name
    return None


def _normalize_items(items, allowed: dict[str, MagicItemSpec], default: tuple[str, ...], kind: str) -> tuple[str, ...]:
    if items is None:
        return default
    seen = set()
    invalid = []
    for item in items:
        if not isinstance(item, str) or item not in allowed:
            invalid.append(item)
        else:
            seen.add(item)
    if invalid:
        names = '、'.join(str(x) for x in invalid)
        raise ValueError(f'不支持的{kind}魔法物品：{names}')
    return tuple(name for name in allowed if name in seen)


def normalize_sell_items(items) -> tuple[str, ...]:
    return _normalize_items(items, SELL_ITEMS, DEFAULT_SELL_ITEMS, '出售')


def normalize_buy_items(items) -> tuple[str, ...]:
    return _normalize_items(items, BUY_ITEMS, DEFAULT_BUY_ITEMS, '购买')


def magic_item_catalog_payload() -> dict:
    return {
        'sell': [
            {
                'id': spec.id,
                'label': spec.label,
                'default': spec.sell.default,
            }
            for spec in SELL_ITEMS.values()
        ],
        'buy': [
            {
                'id': spec.id,
                'label': spec.label,
                'price': spec.buy.price,
                'max_count': spec.buy.max_count,
                'default': spec.buy.default,
            }
            for spec in BUY_ITEMS.values()
        ],
    }
