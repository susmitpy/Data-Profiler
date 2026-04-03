# Phase 2 Requirements: Multi-Database Data Profiler with DuckDB Support

## 1) Problem Statement (assignment-driven)
Extend the configurable data-profiling utility to support multiple database engines, starting with DuckDB, while maintaining SQLite compatibility. This enables profiling across heterogeneous data sources to build a comprehensive enterprise knowledge graph, capturing metadata and statistics from diverse warehouse connectors as outlined in the job description.

Phase 2 focuses on establishing a true multi-database system with adapter-based architecture, cross-engine type harmonization, and incremental profiling capabilities to support ingestion pipelines for the knowledge platform.

## 2) Users and Jobs-To-Be-Done
- Primary users: Platform/data engineers and data scientists running profiling jobs across multiple database types.
- Job: "When I have SQLite and DuckDB database files (or connections), I want to run a single command and get unified persisted profile artifacts, so I can feed normalized metadata into the knowledge graph and semantic index for consistent BI insights."

## 3) Context and Constraints

### Confirmed constraints
- Builds on Phase 1 SQLite implementation.
- Runtime command: `uv run python -m src.main` from repository root.
- Data source inventory exists in `data_sources.json`, extended to support multiple engine types.
- DuckDB support added alongside existing SQLite.
- Project is Python 3.12+ with `uv` workflow.
- Aligns with job description: Ingestion pipelines, warehouse connectors, deterministic interpreters.

### Assumptions to validate
- DuckDB files are accessible on local filesystem or via connection strings.
- Input data sources include valid SQLite and DuckDB entries.
- Profiling user has read permissions for all database files/connections.
- Databases are not concurrently locked in ways that prevent read queries.
- DuckDB and SQLite share sufficient SQL dialect overlap for profiling queries.

## 4) Scope Boundary (MoSCoW)

### Must have (Phase 2)
1. Extend data source configuration to support DuckDB alongside SQLite.
2. Implement DuckDBAdapter following the same DatabaseAdapter contract as SQLiteAdapter.
3. Validate each configured source (path exists, type is supported: sqlite or duckdb).
4. For each source, discover all user tables (excluding internal tables).
5. For each table, collect same metadata as Phase 1: name, row count, schema, comments (null for both engines).
6. For each column, collect same statistics as Phase 1: physical datatype, min/max, distinct-count estimate.
7. Implement cross-engine type harmonization: Map SQLite and DuckDB declared types to a common portable schema.
8. Support multi-database runs: Profile all configured sources in a single execution.
9. Persist unified profiling output to disk as JSON, with engine-specific metadata.
10. Maintain all Phase 1 configuration knobs (filters, sampling, concurrency).
11. Handle failures per source/table and continue processing; emit structured error entries.
12. Implement incremental checkpointing for resumable runs after partial failures.
13. Ship updated automated tests covering multi-DB scenarios.

### Should have (Phase 2, if time allows)
1. Null count per column for both engines.
2. Deterministic run summary metrics (sources scanned, tables scanned, columns scanned, failures, duration).
3. Basic histograms for numeric columns in both engines.
4. Pluggable output formats: Add YAML support beyond JSON.

### Could have (deferred)
1. Additional descriptive statistics (mean, stddev for numeric columns).
2. Semantic type inference (currency, email, category) across engines.
3. Query history integration for profiling hints.

### Won't have (Phase 2)
1. Snowflake, Databricks, or other warehouse adapters.
2. Full semantic index or knowledge graph integration.
3. UI/dashboard; CLI/log output and persisted files remain sufficient.
4. Advanced DuckDB-specific optimizations (e.g., parallel query execution).

## 5) Functional Requirements with Acceptance Criteria

### FR-1: Multi-Engine Data Source Ingestion
- Requirement: System must load, validate, and differentiate configured data sources across engines.
- Acceptance criteria:
  - Given valid SQLite/DuckDB source entries, they are accepted for profiling.
  - Given unsupported type, system reports error and skips it.
  - Given missing/invalid paths, system records source-level error and continues.

### FR-2: Cross-Engine Schema Discovery
- Requirement: System must enumerate profile-eligible tables and columns consistently across engines.
- Acceptance criteria:
  - Includes standard user tables for both SQLite and DuckDB.
  - Excludes engine-internal tables (sqlite_%, duckdb_%).
  - Captures column metadata with harmonized types.

### FR-3: Unified Table-Level Statistics
- Requirement: System must compute row count for each profiled table across engines.
- Acceptance criteria:
  - Row count is non-negative integer for both engines.
  - Empty tables return 0.
  - Failures captured per table without aborting run.

