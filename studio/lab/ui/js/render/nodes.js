import { elements, escapeHtml, state } from "../core.js";
import { conditionNames, conditionPhrase, inputActionText, modeLabel, nodeSearchText } from "../domain.js";

export function renderNodeList() {
  const query = elements.nodeSearch.value.trim().toLowerCase();
  const nodes = state.nodes.filter((node) => nodeSearchText(node).includes(query));
  const scrollTop = elements.nodeList.scrollTop;
  elements.nodeCount.textContent = `${state.nodes.length} 个节点 · ${state.nodes.filter((node) => node.enabled).length} 启用 · 自上而下优先`;
  elements.nodeList.innerHTML = nodes.length ? nodes.map((node) => {
    const index = state.nodes.indexOf(node);
    const selected = node.id === state.selectedId;
    return `
      <div class="node-row ${selected ? "selected" : ""}" data-node-id="${escapeHtml(node.id)}">
        <div class="node-row-main">
          <span class="node-index">${String(index + 1).padStart(2, "0")}</span>
          <button class="node-item" type="button" aria-pressed="${selected}">
            <span class="node-item-title">${escapeHtml(node.name)}${state.dirtyNodes.has(node.id) ? '<span class="node-dirty" title="有未保存修改"></span>' : ""}</span>
            <span class="node-item-meta">${escapeHtml(modeLabel(node.mode))} · ${escapeHtml(conditionNames(node))}${node.state ? ` · ${escapeHtml(node.state)}` : ""}</span>
            <span class="node-item-foot">${node.conditions.reduce((count, condition) => count + (condition.test_screenshots || []).length, 0)} 张测试画面 · ${node.input_nodes.length} 个输入${node.enabled ? "" : " · 已停用"}${node.readonly ? " · 只读" : ""}</span>
          </button>
        </div>
        <div class="node-row-actions">
          <label class="node-toggle" title="启用或停用节点"><input type="checkbox" data-node-toggle="${escapeHtml(node.id)}" ${node.enabled ? "checked" : ""} ${node.readonly ? "disabled" : ""} /><span>启用</span></label>
          <span class="node-drag" draggable="true" data-drag-node="${escapeHtml(node.id)}" title="拖拽调整触发优先级">⠿</span>
          <button class="node-move" type="button" data-action="move-node" data-node-id="${escapeHtml(node.id)}" data-direction="-1" ${index === 0 ? "disabled" : ""} title="上移优先级" aria-label="上移优先级">↑</button>
          <button class="node-move" type="button" data-action="move-node" data-node-id="${escapeHtml(node.id)}" data-direction="1" ${index === state.nodes.length - 1 ? "disabled" : ""} title="下移优先级" aria-label="下移优先级">↓</button>
          <button class="node-copy" type="button" data-action="duplicate-node" data-node-id="${escapeHtml(node.id)}" ${node.readonly ? "disabled" : ""} title="复制节点" aria-label="复制节点">复制</button>
        </div>
      </div>`;
  }).join("") : '<p class="list-empty">没有匹配的节点。</p>';
  elements.nodeList.scrollTop = scrollTop;
}

export function clearDropMarkers() {
  elements.nodeList.querySelectorAll(".drop-before, .drop-after").forEach((row) => {
    row.classList.remove("drop-before", "drop-after");
  });
}

export function renderNodeSummary(node) {
  const inputs = node.input_nodes.filter((item) => item.enabled !== false);
  const thenText = inputs.length
    ? inputs.map((item) => inputActionText(item)).join(" → ")
    : "仅识别，不执行输入";
  return `
    <span class="summary-key">IF</span>
    <span>${escapeHtml(conditionPhrase(node))}</span>
    <span class="summary-arrow">→</span>
    <span class="summary-key">THEN</span>
    <span>${escapeHtml(thenText)}</span>
    ${node.enabled ? "" : '<span class="pill">已停用</span>'}`;
}
