const $ = (selector) => document.querySelector(selector);

const state = {
  project: null,
  corpus: [],
  templates: [],
  templateScales: [1.0],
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
  assetKind: "template",
  assetSearch: "",
};

const elements = {
  nodeList: $("#nodeList"),
  nodeCount: $("#nodeCount"),
  nodeSearch: $("#nodeSearch"),
  editorPanel: $("#editorPanel"),
  inputPanel: $("#inputPanel"),
  save: $("#saveWorkspace"),
  toast: $("#toast"),
  assetDialog: $("#assetDialog"),
  assetGrid: $("#assetGrid"),
  assetSearch: $("#assetSearch"),
  exportDialog: $("#exportDialog"),
  exportPreview: $("#exportPreview"),
};

function escapeHtml(value) {
  return String(value ?? "")
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;")
    .replaceAll("'", "&#039;");
}

function projectUrl(path) {
  if (!state.project) throw new Error("请先创建或选择项目");
  const url = new URL(path, window.location.origin);
  url.searchParams.set("project", state.project.id);
  return url.pathname + url.search;
}

function imageUrl(kind, path) {
  return projectUrl(`/${kind === "template" ? "templates" : "screenshots"}/${path.split("/").map(encodeURIComponent).join("/")}`);
}

function assetName(path) {
  return String(path || "").split("/").pop() || "未选择";
}

function selectedNode() {
  return state.nodes.find((node) => node.id === state.selectedId) || null;
}

function markDirty() {
  state.dirty = true;
  elements.save.textContent = "保存工作区 *";
}

function showToast(message) {
  elements.toast.textContent = message;
  elements.toast.hidden = false;
  clearTimeout(showToast.timer);
  showToast.timer = setTimeout(() => { elements.toast.hidden = true; }, 4200);
}

async function requestJson(url, options = {}) {
  const response = await fetch(url === "/api/projects" ? url : projectUrl(url), options);
  const data = await response.json().catch(() => ({}));
  if (!response.ok) throw new Error(data.error || `请求失败 (${response.status})`);
  return data;
}

function renderNodeList() {
  const query = elements.nodeSearch.value.trim().toLowerCase();
  const nodes = state.nodes.filter((node) =>
    [node.name, node.state, node.condition.name, node.condition.template]
      .join(" ").toLowerCase().includes(query)
  );
  elements.nodeCount.textContent = `${state.nodes.length} 个节点 · ${state.nodes.filter((node) => node.enabled).length} 启用`;
  elements.nodeList.innerHTML = nodes.length ? nodes.map((node) => `
    <button class="node-item" type="button" data-node-id="${escapeHtml(node.id)}" aria-pressed="${node.id === state.selectedId}">
      <span class="node-item-title">${escapeHtml(node.name)}</span>
      <span class="node-item-meta">${escapeHtml(node.condition.name)}${node.state ? ` · ${escapeHtml(node.state)}` : ""}</span>
      <span class="node-item-foot">${node.condition.test_screenshots.length} 张测试画面 · ${node.input_nodes.length} 个输入${node.enabled ? "" : " · 已停用"}${node.readonly ? " · 只读" : ""}</span>
    </button>
  `).join("") : '<p class="list-empty">没有匹配的节点。</p>';
}

function templateOptions(selected) {
  return `<option value="">选择模板图片</option>${state.templates.map((item) =>
    `<option value="${escapeHtml(item.path)}" ${item.path === selected ? "selected" : ""}>${escapeHtml(item.name)}</option>`
  ).join("")}`;
}

function screenshotOptions(selected = "") {
  return `<option value="">选择测试画面</option>${state.corpus.map((item) =>
    `<option value="${escapeHtml(item.path)}" ${item.path === selected ? "selected" : ""}>${escapeHtml(item.page)} / ${escapeHtml(item.name)}</option>`
  ).join("")}`;
}

