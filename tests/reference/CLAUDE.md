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

## Transformer tap convention: ours vs pandapower

They differ when tap != 1.0. Both put the ideal ratio on the HV side (no-load V_lv = tap x
V_hv in both, so the section 8.1 no-load test cannot tell them apart), but:

- Ours (Design.md 6.2): the series impedance z is fixed in pu and sits on the LV side of the
  ratio: Y_ff = a^2 y, Y_tt = y, Y_ft = Y_tf = -a y.
- pandapower with the 8.3 mapping (`tap_side="lv"`, `tap_step_percent=(tap-1)x100`) raises
  the transformer's LV rated voltage to vn_lv x tap. That gives the same ratio (1/tap in
  MATPOWER terms), but %Z is also referred to the tapped voltage, so r and x are multiplied by
  tap^2 (`pandapower/build_branch.py`, `_calc_r_x_from_dataframe`: `tap_lv =
  (vn_trafo_lv / vn_lv)^2`; its docstring says an LV-side tap adapts "tap, x, r"). In effect,
  pandapower keeps z on the HV side of the ratio.

Evidence (t2_tap, tap 1.05): pandapower's branch is r = 0.0055056, x = 0.1101124 pu, ratio
0.952381. Ours is 0.0049938 + j0.0998752, i.e. pandapower's divided by 1.05^2. Compared as-is,
b4 differs by 2.5e-3 pu (25x the tolerance) and flows by up to 0.22 MVAr. With our z_pct x
tap^2, they agree to about 1e-15. A HV-side tap with `tap_step_percent=(1/tap-1)x100` changes
only the ratio and matches our model exactly; it is not used, because 8.3 specifies `"lv"`.

How the tests deal with it:

- Tap-case expected files are pandapower's own results under the 8.3 mapping.
  `test_reference.py` compares them with our solve of the project with every `z_pct x tap^2`
  (`as_pandapower_models_it`), which does nothing at tap 1.0.
- Our own tap model is checked against a closed-form solution of `tap_2bus.sql`
  (`test_tap_2bus_matches_closed_form_solution`), independent of pandapower.
- T5 grids keep tap 1.0.

Also: pandapower 3 ignores a tap unless `tap_changer_type` is set, so the converter passes
`"Ratio"`.
