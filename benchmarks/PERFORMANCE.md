# gridsim performance: how big a grid can it solve, and how fast?

Measured December 14, 2026 on one Windows PC (Intel, 12 threads, Python 3.12.10,
pandapower 3.5.5). "Before" is the converter as of commit 5e25690; "after" is the batched
converter. Both runs used the same grids, the same harness, and the same machine, back to
back. Raw data: [results/before.csv](results/before.csv), [results/after.csv](results/after.csv),
and for the editor and CLI (after only) [results/ui.csv](results/ui.csv), measured in headless
Chrome 158. How to rerun: [README.md](README.md).

## Key results

| Metric | Before | After |
| --- | --- | --- |
| Solve time, 119 buses | 0.65 s | 0.12 s |
| Solve time, 1,115 buses | 5.8 s | 0.22 s (**27x faster**) |
| Solve time, 11,004 buses | 95 s | 2.3 s (**41x faster**) |
| Largest grid that solves in 1 s | about 190 buses | about 5,400 buses |
| Largest grid that solves in 10 s | about 1,750 buses | more than 11,000 (largest tested) |
| Cost of each added bus or component | about 1.4 ms | 0.02 to 0.05 ms |
| Fixed cost of every solve | about 0.13 s | about 0.13 s (unchanged) |
| Share of solve time spent converting to pandapower, 1,115 buses | 98% | 52% |

"Solve time" is `gridsim.api.solve`: validate, convert to pandapower, Newton-Raphson, read
the results. In the UI, pressing Solve also reads the project file and sends the result to the
browser. That adds about 0.1 s at 1,115 buses (0.35 s in total) and doesn't change the picture.

![Solve time vs grid size, before and after](charts/solve_time.png)

## What changed

To solve a project, gridsim converts it into a pandapower network ([gridsim/network.py](../gridsim/network.py)).
The old converter added elements one at a time: one `create_bus` per bus, one
`create_line_from_parameters` per line, and so on. Each call rebuilds part of a pandas table
and costs about 1.5 ms, however small the element. At 1,115 buses that was 5.7 of the 5.8
seconds. The Newton-Raphson solve, which does the actual power-flow math, took 0.03 s.

The new converter makes one batch call per table (`create_buses`, `create_gens`,
`create_loads`, `create_lines_from_parameters`, `create_transformers_from_parameters`).
Creating 1,000 buses this way takes 2 ms instead of 980 ms.

**How we know the answers didn't change:**
- The old and new converters were compared on all 12 test grids and 3 benchmark grids. They
  build the same pandapower network: 126 tables, every column, data type, and value. The only
  exception is six text label columns (bus zone; line, transformer, and generator type names;
  generator curve style), which are
  now blank strings instead of empty values, and which pandapower's power flow never reads.
  The solved voltages, flows, and generator outputs are bit-for-bit identical.
- The reference results were regenerated after the change and came out byte-identical.
- All 181 tests pass.

## Where the time goes now

![Share of solve time per stage, before and after](charts/where_time_goes.png)

At 1,115 buses the solve now takes about 0.24 s in this run (the size sweep measured the same
grid at 0.22 s):
- **Converting (52%)** is now mostly fixed setup. Creating an empty pandapower network
  alone takes about 70 ms, whatever the grid size.
- **Reading results (30%)** is now the stage that grows fastest: at 11,004 buses it's 45% of the
  time. [gridsim/results.py](../gridsim/results.py) looks up results one element at a time,
  the same pattern the converter used to have.
- **Newton-Raphson (17%)** is the power-flow math. It stays small: 0.04 s at 1,115 buses and
  0.8 s at 11,004.

## Scaling model and projections

Fitting the after data from grids up to 1,200 buses gives:

> solve time ≈ 132 ms + 0.046 ms per bus + 0.024 ms per component

This works for rough estimates in the range people actually build. A typical plant or
facility grid with 50 to 500 buses solves in 0.15 to 0.2 s.

Projecting far past the measured range underestimates the time:

