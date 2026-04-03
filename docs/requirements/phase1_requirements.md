# Phase 1 Requirements: SQLite Data Profiler

## 1) Problem Statement (assignment-driven)
Build a configurable data-profiling utility that scans multiple SQLite databases and persists a compact, portable summary of table and column metadata/statistics for downstream consumption.

This phase focuses only on SQLite to deliver a complete end-to-end vertical slice (discovery -> profiling -> persistence -> tests) with clear extension points for other engines later.

## 2) Users and Jobs-To-Be-Done
- Primary user: platform/data engineer running local or CI profiling jobs.
- Job: "When I have one or more SQLite database files, I want to run a single command and get persisted profile artifacts, so I can inspect schema/stats quickly and feed downstream tools."

## 3) Context and Constraints

### Confirmed constraints
- Runtime command: `uv run python -m src.main` from repository root.
- Data source inventory exists in `data_sources.json`.
- Initial implementation scope is SQLite only.
- Project is Python 3.12+ with `uv` workflow.

### Assumptions to validate
- SQLite files are accessible on local filesystem at resolved paths.
- Input data sources include only valid SQLite entries for phase 1.
- Profiling user has read permission for all database files.
- Databases are not concurrently locked for writes in a way that prevents read queries.

## 4) Scope Boundary (MoSCoW)

### Must have (Phase 1)
1. Read configured SQLite data sources from `data_sources.json`.
2. Validate each configured source before profiling (path exists, type is sqlite).
3. For each source, discover all user tables.
4. For each table, collect:
   - table name
   - row count
   - full schema: column name, SQLite declared type, nullability, default value (if present), primary key flag
   - table/column comments as `null` (SQLite has no native comments)
5. For each column, collect:
   - physical datatype (SQLite declared type)
   - minimum value
   - maximum value
   - distinct-count estimate
6. Provide a portable output schema that is stable across runs and suitable for future cross-engine normalization.
7. Persist profiling output to disk as JSON.
8. Expose configuration knobs for speed vs accuracy:
   - table include/exclude filters
   - per-table row sampling limit
   - concurrency level across tables and/or sources
   - stats depth (`basic` vs `extended`, where phase 1 can implement `basic` only and parse `extended` as reserved)
9. Handle failures per source/table and continue processing remaining work; emit structured error entries.
10. Ship complete automated tests:
    - unit tests for core components
    - integration tests executing end-to-end against real SQLite fixtures

### Should have (Phase 1, if time allows)
1. Null count per column.
2. Deterministic run summary metrics (tables scanned, columns scanned, failures, duration).
3. Incremental checkpoint file to support resumable runs after failure.

### Could have (deferred)
1. Histograms for numeric/date-like columns.
2. Additional descriptive statistics (mean, stddev where meaningful).
3. Pluggable output formats (YAML/Parquet) beyond JSON.

### Won't have (Phase 1)
1. Snowflake, Databricks, DuckDB adapters.
2. Warehouse-specific optimizations (predicate pushdown beyond SQLite query planning concerns).
3. Full semantic type inference (currency, email, category, etc.).
4. UI/dashboard; CLI/log output and persisted files are sufficient.

## 5) Functional Requirements with Acceptance Criteria

### FR-1: Data source ingestion
- Requirement: System must load and validate configured data sources.
- Acceptance criteria:
  - Given a valid SQLite source entry, it is accepted for profiling.
  - Given a non-sqlite type, system reports unsupported type and skips it.
  - Given a missing file path, system records source-level error and continues with other sources.

### FR-2: Schema discovery
- Requirement: System must enumerate profile-eligible tables and columns per source.
- Acceptance criteria:
  - Includes standard user tables.
  - Excludes SQLite internal tables by default (for example `sqlite_%`).
  - Captures column metadata consistently for every discovered table.

### FR-3: Table-level statistics
- Requirement: System must compute row count for each profiled table.
- Acceptance criteria:
  - Row count is non-negative integer.
  - Empty tables return 0.
  - Failures are captured per table without aborting entire run.

