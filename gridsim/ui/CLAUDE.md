# gridsim/ui/

Local web UI for editing a project file and viewing solve results (Design.md section 9:
UI rules, chunks 9a and 9b).

Lives here: the FastAPI app (`server.py`, `__main__.py`) and plain HTML/JS/CSS in `static/`
(shipped as package data via pyproject.toml).
Does not live here: solver, validation, or storage logic; those stay in the core package.

Rules:
- FastAPI + uvicorn serving plain HTML, JavaScript, and CSS: no framework, no build step.
- Import only the public API from `gridsim.api`.
- Bind to 127.0.0.1, no authentication. Launch with `python -m gridsim.ui <project.db>`.
- Never let calculated values be edited; show units on every number and column header.
- Show a non-converged result as unreliable.
