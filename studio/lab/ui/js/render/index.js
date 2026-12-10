import { ensurePasteTarget } from "../paste-target.js";
import { renderEditor } from "./editor.js";
import { renderInputs } from "./inputs.js";
import { renderNodeList } from "./nodes.js";

export function renderAll() {
  ensurePasteTarget();
  renderNodeList();
  renderEditor();
  renderInputs();
}
