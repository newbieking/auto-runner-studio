"""Primitive validators shared by the node contract and the node type registry."""

from __future__ import annotations

import math
import re
from typing import Any

ID_PATTERN = re.compile(r"^[A-Za-z0-9_-]{1,160}$")


def identifier(value: Any) -> str:
    if not isinstance(value, str) or not ID_PATTERN.fullmatch(value):
        raise ValueError("IDs must use letters, numbers, underscores, or hyphens")
    return value


def finite_number(value: Any) -> float:
    if isinstance(value, bool):
        raise ValueError("Expected a finite number")
    result = float(value)
    if not math.isfinite(result):
        raise ValueError("Expected a finite number")
    return result


def integer(value: Any) -> int:
    result = finite_number(value)
    if not result.is_integer():
        raise ValueError("Coordinates must be integers")
    return int(result)


def validate_roi(roi: Any) -> list[int] | None:
    if roi is None or roi == "":
        return None
    if not isinstance(roi, list) or len(roi) != 4:
        raise ValueError("ROI must contain four integers")
    values = [integer(value) for value in roi]
    if values[0] < 0 or values[1] < 0 or values[2] <= values[0] or values[3] <= values[1]:
        raise ValueError("ROI must be x1, y1, x2, y2 with positive width and height")
    return values


def validate_scales(scales: Any) -> list[float]:
    if isinstance(scales, str):
        scales = [value.strip() for value in scales.split(",") if value.strip()]
    if not isinstance(scales, list) or not scales:
        raise ValueError("At least one positive scale is required")
    values = [finite_number(value) for value in scales]
    if any(value <= 0 for value in values):
        raise ValueError("Scales must be positive")
    return values


def image_path(value: Any) -> str:
    if not isinstance(value, str) or not value or "\\" in value or ":" in value:
        raise ValueError("Image paths must be relative asset paths")
    if value.startswith("/") or any(part in ("", ".", "..") for part in value.split("/")):
        raise ValueError("Image paths must stay inside the asset directory")
    return value
