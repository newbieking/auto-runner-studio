"""Registry of platform-specific input node types shared by the contract, runtime and lab."""

from __future__ import annotations

from copy import deepcopy
from dataclasses import dataclass
from typing import Any, Callable

from studio.schema import finite_number, integer

SPACES = ("ref", "layout", "screen")
POSITIONS = ("match", "fixed")
SOURCE_ALL = "*"
ANCHORS = (
    "center",
    "top_left",
    "top",
    "top_right",
    "left",
    "right",
    "bottom_left",
    "bottom",
    "bottom_right",
)
ANCHOR_OPTIONS = (
    ("center", "中心"),
    ("top_left", "左上"),
    ("top", "上边中点"),
    ("top_right", "右上"),
    ("left", "左边中点"),
    ("right", "右边中点"),
    ("bottom_left", "左下"),
    ("bottom", "下边中点"),
    ("bottom_right", "右下"),
)
COMMON_FIELDS = frozenset({"type", "name", "enabled", "wait_sec"})


@dataclass(frozen=True)
class InputField:
    key: str
    label: str
    kind: str
    default: Any = None
    options: tuple[tuple[str, str], ...] = ()
    minimum: float | None = None
    maximum: float | None = None
    step: float | None = None
    help: str = ""
    visible_when: tuple[str, str] | None = None


@dataclass(frozen=True)
class InputType:
    id: str
    platform: str
    label: str
    action: str
    fields: tuple[InputField, ...]
    description: str
    normalize: Callable[[dict[str, Any]], dict[str, Any]]
    editable: bool = True

    @property
    def allowed_fields(self) -> set[str]:
        return set(COMMON_FIELDS) | {spec.key for spec in self.fields}


def _normalize_common(result: dict[str, Any]) -> dict[str, Any]:
    if "name" in result and not isinstance(result["name"], str):
        raise ValueError("Input name must be a string")
    if "enabled" in result and not isinstance(result["enabled"], bool):
        raise ValueError("enabled must be boolean")
    if "wait_sec" in result:
        result["wait_sec"] = finite_number(result["wait_sec"])
        if result["wait_sec"] < 0:
            raise ValueError("Input wait cannot be negative")
    return result


def _normalize(descriptor: InputType, value: dict[str, Any]) -> dict[str, Any]:
    result = _normalize_common(deepcopy(value))
    for spec in descriptor.fields:
        if spec.key not in result:
            continue
        raw = result[spec.key]
        if spec.kind == "integer":
            result[spec.key] = integer(raw)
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
        elif spec.kind == "select":
            allowed = {option for option, _ in spec.options}
            if raw not in allowed:
                raise ValueError(f"{spec.key} must be one of {', '.join(sorted(allowed))}")
        elif spec.kind == "match_source":
            if not isinstance(raw, str):
                raise ValueError(f"{spec.key} must be a condition name")
        elif spec.kind == "text":
            if not isinstance(raw, str):
                raise ValueError(f"{spec.key} must be a string")
    if descriptor.action in ("click", "drag"):
        position = str(result.get("position", "match"))
        if position not in POSITIONS:
            raise ValueError("Input position must be match or fixed")
        if position == "fixed":
            for key in ("x", "y"):
                if key not in result:
                    raise ValueError(f"Fixed input requires {key}")
        if "space" in result and result["space"] not in SPACES:
            raise ValueError("Coordinate space must be ref, layout, or screen")
    if descriptor.action == "drag":
        end_position = str(result.get("end_position", "fixed"))
        if end_position not in POSITIONS:
            raise ValueError("Input end position must be match or fixed")
        if end_position == "fixed":
            for key in ("x2", "y2"):
                if key not in result:
                    raise ValueError(f"Drag input requires {key}")
    return result


def input_issue(value: Any, platform: str) -> str | None:
    if not isinstance(value, dict):
        return "Input must be an object"
    kind = value.get("type")
    if not isinstance(kind, str) or not kind:
        return "Input requires a type"
    descriptor = _REGISTRY.get(kind)
    if descriptor is None:
        return f"Unsupported input type: {kind}"
    if descriptor.platform != platform:
        return f"Input type {kind} does not belong to platform {platform}"
    extra = set(value) - descriptor.allowed_fields
    return f"Unsupported input fields: {', '.join(sorted(extra))}" if extra else None


def normalize_input(value: Any, platform: str, *, strict: bool = True) -> dict[str, Any]:
    if not isinstance(value, dict):
        raise ValueError("Input must be an object")
    problem = input_issue(value, platform)
    descriptor = _REGISTRY.get(str(value.get("type", "")))
    if problem or descriptor is None:
        if strict:
            raise ValueError(problem or "Unsupported input type")
        return deepcopy(value)
    return descriptor.normalize(value)


def validate_input(value: Any, platform: str) -> dict[str, Any]:
    return normalize_input(value, platform)


def descriptor_payload(descriptor: InputType) -> dict[str, Any]:
    return {
        "id": descriptor.id,
        "platform": descriptor.platform,
        "label": descriptor.label,
        "action": descriptor.action,
        "editable": descriptor.editable,
        "description": descriptor.description,
        "fields": [
            {
                "key": spec.key,
                "label": spec.label,
                "kind": spec.kind,
                "default": spec.default,
                "options": [{"value": value, "label": label} for value, label in spec.options],
                "min": spec.minimum,
                "max": spec.maximum,
                "step": spec.step,
                "help": spec.help,
                "visible_when": list(spec.visible_when) if spec.visible_when else None,
            }
            for spec in descriptor.fields
        ],
    }


