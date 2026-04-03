## Plan: Snowflake Parity Implementation

Implement Snowflake as a first-class adapter by reusing the existing adapter/factory/orchestrator architecture, extending source validation + type harmonization + stats SQL generation for Snowflake semantics, then validating parity through deterministic unit tests and mixed-engine integration flows. This keeps output schema unchanged, preserves current resilience behavior, and satisfies the assignment gap while containing scope to parity (not Snowflake-specific platform expansions).

**Steps**
1. Phase 0: Baseline Validation and Guardrail Setup
1. Run required pre-change validation sequence: `uv run pytest`, then `uv run python -m src.main` using current sample args.
2. Confirm no existing pending behavior drift by reviewing baseline docs and expected constraints from `docs/state.md`, `docs/deferred.md`, and `requirement_context/assignment.md`.

2. Phase 1: Source Model and Loader Parity
1. Extend source typing to include Snowflake in `src/models/data_source.py` (`DataSource.ds_type` literal) and propagate strict typing updates where source type casting is used.
2. Update source loading in `src/data_sources.py`:
- Add `snowflake` to supported source types.
- Preserve existing structured validation error behavior.
- Branch path/file validation so local-file checks apply only to `sqlite` and `duckdb`; Snowflake should validate required connection fields instead of filesystem presence.
3. Define Snowflake source validation rules (must-have: `name`, `ds_type`, `db`, `cred_id`; no schema-level filters in this phase per decision).
4. Add or reuse source model fields needed for Snowflake config while keeping backward compatibility for current local engines.

3. Phase 2: Credential Resolution and Secret-Safe Connectivity
1. Extract and adapt credential lookup logic from `scripts/bootstrap_snowflake_from_sqlite.py` into runtime-safe adapter utilities (or inline in Snowflake adapter if small).
2. Implement credential validation for Snowflake path:
- Missing `cred_id` -> source error.
- Unknown credential id -> source error.
- Missing required credential keys -> source/adapter error.
3. Ensure secrets are never logged or serialized in `ProfileError` messages or artifacts.
4. Keep password-based authentication as supported flow for this phase.

4. Phase 3: Snowflake Adapter Implementation (Core)
1. Create `src/adapters/snowflake_adapter.py` implementing `DatabaseAdapter` contract with capability flags consistent with actual behavior (`supports_extended_stats=True` once implemented).
2. Implement deterministic table discovery using Snowflake metadata views, excluding system/internal schemas by default and returning sorted table names.
3. Implement schema extraction with ordinal-order column metadata:
- name, physical type, nullability, default, PK flag (if available), column comment.
- table comment retrieval where available.
4. Implement row count (`COUNT(*)`) with table-scoped error mapping.
5. Implement column profiling path with parity fields:
- min, max, distinct_count, null_count.
- exact and approximate distinct modes (approximate uses Snowflake function when available; explicit documented fallback to exact if not).
6. Implement extended stats when `stats_depth=extended`:
- histogram top buckets.
- numeric descriptive stats (`sample_count`, `mean`, `stddev`, `median`, `p25`, `p75`) for numeric harmonized types only.
7. Implement sampling strategy in Snowflake path for `sampling_limit>0` with seed-aware deterministic behavior as far as Snowflake semantics allow; document determinism caveat if partial.
8. Map adapter errors to structured `AdapterError` codes for connection/discovery/schema/stats failures.

5. Phase 4: Factory, Stats Engine, and Type Harmonizer Integration
1. Register Snowflake adapter in `src/adapters/factory.py` and ensure runtime config knobs are passed through.
2. Extend `src/stats_engine.py` engine branching to support Snowflake-safe sampling and query generation paths used by adapter methods.
3. Extend `src/type_harmonizer.py` with Snowflake declared-type mapping to taxonomy (`integer`, `number`, `text`, `boolean`, `datetime`, `date`, `time`, `binary`, `unknown`) without regressions to SQLite/DuckDB behavior.
4. Verify orchestrator and checkpoint behavior in `src/profiler.py`/`src/checkpoint.py` stays engine-agnostic with engine-qualified identity keys.

6. Phase 5: Tests (Deterministic First, Live Optional)
1. Unit tests (new/updated):
- Source validation and loader behavior for Snowflake entries and errors.
- Snowflake adapter discovery/schema/row-count/stats result mapping.
- Distinct-count mode SQL path behavior.
- Sampling query behavior and seed semantics.
- Snowflake type harmonization.
- Structured error mapping for auth/discovery/schema/stats failures.
2. Integration tests:
- Add deterministic mock-backed Snowflake integration path to existing end-to-end patterns in `tests/integration/test_end_to_end.py` (mixed-engine + partial failure + checkpoint resume expectations including Snowflake identity).
- Add optional live Snowflake marker-based tests (opt-in only), not mandatory in default CI (per decision).
3. Update `tests/conftest.py` fixtures for Snowflake mock connectors/credentials.
4. If needed, define pytest marker configuration in project config to cleanly separate optional live tests.

