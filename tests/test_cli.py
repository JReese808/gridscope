"""Command-line interface: `gridsim check` and `gridsim solve` (Design.md chunk 8)."""

import json
import re
import sqlite3
import subprocess
import sys
from contextlib import closing
from pathlib import Path

import pytest

from gridsim.api import Result, load_project, save_project, solve
from gridsim.cli import main


def sql(path, statement):
    with closing(sqlite3.connect(path)) as conn, conn:
        conn.execute(statement)


def rows(out):
    """Each non-blank output line split on whitespace, keyed by its first cell (last one wins)."""
    return {cells[0]: cells for line in out.splitlines() if (cells := line.split())}


@pytest.fixture
def invalid_db(case_db, tmp_path):
    """T3 with no slack bus: one validation error (no_slack_bus)."""
    project = load_project(case_db("t3"))
    project.buses[0].is_slack = False
    path = tmp_path / "invalid.db"
    save_project(project, path)
    return path


def test_check_t3_no_issues(case_db, capsys):
    assert main(["check", str(case_db("t3"))]) == 0
    out = capsys.readouterr().out
    assert out.strip() == "No issues."


def test_check_prints_validation_error(invalid_db, capsys):
    assert main(["check", str(invalid_db)]) == 1
    out = capsys.readouterr().out
    assert "severity" in out and "code" in out
    [row] = [cells for cells in rows(out).values() if cells[0] == "error"]
    assert row[1] == "no_slack_bus"


def test_solve_t3_prints_tables_and_totals(case_db, capsys):
    path = case_db("t3")
    assert main(["solve", str(path)]) == 0
    out = capsys.readouterr().out
    result = solve(load_project(path))
    assert out.splitlines()[0].startswith("Converged in")
    assert f"max mismatch {result.max_mismatch_mw:.2e} MW at bus" in out  # scientific notation
    for header in ["V (pu)", "V (kV)", "angle (deg)", "P from (MW)", "Q from (MVAr)",
                   "P to (MW)", "Q to (MVAr)", "loss (MW)", "I from (A)", "I to (A)",
                   "loading (%)", "P (MW)", "Q (MVAr)"]:
        assert header in out
    table = rows(out)
    for b in result.buses:  # rounding convention: pu 4, kV 3, deg 2
        assert table[b.id] == [b.id, f"{b.v_pu:.4f}", f"{b.v_kv:.3f}", f"{b.angle_deg:.2f}"]
    for br in result.branches:  # MW/MVAr 3, A 1, % 1
        assert table[br.id] == [
            br.id, br.kind, f"{br.p_from_mw:.3f}", f"{br.q_from_mvar:.3f}", f"{br.p_to_mw:.3f}",
            f"{br.q_to_mvar:.3f}", f"{br.loss_mw:.3f}", f"{br.i_from_a:.1f}",
            f"{br.i_to_a:.1f}", f"{br.loading_pct:.1f}",
        ]
    for g in result.generators:
        assert table[g.id] == [g.id, f"{g.p_mw:.3f}", f"{g.q_mvar:.3f}"]
    assert "Totals" in out
    t = result.totals
    assert table["generation"] == ["generation", f"{t.gen_mw:.3f}", f"{t.gen_mvar:.3f}"]
    assert table["load"] == ["load", f"{t.load_mw:.3f}", f"{t.load_mvar:.3f}"]
    assert table["losses"] == ["losses", f"{t.loss_mw:.3f}", f"{t.loss_mvar:.3f}"]
    assert "Violations: none" in out
    assert "Unchecked branches (no rating): none" in out
    assert "Warnings: none" in out


def test_solve_shows_unrated_branch(case_db, capsys):
    path = case_db("t3")
    sql(path, "UPDATE line SET rating_mva = NULL WHERE id = 'c1'")
    assert main(["solve", str(path)]) == 0
    out = capsys.readouterr().out
    assert rows(out)["c1"][-1] == "unrated"
    assert "Unchecked branches (no rating): c1" in out


