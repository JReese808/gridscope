# gridsim/

The Python package: data model, SQLite I/O, validation, per-unit compilation, Ybus,
Newton-Raphson solver, results, public API, and CLI. Module table: Design.md section 4.

Lives here: library code, one module per row of the section 4 table, plus the web UI in `ui/`.
Does not live here: tests, fixture grids, pandapower code (all under `tests/`), or `.db` files.

Rules:
- `solver.py` and `ybus.py` are pure: per-unit arrays from `network.py` in, results out. They
  never touch files, the database, the UI, or component types.
- Keep matrix construction inside `ybus.py` and `solver.py` (dense numpy now, scipy.sparse later).
- Single-field checks live only in `model.py`; cross-object rules only in `validate.py`.
- Bus types are computed by `network.py` on every solve and never stored.
- Storage uses the standard-library `sqlite3`, no ORM.
- The CLI and UI use only the public API in `api.py`: `load_project`, `save_project`,
  `validate`, `solve`. Never import pandapower here.
