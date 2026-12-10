import { assetName, elements, escapeHtml, imageUrl, state } from "../core.js";
import { descriptorFor, editableTypes, inputSourceNames, nodeTests, screenshotOptions, selectedNode, templateOptions } from "../domain.js";
import { updateAssetSizes, updatePasteTargetUI } from "../paste-target.js";
import { drawPreview } from "../canvas.js";
import { renderNodeSummary } from "./nodes.js";
import { renderMatchResult, renderPlanPreview, renderTestResults } from "./status.js";

export function renderEditor() {
  const node = selectedNode();
  if (!node) {
    elements.editorPanel.innerHTML = '<div class="empty-state"><strong>选择一个匹配节点</strong><span>从左侧选择节点，或新增一个节点开始配置。</span></div>';
    return;
  }
  if (node.readonly) {
    elements.editorPanel.innerHTML = `<div class="panel-heading"><h2>${escapeHtml(node.name)}</h2><span class="pill">只读保留</span></div><div class="editor-section"><p class="section-help">${escapeHtml(node.readonly_reason)}</p><p class="section-help">保存不会丢弃此定义；运行时不支持的类型或字段会阻止导出。</p></div><pre class="export-preview">${escapeHtml(JSON.stringify(node.definition, null, 2))}</pre>`;
    return;
  }
  const tests = nodeTests(node);
  const screenshotTarget = state.pasteTarget?.kind === "screenshot" && state.pasteTarget.nodeId === node.id;
  const protectedCondition = node.conditions.some((condition) => state.productionConditions.has(condition.name));
  elements.editorPanel.innerHTML = `
    <div class="panel-heading node-heading">
      <div><p class="eyebrow">MATCH NODE</p><h2 id="nodeHeadingName">${escapeHtml(node.name)}</h2></div>
      <div class="node-heading-actions">
        <label class="compact-toggle"><input type="checkbox" data-node-field="enabled" ${node.enabled ? "checked" : ""} />启用</label>
        <button class="text-button danger-text" type="button" data-action="delete-node" ${protectedCondition ? 'disabled title="生产条件可能被业务宏引用，不能从草稿删除"' : ""}>删除节点</button>
      </div>
    </div>
    <div id="nodeSummary" class="node-summary">${renderNodeSummary(node)}</div>
    <div class="editor-section">
      <div class="section-title"><h3>节点信息</h3><span class="step-label">01 / 匹配</span></div>
      <div class="control-grid">
        <label><span>节点名称</span><input data-node-field="name" value="${escapeHtml(node.name)}" /></label>
        <label><span>命中后的状态标签</span><input data-node-field="state" value="${escapeHtml(node.state)}" placeholder="例如 STAGE_SELECT" /></label>
      </div>
    </div>
    ${renderConditions(node)}
    <div class="editor-section">
      <div class="section-title"><h3>测试画面</h3><span class="pill">${tests.length} 张</span></div>
      <p class="section-help">测试画面按节点保存，用于离线验证命中与预演；运行时不读取。</p>
      <div class="inline-control test-add-row ${screenshotTarget ? "paste-target" : ""}" data-paste-kind="screenshot" data-paste-zone="screenshot">
        <select id="testScreenshotSelect">${screenshotOptions()}</select>
        <button class="secondary-button" type="button" data-action="add-test">关联</button>
        <button class="secondary-button" type="button" data-action="upload-screenshot">上传</button>
      </div>
      <p id="testPasteHint" data-paste-kind="screenshot" class="upload-hint ${screenshotTarget ? "paste-target-hint" : ""}">${screenshotTarget ? "Ctrl+V 将粘贴为当前节点的测试画面" : state.pasteTarget ? "Ctrl+V 当前目标是模板；点击此处切换为测试画面" : "点击模板卡片或此处选择 Ctrl+V 目标"}</p>
      <div class="validation-list test-list" data-paste-kind="screenshot">
        ${tests.length ? tests.map(renderTestItem).join("") : '<p class="validation-empty">尚未关联测试画面。</p>'}
      </div>
      ${state.testResults.length ? '<p class="upload-hint">缩略图边框：绿色为命中，红色为未命中，蓝色虚线为 ROI，金色粗框为输入引用的位置来源。</p>' : ""}
      <div class="section-actions">
        <button class="primary-button" type="button" data-action="test-node">测试全部画面</button>
        <button class="secondary-button" type="button" data-action="clear-results">清除结果</button>
      </div>
      <div id="testResults" class="test-results">${renderTestResults()}</div>
    </div>
    <div class="preview-section">
      <div class="section-title"><h3>画面预览</h3><span class="muted">点击测试画面切换</span></div>
      <div class="canvas-toolbar">
        <button class="secondary-button" type="button" data-action="zoom-out" ${state.image ? "" : "disabled"} title="缩小" aria-label="缩小">−</button>
        <span id="zoomLabel" class="zoom-label">${Math.round(state.zoom * 100)}%</span>
        <button class="secondary-button" type="button" data-action="zoom-in" ${state.image ? "" : "disabled"} title="放大" aria-label="放大">＋</button>
        <button class="secondary-button" type="button" data-action="zoom-fit" ${state.image ? "" : "disabled"}>适应</button>
        <button class="secondary-button" type="button" data-action="zoom-reset" ${state.image ? "" : "disabled"}>100%</button>
        <span id="canvasCoords" class="canvas-coords">坐标 —</span>
      </div>
      <div class="canvas-wrap" id="canvasWrap">
        <div class="canvas-stack" id="canvasStack">
          <canvas id="previewCanvas" aria-label="测试画面与匹配结果预览"></canvas>
          <canvas id="overlayCanvas" aria-label="ROI 与框选覆盖层"></canvas>
        </div>
      </div>
      ${state.pendingCrop ? `<div class="crop-confirm"><span>框选区域 ${state.pendingCrop.width} × ${state.pendingCrop.height}</span><button class="primary-button" type="button" data-action="confirm-crop">保存为模板</button><button class="secondary-button" type="button" data-action="cancel-crop">取消</button></div>` : ""}
      <div id="matchResult" class="result-strip">${renderMatchResult()}</div>
      <div id="planPreview" class="plan-preview">${renderPlanPreview()}</div>
    </div>
  `;
  if (state.image) drawPreview();
  updatePasteTargetUI();
  updateAssetSizes();
}

