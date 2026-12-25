"""Detect the Google Play rating prompt and locate its '不再提示' button."""

from autoclash.vision._common import crop_scaled, frame_scale, has_dark_dialog, read_dialog_lines


DIALOG_REGION = (600, 540, 1960, 900)


def _target_center(box, target):
    text = ''.join(box.text.split())
    if text == target:
        return box.center
    idx = text.find(target)
    if idx < 0:
        return None
    width = box.right - box.left
    start_ratio = idx / max(1, len(text))
    end_ratio = (idx + len(target)) / max(1, len(text))
    cx = box.left + round(width * (start_ratio + end_ratio) / 2)
    cy = (box.top + box.bottom) // 2
    return cx, cy


def detect_rating_dialog(frame):
    """Return the (x, y) center of '不再提示' when the rating prompt is visible."""
    scale = frame_scale(frame, base_width=2560)
    if scale is None or not has_dark_dialog(frame, scale):
        return None
    left, top = round(DIALOG_REGION[0] * scale), round(DIALOG_REGION[1] * scale)
    lines = read_dialog_lines(crop_scaled(frame, DIALOG_REGION, scale), lang='chi_sim+eng')

    prompt_bottom = None
    for box in lines:
        line_text = ''.join(box.text.split())
        if '评分' in line_text and any(key in line_text for key in ('部落冲突', 'Google', 'Clans', '反馈意见')):
            prompt_bottom = box.bottom
            continue
        if prompt_bottom is None or box.top <= prompt_bottom:
            continue
        center = _target_center(box, '不再提示')
        if center is not None:
            return left + center[0], top + center[1]
    return None
