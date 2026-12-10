import { elements, escapeHtml, imageUrl, markDirty, requestJson, showToast, state } from "./core.js";
import { assetFieldFor, descriptorFor, nodeTests, selectedNode } from "./domain.js";
import { renderAll } from "./render/index.js";
import { selectPreview } from "./preview.js";

function usageCount(kind, path) {
  const conditions = state.nodes.flatMap((node) => node.conditions);
  if (kind === "template") {
    return conditions.reduce((count, condition) => {
      const field = descriptorFor(condition)?.fields.find((item) => item.kind === "asset");
      return count + Number(Boolean(field) && condition[field.key] === path);
    }, 0);
  }
  return conditions.reduce(
    (count, condition) => count + Number((condition.test_screenshots || []).some((item) => item.screenshot === path)),
    0,
  );
}

export function renderAssets() {
  document.querySelectorAll("[data-asset-kind]").forEach((button) => {
    button.setAttribute("aria-pressed", String(button.dataset.assetKind === state.assetKind));
  });
  const assets = state.assetKind === "template" ? state.templates : state.corpus;
  const query = state.assetSearch.toLowerCase();
  const filtered = assets.filter((item) => `${item.name} ${item.path} ${item.page}`.toLowerCase().includes(query));
  elements.assetGrid.innerHTML = filtered.slice(0, 120).map((item) => {
    const usage = usageCount(state.assetKind, item.path);
    return `
    <article class="asset-card">
      <img src="${imageUrl(state.assetKind, item.path)}" alt="${escapeHtml(item.name)}" loading="lazy" />
      <div><strong title="${escapeHtml(item.path)}">${escapeHtml(item.name)}</strong><p>${escapeHtml(item.path)}</p><span class="pill">${usage} 个节点引用</span></div>
      <button class="text-button danger-text" type="button" data-delete-asset="${escapeHtml(item.path)}" ${usage ? 'disabled title="先解除节点引用再删除文件"' : ""}>删除文件</button>
    </article>`;
  }).join("") || '<p class="validation-empty">没有匹配的图片。</p>';
  if (filtered.length > 120) elements.assetGrid.insertAdjacentHTML("beforeend", `<p class="muted">仅显示前 120 张，请使用筛选查找其他图片。</p>`);
}

export async function uploadImage(kind, file, target = "node", destination = null) {
  if (!file) return;
  const node = selectedNode();
  if (target === "node" && node?.readonly) throw new Error("只读节点不能关联或替换图片，请在图片资源中上传");
  if (kind === "template" && target === "node" && !node) throw new Error("请先选择匹配节点");
  if (destination?.nodeId && destination.nodeId !== node?.id) throw new Error("节点已切换，请重新上传模板");
  const query = new URLSearchParams({ kind, name: file.name });
  const item = await requestJson(`/api/upload?${query}`, {
    method: "POST",
    headers: { "Content-Type": file.type || "application/octet-stream" },
    body: file,
  });
  if (kind === "template") {
    state.templates.push(item);
    state.templates.sort((a, b) => a.path.localeCompare(b.path));
    if (node && target === "node") {
      const index = destination?.conditionIndex ?? state.activeCondition;
      const condition = node.conditions[index];
      const fieldKey = destination?.fieldKey || assetFieldFor(condition)?.key;
      const field = descriptorFor(condition)?.fields.find((spec) => spec.kind === "asset" && spec.key === fieldKey);
      if (!condition || !field) throw new Error("未找到模板目标条件");
      condition[field.key] = item.path;
      state.activeCondition = index;
      state.preview = null;
      state.pasteTarget = { kind: "template", nodeId: node.id, conditionIndex: index, fieldKey: field.key };
      markDirty(node.id);
    }
  } else {
    state.corpus.push(item);
    if (node && target === "node") {
      nodeTests(node).push({ screenshot: item.path, expected_match: true });
      state.pasteTarget = { kind: "screenshot", nodeId: node.id };
      await selectPreview(item.path);
      markDirty(node.id);
    }
  }
  renderAll();
  if (elements.assetDialog.open) renderAssets();
  showToast(`${kind === "template" ? "模板" : "测试画面"}上传成功`);
}
