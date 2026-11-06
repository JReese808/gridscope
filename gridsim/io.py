"""Load and save projects in SQLite, write result JSON, check schema_version (user_version)."""

import sqlite3
from contextlib import closing
from pathlib import Path
from typing import TYPE_CHECKING

from gridsim.model import Project

if TYPE_CHECKING:  # io depends only on model at run time (Design.md section 4)
    from gridsim.results import Result

SCHEMA_VERSION = 1  # stored as PRAGMA user_version; bump when the file format changes

# Section 5.7 DDL. Data only: no constraints besides the singleton project row.
SCHEMA_SQL = f"""
PRAGMA user_version = {SCHEMA_VERSION};

CREATE TABLE IF NOT EXISTS project (id INTEGER PRIMARY KEY CHECK (id = 1), name TEXT,
  base_mva REAL, tolerance_mw REAL, max_iterations INTEGER, v_min_pu REAL, v_max_pu REAL,
  loading_max_pct REAL);
CREATE TABLE IF NOT EXISTS bus (seq INTEGER PRIMARY KEY, id TEXT, name TEXT, nominal_kv REAL,
  is_slack INTEGER, x REAL, y REAL);
CREATE TABLE IF NOT EXISTS generator (seq INTEGER PRIMARY KEY, id TEXT, name TEXT, bus TEXT,
  p_mw REAL, v_setpoint_pu REAL, p_min_mw REAL, p_max_mw REAL, in_service INTEGER);
CREATE TABLE IF NOT EXISTS load (seq INTEGER PRIMARY KEY, id TEXT, name TEXT, bus TEXT,
  p_mw REAL, power_factor REAL, in_service INTEGER);
CREATE TABLE IF NOT EXISTS line (seq INTEGER PRIMARY KEY, id TEXT, name TEXT, from_bus TEXT,
  to_bus TEXT, length_km REAL, r_ohm_per_km REAL, x_ohm_per_km REAL, rating_mva REAL,
  in_service INTEGER);
CREATE TABLE IF NOT EXISTS transformer (seq INTEGER PRIMARY KEY, id TEXT, name TEXT,
  hv_bus TEXT, lv_bus TEXT, rating_mva REAL, z_pct REAL, x_r REAL, tap REAL, tap_min REAL,
  tap_max REAL, in_service INTEGER);
"""

# Component table -> Project list field. `seq` (storage only) keeps list order.
_COMPONENT_TABLES = {
    "bus": "buses",
    "generator": "generators",
    "load": "loads",
    "line": "lines",
    "transformer": "transformers",
}


class ProjectFileError(Exception):
    """The project file is missing, unreadable, or not in the expected format."""


def load_project(path: str | Path) -> Project:
    """Read a project file. Bad field values raise pydantic's ValidationError."""
    path = Path(path)
    if not path.is_file():  # sqlite3.connect would silently create it
        raise ProjectFileError(f"Project file not found: {path}")
    try:
        with closing(sqlite3.connect(path)) as conn:
            conn.row_factory = sqlite3.Row
            version = conn.execute("PRAGMA user_version").fetchone()[0]
            if version != SCHEMA_VERSION:
                raise ProjectFileError(
                    f"{path} has schema version {version}; this version of gridsim reads "
                    f"schema version {SCHEMA_VERSION}"
                )
            settings = _read_rows(conn, "project", key="id")
            if not settings:
                raise ProjectFileError(f"{path} has no project row (table 'project' is empty)")
            data = settings[0]
            for table, field in _COMPONENT_TABLES.items():
                data[field] = _read_rows(conn, table, key="seq")
    except sqlite3.DatabaseError as exc:
        raise ProjectFileError(f"{path}: cannot read project file ({exc})") from exc
    return Project.model_validate(data)


def save_project(project: Project, path: str | Path) -> None:
    """Write the whole project in one transaction, replacing any existing contents."""
    deletes = "".join(f"DELETE FROM {table};\n" for table in ["project", *_COMPONENT_TABLES])
    with closing(sqlite3.connect(path, isolation_level=None)) as conn:
        with conn:  # commit on success, roll back on any error
            conn.executescript(f"BEGIN;\n{SCHEMA_SQL}\n{deletes}")
            settings = project.model_dump(exclude=set(_COMPONENT_TABLES.values()))
            _insert(conn, "project", {"id": 1, **settings})
            for table, field in _COMPONENT_TABLES.items():
                for seq, item in enumerate(getattr(project, field), start=1):
                    _insert(conn, table, {"seq": seq, **item.model_dump()})


def save_result(result: "Result", path: str | Path) -> None:
    """Write a solve result as JSON (Design.md 7.3), unrounded, even when not converged."""
    Path(path).write_text(result.model_dump_json(indent=2), encoding="utf-8")


def _read_rows(conn: sqlite3.Connection, table: str, key: str) -> list[dict]:
    """Rows in `key` order, without `key` and without NULL columns (so model defaults apply)."""
    rows = conn.execute(f"SELECT * FROM {table} ORDER BY {key}").fetchall()
    return [{k: row[k] for k in row.keys() if k != key and row[k] is not None} for row in rows]


def _insert(conn: sqlite3.Connection, table: str, row: dict) -> None:
    columns = ", ".join(row)
    params = ", ".join(f":{name}" for name in row)
    conn.execute(f"INSERT INTO {table} ({columns}) VALUES ({params})", row)
