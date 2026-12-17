"""Reusable coordinate and timing jitter helpers."""

import random
import time


_DEFAULT_RNG = random.SystemRandom()
VALID_DISTRIBUTIONS = ('uniform', 'gauss')


def _get_rng(rng):
    return rng if rng is not None else _DEFAULT_RNG


def _validate_distribution(distribution):
    if distribution not in VALID_DISTRIBUTIONS:
        raise ValueError(f'不支持的扰动分布：{distribution}，可选：{", ".join(VALID_DISTRIBUTIONS)}')


def _normalize_offset(offset):
    if offset is None:
        return 0, 0
    if isinstance(offset, (int, float)) and not isinstance(offset, bool):
        value = int(round(offset))
        if value < 0:
            raise ValueError('触摸偏移范围不能为负数')
        return value, value
    if isinstance(offset, (tuple, list)) and len(offset) == 2:
        dx, dy = int(round(offset[0])), int(round(offset[1]))
        if dx < 0 or dy < 0:
            raise ValueError('触摸偏移范围不能为负数')
        return dx, dy
    raise ValueError('触摸偏移范围应为非负整数或 (dx, dy) 二元组')


def _normalize_bounds(bounds):
    if bounds is None:
        return None, None, None, None
    if isinstance(bounds, (tuple, list)) and len(bounds) == 2:
        width, height = int(bounds[0]), int(bounds[1])
        if width <= 0 or height <= 0:
            raise ValueError(f'无效的边界尺寸：{bounds}')
        return 0, width - 1, 0, height - 1
    if isinstance(bounds, (tuple, list)) and len(bounds) == 4:
        left, top, right, bottom = map(int, bounds)
        if right <= left or bottom <= top:
            raise ValueError(f'无效的边界区域：{bounds}')
        return left, right - 1, top, bottom - 1
    raise ValueError('bounds 应为 (width, height) 或 (left, top, right, bottom)')


def _sample_gauss(center, spread, low, high, rng):
    sigma = spread / 2.2
    for _ in range(16):
        sample = rng.gauss(center, sigma)
        if low <= sample <= high:
            return sample
    return rng.uniform(low, high)


def jitter_value(center, spread=0.0, *, min_value=None, max_value=None,
                 distribution='uniform', rng=None):
    """Sample a float centered at `center` within `[center - spread, center + spread]`."""
    _validate_distribution(distribution)
    center = float(center)
    spread = float(spread)
    if spread < 0:
        raise ValueError('扰动范围不能为负数')
    low = center - spread
    high = center + spread
    if min_value is not None:
        low = max(low, float(min_value))
    if max_value is not None:
        high = min(high, float(max_value))
    if low > high:
        raise ValueError(f'扰动区间为空：[{low}, {high}]')
    if low == high:
        return low
    generator = _get_rng(rng)
    if distribution == 'uniform':
        return generator.uniform(low, high)
    return _sample_gauss(center, spread, low, high, generator)


def jitter_int(center, spread=0, *, min_value=None, max_value=None,
               distribution='uniform', rng=None):
    """Sample an int centered at `center` within `[center - spread, center + spread]`."""
    _validate_distribution(distribution)
    center = int(round(center))
    spread = int(round(spread))
    if spread < 0:
        raise ValueError('扰动范围不能为负数')
    low = center - spread
    high = center + spread
    if min_value is not None:
        low = max(low, int(min_value))
    if max_value is not None:
        high = min(high, int(max_value))
    if low > high:
        raise ValueError(f'整数扰动区间为空：[{low}, {high}]')
    if low == high:
        return low
    generator = _get_rng(rng)
    if distribution == 'uniform':
        return generator.randint(low, high)
    sample = _sample_gauss(float(center), float(spread), float(low), float(high), generator)
    return max(low, min(high, int(round(sample))))


def jitter_point(center, offset=None, *, bounds=None, distribution='uniform', rng=None):
    """Sample an integer `(x, y)` point around `center` within `offset`."""
    cx, cy = int(round(center[0])), int(round(center[1]))
    dx, dy = _normalize_offset(offset)
    min_x, max_x, min_y, max_y = _normalize_bounds(bounds)
    if min_x is not None:
        cx = max(min_x, min(max_x, cx))
        cy = max(min_y, min(max_y, cy))
    if dx == 0 and dy == 0:
        return cx, cy
    x = jitter_int(cx, dx, min_value=min_x, max_value=max_x, distribution=distribution, rng=rng)
    y = jitter_int(cy, dy, min_value=min_y, max_value=max_y, distribution=distribution, rng=rng)
    return x, y


def sleep_jitter(center, spread=0.0, *, min_value=0.02, max_value=None,
                 distribution='uniform', rng=None):
    """Sleep for a jittered duration around `center` (±`spread`) and return actual seconds."""
    delay = jitter_value(
        center,
        spread,
        min_value=min_value,
        max_value=max_value,
        distribution=distribution,
        rng=rng,
    )
    if delay > 0:
        time.sleep(delay)
    return delay
