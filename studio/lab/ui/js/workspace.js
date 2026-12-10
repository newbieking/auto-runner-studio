import { clearError, elements, requestJson, showToast, state } from "./core.js";
import { renderAll } from "./render/index.js";

export async function saveWorkspace() {
  elements.save.disabled = true;
  try {
    const data = await requestJson("/api/workspace", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ nodes: state.nodes, revision: state.revision }),
    });
    state.nodes = data.nodes;
    state.revision = data.revision;
    state.dirty = false;
    state.dirtyNodes.clear();
    elements.save.textContent = "保存工作区";
    clearError();
    renderAll();
    showToast("工作区已保存");
  } finally {
    elements.save.disabled = false;
  }
}

export async function validateWorkspace() {
  await requestJson("/api/workspace/validate", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ nodes: state.nodes, revision: state.revision }),
  });
  clearError();
  showToast("配置校验通过；未保存草稿，也未发送输入");
}

export async function exportConfig() {
  if (state.dirty) return showToast("请先保存工作区，再导出已保存配置");
  const payload = await requestJson("/api/export");
  clearError();
  elements.exportPreview.textContent = JSON.stringify(payload.document, null, 2);
  elements.exportDialog.showModal();
}

let debugCopyHint = "";

export async function debugCommand() {
  elements.debugButton.disabled = true;
  try {
    await saveWorkspace();
    const payload = await requestJson("/api/run-command");
    elements.debugPreview.textContent = payload.command;
    debugCopyHint = payload.placeholder
      ? "命令会先切换到仓库根目录；请把 REPLACE_WITH_UNIQUE_URL_PART 换成目标 tab URL 的唯一片段，并确认 --port。"
      : "命令会先切换到仓库根目录；已使用插件默认 URL 过滤，请确认 --port 和目标 tab 匹配。";
    elements.debugStatus.textContent = "正在复制 PowerShell 命令…";
    elements.debugDialog.showModal();
    const copied = await copyText(payload.command);
    elements.debugStatus.textContent = copied
      ? `PowerShell 命令已复制（使用已保存的 draft.json）。${debugCopyHint}默认限制 20 步。`
      : "自动复制失败，已选中命令；请按 Ctrl+C 手动复制。";
    if (!copied) selectDebugPreview();
  } finally {
    elements.debugButton.disabled = false;
  }
}

export async function copyDebugCommand() {
  elements.debugStatus.textContent = "正在复制 PowerShell 命令…";
  const copied = await copyText(elements.debugPreview.textContent);
  elements.debugStatus.textContent = copied
    ? `PowerShell 命令已复制（使用已保存的 draft.json）。${debugCopyHint}默认限制 20 步。`
    : "自动复制失败，已选中命令；请按 Ctrl+C 手动复制。";
  if (!copied) selectDebugPreview();
}

function selectDebugPreview() {
  const range = document.createRange();
  range.selectNodeContents(elements.debugPreview);
  const selection = window.getSelection();
  if (!selection) return;
  selection.removeAllRanges();
  selection.addRange(range);
}

async function copyText(text) {
  try {
    await navigator.clipboard.writeText(text);
    return true;
  } catch (error) {
    const area = document.createElement("textarea");
    area.value = text;
    area.setAttribute("readonly", "");
    area.style.position = "fixed";
    area.style.top = "-1000px";
    document.body.appendChild(area);
    area.select();
    let copied = false;
    try { copied = document.execCommand("copy"); } catch (fallbackError) { copied = false; }
    area.remove();
    return copied;
  }
}
