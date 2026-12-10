import { elements, escapeHtml, state } from "../core.js";
import {
  conditionNames,
  defaultInputFieldValue,
  inputDescriptor,
  inputTypesForPlatform,
  matchSourceOptions,
  modeLabel,
  normalizeInputFields,
  platformLabel,
  selectedNode,
} from "../domain.js";

export function renderInputs() {
  const node = selectedNode();
  if (!node) {
    elements.inputPanel.innerHTML = '<div class="empty-state"><strong>模拟输入节点</strong><span>选择匹配节点后配置后续输入。</span></div>';
    return;
  }
  if (node.readonly) {
    elements.inputPanel.innerHTML = '<div class="empty-state"><strong>输入序列只读</strong><span>原始动作、组合条件及顺序保持不变。</span></div>';
    return;
  }
  const types = inputTypesForPlatform();
  elements.inputPanel.innerHTML = `
    <div class="panel-heading"><div><p class="eyebrow">INPUT SEQUENCE · ${escapeHtml(platformLabel())}</p><h2>模拟输入节点</h2></div><span class="pill">${node.input_nodes.length} 个</span></div>
    <div class="flow-origin"><span class="flow-dot"></span><div><strong>${escapeHtml(modeLabel(node.mode))} · ${escapeHtml(conditionNames(node))}</strong><p>条件满足后按顺序执行</p></div></div>
    <div class="input-list">
      ${node.input_nodes.length ? node.input_nodes.map((item, index) => renderInput(node, item, index, node.input_nodes.length)).join("") : '<p class="validation-empty input-empty">尚未添加输入。从下方选择当前平台的输入类型。</p>'}
    </div>
    <div class="input-footer">
      ${types.length ? `<div class="inline-control input-add-row">
        <select id="newInputType" aria-label="新输入类型">${types.map((type) => `<option value="${escapeHtml(type.id)}">${escapeHtml(type.label)} · ${escapeHtml(type.id)}</option>`).join("")}</select>
        <button class="secondary-button" type="button" data-action="add-input">＋ 添加输入节点</button>
      </div>` : '<p class="validation-empty">当前平台没有已注册的输入类型。</p>'}
      <p class="upload-hint">每个输入可独立选择匹配来源、命中框内位置与偏移；组合条件会列出全部可定位条件，“全部命中”按条件顺序逐个执行。固定坐标遵循所选坐标空间。</p>
    </div>
  `;
}

function renderInput(node, raw, index, count) {
  const platformTypes = inputTypesForPlatform();
  const type = inputDescriptor(raw) || platformTypes[0];
  if (!type) {
    return `<article class="input-card"><p class="validation-empty">输入类型 ${escapeHtml(raw.type || "未设置")} 在当前平台不可用。</p></article>`;
  }
  const item = normalizeInputFields({
    name: `输入 ${index + 1}`,
    enabled: true,
    wait_sec: type.action === "wait" ? 1 : 1.5,
    ...raw,
  }, type);
  return `
    <article class="input-card">
      <div class="input-card-head">
        <span class="input-index">${index + 1}</span>
        <input class="input-name" data-input-index="${index}" data-input-field="name" value="${escapeHtml(item.name)}" aria-label="输入节点名称" />
        <label class="compact-toggle"><input type="checkbox" data-input-index="${index}" data-input-field="enabled" ${item.enabled ? "checked" : ""} /><span>启用</span></label>
      </div>
      <div class="control-grid">
        <label><span>输入类型</span><select data-input-index="${index}" data-input-field="type">${platformTypes.map((candidate) => `<option value="${escapeHtml(candidate.id)}" ${candidate.id === type.id ? "selected" : ""}>${escapeHtml(candidate.label)} · ${escapeHtml(candidate.id)}</option>`).join("")}</select></label>
        <label><span>后续等待（秒）</span><input type="number" min="0" step="0.1" data-input-index="${index}" data-input-field="wait_sec" value="${item.wait_sec}" /></label>
        ${type.fields.map((field) => renderInputField(node, type, field, item, index)).join("")}
      </div>
      ${type.description ? `<p class="upload-hint">${escapeHtml(type.description)}</p>` : ""}
      <div class="input-card-actions">
        ${type.action === "click" && item.position === "fixed" ? `<button class="text-button" type="button" data-action="pick-point" data-index="${index}">${state.pickingInput === index ? "请点击左侧画面…" : "从预览画面取点"}</button>` : "<span></span>"}
        <div><button class="text-button" type="button" data-action="move-input" data-index="${index}" data-direction="-1" ${index === 0 ? "disabled" : ""}>上移</button><button class="text-button" type="button" data-action="move-input" data-index="${index}" data-direction="1" ${index === count - 1 ? "disabled" : ""}>下移</button><button class="text-button danger-text" type="button" data-action="remove-input" data-index="${index}">删除</button></div>
      </div>
    </article>
  `;
}

function renderInputField(node, type, field, item, index) {
  if (field.visible_when && item[field.visible_when[0]] !== field.visible_when[1]) return "";
  const attributes = `data-input-index="${index}" data-input-field="${escapeHtml(field.key)}"`;
  const value = item[field.key] ?? defaultInputFieldValue(field);
  const help = field.help ? `<span class="upload-hint">${escapeHtml(field.help)}</span>` : "";
  if (field.kind === "match_source") {
    const options = matchSourceOptions(node, value, {
      allowAll: field.key === "source" && type.action === "click",
    });
    return `<label><span>${escapeHtml(field.label)}</span><select ${attributes}>${options.map((option) => `<option value="${escapeHtml(option.value)}" ${option.value === value ? "selected" : ""}>${escapeHtml(option.label)}</option>`).join("")}</select>${help}</label>`;
  }
  if (field.kind === "select") {
    return `<label><span>${escapeHtml(field.label)}</span><select ${attributes}>${field.options.map((option) => `<option value="${escapeHtml(option.value)}" ${option.value === value ? "selected" : ""}>${escapeHtml(option.label)}</option>`).join("")}</select>${help}</label>`;
  }
  if (field.kind === "boolean") {
    return `<label class="checkbox-field"><input type="checkbox" ${attributes} ${value ? "checked" : ""} /><span>${escapeHtml(field.label)}</span>${help}</label>`;
  }
  if (field.kind === "integer" || field.kind === "number") {
    const limits = [
      field.min !== null && field.min !== undefined ? `min="${field.min}"` : "",
      field.max !== null && field.max !== undefined ? `max="${field.max}"` : "",
      field.step ? `step="${field.step}"` : "",
    ].filter(Boolean).join(" ");
    return `<label><span>${escapeHtml(field.label)}</span><input type="number" ${limits} ${attributes} value="${value}" />${help}</label>`;
  }
  return `<label><span>${escapeHtml(field.label)}</span><input ${attributes} value="${escapeHtml(value)}" />${help}</label>`;
}
