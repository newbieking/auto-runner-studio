"""Coordinate-space transforms for condition nodes, scripted inputs, and plugin keys."""

from __future__ import annotations

from typing import Any


class Transform:
    """Affine map for one transform stage; ROIs are clamped only for layout."""

    def __init__(
        self, scale: float, dx: float, dy: float, *, width: int, height: int, clamp: bool
    ) -> None:
        self.scale = scale
        self.dx = dx
        self.dy = dy
        self.width = width
        self.height = height
        self.clamp = clamp

    def x(self, value: float) -> int:
        return int(round(self.dx + self.scale * value))

    def y(self, value: float) -> int:
        return int(round(self.dy + self.scale * value))

    def point(self, point: list[int]) -> list[int]:
        return [self.x(point[0]), self.y(point[1])]

    def roi(self, roi: list[int]) -> list[int]:
        if not self.clamp:
            return [self.x(roi[0]), self.y(roi[1]), self.x(roi[2]), self.y(roi[3])]
        return [
            max(0, self.x(roi[0])),
            max(0, self.y(roi[1])),
            min(self.width, self.x(roi[2])),
            min(self.height, self.y(roi[3])),
        ]


class CoordinateTransformer:
    def __init__(self, cfg: dict[str, Any], plugin: Any = None) -> None:
        self.cfg = cfg
        self.plugin = plugin
        self._cal: tuple[float, float, float] = (1.0, 0.0, 0.0)
        layout = cfg.get("layout_transform") or {}
        self._layout = (
            float(layout.get("scale", 1.0)),
            float(layout.get("dx", 0.0)),
            float(layout.get("dy", 0.0)),
        )
        self._layout_applied = False
        viewport = cfg.get("expected_viewport") or {}
        self._viewport = (int(viewport.get("width", 1264)), int(viewport.get("height", 765)))

    def map_ref_point(self, point: list[int]) -> tuple[int, int]:
        scale, dx, dy = self._cal
        return int(round(dx + scale * point[0])), int(round(dy + scale * point[1]))

    @staticmethod
    def detector_space(detector: dict[str, Any]) -> str:
        space = detector.get("space")
        if space:
            return str(space)
        return "layout" if detector.get("frame") == "live" else "ref"

    def _transform_inputs(self, transform: Transform, default_space: str, space: str) -> None:
        for node in self.cfg.get("automation_nodes", []):
            for item in node.get("input_nodes", []):
                if item.get("space", default_space) != space:
                    continue
                if item.get("position", "match") == "fixed":
                    for key in ("x", "y"):
                        if key in item:
                            item[key] = transform.x(item[key]) if key == "x" else transform.y(item[key])
                if item.get("end_position", "fixed") == "fixed":
                    for key in ("x2", "y2"):
                        if key in item:
                            item[key] = transform.x(item[key]) if key == "x2" else transform.y(item[key])

    def apply_layout_transform(self) -> None:
        scale, dx, dy = self._layout
        if self._layout_applied or (scale == 1.0 and dx == 0.0 and dy == 0.0):
            self._layout_applied = True
            return

        transform = Transform(scale, dx, dy, width=self._viewport[0], height=self._viewport[1], clamp=True)

        for detector in self.cfg.get("condition_nodes", {}).values():
            if self.detector_space(detector) != "layout":
                continue
            if detector.get("roi"):
                detector["roi"] = transform.roi(detector["roi"])
            detector["scales"] = [
                round(float(value) * scale, 3)
                for value in detector.get("scales", [1.0])
            ]

        self._transform_inputs(transform, "layout", "layout")

        if self.plugin is not None:
            self.plugin.apply_layout(self.cfg, transform)

        self._layout_applied = True
        print(f"[LAYOUT] transform applied: scale={scale} dx={dx} dy={dy}")

    def apply_calibration(self) -> None:
        calibration = self.cfg.get("calibration", {})
        layout_scale, layout_dx, layout_dy = self._layout
        scale = layout_scale * float(calibration.get("scale", 1.0))
        dx = layout_dx + layout_scale * float(calibration.get("dx", 0.0))
        dy = layout_dy + layout_scale * float(calibration.get("dy", 0.0))
        self._cal = (scale, dx, dy)
        if scale == 1.0 and dx == 0.0 and dy == 0.0:
            return

        transform = Transform(scale, dx, dy, width=self._viewport[0], height=self._viewport[1], clamp=False)

        for detector in self.cfg.get("condition_nodes", {}).values():
            if self.detector_space(detector) != "ref":
                continue
            roi = detector.get("roi")
            if roi:
                detector["roi"] = transform.roi(roi)

        self._transform_inputs(transform, "ref", "ref")

        if self.plugin is not None:
            self.plugin.apply_calibration(self.cfg, transform)
