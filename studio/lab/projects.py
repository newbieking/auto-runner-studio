"""Project discovery and bounded, request-local paths for the offline lab."""

from __future__ import annotations

from dataclasses import dataclass
import hashlib
import json
from pathlib import Path
from typing import Any, Iterable
from uuid import UUID, uuid4

from studio.contract import migrate_config
from studio.lab.store import workspace_revision


class ProjectError(ValueError):
    def __init__(self, message: str, status: int = 400) -> None:
        super().__init__(message)
        self.status = status


def resolve_under(root: Path, relative: str) -> Path:
    root = root.resolve()
    candidate = (root / relative).resolve()
    if candidate != root and root not in candidate.parents:
        raise ValueError("Path escapes the allowed directory")
    return candidate


def project_name(value: Any) -> str:
    if not isinstance(value, str) or not value.strip() or len(value.strip()) > 80:
        raise ProjectError("Project name must contain 1 to 80 characters")
    return value.strip()


def project_id(value: str) -> str:
    try:
        if str(UUID(value)) == value:
            return value
    except (ValueError, AttributeError):
        pass
    raise ProjectError("Invalid project ID; use a canonical UUID or legacy")


@dataclass(frozen=True)
class LabProject:
    id: str
    name: str
    legacy: bool
    corpus_root: Path
    template_root: Path
    review_path: Path
    config_path: Path

    def summary(self) -> dict[str, Any]:
        return {"id": self.id, "name": self.name, "legacy": self.legacy}

    def check_paths(self) -> None:
        # Fixed storage entries may not alias another project (including junctions).
        for path in (self.corpus_root, self.template_root, self.review_path, self.config_path):
            if path.resolve() != path:
                raise ProjectError("Project storage paths must not be symlink aliases")
        resolve_under(self.review_path.parent, ".history")

    def revision(self, config: dict[str, Any]) -> str:
        revision = workspace_revision(self.review_path, config)
        return hashlib.sha256(f"{self.id}:{revision}".encode("utf-8")).hexdigest()


class LabProjects:
    """Call discovery/creation under the server's workspace lock."""

    def __init__(self, root: Path, legacy: LabProject, *, rule_keys: Iterable[str] = ()) -> None:
        self.root = root.resolve()
        self.legacy = legacy
        self.rule_keys = tuple(rule_keys)

    def _directory(self, identity: str) -> Path:
        project_id(identity)
        directory = self.root / identity
        # Containment alone would allow a symlink to a sibling project.
        if self.root.resolve() != self.root or directory.resolve() != directory:
            raise ProjectError("Project directory must not be a symlink alias")
        return directory

    def get(self, identity: str) -> LabProject:
        if identity == "legacy":
            if not self.legacy.config_path.exists():
                raise ProjectError("Unknown project", 404)
            self.legacy.check_paths()
            return self.legacy
        directory = self._directory(identity)
        metadata = directory / "project.json"
        if metadata.resolve() != metadata:
            raise ProjectError("Project metadata must not be a symlink alias")
        if not metadata.is_file():
            raise ProjectError("Unknown project", 404)
        data = json.loads(metadata.read_text(encoding="utf-8"))
        if not isinstance(data, dict) or data.get("id") != identity or data.get("legacy") is not False:
            raise ProjectError("Invalid project metadata")
        project = LabProject(identity, project_name(data.get("name")), False,
                             directory / "screenshots", directory / "templates",
                             directory / "workspace.json", directory / "config.json")
        project.check_paths()
        if not (project.config_path.is_file() and project.review_path.is_file()
                and project.corpus_root.is_dir() and project.template_root.is_dir()):
            raise ProjectError("Incomplete project storage", 404)
        return project

    def list(self) -> list[dict[str, Any]]:
        projects = []
        if self.legacy.config_path.exists():
            projects.append(self.get("legacy").summary())
        if self.root.resolve() != self.root:
            raise ProjectError("Projects directory must not be a symlink alias")
        if self.root.is_dir():
            for directory in sorted(self.root.iterdir()):
                try:
                    project_id(directory.name)
                    projects.append(self.get(directory.name).summary())
                except (ValueError, OSError):
                    # Unpublished, damaged, or unsafe entries are not projects.
                    continue
        return projects

    def create(self, name: Any) -> LabProject:
        name = project_name(name)
        if any(item["name"].casefold() == name.casefold() for item in self.list()):
            raise ProjectError("A project with this name already exists", 409)
        identity = str(uuid4())
        directory = self._directory(identity)
        self.root.mkdir(parents=True, exist_ok=True)
        directory.mkdir()
        (directory / "templates").mkdir()
        (directory / "screenshots").mkdir()
        (directory / "config.json").write_text("{}\n", encoding="utf-8")
        workspace = json.dumps(
            migrate_config({}, rule_keys=self.rule_keys), ensure_ascii=False, indent=2
        ) + "\n"
        (directory / "workspace.json").write_text(workspace, encoding="utf-8")
        project = LabProject(identity, name, False, directory / "screenshots",
                             directory / "templates", directory / "workspace.json",
                             directory / "config.json")
        # Publish only after every storage entry has been written successfully.
        temporary = directory / ".project.json.tmp"
        temporary.write_text(json.dumps(project.summary(), ensure_ascii=False) + "\n", encoding="utf-8")
        temporary.replace(directory / "project.json")
        return project
