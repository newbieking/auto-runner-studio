"""Registry of condition node types shared by the contract, runtime and lab."""

from __future__ import annotations

from copy import deepcopy
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Protocol

import cv2
import numpy as np

from studio.schema import finite_number, image_path, validate_roi, validate_scales
from studio.vision import MatchResult, ScreenVision, match_template_array

SPACES = ("ref", "layout", "screen")
COMMON_FIELDS = frozenset({"enabled", "frame", "test_screenshots", "label", "editor_id"})


class TemplateSource(Protocol):
    def load(self, name: str) -> np.ndarray | None: ...


@dataclass(frozen=True)
class FieldSpec:
    key: str
    label: str
    kind: str
    default: Any = None
    options: tuple[tuple[str, str], ...] = ()
    minimum: float | None = None
    maximum: float | None = None
    step: float | None = None
    help: str = ""
    config_default: str | None = None
    ensure_png: bool = False


@dataclass(frozen=True)
class Overlay:
    kind: str
    x: int
    y: int
    width: int = 0
    height: int = 0
    label: str = ""
    state: str = ""

    def as_dict(self) -> dict[str, Any]:
        return {
            "kind": self.kind,
            "x": self.x,
            "y": self.y,
            "width": self.width,
            "height": self.height,
            "label": self.label,
            "state": self.state,
        }


@dataclass(frozen=True)
class Evaluation:
    matched: bool
    score: float | None = None
    match: MatchResult | None = None
    overlays: tuple[Overlay, ...] = ()


@dataclass(frozen=True)
class EvalContext:
    image: np.ndarray
    condition: dict[str, Any]
    templates: TemplateSource
    default_scales: tuple[float, ...] | None = None


@dataclass(frozen=True)
class NodeType:
    id: str
    label: str
    editable: bool
    fields: tuple[FieldSpec, ...]
    common_fields: frozenset[str]
    provides_match_position: bool
    implied_template: bool
    description: str
    normalize: Callable[[dict[str, Any]], dict[str, Any]]
    evaluate: Callable[[EvalContext], Evaluation]

    @property
    def allowed_fields(self) -> set[str]:
        return {"type"} | set(self.common_fields) | {spec.key for spec in self.fields}


def _normalize_common(result: dict[str, Any]) -> dict[str, Any]:
    if "enabled" in result and not isinstance(result["enabled"], bool):
        raise ValueError("enabled must be boolean")
    if "space" in result and result["space"] not in SPACES:
        raise ValueError("Coordinate space must be ref, layout, or screen")
    if "roi" in result:
        result["roi"] = validate_roi(result["roi"])
    tests = result.get("test_screenshots", [])
    if not isinstance(tests, list):
        raise ValueError("test_screenshots must be a list")
    for item in tests:
        if not isinstance(item, dict) or not isinstance(item.get("expected_match", True), bool):
            raise ValueError("Each test needs a screenshot and boolean expectation")
        image_path(item.get("screenshot"))
    return result


def _normalize(descriptor: NodeType, value: dict[str, Any]) -> dict[str, Any]:
    if not isinstance(value, dict):
        raise ValueError("Condition must be an object")
    result = _normalize_common(deepcopy(value))
    for spec in descriptor.fields:
        if spec.key not in result or spec.kind == "roi":
            continue
        raw = result[spec.key]
        if spec.kind == "asset":
            if raw is None or raw == "":
                result[spec.key] = None
                continue
            if not isinstance(raw, str):
                raise ValueError("Image paths must be relative asset paths")
            path = image_path(raw)
            if spec.ensure_png and not path.lower().endswith(".png"):
                path += ".png"
            result[spec.key] = path
        elif spec.kind == "number":
            number = finite_number(raw)
            if spec.minimum is not None and number < spec.minimum:
                raise ValueError(f"{spec.key} must be at least {spec.minimum}")
            if spec.maximum is not None and number > spec.maximum:
                raise ValueError(f"{spec.key} must be at most {spec.maximum}")
            result[spec.key] = number
        elif spec.kind == "boolean":
            if not isinstance(raw, bool):
                raise ValueError(f"{spec.key} must be boolean")
        elif spec.kind == "number_list":
            result[spec.key] = validate_scales(raw)
        elif spec.kind == "select":
            allowed = {option for option, _ in spec.options}
            if raw not in allowed:
                raise ValueError(f"{spec.key} must be one of {', '.join(sorted(allowed))}")
    return result


