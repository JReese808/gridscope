# benchmarks/

Performance benchmarks: how solve time grows with grid size, measured stage by stage. Write-up
and key numbers: `PERFORMANCE.md`. How to run: `README.md`.

Lives here: the benchmark grid generator, the timing harness, the report (charts and tables),
their outputs (`results/*.csv`, `charts/*.png`), and the write-up.
Does not live here: package code (`gridsim/` never imports `benchmarks/`), pass/fail tests
(`tests/`; timings vary by machine, so nothing here asserts a time), or `.db` files (the demo
projects are written to `projects/`, where `.gitignore` keeps them out of git).

| File | Purpose |
| --- | --- |
| `grids.py` | `lattice_grid(n_buses, split)`: a 138 kV lattice that grows without getting harder to solve. `python -m benchmarks.grids` writes demo projects for the UI |
| `scaling.py` | `python -m benchmarks.scaling <label>`: runs both sweeps, writes `results/<label>.csv` |
| `report.py` | `python -m benchmarks.report before after`: writes `charts/*.png`, prints markdown tables, the fit, and the projection check |

Rules:
- Time the stages of `gridsim.api.solve` separately (validate, convert, load flow, results);
  the harness imports those internal modules on purpose.
- Grids must converge in a similar number of iterations at every size, so that size is the only
  thing that changes. Check `iterations` in the CSV after changing `grids.py`.
- `split` must keep the power flow unchanged (same voltages to rounding); it only adds
  components.
- Compare labels only when they were run on the same machine, ideally back to back.
