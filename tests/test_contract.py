"""Fast v5 contract tests; synthetic fixtures only, with no server or live input."""

from __future__ import annotations

from contextlib import redirect_stdout
from copy import deepcopy
import hashlib
import io
import json
from pathlib import Path
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from studio.automation import AutomationResolver  # noqa: E402
from studio.conditions import ConditionSnapshot  # noqa: E402
from studio.contract import (  # noqa: E402
    compile_config,
    compile_document,
    migrate_config,
    validate_document,
)
from studio.coordinates import CoordinateTransformer  # noqa: E402
from studio.lab.store import (  # noqa: E402
    editor_nodes,
    export_config,
    load_workspace,
    migrate_workspace,
    save_workspace,
    update_workspace,
)
from studio.models import InputAction  # noqa: E402
from studio.vision import MatchResult  # noqa: E402

RULE_KEYS = ("state_rules", "global_interrupts")


def migrate(source):
    return migrate_config(source, rule_keys=RULE_KEYS)


def validate(document):
    return validate_document(document, rule_keys=RULE_KEYS)


def compile_doc(document):
    return compile_document(document, rule_keys=RULE_KEYS)


def compile_cfg(source):
    return compile_config(source, rule_keys=RULE_KEYS)


def export(document):
    return export_config(document, rule_keys=RULE_KEYS)


def load(path, config):
    return load_workspace(path, config, rule_keys=RULE_KEYS)


def save(path, document, **kwargs):
    return save_workspace(path, document, rule_keys=RULE_KEYS, **kwargs)


def update(document, nodes):
    return update_workspace(document, nodes, rule_keys=RULE_KEYS)


def migrate_draft(draft, config):
    return migrate_workspace(draft, config, rule_keys=RULE_KEYS)


def template(name="button", **fields):
    return {"type": "template_match", "template": f"{name}.png", **fields}


def legacy_actions():
    return [
        {"name": "match click", "action": "click", "position": "match", "enabled": True, "wait_sec": 0.25},
        {"name": "disabled click", "action": "click", "position": "fixed", "x": 5, "y": 6,
         "space": "screen", "enabled": False, "wait_sec": 9.0},
        {"name": "drag", "action": "drag", "position": "fixed", "x": 10, "y": 20,
         "x2": 30, "y2": 40, "end_position": "fixed", "space": "layout", "wait_sec": 0.5},
        {"name": "pause", "action": "wait", "enabled": True, "wait_sec": 1.75},
    ]


def actions():
    return [
        {"name": "match click", "type": "cdp.click", "position": "match", "enabled": True, "wait_sec": 0.25},
        {"name": "disabled click", "type": "cdp.click", "position": "fixed", "x": 5, "y": 6,
         "space": "screen", "enabled": False, "wait_sec": 9.0},
        {"name": "drag", "type": "cdp.drag", "position": "fixed", "x": 10, "y": 20,
         "x2": 30, "y2": 40, "space": "layout", "wait_sec": 0.5},
        {"name": "pause", "type": "cdp.wait", "enabled": True, "wait_sec": 1.75},
    ]


def production():
    """Representative legacy shape, never an on-disk production configuration."""
    return {
        "template_scales": [0.9, 1.0],
        "layout_transform": {"scale": 2.0, "dx": 10, "dy": 20},
        "calibration": {"scale": 1.5, "dx": 3, "dy": 4},
        "policies": {"defeat_policy": {"farm": {"pan": {"from": [2, 3], "to": [4, 5]}}}},
        "custom_non_node_config": {"nested": [False, {"keep": "complete"}]},
        "state_rules": [{"state": "READY", "when_all": ["button"], "target": "button"}],
        "global_interrupts": [{"when_any": ["button"], "target": "button", "wait_sec": 2.0}],
        "condition_nodes": {
            "button": template(roi=[10, 20, 30, 40], scales=[1.0], space="layout"),
        },
        "automation_nodes": [{
            "name": "原始多动作", "enabled": False, "state": "READY", "condition": "button",
            "input_nodes": legacy_actions(),
        }],
    }


def legacy_node(*, input_nodes=None):
    return {
        "id": "draft_button", "name": "旧草稿显示名", "enabled": True, "state": "READY",
        "condition": {"name": "button", **template(threshold=0.91)},
        "input_nodes": [] if input_nodes is None else deepcopy(input_nodes),
    }


def new_editor_node(node_id="new_node", condition_id="new_condition"):
    return {
        "id": node_id, "name": "New node", "enabled": True, "state": "NEW",
        "mode": "single",
        "conditions": [{"name": condition_id, **template("new")}],
        "input_nodes": [{"type": "cdp.wait", "wait_sec": 0.2}],
    }


