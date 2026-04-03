## Plan: Phase 4 Databricks SQL Warehouse Parity

Implement Databricks SQL Warehouse as a first-class adapter with parity to SQLite, DuckDB, and Snowflake, while preserving current artifact schema, checkpoint/resume semantics, deterministic output structure, and continue-on-error behavior. This plan explicitly incorporates the source shape currently used in `data_sources.json`:
- `ds_type: databricks_sql`
- `db: samples.bakehouse`
- `cred_id: databricks_sql_cred`

The implementation will support this shape directly (or normalize it to canonical Databricks fields internally) so existing source entries remain usable.

**Steps**
1. Phase 0: Baseline and guardrail setup.
1. Run required pre-change checks for non-doc work: `uv run pytest`.
2. Validate current baseline behavior and confirm docs context in `docs/state.md`, `docs/deferred.md`, and `requirement_context/assignment.md`.

2. Phase 1: Source schema and loader parity.
1. Extend supported source types in `src/data_sources.py` and `src/models/data_source.py` to include Databricks.
2. Accept `databricks_sql` as a valid source type for backward compatibility with current inventory.
3. Define Databricks source validation behavior:
- Required for current config shape: `name`, `ds_type`, `db`, `cred_id`.
- Optional expansion path for strict requirement parity: `host`, `http_path`, `catalog`, `schema`, timeout/warehouse label.
4. Add normalization logic from `db` to catalog/schema when possible:
- Example: `samples.bakehouse` -> catalog `samples`, schema `bakehouse`.
- If format is invalid, emit structured `invalid_databricks_source` error.
5. Keep mixed-engine ingestion semantics unchanged: valid sources continue even when some Databricks entries fail validation.

3. Phase 2: Credential resolution (Snowflake-like behavior).
1. Add `src/adapters/databricks_auth.py` mirroring Snowflake credential loading patterns.
2. Read cred store from `PROFILER_CRED_STORE_FILE` with default `cred_store.json`.
3. Validate credential store existence/JSON/object-shape and `cred_id` presence.
4. Validate Databricks credential payload fields:
- Required baseline: `server_hostname`, `http_path`, `access_token`.
5. Ensure secret-safe errors and logs: never print `access_token`.

4. Phase 3: Databricks adapter implementation.
1. Add `src/adapters/databricks_adapter.py` implementing `DatabaseAdapter` contract.
2. Connection path uses Databricks SQL connector pattern:
- `sql.connect(server_hostname=..., http_path=..., access_token=...)`.
3. Discovery uses metadata views (`information_schema.tables`) scoped by catalog/schema and excludes internal/system schemas by default.
4. Schema extraction uses `information_schema.columns` with ordinal order and includes nullability/default/comment where available.
5. Table comment extraction from metadata views where available.
6. Row count implementation with explicit Databricks behavior and table-scoped error mapping.
7. Column stats parity:
- min, max, distinct_count, null_count
- exact and approximate distinct modes
- explicit fallback if approximate query shape is unavailable.
8. Extended stats parity (`stats_depth=extended` only):
- histogram top buckets
- numeric descriptive stats (`sample_count`, `mean`, `stddev`, `median`, `p25`, `p75`) for harmonized numeric columns.
9. Structured Databricks error taxonomy (`databricks_connection_error`, discovery/schema/stats errors) with retryable classification where feasible.

5. Phase 4: Factory, stats engine, and type harmonizer integration.
1. Register Databricks adapter in `src/adapters/factory.py`.
2. Extend `src/stats_engine.py` for Databricks sampling and query-shape generation:
- full scan for `sampling_limit=0`
- bounded sampled path for `sampling_limit>0`
- deterministic/seed caveats documented.
3. Extend `src/type_harmonizer.py` with Databricks type mappings to existing taxonomy:
- `integer`, `number`, `text`, `boolean`, `datetime`, `date`, `time`, `binary`, `unknown`.
4. Preserve output schema parity with no Databricks-only artifact branch.

6. Phase 5: Orchestration, checkpoint, and resilience parity.
1. Keep existing orchestrator behavior in `src/profiler.py` (mixed-engine dispatch, include/exclude filters, concurrency).
2. Ensure Databricks identity keys use existing engine-qualified format (`databricks:<source_name>` or normalized ds_type equivalent).
3. Validate fail-fast and continue-on-error behavior for Databricks source and table failures.
4. Ensure checkpoint resume skips completed Databricks tables/sources correctly.

