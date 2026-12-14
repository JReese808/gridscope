"""Time every solve stage on benchmark grids of growing size; write results/<label>.csv.

Run from the repo root (Windows; .venv/bin/python on Mac and Linux):
    .venv/Scripts/python -m benchmarks.scaling <label>
Two sweeps: "buses" grows the lattice at the standard mix of about 2.8 components per bus;
"components" keeps about 1,100 buses and splits every load and line k ways (grids.py).
"""

import csv
import os
import platform
import statistics
import sys
import tempfile
import time
import warnings
from pathlib import Path

import pandapower as pp
from fastapi.testclient import TestClient

from benchmarks.grids import lattice_grid
from gridsim.api import load_project, save_project
from gridsim.network import to_pandapower
from gridsim.results import build_result
from gridsim.solver import SolveOptions, run_load_flow
from gridsim.ui.server import create_app
from gridsim.validate import validate

SIZES = (10, 30, 100, 300, 1000, 3000, 10000)  # "buses" sweep, approximate bus counts
SPLITS = (1, 2, 4, 8)  # "components" sweep, at 1000 buses
RESULTS_DIR = Path(__file__).resolve().parent / "results"
STAGES = ("validate", "convert", "load_flow", "results")  # api.solve, in order


def measure(project, reps: int) -> dict:
    """Median ms of each stage over `reps` runs, plus save, load, and the UI's Solve request."""
    times = {k: [] for k in (*STAGES, "solve", "save", "load", "ui_solve")}
    options = SolveOptions(project.tolerance_mw, project.max_iterations)
    for _ in range(reps):
        t = [time.perf_counter()]
        issues = validate(project)
        t.append(time.perf_counter())
        net = to_pandapower(project)
        t.append(time.perf_counter())
        state = run_load_flow(net, options)
        t.append(time.perf_counter())
        build_result(project, net, state, issues)
        t.append(time.perf_counter())
        assert state.converged and not [i for i in issues if i.severity == "error"]
        for stage, start, end in zip(STAGES, t, t[1:], strict=False):
            times[stage].append(end - start)
        times["solve"].append(t[-1] - t[0])
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "bench.db"
            start = time.perf_counter()
            save_project(project, path)
            times["save"].append(time.perf_counter() - start)
            start = time.perf_counter()
            load_project(path)
            times["load"].append(time.perf_counter() - start)
            # What the user waits for after pressing Solve, minus the browser's drawing.
            client = TestClient(create_app(folder))
            start = time.perf_counter()
            response = client.post("/api/projects/bench/solve")
            times["ui_solve"].append(time.perf_counter() - start)
            assert response.json()["result"]["converged"]
    row = {f"{k}_ms": round(statistics.median(v) * 1000, 2) for k, v in times.items()}
    return row | {"iterations": state.iterations, "reps": reps}


def main() -> None:
    if len(sys.argv) != 2:
        raise SystemExit("usage: python -m benchmarks.scaling <label>")
    warnings.filterwarnings("ignore")  # pandapower's FutureWarnings would flood the output
    measure(lattice_grid(30), 1)  # warm-up: imports and first-call caches
    machine = {"python": platform.python_version(), "pandapower": pp.__version__,
               "cpu": f"{platform.processor()}, {os.cpu_count()} threads"}
    rows = []
    runs = [("buses", n, 1) for n in SIZES] + [("components", 1000, k) for k in SPLITS]
    for sweep, n, split in runs:
        project = lattice_grid(n, split)
        components = (len(project.generators) + len(project.loads) + len(project.lines)
                      + len(project.transformers))
        elements = len(project.buses) + components
        reps = 5 if elements < 5_000 else 3 if elements < 20_000 else 1
        row = {"sweep": sweep, "split": split, "buses": len(project.buses),
               "components": components} | measure(project, reps) | machine
        rows.append(row)
        print(f"{sweep:10} {row['buses']:6} buses {components:6} components  "
              f"solve {row['solve_ms']:9.1f} ms  ui {row['ui_solve_ms']:9.1f} ms", flush=True)
    RESULTS_DIR.mkdir(exist_ok=True)
    out = RESULTS_DIR / f"{sys.argv[1]}.csv"
    with out.open("w", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
    print(f"wrote {out}")


if __name__ == "__main__":
    main()