class NodeContractTests(unittest.TestCase):
    def test_migration_preserves_complete_base_and_raw_rules_with_stable_ids(self):
        source = production()
        before = deepcopy(source)
        document = migrate(source)
        self.assertEqual(source, before)
        self.assertEqual(set(document), {"version", "platform", "config", "condition_nodes", "automation_nodes"})
        self.assertEqual(document["version"], 5)
        self.assertEqual(document["platform"], "cdp")
        self.assertEqual(document["config"], {key: value for key, value in source.items()
                                               if key not in ("condition_nodes", "automation_nodes")})
        self.assertEqual(document["condition_nodes"], source["condition_nodes"])
        raw_rule = deepcopy(document["automation_nodes"][0])
        self.assertTrue(raw_rule.pop("id"))
        expected_rule = deepcopy(source["automation_nodes"][0])
        expected_rule["input_nodes"] = actions()
        self.assertEqual(raw_rule, expected_rule)
        self.assertEqual(migrate(source), document)
        self.assertEqual(migrate(document), document)
        self.assertEqual(compile_cfg(source), compile_doc(document))
        self.assertEqual(update(document, editor_nodes(document)), document)

    def test_v3_documents_migrate_to_v5_with_cdp_platform_and_typed_inputs(self):
        current = migrate(production())
        legacy = deepcopy(current)
        legacy["version"] = 3
        legacy.pop("platform")
        legacy["automation_nodes"][0]["input_nodes"] = legacy_actions()
        document = migrate(legacy)
        self.assertEqual((document["version"], document["platform"]), (5, "cdp"))
        self.assertEqual(document["automation_nodes"][0]["input_nodes"], actions())
        self.assertEqual(migrate(document), document)

    def test_documents_require_an_explicit_platform(self):
        document = migrate(production())
        document.pop("platform")
        with self.assertRaisesRegex(ValueError, "platform"):
            validate(document)

    def test_unregistered_platform_is_readonly_and_unpublishable(self):
        document = migrate(production())
        document["platform"] = "android"
        self.assertEqual(validate(document)["platform"], "android")
        nodes = editor_nodes(document)
        self.assertTrue(nodes[0]["readonly"])
        self.assertEqual(update(document, nodes), document)
        for publish in (compile_doc, export):
            with self.assertRaisesRegex(ValueError, "Unsupported platform"):
                publish(document)

    def test_existing_automation_id_survives_migration_and_edit(self):
        source = production()
        source["automation_nodes"][0]["id"] = "stable_rule"
        document = migrate(source)
        nodes = editor_nodes(document)
        nodes[0]["name"] = "Renamed"
        updated = update(document, nodes)
        self.assertEqual(updated["automation_nodes"][0]["id"], "stable_rule")

    def test_multiple_rules_compound_selectors_order_and_enablement_are_lossless(self):
        source = production()
        source["condition_nodes"].update({
            "all_a": template("all_a"), "all_b": template("all_b", enabled=False),
            "any_a": template("any_a"), "any_b": template("any_b"),
        })
        source["automation_nodes"].extend([
            {"id": "all_rule", "name": "All", "enabled": True, "when_all": ["all_b", "all_a"],
             "input_nodes": actions()},
            {"id": "any_rule", "name": "Any", "enabled": False, "when_any": ["any_b", "any_a"],
             "input_nodes": list(reversed(actions()))},
        ])
        document = migrate(source)
        nodes = editor_nodes(document)
        self.assertEqual([node["id"] for node in nodes], [rule["id"] for rule in document["automation_nodes"]])
        self.assertEqual(nodes[0]["mode"], "single")
        self.assertEqual(nodes[1]["mode"], "all")
        self.assertEqual(nodes[2]["mode"], "any")
        self.assertEqual([condition["name"] for condition in nodes[1]["conditions"]], ["all_b", "all_a"])
        self.assertEqual([condition["name"] for condition in nodes[2]["conditions"]], ["any_b", "any_a"])
        self.assertFalse(any(node["readonly"] for node in nodes))
        self.assertEqual(update(document, nodes), document)
        compiled = compile_doc(document)
        self.assertEqual(compiled["automation_nodes"], document["automation_nodes"])
        self.assertEqual(compiled["condition_nodes"], source["condition_nodes"])
        self.assertEqual(export(document), document)
        changed = deepcopy(nodes)
        changed[1]["input_nodes"].reverse()
        updated = update(document, changed)
        self.assertEqual(updated["automation_nodes"][1]["input_nodes"],
                         list(reversed(document["automation_nodes"][1]["input_nodes"])))
        self.assertEqual(updated["automation_nodes"][1]["when_all"], ["all_b", "all_a"])
        changed = deepcopy(nodes)
        changed[2]["conditions"][0]["threshold"] = 0.6
        updated = update(document, changed)
        self.assertEqual(updated["condition_nodes"]["any_b"]["threshold"], 0.6)
        self.assertEqual(updated["automation_nodes"][2]["when_any"], ["any_b", "any_a"])

    def test_unknown_conditions_fields_and_actions_are_readonly_preserved_and_unpublishable(self):
        variants = {
            "condition_type": lambda d: d["condition_nodes"]["button"].update(type="future_detector", opaque={"v": [1, 2]}),
            "condition_field": lambda d: d["condition_nodes"]["button"].update(future_option={"v": [1, 2]}),
            "rule_field": lambda d: d["automation_nodes"][0].update(future_policy={"v": [1, 2]}),
            "input_type": lambda d: d["automation_nodes"][0]["input_nodes"][0].update(type="future_gesture", payload=[1, 2]),
            "input_field": lambda d: d["automation_nodes"][0]["input_nodes"][0].update(future_duration=123),
        }
        for kind, change in variants.items():
            with self.subTest(kind=kind):
                document = migrate(production())
                change(document)
                before = deepcopy(document)
                self.assertEqual(validate(document), before)
                nodes = editor_nodes(document)
                self.assertTrue(nodes[0]["readonly"])
                self.assertTrue(nodes[0]["readonly_reason"])
                self.assertEqual(nodes[0]["definition"], {
                    "conditions": [document["condition_nodes"]["button"]],
                    "automation": document["automation_nodes"][0],
                })
                self.assertEqual(update(document, nodes), before)
                changed = deepcopy(nodes)
                changed[0]["name"] = "Cannot edit"
                with self.assertRaisesRegex(ValueError, "Read-only"):
                    update(document, changed)
                with self.assertRaisesRegex(ValueError, "Read-only"):
                    update(document, [])
                for publish in (compile_doc, export):
                    with self.assertRaisesRegex(ValueError, "Cannot publish"):
                        publish(document)
                self.assertEqual(document, before)

    def test_unknown_unattached_condition_is_also_preserved_and_rejected_on_export(self):
        document = migrate({"condition_nodes": {"future": {"type": "future", "opaque": [1, 2]}}})
        nodes = editor_nodes(document)
        self.assertTrue(nodes[0]["readonly"])
        self.assertEqual(update(document, nodes), document)
        with self.assertRaisesRegex(ValueError, "Cannot publish condition"):
            export(document)

    def test_shared_condition_nodes_are_readonly_and_lossless(self):
        source = production()
        second = deepcopy(source["automation_nodes"][0])
        second.update(id="second", name="Second", enabled=True)
        second["input_nodes"].reverse()
        source["automation_nodes"].append(second)
        document = migrate(source)
        before = deepcopy(document)
        nodes = editor_nodes(document)
        self.assertEqual(len(nodes), 2)
        self.assertTrue(all(node["readonly"] for node in nodes))
        self.assertEqual(update(document, nodes), before)
        self.assertEqual(compile_doc(document)["automation_nodes"], document["automation_nodes"])
        for index in range(2):
            with self.subTest(index=index):
                changed = deepcopy(nodes)
                changed[index]["conditions"][0]["threshold"] = 0.42
                with self.assertRaisesRegex(ValueError, "Read-only"):
                    update(document, changed)
        with self.assertRaisesRegex(ValueError, "Read-only"):
            update(document, nodes[:1])
        self.assertEqual(document, before)

    def test_display_rename_does_not_change_stable_condition_or_legacy_references(self):
        document = migrate(production())
        before = deepcopy(document)
        nodes = editor_nodes(document)
        nodes[0]["name"] = "仅修改显示名称"
        updated = update(document, nodes)
        expected = deepcopy(document)
        expected["automation_nodes"][0]["name"] = "仅修改显示名称"
        self.assertEqual(updated, expected)
        self.assertEqual(compile_doc(updated)["automation_nodes"][0]["condition"], "button")
        self.assertEqual(document, before)

    def test_condition_id_cannot_be_renamed(self):
        document = migrate(production())
        nodes = editor_nodes(document)
        nodes[0]["conditions"][0]["name"] = "renamed_condition"
        with self.assertRaisesRegex(ValueError, "Condition IDs are immutable"):
            update(document, nodes)

    def test_unattached_condition_display_rename_preserves_its_id(self):
        document = migrate({"condition_nodes": {"button": template()}})
        nodes = editor_nodes(document)
        node_id = nodes[0]["id"]
        nodes[0]["name"] = "只读图标的新显示名"
        updated = update(document, nodes)
        self.assertEqual(set(updated["condition_nodes"]), {"button"})
        self.assertEqual(updated["condition_nodes"]["button"]["label"], nodes[0]["name"])
        self.assertEqual(editor_nodes(updated)[0]["id"], node_id)
        self.assertEqual(updated["automation_nodes"], [])

    def test_configured_rule_references_prevent_deletion_for_every_selector_and_target(self):
        for collection in ("state_rules", "global_interrupts"):
            for selector in ("condition", "when_all", "when_any", "target"):
                with self.subTest(collection=collection, selector=selector):
                    value = ["button"] if selector.startswith("when_") else "button"
                    document = migrate({
                        "condition_nodes": {"button": template()},
                        collection: [{selector: value}],
                    })
                    before = deepcopy(document)
                    with self.assertRaisesRegex(ValueError, "references missing condition: button"):
                        update(document, [])
                    self.assertEqual(document, before)

    def test_configured_rule_references_are_ignored_without_declared_rule_keys(self):
        source = {"condition_nodes": {"button": template()}, "state_rules": [{"target": "missing"}]}
        updated = update_workspace(migrate_config(source), [])
        self.assertEqual(updated["condition_nodes"], {})
        with self.assertRaisesRegex(ValueError, "references missing condition: missing"):
            update(migrate(source), [])

    def test_unreferenced_editable_node_can_be_deleted(self):
        source = production()
        source["state_rules"] = []
        source["global_interrupts"] = []
        document = migrate(source)
        updated = update(document, [])
        self.assertEqual(updated["condition_nodes"], {})
        self.assertEqual(updated["automation_nodes"], [])
        self.assertEqual(updated["config"], document["config"])

    def test_new_duplicate_node_and_condition_ids_are_rejected(self):
        document = migrate(production())
        existing = editor_nodes(document)
        variants = {
            "existing_node_id": existing + [new_editor_node(existing[0]["id"])],
            "existing_condition_id": existing + [new_editor_node(condition_id="button")],
            "duplicate_new_node_id": existing + [new_editor_node(), new_editor_node(condition_id="other")],
            "duplicate_new_condition_id": existing + [new_editor_node(), new_editor_node(node_id="other")],
        }
        before = deepcopy(document)
        for kind, nodes in variants.items():
            with self.subTest(kind=kind):
                with self.assertRaisesRegex(ValueError, "IDs must be unique"):
                    update(document, nodes)
                self.assertEqual(document, before)

    def test_duplicate_raw_automation_ids_are_rejected(self):
        document = migrate(production())
        document["automation_nodes"].append(deepcopy(document["automation_nodes"][0]))
        for operation in (validate, compile_doc, export):
            with self.subTest(operation=operation.__name__):
                with self.assertRaisesRegex(ValueError, "Node IDs must be unique"):
                    operation(document)

    def test_v2_migration_preserves_production_actions_and_does_not_write_disk(self):
        source = production()
        source_before = deepcopy(source)
        draft = {"version": 2, "nodes": [legacy_node()]}
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "workspace.json"
            original = (json.dumps(draft, ensure_ascii=False, indent=3) + "\r\n").encode("utf-8")
            path.write_bytes(original)
            document = load(path, source)
            self.assertEqual(document["version"], 5)
            self.assertEqual(document["automation_nodes"], migrate(source)["automation_nodes"])
            self.assertEqual(document["config"], migrate(source)["config"])
            self.assertEqual(document["condition_nodes"]["button"]["threshold"], 0.91)
            self.assertEqual(document["condition_nodes"]["button"]["roi"], [10, 20, 30, 40])
            self.assertEqual(path.read_bytes(), original)
            self.assertEqual(set(Path(directory).iterdir()), {path})
            self.assertEqual(load(path, source), document)
        self.assertEqual(source, source_before)

    def test_v2_actions_migrate_when_production_has_no_automation(self):
        source = production()
        source["automation_nodes"] = []
        node = legacy_node(input_nodes=legacy_actions())
        draft = {"version": 2, "nodes": [node]}
        before = deepcopy(draft)
        document = migrate_draft(draft, source)
        self.assertEqual(document["automation_nodes"], [{
            "id": node["id"], "name": node["name"], "enabled": True, "state": "READY",
            "condition": "button", "input_nodes": actions(),
        }])
        self.assertEqual(compile_doc(document)["automation_nodes"], document["automation_nodes"])
        self.assertEqual(draft, before)

    def test_v2_and_production_actions_conflict_explicitly_without_touching_disk(self):
        source = production()
        draft = {"version": 2, "nodes": [legacy_node(input_nodes=actions())]}
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "workspace.json"
            original = json.dumps(draft).encode("utf-8")
            path.write_bytes(original)
            with self.assertRaisesRegex(ValueError, "both define actions.*resolve explicitly"):
                load(path, source)
            self.assertEqual(path.read_bytes(), original)
            self.assertEqual(set(Path(directory).iterdir()), {path})

    def test_v2_actions_conflict_with_production_compound_references(self):
        for selector in ("when_all", "when_any"):
            with self.subTest(selector=selector):
                source = production()
                source["condition_nodes"]["other"] = template("other")
                rule = source["automation_nodes"][0]
                rule.pop("condition")
                rule[selector] = ["other", "button"]
                draft = {"version": 2, "nodes": [legacy_node(input_nodes=actions())]}
                before = deepcopy(source)
                with self.assertRaisesRegex(ValueError, "both define actions.*resolve explicitly"):
                    migrate_draft(draft, source)
                self.assertEqual(source, before)

    def test_unknown_versions_are_rejected_without_changing_disk(self):
        for version in (0, 1, 6, 999, "3", None):
            with self.subTest(version=version), tempfile.TemporaryDirectory() as directory:
                document = migrate(production())
                document["version"] = version
                for operation in (migrate, compile_doc, export):
                    with self.assertRaisesRegex(ValueError, "version"):
                        operation(document)
                path = Path(directory) / "workspace.json"
                original = json.dumps(document).encode("utf-8")
                path.write_bytes(original)
                with self.assertRaisesRegex(ValueError, "version"):
                    load(path, production())
                self.assertEqual(path.read_bytes(), original)
                self.assertEqual(set(Path(directory).iterdir()), {path})

    def test_loading_missing_workspace_migrates_only_in_memory(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "workspace.json"
            self.assertEqual(load(path, production()), migrate(production()))
            self.assertFalse(path.exists())
            self.assertEqual(list(Path(directory).iterdir()), [])

    def test_save_backs_up_exact_original_bytes_and_optional_source_config(self):
        for include_source in (False, True):
            with self.subTest(include_source=include_source), tempfile.TemporaryDirectory() as directory:
                path = Path(directory) / "workspace.json"
                original = ('{ "version": 2, "nodes": [], "note": "原始字节" }\r\n\t').encode("utf-8")
                path.write_bytes(original)
                source = production()
                source_before = deepcopy(source)
                document = migrate(source)
                before = deepcopy(document)
                kwargs = {"source_config": source} if include_source else {}
                save(path, document, **kwargs)
                backup = path.parent / ".history" / f"{path.name}.{hashlib.sha256(original).hexdigest()}.json"
                self.assertEqual(backup.read_bytes(), original)
                expected_files = {backup}
                if include_source:
                    snapshot = (json.dumps(source, ensure_ascii=False, indent=2, allow_nan=False) + "\n").encode("utf-8")
                    source_backup = path.parent / ".history" / f"production.{hashlib.sha256(snapshot).hexdigest()}.json"
                    self.assertEqual(source_backup.read_bytes(), snapshot)
                    self.assertEqual(json.loads(source_backup.read_bytes()), source)
                    expected_files.add(source_backup)
                self.assertEqual(set((path.parent / ".history").iterdir()), expected_files)
                self.assertEqual(json.loads(path.read_bytes()), document)
                self.assertEqual(load(path, {}), document)
                saved = path.read_bytes()
                save(path, document, **kwargs)
                self.assertEqual(path.read_bytes(), saved)
                self.assertEqual(set((path.parent / ".history").iterdir()), expected_files)
                self.assertEqual(set(path.parent.iterdir()), {path, path.parent / ".history"})
                self.assertEqual(document, before)
                self.assertEqual(source, source_before)

    def test_invalid_save_does_not_replace_or_backup_original(self):
        document = migrate(production())
        document["automation_nodes"][0]["condition"] = "missing"
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "workspace.json"
            original = b'{"version":2,"nodes":[]}\r\n'
            path.write_bytes(original)
            with self.assertRaisesRegex(ValueError, "missing condition"):
                save(path, document, source_config=production())
            self.assertEqual(path.read_bytes(), original)
            self.assertEqual(set(path.parent.iterdir()), {path})

    def test_export_returns_validated_v5_not_flat_runtime_and_is_independent(self):
        document = migrate(production())
        document["condition_nodes"]["button"].update(
            label="编辑名称", editor_id="editor_button",
            test_screenshots=[{"screenshot": "uploads/sample.png", "expected_match": False}],
        )
        before = deepcopy(document)
        exported = export(document)
        self.assertEqual(exported, document)
        self.assertEqual(exported["version"], 5)
        runtime = compile_doc(exported)
        self.assertNotIn("version", runtime)
        self.assertEqual(runtime["platform"], "cdp")
        for key in ("label", "editor_id", "test_screenshots"):
            self.assertNotIn(key, runtime["condition_nodes"]["button"])
            self.assertIn(key, exported["condition_nodes"]["button"])
        exported["config"]["custom_non_node_config"]["nested"].append("changed")
        exported["automation_nodes"][0]["input_nodes"].clear()
        self.assertEqual(document, before)

    def test_compile_and_coordinate_transforms_never_mutate_source_document(self):
        document = migrate(production())
        document["condition_nodes"].update({
            "ref": template("ref", roi=[10, 20, 30, 40], space="ref"),
            "screen": template("screen", roi=[10, 20, 30, 40], space="screen"),
        })
        document["condition_nodes"]["button"]["test_screenshots"] = [
            {"screenshot": "uploads/fixture.png", "expected_match": True},
        ]
        document["automation_nodes"][0]["input_nodes"].append({
            "type": "cdp.click", "position": "fixed", "x": 10, "y": 20, "space": "ref",
        })
        before = deepcopy(document)
        baseline = compile_doc(document)
        transformed = []
        for _ in range(3):
            config = compile_doc(document)
            self.assertEqual(config, baseline)
            transformer = CoordinateTransformer(config)
            with redirect_stdout(io.StringIO()):
                transformer.apply_layout_transform()
                transformer.apply_calibration()
            self.assertEqual(config["condition_nodes"]["button"]["roi"], [30, 60, 70, 100])
            self.assertEqual(config["condition_nodes"]["button"]["scales"], [2.0])
            self.assertEqual(config["condition_nodes"]["ref"]["roi"], [46, 88, 106, 148])
            self.assertEqual(config["condition_nodes"]["screen"]["roi"], [10, 20, 30, 40])
            drag = config["automation_nodes"][0]["input_nodes"][2]
            self.assertEqual([drag[k] for k in ("x", "y", "x2", "y2")], [30, 60, 70, 100])
            screen_click = config["automation_nodes"][0]["input_nodes"][1]
            self.assertEqual([screen_click["x"], screen_click["y"]], [5, 6])
            ref_click = config["automation_nodes"][0]["input_nodes"][-1]
            self.assertEqual([ref_click["x"], ref_click["y"]], [46, 88])
            self.assertEqual(document, before)
            self.assertEqual(compile_doc(document), baseline)
            transformed.append(config)
        self.assertEqual(transformed[0], transformed[1])
        self.assertEqual(transformed[1], transformed[2])

    def test_edited_automation_parameters_reach_resolver_from_compiled_config(self):
        document = migrate(production())
        before = deepcopy(document)
        nodes = editor_nodes(document)
        nodes[0].update(name="Edited sequence", state="EDITED", enabled=True)
        nodes[0]["conditions"][0]["threshold"] = 0.93
        nodes[0]["input_nodes"] = [
            {"type": "cdp.click", "position": "match", "enabled": True, "wait_sec": 0.12},
            {"type": "cdp.wait", "enabled": False, "wait_sec": 99.0},
            {"type": "cdp.drag", "position": "fixed", "x": 17, "y": 29, "x2": 43, "y2": 61,
             "space": "screen", "wait_sec": 0.34},
            {"type": "cdp.wait", "wait_sec": 0.56},
        ]
        updated = update(document, nodes)
        compiled = compile_doc(updated)
        self.assertEqual(compiled["condition_nodes"]["button"]["threshold"], 0.93)
        snapshot = ConditionSnapshot(matches={"button": MatchResult("button", 0.99, 321, 234)})
        self.assertIsNone(AutomationResolver(compile_doc(document)).resolve(snapshot))
        resolver = AutomationResolver(compiled)
        self.assertIsNone(resolver.resolve(ConditionSnapshot()))
        planned = resolver.resolve(snapshot)
        self.assertIsNotNone(planned)
        self.assertEqual(planned.kind, "sequence")
        self.assertEqual(planned.state, "EDITED")
        self.assertEqual(planned.reason, "Matched automation node Edited sequence")
        self.assertEqual(planned.wait_sec, 0.56)
        self.assertEqual(planned.inputs, [
            InputAction(kind="click", x=321, y=234, wait_sec=0.12),
            InputAction(kind="drag", x=17, y=29, x2=43, y2=61, wait_sec=0.34),
            InputAction(kind="wait", wait_sec=0.56),
        ])
        self.assertEqual(document, before)
        self.assertEqual(compiled, compile_doc(updated))

    def test_compound_node_exports_ordered_when_all_and_uses_first_hit_for_clicks(self):
        source = production()
        source["condition_nodes"].update({"banner": template("banner"), "footer": template("footer")})
        rule = source["automation_nodes"][0]
        rule.pop("condition")
        rule["enabled"] = True
        rule["when_all"] = ["button", "banner", "footer"]
        document = migrate(source)
        nodes = editor_nodes(document)
        self.assertFalse(nodes[0]["readonly"])
        self.assertEqual(nodes[0]["mode"], "all")
        self.assertEqual([condition["name"] for condition in nodes[0]["conditions"]],
                         ["button", "banner", "footer"])
        nodes[0]["conditions"][1]["threshold"] = 0.7
        updated = update(document, nodes)
        self.assertEqual(updated["condition_nodes"]["banner"]["threshold"], 0.7)
        self.assertEqual(updated["automation_nodes"][0]["when_all"], ["button", "banner", "footer"])
        resolver = AutomationResolver(compile_doc(updated))
        snapshot = ConditionSnapshot(matches={
            "button": MatchResult("button", 0.99, 321, 234),
            "banner": MatchResult("banner", 0.93, 10, 10),
            "footer": MatchResult("footer", 0.91, 500, 500),
        })
        planned = resolver.resolve(snapshot)
        self.assertEqual((planned.inputs[0].x, planned.inputs[0].y), (321, 234))
        partial = ConditionSnapshot(matches={
            "button": MatchResult("button", 0.99, 321, 234),
            "banner": MatchResult("banner", 0.93, 10, 10),
        })
        self.assertIsNone(resolver.resolve(partial))

    def test_match_anchor_migrates_and_falls_back_in_when_any(self):
        source = production()
        source["condition_nodes"].update({"banner": template("banner"), "footer": template("footer")})
        rule = source["automation_nodes"][0]
        rule.pop("condition")
        rule["enabled"] = True
        rule["when_all"] = ["button", "banner", "footer"]
        rule["match_anchor"] = "banner"
        document = migrate(source)
        resolver = AutomationResolver(compile_doc(document))
        snapshot = ConditionSnapshot(matches={
            "button": MatchResult("button", 0.99, 321, 234),
            "banner": MatchResult("banner", 0.93, 10, 10),
            "footer": MatchResult("footer", 0.91, 500, 500),
        })
        planned = resolver.resolve(snapshot)
        self.assertEqual((planned.inputs[0].x, planned.inputs[0].y), (10, 10))

        any_source = deepcopy(source)
        any_rule = any_source["automation_nodes"][0]
        any_rule.pop("when_all")
        any_rule["when_any"] = ["banner", "button"]
        any_document = migrate(any_source)
        any_resolver = AutomationResolver(compile_doc(any_document))
        fallback = any_resolver.resolve(ConditionSnapshot(matches={
            "button": MatchResult("button", 0.99, 321, 234),
        }))
        self.assertEqual((fallback.inputs[0].x, fallback.inputs[0].y), (321, 234))

    def test_input_source_anchor_offsets_and_all_matches(self):
        document = migrate(production())
        document["condition_nodes"].update({"banner": template("banner"), "footer": template("footer")})
        rule = document["automation_nodes"][0]
        rule.pop("condition")
        rule["enabled"] = True
        rule["when_all"] = ["button", "banner", "footer"]
        rule["input_nodes"] = [{
            "type": "cdp.click", "position": "match", "source": "banner",
            "anchor": "bottom_right", "offset_x": 2, "offset_y": -1, "wait_sec": 0.1,
        }]
        snapshot = ConditionSnapshot(matches={
            "button": MatchResult("button", 0.99, 50, 60, left=40, top=50, width=21, height=21),
            "banner": MatchResult("banner", 0.93, 13, 22, left=10, top=20, width=8, height=6),
            "footer": MatchResult("footer", 0.91, 500, 500, left=490, top=490, width=21, height=21),
        })
        planned = AutomationResolver(compile_doc(document)).resolve(snapshot)
        self.assertEqual((planned.inputs[0].x, planned.inputs[0].y), (19, 24))

        rule["input_nodes"][0].update({"source": "*", "anchor": "top_left"})
        rule["input_nodes"][0].pop("offset_x")
        rule["input_nodes"][0].pop("offset_y")
        planned = AutomationResolver(compile_doc(document)).resolve(snapshot)
        self.assertEqual(
            [(item.x, item.y) for item in planned.inputs],
            [(40, 50), (10, 20), (490, 490)],
        )

    def test_drag_endpoints_can_come_from_different_matches(self):
        document = migrate(production())
        document["condition_nodes"]["banner"] = template("banner")
        rule = document["automation_nodes"][0]
        rule.pop("condition")
        rule["enabled"] = True
        rule["when_all"] = ["button", "banner"]
        rule["input_nodes"] = [{
            "type": "cdp.drag", "position": "match", "source": "button", "anchor": "center",
            "end_position": "match", "end_source": "banner", "end_anchor": "top_right",
            "wait_sec": 0.2,
        }]
        snapshot = ConditionSnapshot(matches={
            "button": MatchResult("button", 0.99, 50, 60, left=40, top=50, width=21, height=21),
            "banner": MatchResult("banner", 0.93, 115, 205, left=100, top=200, width=30, height=10),
        })
        planned = AutomationResolver(compile_doc(document)).resolve(snapshot)
        self.assertEqual(
            (planned.inputs[0].x, planned.inputs[0].y, planned.inputs[0].x2, planned.inputs[0].y2),
            (50, 60, 129, 200),
        )

    def test_input_source_validation(self):
        document = migrate(production())
        document["condition_nodes"]["banner"] = template("banner")
        document["condition_nodes"]["flag"] = {"type": "white_badge", "roi": [1, 2, 3, 4]}
        rule = document["automation_nodes"][0]
        rule.pop("condition")
        rule["when_all"] = ["button", "flag", "banner"]
        rule["input_nodes"] = [{"type": "cdp.click", "position": "match", "source": "flag"}]
        with self.assertRaisesRegex(ValueError, "provide a match position"):
            compile_doc(document)
        rule["input_nodes"][0]["source"] = "missing"
        with self.assertRaisesRegex(ValueError, "must reference one of the node's conditions"):
            validate(document)
        rule["input_nodes"][0] = {
            "type": "cdp.drag", "position": "match", "source": "*",
            "end_position": "fixed", "x2": 0, "y2": 0,
        }
        with self.assertRaisesRegex(ValueError, "only supported for click inputs"):
            validate(document)
        rule["input_nodes"][0] = {
            "type": "cdp.drag", "position": "fixed", "x": 0, "y": 0,
            "end_position": "match", "end_source": "*",
        }
        with self.assertRaisesRegex(ValueError, "only supported for click inputs"):
            validate(document)

    def test_v4_match_anchor_migrates_to_input_source(self):
        document = migrate(production())
        document["condition_nodes"]["banner"] = template("banner")
        document["version"] = 4
        rule = document["automation_nodes"][0]
        rule.pop("condition")
        rule["when_all"] = ["button", "banner"]
        rule["match_anchor"] = "banner"
        rule["input_nodes"] = [{"type": "cdp.click", "position": "match"}]
        migrated = migrate(document)
        self.assertEqual(migrated["version"], 5)
        self.assertNotIn("match_anchor", migrated["automation_nodes"][0])
        self.assertEqual(migrated["automation_nodes"][0]["input_nodes"][0]["source"], "banner")

    def test_v4_match_anchor_is_preserved_on_unknown_inputs_as_source(self):
        document = migrate(production())
        document["version"] = 4
        document["condition_nodes"]["banner"] = template("banner")
        rule = document["automation_nodes"][0]
        rule.pop("condition")
        rule["when_all"] = ["button", "banner"]
        rule["match_anchor"] = "banner"
        rule["input_nodes"] = [{"type": "future_gesture", "position": "match", "payload": [1, 2]}]
        migrated = migrate(document)
        self.assertEqual(migrated["automation_nodes"][0]["input_nodes"][0]["source"], "banner")
        self.assertEqual(validate(migrated), migrated)

    def test_compound_editing_adds_conditions_and_rejects_inconsistent_single_mode(self):
        document = migrate({"condition_nodes": {"button": template()}})
        nodes = editor_nodes(document)
        self.assertEqual(nodes[0]["mode"], "single")
        nodes[0]["mode"] = "any"
        nodes[0]["conditions"].append({"name": "extra", **template("extra")})
        updated = update(document, nodes)
        rule = updated["automation_nodes"][0]
        self.assertEqual(rule["id"], nodes[0]["id"])
        self.assertEqual(rule["when_any"], ["button", "extra"])
        projected = editor_nodes(updated)[0]
        self.assertEqual(projected["mode"], "any")
        self.assertEqual([condition["name"] for condition in projected["conditions"]], ["button", "extra"])
        nodes[0]["mode"] = "single"
        with self.assertRaisesRegex(ValueError, "Single mode"):
            update(document, nodes)


if __name__ == "__main__":
    unittest.main()