7. Phase 6: Tests (unit + integration).
1. Unit tests:
- `tests/unit/test_data_sources.py`: Databricks source validation and compatibility with `databricks_sql` entries.
- `tests/unit/test_databricks_auth.py`: credential loading and error mapping.
- `tests/unit/test_databricks_adapter.py`: discovery/schema/row_count/stats/extended stats/query fallback behavior using mocked connector.
- `tests/unit/test_stats_engine.py`: Databricks sampling, approximate distinct, numeric descriptive query shape.
- `tests/unit/test_type_harmonizer.py`: Databricks type mappings.
- adapter factory dispatch coverage for Databricks.
2. Integration tests:
- Add Databricks to mixed-engine run coverage.
- Partial failure scenario with one Databricks source failing while others complete.
- Checkpoint/resume scenario including Databricks table identities.
- Artifact schema/determinism assertions for Databricks outputs.
3. Optional live Databricks marker tests can be added; default CI remains deterministic with mocks/stubs.

8. Phase 7: Docs, evidence, and completion gate.
1. Update `README.md` with Databricks setup, credentials, and mixed-run examples.
2. Update `docs/state.md` with implementation details and validation evidence.
3. Update `docs/deferred.md` to remove Databricks adapter as pending.
4. Add Databricks assumptions: required privileges, Unity Catalog visibility, warehouse availability, timeout/cost guidance, and determinism caveats.
5. Run mandatory post-change verification for code changes:
- `uv run pytest`
- `uv run python -m src.main [args]`
- `uv run ruff format`
- `uv run ruff check`
- `npx pyright`
- confirm script summary reports zero errors.

**Source-Shape Compatibility Decision (important for current inventory)**
1. Keep `databricks_sql` as accepted ds_type so existing entries continue to load.
2. Treat `db` as a compact scope token (`catalog.schema`) for compatibility.
3. Resolve connection details from credential store (`server_hostname`, `http_path`, `access_token`) via `cred_id`, same pattern as Snowflake.
4. Optionally support canonical Databricks source fields (`host`, `http_path`, `catalog`) in parallel; if both forms are present, prefer explicit canonical fields and log deterministic validation warnings/errors for conflicting values.

**Relevant files**
- `src/models/data_source.py` - Databricks source typing and optional fields.
- `src/data_sources.py` - source validation, ds_type compatibility handling, db normalization.
- `src/models/cred.py` - Databricks credential typed payload.
- `src/adapters/databricks_auth.py` - credential load/validation from cred store.
- `src/adapters/databricks_adapter.py` - Databricks metadata/stats implementation.
- `src/adapters/factory.py` - adapter registration and dispatch.
- `src/stats_engine.py` - Databricks query strategy for sampling/distinct/extended stats.
- `src/type_harmonizer.py` - Databricks type harmonization mappings.
- `src/profiler.py` - mixed-engine orchestration behavior.
- `tests/unit/test_data_sources.py` - source/cred validation tests.
- `tests/unit/test_databricks_auth.py` - auth validation tests.
- `tests/unit/test_databricks_adapter.py` - adapter behavior tests.
- `tests/unit/test_stats_engine.py` - SQL/query-shape tests for Databricks branches.
- `tests/unit/test_type_harmonizer.py` - mapping tests.
- `tests/integration/test_end_to_end.py` - mixed-engine and resume integration coverage.
- `README.md` - Databricks setup and runtime examples.
- `docs/state.md` - implementation status update.
- `docs/deferred.md` - deferred list cleanup.

**Verification**
1. `uv run pytest` passes with Databricks unit and integration coverage.
2. `uv run python -m src.main ...` succeeds with mixed-engine sources and reports zero errors for valid source sets.
3. Artifacts remain schema-compatible and deterministic (excluding volatile timestamps/durations).
4. Databricks credential and source failures are structured, actionable, and secret-safe.

**Decisions**
- Preserve backward compatibility with current `data_sources.json` Databricks shape.
- Reuse Snowflake-style `cred_id` loading model for Databricks.
- Keep output schema unchanged and avoid Databricks-specific artifact branching.
- Use deterministic, bounded query strategies and expose cost/performance knobs through existing runtime config.
