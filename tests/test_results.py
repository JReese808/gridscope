"""Results and limit checks (Design.md sections 3.5, 7.1, 7.2, 8.1)."""

import cmath
import math

import pytest

from gridsim.api import Bus, Generator, Line, Load, Project, Transformer, solve


def mk(model, id, **fields):
    """A model instance named after its id."""
    return model(id=id, name=id, **fields)


def by_id(items):
    return {item.id: item for item in items}


@pytest.mark.parametrize("case", ["t1", "t2", "t3"])
def test_power_balance_closes(load_case, case):
    project = load_case(case)
    result = solve(project)
    assert result.converged
    t = result.totals
    assert abs(t.gen_mw - t.load_mw - t.loss_mw) < project.tolerance_mw
    assert abs(t.gen_mvar - t.load_mvar - t.loss_mvar) < project.tolerance_mw
    assert t.loss_mw > 0
    # Totals are the sums of the per-element results.
    assert t.gen_mw == pytest.approx(sum(g.p_mw for g in result.generators))
    assert t.gen_mvar == pytest.approx(sum(g.q_mvar for g in result.generators))
    assert t.load_mw == pytest.approx(sum(ld.p_mw for ld in project.loads))
    assert t.loss_mw == pytest.approx(sum(br.loss_mw for br in result.branches))
    assert t.loss_mvar == pytest.approx(sum(br.loss_mvar for br in result.branches))


@pytest.mark.parametrize("case", ["t1", "t2", "t3"])
def test_branch_loss_is_sum_of_end_flows(load_case, case):
    result = solve(load_case(case))
    assert result.branches
    for br in result.branches:
        assert br.loss_mw == pytest.approx(br.p_from_mw + br.p_to_mw, abs=1e-12)
        assert br.loss_mvar == pytest.approx(br.q_from_mvar + br.q_to_mvar, abs=1e-12)
        assert br.p_from_mw * br.p_to_mw < 0  # power enters at one end and leaves at the other


def test_t1_current_and_loading_by_hand(load_case):
    # t1.sql: 69 kV, 100 MVA base, 10 km of 0.1 + j0.4 ohm/km rated 60 MVA, 20 MW at 0.9 pf.
    result = solve(load_case("t1"))
    assert [b.id for b in result.buses] == ["b1", "b2"]
    for b in result.buses:
        assert b.v_kv == pytest.approx(b.v_pu * 69)
    b1, b2 = result.buses
    assert (b1.v_pu, b1.angle_deg) == (1.0, 0.0)
    v1 = cmath.rect(b1.v_pu, math.radians(b1.angle_deg))
    v2 = cmath.rect(b2.v_pu, math.radians(b2.angle_deg))

    z = complex(0.1, 0.4) * 10 / (69**2 / 100)  # pu
    i = (v1 - v2) / z  # pu series current, from b1 to b2
    i_base_a = 100e6 / (math.sqrt(3) * 69e3)  # 100 MVA at 69 kV, in A
    s_from = v1 * i.conjugate() * 100  # MVA entering at b1
    s_to = -v2 * i.conjugate() * 100  # MVA entering at b2 (negative: it leaves)

    (line,) = result.branches
    assert (line.id, line.kind) == ("L1", "line")
    assert line.i_from_a == pytest.approx(abs(i) * i_base_a)
    assert line.i_to_a == pytest.approx(abs(i) * i_base_a)  # no shunt: same current both ends
    assert line.loading_pct == pytest.approx(abs(s_from) / 60 * 100)  # |S_from| > |S_to|
    assert (line.p_from_mw, line.q_from_mvar) == pytest.approx((s_from.real, s_from.imag))
    assert (line.p_to_mw, line.q_to_mvar) == pytest.approx((s_to.real, s_to.imag))
    assert line.loss_mw == pytest.approx(abs(i) ** 2 * z.real * 100)
    assert line.loss_mvar == pytest.approx(abs(i) ** 2 * z.imag * 100)
    assert line.p_to_mw == pytest.approx(-20, abs=1e-3)  # the load, within the tolerance

    (g1,) = result.generators
    assert (g1.p_mw, g1.q_mvar) == pytest.approx((s_from.real, s_from.imag))


