import { elements, markDirty, requestJson, showError, showToast, state } from "./core.js";
import { descriptorFor, selectedNode } from "./domain.js";
import { clampRect, drawPreview, normalizedDrag } from "./canvas.js";
import { renderAll } from "./render/index.js";
import { renderEditor } from "./render/editor.js";
import { selectPreview } from "./preview.js";
import { renderAssets } from "./assets.js";

export function finishDrag() {
  const rect = normalizedDrag();
  const mode = state.mode;
  state.drag = null;
  state.mode = null;
  if (!rect || rect.width < 4 || rect.height < 4) {
    drawPreview();
    return;
  }
  if (mode === "roi") {
    commitRoi(clampRect(rect), state.roiIndex);
  } else if (mode === "crop") {
    state.pendingCrop = { ...clampRect(rect), index: state.cropIndex, field: state.cropField };
    renderEditor();
  } else {
    drawPreview();
  }
}

async function commitRoi(rect, index) {
  const node = selectedNode();
  const condition = node?.conditions?.[index];
  if (!node || node.readonly || !condition) return;
  condition.roi = [rect.x, rect.y, rect.x + rect.width, rect.y + rect.height];
  markDirty(node.id);
  renderEditor();
  if (state.previewPath) {
    try { await selectPreview(state.previewPath); } catch (error) { showError(error.message); }
  }
}

export async function confirmCrop() {
  const node = selectedNode();
  const rect = state.pendingCrop;
  const condition = node?.conditions?.[rect?.index ?? 0];
  if (!node || node.readonly || !rect || !condition || !state.previewPath) return;
  const item = await requestJson("/api/templates/crop", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ screenshot: state.previewPath, x: rect.x, y: rect.y, width: rect.width, height: rect.height }),
  });
  state.pendingCrop = null;
  state.templates.push(item);
  state.templates.sort((a, b) => a.path.localeCompare(b.path));
  const assetField = descriptorFor(condition)?.fields.find(
    (field) => field.kind === "asset" && (!rect.field || field.key === rect.field),
  );
  if (assetField) {
    condition[assetField.key] = item.path;
    state.activeCondition = rect.index;
    state.pasteTarget = { kind: "template", nodeId: node.id, conditionIndex: rect.index, fieldKey: assetField.key };
  }
  state.cropField = null;
  markDirty(node.id);
  renderAll();
  if (state.previewPath) {
    try { await selectPreview(state.previewPath); } catch (error) { showError(error.message); }
  }
  if (elements.assetDialog.open) renderAssets();
  showToast("已保存为模板");
}
