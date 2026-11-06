"""SQLite load/save (Design.md section 5.7) and the reference case scripts."""

import sqlite3
from contextlib import closing

import pytest
from pydantic import ValidationError

from gridsim.api import Bus, Generator, Line, Load, Project, Transformer, load_project, save_project
from gridsim.io import SCHEMA_VERSION, ProjectFileError


def sql(path, statement):
    with closing(sqlite3.connect(path)) as conn, conn:
        conn.execute(statement)


def shuffled_project():
    """Every field set to a non-default value, lists in deliberately non-alphabetical order."""
    return Project(
        name="Shuffled", base_mva=50, tolerance_mw=0.01, max_iterations=7,
        v_min_pu=0.9, v_max_pu=1.1, loading_max_pct=80,
        buses=[
            Bus(id="z9", name="Zulu", nominal_kv=13.8, is_slack=True, x=10.5, y=-3),
            Bus(id="a1", name="Alpha", nominal_kv=13.8),
            Bus(id="m5", name="Mike", nominal_kv=4.16, x=0, y=0),
        ],
        generators=[
            Generator(id="g2", name="Second", bus="a1", p_mw=-1.5, v_setpoint_pu=0.98,
                      p_min_mw=-2, p_max_mw=3, in_service=False),
            Generator(id="g1", name="First", bus="z9"),
        ],
        loads=[
            Load(id="ld3", name="Three", bus="m5", p_mw=0, power_factor=0.8),
            Load(id="ld1", name="One", bus="a1", in_service=False),
        ],
        lines=[Line(id="ln", name="Cable", from_bus="z9", to_bus="a1", length_km=0.4,
                    r_ohm_per_km=0, x_ohm_per_km=0.12, rating_mva=9, in_service=False)],
        transformers=[
            Transformer(id="tB", name="B", hv_bus="a1", lv_bus="m5", rating_mva=5, z_pct=6,
                        x_r=11, tap=1.025, tap_min=0.95, tap_max=1.05, in_service=False),
            Transformer(id="tA", name="A", hv_bus="z9", lv_bus="m5", rating_mva=2.5),
        ],
    )


def test_example_loads_with_defaults(load_case):
    p = load_case("example")
    assert p.name == "Four-bus example"
    assert (p.base_mva, p.tolerance_mw, p.max_iterations) == (100, 0.001, 20)
    assert (p.v_min_pu, p.v_max_pu, p.loading_max_pct) == (0.95, 1.05, 100)
    assert [b.id for b in p.buses] == ["b1", "b3", "b4"]
    assert [b.is_slack for b in p.buses] == [True, False, False]
    assert p.buses[0].x is None and p.buses[0].y is None
    [g1] = p.generators
    assert (g1.p_mw, g1.v_setpoint_pu, g1.p_min_mw, g1.in_service) == (10, 1.02, None, True)
    [l4] = p.loads
    assert (l4.p_mw, l4.power_factor, l4.in_service) == (40, 0.9, True)
    [lB] = p.lines
    assert (lB.length_km, lB.rating_mva, lB.in_service) == (80, 200, True)
    [t1] = p.transformers
    assert (t1.z_pct, t1.x_r, t1.tap, t1.tap_min, t1.tap_max) == (10, 20, 1.0, 0.9, 1.1)


@pytest.mark.parametrize("name", ["t1", "t2", "t3"])
def test_reference_cases_load(load_case, name):
    p = load_case(name)
    assert p.buses and p.generators and p.loads
    assert all(br.rating_mva is not None for br in [*p.lines, *p.transformers])


def test_t2_matches_section_3_3(load_case):
    p = load_case("t2")
    assert [b.id for b in p.buses] == ["b1", "b2", "b3", "b4"]
    assert len(p.generators + p.loads + p.lines + p.transformers) == 7


def test_round_trip_t2(load_case, tmp_path):
    original = load_case("t2")
    path = tmp_path / "copy.db"
    save_project(original, path)
    assert load_project(path) == original


def test_round_trip_keeps_order_and_all_fields(tmp_path):
    original = shuffled_project()
    path = tmp_path / "shuffled.db"
    save_project(original, path)
    loaded = load_project(path)
    assert loaded == original
    assert [b.id for b in loaded.buses] == ["z9", "a1", "m5"]
    assert [t.id for t in loaded.transformers] == ["tB", "tA"]


def test_storage_layout(tmp_path):
    path = tmp_path / "p.db"
    save_project(shuffled_project(), path)
    with closing(sqlite3.connect(path)) as conn:
        assert conn.execute("PRAGMA user_version").fetchone() == (SCHEMA_VERSION,)
        rows = conn.execute("SELECT id, is_slack, x FROM bus ORDER BY seq").fetchall()
    assert rows == [("z9", 1, 10.5), ("a1", 0, None), ("m5", 0, 0.0)]


def test_save_replaces_existing_contents(load_case, tmp_path):
    path = tmp_path / "p.db"
    save_project(load_case("t2"), path)
    smaller = load_case("t1")
    save_project(smaller, path)
    assert load_project(path) == smaller


def test_failed_save_rolls_back(case_db, load_case):
    path = case_db("t2")
    original = load_project(path)
    sql(path, "ALTER TABLE transformer DROP COLUMN tap_max")  # inserts into it now fail
    with pytest.raises(sqlite3.OperationalError):
        save_project(load_case("t3"), path)
    assert load_project(path) == original


def test_save_allows_cross_object_errors(tmp_path):
    draft = Project(name="Draft", generators=[Generator(id="g1", name="G", bus="nowhere")])
    path = tmp_path / "draft.db"
    save_project(draft, path)
    assert load_project(path) == draft


def test_missing_file(tmp_path):
    path = tmp_path / "missing.db"
    with pytest.raises(ProjectFileError, match="not found"):
        load_project(path)
    assert not path.exists()


def test_wrong_user_version(case_db):
    path = case_db("t1")
    sql(path, f"PRAGMA user_version = {SCHEMA_VERSION + 1}")
    with pytest.raises(ProjectFileError, match=f"schema version {SCHEMA_VERSION + 1}"):
        load_project(path)


def test_missing_project_row(case_db):
    path = case_db("t1")
    sql(path, "DELETE FROM project")
    with pytest.raises(ProjectFileError, match="no project row"):
        load_project(path)


def test_not_a_database(tmp_path):
    path = tmp_path / "notes.db"
    path.write_text("this is not sqlite " * 100)
    with pytest.raises(ProjectFileError, match="cannot read"):
        load_project(path)


def test_bad_value_raises_validation_error(case_db):
    path = case_db("t1")
    sql(path, "UPDATE bus SET nominal_kv = -69 WHERE id = 'b2'")
    with pytest.raises(ValidationError) as exc:
        load_project(path)
    assert exc.value.errors()[0]["loc"] == ("buses", 1, "nominal_kv")