def test_solve_prints_violations_with_units(case_db, capsys):
    path = case_db("t3")
    sql(path, "UPDATE project SET v_max_pu = 0.99, loading_max_pct = 10")
    assert main(["solve", str(path)]) == 0  # violations do not change the exit code
    out = capsys.readouterr().out
    result = solve(load_project(path))
    kinds = {v.kind for v in result.violations}
    assert {"voltage_high", "overload"} <= kinds
    for v in result.violations:
        unit, decimals = {"voltage_high": ("pu", 4), "overload": ("%", 1)}[v.kind]
        assert f"{v.value:.{decimals}f} {unit}" in out
        assert f"{v.limit:.{decimals}f} {unit}" in out


def test_solve_out_writes_result_json(case_db, tmp_path, capsys):
    path = case_db("t3")
    out_path = tmp_path / "result.json"
    assert main(["solve", str(path), "--out", str(out_path)]) == 0
    assert Result.model_validate_json(out_path.read_text()) == solve(load_project(path))


def test_solve_t4_not_converged(case_db, tmp_path, capsys):
    out_path = tmp_path / "result.json"
    assert main(["solve", str(case_db("t4")), "--out", str(out_path)]) == 3
    out = capsys.readouterr().out
    lines = [line for line in out.splitlines() if line.strip()]
    assert lines[0].startswith("NOT CONVERGED")
    assert re.search(r"max mismatch \d\.\d{2}e[+-]\d{2} MW at bus b\d", out)
    assert "unreliable" in out
    assert "Totals" not in out
    assert "generation" not in rows(out)
    assert json.loads(out_path.read_text())["converged"] is False


def test_solve_invalid_project_prints_issues_only(invalid_db, tmp_path, capsys):
    out_path = tmp_path / "result.json"
    assert main(["solve", str(invalid_db), "--out", str(out_path)]) == 1
    captured = capsys.readouterr()
    assert "no_slack_bus" in captured.out
    for heading in ["Converged", "Buses", "Branches", "Generators", "Totals"]:
        assert heading not in captured.out
    assert "not solved" in captured.err
    assert not out_path.exists()


@pytest.mark.parametrize("command", ["check", "solve"])
def test_missing_file(tmp_path, capsys, command):
    path = tmp_path / "missing.db"
    assert main([command, str(path)]) == 1
    captured = capsys.readouterr()
    assert captured.out == ""
    [line] = captured.err.splitlines()
    assert "not found" in line and str(path) in line
    assert not path.exists()


def test_bad_stored_value(case_db, capsys):
    path = case_db("t3")
    sql(path, "UPDATE bus SET nominal_kv = -5 WHERE id = 'b2'")
    assert main(["solve", str(path)]) == 1
    captured = capsys.readouterr()
    assert captured.out == ""
    [line] = captured.err.splitlines()
    assert "buses.1.nominal_kv" in line and "greater than 0" in line


def test_unwritable_out(case_db, tmp_path, capsys):
    out_path = tmp_path / "no_such_dir" / "result.json"
    assert main(["solve", str(case_db("t3")), "--out", str(out_path)]) == 1
    [line] = capsys.readouterr().err.splitlines()
    assert "cannot write result file" in line


def test_help_documents_exit_codes(capsys):
    with pytest.raises(SystemExit) as excinfo:
        main(["--help"])
    assert excinfo.value.code == 0
    out = capsys.readouterr().out
    assert "exit codes" in out
    for code in ["0", "1", "2", "3"]:
        assert any(line.split()[:1] == [code] for line in out.splitlines())


def test_console_script_end_to_end(case_db):
    script = Path(sys.executable).parent / "gridsim"
    proc = subprocess.run([str(script), "solve", str(case_db("t3"))], capture_output=True,
                          text=True, timeout=60)
    assert proc.returncode == 0, proc.stderr
    assert proc.stdout.startswith("Converged in")
    assert "Buses" in proc.stdout and "Totals" in proc.stdout