### FR-4: Harmonized Column-Level Statistics
- Requirement: System must compute min/max and distinct-count estimate per column with type normalization.
- Acceptance criteria:
  - Works for numeric, text, and date/time-like values in both engines.
  - For all-null columns, min/max are null and distinct-count is 0.
  - Type harmonization maps engine-specific types to common schema (e.g., INTEGER -> integer).

### FR-5: Incremental Profiling and Checkpointing
- Requirement: System must support resumable runs with checkpoint files.
- Acceptance criteria:
  - Checkpoint file tracks completed sources/tables.
  - On restart, skips already profiled items.
  - Checkpoint includes run metadata and partial results.

### FR-6: Unified Portable Profile Artifact
- Requirement: System must persist JSON artifacts with multi-engine support.
- Acceptance criteria:
  - Artifact includes run metadata (timestamp, version, config, engines profiled).
  - Contains source -> table -> column hierarchy with harmonized fields.
  - Output deterministic in structure across engines.

### FR-7: Enhanced Operational Resilience
- Requirement: System must tolerate partial failures across multiple engines.
- Acceptance criteria:
  - Failure in one engine does not prevent others from processing.
  - Error details include engine type, source id, table, and reason.
  - Checkpointing enables recovery from mid-run failures.

## 6) Non-Functional Requirements
1. Correctness:
   - Stats and metadata must match direct query results for both engines.
2. Performance (phase-2 target):
   - Must complete profiling of mixed SQLite/DuckDB sources with 100+ total tables in under 10 minutes on typical hardware.
3. Determinism:
   - Same inputs/config yields identical output structure (excluding timestamps/durations).
4. Observability:
   - Log progress at engine/source/table granularity with multi-DB summaries.
5. Maintainability:
   - Adapter pattern enables easy addition of new engines with minimal core changes.

## 7) Recommended Phase-2 Architecture Requirements
1. Extended Adapter Interface:
   - `DatabaseAdapter` contract enhanced for type harmonization methods.
   - `SQLiteAdapter` and `DuckDBAdapter` concrete implementations.
2. Type Harmonization Layer:
   - Central mapping service for engine-specific types to portable schema.
3. Incremental Profiler Orchestrator:
   - Manages checkpointing and resume logic alongside concurrency.
4. Enhanced Statistics Engine:
   - Engine-aware SQL generation with harmonized result processing.
5. Persistence Layer:
   - Multi-engine aware JSON serialization with versioned schema.
6. Domain Models:
   - Extended models for engine metadata, harmonized types, checkpoints.

## 8) Test Requirements (Mandatory in Phase 2)

### Unit Tests
Must cover:
1. Multi-engine source parsing/validation.
2. DuckDB table/column discovery and type mapping.
3. Cross-engine stats computation and harmonization.
4. Checkpoint serialization/deserialization.
5. Error handling across engines.
6. Output model validation with mixed sources.

### Integration Tests
Must cover:
1. End-to-end multi-DB run on fixture SQLite and DuckDB files.
2. Mixed success/failure scenarios (e.g., valid SQLite + invalid DuckDB).
3. Checkpoint resume functionality.
4. Unified JSON artifact with harmonized types.
5. Deterministic output across repeated multi-DB runs.

### Test Fixture Requirements
1. Maintain Phase 1 SQLite fixtures.
2. Add DuckDB fixture with:
   - Multiple tables, mixed types, nulls, duplicates, empty table.
   - DuckDB-specific features (e.g., generated columns if applicable).
3. Optional fixture with cross-engine edge cases (type mismatches, large datasets).

## 9) Definition of Done (Phase 2)
Phase 2 is complete only when all are true:
1. Running `uv run python -m src.main` profiles configured SQLite and DuckDB sources, writing unified JSON output.
2. Output includes harmonized table/column metadata/statistics across engines.
3. Incremental checkpointing and resume work for partial failures.
4. Unit and integration tests pass for multi-DB scenarios.
5. Documentation covers multi-engine assumptions, type harmonization, and checkpointing.
6. Phase 1 functionality remains intact and backward-compatible.

## 10) Deferred to Phase 3+
1. Additional database engines (Snowflake, Databricks, etc.).
2. Full semantic index integration and knowledge graph ingestion.
3. Advanced statistics (histograms, distributions) and ML-based type inference.
4. Production orchestration (Airflow/Prefect integration, external metrics).
5. Query history analysis and profiling hints.
6. Vector search and embedding schema support.

## 11) Traceability Notes

- Engines implemented in this phase: `sqlite`, `duckdb`.
- Harmonization strategy: central mapping module converts engine-specific declared types to a shared taxonomy.
- Checkpoint semantics: completed table/source identity uses engine-qualified source key to avoid collisions across mixed-engine runs.
- Non-goals retained for Phase 2: YAML output, advanced descriptive stats, and additional warehouse adapters.