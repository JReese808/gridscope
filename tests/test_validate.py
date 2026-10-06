"""Pre-solve validation rules (Design.md section 7.4)."""

import pytest
from pydantic import ValidationError

from gridsim.api import Bus, Generator, Issue, Line, Load, Project, Transformer, validate


def bus(id_, kv=69.0, **fields):
    return Bus(id=id_, name=id_, nominal_kv=kv, **fields)


def gen(id_, bus_id, **fields):
    return Generator(id=id_, name=id_, bus=bus_id, **fields)


def load(id_, bus_id, **fields):
    return Load(id=id_, name=id_, bus=bus_id, **fields)


def line(id_, from_bus, to_bus, **fields):
    return Line(id=id_, name=id_, from_bus=from_bus, to_bus=to_bus, length_km=1.0,
                r_ohm_per_km=0.1, x_ohm_per_km=0.4, **fields)


def xfmr(id_, hv_bus, lv_bus, **fields):
    return Transformer(id=id_, name=id_, hv_bus=hv_bus, lv_bus=lv_bus, rating_mva=10.0, **fields)


def grid(**lists):
    """A clean three-bus grid; keyword arguments replace whole component lists.

    b1 (69 kV, slack, g1) --L1-- b2 (69 kV, load d2) --t1-- b3 (13.8 kV, load d3)
    """
    base = {
        "buses": [bus("b1", is_slack=True), bus("b2"), bus("b3", 13.8)],
        "generators": [gen("g1", "b1")],
        "loads": [load("d2", "b2"), load("d3", "b3")],
        "lines": [line("L1", "b1", "b2")],
        "transformers": [xfmr("t1", "b2", "b3")],
    }
    return Project(name="grid", **{**base, **lists})


def found(project, code):
    """(severity, element) of each issue with this code."""
    return [(i.severity, i.element) for i in validate(project) if i.code == code]


def messages(project, code):
    return [i.message for i in validate(project) if i.code == code]


def test_clean_grid_has_no_issues():
    assert validate(grid()) == []


@pytest.mark.parametrize("name", ["t1", "t2", "t3", "example"])
def test_fixture_grids_have_no_issues(load_case, name):
    assert validate(load_case(name)) == []


def test_issue_serializes_like_the_result_file():
    issue = Issue(severity="warning", code="z_pct_unusual", element="t1", message="m")
    assert issue.model_dump() == {
        "severity": "warning", "code": "z_pct_unusual", "element": "t1", "message": "m"}
    with pytest.raises(ValidationError):
        Issue(severity="info", code="x", element=None, message="m")


# Ids are unique across the project


def test_unique_ids_ok_when_only_names_repeat():
    project = grid(loads=[Load(id="d2", name="b2", bus="b2"), Load(id="d3", name="b2", bus="b3")])
    assert found(project, "duplicate_id") == []


def test_duplicate_ids_across_and_within_types():
    project = grid(
        loads=[load("b2", "b2"), load("d3", "b3")],  # same id as a bus
        lines=[line("L1", "b1", "b2"), line("L1", "b1", "b2")],  # two lines with one id
    )
    assert found(project, "duplicate_id") == [("error", "b2"), ("error", "L1")]
    assert messages(project, "duplicate_id")[0] == "Id 'b2' is used by 2 elements (bus, load)"


# Every bus reference points to an existing bus


def test_bus_references_ok():
    assert found(grid(), "unknown_bus") == []


@pytest.mark.parametrize(
    ("lists", "element", "field"),
    [
        ({"generators": [gen("g1", "b1"), gen("g2", "bx")]}, "g2", "bus"),
        ({"loads": [load("d2", "bx"), load("d3", "b3")]}, "d2", "bus"),
        ({"lines": [line("L1", "bx", "b2")]}, "L1", "from_bus"),
        ({"lines": [line("L1", "b1", "bx")]}, "L1", "to_bus"),
        ({"transformers": [xfmr("t1", "bx", "b3")]}, "t1", "hv_bus"),
        ({"transformers": [xfmr("t1", "b2", "bx")]}, "t1", "lv_bus"),
    ],
)
def test_dangling_bus_reference(lists, element, field):
    project = grid(**lists)
    assert found(project, "unknown_bus") == [("error", element)]
    assert f"{field} 'bx'" in messages(project, "unknown_bus")[0]


# A branch's two ends are different buses


def test_branch_ends_ok():
    assert found(grid(), "branch_same_bus") == []


