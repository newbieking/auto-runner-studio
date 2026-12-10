"""Shared, versioned node contract and runtime compilation."""

from __future__ import annotations

from copy import deepcopy
import hashlib
import json
import math
import re
from typing import Any, Iterable

VERSION = 3
ID_PATTERN = re.compile(r"^[A-Za-z0-9_-]{1,160}$")
CONDITION_FIELDS = {
    "template_match": {"type", "enabled", "template", "threshold", "grayscale", "scales", "roi", "space", "frame", "test_screenshots", "label", "editor_id"},
    "white_badge": {"type", "enabled", "roi", "min_ratio", "space", "frame", "test_screenshots", "label", "editor_id"},
    "transition": {"type", "enabled", "test_screenshots", "label", "editor_id"},
}
RULE_FIELDS = {"id", "name", "enabled", "state", "condition", "when_all", "when_any", "input_nodes"}
INPUT_FIELDS = {"name", "action", "enabled", "wait_sec", "space", "position", "x", "y", "x2", "y2", "end_position"}


def identifier(value: Any) -> str:
    if not isinstance(value, str) or not ID_PATTERN.fullmatch(value):
        raise ValueError("IDs must use letters, numbers, underscores, or hyphens")
    return value


def finite_number(value: Any) -> float:
    if isinstance(value, bool):
        raise ValueError("Expected a finite number")
    result = float(value)
    if not math.isfinite(result):
        raise ValueError("Expected a finite number")
    return result


def integer(value: Any) -> int:
    result = finite_number(value)
    if not result.is_integer():
        raise ValueError("Coordinates must be integers")
    return int(result)


def validate_roi(roi: Any) -> list[int] | None:
    if roi is None or roi == "":
        return None
    if not isinstance(roi, list) or len(roi) != 4:
        raise ValueError("ROI must contain four integers")
    values = [integer(value) for value in roi]
    if values[0] < 0 or values[1] < 0 or values[2] <= values[0] or values[3] <= values[1]:
        raise ValueError("ROI must be x1, y1, x2, y2 with positive width and height")
    return values


def validate_scales(scales: Any) -> list[float]:
    if isinstance(scales, str):
        scales = [value.strip() for value in scales.split(",") if value.strip()]
    if not isinstance(scales, list) or not scales:
        raise ValueError("At least one positive scale is required")
    values = [finite_number(value) for value in scales]
    if any(value <= 0 for value in values):
        raise ValueError("Scales must be positive")
    return values


def image_path(value: Any) -> str:
    if not isinstance(value, str) or not value or "\\" in value or ":" in value:
        raise ValueError("Image paths must be relative asset paths")
    if value.startswith("/") or any(part in ("", ".", "..") for part in value.split("/")):
        raise ValueError("Image paths must stay inside the asset directory")
    return value


def validate_condition(value: Any) -> dict[str, Any]:
    if not isinstance(value, dict):
        raise ValueError("Condition must be an object")
    result = deepcopy(value)
    kind = result.get("type", "template_match")
    if kind not in CONDITION_FIELDS:
        return result
    if "enabled" in result and not isinstance(result["enabled"], bool):
        raise ValueError("enabled must be boolean")
    if "space" in result and result["space"] not in ("ref", "layout", "screen"):
        raise ValueError("Coordinate space must be ref, layout, or screen")
    if "roi" in result:
        result["roi"] = validate_roi(result["roi"])
    if kind == "template_match":
        result["template"] = image_path(result.get("template"))
        if not result["template"].lower().endswith(".png"):
            result["template"] += ".png"
        if "threshold" in result:
            result["threshold"] = finite_number(result["threshold"])
            if not 0 <= result["threshold"] <= 1:
                raise ValueError("Threshold must be between 0 and 1")
        if "scales" in result:
            result["scales"] = validate_scales(result["scales"])
        if "grayscale" in result and not isinstance(result["grayscale"], bool):
            raise ValueError("grayscale must be boolean")
    if kind == "white_badge":
        if result.get("roi") is None:
            raise ValueError("white_badge requires an ROI")
        if "min_ratio" in result:
            result["min_ratio"] = finite_number(result["min_ratio"])
            if not 0 <= result["min_ratio"] <= 1:
                raise ValueError("min_ratio must be between 0 and 1")
    tests = result.get("test_screenshots", [])
    if not isinstance(tests, list):
        raise ValueError("test_screenshots must be a list")
    for item in tests:
        if not isinstance(item, dict) or not isinstance(item.get("expected_match", True), bool):
            raise ValueError("Each test needs a screenshot and boolean expectation")
        image_path(item.get("screenshot"))
    return result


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
    kind = condition.get("type", "template_match")
    if kind not in CONDITION_FIELDS:
        return f"Unsupported condition type: {kind}"
    extra = set(condition) - CONDITION_FIELDS[kind]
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
        if condition.get("type", "template_match") == "template_match":
            condition.setdefault("template", name)
    rules = base.pop("automation_nodes", [])
    for index, rule in enumerate(rules):
        fingerprint = hashlib.sha256(json.dumps(rule, sort_keys=True).encode()).hexdigest()[:16]
        rule.setdefault("id", f"automation_{index}_{fingerprint}")
    return validate_document(
        {"version": VERSION, "config": base, "condition_nodes": conditions, "automation_nodes": rules},
        rule_keys=rule_keys,
    )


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
        matches = any(document["condition_nodes"][name].get("type", "template_match") == "template_match" for name in references(rule))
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