def test_generator_split_on_slack_and_pv_buses():
    # g0 is out of service, so g1 is the first in-service slack generator and absorbs the rest.
    project = Project(
        name="p",
        buses=[mk(Bus, "b1", nominal_kv=69, is_slack=True), mk(Bus, "b2", nominal_kv=69),
               mk(Bus, "b3", nominal_kv=69)],
        generators=[
            mk(Generator, "g0", bus="b1", p_mw=50, in_service=False),
            mk(Generator, "g1", bus="b1", p_mw=999),  # ignored: it absorbs the balance
            mk(Generator, "g2", bus="b1", p_mw=5),
            mk(Generator, "g3", bus="b3", p_mw=3),
            mk(Generator, "g4", bus="b3", p_mw=4),
        ],
        loads=[mk(Load, "d1", bus="b1", p_mw=2, power_factor=0.8),
               mk(Load, "d2", bus="b2", p_mw=30, power_factor=0.9)],
        lines=[mk(Line, "L1", from_bus="b1", to_bus="b2", length_km=10, r_ohm_per_km=0.1,
                  x_ohm_per_km=0.4),
               mk(Line, "L2", from_bus="b2", to_bus="b3", length_km=10, r_ohm_per_km=0.1,
                  x_ohm_per_km=0.4)],
    )
    result = solve(project)
    assert result.converged
    gens = by_id(result.generators)
    assert list(gens) == ["g1", "g2", "g3", "g4"]

    # Slack bus: g2 keeps its p_mw; g1 supplies the rest of the bus total (injection + load).
    assert gens["g2"].p_mw == 5
    l1, l2 = by_id(result.branches)["L1"], by_id(result.branches)["L2"]
    slack_p = l1.p_from_mw + 2  # b1 injects only into L1, plus its own 2 MW load
    slack_q = l1.q_from_mvar + 1.5  # d1 draws 2 x tan(acos(0.8)) = 1.5 MVAr
    assert gens["g1"].p_mw == pytest.approx(slack_p - 5)
    assert gens["g1"].q_mvar == pytest.approx(slack_q / 2)
    assert gens["g2"].q_mvar == gens["g1"].q_mvar

    # PV bus: each generator keeps its p_mw; Q is split equally.
    assert (gens["g3"].p_mw, gens["g4"].p_mw) == (3, 4)
    assert gens["g3"].q_mvar == pytest.approx(l2.q_to_mvar / 2)  # b3 has no load
    assert gens["g4"].q_mvar == gens["g3"].q_mvar

    assert [(i.severity, i.code, i.element) for i in result.issues] == [
        ("warning", "q_split_equally", "b1"),
        ("warning", "q_split_equally", "b3"),
    ]


def violations_grid():
    """Triggers every violation kind once with non-default limits; L2 has no rating.

    b1 (slack, g1 at 1.06 pu, p_max 10) --L1 (rated 20 MVA)-- b2 (40 MW load, sags)
    b1 --L2 (unrated)-- b3 (PV at 1.03 pu, g2 at 2 MW, p_min 5)
    """
    return Project(
        name="violations", v_min_pu=0.97, v_max_pu=1.04, loading_max_pct=90,
        buses=[mk(Bus, "b1", nominal_kv=69, is_slack=True), mk(Bus, "b2", nominal_kv=69),
               mk(Bus, "b3", nominal_kv=69)],
        generators=[mk(Generator, "g1", bus="b1", v_setpoint_pu=1.06, p_max_mw=10),
                    mk(Generator, "g2", bus="b3", p_mw=2, v_setpoint_pu=1.03, p_min_mw=5,
                       p_max_mw=20)],
        loads=[mk(Load, "d2", bus="b2", p_mw=40, power_factor=0.9)],
        lines=[mk(Line, "L1", from_bus="b1", to_bus="b2", length_km=60, r_ohm_per_km=0.1,
                  x_ohm_per_km=0.4, rating_mva=20),
               mk(Line, "L2", from_bus="b1", to_bus="b3", length_km=10, r_ohm_per_km=0.1,
                  x_ohm_per_km=0.4)],
    )