@pytest.mark.parametrize(
    ("lists", "element"),
    [
        ({"lines": [line("L1", "b1", "b1")]}, "L1"),
        ({"transformers": [xfmr("t1", "b2", "b2")]}, "t1"),
    ],
)
def test_branch_to_itself(lists, element):
    project = grid(**lists)
    assert found(project, "branch_same_bus") == [("error", element)]
    # The self-loop is the only error on it; the kV order check skips it.
    assert found(project, "transformer_kv_order") == []


# A line's two buses have the same nominal_kv


def test_line_kv_ok():
    assert found(grid(), "line_kv_mismatch") == []


def test_line_kv_mismatch():
    project = grid(lines=[line("L1", "b1", "b2"), line("L2", "b1", "b3")])
    assert found(project, "line_kv_mismatch") == [("error", "L2")]
    assert messages(project, "line_kv_mismatch") == [
        "Line 'L2' connects buses at different voltages: 'b1' (69 kV) and 'b3' (13.8 kV)"]


def test_line_kv_skips_dangling_reference():
    assert found(grid(lines=[line("L1", "b1", "bx")]), "line_kv_mismatch") == []


# A transformer's hv_bus has a higher nominal_kv than its lv_bus


def test_transformer_kv_order_ok():
    assert found(grid(), "transformer_kv_order") == []


@pytest.mark.parametrize(
    ("transformers", "element"),
    [
        ([xfmr("t1", "b3", "b2")], "t1"),  # reversed: 13.8 kV on the HV side
        ([xfmr("t1", "b2", "b3"), xfmr("t2", "b1", "b2")], "t2"),  # equal: 69 / 69 kV
    ],
)
def test_transformer_kv_order(transformers, element):
    project = grid(transformers=transformers)
    assert found(project, "transformer_kv_order") == [("error", element)]


def test_transformer_kv_order_skips_dangling_reference():
    assert found(grid(transformers=[xfmr("t1", "bx", "b3")]), "transformer_kv_order") == []


# Exactly one slack bus, with an in-service generator

SLACK_CODES = ["no_slack_bus", "multiple_slack_buses", "slack_bus_no_generator"]


def test_slack_ok_with_one_in_service_generator():
    project = grid(generators=[gen("g0", "b1", in_service=False), gen("g1", "b1")])
    assert [i for i in validate(project) if i.code in SLACK_CODES] == []


def test_no_slack_bus():
    project = grid(buses=[bus("b1"), bus("b2"), bus("b3", 13.8)])
    assert found(project, "no_slack_bus") == [("error", None)]


def test_multiple_slack_buses():
    project = grid(buses=[bus("b1", is_slack=True), bus("b2", is_slack=True), bus("b3", 13.8)])
    assert found(project, "multiple_slack_buses") == [("error", "b1"), ("error", "b2")]
    assert found(project, "slack_bus_no_generator") == []  # only checked for a single slack


@pytest.mark.parametrize(
    "generators",
    [
        [],
        [gen("g1", "b1", in_service=False)],
        [gen("g2", "b2")],  # in service, but not on the slack bus
    ],
)
def test_slack_bus_without_in_service_generator(generators):
    project = grid(generators=generators)
    assert found(project, "slack_bus_no_generator") == [("error", "b1")]


# Every bus with a load or generator connects to the slack bus through in-service branches


def test_connectivity_ok_when_cut_off_equipment_is_out_of_service():
    project = grid(
        loads=[load("d2", "b2"), load("d3", "b3", in_service=False)],
        transformers=[xfmr("t1", "b2", "b3", in_service=False)],
    )
    assert found(project, "bus_not_connected") == []


def test_cut_off_buses_one_error_each():
    project = grid(
        buses=[bus("b1", is_slack=True), bus("b2"), bus("b3", 13.8), bus("b4", 13.8), bus("b5")],
        generators=[gen("g1", "b1"), gen("g5", "b5")],  # b5 has no branches at all
        loads=[load("d2", "b2"), load("d3", "b3"), load("d4", "b4")],
        lines=[line("L1", "b1", "b2"), line("L2", "b3", "b4")],
        transformers=[xfmr("t1", "b2", "b3", in_service=False)],  # cuts off b3-b4
    )
    assert found(project, "bus_not_connected") == [
        ("error", "b3"), ("error", "b4"), ("error", "b5")]


