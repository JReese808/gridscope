# tests/cases/

Fixture grids as INSERT-only SQL scripts in the Design.md section 5.8 format. Tests run a
script after `gridsim.io.SCHEMA_SQL` into a temporary `.db` (see `case_db` / `load_case` in
`tests/conftest.py`). Omitted columns are NULL and take their model defaults on load.

| File | Grid |
| --- | --- |
| `example.sql` | Section 5.8 example, verbatim (abbreviated four-bus grid) |
| `t1.sql` | T1: two 69 kV buses, slack generator, one line, one load |
| `t2.sql` | T2: section 3.3 four-bus grid, 230 kV loop plus a 230/69 kV transformer. T4 is T2 with every load x 5 and must not converge (built in code, not stored) |
| `t3.sql` | T3: radial plant grid, 69 / 13.8 / 4.16 kV, 13.8 kV PV generator, loads at 0.85 pf |
| `t2_tap.sql` | T2 with transformer t1 on tap 1.05: an off-nominal tap in a meshed grid |
| `tap_2bus.sql` | A 69/13.8 kV transformer on tap 0.95 feeding one load; also solved in closed form in `tests/test_reference.py` |
| `t5_<seed>.sql` | T5: seeded random meshed grids, 10 to 28 buses, one or two voltage levels, tap 1.0. Written by `tests/reference/random_grid.py`; do not edit by hand |

`<case>.expected.json` holds pandapower's results for each script, plus `t4.expected.json`
(`{"converged": false}`). `tests/test_reference.py` compares against them. Never edit them by
hand: regenerate them as described in `tests/reference/CLAUDE.md`. For the tap cases they are
pandapower's tap convention, which differs from ours (see that file).

Lives here: case scripts and their `*.expected.json` results.
Does not live here: `.db` files (never committed) or test code.

Rules: every script must pass every section 7.4 rule. Every line and transformer has a rating.
A new script needs an expected file: run the generator.
