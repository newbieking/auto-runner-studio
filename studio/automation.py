"""Resolve declarative match-to-input nodes without image or CDP dependencies."""

from __future__ import annotations

from typing import Any

from studio.conditions import ConditionSnapshot
from studio.input_types import SOURCE_ALL, input_type
from studio.models import InputAction, PlannedAction
from studio.vision import MatchResult, match_anchor_point


class AutomationResolver:
    def __init__(self, cfg: dict[str, Any]) -> None:
        self.cfg = cfg

    @staticmethod
    def _names(node: dict[str, Any]) -> list[str]:
        if "condition" in node:
            return [str(node["condition"])]
        return [str(name) for name in node.get("when_all", node.get("when_any", []))]

    @staticmethod
    def _fired(node: dict[str, Any], conditions: ConditionSnapshot) -> bool:
        if "condition" in node:
            return conditions.is_true(str(node["condition"]))
        if "when_all" in node:
            return all(conditions.is_true(name) for name in node["when_all"])
        return any(conditions.is_true(name) for name in node.get("when_any", []))

    def _source_matches(
        self,
        node: dict[str, Any],
        conditions: ConditionSnapshot,
        source: str,
        *,
        all_matches: bool = False,
    ) -> list[tuple[str, MatchResult]]:
        names = self._names(node)
        if all_matches:
            return [(name, conditions.matches[name]) for name in names if name in conditions.matches]
        if source:
            match = conditions.matches.get(source)
            if match is not None:
                return [(source, match)]
        for name in names:
            match = conditions.matches.get(name)
            if match is not None:
                return [(name, match)]
        raise ValueError(f"Automation node '{node.get('name')}' requires a template match")

    @staticmethod
    def _point(
        match: MatchResult, anchor: str, offset_x: int, offset_y: int
    ) -> tuple[int, int]:
        return match_anchor_point(match, anchor, offset_x, offset_y)

    def resolve(self, conditions: ConditionSnapshot) -> PlannedAction | None:
        for node in self.cfg.get("automation_nodes", []):
            if not isinstance(node, dict) or not bool(node.get("enabled", True)):
                continue
            if not self._fired(node, conditions):
                continue
            inputs: list[InputAction] = []
            for item in node.get("input_nodes", []):
                if not isinstance(item, dict) or not bool(item.get("enabled", True)):
                    continue
                descriptor = input_type(str(item.get("type", "")))
                if descriptor is None:
                    raise ValueError(f"Unsupported input type: {item.get('type')}")
                kind = descriptor.action
                wait_sec = float(item.get("wait_sec", 1.0 if kind == "wait" else 1.5))
                if kind == "wait":
                    inputs.append(InputAction(kind="wait", wait_sec=wait_sec))
                    continue
                if kind not in ("click", "drag"):
                    raise ValueError(f"Unsupported simulated input: {kind}")

                position = str(item.get("position", "match"))
                if position == "fixed":
                    starts = [(int(item["x"]), int(item["y"]))]
                elif position == "match":
                    source = str(item.get("source", ""))
                    if source == SOURCE_ALL and kind != "click":
                        raise ValueError("All-match source is only supported for click inputs")
                    if kind == "click" and source == SOURCE_ALL:
                        matches = self._source_matches(
                            node, conditions, source, all_matches=True
                        )
                        if not matches:
                            continue
                        starts = [
                            self._point(
                                match,
                                str(item.get("anchor", "center")),
                                int(item.get("offset_x", 0)),
                                int(item.get("offset_y", 0)),
                            )
                            for _, match in matches
                        ]
                    else:
                        match = self._source_matches(node, conditions, source)[0][1]
                        starts = [
                            self._point(
                                match,
                                str(item.get("anchor", "center")),
                                int(item.get("offset_x", 0)),
                                int(item.get("offset_y", 0)),
                            )
                        ]
                else:
                    raise ValueError(f"Unsupported input position: {position}")

                if kind == "drag":
                    if len(starts) != 1:
                        raise ValueError("Drag start must resolve to one position")
                    end_position = str(item.get("end_position", "fixed"))
                    if end_position == "fixed":
                        end = (int(item["x2"]), int(item["y2"]))
                    elif end_position == "match":
                        end_source = str(item.get("end_source", ""))
                        if end_source == SOURCE_ALL:
                            raise ValueError(
                                "All-match source is only supported for click inputs"
                            )
                        match = self._source_matches(node, conditions, end_source)[0][1]
                        end = self._point(
                            match,
                            str(item.get("end_anchor", "center")),
                            int(item.get("end_offset_x", 0)),
                            int(item.get("end_offset_y", 0)),
                        )
                    else:
                        raise ValueError(f"Unsupported input end position: {end_position}")
                    inputs.append(
                        InputAction(
                            kind="drag",
                            x=starts[0][0],
                            y=starts[0][1],
                            x2=end[0],
                            y2=end[1],
                            wait_sec=wait_sec,
                        )
                    )
                else:
                    inputs.extend(
                        InputAction(kind="click", x=x, y=y, wait_sec=wait_sec)
                        for x, y in starts
                    )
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
