"""Public solve() entry point (Design.md sections 4, 6.5, 7.3)."""

import json

import pytest

from gridsim.api import ProjectInvalidError, Result, SolveOptions, solve, validate


def test_t4_returns_not_converged_without_raising(load_case):
    project = load_case("t4")
    result = solve(project)
    assert not result.converged
    assert result.messages
    # Status only: no numbers from a solve that did not converge (section 6.5).
    assert (result.buses, result.branches, result.generators) == ([], [], [])
    assert (result.violations, result.unchecked, result.totals) == ([], [], None)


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
        "converged", "iterations", "issues", "buses", "branches", "generators", "totals",
        "violations", "unchecked", "messages",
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
