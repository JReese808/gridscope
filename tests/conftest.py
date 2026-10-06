"""Shared fixtures: build fixture grids from tests/cases/*.sql into temporary .db files."""

import sqlite3
from contextlib import closing
from pathlib import Path

import pytest

from gridsim.api import load_project
from gridsim.io import SCHEMA_SQL

CASES_DIR = Path(__file__).parent / "cases"


@pytest.fixture
def case_db(tmp_path):
    """Return a function: case_db("t2") runs SCHEMA_SQL + tests/cases/t2.sql into a new .db."""

    def build(name: str) -> Path:
        path = tmp_path / f"{name}.db"
        path.unlink(missing_ok=True)
        with closing(sqlite3.connect(path)) as conn:
            conn.executescript(SCHEMA_SQL)
            conn.executescript((CASES_DIR / f"{name}.sql").read_text())
        return path

    return build


@pytest.fixture
def load_case(case_db):
    """Return a function: load_case("t2") builds the case db and loads it as a Project."""

    def load(name: str):
        return load_project(case_db(name))

    return load
