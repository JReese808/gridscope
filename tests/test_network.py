"""Per-unit compilation into a Network (Design.md sections 3.4, 6.1, 6.3)."""

import copy
import math

import numpy as np
import pytest

from gridsim.model import Bus, Generator, Line, Load, Project, Transformer
from gridsim.network import compile_network


def mk(model, id, **fields):
    """A model instance named after its id."""
    return model(id=id, name=id, **fields)


def test_line_per_unit_on_from_bus_base():
    # 230 kV at 100 MVA: Z_base = 230^2 / 100 = 529 ohm. 100 km at 0.4 ohm/km = 40 ohm.
    net = compile_network(Project(
        name="p", base_mva=100,
        buses=[mk(Bus, "b1", nominal_kv=230, is_slack=True), mk(Bus, "b2", nominal_kv=230)],
        generators=[mk(Generator, "g1", bus="b1")],
        lines=[mk(Line, "L1", from_bus="b1", to_bus="b2", length_km=100,
                  r_ohm_per_km=0.05, x_ohm_per_km=0.4)],
    ))
    assert net.z[0] == pytest.approx(complex(5, 40) / 529)
    assert net.z[0].imag == pytest.approx(0.0756, abs=1e-4)
    assert (net.f[0], net.t[0], net.tap[0]) == (0, 1, 1.0)
    assert net.element_id == ["L1"]
    assert net.kind == ["line"]
    assert math.isnan(net.rating_mva[0])  # no rating


def test_transformer_nameplate_to_system_base():
    # LV bus listed first, so f (the HV bus) is index 1 and t (the LV bus) is index 0.
    net = compile_network(Project(
        name="p", base_mva=100,
        buses=[mk(Bus, "lv", nominal_kv=4.16), mk(Bus, "hv", nominal_kv=13.8, is_slack=True)],
        generators=[mk(Generator, "g1", bus="hv")],
        transformers=[mk(Transformer, "t1", hv_bus="hv", lv_bus="lv", rating_mva=10,
                         z_pct=6, x_r=10, tap=1.05)],
    ))
    z = net.z[0]
    assert abs(z) == pytest.approx(0.6)
    assert z.real == pytest.approx(0.6 / math.sqrt(101))
    assert z.imag == pytest.approx(10 * z.real)
    assert (net.f[0], net.t[0], net.tap[0], net.rating_mva[0]) == (1, 0, 1.05, 10)
    assert net.kind == ["transformer"]


def test_generators_and_loads_on_one_bus_aggregate():
    net = compile_network(Project(
        name="p", base_mva=50,
        buses=[mk(Bus, "b1", nominal_kv=13.8, is_slack=True), mk(Bus, "b2", nominal_kv=13.8)],
        generators=[
            mk(Generator, "g1", bus="b1", p_mw=2),
            mk(Generator, "g2", bus="b2", p_mw=5),
            mk(Generator, "g3", bus="b2", p_mw=3),
        ],
        loads=[
            mk(Load, "l1", bus="b2", p_mw=10, power_factor=0.8),  # Q = 7.5 MVAr
            mk(Load, "l2", bus="b2", p_mw=4),  # unity pf, Q = 0
        ],
        lines=[mk(Line, "L1", from_bus="b1", to_bus="b2", length_km=1,
                  r_ohm_per_km=0.1, x_ohm_per_km=0.1)],
    ))
    assert net.s_spec[1] == pytest.approx(complex(5 + 3 - 10 - 4, -7.5) / 50)
    assert net.s_spec[0] == pytest.approx(2 / 50)  # slack generator P kept; the solver ignores it
    assert net.base_mva == 50


def out_of_service_project():
    """b1-b2-b3 energized; b4 has only out-of-service equipment; b5-b6 is a dead island."""
    return Project(
        name="p",
        buses=[
            mk(Bus, "b1", nominal_kv=13.8, is_slack=True),
            mk(Bus, "b2", nominal_kv=13.8),
            mk(Bus, "b3", nominal_kv=4.16),
            mk(Bus, "b4", nominal_kv=13.8),
            mk(Bus, "b5", nominal_kv=13.8),
            mk(Bus, "b6", nominal_kv=13.8),
            mk(Bus, "b7", nominal_kv=4.16),
        ],
        generators=[
            mk(Generator, "g0", bus="b1", v_setpoint_pu=1.1, in_service=False),
            mk(Generator, "g1", bus="b1", v_setpoint_pu=1.02),
            mk(Generator, "g2", bus="b2", p_mw=5, in_service=False),
            mk(Generator, "g4", bus="b4", in_service=False),
        ],
        loads=[
            mk(Load, "l1", bus="b2", p_mw=3),
            mk(Load, "l2", bus="b2", p_mw=7, in_service=False),
            mk(Load, "l7", bus="b7", in_service=False),
        ],
        lines=[
            mk(Line, "L1", from_bus="b1", to_bus="b2", length_km=1,
               r_ohm_per_km=0.1, x_ohm_per_km=0.1),
            mk(Line, "L4", from_bus="b1", to_bus="b4", length_km=1,
               r_ohm_per_km=0.1, x_ohm_per_km=0.1, in_service=False),
            mk(Line, "L56", from_bus="b5", to_bus="b6", length_km=1,
               r_ohm_per_km=0.1, x_ohm_per_km=0.1),
        ],
        transformers=[
            mk(Transformer, "t1", hv_bus="b2", lv_bus="b3", rating_mva=5),
            mk(Transformer, "t7", hv_bus="b2", lv_bus="b7", rating_mva=5, in_service=False),
        ],
    )


