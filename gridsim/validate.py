"""Cross-object checks before solving (Design.md section 7.4); returns a list of issues.

`validate` never raises on a project that passed pydantic validation: when a prerequisite
fails (a dangling bus reference, no single slack bus), dependent rules skip the affected parts.
"""

from collections import deque
from typing import Literal

from pydantic import BaseModel

from gridsim.model import Project

Z_PCT_RANGE = (2.0, 25.0)  # usual nameplate band; outside it is likely a typo or the wrong base

# Project list field -> element kind, for messages.
_KINDS = {
    "buses": "bus",
    "generators": "generator",
    "loads": "load",
    "lines": "line",
    "transformers": "transformer",
}


class Issue(BaseModel):
    severity: Literal["error", "warning"]
    code: str  # snake_case, stable
    element: str | None  # id of the offending element; None when no single element applies
    message: str


def validate(project: Project) -> list[Issue]:
    """Run every section 7.4 rule. Errors stop the solve; warnings travel with the result."""
    return [
        *_check_unique_ids(project),
        *_check_bus_references(project),
        *_check_branch_ends(project),
        *_check_line_kv(project),
        *_check_transformer_kv(project),
        *_check_slack(project),
        *_check_connectivity(project),
        *_check_excluded_buses(project),
        *_check_z_pct(project),
        *_check_setpoints(project),
    ]


def _error(code: str, element: str | None, message: str) -> Issue:
    return Issue(severity="error", code=code, element=element, message=message)


def _warning(code: str, element: str | None, message: str) -> Issue:
    return Issue(severity="warning", code=code, element=element, message=message)


def _branches(project: Project) -> list[tuple[str, str, str, str, bool]]:
    """(kind, id, first bus, second bus, in_service) for every line and transformer."""
    return [("Line", ln.id, ln.from_bus, ln.to_bus, ln.in_service) for ln in project.lines] + [
        ("Transformer", t.id, t.hv_bus, t.lv_bus, t.in_service) for t in project.transformers
    ]


def _buses_with_equipment(project: Project) -> set[str]:
    """Ids of buses with an in-service generator or load."""
    return {e.bus for e in [*project.generators, *project.loads] if e.in_service}


def _slack_buses(project: Project) -> list[str]:
    return [b.id for b in project.buses if b.is_slack]


def _check_unique_ids(project: Project) -> list[Issue]:
    kinds: dict[str, list[str]] = {}  # id -> kind of each element using it
    for field, kind in _KINDS.items():
        for element in getattr(project, field):
            kinds.setdefault(element.id, []).append(kind)
    return [
        _error("duplicate_id", id_, f"Id '{id_}' is used by {len(k)} elements ({', '.join(k)})")
        for id_, k in kinds.items()
        if len(k) > 1
    ]


def _check_bus_references(project: Project) -> list[Issue]:
    refs = [("Generator", g.id, "bus", g.bus) for g in project.generators]
    refs += [("Load", ld.id, "bus", ld.bus) for ld in project.loads]
    for ln in project.lines:
        refs += [("Line", ln.id, "from_bus", ln.from_bus), ("Line", ln.id, "to_bus", ln.to_bus)]
    for t in project.transformers:
        refs += [("Transformer", t.id, "hv_bus", t.hv_bus),
                 ("Transformer", t.id, "lv_bus", t.lv_bus)]
    bus_ids = {b.id for b in project.buses}
    return [
        _error("unknown_bus", id_, f"{kind} '{id_}' {field} '{bus}' is not a bus in the project")
        for kind, id_, field, bus in refs
        if bus not in bus_ids
    ]


def _check_branch_ends(project: Project) -> list[Issue]:
    return [
        _error("branch_same_bus", id_, f"{kind} '{id_}' connects bus '{a}' to itself")
        for kind, id_, a, b, _ in _branches(project)
        if a == b
    ]


def _check_line_kv(project: Project) -> list[Issue]:
    kv = {b.id: b.nominal_kv for b in project.buses}
    issues = []
    for ln in project.lines:
        if ln.from_bus not in kv or ln.to_bus not in kv:
            continue  # dangling reference, reported by _check_bus_references
        kv_from, kv_to = kv[ln.from_bus], kv[ln.to_bus]
        if kv_from != kv_to:
            issues.append(_error(
                "line_kv_mismatch", ln.id,
                f"Line '{ln.id}' connects buses at different voltages: "
                f"'{ln.from_bus}' ({kv_from:g} kV) and '{ln.to_bus}' ({kv_to:g} kV)",
            ))
    return issues


