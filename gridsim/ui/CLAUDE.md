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
| `static/index.html` | Page skeleton: header (Save, Solve, status), `#messages`, `#settings`, `#tables`, `#results` |
| `static/app.js` | All page logic: render from `/api/schema` + `/api/project`, edit in memory, save, solve, show results |
| `static/style.css` | Minimal styling; error and warning colors; results background, NOT CONVERGED banner, unreliable hatching |

API (the server reads the file on every GET and POST and writes it on every successful PUT):

| Route | Returns |
| --- | --- |
| `GET /api/project` | `{project, issues}`: `project` is `Project.model_dump()`, `issues` from `validate` |
| `PUT /api/project` | Body is the full project. Bad values: 422 `{detail: [{loc, msg}]}`, file unchanged; `loc` is relative to the project (`["buses", 1, "nominal_kv"]`, or `["transformers", 0]` for object-level checks, `[]` for the settings). Otherwise saved, even with validation errors: `{issues}` |
| `GET /api/schema` | `Project.model_json_schema()`: the page takes columns, field types, and new-row defaults from it |
| `POST /api/solve` | Solves the saved file (never unsaved page state). Validation errors: `{issues, result: null}` with all of validate's issues. Otherwise `{issues: result.issues, result: Result.model_dump()}`, also when not converged. Always 200 |

`create_app` creates a missing file as an empty `Project(name=<file stem>)` and refuses an
unreadable one at startup (`ProjectFileError`).

`app.js` notes:
- Every edit goes through `edit()` / `markDirty()`, which sets `dirty` and empties `#results`.
- Issues from the last load, successful save, or solve stay shown (list plus row badges by
  `element`) until the next one; 422 errors replace each other on every save attempt.
- Units come from field-name suffixes (`UNIT_SUFFIXES`, `OTHER_UNITS`); `x` and `y` are hidden
  but kept. Result columns use the same rule, with result field names as headers.
- Solve: if `dirty`, save first and stop if the save fails (422 or otherwise); a result that
  arrives after an edit is dropped. Solve issues replace `issues` and go through `render()`.
- `renderResults()` fills `#results` with text only, never inputs: "Calculated (read-only)",
  the convergence line, then bus, branch, generator, totals, violations, and unchecked tables.
  Rows whose id has a violation are highlighted. Not converged: a red banner (convergence line
  plus solver messages) comes first, tables are hatched and tagged "unreliable", and the
  totals are hidden. A blocked solve leaves `#results` empty.
- Result rounding is shared with the CLI so both show the same digits: `DECIMALS` by unit
  (pu 4, kV 3, deg 2, MW and MVAr 3, A 1, % 1, as Python's `f"{x:.Nf}"`), and the max
  mismatch as Python's `f"{x:.2e}"` (`fmtMismatch`).

Rules:
- FastAPI + uvicorn serving plain HTML, JavaScript, and CSS: no framework, no build step.
- Import only the public API from `gridsim.api`.
- Bind to 127.0.0.1, no authentication. Launch with `python -m gridsim.ui <project.db>`.
- Never let calculated values be edited; show units on every number and column header.
- Show a non-converged result as unreliable.
