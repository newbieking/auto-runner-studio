import { $, markDirty, showError, showToast, state } from "./core.js";
import { descriptorFor, inputDescriptor, nodeTests, normalizeInputFields, selectedNode } from "./domain.js";
import { selectPreview } from "./preview.js";
import { renderEditor } from "./render/editor.js";
import { renderInputs } from "./render/inputs.js";
import { renderNodeList } from "./render/nodes.js";
import { refreshNodeSummary, refreshPreviewOutputs } from "./render/status.js";

export function handleEditorChange(event) {
  const node = selectedNode();
  const target = event.target;
  if (!node || node.readonly || target.type === "file") return;
  let refreshPreview = false;
  if (target.matches("[data-node-field]")) {
    const field = target.dataset.nodeField;
    if (field === "mode") {
      if (target.value === "single" && node.conditions.length > 1) {
        showToast("包含多个条件时不能切换为单一条件");
        renderEditor();
        return;
      }
      node.mode = target.value;
      state.testResults = [];
      markDirty(node.id);
      renderEditor();
      renderNodeList();
      if (state.previewPath) selectPreview(state.previewPath).catch((error) => showError(error.message));
      return;
    }
    node[field] = target.type === "checkbox" ? target.checked : target.value;
    if (field === "name") {
      const heading = $("#nodeHeadingName");
      if (heading) heading.textContent = node.name;
    }
    if (field === "enabled") {
      refreshNodeSummary();
      refreshPreviewOutputs();
    }
    renderNodeList();
  } else if (target.matches("[data-condition-field]")) {
    const index = Number(target.dataset.conditionIndex);
    const condition = node.conditions[index];
    if (!condition) return;
    const field = target.dataset.conditionField;
    const spec = descriptorFor(condition)?.fields.find((item) => item.key === field);
    if (!spec) return;
    if (spec.kind === "asset") {
      condition[field] = target.value;
      state.pasteTarget = { kind: "template", nodeId: node.id, conditionIndex: index, fieldKey: field };
      state.preview = null;
      state.testResults = [];
      renderEditor();
      if (state.previewPath) selectPreview(state.previewPath).catch((error) => showError(error.message));
    } else if (spec.kind === "boolean") {
      condition[field] = target.checked;
      state.testResults = [];
      if (state.previewPath) selectPreview(state.previewPath).catch((error) => showError(error.message));
    } else if (spec.kind === "number_list") {
      condition[field] = target.value.split(",").map((value) => Number(value.trim())).filter(Number.isFinite);
      refreshPreview = event.type === "change";
    } else if (spec.kind === "roi") {
      const values = target.value.split(",").map((value) => Number(value.trim()));
      condition[field] = values.length === 4 && values.every(Number.isFinite) ? values : null;
      refreshPreview = event.type === "change";
    } else if (spec.kind === "number") {
      condition[field] = Number(target.value);
      refreshPreview = event.type === "change";
    } else {
      condition[field] = target.value;
      refreshPreview = event.type === "change";
    }
  } else if (target.matches("[data-test-field]")) {
    const tests = nodeTests(node);
    tests[Number(target.dataset.testIndex)].expected_match = target.checked;
    state.testResults = [];
    renderEditor();
  }
  markDirty(node.id);
  renderNodeList();
  if (refreshPreview && state.previewPath) {
    selectPreview(state.previewPath).catch((error) => showError(error.message));
  }
}

export function handleInputChange(event) {
  const node = selectedNode();
  const target = event.target;
  if (!node || node.readonly || !target.matches("[data-input-field]")) return;
  const index = Number(target.dataset.inputIndex);
  const item = node.input_nodes[index];
  const field = target.dataset.inputField;
  if (!item) return;
  if (field === "type") {
    const type = state.inputTypes.find((candidate) => candidate.id === target.value);
    if (!type) return;
    node.input_nodes[index] = normalizeInputFields(item, type);
  } else {
    const descriptor = inputDescriptor(item);
    const spec = descriptor?.fields.find((candidate) => candidate.key === field);
    item[field] = target.type === "checkbox"
      ? target.checked
      : spec?.kind === "integer" || spec?.kind === "number" || (target.type === "number" && !spec)
        ? Number(target.value)
        : target.value;
    if (descriptor) node.input_nodes[index] = normalizeInputFields(item, descriptor);
  }
  if (field === "type" || field === "position" || field === "end_position") renderInputs();
  markDirty(node.id);
  refreshNodeSummary();
  refreshPreviewOutputs();
}