function renderEditor() {
  const node = selectedNode();
  if (!node) {
    elements.editorPanel.innerHTML = '<div class="empty-state"><strong>选择一个匹配节点</strong><span>从左侧选择节点，或新增一个节点开始配置。</span></div>';
    return;
  }
  if (node.readonly) {
    elements.editorPanel.innerHTML = `<div class="panel-heading"><h2>${escapeHtml(node.name)}</h2><span class="pill">只读保留</span></div><div class="editor-section"><p class="section-help">${escapeHtml(node.readonly_reason)}</p><p class="section-help">保存不会丢弃此定义；运行时不支持的类型或字段会阻止导出。</p></div><pre class="export-preview">${escapeHtml(JSON.stringify(node.definition, null, 2))}</pre>`;
    return;
  }
  const condition = node.condition;
  const tests = condition.test_screenshots;
  elements.editorPanel.innerHTML = `
    <div class="panel-heading node-heading">
      <div><p class="eyebrow">MATCH NODE</p><h2>${escapeHtml(node.name)}</h2></div>
      <div class="node-heading-actions">
        <label class="compact-toggle"><input type="checkbox" data-node-field="enabled" ${node.enabled ? "checked" : ""} />启用</label>
        <button class="text-button danger-text" type="button" data-action="delete-node" ${state.productionConditions.has(condition.name) ? 'disabled title="生产条件可能被业务宏引用，不能从草稿删除"' : ""}>删除节点</button>
      </div>
    </div>
    <div class="editor-section">
      <div class="section-title"><h3>节点信息</h3><span class="step-label">01 / 匹配</span></div>
      <div class="control-grid">
        <label><span>节点名称</span><input data-node-field="name" value="${escapeHtml(node.name)}" /></label>
        <label><span>命中后的状态标签</span><input data-node-field="state" value="${escapeHtml(node.state)}" placeholder="例如 STAGE_SELECT" /></label>
      </div>
    </div>
    <div class="editor-section">
      <div class="section-title"><h3>条件判断</h3><span class="pill">OpenCV 模板匹配</span></div>
      <div class="control-grid">
        <label><span>条件 ID（引用键，不随显示名称变化）</span><input value="${escapeHtml(condition.name)}" readonly /></label>
        <label data-paste-kind="template">
          <span>模板图片</span>
          <span class="inline-control">
            <select data-condition-field="template">${templateOptions(condition.template)}</select>
            <button class="secondary-button" type="button" data-action="upload-template">上传</button>
          </span>
          <span class="upload-hint">Ctrl+V 粘贴图片作为模板</span>
        </label>
        <label><span>匹配阈值</span><input type="number" min="0" max="1" step="0.01" data-condition-field="threshold" value="${condition.threshold}" /></label>
        <label><span>缩放比例（逗号分隔）</span><input data-condition-field="scales" value="${escapeHtml(condition.scales.join(", "))}" /></label>
        <label><span>ROI（x1, y1, x2, y2）</span><input data-condition-field="roi" value="${escapeHtml((condition.roi || []).join(", "))}" placeholder="留空表示整张画面" /></label>
        <label><span>坐标空间</span><select data-condition-field="space">${["ref", "layout", "screen"].map((space) => `<option value="${space}" ${condition.space === space ? "selected" : ""}>${space}</option>`).join("")}</select></label>
        <label class="checkbox-field"><input type="checkbox" data-condition-field="grayscale" ${condition.grayscale ? "checked" : ""} /><span>灰度处理</span></label>
      </div>
      <div class="template-preview">
        ${condition.template ? `<img src="${imageUrl("template", condition.template)}" alt="当前模板预览" /><span>${escapeHtml(assetName(condition.template))}</span>` : "<span>尚未选择模板图片</span>"}
      </div>
    </div>
    <div class="editor-section">
      <div class="section-title"><h3>测试画面</h3><span class="pill">${tests.length} 张</span></div>
      <p class="section-help">为节点关联一张或多张页面截图，并指定每张画面应该命中还是不命中。</p>
      <div class="inline-control test-add-row" data-paste-kind="screenshot">
        <select id="testScreenshotSelect">${screenshotOptions()}</select>
        <button class="secondary-button" type="button" data-action="add-test">关联</button>
        <button class="secondary-button" type="button" data-action="upload-screenshot">上传</button>
      </div>
      <p class="upload-hint">Ctrl+V 粘贴图片作为测试画面</p>
      <div class="validation-list test-list">
        ${tests.length ? tests.map((item, index) => `
          <div class="test-item ${state.previewPath === item.screenshot ? "selected" : ""}">
            <button type="button" class="test-preview-button" data-action="preview" data-path="${escapeHtml(item.screenshot)}">
              <img src="${imageUrl("screenshot", item.screenshot)}" alt="" loading="lazy" />
              <span>${escapeHtml(assetName(item.screenshot))}</span>
            </button>
            <label class="expect-toggle"><input type="checkbox" data-test-index="${index}" data-test-field="expected_match" ${item.expected_match ? "checked" : ""} /><span>${item.expected_match ? "应命中" : "不应命中"}</span></label>
            <button class="text-button danger-text" type="button" data-action="remove-test" data-index="${index}">移除</button>
          </div>
        `).join("") : '<p class="validation-empty">尚未关联测试画面。</p>'}
      </div>
      <div class="section-actions">
        <button class="primary-button" type="button" data-action="test-node">测试全部画面</button>
        <button class="secondary-button" type="button" data-action="clear-results">清除结果</button>
      </div>
      <div id="testResults" class="test-results">${renderTestResults()}</div>
    </div>
    <div class="preview-section">
      <div class="section-title"><h3>画面预览</h3><span class="muted">点击测试画面切换</span></div>
      <div class="canvas-wrap"><canvas id="previewCanvas" aria-label="测试画面与模板匹配框预览"></canvas></div>
      <div id="matchResult" class="result-strip">${renderMatchResult()}</div>
    </div>
    <input id="templateUploadInput" type="file" accept="image/png,image/jpeg,image/webp" hidden />
    <input id="screenshotUploadInput" type="file" accept="image/png,image/jpeg,image/webp" hidden />
  `;
  if (state.image) drawPreview();
}

