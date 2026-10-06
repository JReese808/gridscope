"""Reference grids against pandapower (Design.md section 8).

Every tests/cases/*.sql, plus t4, has a <case>.expected.json written by
tests/reference/generate_expected.py. Comparing needs no pandapower.
"""

import json
import math
from pathlib import Path

import pytest

from gridsim.api import Project, SolveOptions, solve

CASES_DIR = Path(__file__).parent / "cases"
CASES = sorted([p.stem for p in CASES_DIR.glob("*.sql")] + ["t4"])
# Tight enough that the solver tolerance is never what limits agreement.
OPTIONS = SolveOptions(tolerance_mw=1e-6, max_iterations=50)
# Section 8 tolerances, per result field.
TOLERANCE = {"v_pu": 1e-4, "angle_deg": 0.01, "p_from_mw": 0.01, "q_from_mvar": 0.01,
             "p_to_mw": 0.01, "q_to_mvar": 0.01, "p_mw": 0.01, "q_mvar": 0.01}


def as_pandapower_models_it(project: Project) -> Project:
    """The grid pandapower solves for `project` under the section 8.3 converter.

    Its LV-side tap also scales the transformer's series impedance by tap^2, which our section
    6.2 model does not (tests/reference/CLAUDE.md), so z_pct x tap^2 makes the two models
    identical. With tap 1.0 this changes nothing.
    """
    project = project.model_copy(deep=True)
    for tr in project.transformers:
        tr.z_pct *= tr.tap**2
    return project


def assert_matches(label, result, expected):
    """Every expected bus, branch and generator quantity within its section 8 tolerance."""
    failures = []
    for group in ("buses", "branches", "generators"):
        ours = {item.id: item for item in getattr(result, group)}
        want = expected[group]
        assert sorted(ours) == sorted(want), f"{label}: {group} {sorted(ours)} != {sorted(want)}"
        for element_id, quantities in want.items():
            for quantity, value in quantities.items():
                got = getattr(ours[element_id], quantity)
                if not abs(got - value) <= TOLERANCE[quantity]:
                    failures.append(f"{label} {element_id} {quantity}: got {got:.9f}, expected "
                                    f"{value:.9f} (tolerance {TOLERANCE[quantity]})")
    assert not failures, "\n".join(failures)


@pytest.mark.parametrize("case", CASES)
def test_matches_pandapower(load_case, case):
    expected = json.loads((CASES_DIR / f"{case}.expected.json").read_text())
    result = solve(as_pandapower_models_it(load_case(case)), OPTIONS)
    if not expected["converged"]:
        # pandapower cannot solve it either (T4): a clean failure with the mismatch reported.
        assert not result.converged, f"{case}: converged, but pandapower does not"
        assert result.max_mismatch_mw > OPTIONS.tolerance_mw
        return
    assert result.converged, f"{case}: not converged: {result.messages}"
    assert_matches(case, result, expected)


def test_tap_2bus_matches_closed_form_solution(load_case):
    """Our section 6.2 tap model, solved by hand (independent of pandapower's convention).

    tap_2bus.sql: a 69 kV slack at 1.03 pu feeds 12 MW at 0.9 pf on 13.8 kV through one
    20 MVA, 8 %Z, X/R 12 transformer on tap 0.95; 100 MVA base. The ideal ratio is on the HV
    side, so the series impedance z = R + jX sees E = tap x V1 at its HV end and the case is a
    line from a source E to the load S = P + jQ. With V2 = U at 0 deg the series current is
    conj(S) / U, so E U = U^2 + (RP + XQ) + j(XP - RQ) and
    |E|^2 U^2 = (U^2 + RP + XQ)^2 + (XP - RQ)^2, a quadratic in U^2 (take the high root).
    The HV end delivers E conj(I) = S + z |S|^2 / U^2.
    """
    tap, v1, base = 0.95, 1.03, 100
    z_mag = 0.08 * base / 20
    r = z_mag / math.sqrt(1 + 12**2)
    x = r * 12
    s = complex(12, 12 * math.tan(math.acos(0.9))) / base
    a = r * s.real + x * s.imag
    b = x * s.real - r * s.imag
    e2 = (tap * v1) ** 2
    u2 = (e2 - 2 * a + math.sqrt((e2 - 2 * a) ** 2 - 4 * (a**2 + b**2))) / 2
    s_from = (s + complex(r, x) * abs(s) ** 2 / u2) * base
    expected = {
        "buses": {"b1": {"v_pu": v1, "angle_deg": 0.0},
                  "b2": {"v_pu": math.sqrt(u2), "angle_deg": -math.degrees(math.atan2(b, u2 + a))}},
        "branches": {"t1": {"p_from_mw": s_from.real, "q_from_mvar": s_from.imag,
                            "p_to_mw": -s.real * base, "q_to_mvar": -s.imag * base}},
        "generators": {"g1": {"p_mw": s_from.real, "q_mvar": s_from.imag}},
    }

    result = solve(load_case("tap_2bus"), OPTIONS)
    assert result.converged
    assert_matches("tap_2bus (closed form)", result, expected)
