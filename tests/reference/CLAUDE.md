# tests/reference/

pandapower reference helpers (Design.md section 8.3). The only place pandapower is imported.
Normal test runs never import this directory: `tests/test_reference.py` reads the committed
`tests/cases/*.expected.json` files instead.

| File | Purpose |
| --- | --- |
| `to_pandapower.py` | `to_pandapower(project)`: the section 8.3 converter. Elements are named after our ids; `net["gridsim_index"]` maps id to (table, index) |
| `generate_expected.py` | Solves every case with `runpp(trafo_model="pi", tolerance_mva=1e-9)` and writes `tests/cases/<case>.expected.json` |
| `random_grid.py` | Seeded T5 grid generator; writes `tests/cases/t5_<seed>.sql` |

Lives here: the converter, the generators, this note. Does not live here: tests
(`tests/test_reference.py`), case scripts or expected files (`tests/cases/`), package code.

## Regenerating

From the repo root:

```sh
.venv/bin/python -m tests.reference.random_grid        # only after changing random_grid.py
.venv/bin/python -m tests.reference.generate_expected  # rewrites every *.expected.json
git diff tests/cases                                   # review; reruns are byte-identical
```

Cases are every `tests/cases/*.sql` plus `t4` (T2 with every load x 5, built in code). A case
pandapower cannot solve is stored as `{"converged": false}` (T4). Expected files hold bus
`v_pu` and `angle_deg`, branch end P and Q (from = line `from_bus` / transformer HV side), and
generator P and Q, for in-service elements, keyed by our ids, rounded to 1e-9, sorted keys.

## Transformer tap mapping

Our model (Design.md 6.2) puts the ideal ratio on the HV side with the series impedance z fixed
in pu on the LV side of it: Y_ff = a^2 y, Y_tt = y, Y_ft = Y_tf = -a y. Physically that is a
tap on the HV winding. The converter therefore uses an HV-side tap,
`tap_side="hv"`, `tap_step_percent=(1/tap - 1) x 100`, which changes only pandapower's ratio
and matches our model exactly (about 1e-15 on t2_tap).

Do not switch to an LV-side tap (`tap_side="lv"`, `tap_step_percent=(tap - 1) x 100`). It gives
the same no-load ratio, so the section 8.1 no-load test cannot tell them apart, but pandapower
also refers %Z to the tapped LV voltage and multiplies r and x by tap^2
(`pandapower/build_branch.py`, `_calc_r_x_from_dataframe`). On t2_tap at tap 1.05 that moves b4
by 2.5e-3 pu, 25x the tolerance.

pandapower 3 ignores a tap unless `tap_changer_type` is set, so the converter passes `"Ratio"`.
Our tap model is also checked against a closed-form solution of `tap_2bus.sql`
(`test_tap_2bus_matches_closed_form_solution`), independent of pandapower. T5 grids keep tap 1.0.
