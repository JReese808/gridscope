# Benchmarks

How long a solve takes as the grid grows, stage by stage. Results and what they mean:
[PERFORMANCE.md](PERFORMANCE.md).

## Run them

From the repo root, with the venv set up as in the main [README](../README.md). The commands
use the Windows path; on Mac and Linux use `.venv/bin/python`.

```sh
.venv/Scripts/python -m benchmarks.scaling after            # 1 to 2 minutes; writes results/after.csv
.venv/Scripts/python -m benchmarks.report before after      # charts/*.png and markdown tables
```

`scaling.py` takes a label, any name you like (`after`, `my-laptop`, `results-tweak`). `report.py`
compares the labels you give it. Only compare runs from the same machine.

`results/before.csv` was measured with the old converter (one pandapower call per element,
commit 5e25690). To measure it again, check out that commit's `gridsim/network.py` and run
`scaling.py before`; it takes 15 to 20 minutes.

`report.py` needs matplotlib, which is in `requirements.txt` with the dev tools.

## See it in the UI

```sh
.venv/Scripts/python -m benchmarks.grids     # writes projects/benchmark_119_buses.db and benchmark_1115_buses.db
gridsim ui --dir projects
```

Open either project and press Solve.

- **119 buses** fits the canvas and is readable.
- **1,115 buses** is crowded, because the canvas is a fixed 2400 x 1600 px with no zoom. Use it
  to see how fast a large grid solves, and scroll the results tables below the diagram.

The demo files are ignored by git; rerun the command to recreate them.

## What is measured

Two sweeps on `grids.py`'s lattice (138 kV, 10 km lines, generation matched to load in every
block of 10 buses, so every size solves in 2 to 4 iterations):

- **buses**: 13 to 11,000 buses at about 2.8 components per bus.
- **components**: 1,115 buses with every load and line split 1, 2, 4, or 8 ways (3,078 to
  23,203 components). The power flow is identical; only the component count grows.

For each grid the harness records the median of several runs (one warm-up run first):

| Column | What it times |
| --- | --- |
| `validate_ms`, `convert_ms`, `load_flow_ms`, `results_ms` | The four stages of `gridsim.api.solve` |
| `solve_ms` | Their sum: `api.solve` |
| `save_ms`, `load_ms` | Writing and reading the project `.db` |
| `ui_solve_ms` | The UI's Solve request (`POST /api/projects/{name}/solve`): load the file, solve, build the JSON. Excludes the browser's drawing |
| `iterations`, `reps` | Newton-Raphson iterations; runs the median is over |
