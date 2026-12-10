import { $, markDirty, showError, showToast, state } from "./core.js";
import { defaultConditionFor, defaultInputFor, descriptorFor, editableTypes, inputTypesForPlatform, nodeTests, selectedNode, setNodeTests } from "./domain.js";
import { setPasteTarget, templateTargetForCondition } from "./paste-target.js";
import { drawPreview, setZoom } from "./canvas.js";
import { duplicateNode, moveNode, selectNode } from "./node-ops.js";
import { selectPreview } from "./preview.js";
import { confirmCrop } from "./roi-crop.js";
import { testNode } from "./test-runner.js";
import { renderAll } from "./render/index.js";
import { renderEditor } from "./render/editor.js";
import { renderInputs } from "./render/inputs.js";
import { renderNodeList } from "./render/nodes.js";
import { refreshNodeSummary, refreshPreviewOutputs } from "./render/status.js";

export async function handleAction(button) {
  const node = selectedNode();
  const action = button.dataset.action;
  const targetId = button.closest("[data-node-id]")?.dataset.nodeId;
  const targetNode = targetId ? state.nodes.find((item) => item.id === targetId) || null : node;
  const readonlySafe = new Set(["move-node", "zoom-in", "zoom-out", "zoom-fit", "zoom-reset"]);
  if ((targetNode || node)?.readonly && !readonlySafe.has(action)) return showToast("此节点只读，原始定义保持不变");
  if (action === "delete-node" && node) {
    if (!confirm(`删除匹配节点“${node.name}”？图片文件会保留。`)) return;
    state.nodes = state.nodes.filter((item) => item.id !== node.id);
    state.dirtyNodes.delete(node.id);
    markDirty();
    selectNode(state.nodes[0]?.id || null);
  } else if (action === "move-node" && targetNode) {
    moveNode(targetNode.id, Number(button.dataset.direction));
  } else if (action === "duplicate-node" && targetNode) {
    duplicateNode(targetNode);
  } else if (action === "zoom-in") {
    setZoom(state.zoom * 1.25);
  } else if (action === "zoom-out") {
    setZoom(state.zoom / 1.25);
  } else if (action === "zoom-fit") {
    state.fitMode = true;
    drawPreview();
  } else if (action === "zoom-reset") {
    setZoom(1);
  } else if (action === "upload-template" && node) {
    const index = Number(button.dataset.index ?? state.activeCondition);
    const field = descriptorFor(node.conditions[index])?.fields.find(
      (spec) => spec.kind === "asset" && spec.key === button.dataset.field,
    );
    if (!field) return showToast("当前条件没有模板字段");
    state.activeCondition = index;
    state.templateUploadTarget = { nodeId: node.id, conditionIndex: index, fieldKey: field.key };
    setPasteTarget({ kind: "template", nodeId: node.id, conditionIndex: index, fieldKey: field.key });
    $("#templateUploadInput").click();
  } else if (action === "upload-screenshot") {
    if (node) setPasteTarget({ kind: "screenshot", nodeId: node.id });
    $("#screenshotUploadInput").click();
  } else if (action === "clear-template" && node) {
    const index = Number(button.dataset.index ?? state.activeCondition);
    const condition = node.conditions[index];
    const field = descriptorFor(condition)?.fields.find(
      (spec) => spec.kind === "asset" && spec.key === button.dataset.field,
    );
    if (!condition || !field) return;
    condition[field.key] = null;
    state.preview = null;
    state.testResults = [];
    markDirty(node.id);
    setPasteTarget({ kind: "template", nodeId: node.id, conditionIndex: index, fieldKey: field.key });
    renderEditor();
    if (state.previewPath) selectPreview(state.previewPath).catch((error) => showError(error.message));
  } else if (action === "add-condition" && node) {
    const typeId = $("#newConditionType")?.value;
    const type = state.nodeTypes.find((item) => item.id === typeId) || editableTypes()[0];
    if (!type) return showToast("没有可用的节点类型");
    node.conditions.push(defaultConditionFor(type));
    if (node.mode === "single") node.mode = "all";
    state.activeCondition = node.conditions.length - 1;
    state.pasteTarget = templateTargetForCondition(node, state.activeCondition);
    state.testResults = [];
    markDirty(node.id);
    renderAll();
    if (state.previewPath) selectPreview(state.previewPath).catch((error) => showError(error.message));
  } else if (action === "remove-condition" && node) {
    if (node.conditions.length <= 1) return showToast("至少保留一个条件");
    const tests = nodeTests(node);
    const removedIndex = Number(button.dataset.index);
    const removedCondition = node.conditions[removedIndex];
    for (const item of node.input_nodes) {
      if (item.source === removedCondition?.name) item.source = "";
      if (item.end_source === removedCondition?.name) item.end_source = "";
    }
    node.conditions.splice(removedIndex, 1);
    setNodeTests(node, tests);
    if (node.conditions.length === 1) node.mode = "single";
    state.activeCondition = Math.max(0, Math.min(state.activeCondition, node.conditions.length - 1));
    state.pasteTarget = templateTargetForCondition(node, state.activeCondition);
    state.testResults = [];
    state.preview = null;
    markDirty(node.id);
    renderAll();
    if (state.previewPath) selectPreview(state.previewPath).catch((error) => showError(error.message));
  } else if (action === "move-condition" && node) {
    const index = Number(button.dataset.index);
    const next = index + Number(button.dataset.direction);
    if (next < 0 || next >= node.conditions.length) return;
    const tests = nodeTests(node);
    const [condition] = node.conditions.splice(index, 1);
    node.conditions.splice(next, 0, condition);
    setNodeTests(node, tests);
    if (state.activeCondition === index) state.activeCondition = next;
    else if (state.activeCondition === next) state.activeCondition = index;
    state.pasteTarget = templateTargetForCondition(node, state.activeCondition);
    state.testResults = [];
    markDirty(node.id);
    renderEditor();
    if (state.previewPath) selectPreview(state.previewPath).catch((error) => showError(error.message));
  } else if (action === "select-condition" && node) {
    state.activeCondition = Number(button.dataset.index);
    state.pasteTarget = templateTargetForCondition(node, state.activeCondition);
    renderEditor();
  } else if (action === "add-test" && node) {
    const path = $("#testScreenshotSelect").value;
    if (!path) return showToast("请选择一张测试画面");
    const tests = nodeTests(node);
    if (tests.some((item) => item.screenshot === path)) return showToast("该画面已关联");
    tests.push({ screenshot: path, expected_match: true });
    state.pasteTarget = { kind: "screenshot", nodeId: node.id };
    markDirty(node.id);
    renderAll();
    await selectPreview(path);
  } else if (action === "remove-test" && node) {
    nodeTests(node).splice(Number(button.dataset.index), 1);
    markDirty(node.id);
    renderAll();
  } else if (action === "preview") {
    state.pasteTarget = { kind: "screenshot", nodeId: state.selectedId };
    const preserveResults = state.testResults.some((result) => result.screenshot === button.dataset.path);
    await selectPreview(button.dataset.path, { preserveResults });
  } else if (action === "test-node") {
    await testNode();
  } else if (action === "clear-results") {
    state.testResults = [];
    renderEditor();
  } else if (action === "add-input" && node) {
    const typeId = $("#newInputType")?.value;
    const type = inputTypesForPlatform().find((candidate) => candidate.id === typeId) || inputTypesForPlatform()[0];
    if (!type) return showToast("当前平台没有可用的输入类型");
    node.input_nodes.push({ name: `输入 ${node.input_nodes.length + 1}`, ...defaultInputFor(type) });
    markDirty(node.id);
    renderInputs();
    renderNodeList();
    refreshNodeSummary();
    refreshPreviewOutputs();
  } else if (action === "remove-input" && node) {
    node.input_nodes.splice(Number(button.dataset.index), 1);
    state.pickingInput = null;
    markDirty(node.id);
    renderInputs();
    renderNodeList();
    refreshNodeSummary();
    refreshPreviewOutputs();
  } else if (action === "move-input" && node) {
    const index = Number(button.dataset.index);
    const next = index + Number(button.dataset.direction);
    if (next < 0 || next >= node.input_nodes.length) return;
    [node.input_nodes[index], node.input_nodes[next]] = [node.input_nodes[next], node.input_nodes[index]];
    markDirty(node.id);
    renderInputs();
    refreshNodeSummary();
    refreshPreviewOutputs();
  } else if (action === "pick-point" && node) {
    if (!state.image) return showToast("请先选择一张测试画面");
    state.pickingInput = Number(button.dataset.index);
    state.mode = "pick-point";
    renderInputs();
  } else if (action === "draw-roi" && node) {
    if (!state.image) return showToast("请先选择一张测试画面");
    state.activeCondition = Number(button.dataset.index ?? state.activeCondition);
    state.roiIndex = state.activeCondition;
    state.mode = "roi";
    showToast("在画面上拖拽框选 ROI，Esc 取消");
  } else if (action === "clear-roi" && node) {
    const condition = node.conditions[Number(button.dataset.index ?? state.activeCondition)];
    if (!condition) return;
    condition.roi = null;
    markDirty(node.id);
    renderEditor();
    if (state.previewPath) selectPreview(state.previewPath).catch((error) => showError(error.message));
  } else if (action === "crop-template" && node) {
    if (!state.image || !state.previewPath) return showToast("请先选择一张测试画面");
    const index = Number(button.dataset.index ?? state.activeCondition);
    const field = descriptorFor(node.conditions[index])?.fields.find(
      (spec) => spec.kind === "asset" && spec.key === button.dataset.field,
    );
    if (!field) return showToast("当前条件没有模板字段");
    state.activeCondition = index;
    state.cropIndex = index;
    state.cropField = field.key;
    setPasteTarget({ kind: "template", nodeId: node.id, conditionIndex: index, fieldKey: field.key });
    state.mode = "crop";
    showToast("在画面上拖拽框选模板区域，Esc 取消");
  } else if (action === "confirm-crop") {
    await confirmCrop();
  } else if (action === "cancel-crop") {
    state.pendingCrop = null;
    state.cropField = null;
    renderEditor();
  }
}
