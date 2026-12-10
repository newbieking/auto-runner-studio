"""Workspace persistence and an editable projection of the shared node contract."""

from __future__ import annotations

from copy import deepcopy
import hashlib
import json
from pathlib import Path
from typing import Any, Iterable
from uuid import uuid4

from studio.contract import (
    VERSION,
    compile_document,
    condition_issue,
    identifier,
    migrate_config,
    migrate_rule_anchor,
    migrate_rule_inputs,
    references,
    rule_issue,
    validate_document,
)
from studio.input_types import validate_input
from studio.node_types import node_type


def _condition_view(
    name: str,
    raw: dict[str, Any],
    document: dict[str, Any],
) -> tuple[dict[str, Any], str | None]:
    condition = deepcopy(raw)
    condition["name"] = name
    condition.setdefault("type", "template_match")
    condition.setdefault("test_screenshots", [])
    descriptor = node_type(str(condition["type"]))
    problem = condition_issue(raw)
    if descriptor is not None:
        for spec in descriptor.fields:
            if spec.key in condition:
                continue
            default = spec.default
            if callable(default):
                default = default(raw, document)
            elif spec.config_default:
                configured = document["config"].get(spec.config_default)
                if configured is not None:
                    default = configured
            condition[spec.key] = deepcopy(default)
        if not problem and not descriptor.editable:
            problem = descriptor.description or f"节点类型 {descriptor.id} 暂不支持在工作台中编辑"
    return condition, problem


def editor_nodes(document: dict[str, Any]) -> list[dict[str, Any]]:
    nodes = []
    conditions = document["condition_nodes"]
    counts = {name: sum(name in references(rule) for rule in document["automation_nodes"]) for name in conditions}

    def project(names: list[str], rule: dict[str, Any] | None = None) -> dict[str, Any]:
        drafts = []
        problem = rule_issue(rule, document["platform"], conditions) if rule is not None else None
        for name in names:
            condition, issue = _condition_view(name, conditions[name], document)
            problem = problem or issue
            if counts[name] > 1:
                problem = problem or "此条件被多个自动化节点共享，暂为只读"
            drafts.append(condition)
        mode = "single"
        if rule is not None and "condition" not in rule:
            mode = "all" if "when_all" in rule else "any"
        first = conditions[names[0]]
        return {
            "id": rule["id"] if rule else first.get("editor_id", f"condition_{names[0]}"),
            "name": rule.get("name", names[0]) if rule else first.get("label", names[0]),
            "enabled": rule.get("enabled", True) if rule else first.get("enabled", True),
            "state": rule.get("state", "") if rule else "",
            "mode": mode,
            "conditions": drafts,
            "input_nodes": deepcopy(rule.get("input_nodes", [])) if rule else [],
            "readonly": bool(problem),
            "readonly_reason": problem or "",
            "definition": {
                "conditions": [deepcopy(conditions[name]) for name in names],
                "automation": deepcopy(rule),
            } if problem else None,
        }

    for rule in document["automation_nodes"]:
        nodes.append(project(list(references(rule)), rule))
    for name in conditions:
        if not counts[name]:
            nodes.append(project([name]))
    return nodes


