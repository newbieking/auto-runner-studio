"""Platform behaviour: plugin dispatch, coordinate hooks, CDP selection, runtime actions."""

from __future__ import annotations

import io
import json
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import numpy as np  # noqa: E402

from studio.cdp import CDPClient  # noqa: E402
from studio.conditions import ConditionSnapshot  # noqa: E402
from studio.coordinates import CoordinateTransformer  # noqa: E402
from studio.engine import DecisionEngine  # noqa: E402
from studio.models import InputAction, PlannedAction  # noqa: E402
from studio.platforms import CDPSession, create_session, platform_available  # noqa: E402
from studio.plugin import ActionContext, GamePlugin, RuleContext, load_plugin  # noqa: E402
from studio.runtime import AutoRunner  # noqa: E402
from studio.vision import MatchResult  # noqa: E402


class FakeClock:
    def __init__(self):
        self.now = 0.0
        self.wall = 1_700_000_000.0
        self.sleeps = []

    def monotonic(self):
        return self.now

    def time(self):
        return self.wall

    def sleep(self, seconds):
        self.sleeps.append(seconds)
        self.now += seconds
        self.wall += seconds


class FakeCDP:
    platform = "cdp"

    def __init__(self, frames, url="https://game.invalid/play/"):
        self.frames = list(frames)
        self.url = url
        self.i = 0
        self.events = []
        self.closed = False
        self.viewport = None

    def connect(self):
        return {"title": "fake", "url": self.url}

    def close(self):
        self.closed = True

    def call(self, method, params=None):
        return {}

    def set_viewport(self, width, height):
        self.viewport = (width, height)

    def get_page_url(self):
        return self.url

    def capture_screenshot(self, save_path=None):
        img = self.frames[min(self.i, len(self.frames) - 1)]
        self.i += 1
        return img

    def click(self, x, y, hold_ms=80):
        self.events.append(("click", int(x), int(y)))

    def drag(self, x1, y1, x2, y2, steps=16, step_ms=30):
        self.events.append(("drag", int(x1), int(y1), int(x2), int(y2)))


def frame():
    return np.zeros((765, 1264, 3), dtype=np.uint8)


def snap(*names, **flags):
    return ConditionSnapshot(
        matches={
            name: MatchResult(name=name, score=0.99, x=100 + index, y=200 + index)
            for index, name in enumerate(names)
        },
        flags=flags,
    )


def write_config(directory, **overrides):
    config = {
        "expected_viewport": {"width": 1264, "height": 765},
        "condition_nodes": {"button": {"template": "button", "threshold": 0.8}},
        "automation_nodes": [],
        "policies": {"max_same_state_ticks": {"DEFAULT": 8}, "max_battle_idle_steps": 200},
    }
    config.update(overrides)
    path = Path(directory) / "config.json"
    path.write_text(json.dumps(config), encoding="utf-8")
    return path


def make_runner(directory, *, plugin=None, **overrides):
    path = write_config(directory, **overrides)
    with patch("studio.runtime.ScreenVision"):
        return AutoRunner(path, Path(directory) / "templates", clock=FakeClock(), plugin=plugin)


class PluginLoading(unittest.TestCase):
    def test_none_spec_returns_no_plugin(self):
        self.assertIsNone(load_plugin(None))

    def test_file_and_dotted_module_specs_expose_plugin_instance(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / "sample_plugin.py").write_text(
                "from studio.plugin import GamePlugin\nPLUGIN = GamePlugin()\n", encoding="utf-8"
            )
            package = root / "sample_pkg"
            package.mkdir()
            (package / "__init__.py").write_text("", encoding="utf-8")
            (package / "mod.py").write_text(
                "from studio.plugin import GamePlugin\nPLUGIN = GamePlugin()\n", encoding="utf-8"
            )
            self.assertIsInstance(load_plugin(str(root / "sample_plugin.py")), GamePlugin)
            sys.path.insert(0, str(root))
            self.addCleanup(sys.path.remove, str(root))
            self.assertIsInstance(load_plugin("sample_pkg.mod"), GamePlugin)

    def test_modules_without_a_game_plugin_instance_are_rejected(self):
        with self.assertRaisesRegex(ValueError, "must expose a GamePlugin instance"):
            load_plugin("studio.plugin")
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "broken.py"
            path.write_text("PLUGIN = object()\n", encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "must expose a GamePlugin instance"):
                load_plugin(str(path))


