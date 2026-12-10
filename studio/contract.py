"""Shared, versioned node contract and runtime compilation."""

from __future__ import annotations

from copy import deepcopy
import hashlib
import json
from typing import Any, Iterable

from studio.input_types import SOURCE_ALL, input_issue, input_type, normalize_input
from studio.node_types import node_type
from studio.platforms import platform_available
from studio.schema import identifier

VERSION = 5
RULE_FIELDS = {"id", "name", "enabled", "state", "condition", "when_all", "when_any", "input_nodes"}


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


def _source_issue(
    source: Any,
    rule: dict[str, Any],
    condition_nodes: dict[str, Any] | None,
    *,
    allow_all: bool,
    check_positions: bool,
) -> str | None:
    if not isinstance(source, str):
        return "Input source must be a condition name"
    if source == SOURCE_ALL:
        if not allow_all:
            return "All-match source is only supported for click inputs"
        if check_positions and condition_nodes is not None and not any(
            _provides_match_position(condition_nodes[name])
            for name in references(rule)
            if isinstance(condition_nodes.get(name), dict)
        ):
            return "Input requires a condition that provides a match position"
        return None
    if source and source not in references(rule):
        return "Input source must reference one of the node's conditions"
    if check_positions and source and condition_nodes is not None:
        condition = condition_nodes.get(source)
        if not isinstance(condition, dict) or not _provides_match_position(condition):
            return "Input source must provide a match position"
    if check_positions and not source and condition_nodes is not None:
        if not any(
            _provides_match_position(condition_nodes[name])
            for name in references(rule)
            if isinstance(condition_nodes.get(name), dict)
        ):
            return "Input requires a condition that provides a match position"
    return None


def input_source_issue(
    item: dict[str, Any],
    rule: dict[str, Any],
    condition_nodes: dict[str, Any] | None = None,
    *,
    check_positions: bool = False,
) -> str | None:
    descriptor = input_type(str(item.get("type", "")))
    if descriptor is None or descriptor.action not in ("click", "drag"):
        return None
    if str(item.get("position", "match")) == "match":
        problem = _source_issue(
            item.get("source", ""),
            rule,
            condition_nodes,
            allow_all=descriptor.action == "click",
            check_positions=check_positions,
        )
        if problem:
            return problem
    if descriptor.action == "drag" and str(item.get("end_position", "fixed")) == "match":
        problem = _source_issue(
            item.get("end_source", ""),
            rule,
            condition_nodes,
            allow_all=False,
            check_positions=check_positions,
        )
        if problem:
            return problem
    return None


def rule_issue(
    rule: dict[str, Any],
    platform: str,
    condition_nodes: dict[str, Any] | None = None,
    *,
    check_positions: bool = False,
) -> str | None:
    extra = set(rule) - RULE_FIELDS
    if extra:
        return f"Unsupported rule fields: {', '.join(sorted(extra))}"
    for item in rule.get("input_nodes", []):
        problem = input_issue(item, platform)
        if problem:
            return problem
        problem = input_source_issue(
            item, rule, condition_nodes, check_positions=check_positions
        )
        if problem:
            return problem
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
    if not isinstance(result.get("platform"), str):
        raise ValueError("platform is required")
    if set(result) != {"version", "platform", "config", "condition_nodes", "automation_nodes"}:
        raise ValueError("Unexpected node contract fields")
    result["platform"] = identifier(result["platform"])
    if not isinstance(result["config"], dict) or {"condition_nodes", "automation_nodes", "version", "platform"} & set(result["config"]):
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
        rule["input_nodes"] = [
            normalize_input(item, result["platform"], strict=False)
            for item in rule.get("input_nodes", [])
        ]
        for item in rule["input_nodes"]:
            problem = input_source_issue(item, rule, result["condition_nodes"])
            if problem:
                raise ValueError(f"Node {rule_id}: {problem}")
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


