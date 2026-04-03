# Phase 3 Requirements: Snowflake Parity for Data Profiler

## 1) Problem Statement
Extend the profiler to support Snowflake as a first-class engine with feature parity to current SQLite and DuckDB behavior, so a single run can produce consistent and comparable profile artifacts across local and warehouse sources.

This phase closes an explicit assignment gap: required support for Snowflake in addition to DuckDB and SQLite.

## 2) Scope Objective
Everything currently implemented for SQLite and DuckDB must be implemented for Snowflake with equivalent behavior unless an explicit Snowflake platform limitation exists.

When a limitation exists, the implementation must:
1. Preserve output schema compatibility.
2. Record clear, structured errors or null fields.
3. Document the reason and fallback behavior.

## 3) Assignment Traceability
This phase directly satisfies these assignment requirements:
1. Supported databases must include Snowflake.
2. Per-table metadata: row count, full schema, nullability, comments if available.
3. Per-column metadata/stats: min, max, distinct-count estimate, physical datatype.
4. Configurable speed-vs-accuracy knobs.
5. Resilience and resumability.
6. Persisted portable outputs for downstream consumption.

## 4) Current Baseline to Match
The Snowflake adapter and orchestration integration must match current system behavior for:
1. Adapter architecture via common adapter contract.
2. Source validation and error reporting semantics.
3. Basic and extended stats depth behavior.
4. Sampling, distinct-count mode, concurrency, include/exclude filters.
5. Checkpoint/resume semantics with engine-qualified source identity.
6. Deterministic artifact structure and summary outputs.

## 5) In Scope (Must)
1. Snowflake source type support in configuration and source loader.
2. Snowflake adapter implementing all required contract methods.
3. Adapter registration in factory and orchestration path.
4. Full table/column metadata extraction, including comments when available.
5. Basic column stats parity: min, max, distinct_count, null_count.
6. Extended stats parity: histogram and numeric descriptive statistics.
7. Distinct-count mode parity: exact and approximate.
8. Sampling parity: deterministic and engine-appropriate Snowflake strategy.
9. Row-count mode parity with explicit Snowflake behavior (exact required, optional estimated mode if defined).
10. Structured source/table errors for Snowflake failures.
11. Integration into checkpoint/resume and fail-fast behavior.
12. End-to-end artifact persistence with existing output schema.
13. Comprehensive unit and integration tests for Snowflake paths.
14. Documentation updates for assumptions, privileges, connectivity, and limitations.

## 6) Out of Scope (This Phase)
1. Databricks adapter implementation.
2. New artifact formats beyond existing JSON outputs.
3. Semantic type inference beyond existing harmonized taxonomy.
4. Major re-architecture of non-Snowflake engines.

## 7) Source Configuration Requirements

### SR-1: Snowflake Source Schema
Data source entries must support Snowflake source configuration with fields sufficient to connect and scope discovery.

Required fields:
1. name
2. ds_type set to snowflake
3. db (database name)
4. cred_id (credential lookup key)

Optional fields:
1. schema include/exclude constraints if introduced in this phase
2. role or warehouse override if supported by design

Acceptance criteria:
1. Invalid/missing required fields produce structured source validation errors.
2. Unsupported Snowflake config combinations are rejected with actionable messages.
3. Valid Snowflake entries coexist with sqlite and duckdb entries in the same run.

### SR-2: Credential Resolution
Credentials must be loaded by cred_id from credential store with password-based auth as primary flow.

Acceptance criteria:
1. Missing credential id yields source-level error.
2. Missing required credential fields yields source-level error.
3. Authentication failures do not crash entire run unless fail-fast is enabled.
4. Secrets are never printed in logs or artifacts.

## 8) Adapter Functional Requirements

### FR-1: Table Discovery
Snowflake adapter must discover profile-eligible base tables in configured database and applicable schemas.

