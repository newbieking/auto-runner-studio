"""Fast checks for the local template matching web lab."""

from __future__ import annotations

import json
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import cv2  # noqa: E402
import numpy as np  # noqa: E402

from studio.contract import migrate_config  # noqa: E402
from studio.lab.server import LabServer, match_image, resolve_under, save_upload  # noqa: E402
from studio.lab.store import (  # noqa: E402
    asset_references,
    editor_nodes,
    export_config,
    load_workspace,
    save_workspace,
    update_workspace,
)
from studio.vision import ScreenVision  # noqa: E402


def sample_node():
    return {
        "id": "node_offers",
        "name": "Offers 返回",
        "enabled": True,
        "state": "OFFERS",
        "mode": "single",
        "conditions": [
            {
                "name": "offers_header",
                "type": "template_match",
                "template": "offers_header_gray.png",
                "threshold": 0.8,
                "grayscale": True,
                "scales": [1.0],
                "space": "screen",
                "test_screenshots": [
                    {"screenshot": "uploads/offers.png", "expected_match": True},
                    {"screenshot": "uploads/lobby.png", "expected_match": False},
                ],
            }
        ],
        "input_nodes": [
            {"name": "返回", "type": "cdp.click", "position": "fixed", "x": 125, "y": 139, "space": "ref", "wait_sec": 2.0}
        ],
    }


