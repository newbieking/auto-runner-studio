import { escapeHtml, state } from "./core.js";

export function selectedNode() {
  return state.nodes.find((node) => node.id === state.selectedId) || null;
}

export function nodeTests(node = selectedNode()) {
  return node?.conditions?.[0]?.test_screenshots || [];
}

export function setNodeTests(node, tests) {
  if (!node?.conditions?.length) return;
  node.conditions.forEach((condition) => { condition.test_screenshots = []; });
  node.conditions[0].test_screenshots = tests;
}

export function descriptorFor(condition) {
  return condition ? state.nodeTypes.find((type) => type.id === condition.type) || null : null;
}

export function assetFieldFor(condition) {
  return descriptorFor(condition)?.fields.find((field) => field.kind === "asset") || null;
}

export function missingAssets(condition) {
  const descriptor = descriptorFor(condition);
  return !descriptor || descriptor.fields.some((field) => field.kind === "asset" && !condition[field.key]);
}

export function modeLabel(mode) {
  return { single: "单一条件", all: "全部满足", any: "任一满足" }[mode] || mode;
}

export function conditionNames(node) {
  return node.conditions.map((condition) => condition.name).join(" / ");
}

export function editableTypes() {
  return state.nodeTypes.filter((type) => type.editable);
}

export function platformLabel(platform = state.platform) {
  return state.platforms.find((item) => item.id === platform)?.label || platform;
}

export function inputTypesForPlatform(platform = state.platform) {
  return state.inputTypes.filter((type) => type.platform === platform && type.editable !== false);
}

export function inputDescriptor(item) {
  return state.inputTypes.find((type) => type.id === item?.type) || null;
}

export function inputAction(item) {
  return inputDescriptor(item)?.action || "unsupported";
}

export function defaultInputFieldValue(field) {
  if (field.default !== null && field.default !== undefined) return field.default;
  switch (field.kind) {
    case "select":
      return field.options[0]?.value ?? "";
    case "integer":
    case "number":
      return field.min ?? 0;
    case "boolean":
      return false;
    default:
      return "";
  }
}

export function defaultInputFor(type) {
  const item = {
    type: type.id,
    enabled: true,
    wait_sec: type.action === "wait" ? 1 : 1.5,
  };
  for (const field of type.fields) item[field.key] = defaultInputFieldValue(field);
  return item;
}

export function normalizeInputFields(item, type) {
  const result = { ...item, type: type.id };
  const allowed = new Set(["type", "name", "enabled", "wait_sec", ...type.fields.map((field) => field.key)]);
  for (const key of Object.keys(result)) {
    if (!allowed.has(key)) delete result[key];
  }
  for (const field of type.fields) {
    if (!(field.key in result)) result[field.key] = defaultInputFieldValue(field);
  }
  return result;
}

export function defaultFieldValue(field) {
  if (field.kind === "number_list" && field.config_default === "template_scales") {
    return [...state.templateScales];
  }
  if (field.default !== null && field.default !== undefined) return field.default;
  switch (field.kind) {
    case "roi":
      return null;
    case "boolean":
      return false;
    case "select":
      return field.options[0]?.value ?? "";
    case "number":
      return field.min ?? 0;
    case "asset":
      return state.templates[0]?.path || "";
    default:
      return "";
  }
}

export function templateOptions(selected) {
  return `<option value="">选择模板图片</option>${state.templates.map((item) =>
    `<option value="${escapeHtml(item.path)}" ${item.path === selected ? "selected" : ""}>${escapeHtml(item.name)}</option>`
  ).join("")}`;
}

export function screenshotOptions(selected = "") {
  return `<option value="">选择测试画面</option>${state.corpus.map((item) =>
    `<option value="${escapeHtml(item.path)}" ${item.path === selected ? "selected" : ""}>${escapeHtml(item.page)} / ${escapeHtml(item.name)}</option>`
  ).join("")}`;
}

export function nodeSearchText(node) {
  return [
    node.name,
    node.state,
    ...node.conditions.flatMap((condition) =>
      Object.values(condition).filter((value) => typeof value === "string")),
  ].join(" ").toLowerCase();
}

export function conditionPhrase(node) {
  const names = node.conditions.map((condition) => condition.label || condition.name);
  if (node.mode === "single") return names[0] || "未配置条件";
  return `${modeLabel(node.mode)} · ${names.join(node.mode === "all" ? " 且 " : " 或 ")}`;
}

