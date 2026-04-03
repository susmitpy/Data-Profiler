## Plan: Phase 1 SQLite Profiler End-to-End

Build a production-ready Phase 1 vertical slice that profiles multiple SQLite sources, persists deterministic JSON artifacts (per-source + run summary), and ships full unit/integration tests. The approach uses a small, composable architecture (adapter + orchestrator + persistence + typed models) so SQLite is complete now while keeping extension points for future engines.

**Steps**
1. Phase A - Core contracts and configuration.
2. Add profile domain models in `src/models/profile.py` for run/source/table/column/error artifacts and deterministic serialization defaults; include metadata snapshot fields for sampling/concurrency/stats depth.
3. Refactor `src/models/data_source.py` from dataclasses to Pydantic models for uniform validation/serialization behavior; preserve existing fields (`name`, `rel_path`, `type`, `abs_path`). *depends on 2*
4. Extend `src/config.py` with default profiling knobs: include/exclude filters, sampling limit, concurrency level, stats depth (`basic`/`extended` parse support), output directory, and deterministic seed controls; treat these as baseline defaults only. *parallel with 3*
5. Phase B - Source ingestion and adapter boundaries.
6. Harden `src/data_sources.py` to safely load `data_sources.json`, resolve absolute paths, validate type/path/readability, and emit structured source-level validation errors for unsupported type or missing files while continuing valid sources.
7. Create adapter contract in `src/adapters/base.py` (discovery, row count, column stats, capability flags) with small method surface and explicit error semantics. *depends on 2*
8. Implement SQLite adapter in `src/adapters/sqlite_adapter.py`: discover user tables (exclude `sqlite_%`), collect column schema via PRAGMA, compute row counts, and column stats (min/max/distinct, plus null_count as Should-have). *depends on 7*
9. Add a focused SQL/stats helper in `src/stats_engine.py` to keep SQL-generation logic separate from orchestration and to support sampled vs full-scan query strategy. *parallel with 8 after 7*
10. Phase C - Orchestration, resilience, and persistence.
11. Build orchestrator in `src/profiler.py` that schedules sources and tables with deterministic concurrency, applies include/exclude filters before table work, captures per-table/per-source errors, and continues remaining work.
12. Implement persistence in `src/persistence.py` writing one JSON artifact per source plus a run-summary artifact; ensure stable field naming and deterministic ordering (excluding volatile timestamps/durations).
13. Implement checkpoint/resume support in `src/checkpoint.py` (or within orchestrator): persist progress state per source/table and resume incomplete work after interruption/failure. *depends on 11 and 12*
14. Wire runtime flow in `src/main.py` to parse CLI arguments (prefer `argparse`), merge them over `config.py` defaults with explicit precedence (`CLI > env > config defaults`), ingest/validate sources, run profiling, persist artifacts/checkpoints, and print concise run summary including effective runtime knobs.
15. Phase D - Tests, fixtures, and docs.
16. Add test dependencies and settings in `pyproject.toml` (`pytest`, optional `pytest-cov`) and establish deterministic test config.
17. Create SQLite fixtures under `tests/fixtures/` with mixed types, duplicates, null-heavy columns, and at least one empty table; include a broken/missing source path scenario for resilience coverage.
18. Unit tests:
19. `tests/unit/test_cli.py` for argument parsing, precedence merge, and invalid-input failures.
20. `tests/unit/test_data_sources.py` for ingestion/validation behavior.
21. `tests/unit/test_sqlite_adapter.py` for discovery/schema/stats mapping.
22. `tests/unit/test_stats_engine.py` for SQL strategy and sampled/full-scan semantics.
23. `tests/unit/test_models_profile.py` for schema serialization determinism.
24. `tests/unit/test_orchestrator_resilience.py` for continuation and error aggregation.
24. Integration tests in `tests/integration/test_end_to_end.py`: multi-source run (success + failure), artifact schema assertions, deterministic structure across repeated runs (excluding volatile fields), and checkpoint resume behavior.
25. Update `README.md` with run/test commands, config knobs, output schema summary, assumptions/constraints, and limitations of sampled distinct-count.

