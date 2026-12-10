"""Shared, versioned node contract and runtime compilation."""

from __future__ import annotations

from copy import deepcopy
import hashlib
import json
from typing import Any, Iterable

from studio.node_types import node_type
from studio.schema import finite_number, identifier, integer

VERSION = 3
RULE_FIELDS = {"id", "name", "enabled", "state", "condition", "when_all", "when_any", "input_nodes"}
INPUT_FIELDS = {"name", "action", "enabled", "wait_sec", "space", "position", "x", "y", "x2", "y2", "end_position"}


def validate_condition(value: Any) -> dict[str, Any]:
    if not isinstance(value, dict):
        raise ValueError("Condition must be an object")
    descriptor = node_type(str(value.get("type", "template_match")))
    if descriptor is None:
        return deepcopy(value)
    return descriptor.normalize(value)


def validate_input(value: Any) -> dict[str, Any]:
    if not isinstance(value, dict):
        raise ValueError("Input must be an object")
    result = deepcopy(value)
    if result.get("action", "click") not in ("click", "drag", "wait"):
        return result
    if "enabled" in result and not isinstance(result["enabled"], bool):
        raise ValueError("enabled must be boolean")
    if "wait_sec" in result:
        result["wait_sec"] = finite_number(result["wait_sec"])
        if result["wait_sec"] < 0:
            raise ValueError("Input wait cannot be negative")
    if "space" in result and result["space"] not in ("ref", "layout", "screen"):
        raise ValueError("Coordinate space must be ref, layout, or screen")
    if result.get("action", "click") in ("click", "drag"):
        if result.get("position", "match") not in ("match", "fixed"):
            raise ValueError("Input position must be match or fixed")
        if result.get("position", "match") == "fixed":
            for key in ("x", "y"):
                if key not in result:
                    raise ValueError(f"Fixed input requires {key}")
                result[key] = integer(result[key])
    if result.get("action") == "drag":
        for key in ("x2", "y2"):
            if key not in result:
                raise ValueError(f"Drag input requires {key}")
            result[key] = integer(result[key])
    return result


def references(rule: dict[str, Any]) -> list[str]:
    if "condition" in rule:
        return [rule["condition"]]
    return list(rule.get("when_all", rule.get("when_any", [])))


def condition_issue(condition: dict[str, Any]) -> str | None:
    kind = str(condition.get("type", "template_match"))
    descriptor = node_type(kind)
    if descriptor is None:
        return f"Unsupported condition type: {kind}"
    extra = set(condition) - descriptor.allowed_fields
    return f"Unsupported condition fields: {', '.join(sorted(extra))}" if extra else None


def rule_issue(rule: dict[str, Any]) -> str | None:
    extra = set(rule) - RULE_FIELDS
    if extra:
        return f"Unsupported rule fields: {', '.join(sorted(extra))}"
    for item in rule.get("input_nodes", []):
        if item.get("action", "click") not in ("click", "drag", "wait"):
            return f"Unsupported input action: {item.get('action')}"
        if set(item) - INPUT_FIELDS:
            return "Unsupported input fields"
        if item.get("end_position", "fixed") != "fixed":
            return "Unsupported drag endpoint"
    return None


def _plugin_rules(config: dict[str, Any], rule_keys: Iterable[str]) -> list[dict[str, Any]]:
    rules: list[dict[str, Any]] = []
    for key in rule_keys:
        value = config.get(key, [])
        if isinstance(value, list):
            rules.extend(rule for rule in value if isinstance(rule, dict))
    return rules


