# tests/

pytest suite for the gridsim package (Design.md section 8).

Lives here: unit tests, UI TestClient tests, reference-grid comparison tests, fixture grids,
and the pandapower helpers. Does not live here: package code (`gridsim/` never imports `tests/`).

Setup and commands (from the repo root):
- Venv: `python3 -m venv .venv && .venv/bin/pip install -r requirements.txt`
- Run: `.venv/bin/python -m pytest` and `.venv/bin/ruff check .`

Rules:
- Tests first: each chunk writes its listed tests, then the code; pytest and ruff pass at the end.
- pandapower is used only in `tests/reference/` (converter and expected-results generator).
- Fixture grids are `.sql` scripts in `tests/cases/` (section 5.8 format), run against the
  section 5.7 DDL into a temporary `.db`. Never commit `.db` files.
- Expected results are `tests/cases/*.expected.json`; normal runs compare against them, so
  pandapower is needed only to regenerate them.
