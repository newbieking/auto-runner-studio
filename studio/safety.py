"""State-scoped click blacklist evaluation."""

from __future__ import annotations

from typing import Any


class ClickSafety:
    def __init__(self, regions: list[dict[str, Any]]) -> None:
        self._regions = regions

    def blacklist_reason(self, x: int, y: int, state: str | None = None) -> str | None:
        for region in self._regions:
            only_states = region.get("only_states")
            if only_states and state not in only_states:
                continue
            x1, y1, x2, y2 = region["roi"]
            if x1 <= x <= x2 and y1 <= y <= y2:
                return str(region.get("name", "blacklisted_region"))
        return None