7. Phase 6: Documentation and Traceability Updates
1. Update `docs/state.md` with completed Snowflake runtime support, parity scope, and validation evidence.
2. Update `docs/deferred.md` to remove Snowflake adapter support as pending; keep Databricks and post-parity optimizations deferred.
3. Update Snowflake requirements/doc notes to reflect implemented behaviors and explicit fallbacks:
- approximate distinct fallback policy.
- sampling determinism constraints.
- RESULT_SCAN policy (used/not used and fallback behavior).
- required Snowflake privileges, connectivity, warehouse/role assumptions.
4. Ensure docs include run examples for single-engine and mixed-engine Snowflake runs.

8. Phase 7: Mandatory Post-Change Validation and Quality Gate
1. Run required post-change execution sequence:
- `uv run pytest`
- `uv run python -m src.main [args]`
2. Run quality gate in required order:
- `uv run ruff format`
- `uv run ruff check`
- `npx pyright`
3. Resolve all lint/type failures and re-run affected checks until clean.
4. Confirm artifact schema compatibility and deterministic structure against current expectations.

**Parallelism and Dependencies**
1. Can run in parallel:
- Phase 1 source-model updates and early test scaffolding setup.
- Phase 6 draft documentation notes while implementation is in progress (final edits still depend on completed behavior).
2. Must be sequential:
- Adapter implementation (Phase 3) depends on validated source/credential model (Phases 1-2).
- Factory/stats/harmonizer integration (Phase 4) depends on adapter behavior decisions.
- Integration tests (Phase 5) depend on completed adapter wiring.
- Final docs and quality gate (Phases 6-7) depend on all code/test changes.

**Relevant files**
- `src/models/data_source.py` — extend source model typing/fields for Snowflake entries and identity compatibility.
- `src/data_sources.py` — update supported source types, add Snowflake-specific validation flow, preserve structured errors.
- `src/adapters/base.py` — contract reference for new adapter conformance.
- `src/adapters/factory.py` — register Snowflake adapter and pass runtime knobs.
- `src/adapters/snowflake_adapter.py` — new core Snowflake adapter implementation.
- `src/stats_engine.py` — add Snowflake query/sampling branches used by adapter stats calls.
- `src/type_harmonizer.py` — add Snowflake type mapping path.
- `src/profiler.py` — verify mixed-engine and fail-fast/continue semantics remain correct with Snowflake.
- `src/checkpoint.py` — verify resume behavior with snowflake-qualified identities.
- `scripts/bootstrap_snowflake_from_sqlite.py` — reuse credential and connectivity patterns where appropriate.
- `tests/conftest.py` — add Snowflake mock fixture support.
- `tests/unit/test_snowflake_adapter.py` — new unit suite for adapter behavior and error mapping.
- `tests/unit/test_type_harmonizer.py` — extend with Snowflake mappings.
- `tests/integration/test_end_to_end.py` — extend mixed-engine and resume scenarios to include Snowflake behavior.
- `docs/state.md` — record implemented state and validation evidence.
- `docs/deferred.md` — clear Snowflake support from deferred list.
- `docs/requirements/phase3_requirements_snowflake.md` — ensure implementation notes/fallbacks align with delivery.
- `pyproject.toml` — optional pytest marker config for live Snowflake tests.

**Verification**
1. Automated:
1. `uv run pytest` passes with new Snowflake unit tests and deterministic mock-backed integration coverage.
2. Optional live tests pass when marker and credentials are provided.
3. `uv run ruff check` passes with no lint issues.
4. `npx pyright` passes with no type errors.
2. Runtime/Artifacts:
1. `uv run python -m src.main --data-sources-file ... --data-directory ... --output-dir ...` succeeds for mixed sqlite+duckdb+snowflake source list.
2. Per-source Snowflake artifact and run summary are emitted with existing schema shape.
3. Repeated identical runs produce deterministic structural equality after timestamp/duration normalization.
3. Resilience/Semantics:
1. fail-fast mode aborts on first Snowflake failure.
2. default mode aggregates Snowflake errors and continues with remaining sources.
3. checkpoint resume skips completed snowflake-qualified source/table keys correctly.

**Decisions**
- Include in scope: Snowflake parity with existing runtime architecture and output schema.
- Exclude for this phase: schema-level include/exclude source filters, Databricks support, new artifact formats, major non-Snowflake re-architecture.
- Testing decision: deterministic mock-based Snowflake coverage in default CI, plus optional live marker tests.
- Credential mode: password-based auth for this phase.

**Further Considerations**
1. Approximate distinct policy recommendation: implement Snowflake approximate aggregate when supported; otherwise deterministic fallback to exact with explicit metadata/doc note.
2. RESULT_SCAN recommendation: keep behind strict correctness guard (optional optimization only) and ship parity without RESULT_SCAN first if time-constrained.
3. Concurrency recommendation: preserve global concurrency knob but document conservative defaults for warehouse cost/load control.
