import { $, state } from "./core.js";
import { assetFieldFor, descriptorFor, selectedNode } from "./domain.js";

export function templateTargetForCondition(node, index) {
  const condition = node?.conditions?.[index];
  const field = assetFieldFor(condition);
  if (!field) return { kind: "screenshot", nodeId: node?.id ?? null };
  return { kind: "template", nodeId: node.id, conditionIndex: index, fieldKey: field.key };
}

export function defaultPasteTarget(node = selectedNode(), index = state.activeCondition) {
  if (!node) return null;
  if (node.readonly) return { kind: "screenshot", nodeId: node.id };
  const conditionIndex = Math.max(0, Math.min(index, node.conditions.length - 1));
  const condition = node.conditions[conditionIndex];
  const field = assetFieldFor(condition);
  if (field && !condition[field.key]) {
    return { kind: "template", nodeId: node.id, conditionIndex, fieldKey: field.key };
  }
  return { kind: "screenshot", nodeId: node.id };
}

export function ensurePasteTarget() {
  const node = selectedNode();
  if (!node) {
    state.pasteTarget = null;
    return;
  }
  const target = state.pasteTarget;
  if (target && target.nodeId === node.id) {
    if (target.kind === "screenshot") return;
    const condition = node.conditions[target.conditionIndex];
    const field = descriptorFor(condition)?.fields.find((spec) => spec.kind === "asset" && spec.key === target.fieldKey);
    if (field) return;
  }
  state.pasteTarget = defaultPasteTarget(node);
}

export function templateTargetFromZone(zone) {
  return {
    kind: "template",
    nodeId: state.selectedId,
    conditionIndex: Number(zone.dataset.conditionIndex),
    fieldKey: zone.dataset.conditionField,
  };
}

export function updatePasteTargetUI() {
  const target = state.pasteTarget;
  document.querySelectorAll("[data-paste-zone='template']").forEach((zone) => {
    const active = Boolean(target)
      && target.kind === "template"
      && target.nodeId === state.selectedId
      && Number(zone.dataset.conditionIndex) === target.conditionIndex
      && zone.dataset.conditionField === target.fieldKey;
    zone.classList.toggle("paste-target", active);
    const badge = zone.querySelector(".paste-badge");
    if (badge) badge.hidden = !active;
  });
  const screenshotActive = Boolean(target) && target.kind === "screenshot" && target.nodeId === state.selectedId;
  const screenshotZone = document.querySelector("[data-paste-zone='screenshot']");
  if (screenshotZone) screenshotZone.classList.toggle("paste-target", screenshotActive);
  const hint = $("#testPasteHint");
  if (hint) {
    hint.textContent = !target
      ? "点击模板卡片或此处选择 Ctrl+V 目标"
      : screenshotActive
        ? "Ctrl+V 将粘贴为当前节点的测试画面"
        : "Ctrl+V 当前目标是模板；点击此处切换为测试画面";
    hint.classList.toggle("paste-target-hint", screenshotActive);
  }
}

export function setPasteTarget(target) {
  state.pasteTarget = target;
  updatePasteTargetUI();
}

export function updateAssetSizes() {
  const labels = Array.from(document.querySelectorAll("[data-template-size]"));
  document.querySelectorAll("[data-template-preview]").forEach((image) => {
    const key = image.dataset.templatePreview;
    const label = labels.find((item) => item.dataset.templateSize === key);
    if (!label) return;
    const show = () => {
      if (!image.isConnected) return;
      label.textContent = image.naturalWidth
        ? `${image.naturalWidth} × ${image.naturalHeight} px`
        : "无法读取尺寸";
    };
    if (image.complete) {
      show();
    } else {
      image.addEventListener("load", show, { once: true });
      image.addEventListener("error", show, { once: true });
    }
  });
}