def test_every_violation_kind_and_unchecked():
    result = solve(violations_grid())
    assert result.converged
    assert [(v.kind, v.element, v.limit) for v in result.violations] == [
        ("voltage_high", "b1", 1.04),
        ("voltage_low", "b2", 0.97),
        ("overload", "L1", 90),
        ("gen_p_high", "g1", 10),  # the slack generator
        ("gen_p_low", "g2", 5),
    ]
    value = {v.element: v.value for v in result.violations}
    buses, branches, gens = by_id(result.buses), by_id(result.branches), by_id(result.generators)
    assert value["b1"] == buses["b1"].v_pu == 1.06
    assert value["b2"] == buses["b2"].v_pu < 0.97
    assert value["L1"] == branches["L1"].loading_pct > 90
    assert value["g1"] == gens["g1"].p_mw > 10
    assert value["g2"] == gens["g2"].p_mw == 2

    assert result.unchecked == ["L2"]
    assert branches["L2"].loading_pct is None


def test_values_on_a_limit_are_not_violations():
    # b3 is a PV bus held exactly at v_max_pu. Here |V| at b3 computes to 1.0400000000000003;
    # that float rounding must not flag it.
    project = violations_grid()
    g2 = project.generators[1]
    g2.v_setpoint_pu = 1.04
    g2.p_mw = g2.p_min_mw = 6
    result = solve(project)
    assert by_id(result.buses)["b3"].v_pu == pytest.approx(1.04)
    assert "b3" not in [v.element for v in result.violations]
    assert "g2" not in [v.element for v in result.violations]


def test_t3_violations(load_case):
    result = solve(load_case("t3"))
    assert result.converged
    assert result.violations == []
    assert result.unchecked == []


def test_out_of_service_elements_are_left_out():
    # L2, t1, g2, g3, d2b and d3 are out of service; b3 is left with nothing in service.
    project = Project(
        name="p",
        buses=[mk(Bus, "b1", nominal_kv=69, is_slack=True), mk(Bus, "b2", nominal_kv=69),
               mk(Bus, "b3", nominal_kv=13.8)],
        generators=[mk(Generator, "g1", bus="b1"),
                    mk(Generator, "g2", bus="b2", in_service=False),
                    mk(Generator, "g3", bus="b3", in_service=False)],
        loads=[mk(Load, "d2", bus="b2", p_mw=10),
               mk(Load, "d2b", bus="b2", p_mw=7, in_service=False),
               mk(Load, "d3", bus="b3", in_service=False)],
        lines=[mk(Line, "L1", from_bus="b1", to_bus="b2", length_km=5, r_ohm_per_km=0.1,
                  x_ohm_per_km=0.4, rating_mva=50),
               mk(Line, "L2", from_bus="b1", to_bus="b2", length_km=5, r_ohm_per_km=0.1,
                  x_ohm_per_km=0.4, in_service=False)],  # unrated, but not in service
        transformers=[mk(Transformer, "t1", hv_bus="b2", lv_bus="b3", rating_mva=10,
                         in_service=False)],
    )
    result = solve(project)
    assert result.converged
    assert [b.id for b in result.buses] == ["b1", "b2"]
    assert [br.id for br in result.branches] == ["L1"]
    assert [g.id for g in result.generators] == ["g1"]
    assert result.unchecked == []
    assert result.totals.load_mw == 10
    assert [(i.code, i.element) for i in result.issues] == [("bus_excluded", "b3")]
