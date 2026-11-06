# tests/reference/

Reference-snapshot generators (Design.md section 8.3). Normal test runs never import this
directory: `tests/test_reference.py` reads the committed `tests/cases/*.expected.json` files.

| File | Purpose |
| --- | --- |
| `generate_expected.py` | Converts every case with the package's `gridsim.network.to_pandapower`, solves it with `runpp(trafo_model="pi", tolerance_mva=1e-9)`, and writes `tests/cases/<case>.expected.json` |
| `random_grid.py` | Seeded T5 grid generator; writes `tests/cases/t5_<seed>.sql` |

gridsim solves with the same converter, so the expected files are regression snapshots, not an
independent check: they catch changes to the conversion or the post-processing. After a change
that should move no number, regenerating must give byte-identical files.

Lives here: the generators, this note. Does not live here: tests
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

See `gridsim/CLAUDE.md`: the converter now lives in `gridsim/network.py`.
