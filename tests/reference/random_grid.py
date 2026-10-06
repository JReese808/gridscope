"""Seeded random meshed grids for T5 (Design.md 8.2), written as fixed case scripts.

Run from the repo root to rewrite tests/cases/t5_<seed>.sql:
    .venv/bin/python -m tests.reference.random_grid
Then regenerate the expected results (tests/reference/CLAUDE.md).
"""

import random
from pathlib import Path

from gridsim.api import Bus, Generator, Line, Load, Project, Transformer, validate

CASES_DIR = Path(__file__).resolve().parent.parent / "cases"
SEEDS = (1, 2, 3, 5, 12)  # one and two levels, one and two transformers, 10 to 28 buses

# Per voltage level: (nominal kV, line length km, r ohm/km, x ohm/km, line ratings MVA,
# load MW, PV generator MW), each range a (low, high) pair.
HV = (138, (5, 50), (0.04, 0.12), (0.35, 0.5), (150, 200, 250), (5, 25), (20, 80))
MV = (34.5, (1, 6), (0.1, 0.3), (0.3, 0.45), (25, 35, 50), (0.5, 4), (3, 10))

# Columns written per table; the rest take their model defaults (tap 1.0 everywhere).
COLUMNS = {
    "bus": ("id", "name", "nominal_kv", "is_slack"),
    "generator": ("id", "name", "bus", "p_mw", "v_setpoint_pu", "in_service"),
    "load": ("id", "name", "bus", "p_mw", "power_factor", "in_service"),
    "line": ("id", "name", "from_bus", "to_bus", "length_km", "r_ohm_per_km", "x_ohm_per_km",
             "rating_mva", "in_service"),
    "transformer": ("id", "name", "hv_bus", "lv_bus", "rating_mva", "z_pct", "x_r",
                    "in_service"),
}


def random_grid(seed: int) -> Project:
    """A meshed grid of 10 to 28 buses: a 138 kV level and, for about half the seeds, a 34.5 kV
    level fed by one or two transformers (a loop across the levels when two).

    Each level is a random tree plus extra lines that close loops, one parallel line, and one
    out-of-service loop line. Also on purpose: one out-of-service load and generator, a bus
    with two loads, random line orientation, and loads allowed on PV buses. All taps are 1.0,
    because pandapower's tap model differs from ours (tests/reference/CLAUDE.md).
    """
    rng = random.Random(seed)

    def uniform(low_high, digits=3):
        return round(rng.uniform(*low_high), digits)

    two_levels = rng.random() < 0.5
    n_hv = rng.randint(6, 14) if two_levels else rng.randint(10, 20)
    n_mv = rng.randint(4, 14) if two_levels else 0
    buses = [Bus(id=f"b{i + 1}", name=f"b{i + 1}", nominal_kv=HV[0] if i < n_hv else MV[0],
                 is_slack=i == 0)
             for i in range(n_hv + n_mv)]
    hv_ids = [b.id for b in buses[:n_hv]]
    mv_ids = [b.id for b in buses[n_hv:]]
    level = {b.id: HV if b.nominal_kv == HV[0] else MV for b in buses}

    lines = []

    def add_line(a, b, in_service=True):
        _, length, r, x, ratings, _, _ = level[a]
        if rng.random() < 0.5:
            a, b = b, a
        k = len(lines) + 1
        lines.append(Line(id=f"L{k}", name=f"L{k}", from_bus=a, to_bus=b,
                          length_km=uniform(length, 1), r_ohm_per_km=uniform(r),
                          x_ohm_per_km=uniform(x), rating_mva=rng.choice(ratings),
                          in_service=in_service))

    for ids in (hv_ids, mv_ids):
        # Tree: each bus joins one of the three before it. Then about one loop per four buses.
        tree = [(ids[rng.randrange(max(0, i - 3), i)], ids[i]) for i in range(1, len(ids))]
        for a, b in tree:
            add_line(a, b)
        if len(ids) < 4:
            continue
        for _ in range(max(1, len(ids) // 4)):
            a, b = rng.sample(ids, 2)
            add_line(a, b)
        add_line(*rng.choice(tree))  # a parallel line
        a, b = rng.sample(ids, 2)
        add_line(a, b, in_service=False)  # a spare loop line; the tree keeps the level connected

    transformers = []
    if two_levels:
        for k in range(rng.randint(1, 2)):
            transformers.append(Transformer(
                id=f"T{k + 1}", name=f"T{k + 1}", hv_bus=rng.choice(hv_ids),
                lv_bus=rng.choice(mv_ids), rating_mva=rng.choice((40, 60)),
                z_pct=uniform((7, 10), 2), x_r=uniform((15, 25), 1)))

    others = [b.id for b in buses[1:]]
    pv = rng.sample(others, rng.randint(1, 3))
    generators = [Generator(id="g1", name="g1", bus="b1", v_setpoint_pu=uniform((1.0, 1.04)))]
    generators += [Generator(id=f"g{k + 2}", name=f"g{k + 2}", bus=bus_id,
                             p_mw=uniform(level[bus_id][6], 1),
                             v_setpoint_pu=uniform((0.99, 1.03)))
                   for k, bus_id in enumerate(pv)]
    spare = rng.choice([b for b in others if b not in pv])
    generators.append(Generator(id=f"g{len(generators) + 1}", name="spare", bus=spare,
                                p_mw=uniform(level[spare][6], 1), in_service=False))

    load_buses = [b for b in others if rng.random() < 0.8]
    load_buses += [rng.choice(load_buses)]  # a second load on one bus
    loads = [Load(id=f"d{k + 1}", name=f"d{k + 1}", bus=bus_id,
                  p_mw=uniform(level[bus_id][5], 1), power_factor=uniform((0.85, 0.99)))
             for k, bus_id in enumerate(load_buses)]
    rng.choice(loads).in_service = False

    return Project(name=f"T5 random grid, seed {seed}", buses=buses, generators=generators,
                   loads=loads, lines=lines, transformers=transformers)


def to_sql(project: Project, comment: str) -> str:
    """The project as a section 5.8 INSERT-only script."""
    out = [f"-- {comment}",
           f"INSERT INTO project (id, name, base_mva) VALUES "
           f"(1, {_sql(project.name)}, {_sql(project.base_mva)});"]
    tables = (("bus", project.buses), ("generator", project.generators),
              ("load", project.loads), ("line", project.lines),
              ("transformer", project.transformers))
    for table, items in tables:
        if not items:
            continue
        cols = COLUMNS[table]
        rows = ",\n".join(f"  ({', '.join(_sql(getattr(x, c)) for c in cols)})" for x in items)
        out.append(f"\nINSERT INTO {table} ({', '.join(cols)}) VALUES\n{rows};")
    return "\n".join(out) + "\n"


def _sql(value) -> str:
    if isinstance(value, str):
        return f"'{value}'"
    if isinstance(value, bool):
        return str(int(value))
    return repr(value)


def main() -> None:
    for seed in SEEDS:
        project = random_grid(seed)
        errors = [i.message for i in validate(project) if i.severity == "error"]
        if errors:
            raise SystemExit(f"seed {seed}: {errors}")
        comment = (f"T5: random meshed grid, seed {seed}, {len(project.buses)} buses. "
                   f"Written by tests/reference/random_grid.py.")
        path = CASES_DIR / f"t5_{seed}.sql"
        path.write_text(to_sql(project, comment))
        print(f"wrote {path}")


if __name__ == "__main__":
    main()
