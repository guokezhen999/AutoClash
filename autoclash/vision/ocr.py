"""Unified OCR interface for all vision modules.

Uses macOS Vision framework when available (fast, accurate on Chinese/English
game fonts and digits), with automatic fallback to pytesseract.
"""

from dataclasses import dataclass
import re

import cv2
import numpy as np

try:
    import Quartz
    import Vision
    _HAS_APPLE_VISION = True
except ImportError:
    _HAS_APPLE_VISION = False

try:
    import pytesseract
except ImportError:
    pytesseract = None


_PUNCT_RE = re.compile(r'[\s\u3000.,!?:;，。！？：；、\'"`~·•\-_()/\\|]+')
_VISION_LANGS = {
    'chi_sim': ('zh-Hans',),
    'eng': ('en-US',),
    'chi_sim+eng': ('zh-Hans', 'en-US'),
}


@dataclass(frozen=True)
class TextBox:
    """Recognized text line with pixel bounding box in source crop coordinates."""

    text: str
    bbox: tuple[int, int, int, int]
    confidence: float = 1.0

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
    def center(self):
        return (self.bbox[0] + self.bbox[2]) // 2, (self.bbox[1] + self.bbox[3]) // 2


def _normalize(text, *, ignore_punct=True):
    if not text:
        return ''
    if ignore_punct:
        return _PUNCT_RE.sub('', text)
    return ''.join(text.split())


def _extract_white_mask(image, lower=166):
    if image.ndim == 2:
        mask = cv2.inRange(image, lower, 255)
    else:
        mask = cv2.inRange(image, (lower, lower, lower), (255, 255, 255))
    if cv2.countNonZero(mask) < 0.015 * mask.size:
        return None
    return 255 - mask


def _tight_crop_dark(gray):
    ys, xs = np.nonzero(gray < 128)
    if not len(ys):
        return gray
    return gray[int(ys.min()):int(ys.max()) + 1, int(xs.min()):int(xs.max()) + 1]


def _prepare(image, *, mode='raw', min_height=64, pad=24, tight_binary=False):
    if image is None or not image.size:
        return None, 1.0, 0
    if mode == 'white':
        prepared = _extract_white_mask(image)
        if prepared is None:
            return None, 1.0, 0
    elif mode == 'inverted':
        gray = image if image.ndim == 2 else cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
        prepared = 255 - gray
    elif mode == 'dark':
        gray = image if image.ndim == 2 else cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
        prepared = cv2.normalize(gray, None, 0, 255, cv2.NORM_MINMAX)
    else:
        prepared = image

    if tight_binary and prepared.ndim == 2:
        prepared = _tight_crop_dark(prepared)

    height = prepared.shape[0]
    scale = float(max(1, round(min_height / max(1, height)))) if min_height else 1.0
    if scale > 1.0:
        prepared = cv2.resize(prepared, None, fx=scale, fy=scale, interpolation=cv2.INTER_CUBIC)
    if pad > 0:
        pad_val = 255 if prepared.ndim == 2 else (255, 255, 255)
        prepared = cv2.copyMakeBorder(prepared, pad, pad, pad, pad, cv2.BORDER_CONSTANT, value=pad_val)
    return prepared, scale, pad


def _vision_lines(prepared, scale, pad, orig_h, orig_w, *, lang='chi_sim+eng'):
    ok, buf = cv2.imencode('.png', prepared)
    if not ok:
        return []
    raw_bytes = buf.tobytes()
    data = Quartz.CFDataCreate(None, raw_bytes, len(raw_bytes))
    request = Vision.VNRecognizeTextRequest.alloc().init()
    request.setRecognitionLevel_(Vision.VNRequestTextRecognitionLevelAccurate)
    request.setRecognitionLanguages_(list(_VISION_LANGS.get(lang, ('zh-Hans', 'en-US'))))
    request.setUsesLanguageCorrection_(False)
    handler = Vision.VNImageRequestHandler.alloc().initWithData_options_(data, None)
    ok, _ = handler.performRequests_error_([request], None)
    if not ok:
        return []
    prep_h, prep_w = prepared.shape[:2]
    boxes = []
    for obs in request.results() or []:
        if obs.topLeft().x > obs.topRight().x:
            continue
        cands = obs.topCandidates_(1)
        if not cands:
            continue
        cand = cands[0]
        text = str(cand.string()).strip()
        if not text:
            continue
        box = obs.boundingBox()
        # Vision coordinates are normalized with origin at bottom-left.
        px1 = box.origin.x * prep_w
        px2 = (box.origin.x + box.size.width) * prep_w
        py1 = (1.0 - (box.origin.y + box.size.height)) * prep_h
        py2 = (1.0 - box.origin.y) * prep_h
        x1 = max(0, min(orig_w, round((px1 - pad) / scale)))
        x2 = max(0, min(orig_w, round((px2 - pad) / scale)))
        y1 = max(0, min(orig_h, round((py1 - pad) / scale)))
        y2 = max(0, min(orig_h, round((py2 - pad) / scale)))
        boxes.append(TextBox(text, (x1, y1, max(x1 + 1, x2), max(y1 + 1, y2)), float(cand.confidence())))
    boxes.sort(key=lambda item: (item.top, item.left))
    return boxes