def _roi_values(condition: dict[str, Any]) -> list[int] | None:
    roi = condition.get("roi")
    return [int(value) for value in roi] if roi else None


def _roi_overlay(condition: dict[str, Any]) -> tuple[Overlay, ...]:
    roi = _roi_values(condition)
    if roi is None:
        return ()
    x1, y1, x2, y2 = roi
    return (Overlay("rect", x1, y1, x2 - x1, y2 - y1, "roi", "roi"),)


def _evaluate_template_match(ctx: EvalContext) -> Evaluation:
    condition = ctx.condition
    name = str(condition.get("template") or "").removesuffix(".png")
    overlays = _roi_overlay(condition)
    template = ctx.templates.load(name)
    if template is None:
        return Evaluation(matched=False, overlays=overlays)
    scales = condition.get("scales") or ctx.default_scales or (1.0,)
    hit = match_template_array(
        ctx.image,
        template,
        roi=_roi_values(condition),
        scales=tuple(float(scale) for scale in scales),
        grayscale=bool(condition.get("grayscale", False)),
    )
    if hit is None:
        return Evaluation(matched=False, overlays=overlays)
    matched = hit.score >= float(condition.get("threshold", 0.85))
    box = Overlay("rect", hit.x, hit.y, hit.width, hit.height, "match", "hit" if matched else "miss")
    match = None
    if matched:
        match = MatchResult(
            name=name,
            score=hit.score,
            x=hit.x + hit.width // 2,
            y=hit.y + hit.height // 2,
            left=hit.x,
            top=hit.y,
            width=hit.width,
            height=hit.height,
        )
    return Evaluation(matched=matched, score=hit.score, match=match, overlays=overlays + (box,))


def _evaluate_white_badge(ctx: EvalContext) -> Evaluation:
    roi = _roi_values(ctx.condition)
    matched = bool(roi) and ScreenVision.has_white_badge(
        ctx.image,
        roi,
        min_ratio=float(ctx.condition.get("min_ratio", 0.15)),
    )
    return Evaluation(matched=matched, overlays=_roi_overlay(ctx.condition))


def _evaluate_transition(ctx: EvalContext) -> Evaluation:
    return Evaluation(matched=ScreenVision.is_transition_frame(ctx.image))


class FileTemplateSource:
    """Lab-side template loader rooted at one project's template directory."""

    def __init__(self, root: str | Path) -> None:
        self.root = Path(root).resolve()
        self._cache: dict[str, np.ndarray | None] = {}

    def load(self, name: str) -> np.ndarray | None:
        key = name.removesuffix(".png")
        if key in self._cache:
            return self._cache[key]
        image = None
        for relative in (f"{key}.png", key):
            candidate = (self.root / relative).resolve()
            if candidate != self.root and self.root not in candidate.parents:
                continue
            if candidate.is_file():
                image = cv2.imread(str(candidate), cv2.IMREAD_COLOR)
            if image is not None:
                break
        self._cache[key] = image
        return image


class VisionTemplateSource:
    """Runtime-side template loader backed by the cached ScreenVision instance."""

    def __init__(self, vision: ScreenVision) -> None:
        self.vision = vision

    def load(self, name: str) -> np.ndarray | None:
        return self.vision.template(name)


_REGISTRY: dict[str, NodeType] = {}


def register(descriptor: NodeType) -> NodeType:
    _REGISTRY[descriptor.id] = descriptor
    return descriptor


def node_type(kind: str) -> NodeType | None:
    return _REGISTRY.get(kind)


