# Benchmarks

How long a solve takes as the grid grows, stage by stage. Results and what they mean:
[PERFORMANCE.md](PERFORMANCE.md).

## Run them

From the repo root, with the venv set up as in the main [README](../README.md). The commands
use the Windows path; on Mac and Linux use `.venv/bin/python`.

```sh
.venv/Scripts/python -m benchmarks.scaling after            # 1 to 2 minutes; writes results/after.csv
.venv/Scripts/python -m benchmarks.report before after      # charts/*.png and markdown tables
.venv/Scripts/python -m benchmarks.ui_timing                # a few minutes; results/ui.csv, charts/ui_*.png
```

`scaling.py` takes a label, any name you like (`after`, `my-laptop`, `results-tweak`). `report.py`
compares the labels you give it. Only compare runs from the same machine.

`results/before.csv` was measured with the old converter (one pandapower call per element,
commit 5e25690). To measure it again, check out that commit's `gridsim/network.py` and run
`scaling.py before`; it takes 15 to 20 minutes.

`ui_timing.py` writes the demo projects below, starts `gridsim ui` on them, and drives the
editor in headless Chrome (Edge if Chrome is missing) with Playwright. It also times
`gridsim solve` on each project.

`report.py` and `ui_timing.py` need matplotlib and playwright, which are in
`requirements.txt` with the dev tools. Playwright uses the browser you have installed; no
browser download is needed.

## See it in the UI

```sh
.venv/Scripts/python -m benchmarks.grids     # writes the projects/benchmark_*.db files
gridsim ui --dir projects
```

| Project | Buses | Components | In the editor |
| --- | --- | --- | --- |
| `benchmark_13_buses` to `benchmark_119_buses` | 13 to 119 | 30 to 314 | Readable |
| `benchmark_346_buses` | 346 | 940 | Crowded but usable |
| `benchmark_1115_buses` | 1,115 | 3,078 | A dense mesh; dragging lags |
| `benchmark_3316_buses`, `benchmark_11004_buses` | 3,316 and 11,004 | 9,234 and 30,808 | Slow to open and to redraw |
| `benchmark_1115_buses_x2`, `_x4`, `_x8` | 1,115 | 5,953 to 23,203 | Same grid, more components |

The canvas is a fixed 2400 x 1600 px with no zoom, so larger grids are drawn closer together.
Timings: [PERFORMANCE.md](PERFORMANCE.md). The demo files are ignored by git; rerun the
command to recreate them.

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

`ui_timing.py` writes `results/ui.csv`, one row per demo project, timed in the browser (each
action is timed until the next frame is painted):

| Column | What it times |
| --- | --- |
| `open_ms` | Opening the project in the editor until the diagram is drawn |
| `redraw_ms` | One full canvas redraw (median of 5): what each drag step and each click costs |
| `solve_ms` | The Solve button: request, result labels on the canvas, and the results tables |
| `results_render_ms` | The browser's share of `solve_ms`: drawing the labels and tables |
| `save_ms` | The Save button: send the whole project, then redraw |
| `dom_nodes` | Elements on the page after the solve |
| `cli_solve_ms` | `gridsim solve <file>` from start to exit, with its output discarded |
