import { imageUrl, requestJson, showError, state } from "./core.js";
import { missingAssets, selectedNode } from "./domain.js";
import { drawPreview } from "./canvas.js";
import { renderEditor } from "./render/editor.js";
import { refreshPreviewOutputs } from "./render/status.js";

export async function selectPreview(path, { preserveResults = false } = {}) {
  const node = selectedNode();
  if (!node || !path) return;
  const token = ++state.previewToken;
  const sameImage = state.previewPath === path;
  state.previewPath = path;
  state.preview = null;
  state.previewLoading = true;
  if (!preserveResults) state.testResults = [];
  if (!sameImage) {
    state.image = null;
    state.fitMode = true;
  }
  renderEditor();
  const image = new Image();
  const loaded = new Promise((resolve, reject) => {
    image.onload = resolve;
    image.onerror = () => reject(new Error("测试画面加载失败"));
  });
  image.src = imageUrl("screenshot", path);
  try {
    await loaded;
  } catch (error) {
    if (token === state.previewToken) {
      state.previewLoading = false;
      renderEditor();
      showError(error.message);
    }
    return;
  }
  if (token !== state.previewToken) return;
  state.image = image;
  drawPreview();
  try {
    const preview = await evaluateNodePreview(node, path, token);
    if (token !== state.previewToken || !preview) return;
    state.preview = preview;
  } finally {
    if (token === state.previewToken) {
      state.previewLoading = false;
      drawPreview();
      refreshPreviewOutputs();
    }
  }
}

async function evaluateNodePreview(node, path, token) {
  const results = [];
  for (const condition of node.conditions) {
    if (missingAssets(condition)) {
      results.push({ name: condition.name, matched: false, overlays: [], missing: true });
      continue;
    }
    try {
      const result = await requestJson("/api/match", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ screenshot: path, ...condition }),
      });
      if (token !== state.previewToken) return null;
      results.push({ name: condition.name, ...result });
    } catch (error) {
      if (token !== state.previewToken) return null;
      results.push({ name: condition.name, matched: false, overlays: [], error: error.message });
    }
  }
  return aggregatePreview(node, results);
}

function aggregatePreview(node, results) {
  const matched = node.mode === "all"
    ? results.every((item) => item.matched)
    : results.some((item) => item.matched);
  const overlays = results.flatMap((item) => (item.overlays || []).map((overlay) => ({
    ...overlay,
    source: item.name,
    label: results.length > 1 && overlay.label ? `${item.name}:${overlay.label}` : overlay.label,
    raw: overlay,
  })));
  return { matched, results, overlays };
}