class EngineDispatch(unittest.TestCase):
    def test_plugin_rule_handler_takes_priority_over_generic_click_match(self):
        class Plugin(GamePlugin):
            def rule_handler(self, action):
                if action == "custom":
                    return lambda ctx: PlannedAction(kind="stop", state=ctx.rule["state"], reason="plugin")
                return None

        cfg = {"state_rules": [{"state": "S", "when_all": ["a"], "action": "custom", "target": "a"}]}
        action, _ = DecisionEngine(cfg, clock=FakeClock(), plugin=Plugin()).evaluate_frame(snap("a"))
        self.assertEqual((action.kind, action.state, action.reason), ("stop", "S", "plugin"))

    def test_plugin_handler_returning_none_skips_the_rule_instead_of_clicking(self):
        class Plugin(GamePlugin):
            def rule_handler(self, action):
                return lambda ctx: None

        cfg = {"state_rules": [{"state": "S", "when_all": ["a"], "action": "click_match", "target": "a"}]}
        action, _ = DecisionEngine(cfg, clock=FakeClock(), plugin=Plugin()).evaluate_frame(snap("a"))
        self.assertEqual((action.kind, action.state), ("wait", "UNKNOWN"))

    def test_actions_the_plugin_does_not_claim_use_generic_click_match(self):
        class Plugin(GamePlugin):
            def rule_handler(self, action):
                return None

        cfg = {"state_rules": [{"state": "S", "when_all": ["a"], "action": "click_match",
                                "target": "a", "wait_sec": 3.0}]}
        action, _ = DecisionEngine(cfg, clock=FakeClock(), plugin=Plugin()).evaluate_frame(snap("a"))
        self.assertEqual((action.kind, action.state, action.x, action.y, action.wait_sec),
                         ("click", "S", 100, 200, 3.0))

    def test_unhandled_state_rule_and_interrupt_actions_fail_closed(self):
        cfg = {"state_rules": [{"state": "S", "when_all": ["a"], "action": "mystery", "target": "a"}]}
        with self.assertRaisesRegex(ValueError, "No handler for state rule action: mystery"):
            DecisionEngine(cfg, clock=FakeClock()).evaluate_frame(snap("a"))
        cfg = {"global_interrupts": [{"name": "i", "when_any": ["a"], "action": "mystery", "target": "a"}]}
        with self.assertRaisesRegex(ValueError, "No handler for interrupt action: mystery"):
            DecisionEngine(cfg, clock=FakeClock()).evaluate_frame(snap("a"))

    def test_before_state_rule_override_short_circuits_the_handler(self):
        seen = []

        class Plugin(GamePlugin):
            def before_state_rule(self, ctx):
                seen.append(ctx.rule["state"])
                return PlannedAction(kind="wait", state="OVERRIDE", reason="override", wait_sec=0.1)

            def rule_handler(self, action):
                return lambda ctx: PlannedAction(kind="stop", state="NEVER", reason="never")

        cfg = {"state_rules": [{"state": "S", "when_all": ["a"], "action": "custom", "target": "a"}]}
        action, _ = DecisionEngine(cfg, clock=FakeClock(), plugin=Plugin()).evaluate_frame(snap("a"))
        self.assertEqual((action.kind, action.state), ("wait", "OVERRIDE"))
        self.assertEqual(seen, ["S"])

    def test_interrupt_repeat_budget_stops_and_resets_after_a_clean_frame(self):
        cfg = {"global_interrupts": [{"name": "i", "when_any": ["a"], "action": "click_match",
                                      "target": "a", "max_repeats": 1}]}
        engine = DecisionEngine(cfg, clock=FakeClock())
        self.assertEqual(engine.evaluate_frame(snap("a"))[0].kind, "click")
        self.assertEqual(engine.evaluate_frame(snap("a"))[0].kind, "stop")
        engine = DecisionEngine(cfg, clock=FakeClock())
        self.assertEqual(engine.evaluate_frame(snap("a"))[0].kind, "click")
        self.assertEqual(engine.evaluate_frame(snap())[0].state, "UNKNOWN")
        self.assertEqual(engine.evaluate_frame(snap("a"))[0].kind, "click")

    def test_plugin_interrupt_handler_receives_rule_context(self):
        class Plugin(GamePlugin):
            def rule_handler(self, action):
                if action == "cancel":
                    return lambda ctx: PlannedAction(
                        kind="click_and_stop",
                        state=f"INTERRUPT:{ctx.rule['name']}",
                        reason="plugin",
                        x=int(ctx.cfg["cancel_xy"][0]),
                        y=int(ctx.cfg["cancel_xy"][1]),
                        wait_sec=1.5,
                    )
                return None

        cfg = {
            "cancel_xy": [12, 34],
            "global_interrupts": [{"name": "modal", "when_any": ["a"], "action": "cancel", "target": "a"}],
        }
        action, _ = DecisionEngine(cfg, clock=FakeClock(), plugin=Plugin()).evaluate_frame(snap("a"))
        self.assertEqual((action.kind, action.state, action.x, action.y), ("click_and_stop", "INTERRUPT:modal", 12, 34))

    def test_transition_flag_comes_from_the_plugin(self):
        class Plugin(GamePlugin):
            def transition_flag(self):
                return "loading"

        engine = DecisionEngine({}, clock=FakeClock(), plugin=Plugin())
        action, _ = engine.evaluate_frame(ConditionSnapshot(flags={"loading": True}))
        self.assertEqual((action.kind, action.state), ("wait", "TRANSITION"))
        self.assertEqual(engine.transition_flag, "loading")

    def test_automation_nodes_run_after_state_rules_and_before_unknown(self):
        cfg = {
            "automation_nodes": [{
                "name": "generic", "condition": "a",
                "input_nodes": [{"type": "cdp.click", "position": "fixed", "x": 7, "y": 8}],
            }],
        }
        engine = DecisionEngine(cfg, clock=FakeClock())
        self.assertEqual(engine.evaluate_frame(snap("a"))[0].kind, "sequence")
        self.assertEqual(engine.evaluate_frame(snap())[0].state, "UNKNOWN")


