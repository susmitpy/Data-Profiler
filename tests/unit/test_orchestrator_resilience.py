import json
import sqlite3

from src.adapters.base import AdapterError
from src.adapters.sqlite_adapter import SQLiteAdapter
from src.config import RuntimeConfig
from src.models.data_source import DataSource
from src.models.profile import TableProfile
from src.profiler import profile_sources


def test_orchestrator_continues_after_table_failure(tmp_path) -> None:
    db_path = tmp_path / "broken.db"
    conn = sqlite3.connect(db_path)
    conn.execute("CREATE TABLE good_table (id INTEGER)")
    conn.execute("INSERT INTO good_table (id) VALUES (1)")
    conn.commit()
    conn.close()

    source = DataSource(
        name="broken", rel_path="broken.db", ds_type="sqlite", abs_path=str(db_path)
    )
    duck_source = DataSource(
        name="duck_missing",
        rel_path="missing.duckdb",
        ds_type="duckdb",
        abs_path=str(tmp_path / "missing.duckdb"),
    )
    config = RuntimeConfig(
        data_sources_file="x",
        data_directory="x",
        output_dir=str(tmp_path / "out"),
        include_table=(),
        exclude_table=(),
        sampling_limit=0,
        concurrency=2,
        checkpoint_file=str(tmp_path / "cp.json"),
    )

    class FlakySQLiteAdapter:
        def discover_tables(self, source):
            return ["good_table", "missing_table"]

        def get_table_profile(
            self,
            source,
            table_name,
            sampling_limit,
            seed,
            stats_depth,
            distinct_count_mode,
        ):
            if table_name == "missing_table":
                raise AdapterError(
                    "sqlite_table_profile_error", "no such table: missing_table"
                )
            return TableProfile(name="good_table", row_count=1)

    class FailingDuckAdapter:
        def discover_tables(self, source):
            raise AdapterError("duckdb_connection_error", "failed opening duckdb")

    class StubFactory:
        def get_adapter(self, source_type: str):
            if source_type == "sqlite":
                return FlakySQLiteAdapter()
            return FailingDuckAdapter()

    artifacts, summary = profile_sources(
        sources=[source, duck_source],
        source_validation_errors=[],
        config=config,
        adapter_factory=StubFactory(),  # type: ignore
        run_id="run-1",
    )

    assert len(artifacts) == 2
    sqlite_artifact = next(item for item in artifacts if item.source_name == "broken")
    duck_artifact = next(
        item for item in artifacts if item.source_name == "duck_missing"
    )

    assert len(sqlite_artifact.tables) == 1
    assert sqlite_artifact.tables[0].name == "good_table"
    assert sqlite_artifact.summary.errors_count == 1
    assert duck_artifact.summary.errors_count == 1
    assert duck_artifact.errors[0].engine == "duckdb"
    assert summary.total_errors == 2


class _RecordingSQLiteAdapter(SQLiteAdapter):
    def __init__(self) -> None:
        super().__init__()
        self.profiled: list[str] = []

    def get_table_profile(self, source, table_name, *args, **kwargs):
        self.profiled.append(table_name)
        return super().get_table_profile(source, table_name, *args, **kwargs)


def _execute(db_path, *statements: str) -> None:
    conn = sqlite3.connect(db_path)
    for statement in statements:
        conn.execute(statement)
    conn.commit()
    conn.close()


def _run(tmp_path, run_id: str, *, resume: bool):
    source = DataSource(
        name="src",
        rel_path="src.db",
        ds_type="sqlite",
        abs_path=str(tmp_path / "src.db"),
    )
    adapter = _RecordingSQLiteAdapter()
    artifacts, summary = profile_sources(
        sources=[source],
        source_validation_errors=[],
        config=RuntimeConfig(
            output_dir=str(tmp_path / "out"),
            checkpoint_file=str(tmp_path / "cp.json"),
            resume=resume,
        ),
        run_id=run_id,
        adapter=adapter,
    )
    checkpoint = json.loads((tmp_path / "cp.json").read_text(encoding="utf-8"))
    return adapter.profiled, artifacts, summary, checkpoint


def test_resume_retries_only_failed_tables(tmp_path) -> None:
    db_path = tmp_path / "src.db"
    # Invalid UTF-8 stored as TEXT makes profiling "flaky" fail until repaired.
    _execute(
        db_path,
        "CREATE TABLE good (id INTEGER)",
        "INSERT INTO good VALUES (1)",
        "CREATE TABLE flaky (t TEXT)",
        "INSERT INTO flaky VALUES (CAST(x'ff' AS TEXT))",
    )

    _, artifacts, summary, checkpoint = _run(tmp_path, "run-1", resume=False)
    assert [table.name for table in artifacts[0].tables] == ["good"]
    assert [error.table_name for error in artifacts[0].errors] == ["flaky"]
    assert summary.failed_sources == 1
    assert checkpoint["completed_tables"] == {"sqlite:src": ["good"]}
    assert checkpoint["completed_sources"] == []

    # Still broken: the failure is retried and reported again, not hidden.
    profiled, _, summary, checkpoint = _run(tmp_path, "run-2", resume=True)
    assert profiled == ["flaky"]
    assert summary.total_errors == 1
    assert checkpoint["completed_sources"] == []

    _execute(db_path, "UPDATE flaky SET t = 'ok'")
    profiled, artifacts, summary, checkpoint = _run(tmp_path, "run-3", resume=True)
    assert profiled == ["flaky"]
    assert [table.name for table in artifacts[0].tables] == ["flaky", "good"]
    assert summary.total_tables_profiled == 2
    assert summary.total_errors == 0
    assert checkpoint["completed_tables"] == {"sqlite:src": ["flaky", "good"]}
    assert checkpoint["completed_sources"] == ["sqlite:src"]

    profiled, resumed, summary, _ = _run(tmp_path, "run-4", resume=True)
    assert profiled == []
    assert resumed == artifacts
    assert summary.total_tables_profiled == 2


def test_fresh_run_replaces_stale_checkpoint_when_all_tables_fail(tmp_path) -> None:
    _execute(
        tmp_path / "src.db",
        "CREATE TABLE flaky (t TEXT)",
        "INSERT INTO flaky VALUES (CAST(x'ff' AS TEXT))",
    )
    (tmp_path / "cp.json").write_text(
        json.dumps(
            {
                "run_id": "old-run",
                "schema_version": 1,
                "completed_tables": {"sqlite:src": ["flaky"]},
                "completed_sources": ["sqlite:src"],
            }
        ),
        encoding="utf-8",
    )

    _, _, _, checkpoint = _run(tmp_path, "run-1", resume=False)
    assert checkpoint["run_id"] == "run-1"
    assert checkpoint["completed_sources"] == []

    profiled, _, _, _ = _run(tmp_path, "run-2", resume=True)
    assert profiled == ["flaky"]
