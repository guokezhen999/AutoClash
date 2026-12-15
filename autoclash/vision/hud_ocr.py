"""Shared OCR for Chinese game labels on Android screenshots."""

import cv2
import numpy as np
import pytesseract

from autoclash.vision.home import detect_home


def _ocr_binary(mask, *, psm=7):
    text = cv2.resize(255 - mask, None, fx=2, fy=2)
    padded = cv2.copyMakeBorder(text, 20, 20, 20, 20, cv2.BORDER_CONSTANT, value=255)
    result = pytesseract.image_to_string(padded, lang='chi_sim', config=f'--psm {psm}', timeout=3)
    return ''.join(result.split())


def read_label(crop):
    mask = cv2.inRange(crop, (166,) * 3, (255,) * 3)
    if cv2.countNonZero(mask) < 0.04 * mask.size:
        return ''
    text = _ocr_binary(mask, psm=7)
    if not text:
        text = _ocr_binary(mask, psm=8)
    return text


def has_label(crop, *targets, exact=True):
    """Verify expected Chinese UI label(s), with OCR fallbacks for upscaled screenshots."""
    def matched(text):
        if not text:
            return False
        if exact:
            return text in targets
        return any(target in text for target in targets)

    if matched(read_label(crop)):
        return True
    mask_low = cv2.inRange(crop, (150,) * 3, (255,) * 3)
    if cv2.countNonZero(mask_low) < 0.03 * mask_low.size:
        return False
    mask_high = cv2.inRange(crop, (180,) * 3, (255,) * 3)
    if cv2.countNonZero(mask_high) >= 0.03 * mask_high.size and matched(_ocr_binary(mask_high, psm=7)):
        return True
    blur = cv2.GaussianBlur(crop, (0, 0), 1.2)
    sharp = cv2.addWeighted(crop, 1.5, blur, -0.5, 0)
    mask_sharp = cv2.inRange(sharp, (166,) * 3, (255,) * 3)
    if cv2.countNonZero(mask_sharp) >= 0.03 * mask_sharp.size and matched(_ocr_binary(mask_sharp, psm=7)):
        return True
    if matched(_ocr_binary(mask_low, psm=7)):
        return True
    channel = np.min(crop, axis=2)
    stretched = np.clip((channel.astype(np.float32) - 100) * (255.0 / 130.0), 0, 255).astype(np.uint8)
    gray = cv2.resize(255 - stretched, None, fx=2, fy=2, interpolation=cv2.INTER_CUBIC)
    padded = cv2.copyMakeBorder(gray, 20, 20, 20, 20, cv2.BORDER_CONSTANT, value=255)
    result = ''.join(pytesseract.image_to_string(padded, lang='chi_sim', config='--psm 7', timeout=3).split())
    return matched(result)


def is_home(frame):
    if detect_home(frame)[0] != 'HOME':
        return False
    scale = frame.shape[1] / 2560
    bottom = frame[round(1346 * scale):round(1412 * scale)]
    attack = bottom[:, round(90 * scale):round(242 * scale)]
    build = bottom[:, round(2320 * scale):round(2440 * scale)]
    return has_label(attack, '战斗') and has_label(build, '建造')
