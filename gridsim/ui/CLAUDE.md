# gridsim/ui/

Local web UI for editing a project file and viewing solve results (Design.md section 9:
UI rules, chunks 9a and 9b).

Lives here: the FastAPI app and plain HTML/JS/CSS in `static/` (shipped as package data via
pyproject.toml). Does not live here: solver, validation, or storage logic; those stay in the
core package.

| File | Role |
| --- | --- |
| `server.py` | `create_app(db_path)`: the API routes below, then `static/` mounted at `/` |
| `__main__.py` | `python -m gridsim.ui <project.db> [--port 8000]`: uvicorn on 127.0.0.1 |
| `static/index.html` | Page skeleton: header (Save, status), `#messages`, `#settings`, `#tables`, `#results` |
| `static/app.js` | All page logic: render from `/api/schema` + `/api/project`, edit in memory, save |
| `static/style.css` | Minimal styling; error and warning colors |

API (the server reads the file on every GET and writes it on every successful PUT):

| Route | Returns |
| --- | --- |
| `GET /api/project` | `{project, issues}`: `project` is `Project.model_dump()`, `issues` from `validate` |
| `PUT /api/project` | Body is the full project. Bad values: 422 `{detail: [{loc, msg}]}`, file unchanged; `loc` is relative to the project (`["buses", 1, "nominal_kv"]`, or `["transformers", 0]` for object-level checks, `[]` for the settings). Otherwise saved, even with validation errors: `{issues}` |
| `GET /api/schema` | `Project.model_json_schema()`: the page takes columns, field types, and new-row defaults from it |

`create_app` creates a missing file as an empty `Project(name=<file stem>)` and refuses an
unreadable one at startup (`ProjectFileError`).

`app.js` notes:
- Every edit goes through `edit()` / `markDirty()`, which sets `dirty` and empties `#results`.
- Issues from the last load or successful save stay shown (list plus row badges by `element`)
  until the next successful save; 422 errors replace each other on every save attempt.
- Units come from field-name suffixes (`UNIT_SUFFIXES`, `OTHER_UNITS`); `x` and `y` are hidden
  but kept.

Rules:
- FastAPI + uvicorn serving plain HTML, JavaScript, and CSS: no framework, no build step.
- Import only the public API from `gridsim.api`.
- Bind to 127.0.0.1, no authentication. Launch with `python -m gridsim.ui <project.db>`.
- Never let calculated values be edited; show units on every number and column header.
- Show a non-converged result as unreliable.
