# Phase 4 Requirements: Databricks SQL Warehouse Parity for Data Profiler

## 1) Problem Statement
Extend the profiler to support Databricks SQL Warehouse as a first-class engine with feature parity to current SQLite, DuckDB, and Snowflake behavior, so a single run can produce consistent and comparable profile artifacts across local and cloud sources.

This phase closes the remaining assignment gap: required support for Databricks (SQL warehouse) in addition to Snowflake, DuckDB, and SQLite.

## 2) Scope Objective
Everything currently implemented for SQLite, DuckDB, and Snowflake must be implemented for Databricks with equivalent behavior unless an explicit Databricks platform limitation exists.

When a limitation exists, implementation must:
1. Preserve output schema compatibility.
2. Emit clear, structured errors or null fields where appropriate.
3. Document rationale and fallback behavior.

## 3) Assignment Traceability
This phase directly satisfies these assignment requirements:
1. Supported databases include Databricks SQL Warehouse.
2. Per-table metadata: row count, full schema, nullability, comments if available.
3. Per-column metadata/stats: min, max, distinct-count estimate, physical datatype.
4. Portable schema for cross-engine comparison.
5. Configurable speed-vs-accuracy controls.
6. Persistent outputs consumable by downstream tools.
7. Resilience and resumability across large schema scans.

## 4) Current Baseline to Match (Parity Contract)
Databricks adapter and runtime integration must match current system behavior for:
1. Adapter architecture via common adapter contract.
2. Source validation and error reporting semantics.
3. Basic and extended stats depth behavior.
4. Sampling, distinct-count mode, concurrency, include/exclude filters.
5. Checkpoint/resume semantics with engine-qualified source identity.
6. Deterministic artifact structure and summary outputs.
7. Runtime metadata snapshot completeness in artifacts.
8. Fail-fast and continue-on-error behavior.

## 5) In Scope (Must)
1. Databricks source type support in configuration and source loader.
2. Databricks adapter implementing all required contract methods.
3. Adapter registration in factory and orchestration path.
4. Full table/column metadata extraction, including comments when available.
5. Basic column stats parity: min, max, distinct_count, null_count.
6. Extended stats parity: histogram and numeric descriptive statistics.
7. Distinct-count mode parity: exact and approximate.
8. Sampling parity: deterministic and engine-appropriate Databricks strategy.
9. Row-count mode parity behavior with explicit Databricks handling.
10. Structured source/table errors for Databricks failures.
11. Integration into checkpoint/resume and fail-fast behavior.
12. End-to-end artifact persistence with existing output schema.
13. Comprehensive unit and integration tests for Databricks paths.
14. Documentation updates for assumptions, privileges, connectivity, and limits.
15. Source-specific Databricks performance optimizations comparable in intent to existing SQLite/DuckDB/Snowflake optimizations.

## 6) Out of Scope (This Phase)
1. New artifact formats beyond existing JSON outputs.
2. Semantic type inference beyond existing harmonized taxonomy.
3. Major re-architecture of non-Databricks engines.
4. Non-SQL Databricks connectors (files API, Delta Sharing API, Spark runtime jobs) outside SQL warehouse query path.

## 7) Source Configuration Requirements

### SR-1: Databricks Source Schema
Data source entries must support Databricks SQL Warehouse configuration with fields sufficient to connect and scope discovery.

Required fields:
1. name
2. ds_type set to databricks
3. host (workspace hostname)
4. http_path (SQL warehouse HTTP path)
5. catalog (default catalog for discovery)
6. cred_id (credential lookup key)

Optional fields:
1. schema include/exclude constraints
2. warehouse identifier label for observability
3. query timeout override

Acceptance criteria:
1. Missing/invalid required fields produce structured source validation errors.
2. Unsupported configuration combinations are rejected with actionable messages.
3. Valid Databricks entries coexist with sqlite, duckdb, and snowflake in one run.

### SR-2: Credential Resolution
Credentials must be loaded by cred_id from credential store.

Supported auth in this phase:
1. Personal Access Token (PAT) (required baseline).
2. Optional service principal token flow if already supported by credential model.

Acceptance criteria:
1. Missing credential id yields source-level error.
2. Missing required credential fields yields source-level error.
3. Authentication failures do not crash entire run unless fail-fast is enabled.
4. Secrets are never printed in logs or artifacts.

## 8) Adapter Functional Requirements

### FR-1: Table Discovery
Databricks adapter must discover profile-eligible base tables in configured catalog and applicable schemas.

Acceptance criteria:
1. System/internal schemas are excluded by default.
2. User tables are returned deterministically sorted.
3. Discovery errors are mapped to structured adapter errors.
4. Discovery supports large schema counts without exhausting driver memory.

### FR-2: Schema Extraction
Databricks adapter must extract per-column schema details:
1. column name
2. declared physical type
3. nullability
4. default value where available
5. primary key indicator where available (null when unavailable)
6. column comment where available

