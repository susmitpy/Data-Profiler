import argparse
import json
import sqlite3
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from pathlib import Path
from time import perf_counter
from typing import Any

import duckdb

from src.benchmarking import compute_throughput
from src.config import RuntimeConfig, StatsDepth
from src.models.data_source import DataSource
from src.persistence import persist_run_summary, persist_source_artifacts
from src.profiler import profile_sources


@dataclass(frozen=True)
class DatasetSpec:
    table_count: int
    rows_per_table: int


@dataclass(frozen=True)
class BenchmarkScenario:
    name: str
    concurrency: int
    sampling_limit: int
    stats_depth: StatsDepth


def _quote_identifier(name: str) -> str:
    return f'"{name.replace('"', '""')}"'


def _create_table_statement(table_name: str) -> str:
    quoted_table = _quote_identifier(table_name)
    return (
        f"CREATE TABLE {quoted_table} ("
        "id INTEGER PRIMARY KEY, "
        "metric_a INTEGER, "
        "metric_b DOUBLE, "
        "category TEXT, "
        "created_at TEXT"
        ")"
    )


def _build_rows(
    table_index: int, rows_per_table: int
) -> list[tuple[int, int, float, str, str]]:
    rows: list[tuple[int, int, float, str, str]] = []
    for row_index in range(rows_per_table):
        rows.append(
            (
                row_index,
                table_index * 1000 + row_index,
                round((table_index + 1) * 0.1 + row_index * 0.01, 4),
                f"group_{row_index % 10}",
                f"2026-01-{(row_index % 28) + 1:02d}",
            )
        )
    return rows


def _build_sqlite_dataset(db_path: Path, spec: DatasetSpec) -> None:
    db_path.parent.mkdir(parents=True, exist_ok=True)
    with sqlite3.connect(db_path) as conn:
        for table_index in range(spec.table_count):
            table_name = f"tbl_{table_index:04d}"
            conn.execute(_create_table_statement(table_name))
            rows = _build_rows(table_index, spec.rows_per_table)
            conn.executemany(
                f"INSERT INTO {_quote_identifier(table_name)} "
                "(id, metric_a, metric_b, category, created_at) "
                "VALUES (?, ?, ?, ?, ?)",
                rows,
            )
        conn.commit()


def _build_duckdb_dataset(db_path: Path, spec: DatasetSpec) -> None:
    db_path.parent.mkdir(parents=True, exist_ok=True)
    with duckdb.connect(database=str(db_path), read_only=False) as conn:
        for table_index in range(spec.table_count):
            table_name = f"tbl_{table_index:04d}"
            conn.execute(_create_table_statement(table_name))
            rows = _build_rows(table_index, spec.rows_per_table)
            conn.executemany(
                f"INSERT INTO {_quote_identifier(table_name)} "
                "(id, metric_a, metric_b, category, created_at) "
                "VALUES (?, ?, ?, ?, ?)",
                rows,
            )


def _run_profile_for_scenario(
    run_root: Path,
    scenario: BenchmarkScenario,
    sqlite_source: DataSource,
    duckdb_source: DataSource,
    seed: int,
) -> dict[str, Any]:
    scenario_root = run_root / scenario.name
    artifacts_dir = scenario_root / "artifacts"
    checkpoint_file = scenario_root / "checkpoint.json"
    run_id = f"{run_root.name}-{scenario.name}"

    config = RuntimeConfig(
        output_dir=str(artifacts_dir),
        checkpoint_file=str(checkpoint_file),
        concurrency=scenario.concurrency,
        sampling_limit=scenario.sampling_limit,
        stats_depth=scenario.stats_depth,
        seed=seed,
    )

    started = perf_counter()
    source_artifacts, run_summary = profile_sources(
        sources=[sqlite_source, duckdb_source],
        source_validation_errors=[],
        config=config,
        run_id=run_id,
    )
    wall_clock_ms = int((perf_counter() - started) * 1000)

    persist_source_artifacts(str(artifacts_dir), source_artifacts)
    persist_run_summary(str(artifacts_dir), run_summary)

    source_metrics = []
    for artifact in sorted(source_artifacts, key=lambda item: item.source_name):
        source_metrics.append(
            {
                "source_name": artifact.source_name,
                "source_type": artifact.source_type,
                "duration_ms": artifact.duration_ms,
                "tables_profiled": artifact.summary.tables_profiled,
                "columns_profiled": artifact.summary.columns_profiled,
                "tables_per_second": compute_throughput(
                    artifact.summary.tables_profiled, artifact.duration_ms
                ),
                "columns_per_second": compute_throughput(
                    artifact.summary.columns_profiled, artifact.duration_ms
                ),
                "errors_count": artifact.summary.errors_count,
            }
        )

    return {
        "scenario": {
            "name": scenario.name,
            "concurrency": scenario.concurrency,
            "sampling_limit": scenario.sampling_limit,
            "stats_depth": scenario.stats_depth.value,
        },
        "summary": {
            "run_id": run_summary.run_id,
            "duration_ms": run_summary.duration_ms,
            "wall_clock_ms": wall_clock_ms,
            "total_tables_profiled": run_summary.total_tables_profiled,
            "total_columns_profiled": run_summary.total_columns_profiled,
            "tables_per_second": compute_throughput(
                run_summary.total_tables_profiled, run_summary.duration_ms
            ),
            "columns_per_second": compute_throughput(
                run_summary.total_columns_profiled, run_summary.duration_ms
            ),
            "total_errors": run_summary.total_errors,
        },
        "sources": source_metrics,
    }


