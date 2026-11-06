"""`gridsim ui` launcher (Design.md section 10.2, chunk 10), with uvicorn faked."""

import pytest
import uvicorn
from fastapi.testclient import TestClient

from gridsim.cli import main


@pytest.fixture
def served(monkeypatch):
    """Replace uvicorn.run; return the list of (app, host, port) it was called with."""
    calls = []
    monkeypatch.setattr(uvicorn, "run", lambda app, host, port: calls.append((app, host, port)))
    return calls


def test_ui_serves_the_folder_on_localhost_and_prints_the_url(served, case_db, tmp_path, capsys):
    case_db("t2")
    assert main(["ui", "--dir", str(tmp_path), "--port", "8123"]) == 0
    [(app, host, port)] = served
    assert (host, port) == ("127.0.0.1", 8123)
    out = capsys.readouterr().out
    assert "http://127.0.0.1:8123/" in out and str(tmp_path) in out

    names = [p["name"] for p in TestClient(app).get("/api/projects").json()["projects"]]
    assert names == ["t2"]


def test_default_is_the_current_folder_on_port_8000(served, tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)
    assert main(["ui"]) == 0
    [(_, host, port)] = served
    assert (host, port) == ("127.0.0.1", 8000)
    assert "http://127.0.0.1:8000/" in capsys.readouterr().out


def test_missing_folder_is_an_error(served, tmp_path, capsys):
    assert main(["ui", "--dir", str(tmp_path / "nope")]) == 1
    assert served == []
    assert "not a folder" in capsys.readouterr().err
