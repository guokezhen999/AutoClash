"""OCR for a single row of outlined game numbers, without glyph templates."""

import cv2
import numpy as np
import pytesseract


def _ocr(mask, erosion, mode):
    if erosion:
        height, width = mask.shape
        mask = cv2.resize(mask, (round(width * 42 / height), 42))
        mask = cv2.erode(mask, np.ones((erosion, erosion), np.uint8))
    image = cv2.copyMakeBorder(255 - mask, 12, 12, 12, 12, cv2.BORDER_CONSTANT, value=255)
    return pytesseract.image_to_string(
        image, lang='eng', config=f'--psm {mode} -c tessedit_char_whitelist=0123456789', timeout=3
    ).strip()


def read_number(crop, digit_height, *, tight_fallback=False):
    """Require two OCR passes and the number of visible digits to agree."""
    if not crop.size or digit_height <= 0:
        return None
    mask = cv2.inRange(crop, (181,) * 3, (255,) * 3)
    _, labels, stats, _ = cv2.connectedComponentsWithStats(mask)
    parts = []
    for index, (left, top, width, height, area) in enumerate(stats[1:], 1):
        if area < digit_height ** 2 * 0.08:
            continue
        if abs(top + height / 2 - crop.shape[0] / 2) > digit_height * 0.3:
            continue
        if not 0.72 * digit_height <= height <= 1.25 * digit_height:
            return None
        if not 0.25 <= width / height <= 1.12:
            return None
        if left == 0 or top == 0 or left + width == crop.shape[1] or top + height == crop.shape[0]:
            return None
        parts.append((left, left + width, index))
    if not 1 <= len(parts) <= 9:
        return None
    parts.sort()
    for position, (previous, current) in enumerate(zip(parts, parts[1:]), 1):
        group_boundary = (len(parts) - position) % 3 == 0
        gap = (current[0] - previous[1]) / digit_height
        if gap > (0.85 if group_boundary else 0.32):
            return None
    mask = np.isin(labels, [part[2] for part in parts]).astype(np.uint8) * 255
    left, top, width, height = cv2.boundingRect(mask)
    tight = mask[top:top + height, left:left + width]
    candidates = set()
    passes = [(tight, 2, 7), (mask, 0, 7), (tight, 3, 7), (tight, 2, 13)]
    if tight_fallback:
        passes.extend([(tight, 0, 7), (tight, 0, 6)])
    for image, erosion, mode in passes:
        text = _ocr(image, erosion, mode)
        if len(text) != len(parts) or not text.isdecimal() or (len(text) > 1 and text[0] == '0'):
            continue
        if text in candidates:
            return int(text)
        candidates.add(text)
    return None
