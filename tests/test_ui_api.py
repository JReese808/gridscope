"""UI server API (Design.md chunks 9a, 9b and 10), through FastAPI's TestClient."""

import os
import sqlite3
from contextlib import closing

import pytest
from fastapi.testclient import TestClient

from gridsim.api import Project, load_project, save_project, solve, validate
from gridsim.ui.server import create_app


@pytest.fixture
def t2(case_db, tmp_path):
    """(client, db path) for a fresh copy of T2, served from the projects folder tmp_path."""
    path = case_db("t2")
    return TestClient(create_app(tmp_path)), path


def put(client, edit, name="t2"):
    """GET the project, apply `edit` to the JSON dict, PUT it back; return the response."""
    project = client.get(f"/api/projects/{name}").json()["project"]
    edit(project)
    return client.put(f"/api/projects/{name}", json=project)


def test_get_returns_project_and_no_issues(t2):
    client, path = t2
    res = client.get("/api/projects/t2")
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


def test_serves_pages_and_static_files(t2):
    client, _ = t2
    for page, markers in [("/", ['id="new-project"', 'id="projects"']),
                          ("/editor.html", ['id="canvas"', 'id="palette"', 'id="panel"'])]:
        res = client.get(page)
        assert res.status_code == 200
        assert res.headers["content-type"].startswith("text/html")
        assert all(marker in res.text for marker in markers)
    assert 'id="tables"' not in client.get("/editor.html").text
    for name, kind in [("app.js", "javascript"), ("diagram.js", "javascript"),
                       ("start.js", "javascript"), ("style.css", "text/css")]:
        res = client.get(f"/{name}")
        assert res.status_code == 200
        assert kind in res.headers["content-type"]


def test_schema_is_the_project_json_schema(t2):
    client, _ = t2
    assert client.get("/api/schema").json() == Project.model_json_schema()


def test_bus_xy_survive_get_put_round_trip(t2):
    client, path = t2
    project = load_project(path)
    project.buses[0].x, project.buses[0].y = 12.5, -40.0
    project.buses[3].x = 0.0
    save_project(project, path)
    assert put(client, lambda p: None).status_code == 200
    assert load_project(path) == project


# ---- Project list and creation (chunk 10) ----


def test_list_has_only_db_files_newest_first(case_db, tmp_path):
    for name, mtime in [("t1", 1_000_000), ("t2", 3_000_000), ("t3", 2_000_000)]:
        os.utime(case_db(name), (mtime, mtime))
    (tmp_path / "notes.txt").write_text("not a project")
    (tmp_path / "folder.db").mkdir()
    save_project(Project(name="hidden"), tmp_path / ".hidden.db")
    res = TestClient(create_app(tmp_path)).get("/api/projects")
    assert res.status_code == 200
    projects = res.json()["projects"]
    assert [p["name"] for p in projects] == ["t2", "t3", "t1"]
    assert all(p["modified"] for p in projects)


def test_create_project(tmp_path):
    client = TestClient(create_app(tmp_path))
    res = client.post("/api/projects", json={"name": "new grid"})
    assert res.status_code == 201
    assert res.json() == {"name": "new grid"}
    assert load_project(tmp_path / "new grid.db") == Project(name="new grid")
    assert client.get("/api/projects/new grid").json()["project"]["name"] == "new grid"
    assert [p["name"] for p in client.get("/api/projects").json()["projects"]] == ["new grid"]


def test_create_existing_project_is_409_and_file_unchanged(t2):
    client, path = t2
    before = path.read_bytes()
    res = client.post("/api/projects", json={"name": "t2"})
    assert res.status_code == 409
    assert "already exists" in res.json()["detail"]
    assert path.read_bytes() == before


@pytest.mark.parametrize("name", ["", "a/b", "../x", ".hidden", "a\\b"])
def test_create_with_bad_name_is_400_and_creates_nothing(tmp_path, name):
    folder = tmp_path / "projects"
    folder.mkdir()
    res = TestClient(create_app(folder)).post("/api/projects", json={"name": name})
    assert res.status_code == 400
    assert "project name" in res.json()["detail"]
    assert list(tmp_path.rglob("*.db")) == []


def test_bad_name_in_url_is_400(tmp_path):
    res = TestClient(create_app(tmp_path)).get("/api/projects/.hidden")
    assert res.status_code == 400


def test_missing_project_is_404(tmp_path):
    client = TestClient(create_app(tmp_path))
    body = Project(name="nope").model_dump()
    for res in [client.get("/api/projects/nope"), client.put("/api/projects/nope", json=body),
                client.post("/api/projects/nope/solve")]:
        assert res.status_code == 404
        assert "not found" in res.json()["detail"]
    assert not (tmp_path / "nope.db").exists()


def test_unreadable_projects_are_400_with_the_reason(case_db, tmp_path):
    path = case_db("t2")
    with closing(sqlite3.connect(path)) as conn:
        conn.execute("PRAGMA user_version = 99")
    (tmp_path / "junk.db").write_text("not a database")
    bad = case_db("t1")
    with closing(sqlite3.connect(bad)) as conn, conn:
        conn.execute("UPDATE bus SET nominal_kv = -1")
    client = TestClient(create_app(tmp_path))
    for name, reason in [("t2", "schema version 99"), ("junk", "cannot read"),
                         ("t1", "greater than 0")]:
        for res in [client.get(f"/api/projects/{name}"),
                    client.post(f"/api/projects/{name}/solve")]:
            assert res.status_code == 400
            assert reason in res.json()["detail"]


# ---- POST /api/projects/{name}/solve (chunk 9b) ----


def test_solve_blocked_by_validation_error_returns_issues_and_no_result(t2):
    client, path = t2
    put(client, lambda p: p["lines"][1].update(to_bus="b4"))  # lB: b1 (230 kV) to b4 (69 kV)
    res = client.post("/api/projects/t2/solve")
    assert res.status_code == 200
    body = res.json()
    assert body["result"] is None
    assert body["issues"] == [i.model_dump() for i in validate(load_project(path))]
    assert {"severity": "error", "code": "line_kv_mismatch", "element": "lB"} in [
        {k: i[k] for k in ("severity", "code", "element")} for i in body["issues"]
    ]


def test_solve_t2_equals_api_solve(t2):
    client, path = t2
    res = client.post("/api/projects/t2/solve")
    assert res.status_code == 200
    expected = solve(load_project(path))
    assert expected.converged
    assert res.json() == {
        "issues": [i.model_dump() for i in expected.issues],
        "result": expected.model_dump(),
    }


def test_solve_t4_is_not_converged_with_the_mismatch_filled_in(case_db, tmp_path):
    path = case_db("t4")
    res = TestClient(create_app(tmp_path)).post("/api/projects/t4/solve")
    assert res.status_code == 200
    result = res.json()["result"]
    assert result["converged"] is False
    assert result["max_mismatch_mw"] > load_project(path).tolerance_mw
    assert result["worst_mismatch_bus"] in {"b2", "b3", "b4"}
    assert result["messages"]
    assert result == solve(load_project(path)).model_dump()


def test_solve_uses_the_saved_file(t2):
    client, path = t2
    before = client.post("/api/projects/t2/solve").json()["result"]["totals"]["load_mw"]
    assert put(client, lambda p: p["loads"][0].update(p_mw=120)).status_code == 200
    after = client.post("/api/projects/t2/solve").json()["result"]
    assert before == 150 + 40
    assert after["totals"]["load_mw"] == 120 + 40
    assert after == solve(load_project(path)).model_dump()
