"""Recognize battle progress and exit controls on 1600×900 screenshots."""

from autoclash.vision._common import END_BATTLE_RED, color_coverage
from autoclash.vision.ocr import has_text, read_int


END_BATTLE_POS = (114, 705)
CONFIRM_END_POS = (974, 581)
RETURN_HOME_POS = (800, 775)


def reward_layout(frame):
    if frame is None or frame.shape != (900, 1600, 3):
        return None
    for row, layout in ((156, 'BATTLE_REWARD'), (253, 'RESULT_REWARD')):
        banner = frame[row - 14:row + 14, 631:969]
        if color_coverage(banner, (15, 15, 100), (88, 88, 205)) < 0.55:
            continue
        if has_text(frame[row - 18:row + 19, 709:891], '选择一项奖励', exact=False):
            return layout
    return None


def event_currency(frame, layout):
    if layout == 'BATTLE_REWARD':
        row, centers = 566, (479, 800, 1121)
    elif layout == 'RESULT_REWARD':
        row, centers = 602, (466, 802, 1135)
    else:
        return None
    fallback = None
    for center in centers:
        if not has_text(frame[row + 19:row + 45, center - 38:center + 38], '活动货币'):
            continue
        point = (center, row - 138)
        if has_text(frame[row - 18:row + 18, center - 54:center + 54], '符石'):
            return '符石', point
        if fallback is None:
            fallback = '其他活动货币', point
    return fallback


def exit_control(frame):
    if frame is None or frame.shape != (900, 1600, 3):
        return None
    green = (0, 155, 60), (130, 255, 230)
    if color_coverage(frame[738:813, 700:900], *green) > 0.60:
        if has_text(frame[756:791, 775:828], '回营', '回曹'):
            return 'RETURN_HOME'
    if (color_coverage(frame[525:638, 831:1113], *green) > 0.60
            and color_coverage(frame[525:634, 484:763], (0, 60, 185), (135, 210, 255)) > 0.70
            and color_coverage(frame[225:506, 438:1163], (200,) * 3, (255,) * 3) > 0.75
            and has_text(frame[556:609, 925:1019], '确定')):
        return 'CONFIRM_END'
    return None


def end_button_visible(frame):
    return frame.shape == (900, 1600, 3) and color_coverage(
        frame[678:729, 25:200], *END_BATTLE_RED) >= 0.65


def destruction_percent(frame):
    if frame is None or frame.shape != (900, 1600, 3):
        return None
    if not end_button_visible(frame):
        return None
    if color_coverage(frame[693:721, 1547:1573], (181,) * 3, (255,) * 3) < 0.45:
        return None
    return read_int(frame[681:731, 1463:1546], mode='auto', min_value=0, max_value=100)
