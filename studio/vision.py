"""Local screen understanding: template matching plus pixel state checks."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any

import cv2
import numpy as np


@dataclass(frozen=True)
class MatchResult:
    name: str
    score: float
    x: int
    y: int
    left: int | None = None
    top: int | None = None
    width: int = 0
    height: int = 0


def match_anchor_point(
    match: MatchResult, anchor: str = "center", dx: int = 0, dy: int = 0
) -> tuple[int, int]:
    """Return a clickable point inside the matched box, falling back to its center."""
    if match.left is None or match.top is None or match.width <= 0 or match.height <= 0:
        return match.x + int(dx), match.y + int(dy)
    left, top = match.left, match.top
    right = left + match.width - 1
    bottom = top + match.height - 1
    center_x = left + match.width // 2
    center_y = top + match.height // 2
    points = {
        "center": (center_x, center_y),
        "top_left": (left, top),
        "top": (center_x, top),
        "top_right": (right, top),
        "left": (left, center_y),
        "right": (right, center_y),
        "bottom_left": (left, bottom),
        "bottom": (center_x, bottom),
        "bottom_right": (right, bottom),
    }
    x, y = points.get(anchor, (center_x, center_y))
    return x + int(dx), y + int(dy)


@dataclass(frozen=True)
class TemplateHit:
    score: float
    scale: float
    x: int
    y: int
    width: int
    height: int


def match_template_array(
    image: np.ndarray,
    template: np.ndarray,
    *,
    roi: list[int] | None = None,
    scales: tuple[float, ...] | None = None,
    grayscale: bool = False,
) -> TemplateHit | None:
    """Return the best template hit inside the image or ROI, ignoring any threshold."""
    ox, oy = 0, 0
    search = image
    if roi is not None:
        x1, y1, x2, y2 = roi
        ox, oy = max(0, x1), max(0, y1)
        search = image[oy:y2, ox:x2]

    if grayscale:
        search = cv2.cvtColor(search, cv2.COLOR_BGR2GRAY)
        template = cv2.cvtColor(template, cv2.COLOR_BGR2GRAY)

    best: TemplateHit | None = None
    for sc in scales or (1.0,):
        if sc <= 0:
            continue
        scaled = (
            template
            if sc == 1.0
            else cv2.resize(template, None, fx=sc, fy=sc, interpolation=cv2.INTER_AREA)
        )
        if search.shape[0] < scaled.shape[0] or search.shape[1] < scaled.shape[1]:
            continue
        res = cv2.matchTemplate(search, scaled, cv2.TM_CCOEFF_NORMED)
        _, max_val, _, max_loc = cv2.minMaxLoc(res)
        if best is None or max_val > best.score:
            best = TemplateHit(
                score=float(max_val),
                scale=float(sc),
                x=int(ox + max_loc[0]),
                y=int(oy + max_loc[1]),
                width=int(scaled.shape[1]),
                height=int(scaled.shape[0]),
            )
    return best


class ScreenVision:
    """Template-based UI detector with optional ROI constraints and HSV state checks."""

    def __init__(self, template_dir: str | Path) -> None:
        self.template_dir = Path(template_dir)
        self._templates: dict[str, np.ndarray] = {}
        self._load_templates()

    def _load_templates(self) -> None:
        if not self.template_dir.exists():
            return
        for p in sorted(self.template_dir.rglob("*.png")):
            img = cv2.imread(str(p), cv2.IMREAD_COLOR)
            if img is not None:
                key = p.relative_to(self.template_dir).with_suffix("").as_posix()
                self._templates[key] = img

    @property
    def loaded_templates(self) -> list[str]:
        return list(self._templates.keys())

    def template(self, name: str) -> np.ndarray | None:
        return self._templates.get(name.removesuffix(".png"))

    @staticmethod
    def is_transition_frame(img: np.ndarray, header_height: int = 96) -> bool:
        """Detect black/loading transition frames below a fixed header band."""
        canvas = img[header_height:, :] if img.shape[0] > header_height else img
        gray = cv2.cvtColor(canvas, cv2.COLOR_BGR2GRAY)
        return float(gray.mean()) < 12.0 or float(gray.std()) < 8.0

    @staticmethod
    def has_white_badge(img: np.ndarray, roi: list[int], min_ratio: float = 0.15) -> bool:
        """Detect a pure white glyph inside a button core.

        Semi-transparent buttons take the color of the scene behind them, so hue
        tests misfire; a white glyph is only present in one toggle state.
        """
        x1, y1, x2, y2 = roi
        patch = img[y1:y2, x1:x2]
        if patch.size == 0:
            return False
        hsv = cv2.cvtColor(patch, cv2.COLOR_BGR2HSV)
        mask = cv2.inRange(hsv, np.array([0, 0, 150]), np.array([180, 80, 255]))
        ratio = float(np.count_nonzero(mask)) / float(mask.size)
        return ratio >= min_ratio

    @staticmethod
    def is_bright_region(img: np.ndarray, roi: list[int], min_v: float = 190.0, max_s: float = 20.0) -> bool:
        """Check for an enabled (white/bright, low-saturation) button interior.

        Template matching cannot separate an enabled button from its disabled twin,
        so the enabled state is judged by brightness and saturation instead.
        """
        x1, y1, x2, y2 = roi
        patch = img[y1:y2, x1:x2]
        if patch.size == 0:
            return False
        hsv = cv2.cvtColor(patch, cv2.COLOR_BGR2HSV)
        return float(hsv[..., 2].mean()) >= min_v and float(hsv[..., 1].mean()) <= max_s

    def match_template(
        self,
        img: np.ndarray,
        name: str,
        threshold: float = 0.85,
        roi: list[int] | None = None,
        scales: list[float] | None = None,
        grayscale: bool = False,
    ) -> MatchResult | None:
        """Match a single template against the full image or a [x1, y1, x2, y2] ROI.

        `scales` compensates for CSS scaling of the rendered canvas.
        """
        tpl = self._templates.get(name.removesuffix(".png"))
        if tpl is None:
            return None
        hit = match_template_array(
            img,
            tpl,
            roi=roi,
            scales=tuple(scales) if scales else None,
            grayscale=grayscale,
        )
        if hit is None or hit.score < threshold:
            return None
        return MatchResult(
            name=name,
            score=hit.score,
            x=hit.x + hit.width // 2,
            y=hit.y + hit.height // 2,
            left=hit.x,
            top=hit.y,
            width=hit.width,
            height=hit.height,
        )

    def detect_all(
        self,
        img: np.ndarray,
        detectors: dict[str, dict[str, Any]],
        scales: list[float] | None = None,
    ) -> dict[str, MatchResult]:
        """Run all configured template detectors and return hits keyed by detector name."""
        hits: dict[str, MatchResult] = {}
        for name, cfg in detectors.items():
            res = self.match_template(
                img,
                name=cfg.get("template", name),
                threshold=float(cfg.get("threshold", 0.85)),
                roi=cfg.get("roi"),
                scales=cfg.get("scales", scales),
                grayscale=bool(cfg.get("grayscale", False)),
            )
            if res is not None:
                hits[name] = MatchResult(
                    name=name,
                    score=res.score,
                    x=res.x,
                    y=res.y,
                    left=res.left,
                    top=res.top,
                    width=res.width,
                    height=res.height,
                )
        return hits