Acceptance criteria:
1. Internal/system schemas are excluded by default.
2. User tables are returned deterministically sorted.
3. Discovery errors are mapped to structured adapter errors.

### FR-2: Schema Extraction
Snowflake adapter must extract per-column schema details:
1. column name
2. declared physical type
3. nullability
4. default value where available
5. primary key indicator where available
6. column comment where available

And per-table metadata:
1. table name
2. table comment where available

Acceptance criteria:
1. Column ordering matches ordinal position.
2. Missing metadata maps to null, not schema breakage.
3. Comments are persisted when exposed by Snowflake metadata views.

### FR-3: Row Count
Snowflake adapter must provide table row count for profiled tables.

Acceptance criteria:
1. Returns non-negative integer.
2. Empty table returns 0.
3. Query errors are table-scoped and do not block other tables.

### FR-4: Basic Column Stats
For each column, Snowflake adapter must compute:
1. min_value
2. max_value
3. distinct_count
4. null_count

Acceptance criteria:
1. All-null columns produce min/max null and distinct_count 0.
2. Values are type-compatible with existing artifact model.
3. Distinct-count mode exact uses exact counting.

### FR-5: Distinct Count Modes
Snowflake adapter must support distinct_count_mode parity.

Acceptance criteria:
1. exact mode uses exact distinct count semantics.
2. approximate mode uses Snowflake approximate distinct function when available.
3. If approximate path is not available for a given query shape, fallback behavior is explicit and documented.

### FR-6: Sampling Strategy
Snowflake adapter must support deterministic sampled profiling path aligned with sampling_limit and seed semantics.

Acceptance criteria:
1. sampling_limit=0 runs full-scan behavior.
2. sampling_limit>0 applies Snowflake-compatible sampling/limiting strategy.
3. Seed influences repeatability where Snowflake supports seeded sampling.
4. Sampling behavior is documented when deterministic guarantees are partial.

### FR-7: Extended Stats
When stats_depth is extended, Snowflake adapter must compute:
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
3. SQL execution is warehouse-efficient and bounded by sampling config.

### FR-8: Adapter Capabilities
Snowflake adapter must accurately expose capability flags in adapter capabilities model.

Acceptance criteria:
1. Capabilities reflect actual implemented behavior.
2. Orchestrator behavior remains consistent with capabilities contract.

### FR-9: RESULT_SCAN Optimization (Conditional)
Snowflake adapter may use RESULT_SCAN when it avoids redundant computation for repeated metadata/stats access patterns.

Acceptance criteria:
1. RESULT_SCAN usage is optional and only enabled when query flow guarantees correctness.
2. Output values must be identical to the non-RESULT_SCAN path for the same input/config.
3. If RESULT_SCAN is unavailable or unsuitable, adapter falls back automatically to standard queries.
4. Implementation documents when RESULT_SCAN is used and any associated constraints.

## 9) Type Harmonization Requirements

### TH-1: Snowflake Type Mapping
Harmonizer must map Snowflake declared types into existing taxonomy:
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
1. Common Snowflake types are mapped deterministically.
2. Unknown/unhandled types map to unknown safely.
3. Existing sqlite and duckdb mappings remain unchanged.

### TH-2: Artifact Parity
Column artifacts from Snowflake must include:
1. physical_type
2. harmonized_type
3. column_schema
4. stats

Acceptance criteria:
1. Output shape is identical to other engines.
2. Downstream consumers require no Snowflake-specific parsing branch.

## 10) Orchestration and Runtime Requirements

### OR-1: Mixed-Engine Runs
Runs may include sqlite, duckdb, and snowflake sources simultaneously.

Acceptance criteria:
1. Engine dispatch selects correct adapter per source type.
2. Source/table concurrency behavior remains consistent.
3. One engine failure does not stop other engines unless fail-fast.

### OR-2: Checkpoint and Resume
Checkpoint identity and resume logic must include Snowflake sources.

