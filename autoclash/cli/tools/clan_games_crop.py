"""从 1600×900 部落竞赛面板截图按行列坐标裁切 100×100 任务图标并更新 tasks.json。
.venv/bin/python -m autoclash.cli.tools.clan_games_crop <截图> <行,列> <名称> [--id <ID>] [--variant]
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import re
import sys

import cv2

from autoclash.cli._common import dump_json
from autoclash.vision.clan_games import BOARD_ROI
from autoclash.vision.clan_games_catalog import CLAN_GAMES_DIR, DEFAULT_THRESHOLD


TEMPLATE_SIZE = 100
DEFAULT_Y_OFFSET = 22

# Fixed reference icon_roi rectangles (x1, y1, x2, y2) for the two 1600x900 scroll positions:
# - top:    rows 1-2 visible at top    (pill y ~ 327, 571; icon_roi y ~ 171, 415)
# - bottom: rows 2-3 visible at bottom (pill y ~ 361, 606; icon_roi y ~ 205, 450)
COLUMN_X_RANGES = (
    (610, 760),
    (803, 954),
    (996, 1147),
    (1190, 1340),
)
LAYOUT_ROW_Y_TOP = {
    'top': (171, 415),
    'bottom': (205, 450),
}
PILL_Y_SPLIT = 344  # top layout row1 pill_y ~ 327; bottom layout row1 pill_y ~ 360-361

_COORD_ONLY_RE = re.compile(r'^\s*\(?\s*([12])\s*[,，\-:\s]\s*([1-4])\s*\)?\s*$')
_ITEM_RE = re.compile(
    r'^\s*\(?\s*([12])\s*[,，\-]\s*([1-4])\s*\)?\s*(?:[=:：]\s*)?(.+?)\s*$'
)


def parse_coord(text: str) -> tuple[int, int]:
    match = _COORD_ONLY_RE.match(text)
    if not match:
        raise ValueError(f'无效坐标 {text!r}，请使用 1,1 ~ 2,4 或 (1,1) ~ (2,4)')
    return int(match.group(1)), int(match.group(2))


def parse_crop_items(raw_items: list[str], *, explicit_id: str | None = None) -> list[dict]:
    """Parse CLI positional arguments into [{'row', 'col', 'id', 'label'}, ...]."""
    if not raw_items:
        raise ValueError('请至少提供一组坐标和名称，例如: 2,4 拆除圣水收集器')

    # Simple single-item form: <coord> <name>
    if len(raw_items) == 2 and _COORD_ONLY_RE.match(raw_items[0]) and not _COORD_ONLY_RE.match(raw_items[1]):
        row, col = parse_coord(raw_items[0])
        task_id, label = _split_id_label(raw_items[1], explicit_id=explicit_id)
        return [{'row': row, 'col': col, 'id': task_id, 'label': label}]

    if explicit_id is not None and len(raw_items) > 1:
        raise ValueError('批量裁切时不能使用单个 --id，请改用 "行,列=task_id:中文名" 格式')

    parsed = []
    for raw in raw_items:
        match = _ITEM_RE.match(raw)
        if not match:
            raise ValueError(
                f'无法解析参数 {raw!r}，请使用 "2,4 名称" 或 "(2,4)名称" 或 "2,4=task_id:名称"'
            )
        row, col = int(match.group(1)), int(match.group(2))
        task_id, label = _split_id_label(match.group(3), explicit_id=explicit_id)
        parsed.append({'row': row, 'col': col, 'id': task_id, 'label': label})
    return parsed


def _split_id_label(text: str, *, explicit_id: str | None = None) -> tuple[str | None, str]:
    cleaned = text.strip()
    if not cleaned:
        raise ValueError('任务名称不能为空')
    if explicit_id:
        return explicit_id.strip(), cleaned
    if ':' in cleaned:
        left, right = cleaned.split(':', 1)
        left, right = left.strip(), right.strip()
        if left and right:
            return left, right
    return None, cleaned


def _detect_pill_boxes(frame) -> list[tuple[int, int, int, int]]:
    x1, y1, x2, y2 = BOARD_ROI
    roi = frame[y1:y2, x1:x2]
    hsv = cv2.cvtColor(roi, cv2.COLOR_BGR2HSV)
    green = cv2.inRange(hsv, (40, 140, 140), (80, 255, 255))
    count, _, stats, _ = cv2.connectedComponentsWithStats(green)
    pills = []
    for idx in range(1, count):
        left, top, width, height, area = stats[idx]
        if 120 <= width <= 175 and 25 <= height <= 55 and area > 2000:
            px1 = x1 + int(left)
            py1 = y1 + int(top)
            pills.append((px1, py1, px1 + int(width), py1 + int(height)))
    pills.sort(key=lambda box: (box[1] // 80, box[0]))
    return pills


def detect_board_layout(frame) -> tuple[str, dict[tuple[int, int], tuple[int, int, int, int]]]:
    """Detect whether the screenshot is in 'top' or 'bottom' layout and locate each (row, col) icon_roi."""
    pills = _detect_pill_boxes(frame)
    if not pills:
        raise ValueError('未在截图中检测到部落竞赛任务卡片，请确认截图为 1600×900 的竞赛面板')

    first_row_y = min(box[1] for box in pills)
    layout = 'top' if first_row_y <= PILL_Y_SPLIT else 'bottom'

    rois = _fixed_layout_rois(layout)
    row_ys = sorted({box[1] for box in pills})
    # Group pill y-positions into at most 2 rows
    row_centers: list[int] = []
    for py in row_ys:
        if not row_centers or abs(py - row_centers[-1]) > 80:
            row_centers.append(py)
    if len(row_centers) == 2:
        for px1, py1, px2, _ in pills:
            row = 1 if abs(py1 - row_centers[0]) <= abs(py1 - row_centers[1]) else 2
            cx = (px1 + px2) // 2
            col = min(
                range(1, 5),
                key=lambda c: abs(cx - (COLUMN_X_RANGES[c - 1][0] + COLUMN_X_RANGES[c - 1][1]) // 2),
            )
            icon_top = py1 - 156
            if icon_top >= 140:
                rois[(row, col)] = (px1 + 2, icon_top, px2 - 2, py1 - 6)
    return layout, rois


def _fixed_layout_rois(layout: str) -> dict[tuple[int, int], tuple[int, int, int, int]]:
    if layout not in LAYOUT_ROW_Y_TOP:
        raise ValueError(f'不支持的位置模式: {layout}')
    rois = {}
    for row_idx, y_top in enumerate(LAYOUT_ROW_Y_TOP[layout], start=1):
        for col_idx, (x1, x2) in enumerate(COLUMN_X_RANGES, start=1):
            rois[(row_idx, col_idx)] = (x1, y_top, x2, y_top + 150)
    return rois


def crop_card_icon(
    frame,
    row: int,
    col: int,
    *,
    layout: str = 'auto',
    size: int = TEMPLATE_SIZE,
    y_offset: int = DEFAULT_Y_OFFSET,
):
    """Crop a unified square icon template from a 1600x900 Clan Games board screenshot."""
    if frame is None or frame.shape != (900, 1600, 3):
        shape = None if frame is None else frame.shape
        raise ValueError(f'截图尺寸需为 1600×900 (900, 1600, 3)，当前为 {shape}')
    if row not in (1, 2) or col not in (1, 2, 3, 4):
        raise ValueError(f'坐标超出范围: ({row}, {col})，行需为 1~2，列需为 1~4')

    if layout == 'auto':
        detected_layout, rois = detect_board_layout(frame)
    else:
        detected_layout = layout
        rois = _fixed_layout_rois(layout)

    ix1, iy1, ix2, iy2 = rois[(row, col)]
    cx = (ix1 + ix2) // 2
    x1 = cx - size // 2
    y1 = iy1 + y_offset
    x2 = x1 + size
    y2 = y1 + size
    if x1 < 0 or y1 < 0 or x2 > frame.shape[1] or y2 > frame.shape[0]:
        raise ValueError(f'裁切区域越界: ({x1}, {y1}, {x2}, {y2})')
    crop = frame[y1:y2, x1:x2].copy()
    return crop, detected_layout, (x1, y1, x2, y2)


def _next_variant_icon_name(tasks_dir: Path, base_id: str, existing_icons: list[str]) -> str:
    used = set(existing_icons)
    index = 2
    while True:
        candidate = f'{base_id}_{index}.png'
        if candidate not in used and not (tasks_dir / candidate).exists():
            return candidate
        index += 1


def save_cropped_tasks(
    image_path: Path | str,
    items: list[dict],
    *,
    root: Path | None = None,
    layout: str = 'auto',
    size: int = TEMPLATE_SIZE,
    y_offset: int = DEFAULT_Y_OFFSET,
    threshold: float = DEFAULT_THRESHOLD,
    default: bool = True,
    variant: bool = False,
    overwrite: bool = False,
    update_manifest: bool = True,
) -> list[dict]:
    """Crop one or more icons from image_path and optionally update tasks.json."""
    src_path = Path(image_path)
    frame = cv2.imread(str(src_path))
    if frame is None:
        raise FileNotFoundError(f'无法读取图片: {src_path}')

    base_dir = Path(root) if root is not None else CLAN_GAMES_DIR
    tasks_dir = base_dir / 'tasks'
    tasks_dir.mkdir(parents=True, exist_ok=True)
    manifest_path = base_dir / 'tasks.json'

    if update_manifest and manifest_path.is_file():
        manifest = json.loads(manifest_path.read_text(encoding='utf-8'))
        entries = list(manifest.get('tasks', [])) if isinstance(manifest, dict) else []
    else:
        entries = []

    results = []
    for item in items:
        row, col = item['row'], item['col']
        req_id = item.get('id')
        label = item['label']

        existing_entry = None
        for entry in entries:
            if not isinstance(entry, dict):
                continue
            if req_id and entry.get('id') == req_id:
                existing_entry = entry
                break
            if entry.get('label') == label or entry.get('id') == label:
                existing_entry = entry
                break

        crop, detected_layout, box = crop_card_icon(
            frame, row, col, layout=layout, size=size, y_offset=y_offset,
        )

        if existing_entry is not None and update_manifest:
            task_id = existing_entry['id']
            existing_icons = []
            primary = str(existing_entry.get('icon') or '').strip()
            if primary:
                existing_icons.append(primary)
            for icon in existing_entry.get('icons') or []:
                name = str(icon).strip()
                if name and name not in existing_icons:
                    existing_icons.append(name)
            if not existing_icons:
                existing_icons.append(f'{task_id}.png')

            if variant:
                icon_name = _next_variant_icon_name(tasks_dir, task_id, existing_icons)
                existing_icons.append(icon_name)
                existing_entry['icon'] = existing_icons[0]
                existing_entry['icons'] = existing_icons
                action = 'added_variant'
            elif overwrite:
                icon_name = existing_icons[0]
                action = 'overwritten'
            else:
                raise ValueError(
                    f'任务「{existing_entry.get("label", task_id)}」({task_id}) 已存在；'
                    '如需新增变体图标请加 --variant，如需覆盖原图标请加 --overwrite'
                )
        else:
            task_id = req_id or label
            icon_name = f'{task_id}.png'
            out_file = tasks_dir / icon_name
            if out_file.exists() and not overwrite:
                raise ValueError(f'文件已存在: {out_file}，如需覆盖请加 --overwrite')
            if update_manifest:
                entries.append({
                    'id': task_id,
                    'label': label,
                    'icon': icon_name,
                    'threshold': threshold,
                    'default': default,
                })
            action = 'created'

        out_path = tasks_dir / icon_name
        if not cv2.imwrite(str(out_path), crop):
            raise OSError(f'保存图片失败: {out_path}')

        results.append({
            'row': row,
            'col': col,
            'layout': detected_layout,
            'crop_box': box,
            'size': [size, size],
            'id': task_id,
            'label': existing_entry.get('label', label) if existing_entry else label,
            'icon': str(out_path),
            'action': action,
        })

    if update_manifest:
        manifest_path.write_text(
            json.dumps({'tasks': entries}, ensure_ascii=False, indent=2) + '\n',
            encoding='utf-8',
        )

    return results


def main():
    parser = argparse.ArgumentParser(
        description='从部落竞赛 1600×900 截图中按坐标自动裁切 100×100 任务模版图标（支持顶部/底部两种滚屏位置）。',
    )
    parser.add_argument('image', help='部落竞赛看板截图路径')
    parser.add_argument(
        'items',
        nargs='+',
        help='坐标和名称，如: 2,4 拆除圣水收集器  或批量: "(1,3)摧毁暗黑重油钻井" "(1,4)金币猎手"  或 "2,4=task_id:中文名"',
    )
    parser.add_argument('--id', dest='task_id', default=None, help='单条裁切时指定英文任务 ID（默认使用名称）')
    parser.add_argument(
        '--layout',
        choices=('auto', 'top', 'bottom'),
        default='auto',
        help='面板滚屏位置：auto 自动判断（默认），top 顶部位置，bottom 底部位置',
    )
    parser.add_argument('--size', type=int, default=TEMPLATE_SIZE, help=f'模版尺寸（正方形，默认 {TEMPLATE_SIZE}）')
    parser.add_argument(
        '--y-offset',
        type=int,
        default=DEFAULT_Y_OFFSET,
        help=f'图标框内纵向起始偏移（默认 {DEFAULT_Y_OFFSET}；若顶部有旋转星星可设 35）',
    )
    parser.add_argument('--threshold', type=float, default=DEFAULT_THRESHOLD, help=f'匹配阈值（默认 {DEFAULT_THRESHOLD}）')
    parser.add_argument('--no-default', action='store_true', help='写入 tasks.json 时不默认勾选')
    parser.add_argument('--variant', action='store_true', help='为已存在任务追加新变体图标（自动命名 _2.png 等并写入 icons）')
    parser.add_argument('--overwrite', action='store_true', help='允许覆盖已有同名图标文件')
    parser.add_argument('--no-manifest', action='store_true', help='仅保存裁切图片，不修改 tasks.json')
    parser.add_argument('--root', default=None, help='自定义模版根目录（默认 res/template/clan_games）')
    args = parser.parse_args()

    try:
        items = parse_crop_items(args.items, explicit_id=args.task_id)
        results = save_cropped_tasks(
            args.image,
            items,
            root=Path(args.root) if args.root else None,
            layout=args.layout,
            size=args.size,
            y_offset=args.y_offset,
            threshold=args.threshold,
            default=not args.no_default,
            variant=args.variant,
            overwrite=args.overwrite,
            update_manifest=not args.no_manifest,
        )
    except (ValueError, FileNotFoundError, OSError, cv2.error) as error:
        print(error, file=sys.stderr)
        return 1
    print(dump_json(results, indent=2))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
