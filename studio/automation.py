"""Resolve declarative match-to-input nodes without image or CDP dependencies."""

from __future__ import annotations

from typing import Any

from studio.conditions import ConditionSnapshot
from studio.models import InputAction, PlannedAction
from studio.vision import MatchResult


class AutomationResolver:
    def __init__(self, cfg: dict[str, Any]) -> None:
        self.cfg = cfg

    @staticmethod
    def _fired(node: dict[str, Any], conditions: ConditionSnapshot) -> bool:
        if "condition" in node:
            return conditions.is_true(str(node["condition"]))
        if "when_all" in node:
            return all(conditions.is_true(name) for name in node["when_all"])
        return any(conditions.is_true(name) for name in node.get("when_any", []))

    @staticmethod
    def _match(node: dict[str, Any], conditions: ConditionSnapshot) -> MatchResult | None:
        if "condition" in node:
            return conditions.matches.get(str(node["condition"]))
        for name in node.get("when_all", node.get("when_any", [])):
            match = conditions.matches.get(name)
            if match is not None:
                return match
        return None

    def resolve(self, conditions: ConditionSnapshot) -> PlannedAction | None:
        for node in self.cfg.get("automation_nodes", []):
            if not isinstance(node, dict) or not bool(node.get("enabled", True)):
                continue
            if not self._fired(node, conditions):
                continue
            match = self._match(node, conditions)
            inputs: list[InputAction] = []
            for item in node.get("input_nodes", []):
                if not isinstance(item, dict) or not bool(item.get("enabled", True)):
                    continue
                kind = str(item.get("action", "click"))
                action = InputAction(
                    kind=kind,
                    wait_sec=float(item.get("wait_sec", 1.0 if kind == "wait" else 1.5)),
                )
                if kind in ("click", "drag"):
                    position = str(item.get("position", "match"))
                    if position == "match":
                        if match is None:
                            raise ValueError(f"Automation node '{node.get('name')}' requires a template match")
                        action.x, action.y = match.x, match.y
                    elif position == "fixed":
                        action.x = int(item["x"])
                        action.y = int(item["y"])
                    else:
                        raise ValueError(f"Unsupported input position: {position}")
                if kind == "drag":
                    if str(item.get("end_position", "fixed")) != "fixed":
                        raise ValueError("Drag endpoints currently require fixed coordinates")
                    action.x2 = int(item["x2"])
                    action.y2 = int(item["y2"])
                if kind not in ("click", "drag", "wait"):
                    raise ValueError(f"Unsupported simulated input: {kind}")
                inputs.append(action)
            if not inputs:
                continue
            return PlannedAction(
                kind="sequence",
                state=str(node.get("state") or f"MATCH:{node.get('name', 'unnamed')}"),
                reason=f"Matched automation node {node.get('name', 'unnamed')}",
                wait_sec=inputs[-1].wait_sec,
                inputs=inputs,
            )
        return None