function renderTestResults() {
  if (!state.testResults.length) return '<p class="validation-empty">调整参数后运行测试，逐张对比实际结果与预期。</p>';
  const passed = state.testResults.filter((item) => item.matched === item.expected_match).length;
  return `<p class="test-summary ${passed === state.testResults.length ? "hit" : "miss"}">${passed} / ${state.testResults.length} 符合预期</p>${state.testResults.map((item) => `
    <div class="node-test-row"><span title="${escapeHtml(item.screenshot)}">${escapeHtml(assetName(item.screenshot))}</span><span class="${item.matched === item.expected_match ? "node-test-pass" : "node-test-fail"}">${item.score.toFixed(4)} · ${item.matched ? "命中" : "未命中"}</span></div>
  `).join("")}`;
}

function renderMatchResult() {
  const result = state.preview;
  if (!result) return '<div><span>分数</span><strong>—</strong></div><div><span>结果</span><strong>—</strong></div><div><span>匹配中心</span><strong>—</strong></div><div><span>匹配尺寸</span><strong>—</strong></div>';
  return `<div><span>分数</span><strong>${result.score.toFixed(4)}</strong></div><div><span>结果</span><strong class="${result.matched ? "hit" : "miss"}">${result.matched ? "命中" : "未命中"}</strong></div><div><span>匹配中心</span><strong>${result.center_x}, ${result.center_y}</strong></div><div><span>匹配尺寸</span><strong>${result.width} × ${result.height}</strong></div>`;
}

function renderInputs() {
  const node = selectedNode();
  if (!node) {
    elements.inputPanel.innerHTML = '<div class="empty-state"><strong>模拟输入节点</strong><span>选择匹配节点后配置后续输入。</span></div>';
    return;
  }
  if (node.readonly) {
    elements.inputPanel.innerHTML = '<div class="empty-state"><strong>输入序列只读</strong><span>原始动作、组合条件及顺序保持不变。</span></div>';
    return;
  }
  elements.inputPanel.innerHTML = `
    <div class="panel-heading"><div><p class="eyebrow">INPUT SEQUENCE</p><h2>模拟输入节点</h2></div><span class="pill">${node.input_nodes.length} 个</span></div>
    <div class="flow-origin"><span class="flow-dot"></span><div><strong>${escapeHtml(node.condition.name)}</strong><p>匹配成功后按顺序执行</p></div></div>
    <div class="input-list">
      ${node.input_nodes.length ? node.input_nodes.map((item, index) => renderInput(item, index, node.input_nodes.length)).join("") : '<p class="validation-empty input-empty">尚未添加输入。可添加点击、拖拽或等待节点。</p>'}
    </div>
    <div class="input-footer">
      <button class="secondary-button full-width" type="button" data-action="add-input">＋ 添加输入节点</button>
      <p class="upload-hint">固定坐标遵循所选坐标空间；“匹配中心”直接使用当前模板命中位置。</p>
    </div>
  `;
}

