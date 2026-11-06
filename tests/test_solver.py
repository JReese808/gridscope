"""pandapower load flow through the public solve() (Design.md sections 6.2 to 6.5, 8.1)."""

import math

import pytest

from gridsim.api import Bus, Generator, Load, Project, SolveOptions, Transformer, solve
from gridsim.network import to_pandapower
from gridsim.solver import run_load_flow


def mk(model, id, **fields):
    """A model instance named after its id."""
    return model(id=id, name=id, **fields)


def test_t1_matches_analytic_two_bus_solution(load_case):
    result = solve(load_case("t1"))
    assert result.converged
    assert 1 <= result.iterations <= 6

    # Independent two-bus solution from the t1.sql values: 69 kV, 100 MVA base, 10 km of
    # 0.1 + j0.4 ohm/km, a 20 MW load at 0.9 pf on b2, slack b1 at 1.0 pu and 0 deg.
    # With V2 as the angle reference, V1 = V2 + (R + jX)(P - jQ) / V2, so
    # V1 V2 = V2^2 + (RP + XQ) + j(XP - RQ), and |V1|^2 V2^2 = (V2^2 + RP + XQ)^2 + (XP - RQ)^2:
    # a quadratic in V2^2 whose larger root is the normal operating point.
    z_base = 69**2 / 100
    r, x = 10 * 0.1 / z_base, 10 * 0.4 / z_base
    p = 20 / 100
    q = p * math.tan(math.acos(0.9))
    v1 = 1.0
    b = 2 * (r * p + x * q) - v1**2
    c = (r**2 + x**2) * (p**2 + q**2)
    v2_sq = (-b + math.sqrt(b**2 - 4 * c)) / 2
    theta2 = -math.atan2(x * p - r * q, v2_sq + r * p + x * q)  # V1 leads V2 by this angle

    b1, b2 = result.buses
    assert (b1.v_pu, b1.angle_deg) == pytest.approx((1.0, 0.0))
    assert b2.v_pu == pytest.approx(math.sqrt(v2_sq), abs=1e-6)
    assert b2.angle_deg == pytest.approx(math.degrees(theta2), abs=1e-4)


def test_no_load_tap_gives_lv_voltage_tap_times_hv():
    # Section 6.2: the tap is an ideal ratio on the HV side, so with no load LV = tap x HV.
    project = Project(
        name="p",
        buses=[mk(Bus, "hv", nominal_kv=69, is_slack=True), mk(Bus, "lv", nominal_kv=13.8)],
        generators=[mk(Generator, "g1", bus="hv", v_setpoint_pu=1.02)],
        transformers=[mk(Transformer, "t1", hv_bus="hv", lv_bus="lv", rating_mva=10, tap=1.05)],
    )
    result = solve(project)
    assert result.converged
    hv, lv = result.buses
    assert lv.v_pu == pytest.approx(1.05 * hv.v_pu)
    assert lv.angle_deg == pytest.approx(hv.angle_deg)


def test_t4_stops_at_the_iteration_limit_without_raising(load_case):
    net = to_pandapower(load_case("t4"))
    state = run_load_flow(net, SolveOptions(max_iterations=12))
    assert not state.converged
    assert state.iterations == 12
    assert state.messages == ["Not converged: reached the iteration limit of 12."]


def test_slack_only_grid():
    project = Project(
        name="p",
        buses=[mk(Bus, "b1", nominal_kv=69, is_slack=True)],
        generators=[mk(Generator, "g1", bus="b1")],
        loads=[mk(Load, "d1", bus="b1", p_mw=5, power_factor=0.8)],
    )
    result = solve(project)
    assert result.converged
    assert result.branches == []
    (g1,) = result.generators
    assert (g1.p_mw, g1.q_mvar) == pytest.approx((5, 3.75))  # 5 x tan(acos(0.8))
