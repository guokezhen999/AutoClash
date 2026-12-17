"""Unified template loading and matching interface for all vision modules."""

from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

import cv2
import numpy as np


@dataclass(frozen=True)
class Match:
    """Single template match result in full-image pixel coordinates."""

    bbox: tuple[int, int, int, int]
    score: float
    scale: float = 1.0
    gray: bool = False
    name: str = ''

    @property
    def left(self):
        return self.bbox[0]

    @property
    def top(self):
        return self.bbox[1]

    @property
    def right(self):
        return self.bbox[2]

    @property
    def bottom(self):
        return self.bbox[3]

    @property
    def width(self):
        return self.bbox[2] - self.bbox[0]

    @property
    def height(self):
        return self.bbox[3] - self.bbox[1]

    @property
    def center(self):
        return (self.bbox[0] + self.bbox[2]) // 2, (self.bbox[1] + self.bbox[3]) // 2


def is_faded(patch, *, chroma_threshold=22, min_ratio=0.08):
    """Return True when a BGR patch is desaturated / grayed out."""
    if patch is None or not patch.size:
        return True
    if patch.ndim < 3 or patch.shape[2] < 3:
        return True
    chroma = np.ptp(patch[:, :, :3], axis=2)
    return bool(np.mean(chroma > chroma_threshold) < min_ratio)


@lru_cache(maxsize=None)
def _load_cached(resolved_path, color):
    flag = cv2.IMREAD_COLOR if color else cv2.IMREAD_GRAYSCALE
    image = cv2.imread(resolved_path, flag)
    if image is None:
        raise FileNotFoundError(resolved_path)
    return image


def load_template(path, *, color=True):
    """Load and cache a template image from disk."""
    return _load_cached(str(Path(path).resolve()), bool(color))


def _to_gray(image):
    if image.ndim == 2:
        return image
    return cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)


def _to_edge(image):
    gray = _to_gray(image)
    gx = cv2.Sobel(gray, cv2.CV_32F, 1, 0, ksize=3)
    gy = cv2.Sobel(gray, cv2.CV_32F, 0, 1, ksize=3)
    return cv2.magnitude(gx, gy)


def _extract_roi(image, roi):
    if roi is None:
        return image, 0, 0
    left, top, right, bottom = roi
    left = max(0, int(left))
    top = max(0, int(top))
    right = min(image.shape[1], int(right))
    bottom = min(image.shape[0], int(bottom))
    return image[top:bottom, left:right], left, top


def _prepare_mask(mask, target_shape, channels):
    if mask is None:
        return None
    if mask.shape[:2] != target_shape:
        interp = cv2.INTER_NEAREST
        resized = cv2.resize(mask, (target_shape[1], target_shape[0]), interpolation=interp)
    else:
        resized = mask
    if resized.ndim == 3 and channels == 1:
        resized = cv2.cvtColor(resized, cv2.COLOR_BGR2GRAY)
    elif resized.ndim == 2 and channels > 1:
        resized = cv2.merge([resized] * channels)
    return resized


def _score_map(region, template, *, mode, mask=None):
    if mode == 'color' and region.ndim == 3 and template.ndim == 3:
        src, tpl = region, template
        channels = 3
    elif mode == 'edge':
        src, tpl = _to_edge(region), _to_edge(template)
        channels = 1
    else:
        src, tpl = _to_gray(region), _to_gray(template)
        channels = 1
    if tpl.shape[0] > src.shape[0] or tpl.shape[1] > src.shape[1]:
        return None
    prepared_mask = _prepare_mask(mask, tpl.shape[:2], channels)
    if prepared_mask is not None:
        scores = cv2.matchTemplate(src, tpl, cv2.TM_CCOEFF_NORMED, mask=prepared_mask)
    else:
        scores = cv2.matchTemplate(src, tpl, cv2.TM_CCOEFF_NORMED)
    return np.nan_to_num(scores, nan=0.0, posinf=0.0, neginf=0.0)


def _check_diff(patch, template, max_diff, *, faded):
    if max_diff is None or faded:
        return True
    if patch.ndim != template.ndim:
        patch = _to_gray(patch)
        template = _to_gray(template)
    return float(cv2.absdiff(patch, template).mean()) < max_diff


def _single_scale_match(region, scaled, offset_x, offset_y, *, scale, mode, mask,
                        max_diff, check_faded, name):
    height, width = scaled.shape[:2]
    if height > region.shape[0] or width > region.shape[1]:
        return None
    if mode == 'auto' and region.ndim == 3 and scaled.ndim == 3:
        candidates = []
        color_scores = _score_map(region, scaled, mode='color', mask=mask)
        if color_scores is not None:
            _, score, _, (col, row) = cv2.minMaxLoc(color_scores)
            patch = region[row:row + height, col:col + width]
            faded = is_faded(patch) if check_faded else False
            if _check_diff(patch, scaled, max_diff, faded=faded):
                candidates.append(Match(
                    (offset_x + col, offset_y + row, offset_x + col + width, offset_y + row + height),
                    float(score), scale, faded, name,
                ))
        gray_scores = _score_map(region, scaled, mode='gray', mask=mask)
        if gray_scores is not None:
            _, score, _, (col, row) = cv2.minMaxLoc(gray_scores)
            patch = region[row:row + height, col:col + width]
            faded = is_faded(patch)
            if faded and _check_diff(patch, scaled, max_diff, faded=True):
                candidates.append(Match(
                    (offset_x + col, offset_y + row, offset_x + col + width, offset_y + row + height),
                    float(score), scale, True, name,
                ))
        return max(candidates, key=lambda item: item.score) if candidates else None

    scores = _score_map(region, scaled, mode=mode, mask=mask)
    if scores is None:
        return None
    _, score, _, (col, row) = cv2.minMaxLoc(scores)
    patch = region[row:row + height, col:col + width]
    faded = is_faded(patch) if check_faded else False
    if not _check_diff(patch, scaled, max_diff, faded=faded):
        return None
    return Match(
        (offset_x + col, offset_y + row, offset_x + col + width, offset_y + row + height),
        float(score), scale, faded, name,
    )


