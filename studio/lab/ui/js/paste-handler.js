import { elements, showError, state } from "./core.js";
import { descriptorFor, selectedNode } from "./domain.js";
import { setPasteTarget, templateTargetFromZone } from "./paste-target.js";
import { uploadImage } from "./assets.js";

export async function handlePaste(event) {
  if (!state.project) return;
  const imageItem = Array.from(event.clipboardData?.items || []).find((item) => item.type.startsWith("image/"));
  if (!imageItem) return;
  const image = imageItem.getAsFile();
  if (!image) return;
  event.preventDefault();
  const target = event.target instanceof Element ? event.target : document.activeElement;
  const extension = image.type === "image/jpeg" ? "jpg" : image.type === "image/webp" ? "webp" : "png";
  const file = image.name ? image : new File([image], `clipboard_${Date.now()}.${extension}`, { type: image.type });
  try {
    if (elements.assetDialog.open) {
      await uploadImage(state.assetKind, file, "asset");
      return;
    }
    const node = selectedNode();
    if (!node) {
      await uploadImage("screenshot", file, "node");
      return;
    }
    const templateZone = target instanceof Element ? target.closest("[data-paste-zone='template']") : null;
    const screenshotZone = target instanceof Element ? target.closest("[data-paste-kind='screenshot']") : null;
    let destination = templateZone ? templateTargetFromZone(templateZone) : null;
    if (!destination && !screenshotZone && state.pasteTarget?.kind === "template" && state.pasteTarget.nodeId === node.id) {
      destination = { ...state.pasteTarget };
    }
    if (destination) {
      const condition = node.conditions[destination.conditionIndex];
      const field = descriptorFor(condition)?.fields.find((spec) => spec.kind === "asset" && spec.key === destination.fieldKey);
      if (!condition || !field) destination = null;
    }
    if (destination) {
      setPasteTarget(destination);
      await uploadImage("template", file, "node", destination);
      return;
    }
    setPasteTarget({ kind: "screenshot", nodeId: node.id });
    await uploadImage("screenshot", file, "node");
  } catch (error) {
    showError(error.message);
  }
}