def update_workspace(
    document: dict[str, Any],
    nodes: Any,
    *,
    production_conditions: set[str] | None = None,
    rule_keys: Iterable[str] = (),
) -> dict[str, Any]:
    if not isinstance(nodes, list):
        raise ValueError("Workspace nodes must be a list")
    result = deepcopy(document)
    originals = {node["id"]: node for node in editor_nodes(document)}
    rules = {rule["id"]: rule for rule in result["automation_nodes"]}
    seen_ids = set()
    seen_conditions = set()
    updated_rules = []
    for node in nodes:
        if not isinstance(node, dict):
            raise ValueError("Node must be an object")
        node_id = identifier(node.get("id"))
        if node_id in seen_ids:
            raise ValueError("Node IDs must be unique")
        seen_ids.add(node_id)
        original = originals.get(node_id)
        if original and original["readonly"]:
            if node != original:
                raise ValueError("Read-only nodes must remain unchanged")
            if node_id in rules:
                updated_rules.append(rules[node_id])
            seen_conditions.update(condition["name"] for condition in original["conditions"])
            continue
        mode = node.get("mode", "single")
        if mode not in ("single", "all", "any"):
            raise ValueError("Condition mode must be single, all, or any")
        drafts = node.get("conditions")
        if not isinstance(drafts, list) or not drafts:
            raise ValueError("Each match node requires at least one condition")
        if mode == "single" and len(drafts) != 1:
            raise ValueError("Single mode requires exactly one condition")
        names = []
        for draft in drafts:
            if not isinstance(draft, dict):
                raise ValueError("Each condition must be an object")
            name = identifier(draft.get("name"))
            if name in names:
                raise ValueError("Condition IDs must be unique")
            names.append(name)
        if not isinstance(node.get("name"), str) or not node["name"].strip():
            raise ValueError("Node name is required")
        if not isinstance(node.get("enabled", True), bool):
            raise ValueError("enabled must be boolean")
        if original:
            allowed = {condition["name"] for condition in original["conditions"]}
            if allowed.isdisjoint(names):
                raise ValueError("Condition IDs are immutable; rename the display name instead")
        for name in names:
            if original is None or name not in {condition["name"] for condition in original["conditions"]}:
                if name in result["condition_nodes"]:
                    raise ValueError("Condition IDs must be unique")
        if seen_conditions.intersection(names):
            raise ValueError("Conflicting edits to a shared condition")
        for draft in drafts:
            name = identifier(draft.get("name"))
            old = None
            if original:
                old = next((condition for condition in original["conditions"] if condition["name"] == name), None)
            if old is not None:
                for key, value in draft.items():
                    if key != "name" and value != old.get(key):
                        result["condition_nodes"][name][key] = deepcopy(value)
            else:
                condition = deepcopy(draft)
                condition.pop("name")
                condition["editor_id"] = node_id
                result["condition_nodes"][name] = condition
            condition = result["condition_nodes"][name]
            descriptor = node_type(str(condition.get("type", "template_match")))
            problem = condition_issue(condition)
            if problem or descriptor is None or not descriptor.editable:
                raise ValueError(problem or "Condition type is not editable in this workspace")
        seen_conditions.update(names)
        raw_inputs = node.get("input_nodes", [])
        if not isinstance(raw_inputs, list):
            raise ValueError("input_nodes must be a list")
        if node_id in rules or raw_inputs or mode != "single":
            rule = deepcopy(rules.get(node_id, {"id": node_id}))
            for key in ("condition", "when_all", "when_any"):
                rule.pop(key, None)
            if mode == "single":
                rule["condition"] = names[0]
            elif mode == "all":
                rule["when_all"] = list(names)
            else:
                rule["when_any"] = list(names)
            defaults = {"name": node["name"], "enabled": node.get("enabled", True), "state": node.get("state", "")}
            for key in ("name", "enabled", "state"):
                if original is None or node_id not in rules or node.get(key) != original.get(key):
                    rule[key] = deepcopy(defaults[key])
            rule["input_nodes"] = [validate_input(item, result["platform"]) for item in raw_inputs]
            problem = rule_issue(rule, result["platform"], result["condition_nodes"])
            if problem:
                raise ValueError(problem)
            updated_rules.append(rule)
        elif original is None or node["name"] != original["name"]:
            result["condition_nodes"][names[0]]["label"] = node["name"]
        if node_id not in rules and (original is None or node["enabled"] != original["enabled"]):
            result["condition_nodes"][names[0]]["enabled"] = node["enabled"]
    for node_id, original in originals.items():
        if node_id in seen_ids:
            continue
        if original["readonly"]:
            raise ValueError("Read-only nodes cannot be deleted in this editor")
    result["automation_nodes"] = updated_rules
    for name in list(result["condition_nodes"]):
        if name not in seen_conditions:
            result["condition_nodes"].pop(name)
    missing = (production_conditions or set()) - set(result["condition_nodes"])
    if missing:
        raise ValueError(f"Production conditions cannot be deleted from a draft: {', '.join(sorted(missing))}")
    return validate_document(result, rule_keys=rule_keys)