def test_out_of_service_components_excluded():
    net = compile_network(out_of_service_project())
    assert net.element_id == ["L1", "t1"]
    assert net.s_spec[1] == pytest.approx(-3 / 100)  # only l1; g2 and l2 are out of service
    assert (net.slack, net.pv.tolist(), net.pq.tolist()) == (0, [], [1, 2])  # g2 off: b2 is PQ
    assert net.v_set[0] == 1.02  # the first in-service generator's setpoint, not g0's


def test_unconnected_buses_dropped_from_index():
    # b4 and b7 have only out-of-service equipment; b5-b6 is an island with nothing on it.
    net = compile_network(out_of_service_project())
    assert net.bus_ids == ["b1", "b2", "b3"]
    assert net.bus_index == {"b1": 0, "b2": 1, "b3": 2}
    assert net.nominal_kv.tolist() == [13.8, 13.8, 4.16]
    assert len(net.s_spec) == len(net.v_set) == len(net.y_sh) == 3
    assert (net.f.tolist(), net.t.tolist()) == ([0, 1], [1, 2])


def test_t3_bus_types_and_setpoints(load_case):
    project = load_case("t3")
    project.generators[0].v_setpoint_pu = 1.02  # g1, utility on slack b1
    project.generators[1].v_setpoint_pu = 1.03  # g2, gas turbine on b2
    project.generators.append(mk(Generator, "g3", bus="b2", p_mw=1, v_setpoint_pu=0.98))
    net = compile_network(project)
    assert net.slack == 0
    assert net.pv.tolist() == [1]
    assert net.pq.tolist() == [2, 3]
    assert net.v_set.tolist() == [1.02, 1.03, 1.0, 1.0]  # first setpoint on b2 wins
    q_l1 = 3 * math.tan(math.acos(0.85))
    assert net.s_spec[1] == pytest.approx(complex(4 + 1 - 3, -q_l1) / 100)
    assert net.s_spec[2] == 0  # b3 has only branches: PQ with zero net power


def test_deepcopy_is_independent(load_case):
    net = compile_network(load_case("t2"))
    original = copy.deepcopy(net)
    clone = copy.deepcopy(net)
    clone.z[0] = 99j
    clone.s_spec[:] = 0
    clone.v_set[0] = 0.5
    clone.pq[0] = 0
    clone.f[0] = 3
    clone.rating_mva[0] = 1
    clone.bus_ids.append("x")
    clone.bus_index["x"] = 4
    clone.element_id[0] = "x"
    for name in ["z", "s_spec", "v_set", "pq", "f", "rating_mva"]:
        np.testing.assert_array_equal(getattr(net, name), getattr(original, name))
    assert net.bus_ids == original.bus_ids
    assert net.bus_index == original.bus_index
    assert net.element_id == original.element_id


@pytest.mark.parametrize(
    ("case", "bus_ids", "element_ids", "pv", "pq"),
    [
        ("t1", ["b1", "b2"], ["L1"], [], [1]),
        ("t2", ["b1", "b2", "b3", "b4"], ["lA", "lB", "lC", "t1"], [], [1, 2, 3]),
        ("t3", ["b1", "b2", "b3", "b4"], ["c1", "t1", "t2"], [1], [2, 3]),
        ("example", ["b1", "b3", "b4"], ["lB", "t1"], [], [1, 2]),
    ],
)
def test_reference_cases_compile(load_case, case, bus_ids, element_ids, pv, pq):
    net = compile_network(load_case(case))
    n, m = len(bus_ids), len(element_ids)
    assert net.bus_ids == bus_ids
    assert net.element_id == element_ids
    assert (net.slack, net.pv.tolist(), net.pq.tolist()) == (0, pv, pq)
    for name, size, kind in [
        ("nominal_kv", n, "f"), ("y_sh", n, "c"), ("s_spec", n, "c"), ("v_set", n, "f"),
        ("f", m, "i"), ("t", m, "i"), ("z", m, "c"), ("tap", m, "f"), ("rating_mva", m, "f"),
    ]:
        array = getattr(net, name)
        assert array.shape == (size,), name
        assert array.dtype.kind == kind, name
    assert net.pv.dtype.kind == net.pq.dtype.kind == "i"
    assert not net.y_sh.any()  # no shunts in Phase 1
    assert len(net.kind) == m
