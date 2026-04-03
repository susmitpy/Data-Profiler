import sqlite3

from src.adapters.base import AdapterError
from src.config import RuntimeConfig
from src.models.data_source import DataSource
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
            return type(
                "TableProfileLike", (), {"name": "good_table", "columns": [1]}
            )()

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
