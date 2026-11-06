# Power Grid Simulator: Phased Design Document

Oct 5, 2026 · @Jacob

## 1. Purpose and phased plan

The simulator is built in four phases, and each phase ends with a working, tested tool. This document specifies Phase 1 in enough detail to implement. Phase 1 is a single-snapshot Newton-Raphson load flow with limit checks. Phases 2 to 4 are outlined only, because they will change.

&#91;embedded content: phased roadmap · 4 phases, 3 gates\]

Each gate must pass before the next phase starts, so every phase builds on a solver that is already proven.

**What the tool is for.** It supports early-phase design and bid-stage checks of plant and facility power systems and their utility interconnection, roughly 480 V to 230 kV. Users choose equipment by its physical specifications, as an engineer would, and the simulator applies the physics. It is a steady-state simulator: each solve is one snapshot in which everything has settled. It does not model the millisecond-scale transients after a fault or switching event.

**How to use this document with Claude Code.** Sections 3 to 7 are the reference specification: concepts, data model, solver, and results. Section 9 splits Phase 1 into chunks. Give Claude Code one chunk at a time, together with the spec sections that chunk lists. Each chunk ends with tests that must pass before the next chunk starts.

**Rules that apply in every phase:**

- Model equipment the way it works physically. Users enter nameplate and datasheet values, never per-unit values the tool could compute.
- The solver is a pure function: a network goes in, a result comes out. It never reads files, a database, or the UI. Later phases build studies as "copy the network, change it, solve it."
- Every change is covered by reference tests (section 8). Breaking changes to the file format (the SQLite schema, section 5.7) or UI are allowed between phases; bump `schema_version` when the file format changes.
- Show a non-converged solve as unreliable, never as a normal answer.

## 2. Background: how a power grid works

Power is generated, stepped up to high voltage for transport, and stepped down near where it is used; every voltage change happens in a transformer. A plant typically takes power from the utility at 69 to 230 kV and steps it down to 13.8 kV, 4.16 kV, and 480 V for its equipment.

**Why voltage is changed.** Power equals voltage times current, and the heat a conductor wastes grows with the square of the current. Carrying 100 MW takes about 2,900 A at 20 kV but only about 170 A at 345 kV. That is about 17 times less current and nearly 300 times less loss on the same wire.

**Meshed and radial networks.** Transmission grids are meshed: they contain loops, so power can reach most places by more than one path. Nobody directly controls how power splits between paths; the impedance of every branch in the loop sets it, and computing that split is the solver's core job. Plant and distribution systems usually run radial (no loops), often with normally open ties that can close. A meshed solver handles radial networks correctly, so the simulator supports both.

**Real and reactive power.** Loads draw real power (MW), which does useful work, and usually reactive power (MVAr), which sustains magnetic fields in motors and transformers. Reactive power does no work but still loads the lines, adding current, loss, and voltage drop. Loads with low power factor pull voltage down.

## 3. Core modeling concepts

A grid is a graph: buses are the nodes, and equipment either injects power at one bus or carries it between two.

### 3.1 Buses

A bus is a point where equipment joins, named after the busbar in a substation. Everything connected to a bus shares one voltage. Each bus has a nominal voltage (`nominal_kv`), the voltage class it is designed for, such as 13.8 kV. The actual voltage varies a few percent around it and is calculated by the solver.

### 3.2 Components

| Group | Types | Connects to | Role |
| --- | --- | --- | --- |
| Injections | generator, load | 1 bus | Put power into, or take power out of, a bus |
| Branches | line, transformer | 2 buses | Carry power between two buses |

In Phase 1 each component refers to its bus ids directly (`bus`, or `from_bus` and `to_bus`). Phase 2 adds a breaker at each component end so equipment can be switched without deleting it. Components never connect to each other directly: two lines meeting means both end on the same bus.

The previous design called transformers "substations." This document uses `transformer`, because a plant model has many transformers and few substations.

### 3.3 Example

Four buses and seven components. Buses 1, 2 and 3 form a loop at 230 kV, and a transformer steps bus 3 down to a 69 kV bus that feeds a second load.

&#91;embedded content: four-bus example · 7 components, 11 connection points\]

Power can reach bus 3 directly over line B or around through bus 2, and the line impedances set the split. In Phase 2, each dot gets a breaker.

### 3.4 Per-unit values

Engineers express quantities as a fraction of a reference value, called per-unit (pu). 1.0 pu voltage is exactly nominal; 0.97 pu is 3% low. Per-unit makes a 230 kV bus and a 69 kV bus directly comparable, and it makes a transformer at its normal ratio look like a simple 1:1 connection.

The project has one power base, `base_mva` (default 100 MVA). Each bus's voltage base is its `nominal_kv`. The impedance base at a bus is:

```latex
Z_{base} = \frac{kV_{nominal}^2}{MVA_{base}} \quad [\Omega]
```

At 230 kV and 100 MVA that is 529 Ω, so a 100 km line with 0.4 Ω/km of reactance (40 Ω) has a reactance of 0.0756 pu.

Users never type per-unit impedances. The tool converts line ohms and transformer nameplate %Z internally (section 6.1). The only per-unit inputs are generator voltage setpoints and transformer taps.

### 3.5 Sign convention

Branch-end flows are positive when power flows from the bus into the branch. A branch's loss is the sum of its two end flows. Generator output is reported as positive power produced, and load as positive power consumed. At every bus, power in equals power out.

## 4. Phase 1 architecture