def _parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Run a high table-count benchmark across sqlite and duckdb"
    )
    parser.add_argument("--output-dir", default="artifacts/benchmarks")
    parser.add_argument("--table-count", type=int, default=1000)
    parser.add_argument("--rows-per-table", type=int, default=200)
    parser.add_argument("--seed", type=int, default=1337)
    return parser.parse_args()


def main() -> int:
    args = _parse_args()
    if args.table_count < 1:
        raise ValueError("--table-count must be >= 1")
    if args.rows_per_table < 1:
        raise ValueError("--rows-per-table must be >= 1")

    timestamp = datetime.now(tz=UTC).strftime("%Y%m%dT%H%M%SZ")
    run_root = Path(args.output_dir) / timestamp
    dataset_root = run_root / "dataset"

    spec = DatasetSpec(
        table_count=args.table_count,
        rows_per_table=args.rows_per_table,
    )

    sqlite_path = dataset_root / "high_table_count.sqlite"
    duckdb_path = dataset_root / "high_table_count.duckdb"

    _build_sqlite_dataset(sqlite_path, spec)
    _build_duckdb_dataset(duckdb_path, spec)

    sqlite_source = DataSource(
        name="benchmark_sqlite",
        rel_path=sqlite_path.name,
        ds_type="sqlite",
        abs_path=str(sqlite_path),
    )
    duckdb_source = DataSource(
        name="benchmark_duckdb",
        rel_path=duckdb_path.name,
        ds_type="duckdb",
        abs_path=str(duckdb_path),
    )

    scenarios = [
        BenchmarkScenario(
            name="basic_concurrency_1",
            concurrency=1,
            sampling_limit=0,
            stats_depth=StatsDepth.BASIC,
        ),
        BenchmarkScenario(
            name="basic_concurrency_4",
            concurrency=4,
            sampling_limit=0,
            stats_depth=StatsDepth.BASIC,
        ),
        BenchmarkScenario(
            name="extended_sampled_concurrency_4",
            concurrency=4,
            sampling_limit=100,
            stats_depth=StatsDepth.EXTENDED,
        ),
    ]

    scenario_results = [
        _run_profile_for_scenario(
            run_root=run_root,
            scenario=scenario,
            sqlite_source=sqlite_source,
            duckdb_source=duckdb_source,
            seed=args.seed,
        )
        for scenario in scenarios
    ]

    benchmark_payload = {
        "generated_at": datetime.now(tz=UTC).isoformat(),
        "dataset": asdict(spec),
        "scenarios": scenario_results,
    }

    metrics_path = run_root / "benchmark_metrics.json"
    metrics_path.parent.mkdir(parents=True, exist_ok=True)
    metrics_path.write_text(
        json.dumps(benchmark_payload, indent=2, sort_keys=True), encoding="utf-8"
    )

    print(f"Benchmark metrics written to: {metrics_path}")
    for result in scenario_results:
        scenario: dict[str, Any] = result["scenario"]
        summary: dict[str, Any] = result["summary"]
        print(
            f"{scenario['name']}: duration_ms={summary['duration_ms']}, "
            f"tables_per_second={summary['tables_per_second']}, "
            f"columns_per_second={summary['columns_per_second']}, "
            f"total_errors={summary['total_errors']}"
        )

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
