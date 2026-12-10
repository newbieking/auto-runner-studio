"""Local-only web workbench for screenshot template matching experiments."""

from __future__ import annotations

import argparse
import json
import mimetypes
import sys
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import RLock
from typing import Any
from uuid import uuid4

import cv2
import numpy as np

from studio.lab.projects import LabProject, LabProjects, ProjectError, resolve_under
from studio.lab.store import (
    asset_references,
    editor_nodes,
    export_config,
    load_workspace,
    save_workspace,
    update_workspace,
)
from studio.input_types import descriptors as input_descriptors
from studio.node_types import EvalContext, Evaluation, FileTemplateSource, descriptors, node_type
from studio.platforms import platform_descriptors
from studio.plugin import GamePlugin, load_plugin
from studio.schema import integer
from studio.vision import match_template_array

BASE_DIR = Path(__file__).resolve().parent
REPO_ROOT = BASE_DIR.parents[1]
UI_DIR = BASE_DIR / "ui"
DEFAULT_DATA_DIR = REPO_ROOT / "data" / "lab"
IMAGE_EXTENSIONS = {".png", ".jpg", ".jpeg", ".webp"}
MAX_UPLOAD_BYTES = 12_000_000
URL_FILTER_PLACEHOLDER = "REPLACE_WITH_UNIQUE_URL_PART"


def _powershell_quote(value: str) -> str:
    return "'" + str(value).replace("'", "''") + "'"


def autorunner_command(
    project: LabProject,
    *,
    plugin_spec: str | None = None,
    url_contains: str | None = None,
) -> str:
    parts = [
        "cd", _powershell_quote(str(REPO_ROOT)), ";",
        "uv run auto-runner",
        "--config", _powershell_quote(str(project.review_path)),
        "--templates", _powershell_quote(str(project.template_root)),
    ]
    if plugin_spec:
        parts.extend(["--plugin", _powershell_quote(plugin_spec)])
    parts.extend([
        "--live",
        "--port", "9222",
        "--url-contains", _powershell_quote(url_contains or URL_FILTER_PLACEHOLDER),
        "--max-steps", "20",
    ])
    return " ".join(parts)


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

    hit = match_template_array(
        screenshot,
        template,
        roi=roi,
        scales=tuple(float(scale) for scale in scales),
        grayscale=grayscale,
    )
    if hit is None:
        raise ValueError("Template is larger than the search area at every requested scale")

    return {
        "score": hit.score,
        "scale": hit.scale,
        "x": hit.x,
        "y": hit.y,
        "width": hit.width,
        "height": hit.height,
        "center_x": hit.x + hit.width // 2,
        "center_y": hit.y + hit.height // 2,
        "image_width": int(screenshot.shape[1]),
        "image_height": int(screenshot.shape[0]),
        "matched": hit.score >= threshold,
    }


def evaluate_condition(
    project: LabProject,
    node: dict[str, Any],
    screenshot_path: Path,
) -> tuple[Evaluation, int, int]:
    kind = str(node.get("type", "template_match"))
    descriptor = node_type(kind)
    if descriptor is None:
        raise ValueError(f"Unsupported condition type: {kind}")
    condition = descriptor.normalize(node)
    for spec in descriptor.fields:
        if spec.kind == "asset" and spec.key in condition:
            if not condition[spec.key]:
                raise ValueError(f"Missing asset: {spec.key}")
            if not resolve_under(project.template_root, condition[spec.key]).is_file():
                raise ValueError(f"Missing asset: {condition[spec.key]}")
    image = cv2.imread(str(screenshot_path), cv2.IMREAD_COLOR)
    if image is None:
        raise ValueError("Unable to decode screenshot")
    evaluation = descriptor.evaluate(
        EvalContext(
            image=image,
            condition=condition,
            templates=FileTemplateSource(project.template_root),
        )
    )
    return evaluation, int(image.shape[1]), int(image.shape[0])


def evaluation_payload(evaluation: Evaluation, width: int, height: int) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "matched": evaluation.matched,
        "overlays": [overlay.as_dict() for overlay in evaluation.overlays],
        "image_width": width,
        "image_height": height,
    }
    if evaluation.score is not None:
        payload["score"] = evaluation.score
    return payload


