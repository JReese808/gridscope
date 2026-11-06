# tests/

pytest suite for the gridsim package (Design.md section 8).

Lives here: unit tests, UI TestClient tests, reference-grid comparison tests, fixture grids,
and the reference-snapshot generators. Does not live here: package code (`gridsim/` never
imports `tests/`).

Setup and commands (from the repo root):
- Venv: `python3 -m venv .venv && .venv/bin/pip install -r requirements.txt`
- Run: `.venv/bin/python -m pytest` and `.venv/bin/ruff check .`

Rules:
- Tests first: each chunk writes its listed tests, then the code; pytest and ruff pass at the end.
- The package solves with pandapower (`gridsim/network.py` converts, `gridsim/solver.py` runs
  it); `tests/reference/generate_expected.py` reuses that converter.
- Fixture grids are `.sql` scripts in `tests/cases/` (section 5.8 format), run against the
  section 5.7 DDL into a temporary `.db`. Never commit `.db` files.
- Expected results are `tests/cases/*.expected.json`: pandapower regression snapshots that
  normal runs compare against. The checks independent of pandapower are the closed-form ones
  (`test_solver.py` t1, `test_reference.py` tap_2bus, the no-load tap test).
