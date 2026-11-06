# gridsim/ui/

Local web UI: a start page for the project files in one folder, and a one-line diagram editor
that edits a project and shows solve results (Design.md section 9 UI rules, section 10 Phase 1.5).

Lives here: the FastAPI app and plain HTML/JS/CSS in `static/` (shipped as package data via
pyproject.toml). Does not live here: solver, validation, or storage logic; those stay in the
core package.

| File | Role |
| --- | --- |
| `server.py` | `create_app(projects_dir)`: the API routes below, then `static/` mounted at `/` |
| `__main__.py` | `serve(projects_dir, port)`: prints the URL and runs uvicorn on 127.0.0.1. `gridsim ui [--dir DIR] [--port 8000]` (in `cli.py`) calls it; `python -m gridsim.ui` runs that same command |
| `static/index.html`, `static/start.js` | Start page: lists the projects (links to the editor) and creates new ones |
| `static/editor.html` | Editor skeleton: header (Projects link, name, Save, Solve, status), `#palette`, `#canvas` (SVG), `#panel`, then `#messages`, `#settings`, `#results` |
| `static/diagram.js` | The canvas: drawing, palette drop, drag, bus merge, delete, disconnect, selection, issue outlines, result labels. Loaded first; shares `app.js`'s globals |
| `static/app.js` | Project state, property panel, settings, issues list, save, solve, results tables |
| `static/style.css` | Minimal styling: one colour per shape type; error and warning colours; results background, NOT CONVERGED banner, unreliable hatching |

API (the server reads the file on every GET and POST and writes it on every successful PUT).
A project `{name}` is a file stem in the folder: non-empty, no `/` or `\`, not starting with
`.`; otherwise 400 `{detail}`. A missing file is 404 `{detail}`.

| Route | Returns |
| --- | --- |
| `GET /api/projects` | `{projects: [{name, modified}]}`: every `*.db` in the folder, newest first; files are not opened |
| `POST /api/projects` | Body `{name}`. Creates an empty `Project(name=name)`: 201 `{name}`; 409 if the file exists |
| `GET /api/projects/{name}` | `{project, issues}`: `project` is `Project.model_dump()`, `issues` from `validate`. Unreadable file (`ProjectFileError` or bad stored values): 400 `{detail}` |
| `PUT /api/projects/{name}` | Body is the full project. Bad values: 422 `{detail: [{loc, msg}]}`, file unchanged; `loc` is relative to the project (`["buses", 1, "nominal_kv"]`, or `["transformers", 0]` for object-level checks, `[]` for the settings). Otherwise saved, even with validation errors: `{issues}` |
| `POST /api/projects/{name}/solve` | Solves the saved file (never unsaved page state). Validation errors: `{issues, result: null}` with all of validate's issues. Otherwise `{issues: result.issues, result: Result.model_dump()}`, also when not converged. 200, or 400/404 as for GET |
| `GET /api/schema` | `Project.model_json_schema()`: the page takes field order, types, and new-item defaults from it |

Diagram notes (`diagram.js`, Design.md 10.6 and 10.7):
- Positions live only in `bus.x`/`bus.y` (canvas px). Generators are drawn above their bus,
  loads below, transformers at the midpoint of their two buses, lines from bus to bus. Buses
  with no position are placed on a grid on load (not an edit).
- `TERMINALS` maps each component list to its bus-reference fields. Every canvas action keeps
  each terminal on an existing bus: a drop creates one bus per terminal; a bus dot released on
  another dot merges them (`mergeBuses`, refused if a branch would short to itself); Delete
  removes buses left with nothing attached; Disconnect gives a terminal a new bus.
- Shapes are `<g class="<kind>" data-id="<id>">`. Classes: `out` (out of service), `selected`,
  `has-error` / `has-warning` (issues or a 422 on the object), `violation` (last solve).
- A press that moves under 3 px is a click (`select`). Move listeners sit on `window`, so no
  pointer capture is needed.

`app.js` notes:
- Every edit goes through `edit()` / `markDirty()`, which sets `dirty`, clears `lastResult`
  and `#results`, and redraws the canvas. Moving a bus is an edit. Leaving the page while
  `dirty` triggers the browser's `beforeunload` prompt.
- `render()` redraws messages, settings, the panel, and the canvas. The panel is rebuilt only
  on `render()` and `select()`, never per keystroke, so inputs keep focus while typing.
- Panel fields come from the schema; bus references and `x`/`y` are never fields. Each
  terminal gets a section editing its bus's `name`, `nominal_kv`, `is_slack`. A bus id edit
  applies on `change` and renames every reference (`renameBus`); an empty or taken id is
  refused.
- Issues from the last load, successful save, or solve stay shown (list, canvas outlines, and
  the selected item's panel) until the next one; 422 errors replace each other on every save
  attempt. Clicking an issue or a 422 entry selects its shape.
- Units come from field-name suffixes (`UNIT_SUFFIXES`, `OTHER_UNITS`). Result columns use
  the same rule, with result field names as headers.
- Solve: if `dirty`, save first and stop if the save fails (422 or otherwise); a result that
  arrives after an edit is dropped. Solve issues replace `issues` and go through `render()`.
- Results: the canvas shows each bus's pu and kV and each rated branch's loading %, in their
  own colour, with violations red; not converged, the labels are grey and italic and nothing
  is red. `renderResults()` fills `#results` with text only, never inputs: "Calculated
  (read-only)", the convergence line, then bus, branch, generator, totals, violations, and
  unchecked tables. Not converged: a red banner first, tables hatched and tagged
  "unreliable", totals hidden. A blocked solve leaves both empty.
- Result rounding is shared with the CLI so both show the same digits: `DECIMALS` by unit
  (pu 4, kV 3, deg 2, MW and MVAr 3, A 1, % 1, as Python's `f"{x:.Nf}"`), and the max
  mismatch as Python's `f"{x:.2e}"` (`fmtMismatch`).

Rules:
- FastAPI + uvicorn serving plain HTML, JavaScript, and CSS: no framework, no build step.
- Import only the public API from `gridsim.api`.
- Bind to 127.0.0.1, no authentication. Launch with `gridsim ui [--dir DIR]`.
- Never let calculated values be edited; show units on every number and column header.
- Show a non-converged result as unreliable.
- No JS test runner exists: TestClient tests cover the server, and the Design.md 10.11
  checklist covers the page.
