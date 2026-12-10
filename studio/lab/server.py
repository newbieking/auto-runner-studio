"""Local-only web workbench for screenshot template matching experiments."""

from __future__ import annotations

import argparse
import json
import mimetypes
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import RLock
from typing import Any
from uuid import uuid4

import cv2
import numpy as np

from studio.contract import validate_roi, validate_scales
from studio.lab.projects import LabProject, LabProjects, ProjectError, resolve_under
from studio.lab.store import (
    asset_references,
    editor_nodes,
    export_config,
    load_workspace,
    save_workspace,
    update_workspace,
)
from studio.plugin import GamePlugin, load_plugin

BASE_DIR = Path(__file__).resolve().parent
UI_DIR = BASE_DIR / "ui"
IMAGE_EXTENSIONS = {".png", ".jpg", ".jpeg", ".webp"}
MAX_UPLOAD_BYTES = 12_000_000


def list_images(root: Path) -> list[dict[str, str]]:
    if not root.exists():
        return []
    items = []
    for path in sorted(root.rglob("*")):
        if not path.is_file() or path.suffix.lower() not in IMAGE_EXTENSIONS:
            continue
        relative = path.relative_to(root).as_posix()
        try:
            resolve_under(root, relative)
        except ValueError:
            continue
        parent = path.parent.relative_to(root).as_posix()
        items.append(
            {
                "path": relative,
                "name": path.name,
                "page": parent if parent != "." else path.stem,
            }
        )
    return items


def save_upload(root: Path, filename: str, body: bytes) -> dict[str, str]:
    suffix = Path(filename).suffix.lower()
    if suffix not in IMAGE_EXTENSIONS:
        raise ValueError("Only PNG, JPG, JPEG, and WebP images are supported")
    image = cv2.imdecode(np.frombuffer(body, dtype=np.uint8), cv2.IMREAD_COLOR)
    if image is None:
        raise ValueError("Uploaded file is not a readable image")
    safe_stem = "".join(char if char.isalnum() or char in "-_" else "_" for char in Path(filename).stem)
    target = resolve_under(root, f"uploads/{safe_stem[:60] or 'image'}_{uuid4().hex[:10]}.png")
    target.parent.mkdir(parents=True, exist_ok=True)
    if not cv2.imwrite(str(target), image):
        raise ValueError("Unable to save uploaded image")
    relative = target.relative_to(root).as_posix()
    return {
        "path": relative,
        "name": target.name,
        "page": "UPLOADED",
    }


def match_image(
    screenshot_path: Path,
    template_path: Path,
    threshold: float,
    grayscale: bool,
    scales: list[float],
    roi: list[int] | None,
) -> dict[str, Any]:
    screenshot = cv2.imread(str(screenshot_path), cv2.IMREAD_COLOR)
    template = cv2.imread(str(template_path), cv2.IMREAD_COLOR)
    if screenshot is None or template is None:
        raise ValueError("Unable to decode screenshot or template")

    offset_x, offset_y = 0, 0
    search = screenshot
    if roi is not None:
        x1, y1, x2, y2 = roi
        offset_x, offset_y = max(0, x1), max(0, y1)
        search = screenshot[offset_y:y2, offset_x:x2]

    if grayscale:
        search = cv2.cvtColor(search, cv2.COLOR_BGR2GRAY)
        template = cv2.cvtColor(template, cv2.COLOR_BGR2GRAY)

    best: dict[str, Any] | None = None
    for scale in scales:
        if scale <= 0:
            continue
        scaled = (
            template
            if scale == 1.0
            else cv2.resize(template, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA)
        )
        if search.shape[0] < scaled.shape[0] or search.shape[1] < scaled.shape[1]:
            continue
        result = cv2.matchTemplate(search, scaled, cv2.TM_CCOEFF_NORMED)
        _, score, _, location = cv2.minMaxLoc(result)
        if best is None or score > best["score"]:
            best = {
                "score": float(score),
                "scale": float(scale),
                "x": int(offset_x + location[0]),
                "y": int(offset_y + location[1]),
                "width": int(scaled.shape[1]),
                "height": int(scaled.shape[0]),
            }

    if best is None:
        raise ValueError("Template is larger than the search area at every requested scale")

    best["center_x"] = best["x"] + best["width"] // 2
    best["center_y"] = best["y"] + best["height"] // 2
    best["image_width"] = int(screenshot.shape[1])
    best["image_height"] = int(screenshot.shape[0])
    best["matched"] = best["score"] >= threshold
    return best


