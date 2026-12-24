"""离线批量检测战斗截图的可下兵区域与随机落点，并生成标注图与报告。
.venv/bin/python -m autoclash.cli.inspect.deployment [--input <原图目录>] [--output <输出目录>]
"""

import argparse
from pathlib import Path
import random
import sys

import cv2
import numpy as np

from autoclash.cli._common import dump_json
from autoclash.vision.battle import (
    MissingDeploymentArea,
    deployment_mask,
    deployment_region,
    sample_deployment_points,
)


def preview(frame, mask, region, points):
    marked = frame.copy()
    marked[mask != 0] = (255, 220, 0)
    marked[region != 0] = (0, 255, 120)
    marked = cv2.addWeighted(frame, 0.55, marked, 0.45, 0)
    contours, _ = cv2.findContours(mask, cv2.RETR_LIST, cv2.CHAIN_APPROX_SIMPLE)
    cv2.drawContours(marked, contours, -1, (255, 220, 0), 2)
    region_contours, _ = cv2.findContours(region, cv2.RETR_LIST, cv2.CHAIN_APPROX_SIMPLE)
    cv2.drawContours(marked, region_contours, -1, (0, 255, 120), 3)
    for point in points:
        cv2.circle(marked, point, 7, (0, 0, 0), -1)
        cv2.circle(marked, point, 5, (0, 255, 255), -1)
    return marked


def main():
    parser = argparse.ArgumentParser(description='离线批量检查单图下兵区域和距离受限随机落点')
    root = Path('cache/datasets/deployment')
    parser.add_argument('--input', type=Path, default=root / 'raw', help='待检测 PNG 原图目录')
    parser.add_argument('--output', type=Path, default=root / 'results', help='标注图与 report.json 输出目录')
    parser.add_argument('--samples', type=int, default=16, help='每张图抽样的随机落点数，默认 16')
    parser.add_argument('--seed', type=int, default=0, help='随机数种子，默认 0')
    args = parser.parse_args()
    files = sorted(args.input.glob('*.png'))
    if not files:
        parser.error(f'没有 PNG 截图：{args.input}')
    if args.input.resolve() == args.output.resolve():
        parser.error('输出目录不能覆盖原图')
    args.output.mkdir(parents=True, exist_ok=True)
    rng = random.Random(args.seed)
    report = {}
    try:
        for path in files:
            frame = cv2.imread(str(path))
            result = report[path.name] = {'points': []}
            if frame is None:
                result['error'] = '无法读取截图'
                print(path.name, result['error'])
                continue
            mask = np.zeros(frame.shape[:2], np.uint8)
            region = np.zeros_like(mask)
            points = []
            try:
                mask = deployment_mask(frame)
                region = deployment_region(mask, rng=rng)
                points = sample_deployment_points(region, args.samples, rng=rng)
                coords = np.array(points, dtype=np.float32)
                max_pair = float(np.sqrt(((coords[:, None, :] - coords[None, :, :]) ** 2).sum(axis=2)).max())
                result['mask_pixels'] = int(np.count_nonzero(mask))
                result['region_pixels'] = int(np.count_nonzero(region))
                result['max_distance'] = round(max_pair, 1)
            except MissingDeploymentArea as error:
                result['reason'] = str(error)
            result['points'] = points
            summary = result.get('reason') or (
                f"总区域={result['mask_pixels']}px, 选区={result['region_pixels']}px, "
                f"抽样={len(points)}点, 最大点距={result['max_distance']}px"
            )
            print(path.name, summary)
            if not cv2.imwrite(str(args.output / path.name), preview(frame, mask, region, points)):
                raise OSError(f'无法保存标注图：{path.name}')
        (args.output / 'report.json').write_text(dump_json(report, indent=2), encoding='utf-8')
    except (OSError, cv2.error) as error:
        print(error, file=sys.stderr)
        return 1
    failures = sum('error' in result for result in report.values())
    missed = sum('reason' in result for result in report.values())
    detected = len(files) - failures - missed
    print(f'检出区域：{detected}/{len(files)}，未检出：{missed}，读取失败：{failures}，输出目录：{args.output}')
    return 1 if (failures or missed) else 0


if __name__ == '__main__':
    raise SystemExit(main())