def _tesseract_lines(prepared, scale, pad, orig_h, orig_w, *, lang='chi_sim+eng', psm=6, digits_only=False):
    if pytesseract is None:
        return []
    config = f'--psm {psm}'
    if digits_only:
        config += ' -c tessedit_char_whitelist=0123456789'
    data = pytesseract.image_to_data(
        prepared, lang=lang, config=config, output_type=pytesseract.Output.DICT, timeout=3,
    )
    lines = []
    for index, level in enumerate(data['level']):
        if level == 4:
            lines.append([index, []])
        elif level == 5 and lines:
            word = data['text'][index].strip()
            if word:
                lines[-1][1].append((
                    word,
                    data['left'][index],
                    data['top'][index],
                    data['left'][index] + data['width'][index],
                    data['top'][index] + data['height'][index],
                    float(data['conf'][index]) if data['conf'][index] not in ('-1', -1) else 0.0,
                ))
    boxes = []
    for _, words in lines:
        if not words:
            continue
        text = ' '.join(w[0] for w in words) if lang == 'eng' else ''.join(w[0] for w in words)
        px1 = min(w[1] for w in words)
        py1 = min(w[2] for w in words)
        px2 = max(w[3] for w in words)
        py2 = max(w[4] for w in words)
        conf = sum(w[5] for w in words) / max(1, len(words)) / 100.0
        x1 = max(0, min(orig_w, round((px1 - pad) / scale)))
        x2 = max(0, min(orig_w, round((px2 - pad) / scale)))
        y1 = max(0, min(orig_h, round((py1 - pad) / scale)))
        y2 = max(0, min(orig_h, round((py2 - pad) / scale)))
        boxes.append(TextBox(text, (x1, y1, max(x1 + 1, x2), max(y1 + 1, y2)), max(0.0, conf)))
    boxes.sort(key=lambda item: (item.top, item.left))
    return boxes


def _tesseract_string(prepared, *, lang='chi_sim+eng', psm=7, digits_only=False):
    if pytesseract is None:
        return ''
    config = f'--psm {psm}'
    if digits_only:
        config += ' -c tessedit_char_whitelist=0123456789'
    return pytesseract.image_to_string(prepared, lang=lang, config=config, timeout=3).strip()


def read_lines(image, *, mode='raw', lang='chi_sim+eng', min_height=64, psm=6):
    """Recognize text lines with bounding boxes in crop pixel coordinates."""
    if image is None or not image.size:
        return []
    orig_h, orig_w = image.shape[:2]
    modes = ('raw', 'white') if mode == 'auto' else (mode,)
    for current_mode in modes:
        prepared, scale, pad = _prepare(image, mode=current_mode, min_height=min_height)
        if prepared is None:
            continue
        if _HAS_APPLE_VISION:
            lines = _vision_lines(prepared, scale, pad, orig_h, orig_w, lang=lang)
        else:
            lines = _tesseract_lines(prepared, scale, pad, orig_h, orig_w, lang=lang, psm=psm)
        if lines:
            return lines
    return []


def _read_single(image, *, mode, lang, min_height, psm, digits_only=False):
    if image is None or not image.size:
        return ''
    prepared, scale, pad = _prepare(image, mode=mode, min_height=min_height)
    if prepared is None:
        return ''
    if _HAS_APPLE_VISION:
        orig_h, orig_w = image.shape[:2]
        lines = _vision_lines(prepared, scale, pad, orig_h, orig_w, lang=lang)
        joiner = ' ' if lang == 'eng' else ''
        return joiner.join(box.text for box in lines).strip()
    return _tesseract_string(prepared, lang=lang, psm=psm, digits_only=digits_only)


