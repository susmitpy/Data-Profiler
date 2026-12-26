import json
import subprocess

from src.config import RuntimeConfig
from src.models.data_source import DataSource
from src.models.profile import ColumnProfile, ColumnSchema, ColumnStats, TableProfile
from src.profiler import profile_sources


def _normalize(path):
    payload = json.loads(path.read_text(encoding="utf-8"))
    payload.pop("started_at", None)
    payload.pop("finished_at", None)
    payload.pop("duration_ms", None)
    if "tables" in payload:
        for table in payload["tables"]:
            for column in table.get("columns", []):
                pass
            assert table.pop("profiled_at")
    return payload


def test_end_to_end_run_and_determinism(
    tmp_path, build_sqlite_db, build_duckdb_db
) -> None:
    primary = build_sqlite_db("primary.db", "primary_fixture.sql")
    secondary = build_sqlite_db("secondary.db", "secondary_fixture.sql")
    warehouse = build_duckdb_db("warehouse.duckdb", "duckdb_fixture.sql")
    missing = tmp_path / "missing.db"
    bad_duck = tmp_path / "missing.duckdb"

    sources_file = tmp_path / "data_sources.json"
    sources_file.write_text(
        json.dumps(
            [
                {"name": "primary", "rel_path": primary.name, "ds_type": "sqlite"},
                {"name": "secondary", "rel_path": secondary.name, "ds_type": "sqlite"},
                {"name": "warehouse", "rel_path": warehouse.name, "ds_type": "duckdb"},
                {"name": "missing", "rel_path": missing.name, "ds_type": "sqlite"},
                {"name": "bad_duck", "rel_path": bad_duck.name, "ds_type": "duckdb"},
            ]
        ),
        encoding="utf-8",
    )

    output_dir = tmp_path / "out"
    cmd = [
        "uv",
        "run",
        "python",
        "-m",
        "src.main",
        "--data-sources-file",
        str(sources_file),
        "--data-directory",
        str(tmp_path),
        "--output-dir",
        str(output_dir),
        "--sampling-limit",
        "0",
        "--concurrency",
        "2",
    ]

    first = subprocess.run(cmd, check=True, capture_output=True, text=True)
    assert "Total errors: 2" in first.stdout
    run_id_line = next(
        line for line in first.stdout.splitlines() if line.startswith("Run id: ")
    )
    run_id = run_id_line.split(": ", 1)[1].strip()
    run_log_path = tmp_path / "logs" / f"{run_id}.log"
    assert run_log_path.exists()
    run_log_text = run_log_path.read_text(encoding="utf-8")
    assert f"Run id: {run_id}" in run_log_text
    assert "Total errors: 2" in run_log_text

    files = sorted(output_dir.glob("*.json"))
    assert any(file.name.endswith("__summary.json") for file in files)
    assert len([f for f in files if not f.name.endswith("__summary.json")]) == 3

    normalized_first = {path.name: _normalize(path) for path in files}

    second = subprocess.run(cmd, check=True, capture_output=True, text=True)
    assert second.returncode == 0
    files_second = sorted(output_dir.glob("*.json"))
    normalized_second = {path.name: _normalize(path) for path in files_second}

    # Normalize keys without run_id prefix for deterministic structure assertions.
    by_suffix_first = {
        name.split("__", 1)[1]: payload for name, payload in normalized_first.items()
    }
    by_suffix_second = {
        name.split("__", 1)[1]: payload for name, payload in normalized_second.items()
    }

    assert by_suffix_first.keys() == by_suffix_second.keys()
    for key in by_suffix_first:
        left = by_suffix_first[key]
        right = by_suffix_second[key]
        left.pop("run_id", None)
        right.pop("run_id", None)
        assert left == right

    # Verify harmonized types are included for both engines.
    source_payloads = [
        payload
        for suffix, payload in by_suffix_first.items()
        if suffix not in {"summary.json"}
    ]
    all_column_entries = [
        column
        for payload in source_payloads
        for table in payload.get("tables", [])
        for column in table.get("columns", [])
    ]
    assert all("harmonized_type" in entry for entry in all_column_entries)

    warehouse_payload = by_suffix_first["warehouse.json"]
    products_table = next(
        table for table in warehouse_payload["tables"] if table["name"] == "products"
    )
    assert products_table["comment"] == "Product catalog table"
    price_column = next(
        column for column in products_table["columns"] if column["name"] == "price"
    )
    assert price_column["column_schema"]["comment"] == "Current unit price"