class PlatformSessions(unittest.TestCase):
    def test_cdp_is_registered_and_other_platforms_fail_closed(self):
        session = create_session("cdp", port=9333, url_contains="game")
        self.assertIsInstance(session, CDPSession)
        self.assertEqual(session.platform, "cdp")
        self.assertTrue(platform_available("cdp"))
        self.assertFalse(platform_available("android"))
        with self.assertRaisesRegex(ValueError, "Unsupported platform"):
            create_session("android")


class Coordinates(unittest.TestCase):
    def test_layout_rois_clamp_to_the_configured_viewport(self):
        cfg = {
            "expected_viewport": {"width": 800, "height": 600},
            "layout_transform": {"scale": 2.0, "dx": 0, "dy": 0},
            "condition_nodes": {"a": {"roi": [100, 100, 500, 400], "space": "layout"}},
        }
        transformer = CoordinateTransformer(cfg)
        with redirect_stdout(io.StringIO()):
            transformer.apply_layout_transform()
        self.assertEqual(cfg["condition_nodes"]["a"]["roi"], [200, 200, 800, 600])

    def test_calibration_rois_are_not_clamped(self):
        cfg = {
            "expected_viewport": {"width": 800, "height": 600},
            "calibration": {"scale": 2.0, "dx": 0, "dy": 0},
            "condition_nodes": {"a": {"roi": [100, 100, 500, 400], "space": "ref"}},
        }
        transformer = CoordinateTransformer(cfg)
        transformer.apply_layout_transform()
        transformer.apply_calibration()
        self.assertEqual(cfg["condition_nodes"]["a"]["roi"], [200, 200, 1000, 800])

    def test_layout_and_calibration_compose_for_ref_points(self):
        cfg = {
            "layout_transform": {"scale": 2.0, "dx": 10, "dy": 20},
            "calibration": {"scale": 1.5, "dx": 3, "dy": 4},
        }
        transformer = CoordinateTransformer(cfg)
        with redirect_stdout(io.StringIO()):
            transformer.apply_layout_transform()
        transformer.apply_calibration()
        self.assertEqual(transformer.map_ref_point([10, 20]), (46, 88))

    def test_inputs_without_a_space_are_transformed_by_both_passes(self):
        cfg = {
            "layout_transform": {"scale": 2.0, "dx": 0, "dy": 0},
            "automation_nodes": [{"input_nodes": [
                {"type": "cdp.click", "position": "fixed", "x": 10, "y": 20},
                {"type": "cdp.click", "position": "fixed", "x": 10, "y": 20, "space": "layout"},
                {"type": "cdp.click", "position": "fixed", "x": 10, "y": 20, "space": "ref"},
            ]}],
        }
        transformer = CoordinateTransformer(cfg)
        with redirect_stdout(io.StringIO()):
            transformer.apply_layout_transform()
        transformer.apply_calibration()
        items = cfg["automation_nodes"][0]["input_nodes"]
        self.assertEqual([(item["x"], item["y"]) for item in items], [(40, 80), (20, 40), (20, 40)])

    def test_match_position_inputs_are_not_transformed(self):
        cfg = {
            "layout_transform": {"scale": 2.0, "dx": 0, "dy": 0},
            "automation_nodes": [{"input_nodes": [
                {"type": "cdp.click", "position": "match", "x": 10, "y": 20},
                {"type": "cdp.drag", "position": "match", "end_position": "fixed", "x2": 10, "y2": 20},
                {"type": "cdp.drag", "position": "fixed", "x": 10, "y": 20, "end_position": "match"},
            ]}],
        }
        transformer = CoordinateTransformer(cfg)
        with redirect_stdout(io.StringIO()):
            transformer.apply_layout_transform()
        transformer.apply_calibration()
        click, drag_to_fixed, drag_from_fixed = cfg["automation_nodes"][0]["input_nodes"]
        self.assertEqual((click["x"], click["y"]), (10, 20))
        self.assertEqual((drag_to_fixed["x2"], drag_to_fixed["y2"]), (40, 80))
        self.assertEqual((drag_from_fixed["x"], drag_from_fixed["y"]), (40, 80))

    def test_plugin_hooks_receive_cfg_and_both_transforms(self):
        seen = []

        class Plugin(GamePlugin):
            def apply_layout(self, cfg, transform):
                seen.append(("layout", transform.clamp))
                cfg["plugin_point"] = transform.point([10, 20])

            def apply_calibration(self, cfg, transform):
                seen.append(("calibration", transform.clamp))
                cfg["plugin_roi"] = transform.roi([1, 2, 3, 4])

        cfg = {
            "layout_transform": {"scale": 2.0, "dx": 0, "dy": 0},
            "calibration": {"scale": 1.0, "dx": 5, "dy": 5},
        }
        transformer = CoordinateTransformer(cfg, Plugin())
        with redirect_stdout(io.StringIO()):
            transformer.apply_layout_transform()
        transformer.apply_calibration()
        self.assertEqual(seen, [("layout", True), ("calibration", False)])
        self.assertEqual(cfg["plugin_point"], [20, 40])
        self.assertEqual(cfg["plugin_roi"], [12, 14, 16, 18])