**CLI Contract (explicit)**
- Runtime command shape: `uv run python -m src.main [flags]`.
- `--data-sources-file <path>`: override source inventory file path.
- `--data-directory <path>`: override base directory for relative SQLite paths.
- `--output-dir <path>`: override artifact output location.
- `--include-table <pattern>`: repeatable glob/regex-like include filter; if provided, only matching tables are profiled.
- `--exclude-table <pattern>`: repeatable filter applied after include to remove matches.
- `--sampling-limit <int>`: per-table sampled row cap; `0` means full scan.
- `--concurrency <int>`: global worker count; must be `>=1`.
- `--stats-depth <basic|extended>`: accept both; implement `basic` behavior in Phase 1 and record selected value.
- `--seed <int>`: deterministic seed for sampled mode.
- `--checkpoint-file <path>`: override checkpoint location.
- `--resume`: resume from checkpoint when present.
- `--fail-fast`: optional strict mode to abort on first failure (default remains resilient continue-on-error).
- Merge precedence and normalization: parse CLI into optional values, merge with env and config defaults (`CLI > env > defaults`), and emit one immutable effective runtime config object.
- Validation rules: reject negative sampling limits, reject invalid stats-depth enum, reject concurrency less than 1, and return clear CLI error messages before profiling starts.
- Metadata requirement: persist effective config snapshot into run summary and per-source artifacts for reproducibility.

**Relevant files**
- `src/main.py` - parse CLI arguments, resolve effective runtime config, and run full orchestration.
- `src/cli.py` - CLI parser/normalizer with typed validation and precedence merge utilities.
- `src/config.py` - centralized runtime knobs and defaults.
- `src/data_sources.py` - ingestion/validation and source error shaping.
- `src/models/data_source.py` - typed source models.
- `src/models/profile.py` - portable output schema.
- `src/adapters/base.py` - adapter contract boundary.
- `src/adapters/sqlite_adapter.py` - SQLite-specific metadata/stats retrieval.
- `src/stats_engine.py` - query strategy for stats depth/sampling.
- `src/profiler.py` - scheduling, filtering, resilience, aggregation.
- `src/persistence.py` - per-source/run-summary artifact writing.
- `src/checkpoint.py` - resumable run state.
- `pyproject.toml` - dev/test dependency setup.
- `tests/` - unit/integration coverage and fixtures.
- `README.md` - operational documentation and assumptions.

**Verification**
1. Execute `uv run python -m src.main` against configured fixture sources and verify per-source JSON artifacts + run summary are created.
2. Validate source-level behavior: missing path and unsupported type become structured errors while other sources still profile.
3. Validate table discovery excludes internal `sqlite_%` objects and includes user tables.
4. Validate row counts and column metadata match direct SQLite query results for fixture tables.
5. Validate column stats for mixed data, all-null columns, and empty tables; sampled mode emits sampled distinct-count, full-scan mode emits exact distinct-count.
6. Validate CLI overrides take precedence over defaults for include/exclude filters, sampling limit, stats depth, concurrency, output dir, and source list path; verify effective values are reflected in run metadata snapshot.
7. Validate CLI parser validation behavior with failing inputs (`--concurrency 0`, negative sampling limit, unsupported stats depth) and assert clear non-zero-exit error messages.
8. Validate merge precedence with matrix tests (defaults-only, env-only, CLI-only, env+CLI conflict) to confirm deterministic effective config resolution.
9. Validate checkpoint file allows resuming interrupted runs without reprocessing completed tables.
10. Run full test suite (`uv run pytest`) and confirm required unit/integration tests pass.
11. Re-run integration determinism check and compare normalized outputs to ensure structure/field ordering remains identical except volatile timestamps/durations.

**Decisions**
- Include scope: Must-have + Should-have + checkpoint resume (explicitly requested).
- Distinct-count strategy: sampled count in sampled mode; exact count in full-scan mode.
- Output shape: one artifact per source plus run-summary artifact.
- Runtime precedence: CLI arguments override environment values, which override `config.py` defaults.
- CLI strictness: keep resilient default behavior; `--fail-fast` opt-in changes failure policy only for the active run.
- Stats depth behavior: implement `basic`; parse/accept `extended` as reserved without full advanced metrics in Phase 1.
- Non-goals: non-SQLite adapters, advanced histograms/descriptive stats, dashboard/UI.

**Further Considerations**
1. Concurrency model recommendation: parallelize across tables within a source first, then across sources, capped by a single global worker pool to avoid SQLite lock contention.
2. Sampling recommendation: deterministic sampling strategy (fixed seed + stable row ordering fallback) to reduce run-to-run variance when sampling is enabled.
3. Artifact naming recommendation: `<run_id>__<source_slug>.json` for source artifacts and `<run_id>__summary.json` for aggregation to simplify resumability and CI artifact collection.