export const ANCHOR_LABELS = {
  center: "中心",
  top_left: "左上",
  top: "上边中点",
  top_right: "右上",
  left: "左边中点",
  right: "右边中点",
  bottom_left: "左下",
  bottom: "下边中点",
  bottom_right: "右下",
};

export function anchorLabel(anchor) {
  return ANCHOR_LABELS[anchor] || anchor;
}

export function conditionFor(node, name) {
  return node?.conditions?.find((condition) => condition.name === name) || null;
}

export function matchBoxFromResult(result) {
  const overlays = result?.overlays || [];
  return overlays.find((overlay) =>
    overlay.kind === "rect" && overlay.state === "hit" && String(overlay.label || "").endsWith("match")
  ) || overlays.find((overlay) => overlay.kind === "rect" && overlay.state === "hit") || null;
}

export function matchBoxFor(results, name) {
  return matchBoxFromResult((results || []).find((result) => result.name === name));
}

export function anchorPoint(box, anchor = "center", dx = 0, dy = 0) {
  if (!box || !(box.width > 0) || !(box.height > 0)) return null;
  const left = box.x;
  const top = box.y;
  const right = left + box.width - 1;
  const bottom = top + box.height - 1;
  const centerX = left + Math.floor(box.width / 2);
  const centerY = top + Math.floor(box.height / 2);
  const points = {
    center: [centerX, centerY],
    top_left: [left, top],
    top: [centerX, top],
    top_right: [right, top],
    left: [left, centerY],
    right: [right, centerY],
    bottom_left: [left, bottom],
    bottom: [centerX, bottom],
    bottom_right: [right, bottom],
  };
  const [x, y] = points[anchor] || points.center;
  return { x: x + Number(dx || 0), y: y + Number(dy || 0) };
}

export function usableMatchSources(node, results) {
  const byName = new Map((results || []).map((result) => [result.name, result]));
  return (node?.conditions || [])
    .filter((condition) => condition.enabled !== false)
    .map((condition) => condition.name)
    .filter((name) => {
      const result = byName.get(name);
      return result?.matched && matchBoxFromResult(result);
    });
}

function matchSourceNames(node, results, source, allowAll) {
  const usable = usableMatchSources(node, results);
  if (source === "*") return allowAll ? usable : [];
  if (source && usable.includes(source)) return [source];
  return usable.length ? [usable[0]] : [];
}

export function resolveEndpoint(node, item, results, end = false) {
  const position = end ? (item.end_position || "fixed") : (item.position || "match");
  if (position === "fixed") {
    const x = end ? item.x2 : item.x;
    const y = end ? item.y2 : item.y;
    const hasPoint = x !== null && x !== undefined && y !== null && y !== undefined;
    return {
      kind: "fixed",
      source: "",
      anchor: "",
      dx: 0,
      dy: 0,
      points: hasPoint ? [{ x: Number(x), y: Number(y), source: "" }] : [],
      missing: !hasPoint,
    };
  }
  if (position !== "match") {
    return { kind: "invalid", source: "", anchor: "", dx: 0, dy: 0, points: [], missing: true };
  }
  const source = end ? (item.end_source || "") : (item.source || "");
  const anchor = end ? (item.end_anchor || "center") : (item.anchor || "center");
  const dx = Number(end ? item.end_offset_x : item.offset_x) || 0;
  const dy = Number(end ? item.end_offset_y : item.offset_y) || 0;
  const names = matchSourceNames(node, results, source, !end);
  const points = names
    .map((name) => {
      const point = anchorPoint(matchBoxFor(results, name), anchor, dx, dy);
      return point ? { ...point, source: name } : null;
    })
    .filter(Boolean);
  return {
    kind: "match",
    source,
    anchor,
    dx,
    dy,
    points,
    fallback: Boolean(source) && names.length > 0 && !names.includes(source),
    missing: !points.length,
  };
}

export function resolveInputResolution(node, item, results) {
  return {
    start: resolveEndpoint(node, item, results, false),
    end: inputAction(item) === "drag" ? resolveEndpoint(node, item, results, true) : null,
  };
}

export function inputSourceNames(node, results) {
  const names = new Set();
  for (const item of node?.input_nodes || []) {
    if (!item || item.enabled === false) continue;
    const action = inputAction(item);
    if (action !== "click" && action !== "drag") continue;
    const resolution = resolveInputResolution(node, item, results);
    for (const point of resolution.start?.points || []) names.add(point.source);
    for (const point of resolution.end?.points || []) names.add(point.source);
  }
  return names;
}