And per-table metadata:
1. table name
2. table comment where available
3. catalog and schema identifiers for stable qualification

Acceptance criteria:
1. Column ordering matches ordinal position.
2. Missing metadata maps to null, not schema breakage.
3. Comments are persisted when available from Databricks metadata APIs/views.
4. Fully qualified naming is unambiguous across catalog/schema/table.

### FR-3: Row Count
Databricks adapter must provide table row count for profiled tables.

Acceptance criteria:
1. Returns non-negative integer.
2. Empty table returns 0.
3. Query errors are table-scoped and do not block other tables.
4. Row count mode behavior is explicit and reflected in metadata.

### FR-4: Basic Column Stats
For each column, Databricks adapter must compute:
1. min_value
2. max_value
3. distinct_count
4. null_count

Acceptance criteria:
1. All-null columns produce min/max null and distinct_count 0.
2. Values are type-compatible with existing artifact model.
3. Distinct-count exact mode uses exact semantics.

### FR-5: Distinct Count Modes
Databricks adapter must support distinct_count_mode parity.

Acceptance criteria:
1. exact mode uses exact distinct count semantics.
2. approximate mode uses Databricks-compatible approximate distinct function.
3. If approximate path is unavailable for a specific query shape, fallback is explicit and documented.

### FR-6: Sampling Strategy
Databricks adapter must support deterministic sampled profiling aligned with sampling_limit and seed semantics.

Acceptance criteria:
1. sampling_limit=0 runs full-scan behavior.
2. sampling_limit>0 applies Databricks-compatible bounded sampling strategy.
3. Seed influences repeatability where engine behavior allows.
4. Sampling behavior and determinism caveats are documented.

### FR-7: Extended Stats
When stats_depth is extended, Databricks adapter must compute:
1. histogram buckets (top frequent values)
2. numeric descriptive stats for harmonized numeric columns:
   - sample_count
   - mean
   - stddev
   - median
   - p25
   - p75

Acceptance criteria:
1. Extended stats run only in extended mode.
2. Non-numeric columns omit numeric descriptive stats.
3. SQL execution remains warehouse-efficient and bounded by sampling config.

### FR-8: Adapter Capabilities
Databricks adapter must accurately expose capability flags in adapter capabilities model.

Acceptance criteria:
1. Capabilities reflect actual implemented behavior.
2. Orchestrator behavior remains consistent with capabilities contract.

## 9) Databricks-Specific Optimization Requirements (Must)

### DBX-1: Metadata Pushdown
Use metadata/catalog views and SQL-native introspection to avoid scanning data tables for discovery/schema extraction.

Acceptance criteria:
1. Discovery/schema extraction does not trigger full data reads.
2. Metadata queries are bounded to configured catalog/schema filters.

### DBX-2: Predicate/Projection Pushdown for Stats
Stats queries must select only required columns and apply bounded sampling predicates before aggregation where possible.

Acceptance criteria:
1. No SELECT * in profiling stats queries.
2. Query plans remain bounded and suitable for large tables.

### DBX-3: Approximation Path for Cardinality
Approximate distinct path must be available for performance-sensitive runs.

Acceptance criteria:
1. approximate mode materially reduces warehouse cost/time versus exact mode on high-cardinality columns (validated by benchmark notes or test evidence).
2. Output schema remains identical between modes.

### DBX-4: Concurrency Guardrails
Databricks adapter/orchestrator must honor concurrency controls to prevent warehouse overload.

Acceptance criteria:
1. Per-source and table-level concurrency obeys global runtime knobs.
2. Defaults are conservative for cloud warehouse cost control.

### DBX-5: Retryable Error Classification
Transient Databricks SQL errors (for example transport or temporary execution failures) must be classified distinctly from hard failures.

Acceptance criteria:
1. Structured error payload identifies retryable vs non-retryable class.
2. Continue-on-error behavior remains deterministic.

## 10) Type Harmonization Requirements

### TH-1: Databricks Type Mapping
Harmonizer must map Databricks declared types into existing taxonomy:
1. integer
2. number
3. text
4. boolean
5. datetime
6. date
7. time
8. binary
9. unknown

Acceptance criteria:
1. Common Databricks SQL types map deterministically.
2. Unknown/unhandled types map to unknown safely.
3. Existing sqlite, duckdb, and snowflake mappings remain unchanged.

### TH-2: Artifact Parity
Column artifacts from Databricks must include:
1. physical_type
2. harmonized_type
3. column_schema
4. stats

Acceptance criteria:
1. Output shape is identical to other engines.
2. Downstream consumers require no Databricks-specific parsing branch.

## 11) Orchestration and Runtime Requirements

### OR-1: Mixed-Engine Runs
Runs may include sqlite, duckdb, snowflake, and databricks sources simultaneously.

