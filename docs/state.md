# Implementation State

Last validated: 2026-04-03
Validation basis:
- Code inspection across src and tests
- Full test run: `uv run pytest` -> 48 passed
- Removed backward compatibility features: environment variable aliases, JSON field aliases, checkpoint schema version changed to 1

## What Is Implemented

### Core runtime and configuration (Phase 1 baseline)
- Typed runtime config with defaults and validation (`sampling_limit`, `concurrency`, `stats_depth`, `distinct_count_mode`, `row_count_mode`, `seed`, `sqlite_tuned_reads`, checkpoint/resume, fail-fast).
- Typed runtime config with defaults and validation (`sampling_limit`, `concurrency`, `stats_depth`, `distinct_count_mode`, `row_count_mode`, `seed`, `sqlite_tuned_reads`, `cred_store_file`, checkpoint/resume, fail-fast).
- CLI parser with precedence merge `CLI > env > defaults`.
- CLI parser includes credential-store override support via `--cred-store-file` / `PROFILER_CRED_STORE_FILE` with precedence merge `CLI > env > defaults`.
- Main runtime entrypoint profiles sources and persists artifacts + summary.
- Main runtime entrypoint now mirrors runtime stdout/stderr to `logs/<run_id>.log` while execution is in progress.
- Runtime now emits info-level operational logs across source loading, adapter dispatch, profiling orchestration, and artifact persistence.

### Source ingestion and validation
- Data source inventory loading from JSON.
- Supports four engines: `sqlite`, `duckdb`, `snowflake`, and `databricks`.
- Invalid entries, unsupported engines, and missing/unreadable files are emitted as structured source errors while valid sources continue.
- Snowflake entries validate required source fields (`db`, `cred_id`) and credential-store references before runtime profiling.
- Databricks entries accept `databricks_sql` as source-type compatibility input and normalize to runtime engine `databricks`.
- Databricks entries validate required `cred_id` and `db` scope (`catalog.schema`), and support optional canonical `host`/`http_path`/`catalog`/`schema` fields.

### Adapter architecture and engine dispatch
- Adapter contract implemented (`DatabaseAdapter`).
- `SQLiteAdapter` implemented for discovery, schema, row count, and column stats.
- `DuckDBAdapter` implemented for discovery, schema, row count, and column stats.
- `SnowflakeAdapter` implemented for discovery, schema, row count, and column stats.
- `DatabricksAdapter` implemented for discovery, schema, row count, table comments, and column stats with exact/approx distinct fallback behavior.
- Databricks discovery now includes physical table types exposed by Unity Catalog (`BASE TABLE`, `MANAGED`, `EXTERNAL`) and excludes system schemas so managed sample datasets are profiled.
- Snowflake source `db` now accepts both `database` and `schema.database` forms; when schema is provided it is used as the default discovery scope and unqualified table resolution schema.
- Snowflake schema profiling now tolerates unavailable key-metadata views by treating primary-key metadata as optional instead of failing table profiling.
- `SQLiteAdapter` now reuses a single connection across schema, row count, and per-column profiling inside table-level profiling to reduce reconnect overhead.
- `DuckDBAdapter` now reuses a single connection across schema, row count, comments, and per-column profiling inside table-level profiling to reduce reconnect overhead.
- SQLite and DuckDB adapter operations now explicitly close opened connections after each operation to prevent file-descriptor exhaustion in high table-count runs.
- `DuckDBAdapter` captures and persists table/column comments when exposed by the engine metadata (`duckdb_tables()`, `duckdb_columns()`).
- `SQLiteAdapter` leaves comments null because SQLite does not expose native table/column comments via portable metadata APIs.
- `SQLiteAdapter` and `DuckDBAdapter` now advertise `supports_extended_stats=True`.
- `AdapterFactory` dispatches adapter per source engine and now injects runtime knobs into adapter behavior.

### Stats and harmonization
- Shared SQL/stats helper with engine-specific sampling and identifier quoting.
- SQL identifier quoting is now engine-aware; Databricks queries use backtick-quoted identifiers while SQLite/DuckDB/Snowflake continue using ANSI double quotes.
- Sampling strategies are now engine-specific:
  - SQLite: predicate-based rowid sampling to avoid global sort-heavy sampling.
  - DuckDB: native `USING SAMPLE reservoir(... ROWS) REPEATABLE(...)` sampling.
  - Databricks: seeded `ORDER BY rand(seed) LIMIT N` sampling for bounded profiling runs.
- Type harmonization module maps SQLite and DuckDB declared types to a shared taxonomy:
- Type harmonization module maps SQLite, DuckDB, and Snowflake declared types to a shared taxonomy:
  - `integer`, `number`, `text`, `boolean`, `datetime`, `date`, `time`, `binary`, `unknown`
