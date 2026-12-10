"""Evaluate configured condition nodes into an engine-facing snapshot."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Iterable

import numpy as np

from studio.vision import MatchResult, ScreenVision


@dataclass(frozen=True)
class ConditionSnapshot:
    matches: dict[str, MatchResult] = field(default_factory=dict)
    flags: dict[str, bool] = field(default_factory=dict)

    def is_true(self, name: str) -> bool:
        return name in self.matches or bool(self.flags.get(name, False))


class ConditionEvaluator:
    def __init__(self, cfg: dict[str, Any], vision: ScreenVision) -> None:
        self.cfg = cfg
        self.vision = vision
        self.nodes = cfg.get("condition_nodes", {})

    def evaluate(
        self,
        img: np.ndarray,
        names: Iterable[str] | None = None,
    ) -> ConditionSnapshot:
        selected = list(names) if names is not None else list(self.nodes)
        matches: dict[str, MatchResult] = {}
        flags: dict[str, bool] = {}

        for name in selected:
            node = self.nodes.get(name)
            if not isinstance(node, dict) or not bool(node.get("enabled", True)):
                continue
            node_type = node.get("type", "template_match")
            if node_type == "template_match":
                match = self.match(img, name)
                if match is not None:
                    matches[name] = match
            elif node_type == "white_badge":
                roi = node.get("roi")
                if roi is not None:
                    flags[name] = self.vision.has_white_badge(
                        img,
                        [int(value) for value in roi],
                        min_ratio=float(node.get("min_ratio", 0.15)),
                    )
            elif node_type == "transition":
                flags[name] = self.vision.is_transition_frame(img)
            else:
                raise ValueError(f"Unsupported condition node type: {node_type}")

        return ConditionSnapshot(matches=matches, flags=flags)

    def match(self, img: np.ndarray, name: str) -> MatchResult | None:
        node = self.nodes.get(name)
        if not isinstance(node, dict) or not bool(node.get("enabled", True)):
            return None
        if node.get("type", "template_match") != "template_match":
            raise ValueError(f"Condition '{name}' is not a template_match node")
        return self.vision.match_template(
            img,
            name=str(node.get("template", name)).removesuffix(".png"),
            threshold=float(node.get("threshold", 0.85)),
            roi=node.get("roi"),
            scales=node.get("scales", self.cfg.get("template_scales")),
            grayscale=bool(node.get("grayscale", False)),
        )