Acceptance criteria:
1. Identity remains engine-qualified.
2. Resume skips completed Snowflake tables/sources correctly.
3. Schema version compatibility remains explicit.

### OR-3: Fail-Fast and Continue-on-Error
Snowflake errors must follow existing runtime semantics.

Acceptance criteria:
1. fail-fast aborts promptly on first relevant failure.
2. Default mode continues and aggregates structured errors.

## 11) Persistence and Artifact Requirements

### PR-1: Per-Source Artifacts
Snowflake sources produce per-source artifacts using existing naming conventions.

### PR-2: Summary Artifact
Run summary must include Snowflake source counts, durations, and error totals.

### PR-3: Determinism
Artifact structure and key ordering remain deterministic under same input/config (excluding volatile timestamps and durations).

## 12) Security and Compliance Requirements
1. Credential files must not be persisted into artifacts.
2. Logs must redact or avoid sensitive connection details.
3. Errors must remain actionable without exposing secrets.
4. Documentation must define least-privilege Snowflake role expectations.

## 13) Snowflake Operational Assumptions to Document
1. Required privileges for metadata discovery and profiling queries.
2. Required warehouse access and cost/performance tradeoffs.
3. Supported authentication mode for this phase (password-based).
4. Network/connectivity prerequisites.
5. Metadata source assumptions (information schema/account usage views).
6. Limitations and differences from local engines.

## 14) Performance Requirements
1. Snowflake queries should prefer metadata views and bounded sampled scans where possible.
2. Stats queries must avoid unnecessary full-table heavy operations in sampled mode.
3. Concurrency defaults should prevent excessive warehouse load.
4. Profiling large Snowflake schemas should remain operationally tractable under documented knobs.
5. Where applicable, RESULT_SCAN should be considered as a performance optimization, with correctness-preserving fallback.

## 15) Testing Requirements

### Unit Tests (Must)
1. Snowflake source model validation and loader behavior.
2. Snowflake adapter SQL construction and result mapping.
3. Snowflake type harmonization mappings.
4. Distinct-count mode behavior in Snowflake query path.
5. Sampling query behavior and deterministic semantics where supported.
6. Error mapping for authentication, discovery, schema, and stats failures.

### Integration Tests (Must)
1. End-to-end run with at least one valid Snowflake source.
2. Mixed-engine run covering sqlite + duckdb + snowflake.
3. Partial failure scenario where one Snowflake source fails and others succeed.
4. Checkpoint/resume scenario including Snowflake tables.
5. Extended stats output validation for Snowflake numeric columns.

### Test Infrastructure Requirements
1. Tests must be deterministic and isolated.
2. If live Snowflake is unavailable in CI, provide mock/stub integration strategy plus optional live test marker.
3. Clearly separate unit (offline) and integration (potentially online) suites.

## 16) Documentation Deliverables (Must)
1. Snowflake setup and credential configuration guide.
2. Privilege and connectivity assumptions section.
3. Runtime examples for single-engine and mixed-engine runs.
4. Known limitations and fallback behavior.
5. Validation evidence summary (tests, sample run outputs, performance notes).
6. RESULT_SCAN usage policy: when it is used, when it is not used, and fallback behavior.

## 17) Definition of Done
This phase is complete only when all are true:
1. Snowflake is supported by core profiler runtime (not only bootstrap script).
2. Feature parity with sqlite and duckdb is achieved for required metadata/stats behaviors.
3. Mixed-engine profiling works in one run.
4. Artifacts remain schema-compatible and deterministic.
5. Snowflake unit and integration tests are present and passing in supported environments.
6. Required docs are updated, including cloud assumptions and privilege requirements.
7. Deferred list is updated to remove Snowflake adapter support as pending item.

## 18) Deferred After This Phase
1. Databricks SQL Warehouse adapter parity.
2. Advanced Snowflake-specific optimizations beyond parity.
3. Additional output formats and semantic enrichment.