class CdpSelection(unittest.TestCase):
    def setUp(self):
        self.other = {"type": "page", "url": "https://other.invalid/", "webSocketDebuggerUrl": "ws://other"}
        self.game = {"type": "page", "url": "https://game.invalid/play/", "webSocketDebuggerUrl": "ws://game"}
        self.targets = patch.object(CDPClient, "list_targets", return_value=[self.other, self.game]).start()
        self.addCleanup(patch.stopall)
        self.connect_ws = patch("studio.cdp.create_connection").start()

    def test_unique_url_match_connects_and_ignores_iframes_and_uninspectable_pages(self):
        self.targets.return_value = [
            self.other, dict(self.game, type="iframe"),
            {"type": "page", "url": self.game["url"]}, self.game,
        ]
        client = CDPClient(url_contains="  GAME.INVALID  ")
        self.assertEqual(client.connect(), self.game)
        self.connect_ws.assert_called_once_with("ws://game", timeout=10.0)
        client.close()

    def test_missing_or_ambiguous_matches_never_fall_back(self):
        self.targets.return_value = [self.other]
        with self.assertRaisesRegex(RuntimeError, "refusing fallback"):
            CDPClient(url_contains="game.invalid").connect()
        self.targets.return_value = [self.game, dict(self.game, webSocketDebuggerUrl="ws://duplicate")]
        with self.assertRaisesRegex(RuntimeError, "2 Chrome pages match"):
            CDPClient(url_contains="game.invalid").connect()
        self.connect_ws.assert_not_called()

    def test_empty_filter_is_rejected_before_network_access(self):
        for value in ("", " \t "):
            with self.subTest(value=value), self.assertRaisesRegex(ValueError, "must not be empty"):
                CDPClient(url_contains=value)
        self.targets.assert_not_called()
        self.connect_ws.assert_not_called()

    def test_no_inspectable_pages_never_connect(self):
        self.targets.return_value = [dict(self.game, type="iframe")]
        with self.assertRaisesRegex(RuntimeError, "No inspectable Chrome page"):
            CDPClient(url_contains="game.invalid").connect()
        self.connect_ws.assert_not_called()

    def test_without_a_filter_only_a_single_page_is_accepted(self):
        self.targets.return_value = [self.game, self.other]
        with self.assertRaisesRegex(RuntimeError, "select one with a URL filter"):
            CDPClient().connect()
        self.connect_ws.assert_not_called()
        self.targets.return_value = [self.game]
        client = CDPClient()
        self.assertEqual(client.connect(), self.game)
        client.close()

    def test_reconnect_keeps_the_url_filter(self):
        client = CDPClient(url_contains="game.invalid")
        client.connect()
        client.close()
        self.targets.return_value = [self.other]
        with self.assertRaisesRegex(RuntimeError, "refusing fallback"):
            client.connect()
        self.assertEqual(self.connect_ws.call_count, 1)