def descriptors(*, platform: str | None = None, editable_only: bool = False) -> list[dict[str, Any]]:
    return [
        descriptor_payload(descriptor)
        for descriptor in _REGISTRY.values()
        if (platform is None or descriptor.platform == platform)
        and (not editable_only or descriptor.editable)
    ]


def input_type(kind: str) -> InputType | None:
    return _REGISTRY.get(kind)


_REGISTRY: dict[str, InputType] = {}


def register(descriptor: InputType) -> InputType:
    _REGISTRY[descriptor.id] = descriptor
    return descriptor


POSITION_FIELD = InputField(
    "position", "起点方式", "select", default="match",
    options=(("match", "匹配结果"), ("fixed", "固定坐标")),
)
SOURCE_FIELD = InputField(
    "source", "位置来源", "match_source", default="",
    help="留空时使用条件顺序中的首个命中；点击起始点可选择“全部命中”逐个执行。",
    visible_when=("position", "match"),
)
ANCHOR_FIELD = InputField(
    "anchor", "命中框内位置", "select", default="center",
    options=ANCHOR_OPTIONS, visible_when=("position", "match"),
)
OFFSET_X_FIELD = InputField(
    "offset_x", "偏移 X", "integer", default=0, visible_when=("position", "match"),
)
OFFSET_Y_FIELD = InputField(
    "offset_y", "偏移 Y", "integer", default=0, visible_when=("position", "match"),
)
SPACE_FIELD = InputField(
    "space", "固定坐标空间", "select", default="ref",
    options=(("ref", "ref"), ("layout", "layout"), ("screen", "screen")),
    help="仅作用于固定坐标；匹配结果使用截图坐标。",
)
END_POSITION_FIELD = InputField(
    "end_position", "终点方式", "select", default="fixed",
    options=(("match", "匹配结果"), ("fixed", "固定坐标")),
)
END_SOURCE_FIELD = InputField(
    "end_source", "终点位置来源", "match_source", default="",
    help="留空时使用条件顺序中的首个命中。",
    visible_when=("end_position", "match"),
)
END_ANCHOR_FIELD = InputField(
    "end_anchor", "终点命中框内位置", "select", default="center",
    options=ANCHOR_OPTIONS, visible_when=("end_position", "match"),
)
END_OFFSET_X_FIELD = InputField(
    "end_offset_x", "终点偏移 X", "integer", default=0, visible_when=("end_position", "match"),
)
END_OFFSET_Y_FIELD = InputField(
    "end_offset_y", "终点偏移 Y", "integer", default=0, visible_when=("end_position", "match"),
)
X_FIELD = InputField("x", "固定起点 X", "integer", default=0, visible_when=("position", "fixed"))
Y_FIELD = InputField("y", "固定起点 Y", "integer", default=0, visible_when=("position", "fixed"))
X2_FIELD = InputField("x2", "固定终点 X", "integer", default=0, visible_when=("end_position", "fixed"))
Y2_FIELD = InputField("y2", "固定终点 Y", "integer", default=0, visible_when=("end_position", "fixed"))


def _cdp_click_normalize(value: dict[str, Any]) -> dict[str, Any]:
    return _normalize(CDP_CLICK, value)


def _cdp_drag_normalize(value: dict[str, Any]) -> dict[str, Any]:
    return _normalize(CDP_DRAG, value)


def _cdp_wait_normalize(value: dict[str, Any]) -> dict[str, Any]:
    return _normalize(CDP_WAIT, value)


CDP_CLICK = register(InputType(
    id="cdp.click",
    platform="cdp",
    label="点击",
    action="click",
    fields=(
        POSITION_FIELD,
        SOURCE_FIELD,
        ANCHOR_FIELD,
        OFFSET_X_FIELD,
        OFFSET_Y_FIELD,
        X_FIELD,
        Y_FIELD,
        SPACE_FIELD,
    ),
    description="通过 CDP 向浏览器视口发送鼠标左键点击。",
    normalize=_cdp_click_normalize,
))

CDP_DRAG = register(InputType(
    id="cdp.drag",
    platform="cdp",
    label="拖拽",
    action="drag",
    fields=(
        POSITION_FIELD,
        SOURCE_FIELD,
        ANCHOR_FIELD,
        OFFSET_X_FIELD,
        OFFSET_Y_FIELD,
        X_FIELD,
        Y_FIELD,
        SPACE_FIELD,
        END_POSITION_FIELD,
        END_SOURCE_FIELD,
        END_ANCHOR_FIELD,
        END_OFFSET_X_FIELD,
        END_OFFSET_Y_FIELD,
        X2_FIELD,
        Y2_FIELD,
    ),
    description="通过 CDP 从起点拖拽到终点；起点和终点都可来自匹配结果或固定坐标。",
    normalize=_cdp_drag_normalize,
))

CDP_WAIT = register(InputType(
    id="cdp.wait",
    platform="cdp",
    label="等待",
    action="wait",
    fields=(),
    description="不发送鼠标输入，仅等待指定秒数。",
    normalize=_cdp_wait_normalize,
))
