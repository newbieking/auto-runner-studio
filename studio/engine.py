"""Frame-to-action decision engine: interrupts, plugin rules, declarative nodes."""

from __future__ import annotations

from typing import Any

from studio.automation import AutomationResolver
from studio.clock import Clock, RealClock
from studio.conditions import ConditionSnapshot
from studio.models import PlannedAction
from studio.plugin import GamePlugin, RuleContext


class DecisionEngine:
    def __init__(
        self, cfg: dict[str, Any], *, clock: Clock | None = None, plugin: GamePlugin | None = None
    ) -> None:
        self.cfg = cfg
        self.clock = clock if clock is not None else RealClock()
        self.plugin = plugin
        self.automation = AutomationResolver(cfg)
        self.state = plugin.create_state() if plugin is not None else None
        self.transition_flag = plugin.transition_flag() if plugin is not None else "transition_frame"
        self.last_state: str | None = None
        self.same_state_ticks = 0
        self.idle_ticks = 0
        self.interrupt_counts: dict[str, int] = {}

    @staticmethod
    def _rule_fired(rule: dict[str, Any], conditions: ConditionSnapshot) -> bool:
        if "when_all" in rule:
            return all(conditions.is_true(key) for key in rule["when_all"])
        return any(conditions.is_true(key) for key in rule.get("when_any", []))

    def _context(self, rule: dict[str, Any], conditions: ConditionSnapshot) -> RuleContext:
        return RuleContext(
            cfg=self.cfg,
            rule=rule,
            conditions=conditions,
            hits=conditions.matches,
            clock=self.clock,
            state=self.state,
            engine=self,
        )

    def _handler(self, action: str):
        return self.plugin.rule_handler(action) if self.plugin is not None else None

    def evaluate_frame(
        self, conditions: ConditionSnapshot
    ) -> tuple[PlannedAction, dict[str, Any]]:
        if conditions.flags.get(self.transition_flag, False):
            return PlannedAction(
                kind="wait",
                state="TRANSITION",
                reason="Loading/transition frame",
                wait_sec=0.8,
            ), conditions.matches

        hits = conditions.matches

        for rule in self.cfg.get("global_interrupts", []):
            if not self._rule_fired(rule, conditions):
                continue

            rule_name = rule["name"]
            count = self.interrupt_counts.get(rule_name, 0) + 1
            self.interrupt_counts[rule_name] = count
            if count > int(rule.get("max_repeats", 3)):
                return PlannedAction(
                    kind="stop",
                    state=f"INTERRUPT:{rule_name}",
                    reason=f"Interrupt '{rule_name}' exceeded max_repeats",
                ), hits

            action_type = rule["action"]
            handler = self._handler(action_type)
            if handler is not None:
                result = handler(self._context(rule, conditions))
                if result is not None:
                    return result, hits
                continue

            if action_type == "click_match":
                match = hits.get(rule["target"])
                if match is None:
                    for key in rule.get("when_any", []):
                        if key in hits:
                            match = hits[key]
                            break
                if match is None:
                    continue
                return PlannedAction(
                    kind="click",
                    state=f"INTERRUPT:{rule_name}",
                    reason=f"Handle global interrupt {rule_name}",
                    x=match.x,
                    y=match.y,
                    wait_sec=float(rule.get("wait_sec", 1.5)),
                ), hits

            raise ValueError(f"No handler for interrupt action: {action_type}")

        self.interrupt_counts.clear()

        for rule in self.cfg.get("state_rules", []):
            if not self._rule_fired(rule, conditions):
                continue

            context = self._context(rule, conditions)
            if self.plugin is not None:
                override = self.plugin.before_state_rule(context)
                if override is not None:
                    return override, hits

            action_type = rule["action"]
            handler = self._handler(action_type)
            if handler is not None:
                result = handler(context)
                if result is not None:
                    return result, hits
                continue

            if action_type == "click_match":
                state = rule["state"]
                match = hits[rule["target"]]
                return PlannedAction(
                    kind="click",
                    state=state,
                    reason=f"Matched state {state}; clicking {rule['target']}",
                    x=match.x,
                    y=match.y,
                    wait_sec=float(rule.get("wait_sec", 2.0)),
                ), hits

            raise ValueError(f"No handler for state rule action: {action_type}")

        automated = self.automation.resolve(conditions)
        if automated is not None:
            return automated, hits

        return PlannedAction(
            kind="wait",
            state="UNKNOWN",
            reason="No configured condition matched (cutscene/animation or unmapped screen)",
            wait_sec=2.0,
        ), hits