class RuntimeActions(unittest.TestCase):
    def run_live(self, runner, action, *, steps=1, cdp=None, frames=1):
        cdp = cdp if cdp is not None else FakeCDP([frame()] * frames)
        with tempfile.TemporaryDirectory() as directory, redirect_stdout(io.StringIO()), \
                patch.object(runner, "evaluate_frame", return_value=(action, {})):
            code = runner.run_live(0, steps, Path(directory), session=cdp)
        self.assertTrue(cdp.closed)
        return code, cdp

    def test_session_platform_must_match_the_contract_platform(self):
        with tempfile.TemporaryDirectory() as directory:
            runner = make_runner(directory)
        cdp = FakeCDP([frame()])
        cdp.platform = "android"
        with tempfile.TemporaryDirectory() as directory, redirect_stdout(io.StringIO()):
            with self.assertRaisesRegex(ValueError, "does not match contract platform"):
                runner.run_live(0, 1, Path(directory), session=cdp)

    def test_plugin_action_handler_exit_code_ends_the_run(self):
        class Plugin(GamePlugin):
            def action_handler(self, kind):
                if kind == "custom":
                    return lambda ctx: 7
                return None

        with tempfile.TemporaryDirectory() as directory:
            runner = make_runner(directory, plugin=Plugin())
        action = PlannedAction(kind="custom", state="S", reason="r")
        code, cdp = self.run_live(runner, action)
        self.assertEqual(code, 7)
        self.assertEqual(cdp.events, [])

    def test_plugin_action_handler_returning_none_continues_the_loop(self):
        calls = []

        class Plugin(GamePlugin):
            def action_handler(self, kind):
                if kind == "custom":
                    return lambda ctx: calls.append(ctx.action.state) or None
                return None

        with tempfile.TemporaryDirectory() as directory:
            runner = make_runner(directory, plugin=Plugin())
        action = PlannedAction(kind="custom", state="S", reason="r", wait_sec=0.5)
        code, _ = self.run_live(runner, action, steps=2)
        self.assertEqual(code, 0)
        self.assertEqual(calls, ["S", "S"])

    def test_unhandled_action_kind_fails_closed_and_closes_the_connection(self):
        with tempfile.TemporaryDirectory() as directory:
            runner = make_runner(directory)
        action = PlannedAction(kind="mystery", state="S", reason="r")
        cdp = FakeCDP([frame()])
        with tempfile.TemporaryDirectory() as directory, redirect_stdout(io.StringIO()), \
                patch.object(runner, "evaluate_frame", return_value=(action, {})):
            with self.assertRaisesRegex(ValueError, "Unhandled action kind: mystery"):
                runner.run_live(0, 1, Path(directory), session=cdp)
        self.assertTrue(cdp.closed)

    def test_stop_action_returns_zero_and_blacklisted_click_returns_four(self):
        with tempfile.TemporaryDirectory() as directory:
            runner = make_runner(directory, safety_blacklist_regions=[
                {"name": "purchase", "roi": [500, 500, 600, 600]},
            ])
        code, cdp = self.run_live(runner, PlannedAction(kind="stop", state="S", reason="r"))
        self.assertEqual(code, 0)
        self.assertEqual(cdp.events, [])
        code, cdp = self.run_live(runner, PlannedAction(kind="click", state="S", reason="r", x=550, y=550))
        self.assertEqual(code, 4)
        self.assertEqual(cdp.events, [])

    def test_sequence_refuses_blacklisted_input_before_sending_anything(self):
        with tempfile.TemporaryDirectory() as directory:
            runner = make_runner(directory, safety_blacklist_regions=[
                {"name": "purchase", "roi": [500, 500, 600, 600]},
            ])
        action = PlannedAction(kind="sequence", state="S", reason="r", inputs=[
            InputAction(kind="click", x=10, y=10, wait_sec=0.1),
            InputAction(kind="click", x=550, y=550, wait_sec=0.1),
        ])
        code, cdp = self.run_live(runner, action)
        self.assertEqual(code, 4)
        self.assertEqual(cdp.events, [])

    def test_observe_action_receives_action_and_engine(self):
        seen = []

        class Plugin(GamePlugin):
            def observe_action(self, action, engine):
                seen.append((action.state, engine is not None))

        with tempfile.TemporaryDirectory() as directory:
            runner = make_runner(directory, plugin=Plugin())
        self.run_live(runner, PlannedAction(kind="stop", state="S", reason="r"))
        self.assertEqual(seen, [("S", True)])

    def test_idle_states_and_stop_markers_come_from_the_plugin(self):
        class Plugin(GamePlugin):
            def idle_states(self):
                return frozenset({"IDLE"})

            def stop_url_markers(self):
                return ("signin",)

        with tempfile.TemporaryDirectory() as directory:
            runner = make_runner(directory, plugin=Plugin(), policies={
                "max_same_state_ticks": {"DEFAULT": 50}, "max_battle_idle_steps": 1,
            })
        code, cdp = self.run_live(runner, PlannedAction(kind="wait", state="IDLE", reason="r", wait_sec=0),
                                  steps=3)
        self.assertEqual(code, 3)
        self.assertEqual(cdp.events, [])

        with tempfile.TemporaryDirectory() as directory:
            runner = make_runner(directory, plugin=Plugin())
        cdp = FakeCDP([frame()], url="https://game.invalid/signin")
        code, cdp = self.run_live(runner, PlannedAction(kind="wait", state="S", reason="r"), cdp=cdp)
        self.assertEqual(code, 2)
        self.assertEqual(cdp.i, 0)

    def test_zero_max_steps_runs_until_a_business_stop(self):
        with tempfile.TemporaryDirectory() as directory:
            runner = make_runner(directory, policies={
                "max_same_state_ticks": {"DEFAULT": 1000}, "max_battle_idle_steps": 1000,
            })
        cdp = FakeCDP([frame()] * 80)
        actions = [PlannedAction(kind="wait", state="S", reason="r", wait_sec=0)] * 79
        actions.append(PlannedAction(kind="stop", state="S", reason="done"))
        with tempfile.TemporaryDirectory() as directory, redirect_stdout(io.StringIO()), \
                patch.object(runner, "evaluate_frame", side_effect=[(action, {}) for action in actions]):
            code = runner.run_live(0, 0, Path(directory), session=cdp)
        self.assertEqual(code, 0)
        self.assertEqual(cdp.i, 80)

    def test_plugin_rule_keys_are_validated_when_the_config_is_compiled(self):
        class Plugin(GamePlugin):
            def config_rule_keys(self):
                return ("state_rules",)

        with tempfile.TemporaryDirectory() as directory:
            path = write_config(directory, condition_nodes={"button": {"template": "button"}},
                                state_rules=[{"state": "S", "when_all": ["button"], "target": "missing"}])
            with patch("studio.runtime.ScreenVision"), \
                    self.assertRaisesRegex(ValueError, "references missing condition: missing"):
                AutoRunner(path, Path(directory) / "templates", clock=FakeClock(), plugin=Plugin())


