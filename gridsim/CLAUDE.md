# gridsim/

The Python package: data model, SQLite I/O, validation, conversion to pandapower, the load
flow run, results, public API, and CLI. Module table: Design.md section 4.

Lives here: library code, one module per row of the section 4 table, plus the web UI in `ui/`.
Does not live here: tests, fixture grids, the reference-snapshot generator (all under
`tests/`), or `.db` files.

Rules:
- pandapower does the solving. Only `network.py` (project to net), `solver.py` (`runpp`), and
  `results.py` (reads the `res_*` tables) import it. None of them touch files, the database,
  or the UI.
- Do not write our own load-flow math (Ybus, Jacobian, flows); read pandapower's results.
- `network.py` fills each pandapower table with one batch call (`create_buses`,
  `create_lines_from_parameters`, ...). Do not go back to one `create_*` call per element: each
  costs about 1.5 ms, which made conversion 98% of the solve time (`benchmarks/PERFORMANCE.md`).
- Single-field checks live only in `model.py`; cross-object rules only in `validate.py`.
- Bus types are derived by pandapower on every solve and never stored.
- Storage uses the standard-library `sqlite3`, no ORM.
- The CLI and UI use only the public API in `api.py`: `load_project`, `save_project`,
  `validate`, `solve`.

## Transformer tap mapping

Our model (Design.md 6.2) puts the ideal ratio on the HV side with the series impedance z fixed
in pu on the LV side of it: Y_ff = a^2 y, Y_tt = y, Y_ft = Y_tf = -a y. Physically that is a
tap on the HV winding. `to_pandapower` therefore uses an HV-side tap, `tap_side="hv"`,
`tap_step_percent=(1/tap - 1) x 100`, which changes only pandapower's ratio and matches our
model exactly.

Do not switch to an LV-side tap (`tap_side="lv"`, `tap_step_percent=(tap - 1) x 100`). It gives
the same no-load ratio, so the no-load tap test cannot tell them apart, but pandapower also
refers %Z to the tapped LV voltage and multiplies r and x by tap^2
(`pandapower/build_branch.py`, `_calc_r_x_from_dataframe`). On t2_tap at tap 1.05 that moves b4
by 2.5e-3 pu, 25x the tolerance.

pandapower 3 ignores a tap unless `tap_changer_type` is set, so the converter passes `"Ratio"`.
The tap model is also checked against a closed-form solution of `tests/cases/tap_2bus.sql`
(`test_tap_2bus_matches_closed_form_solution`), independent of pandapower.
