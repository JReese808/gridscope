"""Public solve() entry point (Design.md sections 4, 6.5, 7.3)."""

import json
import math

import pytest

from gridsim.api import ProjectInvalidError, Result, SolveOptions, solve, validate


def test_t4_returns_not_converged_without_raising(load_case):
    project = load_case("t4")
    result = solve(project)
    assert not result.converged
    assert math.isfinite(result.max_mismatch_mw)
    assert result.max_mismatch_mw > project.tolerance_mw
    assert result.worst_mismatch_bus in [b.id for b in result.buses]
    assert result.messages
    # The full result is still built from the last voltages (section 6.5).
    assert [b.id for b in result.buses] == ["b1", "b2", "b3", "b4"]
    assert [br.id for br in result.branches] == ["lA", "lB", "lC", "t1"]
    assert [g.id for g in result.generators] == ["g1"]


def test_validation_error_raises_before_solving(load_case):
    project = load_case("t2")
    project.buses[0].is_slack = False  # no slack bus: compile_network could not run
    with pytest.raises(ProjectInvalidError) as excinfo:
        solve(project)
    issues = excinfo.value.issues
    assert issues == validate(project)
    assert [(i.severity, i.code) for i in issues] == [("error", "no_slack_bus")]
    assert "no slack bus" in str(excinfo.value).lower()


def test_validation_warnings_travel_in_result(load_case):
    project = load_case("t2")
    project.transformers[0].z_pct = 30
    result = solve(project)
    assert result.converged
    assert [(i.severity, i.code, i.element) for i in result.issues] == [
        ("warning", "z_pct_unusual", "t1")
    ]


def test_result_json_round_trip(load_case):
    project = load_case("t2")
    project.lines[0].rating_mva = None  # a null loading_pct and an unchecked branch
    result = solve(project)
    text = result.model_dump_json()
    assert Result.model_validate_json(text) == result
    data = json.loads(text)
    assert list(data) == [
        "converged", "iterations", "max_mismatch_mw", "worst_mismatch_bus", "issues", "buses",
        "branches", "generators", "totals", "violations", "unchecked", "messages",
    ]
    assert data["branches"][0]["loading_pct"] is None
    assert data["unchecked"] == ["lA"]


def test_options_override_project_settings(load_case):
    result = solve(load_case("t2"), SolveOptions(max_iterations=1))
    assert not result.converged
    assert result.iterations == 1


def test_default_options_come_from_project(load_case):
    project = load_case("t2")
    project.max_iterations = 1
    result = solve(project)
    assert (result.converged, result.iterations) == (False, 1)

    project.max_iterations = 20
    project.tolerance_mw = 1000  # the flat start is already within 1000 MW
    result = solve(project)
    assert (result.converged, result.iterations) == (True, 0)