### FR-4: Column-level statistics
- Requirement: System must compute min/max and distinct-count estimate per column.
- Acceptance criteria:
  - Works for numeric, text, and date/time-like stored values (as represented in SQLite).
  - For all-null columns, min/max are null and distinct-count estimate is 0.
  - Distinct-count estimate is exact when full-scan mode is enabled.

### FR-5: Configurable profiling depth and speed
- Requirement: System must allow tuning runtime vs fidelity.
- Acceptance criteria:
  - Sample size knob affects query strategy and is reflected in run metadata.
  - Concurrency knob controls worker count deterministically.
  - Table include/exclude filters are applied before profiling begins.

### FR-6: Portable profile artifact
- Requirement: System must persist one or more JSON artifacts conforming to a defined profile schema.
- Acceptance criteria:
  - Artifact includes run metadata (timestamp, version, config snapshot).
  - Artifact contains source -> table -> column hierarchy with required fields.
  - Output is deterministic in field naming and structure.

### FR-7: Operational resilience
- Requirement: System must tolerate partial failures and produce usable output.
- Acceptance criteria:
  - Failure in one table does not prevent other tables from being processed.
  - Failure in one source does not prevent other sources from being processed.
  - Error details include source id, table (if applicable), and reason.

## 6) Non-Functional Requirements
1. Correctness:
   - Stats and metadata must match direct SQLite query results for tested fixtures.
2. Performance (phase-1 target):
   - Must complete profiling of 3 local SQLite databases with 100+ total tables in practical local time (target under 5 minutes on a typical developer machine, assuming moderate table sizes).
3. Determinism:
   - Same input + same config yields structurally identical output (ignoring timestamps/durations).
4. Observability:
   - Log progress at source/table granularity and summarize counts/failures.
5. Maintainability:
   - Clear adapter boundary so non-SQLite engines can be added with minimal profiler-core changes.

## 7) Recommended Phase-1 Architecture Requirements
1. Adapter interface:
   - `DatabaseAdapter` contract for discovery and stats operations.
   - `SQLiteAdapter` concrete implementation for phase 1.
2. Profiler orchestrator:
   - Schedules source/table profiling with configurable concurrency.
3. Statistics engine:
   - Encapsulates SQL generation for table/column stats.
4. Persistence layer:
   - Writes validated profile model(s) to JSON file(s).
5. Domain models:
   - Typed models for run/source/table/column/error to enforce output schema consistency.

## 8) Test Requirements (Mandatory in Phase 1)

### Unit tests
Must cover:
1. Source parsing/validation (`data_sources.json` to internal model).
2. SQLite table/column discovery query mapping.
3. Stats computation logic, including null-heavy and empty-table edge cases.
4. Filtering and sampling configuration behavior.
5. Output serialization model validation.
6. Error mapping and continuation behavior.

### Integration tests
Must cover:
1. End-to-end run via profiler entrypoint on fixture SQLite DB(s).
2. Multi-source execution where at least one source fails and others succeed.
3. Generated JSON artifact schema and required fields.
4. Deterministic output structure across repeated runs (excluding volatile fields).

### Test fixture requirements
1. At least one small fixture DB with:
   - multiple tables
   - mixed data types
   - nulls
   - duplicate values
   - empty table
2. Optional second fixture containing problematic values (very long strings, unusual date text, etc.).

## 9) Definition of Done (Phase 1)
Phase 1 is complete only when all are true:
1. Running `uv run python -m src.main` profiles configured SQLite sources and writes JSON output.
2. Output includes table and column metadata/statistics defined in Must-have scope.
3. Config knobs for sampling/filtering/concurrency are implemented and documented.
4. Unit tests and integration tests are present and passing locally.
5. Failure handling is non-fatal and captured in output.
6. Documentation explains assumptions, constraints, and how to run/profile/test.

## 10) Deferred to Phase 2+
1. Additional database engines (Snowflake, Databricks, DuckDB).
2. Cross-engine type harmonization policy finalization.
3. Advanced statistics and incremental resume hardening.
4. Production orchestration concerns (scheduling, retries, external metrics sink).
