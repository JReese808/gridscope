"""Flows, losses, currents, loading, generator outputs, limit checks; builds the Result."""

import math
from typing import Literal

from pandapower import pandapowerNet
from pydantic import BaseModel

from gridsim.model import Project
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


def build_result(project: Project, net: pandapowerNet, state: SolveState,
                 issues: list[Issue]) -> Result:
    """Post-process a solve per Design.md 7.1 and run the 7.2 limit checks.

    `net` is to_pandapower(project) after run_load_flow; `issues` are validate()'s warnings. A
    non-converged state gives a Result with no numbers.
    """
    if not state.converged:
        return Result(converged=False, iterations=state.iterations, issues=list(issues), buses=[],
                      branches=[], generators=[], totals=None, violations=[], unchecked=[],
                      messages=list(state.messages))

    def res(element_id: str):
        table, i = net["gridsim_index"][element_id]
        return net[f"res_{table}"].loc[i]

    # pandapower leaves buses with no in-service path to the slack as NaN: excluded.
    buses = []
    for b in project.buses:
        r = res(b.id)
        if not math.isnan(r.vm_pu):
            buses.append(BusResult(id=b.id, v_pu=r.vm_pu, v_kv=r.vm_pu * b.nominal_kv,
                                   angle_deg=r.va_degree))
    solved = {b.id for b in buses}

    # (kind, element, from bus, rating, from and to column tags); lines, then transformers.
    ends = [("line", ln, ln.from_bus, ln.rating_mva, "from", "to") for ln in project.lines]
    ends += [("transformer", tr, tr.hv_bus, tr.rating_mva, "hv", "lv")
             for tr in project.transformers]
    branches = []
    for kind, element, from_bus, rating, f, t in ends:
        if not element.in_service or from_bus not in solved:
            continue  # a branch with one end solved has both ends solved
        r = res(element.id)
        s_f = complex(r[f"p_{f}_mw"], r[f"q_{f}_mvar"])  # MVA entering at the from end
        s_t = complex(r[f"p_{t}_mw"], r[f"q_{t}_mvar"])
        loss = s_f + s_t
        branches.append(BranchResult(
            id=element.id, kind=kind, p_from_mw=s_f.real, q_from_mvar=s_f.imag,
            p_to_mw=s_t.real, q_to_mvar=s_t.imag, loss_mw=loss.real, loss_mvar=loss.imag,
            i_from_a=r[f"i_{f}_ka"] * 1000, i_to_a=r[f"i_{t}_ka"] * 1000,
            loading_pct=None if rating is None else max(abs(s_f), abs(s_t)) / rating * 100))

    # Generation each bus supplies = its load - its net consumption (res_bus p_mw, q_mvar).
    # validate() has already required every in-service load and generator to sit on a solved bus.
    s_load = {}  # bus id -> MVA consumed
    for ld in project.loads:
        if ld.in_service:
            q_mvar = ld.p_mw * math.tan(math.acos(ld.power_factor))  # lagging, as in network.py
            s_load[ld.bus] = s_load.get(ld.bus, 0) + complex(ld.p_mw, q_mvar)

    in_service = [g for g in project.generators if g.in_service]
    on_bus = {}  # bus id -> its in-service generators, in list order
    for g in in_service:
        on_bus.setdefault(g.bus, []).append(g)
    slack_gens = on_bus[next(b.id for b in project.buses if b.is_slack)]
    generators = []
    for g in in_service:
        r = res(g.bus)
        s = s_load.get(g.bus, 0) - complex(r.p_mw, r.q_mvar)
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
            load_mw=sum(s.real for s in s_load.values()),
            load_mvar=sum(s.imag for s in s_load.values()),
            loss_mw=sum(br.loss_mw for br in branches),
            loss_mvar=sum(br.loss_mvar for br in branches),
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
