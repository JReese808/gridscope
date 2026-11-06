"""Conversion of a project into a pandapower net (Design.md sections 6.1, 6.3)."""

import pytest

from gridsim.api import solve
from gridsim.model import Bus, Generator, Line, Load, Project
from gridsim.network import to_pandapower


def mk(model, id, **fields):
    """A model instance named after its id."""
    return model(id=id, name=id, **fields)


def two_bus(generators):
    """b1 (slack) --L1-- b2 (10 MW load), with the given generators."""
    return Project(
        name="p",
        buses=[mk(Bus, "b1", nominal_kv=69, is_slack=True), mk(Bus, "b2", nominal_kv=69)],
        generators=generators,
        loads=[mk(Load, "d2", bus="b2", p_mw=10)],
        lines=[mk(Line, "L1", from_bus="b1", to_bus="b2", length_km=10, r_ohm_per_km=0.1,
                  x_ohm_per_km=0.4)],
    )


def test_slack_generator_becomes_the_ext_grid():
    # g0 is out of service, so g1 is the first in-service generator on the slack bus.
    net = to_pandapower(two_bus([
        mk(Generator, "g0", bus="b1", in_service=False),
        mk(Generator, "g1", bus="b1"),
        mk(Generator, "g2", bus="b1"),
        mk(Generator, "g3", bus="b2"),
    ]))
    index = net["gridsim_index"]
    assert [index[g][0] for g in ["g0", "g1", "g2", "g3"]] == ["gen", "ext_grid", "gen", "gen"]
    assert net.ext_grid.loc[index["g1"][1], "name"] == "g1"
    assert not net.gen.loc[index["g0"][1], "in_service"]


def test_first_setpoint_holds_every_generator_on_its_bus():
    # pandapower refuses different setpoints on one bus; the first in-service one wins.
    project = two_bus([
        mk(Generator, "g0", bus="b1", v_setpoint_pu=1.05, in_service=False),
        mk(Generator, "g1", bus="b1", v_setpoint_pu=1.0),
        mk(Generator, "g2", bus="b1", v_setpoint_pu=1.03),
        mk(Generator, "g3", bus="b2", p_mw=2, v_setpoint_pu=1.02),
        mk(Generator, "g4", bus="b2", p_mw=2, v_setpoint_pu=1.04),
    ])
    result = solve(project)
    assert result.converged
    assert [b.v_pu for b in result.buses] == pytest.approx([1.0, 1.02])
    conflicts = [i.element for i in result.issues if i.code == "setpoint_conflict"]
    assert conflicts == ["g2", "g4"]