class LabServer(ThreadingHTTPServer):
    def __init__(
        self,
        address: tuple[str, int],
        *,
        data_root: Path | None = None,
        plugin: GamePlugin | None = None,
        plugin_spec: str | None = None,
    ) -> None:
        super().__init__(address, LabHandler)
        self.plugin = plugin
        self.plugin_spec = plugin_spec
        self.rule_keys = plugin.config_rule_keys() if plugin is not None else ()
        self.projects = LabProjects(
            data_root if data_root is not None else DEFAULT_DATA_DIR,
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
                template = condition.get("template")
                if not isinstance(template, str) or not template:
                    raise ValueError("Missing template")
                if not resolve_under(project.template_root, template).is_file():
                    raise ValueError(f"Missing template: {template}")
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
            if path == "/api/node-types":
                self._send_json({"types": descriptors()})
                return
            if path == "/api/input-types":
                self._send_json({
                    "platforms": platform_descriptors(),
                    "types": input_descriptors(),
                })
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
                        "platform": document["platform"],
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

            if path == "/api/run-command":
                with self.server.workspace_lock:
                    config = json.loads(project.config_path.read_text(encoding="utf-8"))
                    document = load_workspace(project.review_path, config, rule_keys=self.server.rule_keys)
                    self._export_document(project, document)
                default_url = None
                if self.server.plugin is not None:
                    default_url = (self.server.plugin.default_url_contains() or "").strip() or None
                self._send_json({
                    "command": autorunner_command(
                        project,
                        plugin_spec=self.server.plugin_spec,
                        url_contains=default_url,
                    ),
                    "placeholder": default_url is None,
                })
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

            if path in ("/index.html", "/styles.css") or (path.startswith("/js/") and path.endswith(".js")):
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

            if path == "/api/templates/crop":
                data = self._read_json()
                screenshot = resolve_under(project.corpus_root, str(data.get("screenshot", "")))
                try:
                    x, y, width, height = (
                        integer(data.get(key)) for key in ("x", "y", "width", "height")
                    )
                except (TypeError, ValueError) as exc:
                    raise ValueError("Crop x, y, width and height must be integers") from exc
                image = cv2.imread(str(screenshot), cv2.IMREAD_COLOR)
                if image is None:
                    raise ValueError("Unable to decode screenshot")
                image_height, image_width = image.shape[:2]
                if (
                    x < 0
                    or y < 0
                    or width < 4
                    or height < 4
                    or x + width > image_width
                    or y + height > image_height
                ):
                    raise ValueError("Crop rectangle must stay inside the screenshot and be at least 4x4")
                ok, encoded = cv2.imencode(".png", image[y:y + height, x:x + width])
                if not ok:
                    raise ValueError("Unable to encode cropped template")
                with self.server.workspace_lock:
                    project.check_paths()
                    item = save_upload(
                        project.template_root,
                        f"crop_{screenshot.stem}.png",
                        encoded.tobytes(),
                    )
                self._send_json(item, status=201)
                return

            if path == "/api/conditions/test":
                data = self._read_json()
                node = data.get("node")
                screenshots = data.get("screenshots")
                if not isinstance(node, dict) or not isinstance(screenshots, list):
                    raise ValueError("node and screenshots are required")
                results = []
                for screenshot_name in screenshots:
                    screenshot = resolve_under(project.corpus_root, str(screenshot_name))
                    evaluation, width, height = evaluate_condition(project, node, screenshot)
                    results.append({
                        "screenshot": screenshot_name,
                        **evaluation_payload(evaluation, width, height),
                    })
                self._send_json({"results": results})
                return

            if path == "/api/match":
                data = self._read_json()
                screenshot = resolve_under(project.corpus_root, str(data["screenshot"]))
                node = {key: value for key, value in data.items() if key != "screenshot"}
                evaluation, width, height = evaluate_condition(project, node, screenshot)
                self._send_json(evaluation_payload(evaluation, width, height))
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
    parser.add_argument("--port", type=int, default=8765, help="Local HTTP port (default: 8765)")
    parser.add_argument(
        "--data-dir",
        type=Path,
        default=DEFAULT_DATA_DIR,
        help="Project data root; each project lives in its own subdirectory "
        "(default: <repo>/data/lab)",
    )
    parser.add_argument("--plugin", help="Game plugin module path or .py file exposing PLUGIN")
    args = parser.parse_args(argv)

    if not 1 <= args.port <= 65535:
        parser.error("--port must be between 1 and 65535")

    try:
        plugin = load_plugin(args.plugin)
    except (ImportError, OSError, ValueError, SyntaxError) as exc:
        parser.error(f"--plugin could not be loaded: {exc}")

    plugin_spec = args.plugin
    if plugin_spec is not None:
        candidate = Path(plugin_spec)
        if candidate.is_file():
            plugin_spec = str(candidate.resolve())

    try:
        server = LabServer(
            ("127.0.0.1", args.port),
            data_root=args.data_dir,
            plugin=plugin,
            plugin_spec=plugin_spec,
        )
    except OSError as exc:
        print(f"[WEB LAB] Cannot listen on 127.0.0.1:{args.port}: {exc}", file=sys.stderr)
        return 1
    print(f"[WEB LAB] http://127.0.0.1:{server.server_address[1]}")
    print(f"[WEB LAB] Project data: {args.data_dir.resolve()}")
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
