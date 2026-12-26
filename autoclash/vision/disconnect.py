"""Locate the action below a verified Chinese disconnect message."""

from autoclash.vision._common import crop_scaled, frame_scale, has_dark_dialog, read_dialog_lines


MESSAGE_REGION = (630, 555, 1910, 887)


def detect_disconnect(frame):
    scale = frame_scale(frame, base_width=2560)
    if scale is None or not has_dark_dialog(frame, scale):
        return None
    left, top = round(MESSAGE_REGION[0] * scale), round(MESSAGE_REGION[1] * scale)
    lines = read_dialog_lines(crop_scaled(frame, MESSAGE_REGION, scale), lang='chi_sim')

    message_bottom = None
    action = None
    for box in lines:
        text = ''.join(box.text.split())
        if ('客户端和服务器不同步' in text
                or ('太久没有进行操作' in text and '已断开连接' in text)):
            action = '重新载入游戏'
            message_bottom = box.bottom
            continue
        if '与服务器失去连接' in text and '网络连接' in text:
            action = '重试'
            message_bottom = box.bottom
            continue
        if action and message_bottom is not None and box.top > message_bottom and text == action:
            return left + box.center[0], top + box.center[1]
    return None
