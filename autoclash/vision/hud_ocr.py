"""Shared HUD label helpers backed by the unified OCR module."""

from autoclash.vision.home import detect_home
from autoclash.vision.ocr import has_text


def is_home(frame):
    if detect_home(frame)[0] != 'HOME':
        return False
    scale = frame.shape[1] / 1600
    bottom = frame[round(841 * scale):round(882 * scale)]
    attack = bottom[:, round(56 * scale):round(151 * scale)]
    build = bottom[:, round(1450 * scale):round(1525 * scale)]
    return has_text(attack, '战斗') and has_text(build, '建造')
