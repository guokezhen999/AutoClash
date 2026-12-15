"""Locate the action below a verified Chinese disconnect message."""

import cv2
import pytesseract


def detect_disconnect(frame):
    if frame is None or frame.ndim != 3 or frame.shape[2] != 3 or not frame.size:
        return None
    height, width = frame.shape[:2]
    if width * 9 != height * 16 or width < 1280:
        return None
    scale = width / 2560
    left, top = round(630 * scale), round(555 * scale)
    region = frame[top:round(887 * scale), left:round(1910 * scale)]
    gray = cv2.cvtColor(cv2.resize(region, (1280, 332)), cv2.COLOR_BGR2GRAY)
    data = pytesseract.image_to_data(255 - gray, lang='chi_sim', config='--psm 6',
                                     output_type=pytesseract.Output.DICT, timeout=3)
    lines = []
    for index, level in enumerate(data['level']):
        if level == 4:
            lines.append((index, []))
        elif level == 5 and lines:
            lines[-1][1].append(data['text'][index].strip())

    message_bottom = None
    action = None
    for index, words in lines:
        text = ''.join(words)
        if '太久没有进行操作' in text and '已断开连接' in text:
            action = '重新载入游戏'
            message_bottom = data['top'][index] + data['height'][index]
        elif '与服务器失去连接' in text and '网络连接' in text:
            action = '重试'
            message_bottom = data['top'][index] + data['height'][index]
        if text != action or message_bottom is None or data['top'][index] <= message_bottom:
            continue
        center_x = data['left'][index] + data['width'][index] / 2
        center_y = data['top'][index] + data['height'][index] / 2
        return round(left + center_x * scale), round(top + center_y * scale)
    return None
