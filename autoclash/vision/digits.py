"""Numeric OCR helper backed by the unified OCR module."""

from autoclash.vision.ocr import read_int


def read_number(crop, digit_height=None, *, tight_fallback=False, min_value=0, max_value=None):
    """Read a non-negative integer from a game HUD crop."""
    del digit_height, tight_fallback
    if crop is None or not crop.size:
        return None
    return read_int(crop, mode='auto', min_value=min_value, max_value=max_value)