function renderInput(raw, index, count) {
  const item = { name: `输入 ${index + 1}`, action: "click", enabled: true, position: "match", space: "ref", wait_sec: raw.action === "wait" ? 1 : 1.5, ...raw };
  const needsPosition = item.action !== "wait";
  return `
    <article class="input-card">
      <div class="input-card-head">
        <span class="input-index">${index + 1}</span>
        <input class="input-name" data-input-index="${index}" data-input-field="name" value="${escapeHtml(item.name)}" aria-label="输入节点名称" />
        <label class="compact-toggle"><input type="checkbox" data-input-index="${index}" data-input-field="enabled" ${item.enabled ? "checked" : ""} /><span>启用</span></label>
      </div>
      <div class="control-grid">
        <label><span>动作</span><select data-input-index="${index}" data-input-field="action">${[["click", "点击"], ["drag", "拖拽"], ["wait", "等待"]].map(([value, label]) => `<option value="${value}" ${item.action === value ? "selected" : ""}>${label}</option>`).join("")}</select></label>
        <label><span>后续等待（秒）</span><input type="number" min="0" step="0.1" data-input-index="${index}" data-input-field="wait_sec" value="${item.wait_sec}" /></label>
        ${needsPosition ? `<label><span>起点位置</span><select data-input-index="${index}" data-input-field="position">${[["match", "匹配中心"], ["fixed", "固定坐标"]].map(([value, label]) => `<option value="${value}" ${item.position === value ? "selected" : ""}>${label}</option>`).join("")}</select></label>` : ""}
        ${needsPosition ? `<label><span>坐标空间</span><select data-input-index="${index}" data-input-field="space">${["ref", "layout", "screen"].map((space) => `<option value="${space}" ${item.space === space ? "selected" : ""}>${space}</option>`).join("")}</select></label>` : ""}
        ${item.position === "fixed" ? `<label><span>X</span><input type="number" data-input-index="${index}" data-input-field="x" value="${item.x ?? 0}" /></label><label><span>Y</span><input type="number" data-input-index="${index}" data-input-field="y" value="${item.y ?? 0}" /></label>` : ""}
        ${item.action === "drag" ? `<label><span>终点 X</span><input type="number" data-input-index="${index}" data-input-field="x2" value="${item.x2 ?? 0}" /></label><label><span>终点 Y</span><input type="number" data-input-index="${index}" data-input-field="y2" value="${item.y2 ?? 0}" /></label>` : ""}
      </div>
      <div class="input-card-actions">
        ${item.action === "click" && item.position === "fixed" ? `<button class="text-button" type="button" data-action="pick-point" data-index="${index}">${state.pickingInput === index ? "请点击左侧画面…" : "从预览画面取点"}</button>` : "<span></span>"}
        <div><button class="text-button" type="button" data-action="move-input" data-index="${index}" data-direction="-1" ${index === 0 ? "disabled" : ""}>上移</button><button class="text-button" type="button" data-action="move-input" data-index="${index}" data-direction="1" ${index === count - 1 ? "disabled" : ""}>下移</button><button class="text-button danger-text" type="button" data-action="remove-input" data-index="${index}">删除</button></div>
      </div>
    </article>
  `;
}

function renderAll() {
  renderNodeList();
  renderEditor();
  renderInputs();
}

function selectNode(id) {
  state.selectedId = id;
  state.previewPath = "";
  state.preview = null;
  state.image = null;
  state.testResults = [];
  state.pickingInput = null;
  renderAll();
}

function addNode() {
  const id = `node_${Date.now().toString(36)}`;
  let suffix = state.nodes.length + 1;
  while (state.nodes.some((node) => node.condition.name === `new_match_${suffix}`)) suffix += 1;
  state.nodes.push({
    id,
    name: `新匹配节点 ${suffix}`,
    enabled: true,
    state: "",
    condition: {
      name: `new_match_${suffix}`,
      type: "template_match",
      template: state.templates[0]?.path || "",
      threshold: 0.85,
      grayscale: false,
      scales: [1.0],
      roi: null,
      space: "ref",
      test_screenshots: [],
    },
    input_nodes: [],
  });
  markDirty();
  selectNode(id);
}

