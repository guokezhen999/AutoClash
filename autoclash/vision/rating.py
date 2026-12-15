"""Detect the Google Play rating prompt and locate its '不再提示' button."""

import cv2
import numpy as np
import pytesseract


DIALOG_REGION = (600, 540, 1960, 900)
DIALOG_INTERIOR = (625, 555, 1935, 885)


def _has_dark_dialog(frame, scale):
    left, top, right, bottom = (round(value * scale) for value in DIALOG_INTERIOR)
    interior = frame[top:bottom, left:right]
    if not interior.size:
        return False
    neutral = np.ptp(interior, axis=2) <= 12
    dark_bg = neutral & np.all((interior >= 15) & (interior <= 65), axis=2)
    if float(dark_bg.mean()) < 0.65:
        return False
    bright_text = np.all(interior >= 175, axis=2)
    return float(bright_text.mean()) >= 0.008


def _find_button_box(words, target):
    cleaned = [word for word in words if word[0]]
    for start in range(len(cleaned)):
        joined = ''
        for end in range(start, len(cleaned)):
            joined += cleaned[end][0]
            if joined == target:
                span = cleaned[start:end + 1]
                left = min(item[1] for item in span)
                top = min(item[2] for item in span)
                right = max(item[3] for item in span)
                bottom = max(item[4] for item in span)
                return left, top, right, bottom
            if not target.startswith(joined):
                break
    return None


def detect_rating_dialog(frame):
    """Return the (x, y) center of '不再提示' when the rating prompt is visible."""
    if frame is None or frame.ndim != 3 or frame.shape[2] != 3 or not frame.size:
        return None
    height, width = frame.shape[:2]
    if width * 9 != height * 16 or width < 1280:
        return None
    scale = width / 2560
    if not _has_dark_dialog(frame, scale):
        return None
    left, top, right, bottom = (round(value * scale) for value in DIALOG_REGION)
    region = frame[top:bottom, left:right]
    crop_w = DIALOG_REGION[2] - DIALOG_REGION[0]
    crop_h = DIALOG_REGION[3] - DIALOG_REGION[1]
    gray = cv2.cvtColor(cv2.resize(region, (crop_w, crop_h)), cv2.COLOR_BGR2GRAY)
    data = pytesseract.image_to_data(
        255 - gray,
        lang='chi_sim',
        config='--psm 6',
        output_type=pytesseract.Output.DICT,
        timeout=3,
    )
    lines = []
    for index, level in enumerate(data['level']):
        if level == 4:
            lines.append((data['top'][index], data['top'][index] + data['height'][index], []))
        elif level == 5 and lines:
            text = ''.join(data['text'][index].split())
            if text:
                x = data['left'][index]
                y = data['top'][index]
                w = data['width'][index]
                h = data['height'][index]
                lines[-1][2].append((text, x, y, x + w, y + h))

    prompt_bottom = None
    for line_top, line_bottom, words in lines:
        line_text = ''.join(word[0] for word in words)
        if '评分' in line_text and any(key in line_text for key in ('部落冲突', 'Google', 'Clans', '反馈意见')):
            prompt_bottom = line_bottom
            continue
        if prompt_bottom is None or line_top <= prompt_bottom:
            continue
        box = _find_button_box(words, '不再提示')
        if box is not None:
            x1, y1, x2, y2 = box
            center_x = (x1 + x2) / 2
            center_y = (y1 + y2) / 2
            return round(left + center_x * scale), round(top + center_y * scale)
    return None