def test_checkpoint_resume(tmp_path, build_sqlite_db, build_duckdb_db) -> None:
    primary = build_sqlite_db("primary.db", "primary_fixture.sql")
    warehouse = build_duckdb_db("warehouse.duckdb", "duckdb_fixture.sql")
    sources_file = tmp_path / "data_sources.json"
    sources_file.write_text(
        json.dumps(
            [
                {"name": "primary", "rel_path": primary.name, "ds_type": "sqlite"},
                {"name": "warehouse", "rel_path": warehouse.name, "ds_type": "duckdb"},
            ]
        ),
        encoding="utf-8",
    )

    checkpoint = tmp_path / "checkpoint.json"
    checkpoint.write_text(
        json.dumps(
            {
                "run_id": "run-1",
                "schema_version": 1,
                "completed_tables": {"sqlite:primary": ["customers"]},
                "completed_sources": [],
            }
        ),
        encoding="utf-8",
    )

    output_dir = tmp_path / "out"
    cmd = [
        "uv",
        "run",
        "python",
        "-m",
        "src.main",
        "--data-sources-file",
        str(sources_file),
        "--data-directory",
        str(tmp_path),
        "--output-dir",
        str(output_dir),
        "--checkpoint-file",
        str(checkpoint),
        "--resume",
    ]
    subprocess.run(cmd, check=True, capture_output=True, text=True)
    payload = json.loads(checkpoint.read_text(encoding="utf-8"))
    assert "sqlite:primary" in payload["completed_tables"]
    assert "sqlite:primary" in payload["completed_sources"]
    assert "duckdb:warehouse" in payload["completed_sources"]


def test_end_to_end_extended_stats_depth(tmp_path, build_sqlite_db) -> None:
    primary = build_sqlite_db("primary.db", "primary_fixture.sql")
    sources_file = tmp_path / "data_sources.json"
    sources_file.write_text(
        json.dumps(
            [
                {"name": "primary", "rel_path": primary.name, "ds_type": "sqlite"},
            ]
        ),
        encoding="utf-8",
    )

    output_dir = tmp_path / "out"
    cmd = [
        "uv",
        "run",
        "python",
        "-m",
        "src.main",
        "--data-sources-file",
        str(sources_file),
        "--data-directory",
        str(tmp_path),
        "--output-dir",
        str(output_dir),
        "--stats-depth",
        "extended",
    ]
    subprocess.run(cmd, check=True, capture_output=True, text=True)

    summary_file = next(path for path in output_dir.glob("*__summary.json"))
    summary_payload = json.loads(summary_file.read_text(encoding="utf-8"))
    assert summary_payload["metadata"]["stats_depth"] == "extended"

    source_file = next(path for path in output_dir.glob("*__primary.json"))
    source_payload = json.loads(source_file.read_text(encoding="utf-8"))
    age_column = next(
        column
        for table in source_payload["tables"]
        if table["name"] == "customers"
        for column in table["columns"]
        if column["name"] == "age"
    )
    assert age_column["stats"]["histogram"]
    assert age_column["stats"]["numeric_descriptive"]["sample_count"] == 2


def test_mixed_engine_checkpoint_identity_includes_cloud_warehouses(tmp_path) -> None:
    sqlite_source = DataSource(
        name="local",
        rel_path="local.db",
        ds_type="sqlite",
        abs_path=str(tmp_path / "local.db"),
    )
    snowflake_source = DataSource(
        name="warehouse",
        ds_type="snowflake",
        abs_path="snowflake://analytics",
        db="analytics",
        cred_id="snowflake_cred",
    )
    databricks_source = DataSource(
        name="lakehouse",
        ds_type="databricks",
        abs_path="databricks://samples.bakehouse",
        db="samples.bakehouse",
        cred_id="databricks_cred",
        catalog="samples",
        schema="bakehouse",
    )

    checkpoint = tmp_path / "checkpoint.json"
    config = RuntimeConfig(
        output_dir=str(tmp_path / "out"),
        checkpoint_file=str(checkpoint),
        resume=False,
        concurrency=1,
    )

    def _table_profile(table_name: str) -> TableProfile:
        schema = ColumnSchema(
            name="id",
            declared_type="INTEGER",
            nullable=False,
            is_primary_key=True,
            default_value=None,
            comment=None,
        )
        return TableProfile(
            name=table_name,
            row_count=1,
            comment=None,
            columns=[
                ColumnProfile(
                    name="id",
                    physical_type="INTEGER",
                    harmonized_type="integer",
                    column_schema=schema,
                    stats=ColumnStats(distinct_count=1, null_count=0),
                )
            ],
        )

    class _SQLiteStubAdapter:
        def discover_tables(self, source):
            return ["customers"]

        def get_table_profile(self, source, table_name, **kwargs):
            return _table_profile(table_name)

    class _SnowflakeStubAdapter:
        def discover_tables(self, source):
            return ["PUBLIC.ORDERS"]

        def get_table_profile(self, source, table_name, **kwargs):
            return _table_profile(table_name)

    class _Factory:
        def get_adapter(self, source_type: str):
            if source_type == "sqlite":
                return _SQLiteStubAdapter()
            if source_type == "snowflake":
                return _SnowflakeStubAdapter()
            return _SnowflakeStubAdapter()

    _, summary = profile_sources(
        sources=[sqlite_source, snowflake_source, databricks_source],
        source_validation_errors=[],
        config=config,
        run_id="run-1",
        adapter_factory=_Factory(),  # type: ignore[arg-type]
    )

    payload = json.loads(checkpoint.read_text(encoding="utf-8"))
    assert "sqlite:local" in payload["completed_sources"]
    assert "snowflake:warehouse" in payload["completed_sources"]
    assert "databricks:lakehouse" in payload["completed_sources"]
    assert "snowflake:warehouse" in payload["completed_tables"]
    assert "databricks:lakehouse" in payload["completed_tables"]
    assert summary.total_tables_profiled == 3
