"""Flows, losses, currents, loading, generator outputs, limit checks; builds the Result."""

import math
from typing import Literal

import numpy as np
from pydantic import BaseModel

from gridsim.model import Project
from gridsim.network import Network
from gridsim.solver import SolveState
from gridsim.validate import Issue

# Float rounding can put |V| of a PV bus a hair past its setpoint; a setpoint on a voltage
# limit must not be flagged.
V_LIMIT_SLACK_PU = 1e-9


class BusResult(BaseModel):
    id: str
    v_pu: float
    v_kv: float  # actual kV: v_pu x nominal_kv
    angle_deg: float


class BranchResult(BaseModel):
    """End flows are positive from the bus into the branch (Design.md 3.5). The from end is a
    line's from_bus or a transformer's hv_bus."""

    id: str
    kind: Literal["line", "transformer"]
    p_from_mw: float
    q_from_mvar: float
    p_to_mw: float
    q_to_mvar: float
    loss_mw: float  # p_from_mw + p_to_mw
    loss_mvar: float  # q_from_mvar + q_to_mvar
    i_from_a: float
    i_to_a: float
    loading_pct: float | None  # None when the branch has no rating


class GeneratorResult(BaseModel):
    id: str
    p_mw: float  # produced
    q_mvar: float  # produced; negative when absorbing


class Totals(BaseModel):
    gen_mw: float
    gen_mvar: float
    load_mw: float
    load_mvar: float
    loss_mw: float
    loss_mvar: float


class Violation(BaseModel):
    kind: Literal["voltage_low", "voltage_high", "overload", "gen_p_low", "gen_p_high"]
    element: str  # bus, branch or generator id
    value: float  # v_pu for voltage, loading_pct for overload, p_mw for the generator kinds
    limit: float  # the setting crossed, in the same unit as value


class Result(BaseModel):
    """One solve (Design.md 7.3). Numbers are unrounded; display code rounds.

    A Result always comes from a solve that ran. When `converged` is False the solve has no
    numbers (Design.md 6.5): buses, branches, generators, violations and unchecked are empty,
    totals is None, and messages say why it stopped.

    Only buses reachable from the slack and in-service branches and generators on them appear.
    `issues` holds validate()'s warnings, then any raised here (q_split_equally).
    `unchecked` lists the ids of in-service branches with no rating.
    """

    converged: bool
    iterations: int
    issues: list[Issue]
    buses: list[BusResult]
    branches: list[BranchResult]
    generators: list[GeneratorResult]
    totals: Totals | None  # None when not converged
    violations: list[Violation]
    unchecked: list[str]
    messages: list[str]  # from the solver: why it stopped