async function uploadImage(kind, file, target = "node") {
  if (!file) return;
  if (target === "node" && selectedNode()?.readonly) throw new Error("只读节点不能关联或替换图片，请在图片资源中上传");
  const query = new URLSearchParams({ kind, name: file.name });
  const item = await requestJson(`/api/upload?${query}`, {
    method: "POST",
    headers: { "Content-Type": file.type || "application/octet-stream" },
    body: file,
  });
  if (kind === "template") {
    state.templates.push(item);
    state.templates.sort((a, b) => a.path.localeCompare(b.path));
    const node = selectedNode();
    if (node && target === "node") {
      node.condition.template = item.path;
      state.preview = null;
      markDirty();
    }
  } else {
    state.corpus.push(item);
    const node = selectedNode();
    if (node && target === "node") {
      node.condition.test_screenshots.push({ screenshot: item.path, expected_match: true });
      await selectPreview(item.path);
      markDirty();
    }
  }
  renderAll();
  if (elements.assetDialog.open) renderAssets();
  showToast(`${kind === "template" ? "模板" : "测试画面"}上传成功`);
}

async function selectPreview(path) {
  const node = selectedNode();
  if (!node || !path) return;
  const token = ++state.previewToken;
  state.previewPath = path;
  state.preview = null;
  state.testResults = [];
  renderEditor();
  const image = new Image();
  image.src = imageUrl("screenshot", path);
  await new Promise((resolve, reject) => {
    image.onload = resolve;
    image.onerror = () => reject(new Error("测试画面加载失败"));
  });
  if (token !== state.previewToken) return;
  state.image = image;
  drawPreview();
  if (node.condition.template) {
    const result = await requestJson("/api/match", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ screenshot: path, ...node.condition }),
    });
    if (token !== state.previewToken) return;
    state.preview = result;
    drawPreview();
    const resultNode = $("#matchResult");
    if (resultNode) resultNode.outerHTML = renderMatchResult();
  }
}

function drawPreview() {
  const canvas = $("#previewCanvas");
  if (!canvas || !state.image) return;
  canvas.width = state.image.naturalWidth;
  canvas.height = state.image.naturalHeight;
  const context = canvas.getContext("2d");
  context.drawImage(state.image, 0, 0);
  if (state.preview) {
    const result = state.preview;
    context.strokeStyle = result.matched ? "#17b89a" : "#ef5b5b";
    context.lineWidth = Math.max(3, canvas.width / 400);
    context.strokeRect(result.x, result.y, result.width, result.height);
  }
}

async function testNode() {
  const node = selectedNode();
  if (!node || !node.condition.test_screenshots.length) return showToast("请先关联至少一张测试画面");
  const data = await requestJson("/api/conditions/test", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      node: node.condition,
      screenshots: node.condition.test_screenshots.map((item) => item.screenshot),
    }),
  });
  const expected = new Map(node.condition.test_screenshots.map((item) => [item.screenshot, item.expected_match]));
  state.testResults = data.results.map((item) => ({ ...item, expected_match: expected.get(item.screenshot) }));
  const results = $("#testResults");
  if (results) results.outerHTML = `<div id="testResults" class="test-results">${renderTestResults()}</div>`;
}

async function saveWorkspace() {
  const data = await requestJson("/api/workspace", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ nodes: state.nodes, revision: state.revision }),
  });
  state.nodes = data.nodes;
  state.revision = data.revision;
  state.dirty = false;
  elements.save.textContent = "保存工作区";
  renderAll();
  showToast("工作区已保存");
}

async function validateWorkspace() {
  await requestJson("/api/workspace/validate", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ nodes: state.nodes, revision: state.revision }),
  });
  showToast("配置校验通过；未保存草稿，也未发送输入");
}

async function exportConfig() {
  if (state.dirty) return showToast("请先保存工作区，再导出已保存配置");
  const payload = await requestJson("/api/export");
  elements.exportPreview.textContent = JSON.stringify(payload.document, null, 2);
  elements.exportDialog.showModal();
}

function usageCount(kind, path) {
  return state.nodes.reduce((count, node) => {
    if (kind === "template") return count + Number(node.condition.template === path);
    return count + Number(node.condition.test_screenshots.some((item) => item.screenshot === path));
  }, 0);
}

