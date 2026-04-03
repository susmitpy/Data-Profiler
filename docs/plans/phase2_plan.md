## Plan: Phase 2 Multi-DB Profiler (SQLite + DuckDB)

Deliver a backward-compatible Phase 2 extension that profiles mixed SQLite and DuckDB sources in one run, emits unified JSON artifacts with harmonized types, and preserves Phase 1 resilience/checkpoint behaviors. The recommended approach is incremental: first add engine abstraction/factory and DuckDB adapter parity, then layer type harmonization and multi-engine checkpoint semantics, then lock behavior with deterministic multi-DB tests.

**Steps**
1. Phase A - Baseline and dependency setup.
2. Add DuckDB runtime dependency to `pyproject.toml` and confirm importability under `uv run`. This is a prerequisite for adapter/tests. *blocks 5, 6, 11, 12*
3. Capture and document the Phase 2 output schema/version expectations in `README.md` (or docs section) before implementation to prevent drift in model fields and test snapshots. *parallel with 2*
4. Phase B - Multi-engine source ingestion and adapter dispatch.
5. Extend source type models in `src/models/data_source.py` from SQLite-only literal to explicit union (`sqlite`, `duckdb`) while preserving existing field names. *depends on 2*
6. Update source loading/validation in `src/data_sources.py` to accept both supported types, retain unsupported-type errors, and keep per-source continuation semantics identical to Phase 1. *depends on 5*
7. Introduce adapter selection boundary (new factory/registry module under `src/adapters/`, e.g., `factory.py`) that resolves adapter by `source.type` and returns structured errors for unsupported engines. *depends on 5*
8. Refactor `src/main.py` and `src/profiler.py` orchestration to use per-source adapter dispatch instead of a single injected SQLite adapter, while preserving sorting, filters, concurrency, fail-fast behavior, and resilience flow. *depends on 6, 7*
9. Phase C - DuckDB adapter parity and engine-aware stats.
10. Implement `src/adapters/duckdb_adapter.py` conforming to `DatabaseAdapter`: connection, user-table discovery (exclude `duckdb_%`), schema discovery, row counts, and column stats (min/max/distinct/null_count). *depends on 2, 7*
11. Keep SQL/stat logic deterministic across engines by either:
- extending `src/stats_engine.py` with engine-aware query builders, or
- adding adapter-local stats SQL generation and retaining shared identifier quoting helpers.
Choose one path and apply consistently for SQLite and DuckDB to avoid divergence. *depends on 10; parallel with 12*
12. Extend `src/adapters/base.py` only if needed for cross-engine behavior (avoid interface churn unless required by DuckDB/stat-depth constraints). Preserve existing method contract where possible to minimize risk. *depends on 10*
13. Phase D - Type harmonization and output model extensions.
14. Add a dedicated harmonization layer (new module such as `src/type_harmonizer.py`) that maps SQLite and DuckDB declared/physical types into a shared portable taxonomy (e.g., integer, number, text, boolean, datetime, date, time, binary, unknown).
15. Extend profile models in `src/models/profile.py` with harmonized type field(s) at column level and optional engine context in error records where useful for FR-7 diagnostics. *depends on 14*
16. Wire harmonized type assignment in both `src/adapters/sqlite_adapter.py` and `src/adapters/duckdb_adapter.py` so unified artifacts include physical + harmonized representations. *depends on 14, 15*
17. Ensure `src/persistence.py` continues deterministic JSON serialization with stable structure and includes any new harmonized/engine metadata fields. *depends on 15, 16*
18. Phase E - Checkpoint/resume and resilience hardening for mixed engines.
19. Confirm checkpoint key strategy in `src/checkpoint.py` is collision-safe across engines (source-name-only may collide if names repeat across engine types). If collision risk exists, migrate keying to include engine-qualified source identity and provide backward-compatible load handling for existing checkpoints. *depends on 8*
20. Verify resume skip logic in `src/profiler.py` works identically for mixed-engine runs and partial failures, preserving table/source completion semantics and fail-fast behavior. *depends on 19*
21. Emit structured engine-scoped errors in `src/profiler.py` and adapter implementations so failures include engine, source, table context required by FR-7. *depends on 8, 10, 15*
22. Phase F - Tests and fixtures (mandatory completion gate).
23. Add DuckDB fixture setup in `tests/conftest.py` (new builder alongside existing SQLite builder) and new SQL fixture files under `tests/fixtures/` covering nulls, duplicates, empty table, mixed scalar types.
24. Update `tests/unit/test_data_sources.py` for supported engine matrix (`sqlite`, `duckdb`) and unsupported-type continuation assertions. *depends on 5, 6*
25. Add `tests/unit/test_duckdb_adapter.py` for DuckDB discovery/schema/stats and internal-table exclusion behavior. *depends on 10, 23*
26. Add unit tests for harmonization (new file, e.g., `tests/unit/test_type_harmonizer.py`) validating engine-specific mappings and unknown-type fallback. *depends on 14*
27. Extend `tests/unit/test_orchestrator_resilience.py` for mixed-engine partial failure continuation and error attribution.
28. Extend `tests/integration/test_end_to_end.py` with mixed SQLite+DuckDB run, deterministic normalized artifact comparison, and invalid-source coexistence scenarios. *depends on 8, 10, 16, 23*
29. Add/extend integration resume tests to validate checkpoint recovery across mixed engines and pre-completed subsets. *depends on 19, 20, 23*
30. Phase G - Documentation and release readiness.
31. Update `README.md` and `docs/requirements/phase2_requirements.md` traceability notes: supported engines, harmonization rules, checkpoint semantics, known non-goals, and run examples.
32. Run full lint/test pipeline and freeze deterministic expectations for CI (`uv run pytest`, targeted integration reruns) before sign-off. *depends on all prior phases*

