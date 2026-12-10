"""Shared value objects for the platform core."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass
class InputAction:
    kind: str
    x: int | None = None
    y: int | None = None
    x2: int | None = None
    y2: int | None = None
    wait_sec: float = 1.5


@dataclass
class PlannedAction:
    kind: str
    state: str
    reason: str
    x: int | None = None
    y: int | None = None
    x2: int | None = None
    y2: int | None = None
    wait_sec: float = 1.5
    inputs: list[InputAction] = field(default_factory=list)


class MacroSafetyError(RuntimeError):
    """Raised when a scripted click would violate the safety blacklist."""