| Grid | Projected from small grids | Measured | Error |
| --- | --- | --- | --- |
| 3,316 buses (after) | 0.50 s | 0.57 s | -11% |
| 11,004 buses (after) | 1.37 s | 2.33 s | -41% |
| 3,316 buses (before) | 6.6 s | 21.5 s | -69% |
| 11,004 buses (before) | 21.5 s | 95 s | -77% |

Cost per element rises with size (the old converter got slower per element as the network
grew, and the new code does too, more gently), so a straight line drawn from small grids
falls short. The rule of thumb: project at most about 3x beyond your largest measured grid,
then measure.

## In the editor

With the faster solver, the browser editor is now what limits project size. Every project in
the table below can be opened in the UI (`python -m benchmarks.grids`, then
`gridsim ui --dir projects`).

| Project | Buses | Components | Open | Each drag step or click | Solve | Of which drawing | Save | CLI solve |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| `benchmark_13_buses` | 13 | 30 | 0.10 s | 30 ms* | 0.25 s | 0.03 s | 0.03 s | 4.0 s |
| `benchmark_119_buses` | 119 | 314 | 0.12 s | 29 ms* | 0.24 s | 0.05 s | 0.04 s | 3.5 s |
| `benchmark_346_buses` | 346 | 940 | 0.14 s | 40 ms | 0.28 s | 0.09 s | 0.06 s | 3.8 s |
| `benchmark_1115_buses` | 1,115 | 3,078 | 0.26 s | 130 ms | 0.76 s | 0.33 s | 0.28 s | 4.9 s |
| `benchmark_3316_buses` | 3,316 | 9,234 | 0.80 s | 473 ms | 1.8 s | 1.2 s | 1.1 s | 4.2 s |
| `benchmark_11004_buses` | 11,004 | 30,808 | 2.8 s | 1,474 ms | 6.9 s | 5.1 s | 2.8 s | 6.5 s |
| `benchmark_1115_buses_x2` | 1,115 | 5,953 | 0.59 s | 203 ms | 1.0 s | 0.75 s | 0.38 s | 4.1 s |
| `benchmark_1115_buses_x4` | 1,115 | 11,703 | 0.81 s | 368 ms | 1.6 s | 1.1 s | 0.87 s | 4.0 s |
| `benchmark_1115_buses_x8` | 1,115 | 23,203 | 1.5 s | 700 ms | 3.5 s | 2.4 s | 1.4 s | 4.7 s |

\* About two screen frames, the smallest time this test can measure: these redraws are
effectively instant.

"Solve" is the Solve button until the results are on screen. "Of which drawing" is the
browser's share: putting result labels on the canvas and building the results tables. Each
action is timed until the next frame is painted.

![Editor actions and the CLI vs project size](charts/ui_actions.png)

![Canvas redraw time vs project size](charts/ui_redraw.png)

What this shows:
- **Up to about 350 buses (1,000 components), everything feels instant.** Opening, solving, and
  saving take under 0.3 s, and dragging redraws within a frame or two.
- **Dragging is the first thing to lag.** The editor rebuilds the whole diagram on every pointer
  move while you drag, and on every click. That costs about 0.03 ms per bus or component, so it
  crosses 100 ms (visible lag) at about 850 buses. At 1,115 buses dragging updates about 8 times
  a second; at 3,316 buses about twice a second.
- **Components cost as much as buses.** At a fixed 1,115 buses, 8 times the components makes a
  redraw 5x slower and Solve 4.6x slower. Every load, generator, and line is drawn and listed.
- **Solve in the editor is now mostly drawing, not solving.** At 11,004 buses, 5.1 of the
  6.9 s is the browser redrawing the diagram with result labels and building the result
  tables; the page ends up with about 500,000 elements. The solver and server take about 2 s.
- **Above about 3,000 buses the editor is impractical:** each click or drag step takes 0.5 to
  1.5 s.

## When the editor is too slow: the CLI

The CLI solves the same `.db` project file without drawing anything:

```sh
gridsim check projects/benchmark_11004_buses.db                       # validation issues only
gridsim solve projects/benchmark_11004_buses.db > results.txt         # result tables as text
gridsim solve projects/benchmark_11004_buses.db --out result.json     # also every number as JSON
```

