"""UI server API (Design.md section 9, chunks 9a and 9b), through FastAPI's TestClient."""

import pytest
from fastapi.testclient import TestClient

from gridsim.api import Project, load_project, save_project, solve, validate
from gridsim.ui.server import create_app


@pytest.fixture
def t2(case_db):
    """(client, db path) for a fresh copy of T2."""
    path = case_db("t2")
    return TestClient(create_app(path)), path


def put(client, edit):
    """GET the project, apply `edit` to the JSON dict, PUT it back; return the response."""
    project = client.get("/api/project").json()["project"]
    edit(project)
    return client.put("/api/project", json=project)


def test_get_returns_project_and_no_issues(t2):
    client, path = t2
    res = client.get("/api/project")
    assert res.status_code == 200
    assert res.json() == {"project": load_project(path).model_dump(), "issues": []}


def test_valid_put_persists(t2):
    client, path = t2
    res = put(client, lambda p: p["loads"][0].update(p_mw=120))
    assert res.status_code == 200
    assert res.json() == {"issues": []}
    assert load_project(path).loads[0].p_mw == 120


def test_bad_field_value_is_422_on_the_cell_and_not_saved(t2):
    client, path = t2
    before = path.read_bytes()
    res = put(client, lambda p: p["buses"][1].update(nominal_kv=-230))
    assert res.status_code == 422
    errors = res.json()["detail"]
    assert [e["loc"] for e in errors] == [["buses", 1, "nominal_kv"]]
    assert "greater than 0" in errors[0]["msg"]
    assert path.read_bytes() == before


def test_object_level_error_is_422_on_the_row(t2):
    client, path = t2
    before = path.read_bytes()
    res = put(client, lambda p: p["transformers"][0].update(tap=1.3))
    assert res.status_code == 422
    errors = res.json()["detail"]
    assert [e["loc"] for e in errors] == [["transformers", 0]]
    assert "tap (1.3) must be within" in errors[0]["msg"]
    assert path.read_bytes() == before


def test_cross_object_error_is_saved_and_reported(t2):
    client, path = t2
    res = put(client, lambda p: p["lines"][1].update(to_bus="b4"))  # lB: b1 (230 kV) to b4 (69 kV)
    assert res.status_code == 200
    issues = res.json()["issues"]
    assert {"severity": "error", "code": "line_kv_mismatch", "element": "lB"} in [
        {k: i[k] for k in ("severity", "code", "element")} for i in issues
    ]
    assert load_project(path).lines[1].to_bus == "b4"


def test_create_app_creates_missing_file(tmp_path):
    path = tmp_path / "new grid.db"
    client = TestClient(create_app(path))
    assert load_project(path) == Project(name="new grid")
    assert client.get("/api/project").json()["project"]["name"] == "new grid"


def test_serves_page_and_static_files(t2):
    client, _ = t2
    page = client.get("/")
    assert page.status_code == 200
    assert page.headers["content-type"].startswith("text/html")
    assert 'id="results"' in page.text
    assert 'id="solve"' in page.text
    for name, kind in [("app.js", "javascript"), ("style.css", "text/css")]:
        res = client.get(f"/{name}")
        assert res.status_code == 200
        assert kind in res.headers["content-type"]


def test_schema_is_the_project_json_schema(t2):
    client, _ = t2
    assert client.get("/api/schema").json() == Project.model_json_schema()


def test_bus_xy_survive_get_put_round_trip(case_db):
    path = case_db("t2")
    project = load_project(path)
    project.buses[0].x, project.buses[0].y = 12.5, -40.0
    project.buses[3].x = 0.0
    save_project(project, path)
    client = TestClient(create_app(path))
    assert put(client, lambda p: None).status_code == 200
    assert load_project(path) == project


# ---- POST /api/solve (chunk 9b) ----


def test_solve_blocked_by_validation_error_returns_issues_and_no_result(t2):
    client, path = t2
    put(client, lambda p: p["lines"][1].update(to_bus="b4"))  # lB: b1 (230 kV) to b4 (69 kV)
    res = client.post("/api/solve")
    assert res.status_code == 200
    body = res.json()
    assert body["result"] is None
    assert body["issues"] == [i.model_dump() for i in validate(load_project(path))]
    assert {"severity": "error", "code": "line_kv_mismatch", "element": "lB"} in [
        {k: i[k] for k in ("severity", "code", "element")} for i in body["issues"]
    ]


def test_solve_t2_equals_api_solve(t2):
    client, path = t2
    res = client.post("/api/solve")
    assert res.status_code == 200
    expected = solve(load_project(path))
    assert expected.converged
    assert res.json() == {
        "issues": [i.model_dump() for i in expected.issues],
        "result": expected.model_dump(),
    }


def test_solve_t4_is_not_converged_with_the_mismatch_filled_in(case_db):
    path = case_db("t4")
    res = TestClient(create_app(path)).post("/api/solve")
    assert res.status_code == 200
    result = res.json()["result"]
    assert result["converged"] is False
    assert result["max_mismatch_mw"] > load_project(path).tolerance_mw
    assert result["worst_mismatch_bus"] in {"b2", "b3", "b4"}
    assert result["messages"]
    assert result == solve(load_project(path)).model_dump()


def test_solve_uses_the_saved_file(t2):
    client, path = t2
    before = client.post("/api/solve").json()["result"]["totals"]["load_mw"]
    assert put(client, lambda p: p["loads"][0].update(p_mw=120)).status_code == 200
    after = client.post("/api/solve").json()["result"]
    assert before == 150 + 40
    assert after["totals"]["load_mw"] == 120 + 40
    assert after == solve(load_project(path)).model_dump()
