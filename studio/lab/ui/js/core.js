export const $ = (selector) => document.querySelector(selector);

export const state = {
  project: null,
  corpus: [],
  templates: [],
  templateScales: [1.0],
  nodeTypes: [],
  inputTypes: [],
  platforms: [],
  platform: "cdp",
  nodes: [],
  selectedId: null,
  dirty: false,
  revision: null,
  productionConditions: new Set(),
  previewPath: "",
  previewToken: 0,
  preview: null,
  image: null,
  testResults: [],
  pickingInput: null,
  mode: null,
  drag: null,
  activeCondition: 0,
  roiIndex: 0,
  cropIndex: 0,
  cropField: null,
  pendingCrop: null,
  assetKind: "template",
  assetSearch: "",
  dirtyNodes: new Set(),
  dragNodeId: null,
  zoom: 1,
  fitMode: true,
  previewLoading: false,
  pasteTarget: null,
  templateUploadTarget: null,
};

export const elements = {
  nodeList: $("#nodeList"),
  nodeCount: $("#nodeCount"),
  nodeSearch: $("#nodeSearch"),
  editorPanel: $("#editorPanel"),
  inputPanel: $("#inputPanel"),
  save: $("#saveWorkspace"),
  toast: $("#toast"),
  errorBanner: $("#errorBanner"),
  errorText: $("#errorText"),
  assetDialog: $("#assetDialog"),
  assetGrid: $("#assetGrid"),
  assetSearch: $("#assetSearch"),
  exportDialog: $("#exportDialog"),
  exportPreview: $("#exportPreview"),
  debugButton: $("#debugCommand"),
  debugDialog: $("#debugDialog"),
  debugPreview: $("#debugCommandPreview"),
  debugStatus: $("#debugStatus"),
};

export function escapeHtml(value) {
  return String(value ?? "")
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;")
    .replaceAll("'", "&#039;");
}

export function projectUrl(path) {
  if (!state.project) throw new Error("请先创建或选择项目");
  const url = new URL(path, window.location.origin);
  url.searchParams.set("project", state.project.id);
  return url.pathname + url.search;
}

export function imageUrl(kind, path) {
  return projectUrl(`/${kind === "template" ? "templates" : "screenshots"}/${path.split("/").map(encodeURIComponent).join("/")}`);
}

export function assetName(path) {
  return String(path || "").split("/").pop() || "未选择";
}

export function markDirty(nodeId = null) {
  state.dirty = true;
  if (nodeId) state.dirtyNodes.add(nodeId);
  elements.save.textContent = "保存工作区 *";
}

export function showToast(message) {
  elements.toast.textContent = message;
  elements.toast.hidden = false;
  clearTimeout(showToast.timer);
  showToast.timer = setTimeout(() => { elements.toast.hidden = true; }, 4200);
}

export function showError(message) {
  if (elements.assetDialog.open) {
    showToast(message);
    return;
  }
  elements.errorText.textContent = message;
  elements.errorBanner.hidden = false;
  elements.errorBanner.scrollIntoView({ block: "nearest" });
}

export function clearError() {
  elements.errorBanner.hidden = true;
  elements.errorText.textContent = "";
}

export async function requestJson(url, options = {}) {
  const bare = url === "/api/projects" || url === "/api/node-types" || url === "/api/input-types";
  const response = await fetch(bare ? url : projectUrl(url), options);
  const data = await response.json().catch(() => ({}));
  if (!response.ok) throw new Error(data.error || `请求失败 (${response.status})`);
  return data;
}
