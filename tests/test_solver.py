"""Newton-Raphson solver (Design.md sections 6.3 to 6.5, 8.1, 8.2)."""

import copy
import math

import numpy as np
import pytest

from gridsim.network import Network, compile_network
from gridsim.solver import SolveOptions, run_newton_raphson
from gridsim.ybus import build_ybus

OPTIONS = SolveOptions()  # section 5.1 defaults: 0.001 MW, 20 iterations


def solve(network, options=OPTIONS):
    return run_newton_raphson(network, build_ybus(network)[0], options)


def mismatch(network, ybus, v):
    """The section 6.4 vector F and, per entry, its bus index: Re dS[pv+pq], then Im dS[pq]."""
    ds = v * np.conj(ybus @ v) - network.s_spec
    pvpq = np.concatenate([network.pv, network.pq])
    return np.concatenate([ds[pvpq].real, ds[network.pq].imag]), np.concatenate([pvpq, network.pq])


def hand_network(n, f, t, z, s_spec):
    """A Network built by hand with n buses: bus 0 is the slack at 1.0 pu, the rest are PQ."""
    m = len(f)
    return Network(
        base_mva=100.0,
        bus_ids=[f"b{i}" for i in range(n)],
        bus_index={f"b{i}": i for i in range(n)},
        nominal_kv=np.ones(n),
        y_sh=np.zeros(n, dtype=complex),
        s_spec=np.array(s_spec, dtype=complex),
        v_set=np.ones(n),
        slack=0,
        pv=np.array([], dtype=int),
        pq=np.arange(1, n),
        f=np.array(f, dtype=int),
        t=np.array(t, dtype=int),
        z=np.array(z, dtype=complex),
        tap=np.ones(m),
        rating_mva=np.full(m, np.nan),
        element_id=[f"k{k}" for k in range(m)],
        kind=["line"] * m,
    )


def test_t1_matches_analytic_two_bus_solution(load_case):
    state = solve(compile_network(load_case("t1")))
    assert state.converged
    assert 1 <= state.iterations <= 6
    assert state.max_mismatch_mw < OPTIONS.tolerance_mw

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

    assert state.V[0] == pytest.approx(1.0)
    assert abs(state.V[1]) == pytest.approx(math.sqrt(v2_sq), abs=1e-6)
    assert np.angle(state.V[1]) == pytest.approx(theta2, abs=1e-6)


@pytest.mark.parametrize("case", ["t2", "t3"])
def test_solution_satisfies_power_flow_equations(load_case, case):
    network = compile_network(load_case(case))
    ybus = build_ybus(network)[0]
    state = run_newton_raphson(network, ybus, OPTIONS)
    assert state.converged
    assert state.iterations <= 6  # section 6: usually three to six

    v = state.V
    ds = v * np.conj(ybus @ v) - network.s_spec
    tol = OPTIONS.tolerance_mw / network.base_mva
    pv, pq = network.pv, network.pq
    assert np.abs(ds[np.concatenate([pv, pq])].real).max() < tol  # P at PV and PQ buses
    assert np.abs(ds[pq].imag).max() < tol  # Q at PQ buses
    np.testing.assert_allclose(np.abs(v[pv]), network.v_set[pv])
    assert v[network.slack] == pytest.approx(network.v_set[network.slack])  # setpoint at 0 deg
    assert state.max_mismatch_mw < OPTIONS.tolerance_mw


def test_t4_fails_cleanly(load_case):
    t2, t4 = load_case("t2"), load_case("t4")
    assert [ld.p_mw for ld in t4.loads] == [5 * ld.p_mw for ld in t2.loads]

    network = compile_network(t4)
    state = solve(network)  # must not raise
    assert not state.converged
    assert math.isfinite(state.max_mismatch_mw)
    assert state.max_mismatch_mw > OPTIONS.tolerance_mw
    assert state.worst_bus in network.bus_ids
    assert np.isfinite(state.V).all()
    assert state.messages


def test_singular_jacobian_is_reported_not_raised():
    # b2 carries a load but has no branches, so its Jacobian row and column are all zero.
    network = hand_network(3, f=[0], t=[1], z=[0.01 + 0.05j], s_spec=[0, -0.1, -0.5])
    state = solve(network)
    assert not state.converged
    assert state.iterations == 0
    assert "singular" in " ".join(state.messages).lower()
    np.testing.assert_array_equal(state.V, np.ones(3))  # still the flat start
    assert state.max_mismatch_mw == pytest.approx(50)
    assert state.worst_bus == "b2"


def test_iteration_limit_stops_not_converged(load_case):
    network = compile_network(load_case("t2"))
    ybus = build_ybus(network)[0]
    state = run_newton_raphson(network, ybus, SolveOptions(max_iterations=1))
    assert not state.converged
    assert state.iterations == 1
    assert state.messages
    # The reported mismatch and worst bus belong to the returned voltages.
    f, rows = mismatch(network, ybus, state.V)
    k = np.argmax(np.abs(f))
    assert state.max_mismatch_mw == pytest.approx(abs(f[k]) * network.base_mva)
    assert state.max_mismatch_mw > OPTIONS.tolerance_mw
    assert state.worst_bus == network.bus_ids[rows[k]]


def test_already_converged_start_takes_zero_iterations(load_case):
    network = compile_network(load_case("t1"))
    network.s_spec[:] = 0  # no load: the flat start carries no current
    state = solve(network)
    assert state.converged
    assert state.iterations == 0
    assert state.max_mismatch_mw == 0
    np.testing.assert_array_equal(state.V, network.v_set)


def test_slack_only_grid_has_nothing_to_solve():
    state = solve(hand_network(1, f=[], t=[], z=[], s_spec=[0.3]))
    assert state.converged
    assert state.iterations == 0
    assert state.max_mismatch_mw == 0
    assert state.worst_bus == "b0"


@pytest.mark.parametrize("case", ["t3", "t4"])
def test_solver_does_not_mutate_its_inputs(load_case, case):
    network = compile_network(load_case(case))
    ybus = build_ybus(network)[0]
    network_before, ybus_before = copy.deepcopy(network), ybus.copy()
    run_newton_raphson(network, ybus, OPTIONS)
    for name, value in vars(network_before).items():
        if isinstance(value, np.ndarray):
            np.testing.assert_array_equal(getattr(network, name), value, err_msg=name)
    np.testing.assert_array_equal(ybus, ybus_before)