function renderAssets() {
  document.querySelectorAll("[data-asset-kind]").forEach((button) => {
    button.setAttribute("aria-pressed", String(button.dataset.assetKind === state.assetKind));
  });
  const assets = state.assetKind === "template" ? state.templates : state.corpus;
  const query = state.assetSearch.toLowerCase();
  const filtered = assets.filter((item) => `${item.name} ${item.path} ${item.page}`.toLowerCase().includes(query));
  elements.assetGrid.innerHTML = filtered.slice(0, 120).map((item) => `
    <article class="asset-card">
      <img src="${imageUrl(state.assetKind, item.path)}" alt="${escapeHtml(item.name)}" loading="lazy" />
      <div><strong title="${escapeHtml(item.path)}">${escapeHtml(item.name)}</strong><p>${escapeHtml(item.path)}</p><span class="pill">${usageCount(state.assetKind, item.path)} 个节点引用</span></div>
      <button class="text-button danger-text" type="button" data-delete-asset="${escapeHtml(item.path)}">删除文件</button>
    </article>
  `).join("") || '<p class="validation-empty">没有匹配的图片。</p>';
  if (filtered.length > 120) elements.assetGrid.insertAdjacentHTML("beforeend", `<p class="muted">仅显示前 120 张，请使用筛选查找其他图片。</p>`);
}

async function handlePaste(event) {
  if (!state.project) return;
  const imageItem = Array.from(event.clipboardData?.items || []).find((item) => item.type.startsWith("image/"));
  if (!imageItem) return;
  const image = imageItem.getAsFile();
  if (!image) return;
  event.preventDefault();
  const target = event.target instanceof Element ? event.target : document.activeElement;
  const kind = target?.closest("[data-paste-kind]")?.dataset.pasteKind || (elements.assetDialog.open ? state.assetKind : "screenshot");
  const extension = image.type === "image/jpeg" ? "jpg" : image.type === "image/webp" ? "webp" : "png";
  const file = image.name ? image : new File([image], `clipboard_${Date.now()}.${extension}`, { type: image.type });
  try {
    await uploadImage(kind, file, elements.assetDialog.open ? "asset" : "node");
  } catch (error) {
    showToast(error.message);
  }
}

function handleEditorChange(event) {
  const node = selectedNode();
  const target = event.target;
  if (!node || node.readonly) return;
  let refreshPreview = false;
  if (target.matches("[data-node-field]")) {
    const field = target.dataset.nodeField;
    node[field] = target.type === "checkbox" ? target.checked : target.value;
    if (field === "name") renderNodeList();
  } else if (target.matches("[data-condition-field]")) {
    const field = target.dataset.conditionField;
    if (field === "template") {
      node.condition.template = target.value;
      state.preview = null;
      state.testResults = [];
      renderEditor();
      if (state.previewPath) selectPreview(state.previewPath).catch((error) => showToast(error.message));
    } else if (field === "grayscale") {
      node.condition.grayscale = target.checked;
      state.testResults = [];
      if (state.previewPath) selectPreview(state.previewPath).catch((error) => showToast(error.message));
    } else if (field === "scales") {
      node.condition.scales = target.value.split(",").map((value) => Number(value.trim())).filter(Number.isFinite);
      refreshPreview = event.type === "change";
    } else if (field === "roi") {
      const values = target.value.split(",").map((value) => Number(value.trim()));
      node.condition.roi = values.length === 4 && values.every(Number.isFinite) ? values : null;
      refreshPreview = event.type === "change";
    } else if (field === "threshold") {
      node.condition.threshold = Number(target.value);
      refreshPreview = event.type === "change";
    } else {
      node.condition[field] = target.value;
      refreshPreview = event.type === "change";
    }
  } else if (target.matches("[data-test-field]")) {
    node.condition.test_screenshots[Number(target.dataset.testIndex)].expected_match = target.checked;
    state.testResults = [];
    renderEditor();
  }
  markDirty();
  renderNodeList();
  if (refreshPreview && state.previewPath) {
    selectPreview(state.previewPath).catch((error) => showToast(error.message));
  }
}

function handleInputChange(event) {
  const node = selectedNode();
  const target = event.target;
  if (!node || node.readonly || !target.matches("[data-input-field]")) return;
  const index = Number(target.dataset.inputIndex);
  const item = node.input_nodes[index];
  const field = target.dataset.inputField;
  item[field] = target.type === "checkbox" ? target.checked : target.type === "number" ? Number(target.value) : target.value;
  if (field === "action") {
    if (item.action !== "drag") {
      delete item.x2;
      delete item.y2;
    }
    if (item.action === "drag") {
      item.x2 = item.x2 ?? 0;
      item.y2 = item.y2 ?? 0;
    }
  }
  if (field === "action" || field === "position") {
    if (item.position === "fixed" && item.x === undefined) {
      item.x = 0;
      item.y = 0;
    }
    renderInputs();
  }
  markDirty();
}

