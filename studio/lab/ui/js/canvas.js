import { $, state } from "./core.js";
import { inputSourceNames, selectedNode } from "./domain.js";

export function fitZoomFor(image) {
  const wrap = $("#canvasWrap");
  if (!wrap || !image) return 1;
  const width = Math.max(120, wrap.clientWidth - 28);
  const height = Math.max(120, 532);
  return Math.min(width / image.naturalWidth, height / image.naturalHeight, 1);
}

export function applyCanvasZoom() {
  const stack = $("#canvasStack");
  if (!stack || !state.image) return;
  if (state.fitMode) state.zoom = fitZoomFor(state.image);
  state.zoom = Math.min(8, Math.max(0.1, state.zoom));
  stack.style.width = `${Math.max(1, Math.round(state.image.naturalWidth * state.zoom))}px`;
  stack.style.height = `${Math.max(1, Math.round(state.image.naturalHeight * state.zoom))}px`;
  const label = $("#zoomLabel");
  if (label) label.textContent = `${Math.round(state.zoom * 100)}%`;
}

export function setZoom(zoom) {
  state.fitMode = false;
  state.zoom = zoom;
  drawPreview();
}

export function drawPreview() {
  const canvas = $("#previewCanvas");
  const overlay = $("#overlayCanvas");
  if (!canvas || !state.image) return;
  canvas.width = state.image.naturalWidth;
  canvas.height = state.image.naturalHeight;
  applyCanvasZoom();
  document.querySelectorAll('.canvas-toolbar [data-action^="zoom-"]').forEach((button) => {
    button.disabled = false;
  });
  const context = canvas.getContext("2d");
  context.drawImage(state.image, 0, 0);
  const usedSources = state.preview?.results?.length
    ? inputSourceNames(selectedNode(), state.preview.results)
    : new Set();
  for (const item of state.preview?.overlays || []) {
    const isAnchor = usedSources.has(item.source)
      && item.state === "hit"
      && String(item.label || "").endsWith("match");
    drawOverlayBox(context, item, isAnchor);
  }
  if (!overlay) return;
  overlay.width = canvas.width;
  overlay.height = canvas.height;
  const overlayContext = overlay.getContext("2d");
  overlayContext.clearRect(0, 0, overlay.width, overlay.height);
  const draft = state.drag ? normalizedDrag() : state.pendingCrop;
  if (draft) {
    drawOverlayBox(overlayContext, { kind: "rect", ...draft, state: state.pendingCrop ? "crop" : "draft" });
  }
}

export function normalizedDrag() {
  if (!state.drag) return null;
  const { start, current } = state.drag;
  return {
    x: Math.min(start.x, current.x),
    y: Math.min(start.y, current.y),
    width: Math.abs(current.x - start.x),
    height: Math.abs(current.y - start.y),
  };
}

export function clampRect(rect) {
  const width = state.image?.naturalWidth || rect.x + rect.width;
  const height = state.image?.naturalHeight || rect.y + rect.height;
  const x = Math.max(0, Math.min(rect.x, width - 1));
  const y = Math.max(0, Math.min(rect.y, height - 1));
  return {
    x,
    y,
    width: Math.max(0, Math.min(rect.width, width - x)),
    height: Math.max(0, Math.min(rect.height, height - y)),
  };
}

export function drawOverlayBox(context, item, isAnchor = false) {
  if (!context || item.kind !== "rect") return;
  const colors = { hit: "#17b89a", miss: "#ef5b5b", roi: "#3b82c4", draft: "#d18a1f", crop: "#d18a1f" };
  const dashed = !isAnchor && (item.state === "roi" || item.state === "draft" || item.state === "crop");
  const stroke = isAnchor ? "#b46a00" : colors[item.state] || "#3b82c4";
  context.save();
  context.strokeStyle = stroke;
  context.lineWidth = isAnchor
    ? Math.max(3, (context.canvas.width || 1) / 330)
    : Math.max(2, (context.canvas.width || 1) / 500);
  context.setLineDash(dashed ? [8, 6] : []);
  context.strokeRect(item.x, item.y, item.width, item.height);
  const label = isAnchor ? `${item.label || "match"} · 输入来源` : item.label;
  if (label) {
    context.setLineDash([]);
    context.fillStyle = stroke;
    context.font = `${Math.max(12, Math.round((context.canvas.width || 1) / 90))}px sans-serif`;
    context.fillText(label, item.x + 4, Math.max(14, item.y - 6));
  }
  context.restore();
}

export function canvasPoint(event, canvas) {
  const rect = canvas.getBoundingClientRect();
  return {
    x: Math.round((event.clientX - rect.left) * canvas.width / rect.width),
    y: Math.round((event.clientY - rect.top) * canvas.height / rect.height),
  };
}
