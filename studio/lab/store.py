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
    references,
    rule_issue,
    validate_document,
    validate_input,
)
from studio.node_types import node_type


def editor_nodes(document: dict[str, Any]) -> list[dict[str, Any]]:
    nodes = []
    conditions = document["condition_nodes"]
    counts = {name: sum(name in references(rule) for rule in document["automation_nodes"]) for name in conditions}

    def project(name: str, rule: dict[str, Any] | None = None) -> dict[str, Any]:
        raw = conditions[name]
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
        if rule:
            problem = problem or rule_issue(rule)
            if "condition" not in rule:
                problem = problem or "组合条件暂为只读，保留原始条件组合与动作顺序"
        if counts[name] > 1:
            problem = problem or "此条件被多个自动化节点共享，暂为只读"
        return {
            "id": rule["id"] if rule else raw.get("editor_id", f"condition_{name}"),
            "name": rule.get("name", name) if rule else raw.get("label", name),
            "enabled": rule.get("enabled", True) if rule else raw.get("enabled", True),
            "state": rule.get("state", "") if rule else "",
            "condition": condition,
            "input_nodes": deepcopy(rule.get("input_nodes", [])) if rule else [],
            "readonly": bool(problem),
            "readonly_reason": problem or "",
            "definition": {"condition": deepcopy(raw), "automation": deepcopy(rule)} if problem else None,
        }

    for rule in document["automation_nodes"]:
        nodes.append(project(references(rule)[0], rule))
    for name in conditions:
        if not counts[name]:
            nodes.append(project(name))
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
            updated_rules.append(rules[node_id]) if node_id in rules else None
            seen_conditions.update(references(rules[node_id]) if node_id in rules else [original["condition"]["name"]])
            continue
        if not isinstance(node.get("condition"), dict):
            raise ValueError("Each match node requires a condition")
        name = identifier(node["condition"].get("name"))
        if not isinstance(node.get("name"), str) or not node["name"].strip():
            raise ValueError("Node name is required")
        if not isinstance(node.get("enabled", True), bool):
            raise ValueError("enabled must be boolean")
        if original and name != original["condition"]["name"]:
            raise ValueError("Condition IDs are immutable; rename the display name instead")
        if not original and name in result["condition_nodes"]:
            raise ValueError("Condition IDs must be unique")
        if name in seen_conditions:
            raise ValueError("Conflicting edits to a shared condition")
        seen_conditions.add(name)
        if original:
            for key, value in node["condition"].items():
                if key != "name" and value != original["condition"].get(key):
                    result["condition_nodes"][name][key] = deepcopy(value)
        else:
            condition = deepcopy(node["condition"])
            condition.pop("name")
            condition["editor_id"] = node_id
            result["condition_nodes"][name] = condition
        condition = result["condition_nodes"][name]
        descriptor = node_type(str(condition.get("type", "template_match")))
        problem = condition_issue(condition)
        if problem or descriptor is None or not descriptor.editable:
            raise ValueError(problem or "Condition type is not editable in this workspace")
        raw_inputs = node.get("input_nodes", [])
        if not isinstance(raw_inputs, list):
            raise ValueError("input_nodes must be a list")
        if node_id in rules or raw_inputs:
            rule = deepcopy(rules.get(node_id, {"id": node_id, "condition": name}))
            for key in ("name", "enabled", "state", "input_nodes"):
                if not original or node.get(key) != original.get(key) or node_id not in rules:
                    rule[key] = deepcopy(node.get(key, [] if key == "input_nodes" else ""))
            rule["input_nodes"] = [validate_input(item) for item in rule.get("input_nodes", [])]
            problem = rule_issue(rule)
            if problem:
                raise ValueError(problem)
            updated_rules.append(rule)
        elif original is None or node["name"] != original["name"]:
            condition["label"] = node["name"]
        if node_id not in rules and (original is None or node["enabled"] != original["enabled"]):
            condition["enabled"] = node["enabled"]
    for node_id, original in originals.items():
        if node_id in seen_ids:
            continue
        if original["readonly"]:
            raise ValueError("Read-only nodes cannot be deleted in this editor")
        name = original["condition"]["name"]
        if name not in seen_conditions:
            result["condition_nodes"].pop(name, None)
    result["automation_nodes"] = updated_rules
    missing = (production_conditions or set()) - set(result["condition_nodes"])
    if missing:
        raise ValueError(f"Production conditions cannot be deleted from a draft: {', '.join(sorted(missing))}")
    return validate_document(result, rule_keys=rule_keys)


def migrate_workspace(
    data: Any, config: dict[str, Any], *, rule_keys: Iterable[str] = ()
) -> dict[str, Any]:
    if isinstance(data, dict) and data.get("version") == VERSION:
        return validate_document(data, rule_keys=rule_keys)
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
            document["automation_nodes"].append(rule)
        else:
            unknown = set(node) - {"id", "name", "enabled", "state", "condition", "input_nodes"}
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
