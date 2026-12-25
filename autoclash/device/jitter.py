"""Reusable coordinate and timing jitter helpers."""

import math
import random
import time


_DEFAULT_RNG = random.SystemRandom()
VALID_DISTRIBUTIONS = ('uniform', 'gauss', 'skewed')
_GAUSS_SIGMA_DIVISOR = 2.2
_SKEWED_ALPHA = 2.4
_SKEWED_BETA = 3.6
_SKEWED_MEAN = _SKEWED_ALPHA / (_SKEWED_ALPHA + _SKEWED_BETA)  # 0.40
_DEFAULT_PAUSE_PROB = 0.03
_MIN_PAUSE_CENTER = 0.2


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
    sigma = spread / _GAUSS_SIGMA_DIVISOR
    for _ in range(16):
        sample = rng.gauss(center, sigma)
        if low <= sample <= high:
            return sample
    return rng.uniform(low, high)


def _sample_skewed(center, spread, low, high, rng):
    """Sample a right-skewed value with mode slightly below `center` and mean near `center`."""
    # Map Beta(2.4, 3.6) (mean=0.40, mode=0.35) onto [center - spread, center + 1.5 * spread].
    # That preserves the safe lower bound (center - spread) while producing a natural right tail.
    if spread <= 0:
        return max(low, min(high, center))
    span_low = center - spread
    span_high = center + spread * ((1.0 - _SKEWED_MEAN) / _SKEWED_MEAN)
    for _ in range(16):
        unit = rng.betavariate(_SKEWED_ALPHA, _SKEWED_BETA)
        sample = span_low + unit * (span_high - span_low)
        if low <= sample <= high:
            return sample
    return max(low, min(high, span_low + rng.betavariate(_SKEWED_ALPHA, _SKEWED_BETA) * (span_high - span_low)))


def _sample_unit_disk_gauss(rng):
    """Sample `(ux, uy)` from a 2D Gaussian truncated to the unit disk `ux^2 + uy^2 <= 1`."""
    sigma = 1.0 / _GAUSS_SIGMA_DIVISOR
    for _ in range(16):
        ux = rng.gauss(0.0, sigma)
        uy = rng.gauss(0.0, sigma)
        if ux * ux + uy * uy <= 1.0:
            return ux, uy
    radius = math.sqrt(rng.random())
    angle = rng.uniform(0.0, math.tau)
    return radius * math.cos(angle), radius * math.sin(angle)


def jitter_value(center, spread=0.0, *, min_value=None, max_value=None,
                 distribution='gauss', rng=None):
    """Sample a float around `center` using `'gauss'`, `'skewed'`, or `'uniform'`."""
    _validate_distribution(distribution)
    center = float(center)
    spread = float(spread)
    if spread < 0:
        raise ValueError('扰动范围不能为负数')
    low = center - spread
    if distribution == 'skewed':
        high = center + spread * ((1.0 - _SKEWED_MEAN) / _SKEWED_MEAN)
    else:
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
    if distribution == 'skewed':
        return _sample_skewed(center, spread, low, high, generator)
    return _sample_gauss(center, spread, low, high, generator)


def jitter_int(center, spread=0, *, min_value=None, max_value=None,
               distribution='gauss', rng=None):
    """Sample an int around `center` using `'gauss'`, `'skewed'`, or `'uniform'`."""
    _validate_distribution(distribution)
    center = int(round(center))
    spread = int(round(spread))
    if spread < 0:
        raise ValueError('扰动范围不能为负数')
    low = center - spread
    if distribution == 'skewed':
        high = int(round(center + spread * ((1.0 - _SKEWED_MEAN) / _SKEWED_MEAN)))
    else:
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
    if distribution == 'skewed':
        sample = _sample_skewed(float(center), float(spread), float(low), float(high), generator)
    else:
        sample = _sample_gauss(float(center), float(spread), float(low), float(high), generator)
    return max(low, min(high, int(round(sample))))


def jitter_point(center, offset=None, *, bounds=None, distribution='gauss', rng=None):
    """Sample an integer `(x, y)` point around `center` within `offset`.

    Uses elliptical 2D Gaussian sampling when `distribution='gauss'` (default) so long-run
    tap clouds remain center-weighted without sharp rectangular corners.
    """
    _validate_distribution(distribution)
    cx, cy = int(round(center[0])), int(round(center[1]))
    dx, dy = _normalize_offset(offset)
    min_x, max_x, min_y, max_y = _normalize_bounds(bounds)
    if min_x is not None:
        cx = max(min_x, min(max_x, cx))
        cy = max(min_y, min(max_y, cy))
    if dx == 0 and dy == 0:
        return cx, cy
    generator = _get_rng(rng)
    if distribution == 'gauss' and dx > 0 and dy > 0:
        ux, uy = _sample_unit_disk_gauss(generator)
        x = int(round(cx + ux * dx))
        y = int(round(cy + uy * dy))
        if min_x is not None:
            x = max(min_x, min(max_x, x))
            y = max(min_y, min(max_y, y))
        return x, y
    x = jitter_int(cx, dx, min_value=min_x, max_value=max_x, distribution=distribution, rng=generator)
    y = jitter_int(cy, dy, min_value=min_y, max_value=max_y, distribution=distribution, rng=generator)
    return x, y


def sleep_jitter(center, spread=0.0, *, min_value=0.02, max_value=None,
                 distribution='skewed', pause_prob=None, rng=None):
    """Sleep for a jittered duration around `center` and return actual seconds.

    Defaults to a right-skewed distribution with a small probability of natural micro-pauses
    on non-trivial waits (`center >= 0.2s` and `spread > 0`).
    """
    generator = _get_rng(rng)
    delay = jitter_value(
        center,
        spread,
        min_value=min_value,
        max_value=max_value,
        distribution=distribution,
        rng=generator,
    )
    effective_pause_prob = (
        _DEFAULT_PAUSE_PROB
        if pause_prob is None and distribution == 'skewed' and spread > 0 and center >= _MIN_PAUSE_CENTER
        else (0.0 if pause_prob is None else float(pause_prob))
    )
    if effective_pause_prob > 0 and generator.random() < effective_pause_prob:
        extra_max = max(0.25, min(0.90, float(center) * 1.4))
        extra = 0.15 + generator.betavariate(1.5, 3.0) * (extra_max - 0.15)
        delay += extra
        if max_value is not None:
            delay = min(delay, float(max_value))
    if delay > 0:
        time.sleep(delay)
    return delay
