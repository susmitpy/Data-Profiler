import sqlite3
from pathlib import Path

import duckdb
import pytest


@pytest.fixture()
def fixtures_dir() -> Path:
    return Path(__file__).parent / "fixtures"


@pytest.fixture()
def build_sqlite_db(tmp_path: Path, fixtures_dir: Path):
    def _build(name: str, sql_fixture: str) -> Path:
        db_path = tmp_path / name
        conn = sqlite3.connect(db_path)
        script = (fixtures_dir / sql_fixture).read_text(encoding="utf-8")
        conn.executescript(script)
        conn.commit()
        conn.close()
        return db_path

    return _build


@pytest.fixture()
def build_duckdb_db(tmp_path: Path, fixtures_dir: Path):
    def _build(name: str, sql_fixture: str) -> Path:
        db_path = tmp_path / name
        conn = duckdb.connect(str(db_path))
        script = (fixtures_dir / sql_fixture).read_text(encoding="utf-8")
        conn.execute(script)
        conn.close()
        return db_path

    return _build
