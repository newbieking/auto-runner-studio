import { $, requestJson, showToast, state } from "./core.js";
import { missingAssets, nodeTests, selectedNode } from "./domain.js";
import { selectPreview } from "./preview.js";
import { renderTestResults } from "./render/status.js";

export async function testNode() {
  const node = selectedNode();
  const tests = nodeTests(node);
  if (!node || !tests.length) return showToast("请先关联至少一张测试画面");
  if (node.conditions.some(missingAssets)) return showToast("请先为每个条件选择模板或上传资源");
  const screenshots = tests.map((item) => item.screenshot);
  const button = document.querySelector('[data-action="test-node"]');
  if (button) {
    button.disabled = true;
    button.textContent = "测试中…";
  }
  try {
    const rows = [];
    for (const condition of node.conditions) {
      const data = await requestJson("/api/conditions/test", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ node: condition, screenshots }),
      });
      rows.push(data.results);
    }
    state.testResults = tests.map((item, index) => {
      const details = node.conditions.map((condition, position) => ({ name: condition.name, ...rows[position][index] }));
      const matched = node.mode === "all"
        ? details.every((detail) => detail.matched)
        : details.some((detail) => detail.matched);
      const scores = details.map((detail) => detail.score).filter((score) => typeof score === "number");
      const score = scores.length ? (node.mode === "all" ? Math.min(...scores) : Math.max(...scores)) : undefined;
      const overlays = details.flatMap((detail) => (detail.overlays || []).map((overlay) => ({
        ...overlay,
        source: detail.name,
        label: details.length > 1 && overlay.label ? `${detail.name}:${overlay.label}` : overlay.label,
        raw: overlay,
      })));
      const sized = details.find((detail) => detail.image_width && detail.image_height);
      return {
        screenshot: item.screenshot,
        expected_match: item.expected_match,
        matched,
        score,
        details,
        overlays,
        image_width: sized?.image_width || 0,
        image_height: sized?.image_height || 0,
      };
    });
  } finally {
    if (button?.isConnected) {
      button.disabled = false;
      button.textContent = "测试全部画面";
    }
  }
  const current = tests.find((item) => item.screenshot === state.previewPath);
  await selectPreview(current?.screenshot || tests[0].screenshot, { preserveResults: true });
  const results = $("#testResults");
  if (results) results.innerHTML = renderTestResults();
}