function renderTestItem(item, index) {
  const result = state.testResults.find((entry) => entry.screenshot === item.screenshot);
  return `
    <div class="test-item ${state.previewPath === item.screenshot ? "selected" : ""}">
      <button type="button" class="test-preview-button" data-action="preview" data-path="${escapeHtml(item.screenshot)}">
        <span class="test-image-frame">
          <img src="${imageUrl("screenshot", item.screenshot)}" alt="" loading="lazy" />
          ${renderTestOverlays(result)}
        </span>
        <span class="test-file-name">${escapeHtml(assetName(item.screenshot))}</span>
      </button>
      <label class="expect-toggle"><input type="checkbox" data-test-index="${index}" data-test-field="expected_match" ${item.expected_match ? "checked" : ""} /><span>${item.expected_match ? "应命中" : "不应命中"}</span></label>
      <button class="text-button danger-text" type="button" data-action="remove-test" data-index="${index}">移除</button>
    </div>
  `;
}

function renderTestOverlays(result) {
  if (!result?.image_width || !result?.image_height) return "";
  const usedSources = inputSourceNames(selectedNode(), result.details);
  const percent = (value) => Math.max(0, Math.min(100, value));
  return (result.overlays || []).filter((overlay) =>
    overlay.kind === "rect" && overlay.width > 0 && overlay.height > 0
  ).map((overlay) => {
    const left = percent(overlay.x / result.image_width * 100);
    const top = percent(overlay.y / result.image_height * 100);
    const right = percent((overlay.x + overlay.width) / result.image_width * 100);
    const bottom = percent((overlay.y + overlay.height) / result.image_height * 100);
    const overlayState = ["hit", "miss", "roi"].includes(overlay.state) ? overlay.state : "roi";
    const isAnchor = usedSources.has(overlay.source)
      && overlay.state === "hit"
      && String(overlay.label || "").endsWith("match");
    const title = `${overlay.label || overlayState} · ${overlayState}${isAnchor ? " · 输入来源" : ""}`;
    return `<span class="test-overlay ${overlayState}${isAnchor ? " anchor" : ""}" style="left:${left.toFixed(2)}%;top:${top.toFixed(2)}%;width:${(right - left).toFixed(2)}%;height:${(bottom - top).toFixed(2)}%" title="${escapeHtml(title)}"></span>`;
  }).join("");
}

