"""Evaluate configured condition nodes into an engine-facing snapshot."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Iterable

import numpy as np

from studio.node_types import EvalContext, Evaluation, VisionTemplateSource, node_type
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
        self.templates = VisionTemplateSource(vision)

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
            descriptor = self._descriptor(node)
            evaluation = self.evaluate_node(img, node)
            if evaluation.match is not None:
                matches[name] = evaluation.match
            elif not descriptor.provides_match_position:
                flags[name] = evaluation.matched

        return ConditionSnapshot(matches=matches, flags=flags)

    def match(self, img: np.ndarray, name: str) -> MatchResult | None:
        node = self.nodes.get(name)
        if not isinstance(node, dict) or not bool(node.get("enabled", True)):
            return None
        descriptor = self._descriptor(node)
        if not descriptor.provides_match_position:
            raise ValueError(f"Condition '{name}' does not provide a match position")
        return self.evaluate_node(img, node).match

    def evaluate_node(self, img: np.ndarray, node: dict[str, Any]) -> Evaluation:
        descriptor = self._descriptor(node)
        return descriptor.evaluate(
            EvalContext(
                image=img,
                condition=node,
                templates=self.templates,
                default_scales=self._default_scales(),
            )
        )

    def _descriptor(self, node: dict[str, Any]):
        kind = str(node.get("type", "template_match"))
        descriptor = node_type(kind)
        if descriptor is None:
            raise ValueError(f"Unsupported condition node type: {kind}")
        return descriptor

    def _default_scales(self) -> tuple[float, ...] | None:
        scales = self.cfg.get("template_scales")
        return tuple(float(scale) for scale in scales) if scales else None