def descriptors(*, editable_only: bool = False) -> list[dict[str, Any]]:
    payload = []
    for descriptor in _REGISTRY.values():
        if editable_only and not descriptor.editable:
            continue
        payload.append(descriptor_payload(descriptor))
    return payload


def descriptor_payload(descriptor: NodeType) -> dict[str, Any]:
    return {
        "id": descriptor.id,
        "label": descriptor.label,
        "editable": descriptor.editable,
        "description": descriptor.description,
        "provides_match_position": descriptor.provides_match_position,
        "fields": [
            {
                "key": spec.key,
                "label": spec.label,
                "kind": spec.kind,
                "default": None if callable(spec.default) else spec.default,
                "config_default": spec.config_default,
                "options": [{"value": value, "label": label} for value, label in spec.options],
                "min": spec.minimum,
                "max": spec.maximum,
                "step": spec.step,
                "help": spec.help,
            }
            for spec in descriptor.fields
        ],
    }


def _default_space(raw: dict[str, Any], document: dict[str, Any]) -> str:
    return "layout" if raw.get("frame") == "live" else "ref"


def _template_match_normalize(value: dict[str, Any]) -> dict[str, Any]:
    return _normalize(TEMPLATE_MATCH, value)


def _white_badge_normalize(value: dict[str, Any]) -> dict[str, Any]:
    result = _normalize(WHITE_BADGE, value)
    if result.get("roi") is None:
        raise ValueError("white_badge requires an ROI")
    return result


def _transition_normalize(value: dict[str, Any]) -> dict[str, Any]:
    return _normalize(TRANSITION, value)


TEMPLATE_MATCH = register(NodeType(
    id="template_match",
    label="模板匹配",
    editable=True,
    fields=(
        FieldSpec("template", "模板图片", "asset", default=None, help="PNG 模板，可上传或从画面框选", ensure_png=True),
        FieldSpec("threshold", "匹配阈值", "number", default=0.85, minimum=0.0, maximum=1.0, step=0.01),
        FieldSpec("scales", "缩放比例（逗号分隔）", "number_list", default=[1.0],
                  config_default="template_scales", help="多尺度暴力搜索"),
        FieldSpec("roi", "ROI（x1, y1, x2, y2）", "roi", default=None, help="留空表示整张画面"),
        FieldSpec("space", "坐标空间", "select", default=_default_space,
                  options=(("ref", "ref"), ("layout", "layout"), ("screen", "screen"))),
        FieldSpec("grayscale", "灰度处理", "boolean", default=False),
    ),
    common_fields=COMMON_FIELDS,
    provides_match_position=True,
    implied_template=True,
    description="OpenCV 模板匹配，可限定 ROI、多尺度与灰度。",
    normalize=_template_match_normalize,
    evaluate=_evaluate_template_match,
))

WHITE_BADGE = register(NodeType(
    id="white_badge",
    label="白色角标检测",
    editable=True,
    fields=(
        FieldSpec("roi", "ROI（x1, y1, x2, y2）", "roi", default=None, help="必填，检测按钮白色角标的区域"),
        FieldSpec("min_ratio", "白色像素占比下限", "number", default=0.15, minimum=0.0, maximum=1.0, step=0.01),
        FieldSpec("space", "坐标空间", "select", default=_default_space,
                  options=(("ref", "ref"), ("layout", "layout"), ("screen", "screen"))),
    ),
    common_fields=COMMON_FIELDS,
    provides_match_position=False,
    implied_template=False,
    description="检测 ROI 内纯白像素占比，用于半透明按钮的开关状态。",
    normalize=_white_badge_normalize,
    evaluate=_evaluate_white_badge,
))

TRANSITION = register(NodeType(
    id="transition",
    label="过渡帧",
    editable=False,
    fields=(),
    common_fields=frozenset({"enabled", "test_screenshots", "label", "editor_id"}),
    provides_match_position=False,
    implied_template=False,
    description="整帧黑屏/低方差判断，仅由运行时全局使用，无实例字段。",
    normalize=_transition_normalize,
    evaluate=_evaluate_transition,
))
