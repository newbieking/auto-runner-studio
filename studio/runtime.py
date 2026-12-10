"""Runtime orchestration and public facade for the automation platform."""

from __future__ import annotations

import json
from itertools import count
from pathlib import Path
from typing import Any

import cv2
import numpy as np

from studio.clock import Clock, RealClock
from studio.conditions import ConditionEvaluator
from studio.contract import compile_document, migrate_config
from studio.coordinates import CoordinateTransformer
from studio.engine import DecisionEngine
from studio.models import PlannedAction
from studio.platforms import PlatformSession, create_session
from studio.plugin import ActionContext, GamePlugin
from studio.safety import ClickSafety
from studio.vision import MatchResult, ScreenVision


class AutoRunner:
    def __init__(
        self,
        config_path: Path,
        template_dir: Path,
        *,
        clock: Clock | None = None,
        plugin: GamePlugin | None = None,
    ) -> None:
        self.clock = clock if clock is not None else RealClock()
        self.plugin = plugin
        rule_keys = plugin.config_rule_keys() if plugin is not None else ()
        self.document = migrate_config(
            json.loads(Path(config_path).read_text(encoding="utf-8")), rule_keys=rule_keys
        )
        self.cfg: dict[str, Any] = compile_document(self.document, rule_keys=rule_keys)
        self._calibrated = False
        self.vision = ScreenVision(template_dir)
        self.coordinates = CoordinateTransformer(self.cfg, plugin)
        self.safety = ClickSafety(self.cfg.get("safety_blacklist_regions", []))
        self.conditions = ConditionEvaluator(self.cfg, self.vision)
        self.engine = DecisionEngine(self.cfg, clock=self.clock, plugin=plugin)

    def _apply_layout_transform(self) -> None:
        self.coordinates.apply_layout_transform()

    def _apply_calibration(self) -> None:
        self.coordinates.apply_calibration()

    def is_blacklisted(self, x: int, y: int, state: str | None = None) -> str | None:
        return self.safety.blacklist_reason(x, y, state)

    def evaluate_frame(self, img: np.ndarray) -> tuple[PlannedAction, dict[str, MatchResult]]:
        snapshot = self.conditions.evaluate(img)
        return self.engine.evaluate_frame(snapshot)

    def _match_live(self, img: np.ndarray, detector: str) -> MatchResult | None:
        return self.conditions.match(img, detector)

    def _execute_sequence(self, session: PlatformSession, action: PlannedAction) -> bool:
        for item in action.inputs:
            if item.kind == "click":
                if item.x is None or item.y is None:
                    return False
                if self.is_blacklisted(item.x, item.y, action.state):
                    return False
            elif item.kind == "drag":
                if any(value is None for value in (item.x, item.y, item.x2, item.y2)):
                    return False
        for item in action.inputs:
            if item.kind == "click":
                session.click(int(item.x), int(item.y))
            elif item.kind == "drag":
                session.drag(int(item.x), int(item.y), int(item.x2), int(item.y2))
            self.clock.sleep(float(item.wait_sec))
        return True

    def run_dry(self, path: Path) -> int:
        files = sorted(path.glob("*.png")) if path.is_dir() else [path]
        if not files:
            print(f"No PNG files found in {path}")
            return 1

        print(
            f"Loaded {len(self.vision.loaded_templates)} templates: "
            f"{', '.join(self.vision.loaded_templates)}"
        )
        for file_path in files:
            img = cv2.imread(str(file_path), cv2.IMREAD_COLOR)
            if img is None:
                print(f"[SKIP] {file_path.name}: failed to read")
                continue
            action, hits = self.evaluate_frame(img)
            hit_text = ", ".join(f"{key}={value.score:.2f}" for key, value in hits.items()) or "none"
            coordinate = f"({action.x},{action.y})" if action.x is not None else "-"
            print(
                f"{file_path.name:32s} | {action.state:24s} | {action.kind:5s} "
                f"{coordinate:11s} | hits=[{hit_text}]"
            )
        return 0

    def run_live(
        self,
        port: int,
        max_steps: int,
        debug_dir: Path,
        shot_dir: Path | None = None,
        session: PlatformSession | None = None,
        *,
        url_contains: str | None = None,
    ) -> int:
        if session is None:
            default_filter = self.plugin.default_url_contains() if self.plugin is not None else None
            session = create_session(
                self.document["platform"],
                port=port,
                url_contains=url_contains or default_filter,
            )
        if session.platform != self.document["platform"]:
            raise ValueError(
                f"Session platform {session.platform} does not match contract platform {self.document['platform']}"
            )
        target = session.connect()
        print(f"Connected to {session.platform} page: {target.get('title')} ({target.get('url')})")

        expected = self.cfg.get("expected_viewport", {})
        expected_width = expected.get("width", 1264)
        expected_height = expected.get("height", 765)
        session.set_viewport(expected_width, expected_height)
        if not self._calibrated:
            self._apply_layout_transform()
            self._apply_calibration()
            self._calibrated = True

        stop_markers = self.plugin.stop_url_markers() if self.plugin is not None else ("login", "captcha")
        idle_states = self.plugin.idle_states() if self.plugin is not None else frozenset()
        steps = count(1) if max_steps == 0 else range(1, max_steps + 1)
        try:
            for step in steps:
                url = session.get_page_url().lower()
                if any(marker in url for marker in stop_markers):
                    print(f"[STOP] Auth/CAPTCHA page detected ({url}). Complete it manually in the target application.")
                    return 2

                img = session.capture_screenshot()
                height, width = img.shape[:2]
                if step == 1 and (width != expected_width or height != expected_height):
                    print(
                        f"[WARN] Viewport is {width}x{height}, expected "
                        f"{expected_width}x{expected_height}. Coordinates may drift."
                    )

                action, _ = self.evaluate_frame(img)

                if self.plugin is not None:
                    self.plugin.observe_action(action, self.engine)

                if shot_dir is not None and (
                    step == 1 or action.state != self.engine.last_state or action.kind == "stop"
                ):
                    safe_state = action.state.replace(":", "_")
                    output = shot_dir / f"{step:03d}_{safe_state}.png"
                    output.parent.mkdir(parents=True, exist_ok=True)
                    cv2.imwrite(str(output), img)
                    print(f"[SHOT] {output}")

                if action.state == self.engine.last_state:
                    self.engine.same_state_ticks += 1
                else:
                    self.engine.same_state_ticks = 0
                self.engine.last_state = action.state

                limits = self.cfg.get("policies", {}).get("max_same_state_ticks", {})
                limit = int(limits.get(action.state, limits.get("DEFAULT", 8)))
                if self.engine.same_state_ticks > limit:
                    output = debug_dir / f"stuck_{action.state}_{int(self.clock.time())}.png"
                    output.parent.mkdir(parents=True, exist_ok=True)
                    cv2.imwrite(str(output), img)
                    print(f"[STOP] Watchdog triggered in state {action.state}. Saved {output}")
                    return 3

                if action.state in idle_states:
                    self.engine.idle_ticks += 1
                else:
                    self.engine.idle_ticks = 0
                idle_limit = int(
                    self.cfg.get("policies", {}).get("max_battle_idle_steps", 200)
                )
                if self.engine.idle_ticks > idle_limit:
                    output = debug_dir / f"stuck_idle_{int(self.clock.time())}.png"
                    output.parent.mkdir(parents=True, exist_ok=True)
                    cv2.imwrite(str(output), img)
                    print(
                        f"[STOP] Global idle budget exceeded ({self.engine.idle_ticks} steps). "
                        f"Saved {output}"
                    )
                    return 3

                debug_dir.mkdir(parents=True, exist_ok=True)
                with open(debug_dir / "events.jsonl", "a", encoding="utf-8") as handle:
                    handle.write(
                        json.dumps(
                            {
                                "step": step,
                                "state": action.state,
                                "action": action.kind,
                                "reason": action.reason,
                                "x": action.x,
                                "y": action.y,
                            }
                        )
                        + "\n"
                    )

                print(
                    f"[Step {step:03d}] state={action.state} "
                    f"action={action.kind} reason={action.reason}"
                )

                if action.kind == "stop":
                    return 0

                if action.kind == "sequence":
                    if not self._execute_sequence(session, action):
                        print("[STOP] Refused automated input sequence after safety validation")
                        return 4
                    continue

                handler = self.plugin.action_handler(action.kind) if self.plugin is not None else None
                if handler is not None:
                    code = handler(
                        ActionContext(
                            session=session,
                            action=action,
                            cfg=self.cfg,
                            vision=self.vision,
                            conditions=self.conditions,
                            safety=self.safety,
                            clock=self.clock,
                            engine=self.engine,
                            shot_dir=shot_dir,
                        )
                    )
                    if code is not None:
                        return code
                    continue

                if action.kind == "click":
                    assert action.x is not None and action.y is not None
                    blocked = self.is_blacklisted(action.x, action.y, action.state)
                    if blocked:
                        print(
                            "[STOP] Refused click inside blacklisted region "
                            f"'{blocked}' at ({action.x}, {action.y})"
                        )
                        return 4
                    session.click(action.x, action.y)
                elif action.kind != "wait":
                    raise ValueError(f"Unhandled action kind: {action.kind}")

                self.clock.sleep(action.wait_sec)
        finally:
            session.close()

        print(f"[DONE] Reached max_steps={max_steps}")
        return 0
