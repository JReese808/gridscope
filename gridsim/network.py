"""Compile a project into a per-unit Network: bus index, bus types, power, branch arrays."""

import math
from collections import defaultdict, deque
from dataclasses import dataclass

import numpy as np

from gridsim.model import Line, Project, Transformer


@dataclass
class Network:
    """Per-unit arrays for one solve (Design.md 6.1, 6.3). n buses, m branches.

    Buses are those reachable from the slack over in-service branches, in project list order.
    Branches are the in-service lines, then the in-service transformers, each in list order.
    """

    base_mva: float
    bus_ids: list[str]  # (n,)
    bus_index: dict[str, int]  # bus id -> index
    nominal_kv: np.ndarray  # float (n,), kV
    y_sh: np.ndarray  # complex (n,), pu shunt admittance; all zero in Phase 1
    s_spec: np.ndarray  # complex (n,), pu specified injection (generation - load)
    v_set: np.ndarray  # float (n,), pu setpoint for slack and PV buses; 1.0 on PQ buses
    slack: int  # slack bus index
    pv: np.ndarray  # int, PV bus indices in bus order
    pq: np.ndarray  # int, PQ bus indices in bus order
    f: np.ndarray  # int (m,), from bus index; the HV bus for a transformer
    t: np.ndarray  # int (m,), to bus index; the LV bus for a transformer
    z: np.ndarray  # complex (m,), pu series impedance on the system base
    tap: np.ndarray  # float (m,), off-nominal ratio on the f side; 1.0 for lines
    rating_mva: np.ndarray  # float (m,), MVA; NaN where there is no rating
    element_id: list[str]  # (m,)
    kind: list[str]  # (m,), "line" or "transformer"


def compile_network(project: Project) -> Network:
    """Compile a project that has passed validate() with no errors."""
    base = project.base_mva
    lines = [ln for ln in project.lines if ln.in_service]
    transformers = [tr for tr in project.transformers if tr.in_service]

    # Step 1: index the buses reachable from the slack, in list order. This also drops buses
    # with nothing in service and dead islands, which would make the Jacobian singular.
    slack_id = next(b.id for b in project.buses if b.is_slack)
    ends = [(ln.from_bus, ln.to_bus) for ln in lines]
    ends += [(tr.hv_bus, tr.lv_bus) for tr in transformers]
    reachable = _reachable(slack_id, ends)
    buses = [b for b in project.buses if b.id in reachable]
    index = {b.id: i for i, b in enumerate(buses)}
    n = len(buses)
    # A branch with one end reachable has both ends reachable.
    lines = [ln for ln in lines if ln.from_bus in index]
    transformers = [tr for tr in transformers if tr.hv_bus in index]

    # Step 6 and section 6.3: net injection per bus; the first in-service generator sets v_set.
    s_mva = np.zeros(n, dtype=complex)
    v_set = np.ones(n)
    has_gen = np.zeros(n, dtype=bool)
    for g in project.generators:
        if g.in_service:
            i = index[g.bus]
            s_mva[i] += g.p_mw
            if not has_gen[i]:
                v_set[i] = g.v_setpoint_pu
                has_gen[i] = True
    for ld in project.loads:
        if ld.in_service:
            q_mvar = ld.p_mw * math.tan(math.acos(ld.power_factor))  # lagging
            s_mva[index[ld.bus]] -= complex(ld.p_mw, q_mvar)

    slack = index[slack_id]
    not_slack = np.arange(n) != slack
    kv_of = {b.id: b.nominal_kv for b in buses}
    return Network(
        base_mva=base,
        bus_ids=[b.id for b in buses],
        bus_index=index,
        nominal_kv=np.array([b.nominal_kv for b in buses], dtype=float),
        y_sh=np.zeros(n, dtype=complex),
        s_spec=s_mva / base,
        v_set=v_set,
        slack=slack,
        pv=np.flatnonzero(has_gen & not_slack),
        pq=np.flatnonzero(~has_gen & not_slack),
        # Steps 2-4: one set of branch arrays.
        f=np.array([index[ln.from_bus] for ln in lines]
                   + [index[tr.hv_bus] for tr in transformers], dtype=int),
        t=np.array([index[ln.to_bus] for ln in lines]
                   + [index[tr.lv_bus] for tr in transformers], dtype=int),
        z=np.array([_line_z(ln, kv_of[ln.from_bus], base) for ln in lines]
                   + [_transformer_z(tr, base) for tr in transformers], dtype=complex),
        tap=np.array([1.0] * len(lines) + [tr.tap for tr in transformers], dtype=float),
        rating_mva=np.array([math.nan if ln.rating_mva is None else ln.rating_mva for ln in lines]
                            + [tr.rating_mva for tr in transformers], dtype=float),
        element_id=[ln.id for ln in lines] + [tr.id for tr in transformers],
        kind=["line"] * len(lines) + ["transformer"] * len(transformers),
    )


def _line_z(line: Line, kv: float, base_mva: float) -> complex:
    """Section 6.1 step 2: line ohms to pu on the base of its from_bus (nominal kV `kv`)."""
    z_base = kv**2 / base_mva
    return complex(line.r_ohm_per_km, line.x_ohm_per_km) * line.length_km / z_base


def _transformer_z(tr: Transformer, base_mva: float) -> complex:
    """Section 6.1 step 3: nameplate %Z on its own rating to pu on the system base."""
    z_mag = tr.z_pct / 100 * base_mva / tr.rating_mva
    r = z_mag / math.sqrt(1 + tr.x_r**2)
    return complex(r, r * tr.x_r)


def _reachable(start: str, ends: list[tuple[str, str]]) -> set[str]:
    """Bus ids connected to `start` through the branches `ends` (breadth-first search)."""
    neighbors = defaultdict(list)
    for a, b in ends:
        neighbors[a].append(b)
        neighbors[b].append(a)
    seen = {start}
    queue = deque([start])
    while queue:
        for other in neighbors[queue.popleft()]:
            if other not in seen:
                seen.add(other)
                queue.append(other)
    return seen