**Relevant files**
- `src/main.py` — currently hardcodes SQLite adapter; must switch to per-source adapter dispatch.
- `src/profiler.py` — orchestrates filtering/concurrency/checkpoint/resilience; central place for mixed-engine flow.
- `src/models/data_source.py` — source type literal expansion to include DuckDB.
- `src/data_sources.py` — supported engine validation and source-level error shaping.
- `src/adapters/base.py` — shared adapter contract/capabilities/error shape.
- `src/adapters/sqlite_adapter.py` — existing reference implementation to preserve parity.
- `src/adapters/duckdb_adapter.py` — new engine implementation.
- `src/stats_engine.py` — deterministic stats SQL and sampling logic to generalize or partition by engine.
- `src/type_harmonizer.py` — new portable type mapping layer.
- `src/models/profile.py` — harmonized type fields and optional engine-aware errors.
- `src/checkpoint.py` — checkpoint schema/keying and backward-compatible resume behavior.
- `src/persistence.py` — deterministic JSON output compatibility with new fields.
- `tests/conftest.py` — fixture builders for both engines.
- `tests/fixtures/primary_fixture.sql` — existing SQLite fixture baseline to mirror in DuckDB.
- `tests/unit/test_data_sources.py` — multi-engine source parsing/validation coverage.
- `tests/unit/test_sqlite_adapter.py` — regression guard for SQLite parity.
- `tests/unit/test_duckdb_adapter.py` — new DuckDB adapter contract tests.
- `tests/unit/test_orchestrator_resilience.py` — continuation semantics across engine failures.
- `tests/integration/test_end_to_end.py` — mixed-engine end-to-end + determinism + resume validation.
- `pyproject.toml` — duckdb dependency and tooling consistency.
- `README.md` — operational docs and assumptions.

**Verification**
1. Run `uv run pytest tests/unit/test_data_sources.py tests/unit/test_sqlite_adapter.py tests/unit/test_duckdb_adapter.py tests/unit/test_orchestrator_resilience.py` and confirm multi-engine unit behavior passes.
2. Run `uv run pytest tests/integration/test_end_to_end.py` and verify mixed-engine success/failure continuation, deterministic normalized artifact structure, and checkpoint resume semantics.
3. Execute `uv run python -m src.main --data-sources-file <mixed_sources.json> --data-directory <fixtures_dir> --output-dir <out_dir>` and confirm both engine artifacts plus run summary are produced.
4. Validate output schema includes source->table->column hierarchy, physical and harmonized type fields, and consistent structure across repeated runs (excluding volatile timestamps/durations/run_id).
5. Inject one invalid DuckDB path and one valid SQLite source; verify run continues, records source-level error, and still profiles valid sources.
6. Validate all-null and empty-table columns produce `min/max = null`, `distinct_count = 0`, and non-negative row counts.
7. Validate checkpoint replay by pre-populating partial completion and confirming only remaining table work executes on resume.
8. Run `uv run pytest` full suite to confirm no Phase 1 regressions.

**Decisions**
- Included scope: all Phase 2 Must-have items; Should-have items are deferred unless explicitly prioritized after Must-have closure.
- Harmonization location: central mapping module rather than scattering mappings in each adapter.
- Adapter strategy: per-source dispatch in orchestrator, preserving existing resilience/checkpoint flow.
- Determinism rule: preserve existing sorted processing and stable JSON serialization; timestamps/durations remain intentionally variable.
- Excluded scope for this plan execution: YAML output, histograms, advanced descriptive stats, additional warehouse adapters.

**Further Considerations**
1. Checkpoint identity recommendation: enforce globally unique `source.name` in config or migrate to composite identity (`engine:type + source.name`) to prevent collisions.
2. Type taxonomy recommendation: finalize canonical portable types upfront and keep a documented mapping table for both engines to avoid test churn.
3. Sampling recommendation: if DuckDB deterministic sampling cannot mirror SQLite rowid strategy exactly, document engine-specific deterministic method and assert deterministic behavior per engine in tests.