class CommandLine(unittest.TestCase):
    def test_cli_forwards_plugin_and_live_arguments(self):
        from studio.cli import main

        plugin = GamePlugin()
        with tempfile.TemporaryDirectory() as directory:
            config = write_config(directory)
            with patch("studio.cli.AutoRunner") as runner, \
                    patch("studio.cli.load_plugin", return_value=plugin) as loader:
                runner.return_value.run_live.return_value = 0
                code = main([
                    "--config", str(config), "--templates", str(Path(directory) / "templates"),
                    "--plugin", "sample.plugin", "--live", "--port", "9333",
                    "--url-contains", "game-id", "--max-steps", "0",
                ])
            self.assertEqual(code, 0)
            loader.assert_called_once_with("sample.plugin")
            self.assertIs(runner.call_args.kwargs["plugin"], plugin)
            kwargs = runner.return_value.run_live.call_args.kwargs
            self.assertEqual((kwargs["port"], kwargs["url_contains"], kwargs["max_steps"]), (9333, "game-id", 0))

    def test_cli_requires_config_and_templates(self):
        from studio.cli import main

        with self.assertRaises(SystemExit):
            main(["--live"])
        with tempfile.TemporaryDirectory() as directory:
            with self.assertRaises(SystemExit):
                main(["--config", str(write_config(directory))])


if __name__ == "__main__":
    unittest.main()
