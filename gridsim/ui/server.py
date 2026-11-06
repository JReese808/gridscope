"""FastAPI app: read, validate, save, and solve one project file, and serve the page."""

from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import ValidationError

from gridsim.api import Project, ProjectInvalidError, load_project, save_project, solve, validate

STATIC_DIR = Path(__file__).parent / "static"


def create_app(db_path: str | Path) -> FastAPI:
    """App editing the project at `db_path`; a missing file is created as an empty project."""
    db_path = Path(db_path)
    if db_path.exists():
        load_project(db_path)  # fail at startup, not on the first request, if it is unreadable
    else:
        save_project(Project(name=db_path.stem), db_path)

    app = FastAPI(title="gridsim editor")

    @app.get("/api/schema")
    def get_schema():
        """Project JSON schema: the page reads field order, types, and defaults from it."""
        return Project.model_json_schema()

    @app.get("/api/project")
    def get_project():
        project = load_project(db_path)
        return {"project": project.model_dump(), "issues": _issues(project)}

    @app.put("/api/project")
    async def put_project(request: Request):
        """Save the full project. Validation errors do not block saving; bad values do."""
        try:
            project = Project.model_validate_json(await request.body())
        except ValidationError as exc:
            # loc is relative to the project, e.g. ["buses", 1, "nominal_kv"] or ["transformers", 0]
            errors = [{"loc": list(e["loc"]), "msg": e["msg"]} for e in exc.errors()]
            return JSONResponse({"detail": errors}, status_code=422)
        save_project(project, db_path)
        return {"issues": _issues(project)}

    @app.post("/api/solve")
    def post_solve():
        """Solve the saved project. Validation errors block the solve: result is null."""
        try:
            result = solve(load_project(db_path))
        except ProjectInvalidError as exc:
            return {"issues": [issue.model_dump() for issue in exc.issues], "result": None}
        return {"issues": [issue.model_dump() for issue in result.issues],
                "result": result.model_dump()}

    # Mounted last so the /api routes above take precedence.
    app.mount("/", StaticFiles(directory=STATIC_DIR, html=True), name="static")
    return app


def _issues(project: Project) -> list[dict]:
    return [issue.model_dump() for issue in validate(project)]