The CLI never lags, but every run starts by importing pandapower, which takes about 3.6 s.
After that the solve itself is as fast as in the editor. So:
- **Below about 10,000 buses, the editor's Solve is faster** (0.25 to 1.8 s against about 4 s),
  because the UI server imports pandapower once at startup.
- **At about 11,000 buses they're even** (6.5 s CLI, 6.9 s editor).
- **Use the CLI** for grids too big to edit by dragging, for scripted or repeated runs, and to
  save results to files. For large grids, send the output to a file as above: printing tens
  of thousands of rows to a terminal is slow.

The input file is the same project `.db` the editor saves: a SQLite database with one table
per kind of element (`project`, `bus`, `generator`, `load`, `line`, `transformer`; columns in
Design.md section 5.7). You can write one without the editor:
- **as a SQL script** of `INSERT` statements (Design.md section 5.8; examples in
  `tests/cases/*.sql`), loaded into a new `.db` together with gridsim's schema;
- **from Python** with `gridsim.api` (`Project`, `Bus`, ..., `save_project`), as
  [grids.py](grids.py) does.

## Tradeoffs and limits

- **The fix itself:** no new dependencies, and the conversion rules are unchanged. The
  converter now builds lists of values per column instead of one call per element, which is a
  little denser to read. matplotlib and playwright were added to the dev tools, for these
  benchmarks only.
- **Small grids barely changed** (13 buses: 0.17 s to 0.15 s), because the fixed setup cost
  dominates there. Caching an empty pandapower network would remove about 70 ms from every
  solve. That would be the next step if small-grid speed matters.
- **Large grids** would next benefit from reading results in bulk in `results.py`.
- **The editor is now the practical limit, not the solver** (see "In the editor"). Its
  canvas is a fixed 2400 x 1600 px with no zoom: buses without a saved position are placed 6
  per row, so about the 61st lands off the canvas, and hand-placed diagrams stop being readable
  at around 100 to 150 buses. If the editor needs to handle bigger grids, the next steps would
  be to redraw only what moved during a drag, and to show the result tables collapsed or a page
  at a time.
- **Measurement noise:** each point is the median of 5 runs (3 for larger grids, 1 for the
  largest). The single-run "before" points vary by up to 2.3x between the library and UI
  measurements, so treat the largest "before" numbers as approximate. The before-and-after
  gap (27x to 41x) is far larger than that noise.

## Method

- **Grids** ([grids.py](grids.py)): a square-ish 138 kV lattice with 10 km lines. 80% of the
  buses carry a load, every 10th bus has a generator, and every 10th bus (offset 5) feeds a
  34.5 kV bus through a transformer. Generation matches load in every block of 10 buses, so
  every size solves in 2 to 5 Newton-Raphson iterations: only the size changes, not the
  difficulty.
- **Two sweeps** ([scaling.py](scaling.py)): grid size from 13 to 11,004 buses at about 2.8
  components per bus; then a fixed 1,115 buses with every load and line split into 1, 2, 4, or
  8 equal parallel pieces (3,078 to 23,203 components). The power flow is identical, so this
  measures the cost of a component separately from the cost of a bus.
- **Stages** are timed separately (validate, convert, Newton-Raphson, read results), plus
  saving and loading the project file and the UI's Solve request.

### Solve time by grid size (ms, median)

| Buses | Components | Before | After | Speedup |
| --- | --- | --- | --- | --- |
| 13 | 30 | 174 | 152 | 1.1x |
| 38 | 96 | 258 | 146 | 1.8x |
| 119 | 314 | 653 | 125 | 5.2x |
| 346 | 940 | 1,773 | 157 | 11x |
| 1,115 | 3,078 | 5,829 | 218 | 27x |
| 3,316 | 9,234 | 21,525 | 567 | 38x |
| 11,004 | 30,808 | 94,997 | 2,335 | 41x |

### Same 1,115 buses, more components (ms, median)

| Components | Before | After |
| --- | --- | --- |
| 3,078 | 5,784 | 239 |
| 5,953 | 14,181 | 392 |
| 11,703 | 21,046 | 473 |
| 23,203 | 83,468 | 724 |