def migrate_workspace(
    data: Any, config: dict[str, Any], *, rule_keys: Iterable[str] = ()
) -> dict[str, Any]:
    if isinstance(data, dict) and data.get("version") == VERSION:
        return validate_document(data, rule_keys=rule_keys)
    if isinstance(data, dict) and data.get("version") in (3, 4):
        return migrate_config(data, rule_keys=rule_keys)
    if isinstance(data, list):
        if any(not isinstance(item, dict) or "condition" not in item for item in data):
            raise ValueError("Legacy review lists require explicit manual migration")
        records = data
    elif isinstance(data, dict) and data.get("version") == 2:
        records = data.get("nodes")
        if not isinstance(records, list):
            raise ValueError("Legacy workspace nodes must be a list")
    else:
        raise ValueError("Unsupported workspace version; refusing to replace the draft")
    document = migrate_config(config, rule_keys=rule_keys)
    seen = set()
    for node in records:
        if not isinstance(node, dict) or not isinstance(node.get("condition"), dict):
            raise ValueError("Invalid legacy match node")
        condition = deepcopy(node["condition"])
        name = identifier(condition.pop("name", None))
        if name in seen:
            raise ValueError("Legacy condition IDs must be unique")
        seen.add(name)
        existing = document["condition_nodes"].get(name, {})
        document["condition_nodes"][name] = {**existing, **condition}
        candidates = [rule for rule in document["automation_nodes"] if name in references(rule)]
        if candidates and node.get("input_nodes"):
            raise ValueError(f"Legacy draft and production both define actions for {name}; resolve explicitly")
        if not candidates:
            rule = {key: deepcopy(value) for key, value in node.items() if key != "condition"}
            rule["id"] = identifier(node.get("id"))
            rule["condition"] = name
            migrate_rule_inputs(rule)
            migrate_rule_anchor(rule)
            document["automation_nodes"].append(rule)
        else:
            unknown = set(node) - {"id", "name", "enabled", "state", "condition", "input_nodes", "match_anchor"}
            if unknown:
                raise ValueError(f"Cannot merge legacy node extensions for {name}")
    return validate_document(document, rule_keys=rule_keys)


def load_workspace(
    path: Path, config: dict[str, Any], *, rule_keys: Iterable[str] = ()
) -> dict[str, Any]:
    if not path.exists():
        return migrate_config(config, rule_keys=rule_keys)
    return migrate_workspace(json.loads(path.read_text(encoding="utf-8")), config, rule_keys=rule_keys)


def workspace_revision(path: Path, config: dict[str, Any]) -> str:
    body = path.read_bytes() if path.exists() else b""
    return hashlib.sha256(body + json.dumps(config, sort_keys=True).encode()).hexdigest()


def save_workspace(
    path: Path,
    document: dict[str, Any],
    *,
    source_config: dict[str, Any] | None = None,
    rule_keys: Iterable[str] = (),
) -> None:
    validated = validate_document(document, rule_keys=rule_keys)
    body = (json.dumps(validated, ensure_ascii=False, indent=2, allow_nan=False) + "\n").encode("utf-8")
    path.parent.mkdir(parents=True, exist_ok=True)
    if source_config is not None:
        snapshot = (json.dumps(source_config, ensure_ascii=False, indent=2, allow_nan=False) + "\n").encode("utf-8")
        history = path.parent / ".history"
        history.mkdir(exist_ok=True)
        backup = history / f"production.{hashlib.sha256(snapshot).hexdigest()}.json"
        if not backup.exists():
            with backup.open("xb") as handle:
                handle.write(snapshot)
    if path.exists():
        original = path.read_bytes()
        if original == body:
            return
        history = path.parent / ".history"
        history.mkdir(exist_ok=True)
        backup = history / f"{path.name}.{hashlib.sha256(original).hexdigest()}.json"
        if not backup.exists():
            with backup.open("xb") as handle:
                handle.write(original)
    temporary = path.with_name(f".{path.name}.{uuid4().hex}.tmp")
    try:
        temporary.write_bytes(body)
        temporary.replace(path)
    finally:
        temporary.unlink(missing_ok=True)


def export_config(document: dict[str, Any], *, rule_keys: Iterable[str] = ()) -> dict[str, Any]:
    compile_document(document, rule_keys=rule_keys)
    return validate_document(document, rule_keys=rule_keys)


def asset_references(config: dict[str, Any], document: dict[str, Any]) -> dict[str, set[str]]:
    result: dict[str, set[str]] = {"template": set(), "screenshot": set()}

    def visit(value: Any) -> None:
        if isinstance(value, dict):
            for key, item in value.items():
                if key == "template" and isinstance(item, str):
                    result["template"].add(item if item.lower().endswith(".png") else f"{item}.png")
                elif key == "screenshot" and isinstance(item, str):
                    result["screenshot"].add(item)
                else:
                    visit(item)
        elif isinstance(value, list):
            for item in value:
                visit(item)

    visit(config)
    visit(document)
    return result
