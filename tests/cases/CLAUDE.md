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

Lives here: case scripts and, from chunk 7, their `*.expected.json` results.
Does not live here: `.db` files (never committed) or test code.

Rules: T1 to T3 must pass every section 7.4 rule. Every line and transformer has a rating.
