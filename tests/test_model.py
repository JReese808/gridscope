"""Model defaults, single-field checks, and within-object checks (Design.md sections 5.1-5.6)."""

import re

import pytest
from pydantic import ValidationError

from gridsim.model import Bus, Generator, Line, Load, Project, Transformer

# Minimal valid keyword arguments for each model.
VALID = {
    Project: {"name": "p"},
    Bus: {"id": "b1", "name": "Bus 1", "nominal_kv": 13.8},
    Generator: {"id": "g1", "name": "Gen", "bus": "b1"},
    Load: {"id": "l1", "name": "Load", "bus": "b1"},
    Line: {
        "id": "L1", "name": "Line", "from_bus": "b1", "to_bus": "b2",
        "length_km": 1.0, "r_ohm_per_km": 0.1, "x_ohm_per_km": 0.4,
    },
    Transformer: {"id": "t1", "name": "Tx", "hv_bus": "b1", "lv_bus": "b2", "rating_mva": 10.0},
}


def make(model, **overrides):
    return model(**{**VALID[model], **overrides})


def test_defaults():
    p = make(Project)
    assert (p.base_mva, p.tolerance_mw, p.max_iterations) == (100, 0.001, 20)
    assert (p.v_min_pu, p.v_max_pu, p.loading_max_pct) == (0.95, 1.05, 100)
    assert p.buses == p.generators == p.loads == p.lines == p.transformers == []

    b = make(Bus)
    assert (b.is_slack, b.x, b.y) == (False, None, None)

    g = make(Generator)
    assert (g.p_mw, g.v_setpoint_pu, g.p_min_mw, g.p_max_mw, g.in_service) == (
        10, 1.0, None, None, True)

    ld = make(Load)
    assert (ld.p_mw, ld.power_factor, ld.in_service) == (10, 1.0, True)

    ln = make(Line)
    assert (ln.rating_mva, ln.in_service) == (None, True)

    t = make(Transformer)
    assert (t.z_pct, t.x_r, t.tap, t.tap_min, t.tap_max, t.in_service) == (
        8.0, 10, 1.0, 0.9, 1.1, True)


@pytest.mark.parametrize(
    ("model", "field", "value", "rule"),
    [
        (Project, "base_mva", 0, "greater than 0"),
        (Project, "tolerance_mw", 0, "greater than 0"),
        (Project, "max_iterations", 0, "greater than or equal to 1"),
        (Project, "loading_max_pct", -5, "greater than 0"),
        (Bus, "nominal_kv", 0, "greater than 0"),
        (Generator, "v_setpoint_pu", 0.79, "greater than or equal to 0.8"),
        (Generator, "v_setpoint_pu", 1.21, "less than or equal to 1.2"),
        (Load, "p_mw", -1, "greater than or equal to 0"),
        (Load, "power_factor", 0, "greater than 0"),
        (Load, "power_factor", 1.01, "less than or equal to 1"),
        (Line, "length_km", 0, "greater than 0"),
        (Line, "r_ohm_per_km", -0.1, "greater than or equal to 0"),
        (Line, "x_ohm_per_km", 0, "greater than 0"),
        (Line, "rating_mva", 0, "greater than 0"),
        (Transformer, "rating_mva", 0, "greater than 0"),
        (Transformer, "z_pct", 0, "greater than 0"),
        (Transformer, "x_r", 0, "greater than 0"),
    ],
)
def test_single_field_check_rejects_bad_value(model, field, value, rule):
    with pytest.raises(ValidationError) as exc:
        make(model, **{field: value})
    errors = exc.value.errors()
    assert len(errors) == 1
    assert errors[0]["loc"] == (field,)
    assert rule in errors[0]["msg"]


@pytest.mark.parametrize(
    ("model", "fields", "message"),
    [
        (Project, {"v_min_pu": 1.0, "v_max_pu": 1.0}, "v_min_pu (1.0) must be less than v_max_pu"),
        (Generator, {"p_min_mw": 6, "p_max_mw": 5}, "p_min_mw (6.0) must be at most p_max_mw"),
        (Transformer, {"tap_min": 1.1, "tap_max": 0.9}, "tap_min (1.1) must be less than tap_max"),
        (Transformer, {"tap": 1.2}, "tap (1.2) must be within tap_min-tap_max (0.9-1.1)"),
        (Transformer, {"tap": 0.85}, "tap (0.85) must be within tap_min-tap_max (0.9-1.1)"),
    ],
)
def test_within_object_check_rejects_bad_values(model, fields, message):
    with pytest.raises(ValidationError, match=re.escape(message)):
        make(model, **fields)


@pytest.mark.parametrize(
    ("model", "fields"),
    [
        (Generator, {"v_setpoint_pu": 0.8}),
        (Generator, {"v_setpoint_pu": 1.2}),
        (Generator, {"p_min_mw": 5, "p_max_mw": 5}),
        (Generator, {"p_min_mw": 5}),
        (Load, {"p_mw": 0}),
        (Load, {"power_factor": 1}),
        (Line, {"r_ohm_per_km": 0}),
        (Transformer, {"tap": 0.9}),
        (Transformer, {"tap": 1.1}),
    ],
)
def test_boundary_values_accepted(model, fields):
    make(model, **fields)


@pytest.mark.parametrize("model", list(VALID))
def test_unknown_field_rejected(model):
    with pytest.raises(ValidationError, match="Extra inputs are not permitted"):
        make(model, nmae="typo")


def test_required_field_missing():
    with pytest.raises(ValidationError) as exc:
        Bus(id="b1", name="Bus 1")
    assert exc.value.errors()[0]["loc"] == ("nominal_kv",)


def test_error_location_inside_project():
    with pytest.raises(ValidationError) as exc:
        Project(name="p", buses=[VALID[Bus], {**VALID[Bus], "id": "b2", "nominal_kv": -1}])
    assert exc.value.errors()[0]["loc"] == ("buses", 1, "nominal_kv")