def _check_transformer_kv(project: Project) -> list[Issue]:
    kv = {b.id: b.nominal_kv for b in project.buses}
    issues = []
    for t in project.transformers:
        if t.hv_bus not in kv or t.lv_bus not in kv or t.hv_bus == t.lv_bus:
            continue  # reported by _check_bus_references or _check_branch_ends
        if kv[t.hv_bus] <= kv[t.lv_bus]:
            issues.append(_error(
                "transformer_kv_order", t.id,
                f"Transformer '{t.id}' hv_bus '{t.hv_bus}' ({kv[t.hv_bus]:g} kV) must have a "
                f"higher nominal_kv than lv_bus '{t.lv_bus}' ({kv[t.lv_bus]:g} kV)",
            ))
    return issues


def _check_slack(project: Project) -> list[Issue]:
    slack = _slack_buses(project)
    if not slack:
        return [_error("no_slack_bus", None, "No slack bus; mark exactly one bus as slack")]
    if len(slack) > 1:
        return [
            _error("multiple_slack_buses", b,
                   f"Bus '{b}' is one of {len(slack)} slack buses ({', '.join(slack)}); "
                   "exactly one is allowed")
            for b in slack
        ]
    if not any(g.in_service and g.bus == slack[0] for g in project.generators):
        return [_error("slack_bus_no_generator", slack[0],
                       f"Slack bus '{slack[0]}' has no in-service generator")]
    return []


def _check_connectivity(project: Project) -> list[Issue]:
    """Breadth-first search from the slack bus over in-service branches."""
    slack = _slack_buses(project)
    if len(slack) != 1:
        return []  # reported by _check_slack
    neighbors: dict[str, list[str]] = {b.id: [] for b in project.buses}
    for _, _, a, b, in_service in _branches(project):
        if in_service and a in neighbors and b in neighbors:  # skip dangling references
            neighbors[a].append(b)
            neighbors[b].append(a)
    reached = {slack[0]}
    queue = deque(slack)
    while queue:
        for nb in neighbors[queue.popleft()]:
            if nb not in reached:
                reached.add(nb)
                queue.append(nb)
    with_equipment = _buses_with_equipment(project)
    return [
        _error("bus_not_connected", b.id,
               f"Bus '{b.id}' has in-service equipment but no in-service path to "
               f"slack bus '{slack[0]}'")
        for b in project.buses
        if b.id in with_equipment and b.id not in reached
    ]


def _check_excluded_buses(project: Project) -> list[Issue]:
    used = _buses_with_equipment(project)
    for _, _, a, b, in_service in _branches(project):
        if in_service:
            used |= {a, b}
    return [
        _warning("bus_excluded", b.id,
                 f"Bus '{b.id}' has no in-service equipment or branches; "
                 "it is excluded from the solve")
        for b in project.buses
        if b.id not in used
    ]


def _check_z_pct(project: Project) -> list[Issue]:
    lo, hi = Z_PCT_RANGE
    return [
        _warning("z_pct_unusual", t.id,
                 f"Transformer '{t.id}' z_pct {t.z_pct:g}% is outside the usual {lo:g}-{hi:g}%; "
                 "check for a typo or the wrong base")
        for t in project.transformers
        if not lo <= t.z_pct <= hi
    ]


def _check_setpoints(project: Project) -> list[Issue]:
    first = {}  # bus id -> first in-service generator on it
    issues = []
    for g in project.generators:
        if not g.in_service:
            continue
        f = first.setdefault(g.bus, g)
        if g.v_setpoint_pu != f.v_setpoint_pu:
            issues.append(_warning(
                "setpoint_conflict", g.id,
                f"Generator '{g.id}' on bus '{g.bus}' has v_setpoint_pu {g.v_setpoint_pu:g}, "
                f"but '{f.id}' has {f.v_setpoint_pu:g}; the first setpoint "
                f"({f.v_setpoint_pu:g}) is used",
            ))
    return issues
