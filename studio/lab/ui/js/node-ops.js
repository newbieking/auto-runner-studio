import { $, markDirty, showToast, state } from "./core.js";
import { defaultConditionFor, editableTypes, uniqueConditionName } from "./domain.js";
import { renderAll } from "./render/index.js";
import { renderNodeList } from "./render/nodes.js";

export function selectNode(id) {
  state.previewToken += 1;
  state.selectedId = id;
  state.pasteTarget = null;
  state.templateUploadTarget = null;
  state.previewPath = "";
  state.preview = null;
  state.previewLoading = false;
  state.image = null;
  state.testResults = [];
  state.pickingInput = null;
  state.mode = null;
  state.drag = null;
  state.activeCondition = 0;
  state.pendingCrop = null;
  state.cropField = null;
  state.zoom = 1;
  state.fitMode = true;
  renderAll();
}

export function addNode() {
  const types = editableTypes();
  const selected = $("#newNodeType")?.value;
  const type = state.nodeTypes.find((item) => item.id === selected) || types[0];
  if (!type) return showToast("没有可用的节点类型");
  const suffix = state.nodes.length + 1;
  const id = `node_${Date.now().toString(36)}`;
  state.nodes.push({
    id,
    name: `新匹配节点 ${suffix}`,
    enabled: true,
    state: "",
    mode: "single",
    conditions: [defaultConditionFor(type)],
    input_nodes: [],
  });
  markDirty(id);
  selectNode(id);
}

export function moveNode(nodeId, direction) {
  const index = state.nodes.findIndex((node) => node.id === nodeId);
  const next = index + direction;
  if (index < 0 || next < 0 || next >= state.nodes.length) return;
  [state.nodes[index], state.nodes[next]] = [state.nodes[next], state.nodes[index]];
  markDirty();
  renderNodeList();
}

export function reorderNode(fromId, toId, before) {
  const from = state.nodes.findIndex((node) => node.id === fromId);
  if (from < 0 || fromId === toId) return;
  const [node] = state.nodes.splice(from, 1);
  let to = state.nodes.findIndex((item) => item.id === toId);
  if (to < 0) {
    state.nodes.splice(from, 0, node);
    return;
  }
  if (!before) to += 1;
  state.nodes.splice(to, 0, node);
  markDirty();
}

export function duplicateNode(node) {
  if (!node || node.readonly) return showToast("只读节点不能复制");
  const used = new Set(state.nodes.flatMap((item) => item.conditions.map((condition) => condition.name)));
  const clone = JSON.parse(JSON.stringify(node));
  clone.id = `node_${Date.now().toString(36)}`;
  while (state.nodes.some((item) => item.id === clone.id)) clone.id += "x";
  clone.name = `${node.name} 副本`;
  const renamed = new Map();
  clone.conditions = node.conditions.map((condition) => {
    const copy = JSON.parse(JSON.stringify(condition));
    copy.name = uniqueConditionName(used);
    renamed.set(condition.name, copy.name);
    delete copy.editor_id;
    return copy;
  });
  clone.input_nodes = (clone.input_nodes || []).map((item) => {
    if (item.source && item.source !== "*") item.source = renamed.get(item.source) || item.source;
    if (item.end_source && item.end_source !== "*") item.end_source = renamed.get(item.end_source) || item.end_source;
    return item;
  });
  state.nodes.splice(state.nodes.indexOf(node) + 1, 0, clone);
  markDirty(clone.id);
  selectNode(clone.id);
  showToast("已复制节点，保存后生效");
}
