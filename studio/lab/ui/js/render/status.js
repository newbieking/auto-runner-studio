import { $, assetName, escapeHtml, state } from "../core.js";
import { inputAction, inputActionText, matchBoxFromResult, resolveInputResolution, selectedNode } from "../domain.js";
import { renderNodeSummary } from "./nodes.js";

export function renderPlanPreview() {
  const node = selectedNode();
  if (!node) return "";
  if (!node.enabled) return '<p class="plan-blocked">节点已停用，运行时不触发。</p>';
  if (state.previewLoading) return '<p class="validation-empty">正在识别当前画面…</p>';
  if (!state.preview) return '<p class="validation-empty">选择测试画面后显示动作预演；预演只计算坐标，不发送输入。</p>';
  if (!state.preview.matched) return '<p class="plan-blocked">当前画面未满足判定，不会执行输入。</p>';
  const inputs = node.input_nodes.filter((item) => item.enabled !== false);
  if (!inputs.length) return '<p class="validation-empty">判定命中，但节点没有可执行输入。</p>';
  const results = state.preview.results || [];
  const rows = [];
  inputs.forEach((item, index) => {
    const action = inputAction(item);
    if (action === "wait") {
      rows.push(`<div class="plan-row"><span class="plan-step">${index + 1}</span><span>${escapeHtml(inputActionText(item, null, node))}</span></div>`);
      return;
    }
    if (action !== "click" && action !== "drag") {
      rows.push(`<div class="plan-row"><span class="plan-step">${index + 1}</span><span>${escapeHtml(inputActionText(item, null, node))}</span><span class="miss">不支持的输入类型</span></div>`);
      return;
    }
    const resolution = resolveInputResolution(node, item, results);
    const missing = resolution.start.missing || (action === "drag" && resolution.end?.missing);
    const wildcard = resolution.start.source === "*" || resolution.end?.source === "*";
    const warning = missing
      ? `<span class="miss">${wildcard ? "没有命中的位置，运行时会跳过此输入" : "位置来源未命中或没有坐标，运行时会拒绝执行"}</span>`
      : "";
    if (action === "click" && resolution.start.kind === "match" && resolution.start.points.length > 1) {
      resolution.start.points.forEach((point) => {
        const single = {
          ...resolution,
          start: { ...resolution.start, points: [point] },
        };
        rows.push(`<div class="plan-row"><span class="plan-step">${index + 1}</span><span>${escapeHtml(inputActionText(item, single, node))}</span></div>`);
      });
      return;
    }
    rows.push(`<div class="plan-row"><span class="plan-step">${index + 1}</span><span>${escapeHtml(inputActionText(item, resolution, node))}</span>${warning}</div>`);
  });
  return `<div class="plan-head"><strong>动作预演</strong><span class="muted">画面坐标；匹配结果使用截图坐标，固定坐标按 space 变换，不发送输入</span></div>${rows.join("")}`;
}

export function renderTestResults() {
  if (!state.testResults.length) return '<p class="validation-empty">调整参数后运行测试，逐张对比实际结果与预期。</p>';
  const passed = state.testResults.filter((item) => item.matched === item.expected_match).length;
  return `<p class="test-summary ${passed === state.testResults.length ? "hit" : "miss"}">${passed} / ${state.testResults.length} 符合预期</p>${state.testResults.map((item) => `
    <div class="node-test-row"><span title="${escapeHtml(item.screenshot)}">${escapeHtml(assetName(item.screenshot))}</span><span class="${item.matched === item.expected_match ? "node-test-pass" : "node-test-fail"}">${typeof item.score === "number" ? item.score.toFixed(4) : "—"} · ${item.matched ? "命中" : "未命中"}${item.details?.length > 1 ? ` <em class="test-detail">${escapeHtml(item.details.map((detail) => `${detail.name}:${typeof detail.score === "number" ? detail.score.toFixed(3) : "—"}`).join(" · "))}</em>` : ""}</span></div>
  `).join("")}`;
}

export function renderMatchResult() {
  if (state.previewLoading) return '<div><span>判定</span><strong>识别中…</strong></div><div><span>条件得分</span><strong>—</strong></div><div><span>匹配中心</span><strong>—</strong></div><div><span>匹配尺寸</span><strong>—</strong></div>';
  const result = state.preview;
  if (!result) return '<div><span>判定</span><strong>—</strong></div><div><span>条件得分</span><strong>—</strong></div><div><span>匹配中心</span><strong>—</strong></div><div><span>匹配尺寸</span><strong>—</strong></div>';
  const scores = result.results.map((item) => `${item.name}: ${typeof item.score === "number" ? item.score.toFixed(4) : "—"}`).join("；");
  const node = selectedNode();
  const enabled = new Set((node?.conditions || [])
    .filter((condition) => condition.enabled !== false)
    .map((condition) => condition.name));
  const matched = result.results.filter((item) => item.matched && enabled.has(item.name));
  const located = matched
    .map((item) => ({ item, box: matchBoxFromResult(item) }))
    .filter((entry) => entry.box);
  const centers = located.map(({ item, box }) =>
    `${item.name}: ${box.x + Math.floor(box.width / 2)}, ${box.y + Math.floor(box.height / 2)}`
  ).join("；") || "—";
  const sizes = located.map(({ item, box }) =>
    `${item.name}: ${box.width} × ${box.height}`
  ).join("；") || "—";
  return `<div><span>判定</span><strong class="${result.matched ? "hit" : "miss"}">${result.matched ? "命中" : "未命中"}</strong></div><div><span>条件得分</span><strong class="score-list" title="${escapeHtml(scores)}">${escapeHtml(scores)}</strong></div><div><span>匹配中心</span><strong class="score-list" title="${escapeHtml(centers)}">${escapeHtml(centers)}</strong></div><div><span>匹配尺寸</span><strong class="score-list" title="${escapeHtml(sizes)}">${escapeHtml(sizes)}</strong></div>`;
}

export function refreshNodeSummary() {
  const summary = $("#nodeSummary");
  const node = selectedNode();
  if (summary && node) summary.innerHTML = renderNodeSummary(node);
}

export function refreshPreviewOutputs() {
  const match = $("#matchResult");
  if (match) match.innerHTML = renderMatchResult();
  const plan = $("#planPreview");
  if (plan) plan.innerHTML = renderPlanPreview();
}
