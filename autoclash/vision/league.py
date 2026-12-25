"""Detect the league overview popup and locate its top-right close button."""

from autoclash.vision._common import crop_scaled, frame_scale, has_hsv_close_button
from autoclash.vision.ocr import has_text


CLOSE_BUTTON_REGION = (1516, 62, 1576, 120)
CLOSE_BUTTON = (1545, 91)
LEAGUE_TAB_REGION = (300, 72, 475, 122)
TOWN_HALL_TAB_REGION = (720, 72, 875, 122)
TOP_CLANS_TAB_REGION = (1120, 72, 1295, 122)


def detect_league_dialog(frame):
    """Return the (x, y) center of the top-right 'X' button when the league dialog is visible."""
    scale = frame_scale(frame)
    if scale is None or not has_hsv_close_button(frame, CLOSE_BUTTON_REGION, scale):
        return None
    if not has_text(crop_scaled(frame, LEAGUE_TAB_REGION, scale), '联赛', exact=False):
        return None
    if not (
        has_text(crop_scaled(frame, TOWN_HALL_TAB_REGION, scale), '大本营', exact=False)
        or has_text(crop_scaled(frame, TOP_CLANS_TAB_REGION, scale), '顶级部落', exact=False)
    ):
        return None
    return round(CLOSE_BUTTON[0] * scale), round(CLOSE_BUTTON[1] * scale)