- Column artifacts include both `physical_type` and `harmonized_type`.
- Basic depth (`stats_depth=basic`) captures min, max, distinct_count, and null_count.
- Distinct-count collection is now configurable with `distinct_count_mode`:
  - `exact` uses exact distinct counting.
  - `approximate` uses engine-native `APPROX_COUNT_DISTINCT` (DuckDB, Snowflake, Databricks) for faster cardinality estimation.
- Extended depth (`stats_depth=extended`) captures histogram buckets (top frequency values) and richer numeric descriptive stats for numeric columns:
  - `sample_count`, `mean`, `stddev`, `median`, `p25`, `p75`
- DuckDB extended numeric descriptive stats are now computed in SQL (AVG, STDDEV_POP, MEDIAN, QUANTILE_CONT) rather than pulling sampled values into Python.
- Runtime behavior is now wired so extended work executes only when `stats_depth=extended` and is propagated from config through profiler orchestration to adapters.
- Snowflake sampled profiling uses seeded hash ordering and bounded `LIMIT` sampling for deterministic query construction.
- Databricks numeric descriptive stats use SQL-native `PERCENTILE_APPROX` and related aggregations.

### Engine-specific performance knobs
- SQLite row-count collection supports `row_count_mode`:
  - `exact`: `COUNT(*)`
  - `estimated`: uses `sqlite_stat1` estimate when available, with automatic fallback to exact count.
- SQLite read-path tuning can be enabled via `sqlite_tuned_reads=true`, applying read-focused pragmas (`temp_store`, `cache_size`, `mmap_size`, `optimize`) best-effort.

### Orchestration, resilience, and checkpointing
- Orchestrator profiles sources/tables with include/exclude filters and concurrent table profiling.
- Continue-on-error behavior with optional fail-fast.
- Structured source/table errors include engine context.
- Checkpoint/resume implemented using engine-qualified identities (`<engine>:<source_name>`).
- A source is checkpointed as completed only when none of its tables failed; `--resume` retries failed tables and skips completed ones.
- Checkpoint schema is strict `schema_version=1`; the optional `profiling_settings` field is absent in older checkpoints, which still load.
- Finished tables are written to chunk files (`src/chunks.py`) before being checkpointed. Source artifacts are written per source inside `profile_sources`, then the source is marked complete, then its chunks are deleted.
- Resume keeps the checkpoint's `run_id`, merges chunks into complete artifacts, and fails if the profiling settings changed.
- Checkpoint, chunk and artifact writes are atomic (temp file, then replace).

### Persistence and artifacts
- Deterministic JSON serialization with stable key ordering.
- Artifact outputs:
  - Per-source: `<run_id>__<source_slug>.json`
  - Run summary: `<run_id>__summary.json`
- Artifacts include source -> table -> column hierarchy and runtime metadata snapshot.

### Performance validation and benchmark notes
- Added reproducible high table-count benchmark runner: `scripts/benchmark_high_table_count.py`.
- Benchmark runner synthesizes large SQLite and DuckDB datasets, executes multiple profiling scenarios, and records timing and throughput metrics (`tables_per_second`, `columns_per_second`).
- Benchmark outputs persist to `artifacts/benchmarks/<timestamp>/benchmark_metrics.json`.
- Published benchmark notes and measured results in `docs/benchmarks/high_table_count_validation.md`.

### Snowflake migration utility
- Added standalone bootstrap script: `scripts/bootstrap_snowflake_from_sqlite.py`.
- Script reads Snowflake credentials from `cred_store.json`, creates requested Snowflake databases, and loads schema/data from matching SQLite files.

### Test coverage in repository
- Unit tests for CLI, source loading, SQLite adapter, DuckDB adapter, stats engine, profile model serialization, orchestrator resilience, type harmonizer, and benchmark throughput helper behavior.
- Integration tests for mixed-engine end-to-end behavior, deterministic normalized structure, invalid-source coexistence, checkpoint resume, and extended stats depth output.
- Added Databricks-focused unit tests for credential loading (`test_databricks_auth.py`) and adapter behavior (`test_databricks_adapter.py`).
- Added adapter factory registration test coverage for Databricks (`databricks`)
- Added/updated unit tests for:
  - engine-specific sampling query generation,
  - approximate distinct SQL path,
  - numeric descriptive SQL query generation,
  - new CLI/env runtime knobs (`distinct_count_mode`, `row_count_mode`, `sqlite_tuned_reads`),
  - expanded runtime metadata snapshot serialization.

## Implementation Notes vs Original Plan Language
- Internal source attribute naming uses `ds_type`.
- Checkpoint schema uses `schema_version=1`.
- `ColumnStats` now includes `histogram` and `numeric_descriptive` fields in the persisted schema; in basic mode these remain empty (`[]`) / null.