async function handleAction(button) {
  const node = selectedNode();
  const action = button.dataset.action;
  if (node?.readonly) return showToast("此节点只读，原始定义保持不变");
  if (action === "delete-node" && node) {
    if (!confirm(`删除匹配节点“${node.name}”？图片文件会保留。`)) return;
    state.nodes = state.nodes.filter((item) => item.id !== node.id);
    markDirty();
    selectNode(state.nodes[0]?.id || null);
  } else if (action === "upload-template") {
    $("#templateUploadInput").click();
  } else if (action === "upload-screenshot") {
    $("#screenshotUploadInput").click();
  } else if (action === "add-test" && node) {
    const path = $("#testScreenshotSelect").value;
    if (!path) return showToast("请选择一张测试画面");
    if (node.condition.test_screenshots.some((item) => item.screenshot === path)) return showToast("该画面已关联");
    node.condition.test_screenshots.push({ screenshot: path, expected_match: true });
    markDirty();
    renderAll();
    await selectPreview(path);
  } else if (action === "remove-test" && node) {
    node.condition.test_screenshots.splice(Number(button.dataset.index), 1);
    markDirty();
    renderAll();
  } else if (action === "preview") {
    await selectPreview(button.dataset.path);
  } else if (action === "test-node") {
    await testNode();
  } else if (action === "clear-results") {
    state.testResults = [];
    renderEditor();
  } else if (action === "add-input" && node) {
    node.input_nodes.push({ name: `输入 ${node.input_nodes.length + 1}`, action: "click", enabled: true, position: "match", wait_sec: 1.5, space: "ref" });
    markDirty();
    renderInputs();
    renderNodeList();
  } else if (action === "remove-input" && node) {
    node.input_nodes.splice(Number(button.dataset.index), 1);
    state.pickingInput = null;
    markDirty();
    renderInputs();
    renderNodeList();
  } else if (action === "move-input" && node) {
    const index = Number(button.dataset.index);
    const next = index + Number(button.dataset.direction);
    [node.input_nodes[index], node.input_nodes[next]] = [node.input_nodes[next], node.input_nodes[index]];
    markDirty();
    renderInputs();
  } else if (action === "pick-point" && node) {
    if (!state.image) return showToast("请先选择一张测试画面");
    state.pickingInput = Number(button.dataset.index);
    renderInputs();
  }
}