function renderConditions(node) {
  const types = editableTypes();
  return `
    <div class="editor-section">
      <div class="section-title"><h3>组合条件</h3><span class="pill">${node.conditions.length} 个</span></div>
      <div class="control-grid">
        <label><span>判定方式</span>
          <select data-node-field="mode">
            <option value="single" ${node.mode === "single" ? "selected" : ""} ${node.conditions.length > 1 ? "disabled" : ""}>单一条件</option>
            <option value="all" ${node.mode === "all" ? "selected" : ""}>全部满足</option>
            <option value="any" ${node.mode === "any" ? "selected" : ""}>任一满足</option>
          </select>
        </label>
      </div>
      <p class="section-help">条件顺序即自动来源的优先级；每个输入节点可单独选择位置来源、命中框内位置与偏移。</p>
      <div class="condition-list">
        ${node.conditions.map((condition, index) => renderConditionCard(node, condition, index)).join("")}
      </div>
      <div class="inline-control add-condition-row">
        <select id="newConditionType">${types.map((type) => `<option value="${escapeHtml(type.id)}">${escapeHtml(type.label)}</option>`).join("")}</select>
        <button class="secondary-button" type="button" data-action="add-condition">＋ 添加条件</button>
      </div>
    </div>`;
}

function renderConditionCard(node, condition, index) {
  const descriptor = descriptorFor(condition);
  const active = index === state.activeCondition;
  return `
    <article class="condition-card ${active ? "active" : ""}">
      <div class="condition-card-head">
        <button class="condition-card-title" type="button" data-action="select-condition" data-index="${index}" aria-expanded="${active}">
          <strong>${escapeHtml(descriptor?.label || condition.type)}</strong>
          <span>${escapeHtml(condition.name)}</span>
          ${descriptor?.provides_match_position ? '<span class="pill">定位</span>' : ""}
        </button>
        <div class="condition-card-actions">
          <button class="condition-move" type="button" data-action="move-condition" data-index="${index}" data-direction="-1" ${index === 0 ? "disabled" : ""} title="提高定位优先级" aria-label="提高定位优先级">↑</button>
          <button class="condition-move" type="button" data-action="move-condition" data-index="${index}" data-direction="1" ${index === node.conditions.length - 1 ? "disabled" : ""} title="降低定位优先级" aria-label="降低定位优先级">↓</button>
          <button class="text-button danger-text" type="button" data-action="remove-condition" data-index="${index}" ${node.conditions.length <= 1 ? "disabled" : ""}>移除</button>
        </div>
      </div>
      ${active ? renderConditionFields(condition, index) : ""}
    </article>`;
}

function renderConditionFields(condition, index) {
  const descriptor = descriptorFor(condition);
  if (!descriptor) {
    return `<div class="condition-body"><p class="section-help">未知或未注册的节点类型：${escapeHtml(condition.type)}</p></div>`;
  }
  return `
    <div class="condition-body">
      <div class="control-grid">
        <label class="condition-id-field"><span>条件 ID（引用键，不随显示名称变化）</span><input value="${escapeHtml(condition.name)}" readonly /></label>
        ${descriptor.fields.map((field) => renderField(field, condition, index)).join("")}
      </div>
      ${descriptor.description ? `<p class="section-help">${escapeHtml(descriptor.description)}</p>` : ""}
    </div>`;
}

