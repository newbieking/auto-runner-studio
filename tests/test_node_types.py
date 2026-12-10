"""Registry-level checks for pluggable condition node types."""

from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import cv2  # noqa: E402
import numpy as np  # noqa: E402

from studio.contract import compile_document, validate_document  # noqa: E402
from studio.node_types import (  # noqa: E402
    EvalContext,
    FileTemplateSource,
    descriptors,
    node_type,
)


class NodeTypeRegistryTests(unittest.TestCase):
    def test_registry_exposes_editable_and_runtime_only_types(self):
        types = {item["id"]: item for item in descriptors()}
        self.assertTrue(types["template_match"]["editable"])
        self.assertTrue(types["white_badge"]["editable"])
        self.assertFalse(types["transition"]["editable"])
        kinds = {field["kind"] for field in types["white_badge"]["fields"]}
        self.assertIn("roi", kinds)
        self.assertIn("number", kinds)

    def test_template_match_normalizes_suffix_and_range(self):
        template = node_type("template_match")
        condition = template.normalize({"type": "template_match", "template": "button"})
        self.assertEqual(condition["template"], "button.png")
        with self.assertRaises(ValueError):
            template.normalize({"type": "template_match", "template": "button", "threshold": 2})

    def test_white_badge_requires_roi(self):
        badge = node_type("white_badge")
        with self.assertRaises(ValueError):
            badge.normalize({"type": "white_badge"})
        condition = badge.normalize({"type": "white_badge", "roi": [10, 20, 30, 40], "min_ratio": 0.2})
        self.assertEqual(condition["roi"], [10, 20, 30, 40])
        self.assertEqual(condition["min_ratio"], 0.2)

    def test_unknown_types_are_preserved_and_block_publishing(self):
        document = {
            "version": 5,
            "platform": "cdp",
            "config": {},
            "condition_nodes": {"future": {"type": "future_detector", "opaque": [1, 2]}},
            "automation_nodes": [],
        }
        self.assertEqual(validate_document(document), document)
        with self.assertRaisesRegex(ValueError, "Cannot publish condition"):
            compile_document(document)

    def test_template_match_evaluation_returns_overlays(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            rng = np.random.default_rng(7)
            screenshot = rng.integers(0, 255, size=(120, 160, 3), dtype=np.uint8)
            template = screenshot[30:60, 40:90].copy()
            ok, encoded = cv2.imencode(".png", template)
            self.assertTrue(ok)
            (root / "tpl.png").write_bytes(encoded.tobytes())
            descriptor = node_type("template_match")
            condition = descriptor.normalize({
                "type": "template_match",
                "template": "tpl.png",
                "threshold": 0.9,
                "roi": [20, 20, 140, 100],
            })
            evaluation = descriptor.evaluate(
                EvalContext(image=screenshot, condition=condition, templates=FileTemplateSource(root))
            )
            self.assertTrue(evaluation.matched)
            self.assertIsNotNone(evaluation.match)
            states = [overlay.state for overlay in evaluation.overlays]
            self.assertIn("roi", states)
            self.assertIn("hit", states)

    def test_white_badge_evaluation_flags_bright_roi(self):
        image = np.zeros((40, 40, 3), dtype=np.uint8)
        image[10:30, 10:30] = 255
        descriptor = node_type("white_badge")
        condition = descriptor.normalize({
            "type": "white_badge",
            "roi": [10, 10, 30, 30],
            "min_ratio": 0.5,
        })
        evaluation = descriptor.evaluate(
            EvalContext(image=image, condition=condition, templates=FileTemplateSource(Path(".")))
        )
        self.assertTrue(evaluation.matched)
        self.assertIsNone(evaluation.score)


if __name__ == "__main__":
    unittest.main()
