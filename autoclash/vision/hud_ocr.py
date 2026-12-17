"""Shared HUD label helpers backed by the unified OCR module."""

from autoclash.vision.home import detect_home
from autoclash.vision.ocr import has_text, read_text


def read_label(crop):
    return read_text(crop, mode='auto', lang='chi_sim+eng')


def has_label(crop, *targets, exact=True):
    return has_text(crop, *targets, exact=exact, mode='auto', lang='chi_sim+eng')


def is_home(frame):
    if detect_home(frame)[0] != 'HOME':
        return False
    scale = frame.shape[1] / 1600
    bottom = frame[round(841 * scale):round(882 * scale)]
    attack = bottom[:, round(56 * scale):round(151 * scale)]
    build = bottom[:, round(1450 * scale):round(1525 * scale)]
    return has_label(attack, '战斗') and has_label(build, '建造')
