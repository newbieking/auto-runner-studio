import { $, escapeHtml, requestJson, showToast, state } from "./core.js";
import { editableTypes, platformLabel } from "./domain.js";
import { renderAll } from "./render/index.js";

export async function createProject(event) {
  event.preventDefault();
  const name = $("#projectName").value.trim();
  const error = $("#projectError");
  error.hidden = true;
  if (!name) {
    error.textContent = "请输入项目名称";
    error.hidden = false;
    $("#projectName").focus();
    return;
  }
  const button = $("#createProject");
  button.disabled = true;
  button.textContent = "创建中…";
  try {
    const data = await requestJson("/api/projects", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ name }),
    });
    window.location.assign(`/?project=${encodeURIComponent(data.project.id)}`);
  } catch (exception) {
    error.textContent = exception.message;
    error.hidden = false;
    button.disabled = false;
    button.textContent = "创建并进入";
  }
}

function renderNodeTypePicker() {
  const select = $("#newNodeType");
  if (!select) return;
  const types = editableTypes();
  select.innerHTML = types
    .map((type) => `<option value="${escapeHtml(type.id)}">${escapeHtml(type.label)}</option>`)
    .join("");
  select.hidden = types.length <= 1;
}

export async function bootstrap() {
  try {
    const [{ projects }, nodeTypes, inputTypes] = await Promise.all([
      requestJson("/api/projects"),
      requestJson("/api/node-types"),
      requestJson("/api/input-types"),
    ]);
    state.nodeTypes = nodeTypes.types;
    state.inputTypes = inputTypes.types;
    state.platforms = inputTypes.platforms;
    renderNodeTypePicker();
    $("#projectList").innerHTML = projects.length ? projects.map((project) => `
      <button class="panel project-card" type="button" data-project-id="${escapeHtml(project.id)}">
        <strong>${escapeHtml(project.name)}</strong>
        <span>独立节点 · 模板 · 测试画面 · 历史快照</span>
        <span class="project-open">进入项目 →</span>
      </button>
    `).join("") : '<p class="muted">还没有项目。创建第一个项目后即可配置匹配节点。</p>';
    const id = new URLSearchParams(window.location.search).get("project");
    if (!id) return;
    state.project = projects.find((project) => project.id === id) || null;
    if (!state.project) throw new Error("项目不存在，请重新选择或创建项目");
    const data = await requestJson("/api/bootstrap");
    state.corpus = data.corpus;
    state.templates = data.templates;
    state.nodes = data.nodes;
    state.revision = data.revision;
    state.productionConditions = new Set(data.production_conditions || []);
    state.templateScales = data.template_scales;
    state.platform = data.platform;
    state.selectedId = state.nodes[0]?.id || null;
    $("#pageTitle").textContent = state.project.name;
    $("#pageSubtitle").textContent = `平台：${platformLabel(state.platform)} · 当前项目的匹配节点、图片资源和配置独立保存。`;
    document.title = `${state.project.name} · 匹配节点工作台`;
    renderAll();
    $("#projectHome").hidden = true;
    $("#workspace").hidden = false;
    $("#workspaceActions").hidden = false;
    if (!state.nodes.length) showToast("项目已就绪，点击“新增”创建匹配节点");
  } catch (error) {
    state.project = null;
    $("#projectError").textContent = error.message;
    $("#projectError").hidden = false;
    showToast(error.message);
  }
}
