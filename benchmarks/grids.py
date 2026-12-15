"""Benchmark grids: a 138 kV lattice that grows without getting harder to solve.

Run from the repo root to write demo projects for the UI into projects/:
    .venv/Scripts/python -m benchmarks.grids     (Windows; .venv/bin/python on Mac and Linux)
"""

import math
from pathlib import Path

from gridsim.api import Bus, Generator, Line, Load, Project, Transformer, save_project, validate

CANVAS = (2400, 1600)  # px, the editor's fixed SVG canvas (gridsim/ui/static/editor.html)
MARGIN = 100  # px left around the lattice for generator and load symbols
SIZES = (10, 30, 100, 300, 1000, 3000, 10000)  # approximate bus counts of the size ladder
SPLITS = (1, 2, 4, 8)  # component multipliers, applied to the 1000-bus grid
PROJECTS_DIR = Path(__file__).resolve().parent.parent / "projects"


def lattice_grid(n_buses: int, split: int = 1) -> Project:
    """A lattice of about `n_buses` 138 kV buses, 3:2 wide to fill the canvas, 10 km per side.

    Bus b1 is the slack. Of the other HV buses: 80% carry a 2 MW load, every 10th a 19 MW PV
    generator, and every 10th (offset 5) a 138/34.5 kV transformer to an MV bus with a 3 MW load.
    Generation matches load in every block of 10 buses, so the slack carries only losses and
    every size solves in a few Newton-Raphson iterations: size is the only thing that changes.

    split=k replaces each load with k loads of 1/k the power, and each line with k parallel
    lines of k times the impedance and 1/k the rating. The power flow is the same; only the
    component count grows, which separates the cost of a component from the cost of a bus.
    """
    cols = max(2, round(math.sqrt(n_buses * CANVAS[0] / CANVAS[1])))
    rows = max(2, math.ceil(n_buses / cols))
    dx = (CANVAS[0] - 2 * MARGIN) / (cols - 1)
    dy = (CANVAS[1] - 2 * MARGIN) / (rows - 1)
    hv = [f"b{i + 1}" for i in range(rows * cols)]
    buses = [Bus(id=b, name=b, nominal_kv=138, is_slack=i == 0,
                 x=round(MARGIN + (i % cols) * dx), y=round(MARGIN + (i // cols) * dy))
             for i, b in enumerate(hv)]
    generators = [Generator(id="g1", name="g1", bus="b1", v_setpoint_pu=1.02)]
    loads, lines, transformers = [], [], []

    def add_load(bus_id, p_mw, power_factor):
        for _ in range(split):
            k = len(loads) + 1
            loads.append(Load(id=f"d{k}", name=f"d{k}", bus=bus_id, p_mw=p_mw / split,
                              power_factor=power_factor))

    def add_line(a, b):
        for _ in range(split):
            k = len(lines) + 1
            lines.append(Line(id=f"L{k}", name=f"L{k}", from_bus=hv[a], to_bus=hv[b],
                              length_km=10, r_ohm_per_km=0.08 * split,
                              x_ohm_per_km=0.4 * split, rating_mva=200 / split))

    for i, bus in enumerate(buses[: len(hv)]):  # MV buses are appended inside the loop
        r, c = divmod(i, cols)
        if c + 1 < cols:
            add_line(i, i + 1)
        if r + 1 < rows:
            add_line(i, i + cols)
        if i == 0:
            continue
        if i % 5:
            add_load(bus.id, 2, 0.95)
        if i % 10 == 0:
            generators.append(Generator(id=f"g{len(generators) + 1}",
                                        name=f"g{len(generators) + 1}", bus=bus.id, p_mw=19,
                                        v_setpoint_pu=1.02))
        if i % 10 == 5:
            # The MV bus sits in the middle of a lattice cell, on the side away from the edge.
            mv = Bus(id=f"m{i + 1}", name=f"m{i + 1}", nominal_kv=34.5,
                     x=round(bus.x + (dx if c + 1 < cols else -dx) / 2),
                     y=round(bus.y + (dy if r + 1 < rows else -dy) / 2))
            buses.append(mv)
            k = len(transformers) + 1
            transformers.append(Transformer(id=f"T{k}", name=f"T{k}", hv_bus=bus.id,
                                            lv_bus=mv.id, rating_mva=10, z_pct=8, x_r=10))
            add_load(mv.id, 3, 0.9)

    name = f"Benchmark lattice, {len(buses)} buses"
    if split > 1:
        name += f", loads and lines split {split} ways"
    return Project(name=name, buses=buses, generators=generators, loads=loads, lines=lines,
                   transformers=transformers)


def project_ladder() -> list[tuple[str, Project]]:
    """(file stem, project) for every size, then the 1000-bus grid with more components."""
    ladder = [(n, 1) for n in SIZES] + [(1000, k) for k in SPLITS[1:]]
    out = []
    for n, split in ladder:
        project = lattice_grid(n, split)
        stem = f"benchmark_{len(project.buses)}_buses" + (f"_x{split}" if split > 1 else "")
        out.append((stem, project))
    return out


def write_projects() -> list[tuple[str, Project, Path]]:
    """Save the ladder into projects/: (file stem, project, path) for each."""
    written = []
    for stem, project in project_ladder():
        errors = [i.message for i in validate(project) if i.severity == "error"]
        if errors:
            raise SystemExit(f"{stem}: {errors[:3]}")
        path = PROJECTS_DIR / f"{stem}.db"
        path.unlink(missing_ok=True)
        save_project(project, path)
        written.append((stem, project, path))
    return written


def main() -> None:
    for _, _, path in write_projects():
        print(f"wrote {path}")


if __name__ == "__main__":
    main()
