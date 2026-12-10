import { $, clearError, elements, markDirty, requestJson, showError, showToast, state } from "./core.js";
import { selectedNode } from "./domain.js";
import { setPasteTarget, templateTargetFromZone } from "./paste-target.js";
import { canvasPoint, drawPreview } from "./canvas.js";
import { addNode, reorderNode, selectNode } from "./node-ops.js";
import { handleAction } from "./actions.js";
import { handlePaste } from "./paste-handler.js";
import { finishDrag } from "./roi-crop.js";
import { renderAssets, uploadImage } from "./assets.js";
import { handleEditorChange, handleInputChange } from "./changes.js";
import { createProject } from "./projects.js";
import { copyDebugCommand, debugCommand, exportConfig, saveWorkspace, validateWorkspace } from "./workspace.js";
import { renderAll } from "./render/index.js";
import { renderEditor } from "./render/editor.js";
import { renderInputs } from "./render/inputs.js";
import { clearDropMarkers, renderNodeList } from "./render/nodes.js";
import { refreshNodeSummary, refreshPreviewOutputs } from "./render/status.js";

export function bindEvents() {
  $("#createProjectForm").addEventListener("submit", createProject);
  $("#projectList").addEventListener("click", (event) => {
    const button = event.target.closest("[data-project-id]");
    if (button) window.location.assign(`/?project=${encodeURIComponent(button.dataset.projectId)}`);
  });
  $("#switchProject").addEventListener("click", () => {
    if (state.dirty) $("#switchProjectDialog").showModal();
    else window.location.assign("/");
  });
  $("#cancelSwitchProject").addEventListener("click", () => $("#switchProjectDialog").close());
  $("#confirmSwitchProject").addEventListener("click", () => {
    state.dirty = false;
    window.location.assign("/");
  });
  document.addEventListener("paste", handlePaste);
  document.addEventListener("focusin", (event) => {
    if (!(event.target instanceof Element) || !state.selectedId) return;
    const templateZone = event.target.closest("[data-paste-zone='template']");
    if (templateZone) {
      setPasteTarget(templateTargetFromZone(templateZone));
      return;
    }
    if (event.target.closest("[data-paste-kind='screenshot']")) {
      setPasteTarget({ kind: "screenshot", nodeId: state.selectedId });
    }
  });
  document.addEventListener("click", async (event) => {
    if (event.target instanceof Element) {
      const templateZone = event.target.closest("[data-paste-zone='template']");
      if (templateZone && state.selectedId) {
        setPasteTarget(templateTargetFromZone(templateZone));
      } else if (event.target.closest("[data-paste-kind='screenshot']") && state.selectedId) {
        setPasteTarget({ kind: "screenshot", nodeId: state.selectedId });
      }
    }
    if (event.target.closest(".node-toggle, [data-drag-node]")) return;
    const assetDelete = event.target.closest("[data-delete-asset]");
    if (assetDelete) {
      const path = assetDelete.dataset.deleteAsset;
      if (!confirm(`确定删除图片文件？\n${path}`)) return;
      try {
        await requestJson("/api/assets/delete", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ kind: state.assetKind, path }),
        });
        const key = state.assetKind === "template" ? "templates" : "corpus";
        state[key] = state[key].filter((item) => item.path !== path);
        renderAssets();
        renderAll();
        showToast("图片文件已删除");
      } catch (error) {
        showError(error.message);
      }
      return;
    }
    const actionButton = event.target.closest("[data-action]");
    if (actionButton) {
      try { await handleAction(actionButton); } catch (error) { showError(error.message); }
      return;
    }
    const nodeRow = event.target.closest("[data-node-id]");
    if (nodeRow && nodeRow.dataset.nodeId !== state.selectedId) return selectNode(nodeRow.dataset.nodeId);
  });
  document.addEventListener("change", (event) => {
    const toggle = event.target.matches("[data-node-toggle]") ? event.target : null;
    if (!toggle) return;
    const node = state.nodes.find((item) => item.id === toggle.dataset.nodeToggle);
    if (!node || node.readonly) return;
    node.enabled = toggle.checked;
    markDirty(node.id);
    renderNodeList();
    if (state.selectedId === node.id) {
      renderEditor();
      refreshPreviewOutputs();
    }
  });
  elements.nodeList.addEventListener("dragstart", (event) => {
    const handle = event.target.closest("[data-drag-node]");
    if (!handle) {
      event.preventDefault();
      return;
    }
    state.dragNodeId = handle.dataset.dragNode;
    event.dataTransfer.effectAllowed = "move";
    event.dataTransfer.setData("text/plain", state.dragNodeId);
    elements.nodeList.classList.add("is-dragging");
  });
  elements.nodeList.addEventListener("dragover", (event) => {
    const row = event.target.closest(".node-row");
    if (!row || !state.dragNodeId || row.dataset.nodeId === state.dragNodeId) return;
    event.preventDefault();
    event.dataTransfer.dropEffect = "move";
    clearDropMarkers();
    const bounds = row.getBoundingClientRect();
    row.classList.add(event.clientY < bounds.top + bounds.height / 2 ? "drop-before" : "drop-after");
  });
  elements.nodeList.addEventListener("dragleave", (event) => {
    if (!elements.nodeList.contains(event.relatedTarget)) clearDropMarkers();
  });
  elements.nodeList.addEventListener("drop", (event) => {
    const row = event.target.closest(".node-row");
    if (!row || !state.dragNodeId) return;
    event.preventDefault();
    reorderNode(state.dragNodeId, row.dataset.nodeId, row.classList.contains("drop-before"));
    clearDropMarkers();
    state.dragNodeId = null;
    elements.nodeList.classList.remove("is-dragging");
    renderNodeList();
  });
  elements.nodeList.addEventListener("dragend", () => {
    state.dragNodeId = null;
    clearDropMarkers();
    elements.nodeList.classList.remove("is-dragging");
  });
  elements.nodeSearch.addEventListener("input", renderNodeList);
  elements.editorPanel.addEventListener("input", (event) => {
    if (event.target.matches("input:not([type]), input[type='text'], input[type='number'], input[type='search']")) {
      handleEditorChange(event);
    }
  });
  elements.editorPanel.addEventListener("change", handleEditorChange);
  elements.inputPanel.addEventListener("input", (event) => {
    if (event.target.matches("input:not([type]), input[type='text'], input[type='number'], input[type='search']")) {
      handleInputChange(event);
    }
  });
  elements.inputPanel.addEventListener("change", handleInputChange);
  $("#screenshotUploadInput").addEventListener("change", async (event) => {
    const file = event.target.files[0];
    event.target.value = "";
    try { await uploadImage("screenshot", file); } catch (error) { showError(error.message); }
  });
  $("#templateUploadInput").addEventListener("change", async (event) => {
    const file = event.target.files[0];
    event.target.value = "";
    const destination = state.templateUploadTarget;
    state.templateUploadTarget = null;
    try { await uploadImage("template", file, "node", destination); } catch (error) { showError(error.message); }
  });
  const acceptsFiles = (event) => Array.from(event.dataTransfer?.types || []).includes("Files");
  elements.editorPanel.addEventListener("dragover", (event) => {
    const zone = event.target.closest("[data-paste-zone='template']");
    if (!zone || !acceptsFiles(event)) return;
    event.preventDefault();
    event.dataTransfer.dropEffect = "copy";
    zone.classList.add("drag-over");
  });
  elements.editorPanel.addEventListener("dragleave", (event) => {
    const zone = event.target.closest("[data-paste-zone='template']");
    if (zone && !zone.contains(event.relatedTarget)) zone.classList.remove("drag-over");
  });
  elements.editorPanel.addEventListener("drop", async (event) => {
    const zone = event.target.closest("[data-paste-zone='template']");
    if (!zone || !acceptsFiles(event)) return;
    event.preventDefault();
    zone.classList.remove("drag-over");
    const file = event.dataTransfer.files[0];
    const isImage = file && (file.type.startsWith("image/") || /\.(png|jpe?g|webp)$/i.test(file.name));
    if (!isImage) return showToast("请拖入图片文件");
    const target = templateTargetFromZone(zone);
    setPasteTarget(target);
    try { await uploadImage("template", file, "node", target); } catch (error) { showError(error.message); }
  });
  document.addEventListener("dragend", () => {
    document.querySelectorAll(".asset-field.drag-over").forEach((zone) => zone.classList.remove("drag-over"));
  });
  elements.editorPanel.addEventListener("click", (event) => {
    const canvas = event.target.closest("#overlayCanvas, #previewCanvas");
    if (!canvas || state.pickingInput === null || !state.image) return;
    const node = selectedNode();
    const item = node?.input_nodes[state.pickingInput];
    if (!item) return;
    const point = canvasPoint(event, canvas);
    item.x = point.x;
    item.y = point.y;
    state.pickingInput = null;
    state.mode = null;
    markDirty(node.id);
    renderInputs();
    refreshNodeSummary();
    refreshPreviewOutputs();
    showToast(`已取点 (${item.x}, ${item.y})`);
  });
  elements.editorPanel.addEventListener("pointerdown", (event) => {
    if (state.mode !== "roi" && state.mode !== "crop") return;
    if (event.button !== 0) return;
    const canvas = event.target.closest("#overlayCanvas, #previewCanvas");
    if (!canvas || !state.image) return;
    event.preventDefault();
    try { canvas.setPointerCapture(event.pointerId); } catch (error) { /* capture is best-effort */ }
    const point = canvasPoint(event, canvas);
    state.drag = { start: point, current: point };
    drawPreview();
  });
  document.addEventListener("pointermove", (event) => {
    const hovered = event.target instanceof Element ? event.target.closest("#overlayCanvas, #previewCanvas") : null;
    if (hovered && state.image) {
      const point = canvasPoint(event, hovered);
      const label = $("#canvasCoords");
      if (label) label.textContent = `坐标 ${point.x}, ${point.y}`;
    }
    if (!state.drag) return;
    const canvas = $("#overlayCanvas") || $("#previewCanvas");
    if (!canvas) return;
    state.drag.current = canvasPoint(event, canvas);
    drawPreview();
  });
  document.addEventListener("pointerup", () => {
    if (state.drag) finishDrag();
  });
  document.addEventListener("pointercancel", () => {
    if (!state.drag) return;
    state.drag = null;
    state.mode = null;
    drawPreview();
  });
  document.addEventListener("keydown", (event) => {
    if (event.key !== "Escape") return;
    if (!state.drag && !state.pendingCrop && !state.mode && state.pickingInput === null) return;
    state.drag = null;
    state.pendingCrop = null;
    state.cropField = null;
    state.mode = null;
    state.pickingInput = null;
    renderEditor();
  });
  $("#addNode").addEventListener("click", addNode);
  elements.save.addEventListener("click", () => saveWorkspace().catch((error) => showError(error.message)));
  $("#exportConfig").addEventListener("click", () => exportConfig().catch((error) => showError(error.message)));
  $("#validateWorkspace").addEventListener("click", () => validateWorkspace().catch((error) => showError(error.message)));
  $("#debugCommand").addEventListener("click", () => debugCommand().catch((error) => showError(error.message)));
  $("#copyDebugCommand").addEventListener("click", () => copyDebugCommand());
  $("#closeDebug").addEventListener("click", () => elements.debugDialog.close());
  $("#downloadExport").addEventListener("click", () => {
    const url = URL.createObjectURL(new Blob([elements.exportPreview.textContent], { type: "application/json" }));
    const link = document.createElement("a");
    link.href = url;
    link.download = `automation-${state.project.id}-v5.json`;
    link.click();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
  });
  $("#closeExport").addEventListener("click", () => elements.exportDialog.close());
  $("#openAssets").addEventListener("click", () => { elements.assetDialog.showModal(); renderAssets(); });
  $("#closeAssets").addEventListener("click", () => elements.assetDialog.close());
  elements.assetSearch.addEventListener("input", () => { state.assetSearch = elements.assetSearch.value; renderAssets(); });
  document.querySelectorAll("[data-asset-kind]").forEach((button) => button.addEventListener("click", () => {
    state.assetKind = button.dataset.assetKind;
    renderAssets();
  }));
  $("#assetUpload").addEventListener("click", () => $("#assetUploadInput").click());
  $("#assetUploadInput").addEventListener("change", async (event) => {
    const file = event.target.files[0];
    event.target.value = "";
    try { await uploadImage(state.assetKind, file, "asset"); } catch (error) { showError(error.message); }
  });
  $("#dismissError").addEventListener("click", clearError);
  window.addEventListener("resize", () => {
    if (state.fitMode && state.image) drawPreview();
  });
  window.addEventListener("beforeunload", (event) => {
    if (!state.dirty) return;
    event.preventDefault();
    event.returnValue = "";
  });
}