def validate_document(document: Any, *, rule_keys: Iterable[str] = ()) -> dict[str, Any]:
    if not isinstance(document, dict) or document.get("version") != VERSION:
        raise ValueError("Unsupported node contract version; explicit migration is required")
    result = deepcopy(document)
    if set(result) != {"version", "config", "condition_nodes", "automation_nodes"}:
        raise ValueError("Unexpected node contract fields")
    if not isinstance(result["config"], dict) or {"condition_nodes", "automation_nodes", "version"} & set(result["config"]):
        raise ValueError("Invalid base configuration")
    if not isinstance(result["condition_nodes"], dict) or not isinstance(result["automation_nodes"], list):
        raise ValueError("Invalid node collections")
    for name, condition in result["condition_nodes"].items():
        identifier(name)
        result["condition_nodes"][name] = validate_condition(condition)
    ids = set()
    for rule in result["automation_nodes"]:
        if not isinstance(rule, dict):
            raise ValueError("Automation node must be an object")
        rule_id = identifier(rule.get("id"))
        if rule_id in ids:
            raise ValueError("Node IDs must be unique")
        ids.add(rule_id)
        if "enabled" in rule and not isinstance(rule["enabled"], bool):
            raise ValueError("enabled must be boolean")
        selectors = [key for key in ("condition", "when_all", "when_any") if key in rule]
        if len(selectors) != 1:
            raise ValueError("Each node requires exactly one condition selector")
        if selectors[0] != "condition":
            names = rule[selectors[0]]
            if not isinstance(names, list) or not names:
                raise ValueError("Compound conditions must be non-empty lists")
        for name in references(rule):
            identifier(name)
            if name not in result["condition_nodes"]:
                raise ValueError(f"Node {rule_id} references missing condition: {name}")
        if not isinstance(rule.get("input_nodes", []), list):
            raise ValueError("input_nodes must be a list")
        rule["input_nodes"] = [validate_input(item) for item in rule.get("input_nodes", [])]
    referenced = {name for rule in result["automation_nodes"] for name in references(rule)}
    for name, condition in result["condition_nodes"].items():
        if "editor_id" in condition:
            identifier(condition["editor_id"])
        if name not in referenced:
            node_id = identifier(condition.get("editor_id", f"condition_{name}"))
            if node_id in ids:
                raise ValueError("Node IDs must be unique")
            ids.add(node_id)
    for rule in _plugin_rules(result["config"], rule_keys):
        for name in references(rule) + ([rule["target"]] if "target" in rule else []):
            if name not in result["condition_nodes"]:
                raise ValueError(f"Configured rule references missing condition: {name}")
    return result


def migrate_config(config: dict[str, Any], *, rule_keys: Iterable[str] = ()) -> dict[str, Any]:
    if "version" in config:
        return validate_document(config, rule_keys=rule_keys)
    base = deepcopy(config)
    conditions = base.pop("condition_nodes", {})
    for name, condition in conditions.items():
        descriptor = node_type(str(condition.get("type", "template_match")))
        if descriptor is not None and descriptor.implied_template:
            condition.setdefault("template", name)
    rules = base.pop("automation_nodes", [])
    for index, rule in enumerate(rules):
        fingerprint = hashlib.sha256(json.dumps(rule, sort_keys=True).encode()).hexdigest()[:16]
        rule.setdefault("id", f"automation_{index}_{fingerprint}")
    return validate_document(
        {"version": VERSION, "config": base, "condition_nodes": conditions, "automation_nodes": rules},
        rule_keys=rule_keys,
    )


def _provides_match_position(condition: dict[str, Any]) -> bool:
    descriptor = node_type(str(condition.get("type", "template_match")))
    return bool(descriptor is not None and descriptor.provides_match_position)


def compile_document(document: dict[str, Any], *, rule_keys: Iterable[str] = ()) -> dict[str, Any]:
    document = validate_document(document, rule_keys=rule_keys)
    for name, condition in document["condition_nodes"].items():
        problem = condition_issue(condition)
        if problem:
            raise ValueError(f"Cannot publish condition {name}: {problem}")
    for rule in document["automation_nodes"]:
        problem = rule_issue(rule)
        if problem:
            raise ValueError(f"Cannot publish node {rule['id']}: {problem}")
        matches = any(_provides_match_position(document["condition_nodes"][name]) for name in references(rule))
        for item in rule["input_nodes"]:
            if item.get("enabled", True) and item.get("action", "click") in ("click", "drag") and item.get("position", "match") == "match" and not matches:
                raise ValueError(f"Node {rule['id']} requires a template position")
    result = deepcopy(document["config"])
    result["condition_nodes"] = document["condition_nodes"]
    for condition in result["condition_nodes"].values():
        condition.pop("test_screenshots", None)
        condition.pop("label", None)
        condition.pop("editor_id", None)
    result["automation_nodes"] = document["automation_nodes"]
    return result


def compile_config(source: dict[str, Any], *, rule_keys: Iterable[str] = ()) -> dict[str, Any]:
    return compile_document(migrate_config(source, rule_keys=rule_keys), rule_keys=rule_keys)
