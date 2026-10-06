"""Bus admittance matrix and branch-end matrices (Design.md section 6.2)."""

import numpy as np
import pytest

from gridsim.network import Network, compile_network
from gridsim.ybus import build_ybus

# z = 0.03 + 0.04j pu, so by hand y = 1/z = (0.03 - 0.04j) / (0.03^2 + 0.04^2) = 12 - 16j.
Z = 0.03 + 0.04j
Y = 12 - 16j


def hand_network(n, f, t, z, tap=None, y_sh=None):
    """A Network built by hand with n buses; only the Ybus inputs (f, t, z, tap, y_sh) matter."""
    m = len(f)
    return Network(
        base_mva=100.0,
        bus_ids=[f"b{i}" for i in range(n)],
        bus_index={f"b{i}": i for i in range(n)},
        nominal_kv=np.ones(n),
        y_sh=np.zeros(n, dtype=complex) if y_sh is None else np.array(y_sh, dtype=complex),
        s_spec=np.zeros(n, dtype=complex),
        v_set=np.ones(n),
        slack=0,
        pv=np.array([], dtype=int),
        pq=np.arange(1, n),
        f=np.array(f, dtype=int),
        t=np.array(t, dtype=int),
        z=np.array(z, dtype=complex),
        tap=np.ones(m) if tap is None else np.array(tap, dtype=float),
        rating_mva=np.full(m, np.nan),
        element_id=[f"k{k}" for k in range(m)],
        kind=["line"] * m,
    )


def incidence(network):
    """Branch-bus incidence matrices Cf and Ct, (m, n): Cf[k, f[k]] = 1 and Ct[k, t[k]] = 1."""
    m, n = len(network.f), len(network.bus_ids)
    cf = np.zeros((m, n))
    ct = np.zeros((m, n))
    cf[np.arange(m), network.f] = 1
    ct[np.arange(m), network.t] = 1
    return cf, ct


def test_two_bus_line_matches_hand_calculation():
    ybus, yf, yt = build_ybus(hand_network(2, f=[0], t=[1], z=[Z]))
    assert 1 / Z == pytest.approx(Y)
    np.testing.assert_allclose(ybus, [[Y, -Y], [-Y, Y]])
    np.testing.assert_allclose(yf, [[Y, -Y]])
    np.testing.assert_allclose(yt, [[-Y, Y]])


def test_transformer_tap_stamps():
    a = 1.05
    ybus, yf, yt = build_ybus(hand_network(2, f=[0], t=[1], z=[Z], tap=[a]))
    np.testing.assert_allclose(ybus, [[a**2 * Y, -a * Y], [-a * Y, Y]])
    np.testing.assert_allclose(yf, [[a**2 * Y, -a * Y]])
    np.testing.assert_allclose(yt, [[-a * Y, Y]])


def test_no_load_tap_gives_lv_voltage_tap_times_hv():
    # HV bus 0 at 1 pu, 0 deg; LV bus 1 carries no load, so the current entering the branch
    # at the LV end is zero: Yt[0, 0] V_hv + Yt[0, 1] V_lv = 0. The LV row of Ybus says the same.
    ybus, _, yt = build_ybus(hand_network(2, f=[0], t=[1], z=[Z], tap=[1.05]))
    v_hv = 1.0 + 0j
    v_lv = -yt[0, 0] * v_hv / yt[0, 1]
    assert v_lv == pytest.approx(1.05 * v_hv)
    assert -ybus[1, 0] * v_hv / ybus[1, 1] == pytest.approx(1.05 * v_hv)


@pytest.mark.parametrize("case", ["t2", "t3"])
def test_ybus_symmetric_when_all_taps_are_one(load_case, case):
    network = compile_network(load_case(case))
    assert (network.tap == 1.0).all()
    ybus, _, _ = build_ybus(network)
    np.testing.assert_array_equal(ybus, ybus.T)


def test_off_nominal_tap_keeps_ybus_symmetric_but_unbalances_diagonal():
    # The stamps put -a*y on both off-diagonals, so a real tap keeps Ybus symmetric.
    # Only the from-end diagonal changes: Y_ff = a^2 y while Y_tt = y.
    ybus, _, _ = build_ybus(hand_network(2, f=[0], t=[1], z=[Z], tap=[1.1]))
    np.testing.assert_array_equal(ybus, ybus.T)
    assert ybus[0, 0] != pytest.approx(ybus[1, 1])
    assert ybus[0, 0] + ybus[0, 1] != pytest.approx(0)  # row sum is no longer zero


def test_ybus_consistent_with_branch_end_matrices(load_case):
    # T2 with an off-nominal tap on its transformer and arbitrary shunts on every bus.
    rng = np.random.default_rng(0)
    network = compile_network(load_case("t2"))
    network.tap[network.kind.index("transformer")] = 1.05
    n = len(network.bus_ids)
    network.y_sh = rng.normal(size=n) + 1j * rng.normal(size=n)
    ybus, yf, yt = build_ybus(network)
    cf, ct = incidence(network)
    v = rng.uniform(0.9, 1.1, n) * np.exp(1j * rng.uniform(-0.5, 0.5, n))
    np.testing.assert_allclose(ybus @ v, cf.T @ (yf @ v) + ct.T @ (yt @ v) + network.y_sh * v)


def test_bus_shunt_lands_on_diagonal():
    y_sh = [0, 0.2 - 0.5j]
    ybus, yf, yt = build_ybus(hand_network(2, f=[0], t=[1], z=[Z], y_sh=y_sh))
    np.testing.assert_allclose(ybus, [[Y, -Y], [-Y, Y + y_sh[1]]])
    np.testing.assert_allclose(yf, [[Y, -Y]])  # branch-end matrices carry no shunt
    np.testing.assert_allclose(yt, [[-Y, Y]])


def test_parallel_branches_add():
    z2 = 0.1j  # y2 = -10j
    ybus, yf, yt = build_ybus(hand_network(2, f=[0, 0], t=[1, 1], z=[Z, z2]))
    y = Y - 10j
    np.testing.assert_allclose(ybus, [[y, -y], [-y, y]])
    np.testing.assert_allclose(yf, [[Y, -Y], [-10j, 10j]])  # still one row per branch
    np.testing.assert_allclose(yt, [[-Y, Y], [10j, -10j]])


@pytest.mark.parametrize("case", ["t1", "t2", "t3", "example"])
def test_reference_cases_shapes_and_dtypes(load_case, case):
    network = compile_network(load_case(case))
    n, m = len(network.bus_ids), len(network.f)
    ybus, yf, yt = build_ybus(network)
    assert ybus.shape == (n, n)
    assert yf.shape == yt.shape == (m, n)
    assert ybus.dtype == yf.dtype == yt.dtype == np.complex128