class LabServer(ThreadingHTTPServer):
    def __init__(
        self,
        address: tuple[str, int],
        corpus_root: Path,
        template_root: Path,
        review_path: Path,
        config_path: Path,
        *,
        projects_root: Path = BASE_DIR / "projects",
        plugin: GamePlugin | None = None,
    ) -> None:
        super().__init__(address, LabHandler)
        self.plugin = plugin
        self.rule_keys = plugin.config_rule_keys() if plugin is not None else ()
        legacy_name = plugin.lab_legacy_name() if plugin is not None else "原有工作区"
        self.projects = LabProjects(
            projects_root,
            LabProject("legacy", legacy_name, True,
                       corpus_root.resolve(), template_root.resolve(),
                       review_path.resolve(), config_path.resolve()),
            rule_keys=self.rule_keys,
        )
        self.workspace_lock = RLock()


class LabHandler(BaseHTTPRequestHandler):
    server: LabServer

    def log_message(self, format: str, *args: Any) -> None:
        print(f"[WEB LAB] {self.address_string()} {format % args}")

    def _send_json(self, payload: Any, status: int = 200) -> None:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _send_file(self, path: Path) -> None:
        if not path.is_file():
            self.send_error(404)
            return
        content_type = mimetypes.guess_type(path.name)[0] or "application/octet-stream"
        body = path.read_bytes()
        self.send_response(200)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _read_json(self) -> dict[str, Any]:
        length = int(self.headers.get("Content-Length", "0"))
        if length <= 0 or length > 1_000_000:
            raise ValueError("Invalid request size")
        data = json.loads(self.rfile.read(length).decode("utf-8"))
        if not isinstance(data, dict):
            raise ValueError("JSON body must be an object")
        return data

    def _request_project(self, query: str) -> LabProject:
        values = urllib.parse.parse_qs(query, keep_blank_values=True).get("project", [])
        if len(values) != 1 or not values[0]:
            raise ProjectError("Exactly one project query parameter is required")
        with self.server.workspace_lock:
            return self.server.projects.get(values[0])

    def _export_document(self, project: LabProject, document: dict[str, Any]) -> dict[str, Any]:
        payload = export_config(document, rule_keys=self.server.rule_keys)
        for condition in payload["condition_nodes"].values():
            if condition.get("type", "template_match") == "template_match":
                if not resolve_under(project.template_root, condition["template"]).is_file():
                    raise ValueError(f"Missing template: {condition['template']}")
        return payload

    def do_GET(self) -> None:
        parsed = urllib.parse.urlparse(self.path)
        path = urllib.parse.unquote(parsed.path)
        try:
            if path == "/api/projects":
                with self.server.workspace_lock:
                    projects = self.server.projects.list()
                self._send_json({"projects": projects})
                return
            if path.startswith(("/api/", "/screenshots/", "/templates/")):
                project = self._request_project(parsed.query)

            if path == "/api/bootstrap":
                with self.server.workspace_lock:
                    config = json.loads(project.config_path.read_text(encoding="utf-8"))
                    document = load_workspace(project.review_path, config, rule_keys=self.server.rule_keys)
                    revision = project.revision(config)
                self._send_json(
                    {
                        "corpus": list_images(project.corpus_root),
                        "templates": list_images(project.template_root),
                        "nodes": editor_nodes(document),
                        "version": document["version"],
                        "production_conditions": list(config.get("condition_nodes", {})),
                        "revision": revision,
                        "template_scales": document["config"].get("template_scales", [1.0]),
                    }
                )
                return

            if path == "/api/export":
                with self.server.workspace_lock:
                    config = json.loads(project.config_path.read_text(encoding="utf-8"))
                    document = load_workspace(project.review_path, config, rule_keys=self.server.rule_keys)
                    payload = self._export_document(project, document)
                self._send_json({"document": payload, "count": len(payload["automation_nodes"])})
                return

            if path.startswith("/screenshots/"):
                relative = path.removeprefix("/screenshots/")
                self._send_file(resolve_under(project.corpus_root, relative))
                return

            if path.startswith("/templates/"):
                relative = path.removeprefix("/templates/")
                self._send_file(resolve_under(project.template_root, relative))
                return

            if path == "/":
                self._send_file(UI_DIR / "index.html")
                return

            if path in ("/index.html", "/app.js", "/styles.css"):
                self._send_file(resolve_under(UI_DIR, path.lstrip("/")))
                return
            self._send_json({"error": "Not found"}, status=404)
        except ProjectError as exc:
            self._send_json({"error": str(exc)}, status=exc.status)
        except ValueError as exc:
            self._send_json({"error": str(exc)}, status=400)
        except FileNotFoundError:
            self.send_error(404)
        except Exception as exc:
            self._send_json({"error": str(exc)}, status=500)

    def do_POST(self) -> None:
        parsed = urllib.parse.urlparse(self.path)
        path = urllib.parse.unquote(parsed.path)
        try:
            if path == "/api/projects":
                data = self._read_json()
                with self.server.workspace_lock:
                    project = self.server.projects.create(data.get("name"))
                self._send_json({"project": project.summary()}, status=201)
                return
            if path.startswith(("/api/", "/screenshots/", "/templates/")):
                project = self._request_project(parsed.query)

            if path == "/api/upload":
                query = urllib.parse.parse_qs(parsed.query)
                kind = query.get("kind", [""])[0]
                filename = query.get("name", ["image.png"])[0]
                length = int(self.headers.get("Content-Length", "0"))
                if length <= 0 or length > MAX_UPLOAD_BYTES:
                    raise ValueError("Uploaded image must be between 1 byte and 12 MB")
                if kind == "template":
                    root = project.template_root
                elif kind == "screenshot":
                    root = project.corpus_root
                else:
                    raise ValueError("Upload kind must be template or screenshot")
                body = self.rfile.read(length)
                with self.server.workspace_lock:
                    project.check_paths()
                    item = save_upload(root, filename, body)
                self._send_json(item)
                return

            if path == "/api/conditions/test":
                data = self._read_json()
                node = data.get("node")
                screenshots = data.get("screenshots")
                if not isinstance(node, dict) or not isinstance(screenshots, list):
                    raise ValueError("node and screenshots are required")
                threshold = float(node.get("threshold", 0.8))
                if not 0.0 <= threshold <= 1.0:
                    raise ValueError("Threshold must be between 0 and 1")
                scales = validate_scales(node.get("scales", [1.0]))
                roi = validate_roi(node.get("roi"))
                template = resolve_under(project.template_root, str(node["template"]))
                results = []
                for screenshot_name in screenshots:
                    screenshot = resolve_under(project.corpus_root, str(screenshot_name))
                    result = match_image(
                        screenshot,
                        template,
                        threshold,
                        bool(node.get("grayscale", False)),
                        scales,
                        roi,
                    )
                    results.append({"screenshot": screenshot_name, **result})
                self._send_json({"results": results})
                return

            if path == "/api/match":
                data = self._read_json()
                screenshot = resolve_under(project.corpus_root, str(data["screenshot"]))
                template = resolve_under(project.template_root, str(data["template"]))
                threshold = float(data.get("threshold", 0.8))
                if not 0.0 <= threshold <= 1.0:
                    raise ValueError("Threshold must be between 0 and 1")
                scales = validate_scales(data.get("scales", [1.0]))
                roi = validate_roi(data.get("roi"))
                result = match_image(
                    screenshot,
                    template,
                    threshold,
                    bool(data.get("grayscale", False)),
                    scales,
                    roi,
                )
                self._send_json(result)
                return

            if path == "/api/workspace/validate":
                data = self._read_json()
                with self.server.workspace_lock:
                    config = json.loads(project.config_path.read_text(encoding="utf-8"))
                    if data.get("revision") != project.revision(config):
                        self._send_json({"error": "工作区或生产配置已变化，请刷新后重新校验"}, status=409)
                        return
                    document = load_workspace(project.review_path, config, rule_keys=self.server.rule_keys)
                    updated = update_workspace(
                        document,
                        data.get("nodes"),
                        production_conditions=set(config.get("condition_nodes", {})),
                        rule_keys=self.server.rule_keys,
                    )
                    self._export_document(project, updated)
                self._send_json({"ok": True, "version": updated["version"]})
                return

            if path == "/api/workspace":
                data = self._read_json()
                with self.server.workspace_lock:
                    config = json.loads(project.config_path.read_text(encoding="utf-8"))
                    if data.get("revision") != project.revision(config):
                        self._send_json({"error": "工作区或生产配置已变化，请刷新后重新编辑"}, status=409)
                        return
                    document = load_workspace(project.review_path, config, rule_keys=self.server.rule_keys)
                    updated = update_workspace(
                        document,
                        data.get("nodes"),
                        production_conditions=set(config.get("condition_nodes", {})),
                        rule_keys=self.server.rule_keys,
                    )
                    project.check_paths()
                    save_workspace(
                        project.review_path,
                        updated,
                        source_config=config,
                        rule_keys=self.server.rule_keys,
                    )
                    revision = project.revision(config)
                self._send_json({"ok": True, "nodes": editor_nodes(updated), "revision": revision})
                return

            if path == "/api/assets/delete":
                data = self._read_json()
                kind = str(data.get("kind", ""))
                relative = str(data.get("path", ""))
                if kind not in ("template", "screenshot"):
                    raise ValueError("Asset kind must be template or screenshot")
                root = project.template_root if kind == "template" else project.corpus_root
                target = resolve_under(root, relative)
                with self.server.workspace_lock:
                    if not target.is_file():
                        raise ValueError("Asset does not exist")
                    config = json.loads(project.config_path.read_text(encoding="utf-8"))
                    document = load_workspace(project.review_path, config, rule_keys=self.server.rule_keys)
                    references = asset_references(config, document)[kind]
                    history = resolve_under(project.review_path.parent, ".history")
                    for snapshot in history.glob("*.json"):
                        snapshot = resolve_under(history, snapshot.name)
                        references.update(asset_references({}, json.loads(snapshot.read_text(encoding="utf-8")))[kind])
                    if any(resolve_under(root, reference) == target for reference in references):
                        raise ValueError("Asset is referenced by production, draft, or a saved snapshot")
                    target.unlink()
                self._send_json({"ok": True})
                return

            self._send_json({"error": "Not found"}, status=404)
        except ProjectError as exc:
            self._send_json({"error": str(exc)}, status=exc.status)
        except (KeyError, TypeError, json.JSONDecodeError) as exc:
            self._send_json({"error": str(exc)}, status=400)
        except ValueError as exc:
            self._send_json({"error": str(exc)}, status=400)
        except Exception as exc:
            self._send_json({"error": str(exc)}, status=500)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Offline template matching web lab")
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--corpus", type=Path, required=True, help="Screenshot corpus directory")
    parser.add_argument("--templates", type=Path, required=True, help="Template image directory")
    parser.add_argument("--review-file", type=Path, required=True, help="Draft workspace JSON")
    parser.add_argument("--config", type=Path, required=True, help="Production node contract JSON")
    parser.add_argument("--projects-dir", type=Path, default=BASE_DIR / "projects")
    parser.add_argument("--plugin", help="Game plugin module path or .py file exposing PLUGIN")
    args = parser.parse_args(argv)

    server = LabServer(
        ("127.0.0.1", args.port),
        corpus_root=args.corpus,
        template_root=args.templates,
        review_path=args.review_file,
        config_path=args.config,
        projects_root=args.projects_dir,
        plugin=load_plugin(args.plugin),
    )
    print(f"[WEB LAB] http://127.0.0.1:{args.port}")
    print("[WEB LAB] Local offline matching only; no CDP input is sent.")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