function sourceLabel(node, source) {
  if (!source) return "自动";
  if (source === "*") return "全部命中";
  const condition = conditionFor(node, source);
  return condition?.label || condition?.name || source;
}

function offsetText(dx, dy) {
  return dx || dy ? ` +(${dx}, ${dy})` : "";
}

function endpointDescription(node, item, end = false) {
  const position = end ? (item.end_position || "fixed") : (item.position || "match");
  if (position === "fixed") {
    return `(${end ? item.x2 ?? 0 : item.x ?? 0}, ${end ? item.y2 ?? 0 : item.y ?? 0})`;
  }
  const source = end ? (item.end_source || "") : (item.source || "");
  const anchor = end ? (item.end_anchor || "center") : (item.anchor || "center");
  const dx = end ? item.end_offset_x : item.offset_x;
  const dy = end ? item.end_offset_y : item.offset_y;
  return `${sourceLabel(node, source)}·${anchorLabel(anchor)}${offsetText(dx, dy)}`;
}

function resolvedSourceLabel(node, endpoint, point = null) {
  const actual = point?.source || endpoint.points[0]?.source || "";
  if (!endpoint.source) return actual ? `自动→${sourceLabel(node, actual)}` : "自动";
  if (endpoint.source === "*") return actual ? `全部命中→${sourceLabel(node, actual)}` : "全部命中";
  if (actual && actual !== endpoint.source) {
    return `${sourceLabel(node, endpoint.source)}（回退 ${sourceLabel(node, actual)}）`;
  }
  return sourceLabel(node, endpoint.source);
}

function endpointText(node, endpoint, point = null) {
  if (endpoint.kind === "fixed") {
    return point ? `(${point.x}, ${point.y})` : "—";
  }
  if (endpoint.kind !== "match") return "—";
  const label = resolvedSourceLabel(node, endpoint, point);
  const base = `${label}·${anchorLabel(endpoint.anchor)}${offsetText(endpoint.dx, endpoint.dy)}`;
  if (endpoint.missing) return `${base}（未命中）`;
  if (point) return `${base} (${point.x}, ${point.y})`;
  if (endpoint.points.length > 1) return `${base} [${endpoint.points.length} 个位置]`;
  if (endpoint.points.length === 1) return `${base} (${endpoint.points[0].x}, ${endpoint.points[0].y})`;
  return base;
}

export function inputActionText(item, resolution = null, node = selectedNode()) {
  const descriptor = inputDescriptor(item);
  if (!descriptor) return item?.type ? `${item.type}（未注册）` : "未知输入";
  const action = descriptor.action;
  if (action === "wait") return `等待 ${item.wait_sec}s`;
  const label = descriptor?.label || action;
  const start = resolution?.start
    ? endpointText(node, resolution.start)
    : endpointDescription(node, item, false);
  if (action !== "drag") {
    const wait = Number(item.wait_sec) > 0 ? ` → 等待 ${item.wait_sec}s` : "";
    return `${label} ${start}${wait}`;
  }
  const end = resolution?.end
    ? endpointText(node, resolution.end)
    : endpointDescription(node, item, true);
  const wait = Number(item.wait_sec) > 0 ? ` → 等待 ${item.wait_sec}s` : "";
  return `${label} ${start} → ${end}${wait}`;
}

export function matchSourceOptions(node, selected, { allowAll = false } = {}) {
  const options = [{ value: "", label: "自动：首个命中的匹配条件" }];
  if (allowAll) options.push({ value: "*", label: "全部命中位置（逐个执行）" });
  (node?.conditions || []).forEach((condition, index) => {
    if (condition.enabled === false || !descriptorFor(condition)?.provides_match_position) return;
    options.push({
      value: condition.name,
      label: `${index + 1}. ${condition.label || condition.name} · ${condition.name}`,
    });
  });
  if (selected && !options.some((option) => option.value === selected)) {
    options.push({ value: selected, label: `${selected}（不可用）` });
  }
  return options;
}

export function uniqueConditionName(used) {
  let suffix = 1;
  while (used.has(`new_match_${suffix}`)) suffix += 1;
  const name = `new_match_${suffix}`;
  used.add(name);
  return name;
}

export function nextConditionName() {
  return uniqueConditionName(new Set(state.nodes.flatMap((node) => node.conditions.map((condition) => condition.name))));
}

export function defaultConditionFor(type) {
  const condition = { name: nextConditionName(), type: type.id };
  for (const field of type.fields) condition[field.key] = defaultFieldValue(field);
  condition.test_screenshots = [];
  return condition;
}
