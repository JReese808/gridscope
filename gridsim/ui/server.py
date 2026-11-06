"""FastAPI app: list, create, read, validate, save, and solve the projects in one folder."""

from datetime import datetime
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ValidationError

from gridsim.api import (
    Project,
    ProjectFileError,
    ProjectInvalidError,
    load_project,
    save_project,
    solve,
    validate,
)

STATIC_DIR = Path(__file__).parent / "static"


class NewProject(BaseModel):
    name: str


def create_app(projects_dir: str | Path) -> FastAPI:
    """App serving the project files (`<name>.db`) in `projects_dir`."""
    projects_dir = Path(projects_dir)

    def project_path(name: str) -> Path:
        """The file for a project name: a plain file stem, so always directly in the folder."""
        if not name or "/" in name or "\\" in name or name.startswith("."):
            raise HTTPException(400, f"Invalid project name {name!r}: use a plain file name, "
                                     "without / or \\, not starting with '.'")
        return projects_dir / f"{name}.db"

    def existing_path(name: str) -> Path:
        path = project_path(name)
        if not path.is_file():
            raise HTTPException(404, f"Project {name!r} not found in {projects_dir}")
        return path

    def load(name: str) -> Project:
        try:
            return load_project(existing_path(name))
        except (ProjectFileError, ValidationError) as exc:
            raise HTTPException(400, str(exc)) from exc

    app = FastAPI(title="gridsim")

    @app.get("/api/schema")
    def get_schema():
        """Project JSON schema: the page reads field order, types, and defaults from it."""
        return Project.model_json_schema()

    @app.get("/api/projects")
    def list_projects():
        """Project files in the folder, newest first. The files are not opened."""
        files = [p for p in projects_dir.glob("*.db")
                 if p.is_file() and not p.name.startswith(".")]
        files.sort(key=lambda p: p.stat().st_mtime, reverse=True)
        return {"projects": [
            {"name": p.stem,
             "modified": datetime.fromtimestamp(p.stat().st_mtime).isoformat(timespec="seconds")}
            for p in files
        ]}

    @app.post("/api/projects", status_code=201)
    def create_project(body: NewProject):
        path = project_path(body.name)
        if path.exists():
            raise HTTPException(409, f"Project {body.name!r} already exists")
        save_project(Project(name=body.name), path)
        return {"name": body.name}

    @app.get("/api/projects/{name}")
    def get_project(name: str):
        project = load(name)
        return {"project": project.model_dump(), "issues": _issues(project)}

    @app.put("/api/projects/{name}")
    async def put_project(name: str, request: Request):
        """Save the full project. Validation errors do not block saving; bad values do."""
        path = existing_path(name)
        try:
            project = Project.model_validate_json(await request.body())
        except ValidationError as exc:
            # loc is relative to the project, e.g. ["buses", 1, "nominal_kv"] or ["transformers", 0]
            errors = [{"loc": list(e["loc"]), "msg": e["msg"]} for e in exc.errors()]
            return JSONResponse({"detail": errors}, status_code=422)
        save_project(project, path)
        return {"issues": _issues(project)}

    @app.post("/api/projects/{name}/solve")
    def post_solve(name: str):
        """Solve the saved project. Validation errors block the solve: result is null."""
        try:
            result = solve(load(name))
        except ProjectInvalidError as exc:
            return {"issues": [issue.model_dump() for issue in exc.issues], "result": None}
        return {"issues": [issue.model_dump() for issue in result.issues],
                "result": result.model_dump()}

    # Mounted last so the /api routes above take precedence.
    app.mount("/", StaticFiles(directory=STATIC_DIR, html=True), name="static")
    return app


def _issues(project: Project) -> list[dict]:
    return [issue.model_dump() for issue in validate(project)]