def test_connectivity_skipped_without_a_single_slack_bus():
    project = grid(
        buses=[bus("b1"), bus("b2"), bus("b3", 13.8)],
        transformers=[xfmr("t1", "b2", "b3", in_service=False)],
    )
    assert found(project, "bus_not_connected") == []


# A bus with no in-service equipment or branches


def test_bus_with_only_branches_is_used():
    project = grid(
        buses=[bus("b1", is_slack=True), bus("b2"), bus("b3", 13.8), bus("b4")],
        lines=[line("L1", "b1", "b2"), line("L2", "b2", "b4")],
    )
    assert found(project, "bus_excluded") == []


@pytest.mark.parametrize(
    ("loads", "lines"),
    [
        ([load("d2", "b2"), load("d3", "b3")], [line("L1", "b1", "b2")]),
        (
            [load("d2", "b2"), load("d3", "b3"), load("d4", "b4", in_service=False)],
            [line("L1", "b1", "b2"), line("L2", "b2", "b4", in_service=False)],
        ),
    ],
)
def test_bus_with_nothing_in_service_is_excluded(loads, lines):
    project = grid(
        buses=[bus("b1", is_slack=True), bus("b2"), bus("b3", 13.8), bus("b4")],
        loads=loads,
        lines=lines,
    )
    assert found(project, "bus_excluded") == [("warning", "b4")]


# Transformer z_pct outside 2-25%


@pytest.mark.parametrize("z_pct", [2.0, 25.0])
def test_z_pct_within_range(z_pct):
    assert found(grid(transformers=[xfmr("t1", "b2", "b3", z_pct=z_pct)]), "z_pct_unusual") == []


@pytest.mark.parametrize("z_pct", [1.9, 25.1])
def test_z_pct_unusual(z_pct):
    project = grid(transformers=[xfmr("t1", "b2", "b3", z_pct=z_pct)])
    assert found(project, "z_pct_unusual") == [("warning", "t1")]
    assert f"z_pct {z_pct}%" in messages(project, "z_pct_unusual")[0]


# Generators on one bus with different setpoints


@pytest.mark.parametrize(
    "generators",
    [
        [gen("g1", "b1", v_setpoint_pu=1.02), gen("g2", "b1", v_setpoint_pu=1.02)],
        [gen("g1", "b1", v_setpoint_pu=1.02), gen("g2", "b1", v_setpoint_pu=1.05,
                                                  in_service=False)],
        [gen("g1", "b1", v_setpoint_pu=1.02), gen("g2", "b2", v_setpoint_pu=1.05)],
    ],
)
def test_setpoints_ok(generators):
    assert found(grid(generators=generators), "setpoint_conflict") == []


def test_setpoint_conflict_flags_each_generator_not_used():
    project = grid(generators=[
        gen("g1", "b1", v_setpoint_pu=1.0),
        gen("g2", "b1", v_setpoint_pu=1.02),
        gen("g3", "b1", v_setpoint_pu=1.0),
    ])
    assert found(project, "setpoint_conflict") == [("warning", "g2")]
    assert messages(project, "setpoint_conflict") == [
        "Generator 'g2' on bus 'b1' has v_setpoint_pu 1.02, but 'g1' has 1; "
        "the first setpoint (1) is used"]


# validate never raises on a project that passed pydantic validation


def test_several_problems_do_not_raise():
    project = grid(buses=[bus("b1"), bus("b2"), bus("b3", 13.8)], lines=[line("L1", "b1", "bx")])
    codes = {i.code for i in validate(project)}
    assert {"unknown_bus", "no_slack_bus"} <= codes


def test_badly_broken_project_does_not_raise():
    project = Project(
        name="broken",
        buses=[bus("b1", is_slack=True), bus("b1", 13.8, is_slack=True), bus("g1")],
        generators=[gen("g1", "bx"), gen("g2", "b1", in_service=False)],
        loads=[load("d1", "by")],
        lines=[line("L1", "bx", "bx"), line("L2", "b1", "by", in_service=False)],
        transformers=[xfmr("t1", "bz", "b1", z_pct=40), xfmr("t1", "b1", "b1")],
    )
    codes = {i.code for i in validate(project)}
    assert {"duplicate_id", "unknown_bus", "branch_same_bus", "multiple_slack_buses",
            "bus_excluded", "z_pct_unusual"} <= codes


def test_empty_project_reports_missing_slack():
    issues = validate(Project(name="empty"))
    assert [(i.severity, i.code, i.element) for i in issues] == [("error", "no_slack_bus", None)]
