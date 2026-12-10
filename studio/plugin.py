"""Game plugin contract: business rules, macros, and game-specific config keys."""

from __future__ import annotations

import importlib
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable

from studio.models import PlannedAction


@dataclass
class RuleContext:
    cfg: dict[str, Any]
    rule: dict[str, Any]
    conditions: Any
    hits: dict[str, Any]
    clock: Any
    state: Any
    engine: Any


@dataclass
class ActionContext:
    cdp: Any
    action: PlannedAction
    cfg: dict[str, Any]
    vision: Any
    conditions: Any
    safety: Any
    clock: Any
    engine: Any
    shot_dir: Path | None

    def reset_state(self) -> None:
        self.engine.last_state = None
        self.engine.same_state_ticks = 0


RuleHandler = Callable[[RuleContext], "PlannedAction | None"]
ActionHandler = Callable[[ActionContext], "int | None"]


class GamePlugin:
    """Default no-op plugin; game packs override only what they need."""

    name = "generic"

    def create_state(self) -> Any:
        return None

    def config_rule_keys(self) -> tuple[str, ...]:
        """Config keys holding plugin-owned rules whose condition references must exist."""
        return ()

    def transition_flag(self) -> str:
        return "transition_frame"

    def idle_states(self) -> frozenset[str]:
        """States counted against the global idle budget."""
        return frozenset()

    def stop_url_markers(self) -> tuple[str, ...]:
        """URL substrings that stop the run for manual authentication."""
        return ("login", "captcha")

    def default_url_contains(self) -> str | None:
        return None

    def lab_legacy_name(self) -> str:
        return "原有工作区"

    def before_state_rule(self, ctx: RuleContext) -> PlannedAction | None:
        return None

    def rule_handler(self, action: str) -> RuleHandler | None:
        return None

    def action_handler(self, kind: str) -> ActionHandler | None:
        return None

    def apply_layout(self, cfg: dict[str, Any], transform: Any) -> None:
        return None

    def apply_calibration(self, cfg: dict[str, Any], transform: Any) -> None:
        return None

    def observe_action(self, action: PlannedAction, engine: Any) -> None:
        return None


def load_plugin(spec: str | None) -> GamePlugin | None:
    if spec is None:
        return None
    path = Path(spec)
    if path.suffix == ".py" or path.is_file():
        directory = str(path.resolve().parent)
        if directory not in sys.path:
            sys.path.insert(0, directory)
        module = importlib.import_module(path.stem)
    else:
        module = importlib.import_module(spec)
    plugin = getattr(module, "PLUGIN", None)
    if not isinstance(plugin, GamePlugin):
        raise ValueError(f"Plugin module {spec!r} must expose a GamePlugin instance named PLUGIN")
    return plugin