class WebLabTests(unittest.TestCase):
    def test_resolve_under_rejects_parent_traversal(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            with self.assertRaises(ValueError):
                resolve_under(root, "../outside.png")

    def test_upload_is_normalized_under_uploads_directory(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            image = np.zeros((8, 12, 3), dtype=np.uint8)
            image[:, :, 2] = 255
            ok, encoded = cv2.imencode(".png", image)
            self.assertTrue(ok)
            item = save_upload(root, "../../page.png", encoded.tobytes())
            self.assertEqual(item["page"], "UPLOADED")
            saved = root / item["path"]
            self.assertTrue(saved.is_file())
            self.assertEqual(saved.parent.name, "uploads")
            self.assertIsNotNone(cv2.imread(str(saved)))

    def test_uploaded_template_is_loadable_from_runtime_vision(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            image = np.zeros((8, 12, 3), dtype=np.uint8)
            image[:, :, 2] = 255
            ok, encoded = cv2.imencode(".png", image)
            self.assertTrue(ok)
            save_upload(root, "button.png", encoded.tobytes())
            vision = ScreenVision(root)
            self.assertTrue(any(name.startswith("uploads/button_") for name in vision.loaded_templates))

    def test_workspace_round_trip_preserves_node_ownership(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "workspace.json"
            document = update_workspace(migrate_config({}), [sample_node()])
            save_workspace(path, document)
            loaded = editor_nodes(load_workspace(path, {}))
            self.assertEqual(loaded[0]["mode"], "single")
            self.assertEqual(loaded[0]["conditions"][0]["template"], "offers_header_gray.png")
            self.assertEqual(len(loaded[0]["conditions"][0]["test_screenshots"]), 2)
            self.assertEqual(loaded[0]["input_nodes"][0]["x"], 125)

    def test_export_emits_conditions_and_automation_nodes(self):
        payload = export_config(update_workspace(migrate_config({}), [sample_node()]))
        self.assertIn("offers_header", payload["condition_nodes"])
        self.assertEqual(payload["automation_nodes"][0]["condition"], "offers_header")
        self.assertEqual(payload["automation_nodes"][0]["input_nodes"][0]["type"], "cdp.click")

    def test_workspace_rejects_duplicate_condition_names(self):
        duplicate = sample_node()
        duplicate["id"] = "other"
        with self.assertRaises(ValueError):
            update_workspace(migrate_config({}), [sample_node(), duplicate])

    def test_asset_references_include_templates_and_test_screenshots(self):
        references = asset_references({}, update_workspace(migrate_config({}), [sample_node()]))
        self.assertIn("offers_header_gray.png", references["template"])
        self.assertIn("uploads/offers.png", references["screenshot"])

    def test_match_image_finds_template_inside_roi(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            rng = np.random.default_rng(7)
            screenshot = rng.integers(0, 255, size=(120, 160, 3), dtype=np.uint8)
            template = screenshot[40:60, 30:70].copy()
            screenshot_path = root / "shot.png"
            template_path = root / "tpl.png"
            cv2.imwrite(str(screenshot_path), screenshot)
            cv2.imwrite(str(template_path), template)
            result = match_image(
                screenshot_path,
                template_path,
                threshold=0.95,
                grayscale=False,
                scales=[1.0],
                roi=[20, 30, 120, 100],
            )
            self.assertTrue(result["matched"])
            self.assertEqual((result["x"], result["y"]), (30, 40))
            self.assertEqual((result["center_x"], result["center_y"]), (50, 50))
            self.assertEqual((result["image_width"], result["image_height"]), (160, 120))


class WorkspaceApiTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.temp_root = Path(self.temp.name)
        self.projects_root = self.temp_root / "data"
        self.server = LabServer(("127.0.0.1", 0), data_root=self.projects_root)
        self.thread = threading.Thread(target=self.server.serve_forever, kwargs={"poll_interval": 0.01}, daemon=True)
        self.thread.start()
        self.addCleanup(self.close_server)
        self.url = f"http://127.0.0.1:{self.server.server_port}"

    def close_server(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=2)

    def request(self, path, data=None, *, project=None, base=None):
        if project is not None and path != "/api/projects":
            path += ("&" if "?" in path else "?") + urllib.parse.urlencode({"project": project})
        request = urllib.request.Request((base or self.url) + path,
                                         data=None if data is None else json.dumps(data).encode(),
                                         headers={"Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(request, timeout=5) as response:
                return response.status, json.load(response)
        except urllib.error.HTTPError as error:
            return error.code, json.load(error)

    def create_project(self, name):
        status, data = self.request("/api/projects", {"name": name})
        self.assertEqual(status, 201, data)
        return data["project"]["id"]

    def project_draft(self, project):
        status, data = self.request("/api/bootstrap", project=project)
        self.assertEqual(status, 200)
        return {"nodes": data["nodes"], "revision": data["revision"]}

    def upload(self, project, kind):
        ok, image = cv2.imencode(".png", np.arange(192, dtype=np.uint8).reshape(8, 8, 3))
        self.assertTrue(ok)
        query = urllib.parse.urlencode({"project": project, "kind": kind, "name": "isolated.png"})
        request = urllib.request.Request(self.url + "/api/upload?" + query, data=image.tobytes(),
                                         headers={"Content-Type": "image/png"})
        with urllib.request.urlopen(request, timeout=5) as response:
            return json.load(response)["path"]

    def project_path(self, project):
        return self.projects_root / project

    def production_config(self):
        return {
            "expected_viewport": {"width": 1264, "height": 765},
            "condition_nodes": {"button": {"template": "button.png", "threshold": 0.8}},
            "automation_nodes": [{"id": "continue", "name": "Continue", "condition": "button", "input_nodes": [
                {"action": "click", "position": "fixed", "x": 300, "y": 400, "space": "screen", "wait_sec": 0.1}
            ]}],
            "safety_blacklist_regions": [{"name": "purchase", "roi": [500, 500, 600, 600]}],
        }

    def write_production(self, project, config):
        (self.project_path(project) / "production.json").write_text(json.dumps(config), encoding="utf-8")

    def seed_project(self, project, config):
        self.write_production(project, config)
        (self.project_path(project) / "draft.json").write_text(
            json.dumps(migrate_config(config), ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    def configured_project(self, name="Fixture"):
        project = self.create_project(name)
        cv2.imwrite(str(self.project_path(project) / "templates" / "button.png"),
                    np.arange(192, dtype=np.uint8).reshape(8, 8, 3))
        self.seed_project(project, self.production_config())
        return project

    def test_projects_require_explicit_selection(self):
        status, listing = self.request("/api/projects")
        self.assertEqual(status, 200)
        self.assertEqual(listing["projects"], [])
        for endpoint in ("/api/bootstrap", "/api/export", "/api/run-command", "/templates/button.png"):
            self.assertIn(self.request(endpoint)[0], (400, 404))
        for endpoint in ("/api/workspace", "/api/workspace/validate", "/api/assets/delete", "/api/match", "/api/conditions/test"):
            self.assertIn(self.request(endpoint, {})[0], (400, 404))
        self.assertFalse(self.projects_root.exists())

    def test_create_blank_projects_and_reject_invalid_or_duplicate_names(self):
        project = self.create_project("  项目 A  ")
        status, listing = self.request("/api/projects")
        self.assertEqual(status, 200)
        self.assertEqual(next(p["name"] for p in listing["projects"] if p["id"] == project), "项目 A")
        for name in ("", "   ", "x" * 81, None, "项目 a"):
            self.assertIn(self.request("/api/projects", {"name": name})[0], (400, 409))
        status, data = self.request("/api/bootstrap", project=project)
        self.assertEqual(status, 200)
        self.assertEqual((data["nodes"], data["templates"], data["corpus"]), ([], [], []))
        self.assertEqual(data["platform"], "cdp")
        exported = self.request("/api/export", project=project)[1]["document"]
        self.assertEqual(exported, migrate_config({}))
        self.assertTrue((self.project_path(project) / "draft.json").is_file())

    def test_project_revisions_cannot_be_reused_across_identical_empty_projects(self):
        first, second = self.create_project("First"), self.create_project("Second")
        draft = self.project_draft(first)
        other = self.project_draft(second)
        self.assertNotEqual(draft["revision"], other["revision"])
        self.assertEqual(self.request("/api/workspace", draft, project=second)[0], 409)
        self.assertEqual(self.request("/api/workspace", draft, project=first)[0], 200)

    def test_parallel_project_saves_never_share_selected_project(self):
        projects = [self.create_project("First"), self.create_project("Second")]
        drafts = []
        for index, project in enumerate(projects):
            draft = self.project_draft(project)
            node = sample_node()
            node["name"] = f"Only project {index}"
            draft["nodes"] = [node]
            drafts.append(draft)
        with ThreadPoolExecutor(max_workers=2) as pool:
            futures = [pool.submit(self.request, "/api/workspace", draft, project=project)
                       for project, draft in zip(projects, drafts)]
            self.assertEqual([future.result()[0] for future in futures], [200, 200])
        for index, project in enumerate(projects):
            self.assertEqual(self.project_draft(project)["nodes"][0]["name"], f"Only project {index}")

    def test_nodes_assets_matching_and_history_stay_in_their_project(self):
        first, second = self.create_project("First"), self.create_project("Second")
        template = self.upload(first, "template")
        screenshot = self.upload(first, "screenshot")
        draft = self.project_draft(first)
        node = sample_node()
        node["conditions"][0]["template"] = template
        node["conditions"][0]["test_screenshots"] = [{"screenshot": screenshot, "expected_match": True}]
        draft["nodes"] = [node]
        self.assertEqual(self.request("/api/workspace", draft, project=first)[0], 200)
        matching = {"template": template, "screenshot": screenshot, "scales": [1.0]}
        self.assertEqual(self.request("/api/match", matching, project=first)[0], 200)
        self.assertNotEqual(self.request("/api/match", matching, project=second)[0], 200)
        batch = {"node": node["conditions"][0], "screenshots": [screenshot]}
        self.assertEqual(self.request("/api/conditions/test", batch, project=first)[0], 200)
        self.assertNotEqual(self.request("/api/conditions/test", batch, project=second)[0], 200)
        for route, path in (("templates", template), ("screenshots", screenshot)):
            with urllib.request.urlopen(self.url + f"/{route}/{path}?project={first}", timeout=5) as response:
                self.assertEqual(response.status, 200)
            with self.assertRaises(urllib.error.HTTPError) as error:
                urllib.request.urlopen(self.url + f"/{route}/{path}?project={second}", timeout=5)
            self.assertEqual(error.exception.code, 404)
        other = self.request("/api/bootstrap", project=second)[1]
        self.assertEqual((other["nodes"], other["templates"], other["corpus"]), ([], [], []))
        self.assertEqual(self.request("/api/assets/delete", {"kind": "template", "path": template}, project=second)[0], 400)
        self.assertTrue((self.project_path(first) / "templates" / template).exists())
        self.assertTrue((self.project_path(first) / ".history").exists())
        self.assertFalse((self.project_path(second) / ".history").exists())
        self.assertEqual(self.request("/api/export", project=second)[1]["document"]["condition_nodes"], {})

    def test_fresh_install_has_no_projects_until_created(self):
        self.assertEqual(self.request("/api/projects")[1]["projects"], [])
        self.assertFalse(self.projects_root.exists())
        project = self.create_project("First project")
        self.assertEqual(self.project_draft(project)["nodes"], [])
        self.assertEqual(len(self.request("/api/projects")[1]["projects"]), 1)

    def test_ui_modules_are_served_without_legacy_entrypoint(self):
        with urllib.request.urlopen(self.url + "/js/app.js", timeout=5) as response:
            self.assertEqual(response.status, 200)
            body = response.read().decode("utf-8")
        self.assertIn('from "./events.js"', body)
        with self.assertRaises(urllib.error.HTTPError) as error:
            urllib.request.urlopen(self.url + "/app.js", timeout=5)
        self.assertEqual(error.exception.code, 404)

    def test_ui_exposes_one_click_debug_command(self):
        with urllib.request.urlopen(self.url + "/", timeout=5) as response:
            html = response.read().decode("utf-8")
        self.assertIn('id="debugCommand"', html)
        self.assertIn('id="debugDialog"', html)
        bodies = {}
        for module in ("workspace.js", "events.js"):
            with urllib.request.urlopen(self.url + f"/js/{module}", timeout=5) as response:
                self.assertEqual(response.status, 200)
                bodies[module] = response.read().decode("utf-8")
        self.assertIn("export async function debugCommand", bodies["workspace.js"])
        self.assertIn('$("#debugCommand")', bodies["events.js"])

    def test_node_types_describe_editable_and_runtime_only_types(self):
        status, data = self.request("/api/node-types")
        self.assertEqual(status, 200)
        types = {item["id"]: item for item in data["types"]}
        self.assertTrue(types["template_match"]["editable"])
        self.assertTrue(types["white_badge"]["editable"])
        self.assertFalse(types["transition"]["editable"])
        fields = {field["key"]: field for field in types["white_badge"]["fields"]}
        self.assertEqual(fields["roi"]["kind"], "roi")
        self.assertEqual(fields["min_ratio"]["kind"], "number")

    def test_input_types_are_registered_per_platform(self):
        status, data = self.request("/api/input-types")
        self.assertEqual(status, 200)
        self.assertEqual([item["id"] for item in data["platforms"]], ["cdp"])
        types = {item["id"]: item for item in data["types"]}
        self.assertEqual(types["cdp.click"]["platform"], "cdp")
        self.assertEqual(types["cdp.click"]["action"], "click")
        self.assertEqual(types["cdp.drag"]["action"], "drag")
        self.assertEqual(types["cdp.wait"]["action"], "wait")
        fields = {field["key"]: field for field in types["cdp.click"]["fields"]}
        self.assertEqual(fields["position"]["options"][0]["value"], "match")
        self.assertEqual(fields["position"]["options"][1]["value"], "fixed")
        self.assertEqual(fields["source"]["kind"], "match_source")
        self.assertEqual(fields["anchor"]["options"][0]["value"], "center")
        self.assertEqual(fields["offset_x"]["kind"], "integer")
        self.assertEqual(fields["x"]["visible_when"], ["position", "fixed"])
        drag_fields = {field["key"]: field for field in types["cdp.drag"]["fields"]}
        self.assertEqual(drag_fields["end_position"]["default"], "fixed")
        self.assertEqual(drag_fields["end_source"]["kind"], "match_source")
        self.assertEqual(drag_fields["x2"]["visible_when"], ["end_position", "fixed"])

    def test_white_badge_nodes_are_editable_testable_and_exportable(self):
        project = self.create_project("Badge")
        directory = self.project_path(project)
        image = np.zeros((40, 40, 3), dtype=np.uint8)
        image[10:30, 10:30] = 255
        ok, encoded = cv2.imencode(".png", image)
        self.assertTrue(ok)
        (directory / "screenshots" / "badge.png").write_bytes(encoded.tobytes())
        node = {
            "id": "node_badge",
            "name": "角标",
            "enabled": True,
            "state": "BADGE",
            "mode": "single",
            "conditions": [
                {
                    "name": "badge_on",
                    "type": "white_badge",
                    "roi": [10, 10, 30, 30],
                    "min_ratio": 0.5,
                    "space": "screen",
                    "test_screenshots": [],
                }
            ],
            "input_nodes": [],
        }
        draft = self.project_draft(project)
        status, saved = self.request("/api/workspace", {"nodes": [node], "revision": draft["revision"]}, project=project)
        self.assertEqual(status, 200, saved)
        status, data = self.request(
            "/api/conditions/test",
            {"node": node["conditions"][0], "screenshots": ["badge.png"]},
            project=project,
        )
        self.assertEqual(status, 200, data)
        self.assertTrue(data["results"][0]["matched"])
        self.assertEqual(data["results"][0]["overlays"][0]["state"], "roi")
        status, match = self.request(
            "/api/match",
            {"screenshot": "badge.png", "type": "white_badge", "roi": [10, 10, 30, 30], "min_ratio": 0.5},
            project=project,
        )
        self.assertEqual(status, 200, match)
        self.assertTrue(match["matched"])
        exported = self.request("/api/export", project=project)[1]["document"]
        self.assertEqual(exported["condition_nodes"]["badge_on"]["type"], "white_badge")

    def test_unconfigured_asset_can_be_drafted_but_blocks_export_and_matching(self):
        project = self.create_project("Draft")
        draft = self.project_draft(project)
        node = sample_node()
        node["conditions"][0]["template"] = None
        node["conditions"][0]["test_screenshots"] = []
        draft["nodes"] = [node]
        status, saved = self.request("/api/workspace", draft, project=project)
        self.assertEqual(status, 200, saved)
        self.assertIsNone(saved["nodes"][0]["conditions"][0]["template"])
        self.assertEqual(self.request("/api/export", project=project)[0], 400)
        status, data = self.request(
            "/api/conditions/test",
            {"node": {"type": "template_match", "template": None}, "screenshots": ["shot.png"]},
            project=project,
        )
        self.assertEqual(status, 400)
        self.assertIn("Missing asset", data["error"])

    def test_compound_conditions_save_export_and_preserve_click_anchor_order(self):
        project = self.configured_project()
        cv2.imwrite(str(self.project_path(project) / "templates" / "second.png"),
                    np.flipud(np.arange(192, dtype=np.uint8).reshape(8, 8, 3)))
        draft = self.project_draft(project)
        node = draft["nodes"][0]
        self.assertEqual(node["mode"], "single")
        node["mode"] = "all"
        node["conditions"].append({
            "name": "second_banner",
            "type": "template_match",
            "template": "second.png",
            "threshold": 0.8,
            "scales": [1.0],
            "space": "screen",
            "test_screenshots": [],
        })
        node["input_nodes"][0]["position"] = "match"
        node["input_nodes"][0].pop("x", None)
        node["input_nodes"][0].pop("y", None)
        status, saved = self.request("/api/workspace", draft, project=project)
        self.assertEqual(status, 200, saved)
        projected = next(item for item in saved["nodes"] if item["id"] == node["id"])
        self.assertEqual(projected["mode"], "all")
        self.assertEqual([condition["name"] for condition in projected["conditions"]],
                         ["button", "second_banner"])
        exported = self.request("/api/export", project=project)[1]["document"]
        rule = exported["automation_nodes"][0]
        self.assertEqual(rule["when_all"], ["button", "second_banner"])
        self.assertNotIn("condition", rule)
        invalid = self.project_draft(project)
        invalid["nodes"][0]["mode"] = "single"
        status, error = self.request("/api/workspace", invalid, project=project)
        self.assertEqual(status, 400)
        self.assertIn("Single mode", error["error"])

    def test_compound_node_persists_input_source(self):
        project = self.configured_project()
        draft = self.project_draft(project)
        node = draft["nodes"][0]
        node["mode"] = "all"
        node["conditions"].append({
            "name": "second_banner",
            "type": "template_match",
            "template": "button.png",
            "threshold": 0.8,
            "scales": [1.0],
            "space": "screen",
            "test_screenshots": [],
        })
        node["input_nodes"][0]["position"] = "match"
        node["input_nodes"][0]["source"] = "second_banner"
        node["input_nodes"][0].pop("x", None)
        node["input_nodes"][0].pop("y", None)
        status, saved = self.request("/api/workspace", draft, project=project)
        self.assertEqual(status, 200, saved)
        projected = next(item for item in saved["nodes"] if item["id"] == node["id"])
        self.assertEqual(projected["input_nodes"][0]["source"], "second_banner")
        exported = self.request("/api/export", project=project)[1]["document"]
        self.assertEqual(exported["automation_nodes"][0]["input_nodes"][0]["source"], "second_banner")
        self.assertNotIn("match_anchor", exported["automation_nodes"][0])

        invalid = self.project_draft(project)
        invalid["nodes"][0]["input_nodes"][0]["source"] = "missing"
        status, error = self.request("/api/workspace", invalid, project=project)
        self.assertEqual(status, 400)
        self.assertIn("Input source", error["error"])

    def test_compound_all_match_source_is_saved_and_exported(self):
        project = self.configured_project()
        draft = self.project_draft(project)
        node = draft["nodes"][0]
        node["mode"] = "all"
        node["conditions"].append({
            "name": "second_banner",
            "type": "template_match",
            "template": "button.png",
            "threshold": 0.8,
            "scales": [1.0],
            "space": "screen",
            "test_screenshots": [],
        })
        node["input_nodes"][0]["position"] = "match"
        node["input_nodes"][0]["source"] = "*"
        node["input_nodes"][0].pop("x", None)
        node["input_nodes"][0].pop("y", None)
        status, saved = self.request("/api/workspace", draft, project=project)
        self.assertEqual(status, 200, saved)
        exported = self.request("/api/export", project=project)[1]["document"]
        self.assertEqual(exported["automation_nodes"][0]["input_nodes"][0]["source"], "*")

    def test_match_rejects_unknown_condition_types(self):
        project = self.configured_project()
        status, data = self.request("/api/match", {"screenshot": "missing.png", "type": "future_detector"}, project=project)
        self.assertEqual(status, 400)
        self.assertIn("Unsupported condition type", data["error"])

    def test_crop_template_from_screenshot_is_project_scoped(self):
        project = self.configured_project()
        directory = self.project_path(project)
        image = np.zeros((60, 80, 3), dtype=np.uint8)
        ok, encoded = cv2.imencode(".png", image)
        self.assertTrue(ok)
        (directory / "screenshots" / "shot.png").write_bytes(encoded.tobytes())
        status, item = self.request(
            "/api/templates/crop",
            {"screenshot": "shot.png", "x": 5, "y": 6, "width": 20, "height": 10},
            project=project,
        )
        self.assertEqual(status, 201, item)
        saved = directory / "templates" / item["path"]
        self.assertTrue(saved.is_file())
        self.assertEqual(cv2.imread(str(saved)).shape[:2], (10, 20))
        bad_requests = (
            {"screenshot": "shot.png", "x": 70, "y": 0, "width": 20, "height": 10},
            {"screenshot": "shot.png", "x": 0, "y": 0, "width": 2, "height": 2},
            {"screenshot": "../production.json", "x": 0, "y": 0, "width": 10, "height": 10},
            {"screenshot": "shot.png", "x": 0, "y": 0, "width": "wide", "height": 10},
        )
        for body in bad_requests:
            with self.subTest(body=body):
                self.assertEqual(self.request("/api/templates/crop", body, project=project)[0], 400)
        other = self.create_project("Other")
        self.assertEqual(
            self.request(
                "/api/templates/crop",
                {"screenshot": "shot.png", "x": 0, "y": 0, "width": 10, "height": 10},
                project=other,
            )[0],
            400,
        )

    def test_projects_survive_server_restart(self):
        project = self.create_project("Persistent project")
        with LabServer(("127.0.0.1", 0), data_root=self.projects_root) as restarted:
            thread = threading.Thread(target=restarted.serve_forever, kwargs={"poll_interval": 0.01}, daemon=True)
            thread.start()
            try:
                base = f"http://127.0.0.1:{restarted.server_port}"
                with urllib.request.urlopen(base + "/api/projects", timeout=5) as response:
                    projects = json.load(response)["projects"]
                self.assertIn(project, [item["id"] for item in projects])
                with urllib.request.urlopen(base + f"/api/bootstrap?project={project}", timeout=5) as response:
                    self.assertEqual(json.load(response)["nodes"], [])
            finally:
                restarted.shutdown()
                thread.join(timeout=2)

    def test_project_selection_rejects_ambiguous_query(self):
        project = self.create_project("Ambiguous")
        self.assertEqual(self.request(f"/api/bootstrap?project={project}", project=project)[0], 400)

    def test_unknown_or_traversing_project_is_rejected(self):
        for project in ("missing", "../escape", "%2e%2e", "", "0" * 32):
            with self.subTest(project=project):
                self.assertIn(self.request("/api/bootstrap", project=project)[0], (400, 404))
                self.assertIn(self.request("/api/workspace", {"nodes": []}, project=project)[0], (400, 404))

    def test_save_export_and_runtime_load_share_one_contract(self):
        from studio.conditions import ConditionSnapshot
        from studio.runtime import AutoRunner
        from studio.vision import MatchResult

        project = self.configured_project()
        production = self.project_path(project) / "production.json"
        original = production.read_bytes()
        draft = self.project_draft(project)
        self.assertEqual(draft["nodes"][0]["input_nodes"][0]["x"], 300)
        draft["nodes"][0]["name"] = "Renamed"
        draft["nodes"][0]["input_nodes"][0]["x"] = 320
        status, saved = self.request("/api/workspace", draft, project=project)
        self.assertEqual(status, 200)
        self.assertNotEqual(saved["revision"], draft["revision"])
        status, exported = self.request("/api/export", project=project)
        self.assertEqual(status, 200)
        path = self.temp_root / "export.json"
        path.write_text(json.dumps(exported["document"]), encoding="utf-8")
        runner = AutoRunner(path, self.project_path(project) / "templates")
        action, _ = runner.engine.evaluate_frame(ConditionSnapshot(matches={"button": MatchResult("button", 0.9, 10, 20)}))
        self.assertEqual((action.inputs[0].x, action.inputs[0].y), (320, 400))
        self.assertEqual(runner.cfg["safety_blacklist_regions"], self.production_config()["safety_blacklist_regions"])
        self.assertEqual(production.read_bytes(), original)
        self.assertTrue(list((self.project_path(project) / ".history").glob("production.*.json")))

    def test_validate_does_not_save_or_publish(self):
        project = self.configured_project()
        draft_file = self.project_path(project) / "draft.json"
        before = draft_file.read_bytes()
        draft = self.project_draft(project)
        self.assertEqual(self.request("/api/workspace/validate", draft, project=project)[0], 200)
        self.assertEqual(draft_file.read_bytes(), before)
        self.assertFalse((self.project_path(project) / ".history").exists())

    def test_run_command_uses_saved_draft_and_project_templates(self):
        project = self.configured_project()
        status, data = self.request("/api/run-command", project=project)
        self.assertEqual(status, 200, data)
        command = data["command"]
        self.assertIn(f"cd '{ROOT}' ;", command)
        self.assertIn(f"--config '{self.project_path(project) / 'draft.json'}'", command)
        self.assertIn(f"--templates '{self.project_path(project) / 'templates'}'", command)
        self.assertIn("--live --port 9222", command)
        self.assertIn("--url-contains 'REPLACE_WITH_UNIQUE_URL_PART'", command)
        self.assertIn("--max-steps 20", command)
        self.assertNotIn("--plugin", command)
        self.assertTrue(data["placeholder"])

    def test_run_command_includes_plugin_spec_and_default_url_filter(self):
        from studio.plugin import GamePlugin

        class UrlPlugin(GamePlugin):
            def default_url_contains(self):
                return "example.com/play"

        project = self.create_project("Plugin")
        self.server.plugin = UrlPlugin()
        self.server.plugin_spec = r"C:\game\plugin.py"
        status, data = self.request("/api/run-command", project=project)
        self.assertEqual(status, 200, data)
        self.assertIn(r"--plugin 'C:\game\plugin.py'", data["command"])
        self.assertIn("--url-contains 'example.com/play'", data["command"])
        self.assertFalse(data["placeholder"])

    def test_stale_revision_cannot_overwrite_newer_draft_or_config(self):
        project = self.configured_project()
        draft_file = self.project_path(project) / "draft.json"
        draft = self.project_draft(project)
        self.assertEqual(self.request("/api/workspace", draft, project=project)[0], 200)
        saved = draft_file.read_bytes()
        self.assertEqual(self.request("/api/workspace", draft, project=project)[0], 409)
        self.assertEqual(draft_file.read_bytes(), saved)
        current = self.project_draft(project)
        config = self.production_config()
        config["new_setting"] = 1
        self.write_production(project, config)
        self.assertEqual(self.request("/api/workspace", current, project=project)[0], 409)
        self.assertEqual(self.request("/api/workspace/validate", current, project=project)[0], 409)
        self.assertEqual(draft_file.read_bytes(), saved)

    def test_unknown_node_is_readonly_saveable_but_not_exportable(self):
        project = self.create_project("Fixture")
        config = self.production_config()
        config["condition_nodes"]["button"]["type"] = "future_detector"
        self.seed_project(project, config)
        draft = self.project_draft(project)
        self.assertTrue(draft["nodes"][0]["readonly"])
        self.assertEqual(self.request("/api/workspace", draft, project=project)[0], 200)
        self.assertEqual(self.request("/api/export", project=project)[0], 400)
        current = self.project_draft(project)
        current["nodes"][0]["name"] = "Changed"
        self.assertEqual(self.request("/api/workspace", current, project=project)[0], 400)

    def test_missing_template_blocks_export_and_validation_not_draft_save(self):
        project = self.configured_project()
        draft_file = self.project_path(project) / "draft.json"
        before = draft_file.read_bytes()
        draft = self.project_draft(project)
        draft["nodes"][0]["conditions"][0]["template"] = "missing.png"
        self.assertEqual(self.request("/api/workspace/validate", draft, project=project)[0], 400)
        self.assertEqual(draft_file.read_bytes(), before)
        self.assertEqual(self.request("/api/workspace", draft, project=project)[0], 200)
        self.assertEqual(self.request("/api/export", project=project)[0], 400)
        self.assertEqual(self.request("/api/run-command", project=project)[0], 400)

    def test_referenced_asset_deletion_rejects_path_alias(self):
        project = self.configured_project()
        for path in ("button.png", "./button.png"):
            with self.subTest(path=path):
                self.assertEqual(
                    self.request("/api/assets/delete", {"kind": "template", "path": path}, project=project)[0], 400)
        self.assertTrue((self.project_path(project) / "templates" / "button.png").exists())

    def test_production_condition_cannot_be_deleted_even_without_declared_references(self):
        project = self.create_project("Fixture")
        config = self.production_config()
        config["automation_nodes"] = []
        self.seed_project(project, config)
        draft = self.project_draft(project)
        draft["nodes"] = []
        for endpoint in ("/api/workspace/validate", "/api/workspace"):
            status, response = self.request(endpoint, draft, project=project)
            self.assertEqual(status, 400)
            self.assertIn("Production conditions cannot be deleted", response["error"])

    def test_history_only_asset_reference_prevents_deletion(self):
        project = self.configured_project()
        directory = self.project_path(project)
        template = directory / "templates" / "historical.png"
        cv2.imwrite(str(template), np.zeros((8, 8, 3), dtype=np.uint8))
        draft = self.project_draft(project)
        draft["nodes"][0]["conditions"][0]["template"] = "historical.png"
        self.assertEqual(self.request("/api/workspace", draft, project=project)[0], 200)
        current = self.project_draft(project)
        current["nodes"][0]["conditions"][0]["template"] = "button.png"
        self.assertEqual(self.request("/api/workspace", current, project=project)[0], 200)
        self.assertNotIn("historical.png", (directory / "draft.json").read_text(encoding="utf-8"))
        self.assertEqual(
            self.request("/api/assets/delete", {"kind": "template", "path": "historical.png"}, project=project)[0], 400)
        self.assertTrue(template.exists())

    def test_workspace_migration_backs_up_original_on_first_save_only(self):
        project = self.create_project("Fixture")
        draft_file = self.project_path(project) / "draft.json"
        legacy = {"version": 2, "nodes": []}
        original = (json.dumps(legacy, indent=3) + "\r\n").encode()
        draft_file.write_bytes(original)
        draft = self.project_draft(project)
        self.assertEqual(draft_file.read_bytes(), original)
        self.assertEqual(self.request("/api/workspace", draft, project=project)[0], 200)
        self.assertEqual(json.loads(draft_file.read_bytes())["version"], 5)
        backups = list((self.project_path(project) / ".history").glob("draft.json.*.json"))
        self.assertEqual(len(backups), 1)
        self.assertEqual(backups[0].read_bytes(), original)

    def test_plugin_rule_keys_are_exposed(self):
        from studio.plugin import GamePlugin

        class SamplePlugin(GamePlugin):
            def config_rule_keys(self):
                return ("state_rules",)

        with LabServer(("127.0.0.1", 0), data_root=self.projects_root, plugin=SamplePlugin()) as server:
            self.assertEqual(server.rule_keys, ("state_rules",))

    def test_cli_rejects_removed_workspace_arguments(self):
        from studio.lab.server import main

        for flag in ("--corpus", "--templates", "--review-file", "--config", "--projects-dir"):
            with self.subTest(flag=flag):
                with self.assertRaises(SystemExit) as error:
                    main([flag, "x"])
                self.assertEqual(error.exception.code, 2)


if __name__ == "__main__":
    unittest.main()