function renderField(field, condition, index) {
  const value = condition[field.key];
  const key = escapeHtml(field.key);
  const position = `data-condition-index="${index}" data-condition-field="${key}"`;
  if (field.kind === "asset") {
    const node = selectedNode();
    const target = state.pasteTarget;
    const isTarget = Boolean(target)
      && target.kind === "template"
      && target.nodeId === node?.id
      && target.conditionIndex === index
      && target.fieldKey === field.key;
    const hasAsset = Boolean(value);
    return `<div class="asset-field ${isTarget ? "paste-target" : ""}" data-paste-kind="template" data-paste-zone="template" data-condition-index="${index}" data-condition-field="${key}" tabindex="0" role="group" aria-label="${escapeHtml(field.label)}">
      <div class="asset-field-head"><span>${escapeHtml(field.label)}</span><span class="pill">Ctrl+V / 拖拽</span></div>
      <div class="asset-preview ${hasAsset ? "has-image" : "empty"}">
        ${hasAsset ? `<img src="${imageUrl("template", value)}" alt="当前模板预览" draggable="false" data-template-preview="${index}:${key}" title="${escapeHtml(assetName(value))}" />` : '<span class="asset-empty-mark">＋</span>'}
        <div class="asset-preview-meta">
          <strong>${hasAsset ? escapeHtml(assetName(value)) : "尚未设置模板"}</strong>
          ${hasAsset ? `<span class="asset-size" data-template-size="${index}:${key}">—</span>` : ""}
          <span>${hasAsset ? "点击此区域后 Ctrl+V 替换，或直接把图片拖进来" : "Ctrl+V 粘贴、拖入图片，或从画面框选"}</span>
        </div>
        <span class="paste-badge" ${isTarget ? "" : "hidden"}>Ctrl+V 目标</span>
      </div>
      <div class="inline-control">
        <select ${position} aria-label="${escapeHtml(field.label)}">${templateOptions(value)}</select>
        <button class="secondary-button" type="button" data-action="upload-template" data-index="${index}" data-field="${key}">上传/替换</button>
        <button class="secondary-button" type="button" data-action="crop-template" data-index="${index}" data-field="${key}" ${state.previewPath ? "" : "disabled"}>框选</button>
        <button class="secondary-button" type="button" data-action="clear-template" data-index="${index}" data-field="${key}" ${hasAsset ? "" : "disabled"}>清除</button>
      </div>
      ${field.help ? `<span class="upload-hint">${escapeHtml(field.help)}</span>` : ""}
    </div>`;
  }
  if (field.kind === "boolean") {
    return `<label class="checkbox-field"><input type="checkbox" ${position} ${value ? "checked" : ""} /><span>${escapeHtml(field.label)}</span></label>`;
  }
  if (field.kind === "select") {
    return `<label><span>${escapeHtml(field.label)}</span><select ${position}>${field.options.map((option) => `<option value="${escapeHtml(option.value)}" ${option.value === value ? "selected" : ""}>${escapeHtml(option.label)}</option>`).join("")}</select></label>`;
  }
  if (field.kind === "roi") {
    const roi = Array.isArray(value) ? value : [];
    const canDraw = Boolean(state.previewPath) && Boolean(state.image);
    return `<label>
      <span>${escapeHtml(field.label)}</span>
      <span class="inline-control">
        <input ${position} value="${escapeHtml(roi.join(", "))}" placeholder="留空表示整张画面" />
        <button class="secondary-button" type="button" data-action="draw-roi" data-index="${index}" ${canDraw ? "" : "disabled"}>框选</button>
        <button class="secondary-button" type="button" data-action="clear-roi" data-index="${index}" ${roi.length ? "" : "disabled"}>清除</button>
      </span>
      <span class="upload-hint">在画面预览上拖拽框选；Esc 取消${field.help ? `；${escapeHtml(field.help)}` : ""}</span>
    </label>`;
  }
  if (field.kind === "number") {
    const attrs = [
      field.min !== null && field.min !== undefined ? `min="${field.min}"` : "",
      field.max !== null && field.max !== undefined ? `max="${field.max}"` : "",
      field.step ? `step="${field.step}"` : "",
    ].filter(Boolean).join(" ");
    return `<label><span>${escapeHtml(field.label)}</span><input type="number" ${attrs} ${position} value="${value ?? ""}" /></label>`;
  }
  if (field.kind === "number_list") {
    return `<label><span>${escapeHtml(field.label)}</span><input ${position} value="${escapeHtml((value || []).join(", "))}" /></label>`;
  }
  return `<label><span>${escapeHtml(field.label)}</span><input ${position} value="${escapeHtml(value ?? "")}" /></label>`;
}