def read_text(image, *, mode='auto', lang='chi_sim+eng', clean=True, min_height=64, psm=7):
    """Read text from an image crop using the unified OCR backend."""
    if image is None or not image.size:
        return ''
    modes = ('raw', 'white') if mode == 'auto' else (mode,)
    for current_mode in modes:
        text = _read_single(image, mode=current_mode, lang=lang, min_height=min_height, psm=psm)
        if text:
            return ''.join(text.split()) if clean else text.strip()
    return ''


def has_text(image, *targets, exact=True, mode='auto', lang='chi_sim+eng', ignore_punct=True):
    """Check whether any target string appears in the image crop."""
    if image is None or not image.size or not targets:
        return False
    norm_targets = [_normalize(target, ignore_punct=ignore_punct) for target in targets]

    def matched(text):
        norm = _normalize(text, ignore_punct=ignore_punct)
        if not norm:
            return False
        if exact:
            return norm in norm_targets
        return any(target in norm for target in norm_targets)

    modes = ('raw', 'white') if mode == 'auto' else (mode,)
    for current_mode in modes:
        text = _read_single(image, mode=current_mode, lang=lang, min_height=64, psm=7)
        if matched(text):
            return True
    return False


def find_text(image, target, *, exact=True, mode='raw', lang='chi_sim+eng',
              after_y=None, ignore_punct=True, min_height=None):
    """Find a target string in a multi-line region and return its TextBox."""
    norm_target = _normalize(target, ignore_punct=ignore_punct)
    for box in read_lines(image, mode=mode, lang=lang, min_height=min_height):
        if after_y is not None and box.top <= after_y:
            continue
        norm_text = _normalize(box.text, ignore_punct=ignore_punct)
        if exact and norm_text == norm_target:
            return box
        if not exact and norm_target in norm_text:
            return box
    return None


def _parse_int(text, *, min_value=None, max_value=None, allow_leading_zero=False):
    if not text:
        return None
    cleaned = re.sub(r'[\s,]+', '', text)
    if not cleaned.isdecimal():
        return None
    if not allow_leading_zero and len(cleaned) > 1 and cleaned.startswith('0'):
        return None
    value = int(cleaned)
    if min_value is not None and value < min_value:
        return None
    if max_value is not None and value > max_value:
        return None
    return value


def read_int(image, *, mode='auto', min_value=None, max_value=None,
             allow_leading_zero=False, min_height=64, correct_o=False):
    """Read an integer from an image crop (supports space-separated thousands)."""
    if image is None or not image.size:
        return None
    modes = ('raw', 'white') if mode == 'auto' else (mode,)
    for current_mode in modes:
        text = _read_single(
            image, mode=current_mode, lang='eng', min_height=min_height,
            psm=7, digits_only=True,
        )
        if correct_o and any(char.isdecimal() for char in text):
            text = text.replace('O', '0').replace('o', '0')
        value = _parse_int(
            text, min_value=min_value, max_value=max_value,
            allow_leading_zero=allow_leading_zero,
        )
        if value is not None:
            return value
    # Apple Vision occasionally skips isolated single-character digits; fall back to tesseract.
    if _HAS_APPLE_VISION and pytesseract is not None:
        fallback_modes = ('white', 'raw') if mode == 'auto' else (mode,)
        for current_mode in fallback_modes:
            prepared, _, _ = _prepare(
                image, mode=current_mode, min_height=min_height, tight_binary=True,
            )
            if prepared is None:
                continue
            variants = [prepared]
            if prepared.ndim == 2:
                k1 = max(2, round(min_height * 0.04))
                k2 = max(3, round(min_height * 0.07))
                variants.append(cv2.dilate(prepared, np.ones((k1, k1), np.uint8)))
                variants.append(cv2.dilate(prepared, np.ones((k2, k2), np.uint8)))
            for variant in variants:
                for psm in (7, 8, 10):
                    text = _tesseract_string(variant, lang='eng', psm=psm, digits_only=True)
                    value = _parse_int(
                        text, min_value=min_value, max_value=max_value,
                        allow_leading_zero=allow_leading_zero,
                    )
                    if value is not None:
                        return value
    return None