Phase 1 is a Python package with a command-line interface and a small local web UI: it reads a SQLite project file (`.db`), validates it, solves one snapshot, and writes a result file plus a printed report. The UI edits the same project file and shows results in the browser.

&#91;embedded content: Phase 1 data flow · one solve, six modules\]

Warnings travel with the result; errors stop before anything is compiled. The shaded core is what later phases reuse unchanged.

**Stack.** Python 3.11+, numpy, and pydantic for the file schema. Dense numpy matrices are fine for Phase 1 grids (under about 300 buses); keep matrix construction inside `ybus.py` and `solver.py` so it can move to `scipy.sparse` later. Project storage uses the standard-library `sqlite3` module, with no ORM. The UI uses FastAPI and uvicorn, serving plain HTML, JavaScript, and CSS with no build step. Dev dependencies: pytest, ruff, httpx (for FastAPI's TestClient), and pandapower (reference results only, never imported by the package).

**Package layout.**

| Module | Responsibility | Depends on |
| --- | --- | --- |
| `model.py` | Pydantic models for the project file (section 5) and single-field checks | — |
| `io.py` | Load and save projects in SQLite (section 5.7); write result JSON; check `schema_version` via `PRAGMA user_version` | model |
| `validate.py` | Cross-object checks before solving (section 7.4); returns a list of issues | model |
| `network.py` | Compile a project into a per-unit `Network`: bus index, bus types, specified power, branch arrays | model |
| `ybus.py` | Build the bus admittance matrix and branch-end matrices from a `Network` | network |
| `solver.py` | Newton-Raphson; returns bus voltages and convergence data | network, ybus |
| `results.py` | Flows, losses, currents, loading, generator outputs, limit checks; builds the `Result` | network, ybus |
| `api.py` | Public entry points: `load_project`, `validate`, `solve` | all above |
| `cli.py` | `gridsim check` and `gridsim solve` commands | api |
| `ui/` | FastAPI app plus static HTML/JS page for editing a project and viewing results (chunks 9a and 9b) | api |

**Public API.** The CLI and the UI use only these four functions. Everything else is internal and may change.

```python
def load_project(path: str) -> Project: ...
def save_project(project: Project, path: str) -> None: ...
def validate(project: Project) -> list[Issue]: ...
def solve(project: Project, options: SolveOptions | None = None) -> Result: ...
```

**Design decisions that keep later phases cheap:**

1. `solver.py` and `ybus.py` know nothing about files, the database, or component types. They see only per-unit arrays from `network.py`.
2. The Ybus builder takes a generic branch list (from, to, r, x, tap) plus a shunt admittance per bus. Phase 1 shunts are all zero; Phase 3 motors and source impedances become extra entries in these lists with no solver change.
3. Bus types (slack, PV, PQ) are computed by `network.py` on every solve and never stored in the project file. Phase 3 needs to change them temporarily.
4. `Network` is a plain dataclass that can be deep-copied. Phase 2 studies copy it, modify it, and solve it.

## 5. Phase 1 data model

A project is one SQLite file holding settings, buses, and four lists of components (storage layout in section 5.7); every value is a constant, because equations and time series are deferred to Phase 4. Ids are strings, unique across the whole project. `model.py` enforces the single-field checks below; cross-object rules live in `validate.py` (section 7.4).

### 5.1 Project settings

| Field | Meaning | Default | Check |
| --- | --- | --- | --- |
| `schema_version` | File format version; stored as `PRAGMA user_version`, not as a column | 1 | Must equal the app's version; checked on load |
| `name` | Project name | required | — |
| `base_mva` | System power base | 100 | > 0 |
| `tolerance_mw` | Largest allowed bus mismatch at convergence | 0.001 | > 0 |
| `max_iterations` | Newton-Raphson iteration limit | 20 | ≥ 1 |
| `v_min_pu`, `v_max_pu` | Normal voltage band for flags | 0.95, 1.05 | min < max |
| `loading_max_pct` | Branch loading flag threshold | 100 | > 0 |

### 5.2 Bus

| Field | Meaning | Default | Check |
| --- | --- | --- | --- |
| `id`, `name` | Identifier and label | required | — |
| `nominal_kv` | Voltage class | required | > 0 |
| `is_slack` | Reference bus whose generator balances the grid | false | — |
| `x`, `y` | Canvas position for a UI; ignored by the solver | null | — |

### 5.3 Generator

A generator supplies real power and holds its bus voltage at a setpoint by supplying or absorbing reactive power. A utility connection is modeled as a generator on the slack bus.

| Field | Meaning | Default | Check |
| --- | --- | --- | --- |
| `id`, `name`, `bus` | Identifier, label, bus id | required | — |
| `p_mw` | Real power output; ignored on the slack bus | 10 | — |
| `v_setpoint_pu` | Voltage held at its bus | 1.0 | 0.8–1.2 |
| `p_min_mw`, `p_max_mw` | Operating limits, flagged after the solve | null (no check) | min ≤ max |
| `in_service` | Include in the solve | true | — |

### 5.4 Load

| Field | Meaning | Default | Check |
| --- | --- | --- | --- |
| `id`, `name`, `bus` | Identifier, label, bus id | required | — |
| `p_mw` | Real power drawn | 10 | ≥ 0 |
| `power_factor` | Lagging power factor; Q = P × tan(acos(pf)) | 1.0 | 0 < pf ≤ 1 |
| `in_service` | Include in the solve | true | — |

### 5.5 Line

A line or cable carries power between two buses at the same voltage. Resistance and reactance are required, because typical values range about tenfold between overhead conductors and cables; a catalog with defaults by voltage class arrives in Phase 4.

| Field | Meaning | Default | Check |
| --- | --- | --- | --- |
| `id`, `name`, `from_bus`, `to_bus` | Identifier, label, end buses | required | — |
| `length_km` | Length | required | > 0 |
| `r_ohm_per_km` | Resistance; sets losses | required | ≥ 0 |
| `x_ohm_per_km` | Reactance; sets voltage drop and how power splits | required | > 0 |
| `rating_mva` | Thermal limit, used for loading flags only | null (no check) | > 0 |
| `in_service` | Include in the solve | true | — |

### 5.6 Transformer

A transformer connects two voltage levels. Its ratio comes from the nominal voltages of its two buses; impedance is entered as on the nameplate.

| Field | Meaning | Default | Check |
| --- | --- | --- | --- |
| `id`, `name`, `hv_bus`, `lv_bus` | Identifier, label, high- and low-voltage bus | required | — |
| `rating_mva` | Nameplate rating; also the base for `z_pct` | required | > 0 |
| `z_pct` | Nameplate impedance, % on own rating | 8.0 | > 0 |
| `x_r` | Reactance-to-resistance ratio | 10 | > 0 |
| `tap` | Off-nominal ratio; 1.05 raises the LV-side voltage about 5% | 1.0 | within `tap_min`–`tap_max` |
| `tap_min`, `tap_max` | Tap range | 0.9, 1.1 | min < max |
| `in_service` | Include in the solve | true | — |

Transformer impedance has a default because nameplate values fall in a narrow band (about 5% to 12%); line impedance does not.

### 5.7 SQLite storage

Each project is one SQLite file (`.db`) with one table for settings and one per component type. The standard-library `sqlite3` module reads and writes it; there is no ORM.

```sql
PRAGMA user_version = 1;  -- schema_version

CREATE TABLE project (id INTEGER PRIMARY KEY CHECK (id = 1), name TEXT, base_mva REAL,
  tolerance_mw REAL, max_iterations INTEGER, v_min_pu REAL, v_max_pu REAL, loading_max_pct REAL);
CREATE TABLE bus (seq INTEGER PRIMARY KEY, id TEXT, name TEXT, nominal_kv REAL,
  is_slack INTEGER, x REAL, y REAL);
CREATE TABLE generator (seq INTEGER PRIMARY KEY, id TEXT, name TEXT, bus TEXT, p_mw REAL,
  v_setpoint_pu REAL, p_min_mw REAL, p_max_mw REAL, in_service INTEGER);
CREATE TABLE load (seq INTEGER PRIMARY KEY, id TEXT, name TEXT, bus TEXT, p_mw REAL,
  power_factor REAL, in_service INTEGER);
CREATE TABLE line (seq INTEGER PRIMARY KEY, id TEXT, name TEXT, from_bus TEXT, to_bus TEXT,
  length_km REAL, r_ohm_per_km REAL, x_ohm_per_km REAL, rating_mva REAL, in_service INTEGER);
CREATE TABLE transformer (seq INTEGER PRIMARY KEY, id TEXT, name TEXT, hv_bus TEXT, lv_bus TEXT,
  rating_mva REAL, z_pct REAL, x_r REAL, tap REAL, tap_min REAL, tap_max REAL, in_service INTEGER);
```

Storage rules:

- The database only stores data. It has no `FOREIGN KEY`, `UNIQUE`, `DEFAULT`, or `CHECK` constraints (except the singleton `project` row), because every rule lives in exactly one place: single-field checks in `model.py`, cross-object rules in `validate.py`. A project with validation errors, such as a dangling bus reference, can therefore be saved as a draft; errors block solving, not saving.
- Columns mirror the pydantic fields one to one. Booleans are stored as 0 or 1, and NULL means no value. Defaults are applied by the pydantic models, so a NULL in a column with a default loads as that default.
- `seq` preserves list order, which matters: buses are indexed in list order (section 6.1), and the first generator on a bus wins (sections 6.3 and 7.1). `seq` is storage-only and does not appear in the models.
- `save_project` writes the whole project in one transaction: create the tables if missing, delete all rows, insert every row in list order, and set `user_version`.
- `load_project` refuses a missing file, and a file whose `user_version` is not the app's `schema_version`, with a clear message.

### 5.8 Example project

The example grid from section 3.3, abbreviated to show one of each component type. Running this script after the section 5.7 DDL produces a loadable project; omitted columns are NULL and take their defaults on load.

```sql
INSERT INTO project (id, name, base_mva) VALUES (1, 'Four-bus example', 100);

INSERT INTO bus (id, name, nominal_kv, is_slack) VALUES
  ('b1', 'Bus 1', 230, 1),
  ('b3', 'Bus 3', 230, 0),
  ('b4', 'Bus 4', 69, 0);

INSERT INTO generator (id, name, bus, v_setpoint_pu) VALUES ('g1', 'Plant', 'b1', 1.02);

INSERT INTO load (id, name, bus, p_mw, power_factor) VALUES ('l4', 'Town', 'b4', 40, 0.9);

INSERT INTO line (id, name, from_bus, to_bus, length_km, r_ohm_per_km, x_ohm_per_km, rating_mva)
  VALUES ('lB', 'Line B', 'b1', 'b3', 80, 0.05, 0.4, 200);

INSERT INTO transformer (id, name, hv_bus, lv_bus, rating_mva, z_pct, x_r)
  VALUES ('t1', 'Sub 230/69', 'b3', 'b4', 100, 10, 20);
```

## 6. Phase 1 solver

The solver finds the voltage magnitude and angle at every bus; once those are known, every flow follows from the branch impedances. It uses Newton-Raphson, the standard method, which usually converges in three to six iterations.

### 6.1 Compiling the network (`network.py`)

1. Keep in-service components only. Index the buses 0 to n−1 in file order.
2. Convert each line to per-unit on the base of its `from_bus`:

```latex
z_{line} = \frac{(r_{\Omega/km} + j\,x_{\Omega/km}) \cdot length_{km}}{kV_{nominal}^2 / MVA_{base}}
```

3. Convert each transformer from nameplate to the system base:

```latex
|z_{sys}| = \frac{z_{pct}}{100} \cdot \frac{MVA_{base}}{MVA_{rating}}, \qquad r = \frac{|z_{sys}|}{\sqrt{1 + (x/r)^2}}, \qquad x = r \cdot (x/r)
```

4. Store every branch in one set of arrays: `f` (from bus index), `t` (to bus index), `z` (complex pu), `tap`, `rating_mva`, `element_id`, `kind`. For a transformer, `f` is the HV bus. For a line, `tap` is 1.0.
5. Store a shunt admittance per bus, `y_sh` (complex pu). All zero in Phase 1.
6. Sum generation and load per bus and compute specified power in pu: P = (ΣP\_gen − ΣP\_load) / base\_mva and Q = −ΣQ\_load / base\_mva. Generator Q is unknown and solved for.

### 6.2 Bus admittance matrix (`ybus.py`)

Each branch with series admittance y = 1/z and tap a adds four entries (f = from bus, t = to bus):

```latex
Y_{ff} \mathrel{+}= a^2 y, \qquad Y_{tt} \mathrel{+}= y, \qquad Y_{ft} \mathrel{-}= a\,y, \qquad Y_{tf} \mathrel{-}= a\,y
```

Each bus shunt adds y\_sh to its diagonal entry. For a line (a = 1) this is the ordinary series-impedance stamp. For a transformer, the tap is an ideal ratio on the HV side, so with no load the LV voltage is a × the HV voltage. Also build the branch-end matrices `Yf` and `Yt` (one row per branch), which give the current entering each branch end: I\_f = Yf·V and I\_t = Yt·V. They are needed for flows in section 7.

### 6.3 Bus types

| Type | Which buses | Known | Solved for |
| --- | --- | --- | --- |
| Slack | The bus with `is_slack` | Voltage magnitude (generator setpoint) and angle (0°) | P and Q of its generator |
| PV | Any other bus with an in-service generator | Net P and voltage magnitude (setpoint) | Angle, and the generators' Q |
| PQ | All other buses | Net P and Q | Voltage magnitude and angle |

If generators on one bus have different setpoints, use the first and add a warning. A bus with only branches on it is a PQ bus with zero net power.

### 6.4 Newton-Raphson equations

With V the vector of complex bus voltages, calculated power and the mismatch are:

```latex
I = Y_{bus} V, \qquad S_{calc} = V \odot \overline{I}, \qquad \Delta S = S_{calc} - S_{spec}
```

The mismatch vector F stacks Re ΔS for all PV and PQ buses, then Im ΔS for PQ buses. The unknowns x are the angles θ of PV and PQ buses, then the magnitudes |V| of PQ buses. The partial derivatives of S, in matrix form:

```latex
\frac{\partial S}{\partial \theta} = j\,\mathrm{diag}(V)\,\overline{\left(\mathrm{diag}(I) - Y_{bus}\,\mathrm{diag}(V)\right)}
```

```latex
\frac{\partial S}{\partial |V|} = \mathrm{diag}(V)\,\overline{Y_{bus}\,\mathrm{diag}(V / |V|)} + \overline{\mathrm{diag}(I)}\,\mathrm{diag}(V / |V|)
```

The Jacobian takes rows and columns from these, matching the order of F and x:

```latex
J = \begin{bmatrix} \mathrm{Re}\,\frac{\partial S}{\partial \theta}[pvpq,\,pvpq] & \mathrm{Re}\,\frac{\partial S}{\partial |V|}[pvpq,\,pq] \\ \mathrm{Im}\,\frac{\partial S}{\partial \theta}[pq,\,pvpq] & \mathrm{Im}\,\frac{\partial S}{\partial |V|}[pq,\,pq] \end{bmatrix}, \qquad J\,\Delta x = -F
```

Then add Δx to θ (PV and PQ buses) and |V| (PQ buses), and rebuild V = |V|·e^(jθ).

### 6.5 Iteration loop

The solver starts flat: 1.0 pu and 0° at PQ buses, the setpoint and 0° at slack and PV buses. Converged means the largest |F| is below `tolerance_mw / base_mva`.

&#91;embedded content: Newton-Raphson loop · 2 decisions, 2 outcomes\]

Both outcomes produce a result, so a failed solve is reported with its remaining mismatch instead of raising an exception.

Stop early and mark the solve not converged when any of these happen:

- `max_iterations` is reached.
- The Jacobian is singular (numpy raises `LinAlgError`).
- Any voltage is NaN or falls below 0.3 pu, which means the iteration is diverging.

A non-converged solve still returns its last voltages, the iteration count, the largest remaining mismatch in MW, and the bus where it occurs. Common causes are a grid asked to carry more than it physically can, or a very low voltage setpoint.

## 7. Phase 1 results and checks

Every solve returns one `Result` with bus voltages, branch flows, generator outputs, totals, a list of limit violations, and the convergence record. Results are computed, never edited, and are always regenerated from the project file. They are not stored in the project database.

### 7.1 Post-processing (`results.py`)

| Quantity | How it is computed |
| --- | --- |
| Bus voltage | \|V\| in pu, \|V\| × `nominal_kv` in kV, angle in degrees |
| Branch-end power | S\_f = V\_f · conj(I\_f) and S\_t = V\_t · conj(I\_t), × `base_mva`; positive from bus into branch |
| Branch loss | Real part of S\_f + S\_t |
| Branch-end current | \|S\| in MVA × 1000 / (√3 × actual kV), in A |
| Loading | max(\|S\_f\|, \|S\_t\|) / `rating_mva` × 100; null when there is no rating |
| Slack generator | P and Q = calculated bus injection + bus load |
| PV generator Q | Calculated bus injection Q + bus load Q |
| Totals | Generation, load, and losses in MW and MVAr |

On a PV bus, each generator keeps its `p_mw`. On the slack bus, every generator except the first keeps its `p_mw` and the first absorbs the rest. Q is split equally among a bus's generators, with a warning. Power balance must close: total generation − total load − total losses is within the tolerance.

### 7.2 Limit checks

Each violation records its kind, element id, value, and limit.

| Check | Flags when |
| --- | --- |
| Bus voltage | \|V\| < `v_min_pu` or > `v_max_pu` |
| Branch loading | Loading > `loading_max_pct` (rated branches only) |
| Generator output | P below `p_min_mw` or above `p_max_mw`, including the slack generator |

Branches with no rating are listed as unchecked, not as passing.

### 7.3 Result file

The result file stays JSON (`gridsim solve --out result.json`); the UI receives the same shape over HTTP.

```json
{
  "converged": true,
  "iterations": 4,
  "max_mismatch_mw": 0.00002,
  "worst_mismatch_bus": "b4",
  "issues": [{"severity": "warning", "code": "z_pct_unusual", "element": "t1", "message": "..."}],
  "buses": [{"id": "b4", "v_pu": 0.968, "v_kv": 66.8, "angle_deg": -6.1}],
  "branches": [{"id": "lB", "p_from_mw": 40.6, "q_from_mvar": 21.2, "p_to_mw": -40.3,
                "q_to_mvar": -19.0, "loss_mw": 0.3, "i_from_a": 115, "loading_pct": 22.9}],
  "generators": [{"id": "g1", "p_mw": 40.6, "q_mvar": 21.2}],
  "totals": {"gen_mw": 40.6, "load_mw": 40.0, "loss_mw": 0.6},
  "violations": [{"kind": "voltage_low", "element": "b4", "value": 0.94, "limit": 0.95}],
  "unchecked": ["t1"]
}
```

The numbers above show the shape only; they are not a solution of the example grid.

### 7.4 Pre-solve validation (`validate.py`)

Errors stop the solve and are reported. Warnings are attached to the result.

| Rule | Severity | Why |
| --- | --- | --- |
| Ids are unique across the project | Error | Results are keyed by id |
| Every bus reference points to an existing bus | Error | The network cannot be built otherwise |
| A branch's two ends are different buses | Error | A branch from a bus to itself is meaningless |
| A line's two buses have the same `nominal_kv` | Error | Voltage changes only happen in transformers |
| A transformer's `hv_bus` has a higher `nominal_kv` than its `lv_bus` | Error | The tap model assumes the HV side |
| Exactly one slack bus, with an in-service generator | Error | Something must balance the grid and set the angle reference |
| Every bus with a load or generator connects to the slack bus through in-service branches | Error | Islands are solved in Phase 2; Phase 1 lists the cut-off buses |
| A bus with no in-service equipment or branches | Warning | Excluded from the solve |
| Transformer `z_pct` outside 2–25% | Warning | Likely a typo or the wrong base |
| Generators on one bus with different setpoints | Warning | The first setpoint is used |

Connectivity is a breadth-first search from the slack bus over in-service branches.

## 8. Phase 1 testing and validation

Phase 1 is done when its results match pandapower, an open-source load-flow tool, on a fixed set of test grids: voltages within 0.0001 pu, angles within 0.01°, and branch flows within 0.01 MW and MVAr. The same model solved two ways should agree far more closely than this, so a larger gap means a bug. This suite is what makes later breaking changes safe.

### 8.1 Unit tests

- Per-unit: 230 kV and 100 MVA give a 529 Ω base; a 100 km line at 0.4 Ω/km gives x = 0.0756 pu.
- Transformer conversion: 10 MVA, 6% Z, X/R 10 on a 100 MVA base gives |z| = 0.6 pu.
- Ybus: a two-bus line case matches a hand calculation; a transformer with tap 1.05 and no load gives an LV voltage of 1.05 × HV.
- Solver: a two-bus case converges in six iterations or fewer.
- Results: power balance closes, and each branch loss equals the sum of its two end flows.

### 8.2 Reference grids

| Grid | Purpose |
| --- | --- |
| T1: two buses, slack, one line, one load | Smallest case; easy to check by hand |
| T2: the four-bus example from section 3.3 | Meshed loop plus a transformer |
| T3: plant grid. 69 kV utility slack, 10 MVA 69/13.8 kV transformer, 13.8 kV generator (PV), 5 MVA 13.8/4.16 kV transformer, loads at 0.85 pf | Radial industrial case at realistic voltages |
| T4: T2 with loads × 5 | Must fail to converge cleanly, with a mismatch reported and no exception |
| T5 (optional): random meshed grids of 10 to 30 buses | Catches edge cases the hand-built grids miss |

T1 to T3 are stored as SQL scripts, `tests/cases/t1.sql` to `t3.sql`, in the section 5.8 format; tests run each script against the section 5.7 DDL in a temporary `.db` and load it with `load_project`. T4 is derived in code from T2, and T5 is generated in code.

### 8.3 Converting to pandapower

A test helper, `tests/reference/to_pandapower.py`, builds the same grid in pandapower:

| Our component | pandapower call | Notes |
| --- | --- | --- |
| Bus | `create_bus(vn_kv=nominal_kv)` | — |
| Slack generator | `create_ext_grid(vm_pu=v_setpoint_pu)` | — |
| Other generator | `create_gen(p_mw, vm_pu)` | — |
| Load | `create_load(p_mw, q_mvar)` | Q from the power factor |
| Line | `create_line_from_parameters(length_km, r_ohm_per_km, x_ohm_per_km, c_nf_per_km=0, max_i_ka=99)` | No line charging |
| Transformer | `create_transformer_from_parameters(sn_mva, vn_hv_kv, vn_lv_kv, vk_percent=z_pct, vkr_percent=z_pct/√(1+x_r²), pfe_kw=0, i0_percent=0)` | Tap: `tap_side="hv"`, `tap_neutral=0`, `tap_pos=1`, `tap_step_percent=(1/tap−1)×100`, `tap_changer_type="Ratio"` |

Run pandapower with `runpp(net, trafo_model="pi", tolerance_mva=1e-9)`. The section 6.2 model keeps the series impedance fixed in per-unit on the LV side of the ideal ratio, which is a tap on the HV winding. A pandapower HV-side tap changes only the ratio and matches it exactly. An LV-side tap (`tap_side="lv"`, step (tap−1)×100) gives the same no-load ratio but also scales r and x by tap², because pandapower refers %Z to the tapped voltage. pandapower ignores a tap unless `tap_changer_type` is set. Tap cases are also checked against a closed-form two-bus solution, independent of pandapower.

A script, `tests/reference/generate_expected.py`, writes expected results to `tests/cases/*.expected.json` (expected results stay JSON so they are easy to diff and review). Normal test runs compare against those files, so pandapower is needed only to regenerate them.

## 9. Phase 1 implementation chunks

Phase 1 splits into eleven chunks; each is small enough for one Claude Code session and ends with passing tests. Dependencies: 0 → 1 → {2, 3}; 2 → 9a; 3 → 4 → 5 → 6 → {7, 8, 9b}; 9b also needs 9a. Chunks 2 and 3 can run in parallel once chunk 1 is done, and chunk 9a can run in parallel with chunks 3 to 6.

**Prompt template for each chunk:**

```text
Implement chunk <N> of the power grid simulator design doc.
Spec sections: <list from the chunk>. [paste those sections]
Follow the package layout in section 4. Do not change the public API
or modules outside this chunk unless the chunk says so.
Write the listed tests first, then the code, and run pytest and ruff before finishing.
```

### Chunk 0: Repository scaffold

- **Build:** `pyproject.toml` (dependencies numpy, pydantic, fastapi, uvicorn; dev dependencies pytest, ruff, httpx, pandapower; a `gridsim` console script), the `gridsim/` package with empty modules from section 4 and an empty `gridsim/ui/` subpackage, `tests/`, pytest and ruff config.
- **Spec:** section 4.
- **Done when:** `pytest` runs (with zero tests) and `ruff check` passes.

### Chunk 1: Data model and SQLite I/O

- **Build:** pydantic models for project settings, Bus, Generator, Load, Line, Transformer with the defaults and single-field checks in section 5; `load_project` and `save_project` per section 5.7, with the `schema_version` check.
- **Spec:** sections 3, 5.
- **Done when:** the section 5.8 example, run with `sqlite3.executescript` after the section 5.7 DDL, loads with defaults applied; each single-field check rejects a bad value with a clear message; save then load returns an identical project, including list order; a wrong `user_version` gives a clear error.

### Chunk 2: Pre-solve validation

- **Build:** `validate(project) -> list[Issue]`, where an Issue has severity, code, element id, and message; one function per rule in section 7.4; the connectivity search.
- **Spec:** section 7.4.
- **Done when:** each rule has a passing case and a failing case in tests.

### Chunk 3: Per-unit compilation

- **Build:** the `Network` dataclass and `compile_network(project) -> Network` per section 6.1, including bus types from section 6.3.
- **Spec:** sections 3.4, 6.1, 6.3.
- **Done when:** the per-unit and transformer conversion unit tests in section 8.1 pass; multiple generators and loads on one bus aggregate correctly; out-of-service components are excluded.

### Chunk 4: Ybus builder

- **Build:** `build_ybus(network) -> (Ybus, Yf, Yt)` per section 6.2, with dense complex numpy arrays.
- **Spec:** section 6.2.
- **Done when:** the two-bus hand calculation and the no-load tap test pass; Ybus is symmetric when all taps are 1.0.

### Chunk 5: Newton-Raphson solver

- **Build:** `run_newton_raphson(network, Ybus, options) -> SolveState` per sections 6.4 and 6.5. SolveState holds V, converged, iterations, max mismatch in MW, the worst bus, and messages.
- **Spec:** sections 6.3, 6.4, 6.5.
- **Done when:** T1 converges in six iterations or fewer; T4 returns not converged without raising; a singular Jacobian is caught and reported.

### Chunk 6: Results and limit checks

- **Build:** `build_result(project, network, ybus, state) -> Result` per sections 7.1 to 7.3; `solve()` in `api.py` that chains validate, compile, Ybus, solver, and results.
- **Spec:** section 7.
- **Done when:** power balance closes on T1 and T2; branch loss equals the sum of end flows; violations and unchecked lists are correct on a grid built to trigger each one.

### Chunk 7: Reference test suite

- **Build:** the pandapower converter, the expected-results generator, test grids T1 to T4 (T5 optional), and comparison tests.
- **Spec:** section 8.
- **Done when:** all comparisons pass within the section 8 tolerances.

### Chunk 8: Command-line interface

- **Build:** `gridsim check <project>` prints validation issues; `gridsim solve <project> [--out result.json]` prints a bus table, a branch table, violations, and the convergence status. A non-converged result prints NOT CONVERGED first and in place of the totals.
- **Spec:** sections 4, 7.
- **Done when:** both commands work on T3, and the exit code is non-zero on validation errors or non-convergence.

### UI rules (chunks 9a and 9b)

The UI is a FastAPI app in `gridsim/ui/` serving a static page of plain HTML, JavaScript, and CSS (no framework, no build step). It imports only the public API from `gridsim.api`, binds to `127.0.0.1`, and has no authentication. Launch it with `python -m gridsim.ui <project.db>`; the file is created if missing.

- Show which values the user sets and which the simulator calculated, and never let calculated values be edited.
- Show units next to every number, including in every column header.
- Show actual kV beside per-unit voltage.
- Show a non-converged result as unreliable.
- Report validation issues on the component that caused them.

### Chunk 9a: UI editor (after chunk 2)

- **Build:** `gridsim/ui/server.py` with `create_app(db_path)`, `gridsim/ui/__main__.py`, and `gridsim/ui/static/` (`index.html`, `app.js`, `style.css`).
  - `GET /api/project` returns `{project, issues}`, where issues come from `validate`.
  - `PUT /api/project` takes a full project. A pydantic failure returns 422 with field locations; otherwise it calls `save_project` and returns `{issues}`.
  - The page has a settings form and one editable table per component type, with add and delete row buttons, bus references as dropdowns of existing buses, and an explicit Save button. Issues appear in a list and are highlighted on the row whose id matches; 422 errors are highlighted on the cell. The `x` and `y` fields are not shown.
- **Spec:** sections 4, 5, 7.4, UI rules above.
- **Done when:** a user can build T2's inputs from scratch, save, restart the server, and see them intact; a bad value shows its pydantic error on the cell; a cross-object error is saved and shown on the offending row; TestClient tests cover GET and PUT (valid, 422, saved with errors).

### Chunk 9b: UI results (after chunks 6 and 9a)

- **Build:** `POST /api/solve`, which runs `validate` on the saved project and returns `{issues}` without solving if any are errors, otherwise `{issues, result}` from `solve`. The page gets a Solve button and a read-only "Calculated" section with its own background and no inputs: a convergence line (iterations, max mismatch in MW, worst bus), then bus, branch, generator, totals, violations, and unchecked tables. A non-converged result shows a red "NOT CONVERGED: results unreliable" banner first and hides the totals. Any edit clears the results so stale numbers never show.
- **Spec:** section 7, UI rules above.
- **Done when:** T2 solved in the UI shows the same numbers as `solve()` (and as `gridsim solve` once chunk 8 is done); T4 shows the NOT CONVERGED banner; TestClient tests cover solve blocked by errors, a converged T2, and a non-converged T4.

**Phase 1 exit gate:** chunks 0 to 9b are merged, all tests pass, and `gridsim solve` on T3 finishes in under one second.

## 10. Phase 2 overview: failures and feasibility

Phase 2 makes the tool answer two questions: is this design feasible, and does it survive the loss of any single element? This is an outline and will be specified in detail when Phase 1 is done.

- **Breakers and islands.** Each component end gets a breaker (open or closed). Before every solve, trace connected islands; solve each energized island on its own, promoting the bus of its largest generator to slack if it has none; report buses with no source as de-energized instead of raising a validation error.
- **Study cases.** A study copies the compiled `Network`, changes it, solves it, and stores the result under a label. This replaces one-at-a-time manual edits.
- **Configurable limits.** Adds a post-contingency voltage band (default 0.90 to 1.05 pu) alongside the normal band.
- **Generator reactive limits.** Optional `rated_mva`, `q_min_mvar`, and `q_max_mvar`, flagged after the solve. Without this check a design can pass while a generator holds voltage with reactive power it cannot produce.
- **Feasibility check.** If the flat start fails, retry from a DC power-flow starting guess. If that fails, scale all load in steps to find λ\_max, the largest load fraction that solves. Report one verdict: feasible, feasible with violations, not solvable (with λ\_max and the weakest bus), or invalid model.
- **N-1 sweep.** Remove each line, transformer, and generator in turn and solve. Check whether the slack generator exceeds its rating by covering lost generation. Produce a table ranked by severity: not solvable, load lost, worst overload, worst voltage.
- **Operating cases (optional).** Named cases such as max load and min load, using scale factors on loads and generation. This is a lighter alternative to Phase 4's time series.
- **Persistence.** Decide whether study results go in the project database or in separate result files.

**Exit gate:** N-1 results match manual one-at-a-time solves; an overloaded grid is reported as not solvable with a sensible λ\_max; a grid that fails only from a flat start ends up solving.

## 11. Phase 3 overview: motors and source transfer

Phase 3 adds the industrial studies that set the tool apart: whether the largest motors can start, and whether a critical bus can transfer to its backup source. Both are steady-state screens with conservative assumptions, not transient simulations. This is an outline only.

- **Source impedance.** Generators get a transient reactance X′d (default 0.25 pu on the machine's own rating). Utility sources get short-circuit MVA and X/R. These are used only in disturbance cases.
- **Internal voltage behind impedance.** Solve the pre-disturbance case, then compute each source's internal voltage, E = V + Z·I. For the disturbance case, add an internal node and a branch per source, and hold the internal voltage instead of the terminal voltage. Without this, generators hold their voltage perfectly and the dip is badly underestimated. This step only edits the network; Phase 1's design decisions 2 and 3 (section 4) mean the solver does not change.
- **Motor component.** Rated kW, efficiency, running power factor, locked-rotor current multiple (default 6.0), and starting power factor (default 0.20). A motor solves as a normal load, and as a constant-impedance shunt at its bus while starting.
- **Motor starting.** Report the motor terminal voltage and every other bus's dip during the start, against user-adjustable limits (defaults 0.80 pu at the motor and 0.85 pu elsewhere). If the start case does not solve, report the largest fraction of starting current that does, which shows whether a reduced-voltage starter would help.
- **Source transfer screening.** Three checks: the angle and voltage difference across the open alternate breaker before transfer; whether the alternate source can reaccelerate the transferred motors, using the motor-starting model; and whether it can carry the combined load afterward. The residual-voltage decay during the transfer itself is out of scope and stated in every report.

**Exit gate:** the motor-start dip matches a hand calculation (about 0.92 pu for a 2,000 hp motor on a 10 MVA, 6% transformer fed from a 500 MVA utility); the transfer screen passes and fails correctly on three main-tie-main test variants.

## 12. Phase 4 and known limitations

Phase 4 collects features that make the tool nicer to use but that no study depends on, so they can slip without hurting the core deliverable.

- **Equations and time series.** Generator output, load, and tap become expressions of time `t` (for example a solar curve or an evening peak), solved over a run of time steps. Evaluate them with a restricted expression parser such as `simpleeval`, never Python's `eval()`, which would let a saved file run arbitrary code.
- **Scheduled switch events.** Open or close a breaker at a given time in a run.
- **Conductor and cable catalog.** Named conductors and cables with r and x per km, and defaults by voltage class, so users stop typing impedances.
- **Line charging.** A `b_us_per_km` field on lines; long high-voltage lines raise voltage at light load.
- **Enforced reactive limits.** Switch a generator's bus from PV to PQ when it hits a Q limit, instead of only flagging it.
- **Capacitor banks.** A shunt component; Phase 1's bus shunt support makes this small.

**Known limitations of the model** (all phases unless noted):

- Balanced three-phase only; each three-phase circuit is one line. Unbalanced studies would need a per-phase model.
- No transformer phase shift (vector group).
- Steady state only: no fault transients, protection operation, or motor acceleration time.
- No short-circuit, arc-flash, or harmonic studies.

## 13. Glossary

| Term | Meaning |
| --- | --- |
| Bus | A connection point where equipment joins and shares one voltage |
| Branch | Equipment connecting two buses: a line or a transformer |
| Injection | Equipment connected to one bus: a generator or a load |
| Transformer | Equipment that changes voltage between two levels |
| Tap | A small adjustment to a transformer's voltage ratio |
| Nominal voltage | The voltage class a bus is designed for, such as 13.8 kV |
| Per-unit (pu) | A value as a fraction of its reference; 1.0 pu is nominal |
| Resistance (r) | Opposition to current that turns power into heat |
| Reactance (x) | Opposition to current from magnetic effects; sets voltage drop and how power splits |
| Impedance (z) | Resistance and reactance together |
| Admittance (y) | The inverse of impedance, 1/z |
| Ybus | The matrix of branch admittances that relates bus currents to bus voltages |
| Real power (P, MW) | Power that does useful work |
| Reactive power (Q, MVAr) | Power that sustains magnetic fields; does no work but loads the lines |
| Apparent power (S, MVA) | P and Q combined; what equipment ratings are based on |
| Power factor | P divided by S; 1.0 means no reactive power |
| Rating | The most apparent power equipment can carry before overheating |
| Slack bus | The reference bus whose generator balances the grid and absorbs losses |
| PV bus | A bus where real power and voltage magnitude are known (has a generator) |
| PQ bus | A bus where real and reactive power are known (loads or nothing) |
| Mismatch | The gap between specified and calculated power at a bus during solving |
| Jacobian | The matrix of how each bus's mismatch changes with each voltage |
| Convergence | When every mismatch falls below the tolerance |
| Newton-Raphson | The standard iterative method for solving a load flow |
| Island | A part of the grid electrically separated from the rest |
| Meshed / radial | With loops / without loops |
| N-1 | The standard that a grid must survive the loss of any single element |