Acceptance criteria:
1. Engine dispatch selects correct adapter per source type.
2. Source/table concurrency behavior remains consistent.
3. One engine failure does not stop other engines unless fail-fast.

### OR-2: Checkpoint and Resume
Checkpoint identity and resume logic must include Databricks sources.

Acceptance criteria:
1. Identity remains engine-qualified.
2. Resume skips completed Databricks tables/sources correctly.
3. Checkpoint schema compatibility remains explicit.

### OR-3: Fail-Fast and Continue-on-Error
Databricks errors must follow existing runtime semantics.

Acceptance criteria:
1. fail-fast aborts promptly on first relevant failure.
2. Default mode continues and aggregates structured errors.

## 12) Persistence and Artifact Requirements

### PR-1: Per-Source Artifacts
Databricks sources produce per-source artifacts using existing naming conventions.

### PR-2: Summary Artifact
Run summary must include Databricks source counts, durations, and error totals.

### PR-3: Determinism
Artifact structure and key ordering remain deterministic under same input/config (excluding volatile timestamps and durations).

### PR-4: Config Traceability
Persisted runtime metadata must include Databricks-relevant config values used during execution (sampling, distinct mode, stats depth, concurrency, fail-fast).

## 13) Security and Compliance Requirements
1. Credential files must not be persisted into artifacts.
2. Logs must redact or avoid sensitive connection details.
3. Errors must remain actionable without exposing secrets.
4. Documentation must define least-privilege Databricks permissions.
5. Network and token assumptions must be explicit for local and CI environments.

## 14) Databricks Operational Assumptions to Document
1. Required privileges for metadata discovery and profiling queries.
2. SQL warehouse availability/state assumptions.
3. Catalog/schema visibility assumptions and Unity Catalog constraints.
4. Supported authentication mode(s) for this phase.
5. Network/connectivity prerequisites.
6. Known function or SQL dialect differences affecting stats queries.
7. Cost and timeout considerations for large scans.

## 15) Performance Requirements
1. Databricks queries should prefer metadata views and bounded sampled scans where possible.
2. Stats queries must avoid unnecessary full-table heavy operations in sampled mode.
3. Concurrency defaults should prevent excessive warehouse load and cost spikes.
4. Profiling large Databricks schemas should remain operationally tractable under documented knobs.
5. Approximate distinct and sampling controls must provide measurable speed/cost tradeoff options.

## 16) Testing Requirements

### Unit Tests (Must)
1. Databricks source model validation and loader behavior.
2. Databricks adapter SQL construction and result mapping.
3. Databricks type harmonization mappings.
4. Distinct-count mode behavior in Databricks query path.
5. Sampling query behavior and deterministic semantics where supported.
6. Error mapping for authentication, discovery, schema, and stats failures.
7. Capability advertisement and factory dispatch registration.

### Integration Tests (Must)
1. End-to-end run with at least one valid Databricks source.
2. Mixed-engine run covering sqlite + duckdb + snowflake + databricks.
3. Partial failure scenario where one Databricks source fails and others succeed.
4. Checkpoint/resume scenario including Databricks tables.
5. Extended stats output validation for Databricks numeric columns.
6. Artifact schema and determinism checks for Databricks output branches.

### Test Infrastructure Requirements
1. Tests must be deterministic and isolated.
2. If live Databricks is unavailable in CI, provide mock/stub integration strategy plus optional live test marker.
3. Clearly separate unit (offline) and integration (potentially online) suites.
4. Include at least one benchmark-style validation for approximate distinct and/or sampling speed tradeoff.

## 17) Documentation Deliverables (Must)
1. Databricks setup and credential configuration guide.
2. Privilege and connectivity assumptions section.
3. Runtime examples for Databricks-only and mixed-engine runs.
4. Known limitations and fallback behavior.
5. Validation evidence summary (tests, sample run outputs, performance notes).
6. Performance tuning guidance for sampling/concurrency/distinct modes.

## 18) Definition of Done
This phase is complete only when all are true:
1. Databricks SQL Warehouse is supported by core profiler runtime.
2. Feature parity with sqlite, duckdb, and snowflake is achieved for required metadata/stats behavior.
3. Mixed-engine profiling works in one run.
4. Databricks source-specific optimization requirements are implemented and validated.
5. Artifacts remain schema-compatible and deterministic.
6. Databricks unit and integration tests are present and passing in supported environments.
7. Required docs are updated, including cloud assumptions, privileges, and cost/performance guidance.
8. Deferred list is updated to remove Databricks adapter support as pending item.

## 19) Deferred After This Phase
1. Additional warehouse adapters beyond assignment minimum.
2. Advanced semantic profiling/inference beyond current taxonomy.
3. Additional output formats and downstream native sink integrations.
4. Warehouse-specific adaptive optimization policies beyond baseline parity.