function bindEvents() {
  $("#createProjectForm").addEventListener("submit", createProject);
  $("#projectList").addEventListener("click", (event) => {
    const button = event.target.closest("[data-project-id]");
    if (button) window.location.assign(`/?project=${encodeURIComponent(button.dataset.projectId)}`);
  });
  $("#switchProject").addEventListener("click", () => {
    if (state.dirty) $("#switchProjectDialog").showModal();
    else window.location.assign("/");
  });
  $("#cancelSwitchProject").addEventListener("click", () => $("#switchProjectDialog").close());
  $("#confirmSwitchProject").addEventListener("click", () => {
    state.dirty = false;
    window.location.assign("/");
  });
  document.addEventListener("paste", handlePaste);
  document.addEventListener("click", async (event) => {
    const nodeButton = event.target.closest("[data-node-id]");
    if (nodeButton) return selectNode(nodeButton.dataset.nodeId);
    const assetDelete = event.target.closest("[data-delete-asset]");
    if (assetDelete) {
      const path = assetDelete.dataset.deleteAsset;
      if (!confirm(`确定删除图片文件？\n${path}`)) return;
      try {
        await requestJson("/api/assets/delete", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ kind: state.assetKind, path }),
        });
        const key = state.assetKind === "template" ? "templates" : "corpus";
        state[key] = state[key].filter((item) => item.path !== path);
        renderAssets();
        renderAll();
        showToast("图片文件已删除");
      } catch (error) {
        showToast(error.message);
      }
      return;
    }
    const actionButton = event.target.closest("[data-action]");
    if (actionButton) {
      try { await handleAction(actionButton); } catch (error) { showToast(error.message); }
    }
  });
  elements.nodeSearch.addEventListener("input", renderNodeList);
  elements.editorPanel.addEventListener("input", (event) => {
    if (event.target.matches("input:not([type]), input[type='text'], input[type='number'], input[type='search']")) {
      handleEditorChange(event);
    }
  });
  elements.editorPanel.addEventListener("change", handleEditorChange);
  elements.inputPanel.addEventListener("input", (event) => {
    if (event.target.matches("input:not([type]), input[type='text'], input[type='number'], input[type='search']")) {
      handleInputChange(event);
    }
  });
  elements.inputPanel.addEventListener("change", handleInputChange);
  elements.editorPanel.addEventListener("change", async (event) => {
    if (event.target.id !== "screenshotUploadInput") return;
    const file = event.target.files[0];
    event.target.value = "";
    try { await uploadImage("screenshot", file); } catch (error) { showToast(error.message); }
  });
  elements.editorPanel.addEventListener("change", async (event) => {
    if (event.target.id !== "templateUploadInput") return;
    const file = event.target.files[0];
    event.target.value = "";
    try { await uploadImage("template", file); } catch (error) { showToast(error.message); }
  });
  elements.editorPanel.addEventListener("click", (event) => {
    if (!event.target.closest("#previewCanvas") || state.pickingInput === null) return;
    const node = selectedNode();
    const item = node?.input_nodes[state.pickingInput];
    const canvas = event.target.closest("#previewCanvas");
    if (!item || !canvas || !state.image) return;
    const rect = canvas.getBoundingClientRect();
    item.x = Math.round((event.clientX - rect.left) * canvas.width / rect.width);
    item.y = Math.round((event.clientY - rect.top) * canvas.height / rect.height);
    state.pickingInput = null;
    markDirty();
    renderInputs();
    showToast(`已取点 (${item.x}, ${item.y})`);
  });
  $("#addNode").addEventListener("click", addNode);
  elements.save.addEventListener("click", () => saveWorkspace().catch((error) => showToast(error.message)));
  $("#exportConfig").addEventListener("click", () => exportConfig().catch((error) => showToast(error.message)));
  $("#validateWorkspace").addEventListener("click", () => validateWorkspace().catch((error) => showToast(error.message)));
  $("#downloadExport").addEventListener("click", () => {
    const url = URL.createObjectURL(new Blob([elements.exportPreview.textContent], { type: "application/json" }));
    const link = document.createElement("a");
    link.href = url;
    link.download = `automation-${state.project.id}-v3.json`;
    link.click();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
  });
  $("#closeExport").addEventListener("click", () => elements.exportDialog.close());
  $("#openAssets").addEventListener("click", () => { elements.assetDialog.showModal(); renderAssets(); });
  $("#closeAssets").addEventListener("click", () => elements.assetDialog.close());
  elements.assetSearch.addEventListener("input", () => { state.assetSearch = elements.assetSearch.value; renderAssets(); });
  document.querySelectorAll("[data-asset-kind]").forEach((button) => button.addEventListener("click", () => {
    state.assetKind = button.dataset.assetKind;
    renderAssets();
  }));
  $("#assetUpload").addEventListener("click", () => $("#assetUploadInput").click());
  $("#assetUploadInput").addEventListener("change", async (event) => {
    const file = event.target.files[0];
    event.target.value = "";
    try { await uploadImage(state.assetKind, file, "asset"); } catch (error) { showToast(error.message); }
  });
  window.addEventListener("beforeunload", (event) => {
    if (!state.dirty) return;
    event.preventDefault();
    event.returnValue = "";
  });
}

async function createProject(event) {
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

async function bootstrap() {
  try {
    const { projects } = await requestJson("/api/projects");
    $("#projectList").innerHTML = projects.length ? projects.map((project) => `
      <button class="panel project-card" type="button" data-project-id="${escapeHtml(project.id)}">
        <strong>${escapeHtml(project.name)}</strong>
        <span>${project.legacy ? "原有配置与资源保留在原路径，不自动搬移" : "独立节点 · 模板 · 测试画面 · 历史快照"}</span>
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
    state.selectedId = state.nodes[0]?.id || null;
    $("#pageTitle").textContent = state.project.name;
    $("#pageSubtitle").textContent = "当前项目的匹配节点、图片资源和配置独立保存。";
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

bindEvents();
bootstrap();