def build_result(project: Project, network: Network,
                 ybus: tuple[np.ndarray, np.ndarray, np.ndarray], state: SolveState,
                 issues: list[Issue]) -> Result:
    """Post-process a solve per Design.md 7.1 and run the 7.2 limit checks.

    `ybus` is build_ybus(network); `issues` are validate()'s warnings. A non-converged state
    gives a Result with no numbers.
    """
    if not state.converged:
        return Result(converged=False, iterations=state.iterations, issues=list(issues), buses=[],
                      branches=[], generators=[], totals=None, violations=[], unchecked=[],
                      messages=list(state.messages))
    ybus_matrix, yf, yt = ybus
    base, v, f, t = network.base_mva, state.V, network.f, network.t
    vm = np.abs(v)

    buses = [
        BusResult(id=bus_id, v_pu=m, v_kv=m * kv, angle_deg=a)
        for bus_id, m, kv, a in zip(network.bus_ids, vm.tolist(), network.nominal_kv.tolist(),
                                    np.degrees(np.angle(v)).tolist(), strict=True)
    ]

    s_f = v[f] * np.conj(yf @ v) * base  # MVA entering each branch at its f end
    s_t = v[t] * np.conj(yt @ v) * base
    loss = s_f + s_t
    i_f = np.abs(s_f) * 1000 / (math.sqrt(3) * vm[f] * network.nominal_kv[f])  # A
    i_t = np.abs(s_t) * 1000 / (math.sqrt(3) * vm[t] * network.nominal_kv[t])
    loading = np.maximum(np.abs(s_f), np.abs(s_t)) / network.rating_mva * 100  # NaN if unrated
    branches = [
        BranchResult(id=id_, kind=kind, p_from_mw=sf.real, q_from_mvar=sf.imag,
                     p_to_mw=st.real, q_to_mvar=st.imag, loss_mw=ls.real, loss_mvar=ls.imag,
                     i_from_a=i_from, i_to_a=i_to, loading_pct=None if math.isnan(pct) else pct)
        for id_, kind, sf, st, ls, i_from, i_to, pct in zip(
            network.element_id, network.kind, s_f.tolist(), s_t.tolist(), loss.tolist(),
            i_f.tolist(), i_t.tolist(), loading.tolist(), strict=True)
    ]

    # Generation each bus supplies = calculated injection + its load. compile_network has
    # already required every in-service load and generator to sit on a network bus.
    s_load = np.zeros(len(v), dtype=complex)  # MVA consumed per bus
    for ld in project.loads:
        if ld.in_service:
            q_mvar = ld.p_mw * math.tan(math.acos(ld.power_factor))  # lagging, as in network.py
            s_load[network.bus_index[ld.bus]] += complex(ld.p_mw, q_mvar)
    s_gen = (v * np.conj(ybus_matrix @ v) * base + s_load).tolist()

    in_service = [g for g in project.generators if g.in_service]
    on_bus = {}  # bus id -> its in-service generators, in list order
    for g in in_service:
        on_bus.setdefault(g.bus, []).append(g)
    slack_gens = on_bus[network.bus_ids[network.slack]]
    generators = []
    for g in in_service:
        s = s_gen[network.bus_index[g.bus]]
        p_mw = g.p_mw  # PV generators and the other slack generators keep their p_mw
        if g is slack_gens[0]:
            p_mw = s.real - sum(other.p_mw for other in slack_gens[1:])
        generators.append(GeneratorResult(id=g.id, p_mw=p_mw, q_mvar=s.imag / len(on_bus[g.bus])))
    q_split = [
        Issue(severity="warning", code="q_split_equally", element=bus_id,
              message=f"Bus '{bus_id}' has {len(gens)} in-service generators "
                      f"({', '.join(g.id for g in gens)}); its reactive power is split equally")
        for bus_id, gens in on_bus.items()
        if len(gens) > 1
    ]

    return Result(
        converged=state.converged,
        iterations=state.iterations,
        issues=[*issues, *q_split],
        buses=buses,
        branches=branches,
        generators=generators,
        totals=Totals(
            gen_mw=sum(g.p_mw for g in generators),
            gen_mvar=sum(g.q_mvar for g in generators),
            load_mw=float(s_load.real.sum()),
            load_mvar=float(s_load.imag.sum()),
            loss_mw=float(loss.real.sum()),
            loss_mvar=float(loss.imag.sum()),
        ),
        violations=_violations(project, buses, branches, generators),
        unchecked=[br.id for br in branches if br.loading_pct is None],
        messages=list(state.messages),
    )


def _violations(project: Project, buses: list[BusResult], branches: list[BranchResult],
                generators: list[GeneratorResult]) -> list[Violation]:
    """Section 7.2 limit checks: bus voltages, then rated branch loading, then generator P."""
    out = []
    for b in buses:
        if b.v_pu < project.v_min_pu - V_LIMIT_SLACK_PU:
            out.append(Violation(kind="voltage_low", element=b.id, value=b.v_pu,
                                 limit=project.v_min_pu))
        elif b.v_pu > project.v_max_pu + V_LIMIT_SLACK_PU:
            out.append(Violation(kind="voltage_high", element=b.id, value=b.v_pu,
                                 limit=project.v_max_pu))
    for br in branches:
        if br.loading_pct is not None and br.loading_pct > project.loading_max_pct:
            out.append(Violation(kind="overload", element=br.id, value=br.loading_pct,
                                 limit=project.loading_max_pct))
    limits = {g.id: g for g in project.generators}
    for gr in generators:
        g = limits[gr.id]
        if g.p_min_mw is not None and gr.p_mw < g.p_min_mw:
            out.append(Violation(kind="gen_p_low", element=g.id, value=gr.p_mw,
                                 limit=g.p_min_mw))
        elif g.p_max_mw is not None and gr.p_mw > g.p_max_mw:
            out.append(Violation(kind="gen_p_high", element=g.id, value=gr.p_mw,
                                 limit=g.p_max_mw))
    return out
