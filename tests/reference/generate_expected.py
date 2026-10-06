"""Write tests/cases/<case>.expected.json from pandapower (Design.md 8.3).

Run from the repo root:
    .venv/bin/python -m tests.reference.generate_expected
Cases: every tests/cases/*.sql, plus t4 (T2 with every load x 5, built in code as in
tests/conftest.py). A case pandapower cannot solve is written as {"converged": false}.
"""

import json
import sqlite3
import tempfile
from contextlib import closing
from pathlib import Path

import pandapower as pp

from gridsim.api import Project, load_project
from gridsim.io import SCHEMA_SQL
from tests.reference.to_pandapower import to_pandapower

CASES_DIR = Path(__file__).resolve().parent.parent / "cases"
DIGITS = 9  # rounding of every stored number, so reruns give byte-identical files


def load_case(name: str, tmp: Path) -> Project:
    """Build the case into a .db under `tmp` and load it, like the load_case fixture."""
    if name == "t4":
        project = load_case("t2", tmp)
        for ld in project.loads:
            ld.p_mw *= 5
        return project
    path = tmp / f"{name}.db"
    path.unlink(missing_ok=True)
    with closing(sqlite3.connect(path)) as conn:
        conn.executescript(SCHEMA_SQL)
        conn.executescript((CASES_DIR / f"{name}.sql").read_text())
    return load_project(path)


def expected(project: Project) -> dict:
    """Solve with pandapower; results keyed by our ids, in-service elements only."""
    net = to_pandapower(project)
    try:
        # numba=False only silences pandapower's "numba not installed" warning.
        pp.runpp(net, trafo_model="pi", tolerance_mva=1e-9, numba=False)
    except pp.LoadflowNotConverged:
        return {"converged": False}

    def res(element_id: str):
        table, i = net["gridsim_index"][element_id]
        return net[f"res_{table}"].loc[i]

    buses = {b.id: {"v_pu": res(b.id).vm_pu, "angle_deg": res(b.id).va_degree}
             for b in project.buses}
    branches = {}
    for ln in project.lines:
        if ln.in_service:
            r = res(ln.id)
            branches[ln.id] = {"p_from_mw": r.p_from_mw, "q_from_mvar": r.q_from_mvar,
                               "p_to_mw": r.p_to_mw, "q_to_mvar": r.q_to_mvar}
    for tr in project.transformers:
        if tr.in_service:
            r = res(tr.id)
            branches[tr.id] = {"p_from_mw": r.p_hv_mw, "q_from_mvar": r.q_hv_mvar,
                               "p_to_mw": r.p_lv_mw, "q_to_mvar": r.q_lv_mvar}
    generators = {g.id: {"p_mw": res(g.id).p_mw, "q_mvar": res(g.id).q_mvar}
                  for g in project.generators if g.in_service}
    return {"converged": True, "buses": _rounded(buses), "branches": _rounded(branches),
            "generators": _rounded(generators)}


def _rounded(groups: dict) -> dict:
    # + 0.0 turns -0.0 into 0.0.
    return {element_id: {k: round(float(v), DIGITS) + 0.0 for k, v in values.items()}
            for element_id, values in groups.items()}


def main() -> None:
    names = sorted([p.stem for p in CASES_DIR.glob("*.sql")] + ["t4"])
    with tempfile.TemporaryDirectory() as tmp:
        for name in names:
            path = CASES_DIR / f"{name}.expected.json"
            data = expected(load_case(name, Path(tmp)))
            path.write_text(json.dumps(data, indent=2, sort_keys=True) + "\n")
            print(f"wrote {path}")


if __name__ == "__main__":
    main()