def validate_condition(value: Any) -> dict[str, Any]:
    if not isinstance(value, dict):
        raise ValueError("Condition must be an object")
    descriptor = node_type(str(value.get("type", "template_match")))
    if descriptor is None:
        return deepcopy(value)
    return descriptor.normalize(value)


def migrate_rule_inputs(rule: dict[str, Any]) -> None:
    for item in rule.get("input_nodes", []):
        if not isinstance(item, dict):
            continue
        if "type" not in item:
            action = item.pop("action", "click")
            item["type"] = f"cdp.{action}" if action in ("click", "drag", "wait") else str(action)
        item.pop("end_position", None)


def migrate_rule_anchor(rule: dict[str, Any]) -> None:
    anchor = rule.pop("match_anchor", "")
    if not isinstance(anchor, str) or not anchor:
        return
    for item in rule.get("input_nodes", []):
        if not isinstance(item, dict) or item.get("position", "match") != "match":
            continue
        descriptor = input_type(str(item.get("type", "")))
        if descriptor is not None and descriptor.action not in ("click", "drag"):
            continue
        if "source" not in item:
            item["source"] = anchor


def _migrate_v3(document: dict[str, Any]) -> dict[str, Any]:
    result = deepcopy(document)
    result["version"] = 4
    result["platform"] = "cdp"
    for rule in result.get("automation_nodes", []):
        if isinstance(rule, dict):
            migrate_rule_inputs(rule)
    return result


def _migrate_v4(document: dict[str, Any]) -> dict[str, Any]:
    result = deepcopy(document)
    result["version"] = VERSION
    for rule in result.get("automation_nodes", []):
        if isinstance(rule, dict):
            migrate_rule_anchor(rule)
    return result


def migrate_config(config: dict[str, Any], *, rule_keys: Iterable[str] = ()) -> dict[str, Any]:
    if not isinstance(config, dict):
        raise ValueError("Node contract must be an object")
    if config.get("version") == VERSION:
        return validate_document(config, rule_keys=rule_keys)
    if config.get("version") == 4:
        return validate_document(_migrate_v4(config), rule_keys=rule_keys)
    if config.get("version") == 3:
        return validate_document(_migrate_v4(_migrate_v3(config)), rule_keys=rule_keys)
    if "version" in config:
        raise ValueError("Unsupported node contract version; explicit migration is required")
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
        migrate_rule_inputs(rule)
    return validate_document(
        _migrate_v4(
            {
                "version": 4,
                "platform": "cdp",
                "config": base,
                "condition_nodes": conditions,
                "automation_nodes": rules,
            }
        ),
        rule_keys=rule_keys,
    )


def _provides_match_position(condition: dict[str, Any]) -> bool:
    descriptor = node_type(str(condition.get("type", "template_match")))
    return bool(descriptor is not None and descriptor.provides_match_position)


def compile_document(document: dict[str, Any], *, rule_keys: Iterable[str] = ()) -> dict[str, Any]:
    document = validate_document(document, rule_keys=rule_keys)
    if not platform_available(document["platform"]):
        raise ValueError(f"Unsupported platform: {document['platform']}")
    for name, condition in document["condition_nodes"].items():
        problem = condition_issue(condition)
        if problem:
            raise ValueError(f"Cannot publish condition {name}: {problem}")
    for rule in document["automation_nodes"]:
        problem = rule_issue(
            rule, document["platform"], document["condition_nodes"], check_positions=True
        )
        if problem:
            raise ValueError(f"Cannot publish node {rule['id']}: {problem}")
    result = deepcopy(document["config"])
    result["platform"] = document["platform"]
    result["condition_nodes"] = document["condition_nodes"]
    for condition in result["condition_nodes"].values():
        condition.pop("test_screenshots", None)
        condition.pop("label", None)
        condition.pop("editor_id", None)
    result["automation_nodes"] = document["automation_nodes"]
    return result


def compile_config(source: dict[str, Any], *, rule_keys: Iterable[str] = ()) -> dict[str, Any]:
    return compile_document(migrate_config(source, rule_keys=rule_keys), rule_keys=rule_keys)