def match_template(image, template, *, roi=None, threshold=0.80, scales=(1.0,),
                   mode='color', mask=None, max_diff=None, early_stop=0.95,
                   check_faded=False, name=''):
    """Find the best match for a template in image (or roi) above threshold."""
    if image is None or template is None or not image.size or not template.size:
        return None
    region, offset_x, offset_y = _extract_roi(image, roi)
    if not region.size:
        return None
    best = None
    for scale in scales:
        scaled = template if scale == 1.0 else cv2.resize(template, None, fx=scale, fy=scale)
        if not scaled.size:
            continue
        candidate = _single_scale_match(
            region, scaled, offset_x, offset_y,
            scale=scale, mode=mode, mask=mask, max_diff=max_diff,
            check_faded=check_faded, name=name,
        )
        if candidate is None:
            continue
        if best is None or candidate.score > best.score:
            best = candidate
        if early_stop is not None and candidate.score >= early_stop:
            break
    if best is None or best.score < threshold:
        return None
    return best


def match_score(image, template, *, roi=None, scales=(1.0,), mode='color', mask=None):
    """Return the best raw template similarity score in [0.0, 1.0]."""
    result = match_template(
        image, template, roi=roi, threshold=-1.0, scales=scales,
        mode=mode, mask=mask, early_stop=None,
    )
    return max(0.0, result.score) if result is not None else 0.0


def match_all(image, template, *, roi=None, threshold=0.80, scales=(1.0,),
              mode='color', mask=None, vertical_window=None, min_distance=None,
              early_stop=0.96, name=''):
    """Find all non-overlapping matches of a template in image (or roi).

    When vertical_window is set, selects the best scale first and finds 1D vertical
    peaks (ideal for vertically scrolled lists like Supercell ID account cards).
    """
    if image is None or template is None or not image.size or not template.size:
        return []
    region, offset_x, offset_y = _extract_roi(image, roi)
    if not region.size:
        return []

    best_scale = 1.0
    best_scores = None
    best_shape = None
    best_peak = -1.0
    for scale in scales:
        scaled = template if scale == 1.0 else cv2.resize(template, None, fx=scale, fy=scale)
        if not scaled.size:
            continue
        scores = _score_map(region, scaled, mode=mode, mask=mask)
        if scores is None:
            continue
        peak = float(scores.max())
        if peak > best_peak:
            best_peak = peak
            best_scale = scale
            best_scores = scores
            best_shape = scaled.shape[:2]
        if early_stop is not None and peak >= early_stop:
            break

    if best_scores is None or best_peak < threshold:
        return []

    height, width = best_shape
    if vertical_window is not None:
        peaks = best_scores.max(axis=1)
        window = max(3, round(vertical_window * best_scale) | 1)
        maxima = cv2.dilate(peaks[:, None], np.ones((window, 1), np.uint8)).ravel()
        matches = []
        for row in np.flatnonzero((peaks >= threshold) & (peaks == maxima)).tolist():
            col = int(best_scores[row].argmax())
            matches.append(Match(
                (offset_x + col, offset_y + row, offset_x + col + width, offset_y + row + height),
                float(peaks[row]), best_scale, False, name,
            ))
        return matches

    ys, xs = np.nonzero(best_scores >= threshold)
    order = np.argsort(best_scores[ys, xs])[::-1]
    min_dist_sq = (min_distance ** 2) if min_distance else (min(width, height) * 0.5) ** 2
    matches = []
    for idx in order:
        row, col = int(ys[idx]), int(xs[idx])
        cx, cy = offset_x + col + width // 2, offset_y + row + height // 2
        if any((cx - m.center[0]) ** 2 + (cy - m.center[1]) ** 2 < min_dist_sq for m in matches):
            continue
        matches.append(Match(
            (offset_x + col, offset_y + row, offset_x + col + width, offset_y + row + height),
            float(best_scores[row, col]), best_scale, False, name,
        ))
    return matches


def match_many(image, templates, *, roi=None, threshold=0.80, scales=(1.0,),
               mode='auto', max_diff=None, early_stop=0.95, check_faded=False,
               min_gap_x=None, min_distance=None):
    """Match multiple named templates and suppress overlapping lower-score hits.

    templates maps name -> image or name -> (image, mask).
    """
    raw = []
    for name, item in templates.items():
        if isinstance(item, tuple):
            tpl, mask = item
        else:
            tpl, mask = item, None
        hit = match_template(
            image, tpl, roi=roi, threshold=threshold, scales=scales,
            mode=mode, mask=mask, max_diff=max_diff, early_stop=early_stop,
            check_faded=check_faded, name=name,
        )
        if hit is not None:
            raw.append(hit)
    kept = []
    for hit in sorted(raw, key=lambda item: item.score, reverse=True):
        if min_gap_x is not None and any(abs(hit.center[0] - other.center[0]) < min_gap_x for other in kept):
            continue
        if min_distance is not None and any(
            (hit.center[0] - other.center[0]) ** 2 + (hit.center[1] - other.center[1]) ** 2 < min_distance ** 2
            for other in kept
        ):
            continue
        kept.append(hit)
    return sorted(kept, key=lambda item: item.center[0])
