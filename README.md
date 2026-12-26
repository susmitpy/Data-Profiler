# Multi-Engine Data Profiler

Multi-Engine Data Profiler: A configurable Python tool for profiling hundreds of tables across Snowflake, Databricks, DuckDB, and SQLite. Collects row counts, schema, column stats (min, max, distinct count, nulls), and harmonized types. Supports sampling, concurrency, checkpoint/resume, and outputs deterministic JSON artifacts for downstream analysis. Includes robust CLI, adapter-based architecture, and comprehensive test coverage.

Note: The folder `artifacts` is excluded from version control. Explore the contents of the folder `runs` for execution outputs for the commands mentioned in the below quick run section.

## Quick Run

- Refer to `.env.example` and create `.env`.
- Refer to `cred_store.json.example` and create `cred_store.json`.
- Run the Snowflake bootstrapping script:

```bash
uv run python scripts/bootstrap_snowflake_from_sqlite.py --cred-store cred_store.json --data-sources data_sources.json --data-dir data
```

- Run tests:

```bash
uv run pytest
```

- Perform benchmark profiling run:

```bash
uv run python scripts/benchmark_high_table_count.py
```

- Run the main script:

```bash
uv run python -m src.main
```

Key capabilities:

- Source ingestion and validation from `data_sources.json`
- Engine-aware adapter dispatch (`sqlite`, `duckdb`, `snowflake`, `databricks`)
- Unified source -> table -> column artifacts with harmonized column types
- Resilient orchestration with optional checkpoint resume
- Deterministic JSON structure and sorted processing
- Unit and integration coverage for mixed-engine scenarios

## Data Setup

### SQLite and DuckDB sample datasets

Data can be downloaded from the provided link and placed in the `data` directory. The `data_sources.json` file should be updated to reflect the relative paths and types of the data sources. 

Download Link: [Download Link](https://huggingface.co/datasets/susmitpy/data-profiler/tree/main)

The following are the original source links for the data:
- Gas Stations: [Download Link](https://bird-bench.oss-cn-beijing.aliyuncs.com/dev.zip)
- CRM Sales: [Download Link](https://github.com/ikebude/CRM-Sales-Analysis/tree/main)
- Sakila: [Download Link](https://www.kaggle.com/datasets/atanaskanev/sqlite-sakila-sample-database?select=SQLite3+Sakila+Sample+Database+ERD.png)

### Snowflake migration utility

- Added standalone bootstrap script: `scripts/bootstrap_snowflake_from_sqlite.py`.
- Script reads Snowflake credentials from `cred_store.json`, creates requested Snowflake databases, and loads schema/data from matching SQLite files. Refer to `cred_store.json.example` for expected credential structure.

```bash
uv run python scripts/bootstrap_snowflake_from_sqlite.py --cred-store cred_store.json --data-sources data_sources.json --data-dir data
```

`data_sources.json` also includes an entry for the snowflake provided sample data.

### Databricks SQL

Databricks SQL Warehouse source used is `samples.bakehouse`. Access is configured via credentials in `cred_store.json` and source entries in `data_sources.json`.

Optional canonical source fields are also supported: `host`, `http_path`, `catalog`, `schema`.

## Run

```bash
uv run python -m src.main [flags]
```

During execution, runtime stdout/stderr is also written to:

- `logs/<run_id>.log`

### CLI flags

- `--data-sources-file <path>`: data source inventory file (default `data_sources.json`)
- `--data-directory <path>`: base path for relative source paths (default `data`)
- `--cred-store-file <path>`: credential store for warehouse sources (default `cred_store.json`)
- `--output-dir <path>`: output artifact directory (default `artifacts`)
- `--include-table <pattern>`: repeatable include pattern (glob semantics)
- `--exclude-table <pattern>`: repeatable exclude pattern applied after include
- `--sampling-limit <int>`: per-table row limit for sampled mode, `0` means full scan
- `--concurrency <int>`: worker count, must be `>= 1`
- `--stats-depth <basic|extended>`: parse both values; Phase 1 implements `basic`
- `--seed <int>`: deterministic seed metadata for sampled mode
- `--checkpoint-file <path>`: checkpoint location
- `--resume`: resume from checkpoint when present (see [Checkpoint and resume](#checkpoint-and-resume))
- `--fail-fast`: abort on first source/table failure

### Precedence

Effective runtime config precedence is `CLI > env > defaults`.

Supported environment variables:

- `PROFILER_DATA_SOURCES_FILE`
- `PROFILER_DATA_DIRECTORY`
- `PROFILER_CRED_STORE_FILE`
- `PROFILER_OUTPUT_DIR`
- `PROFILER_INCLUDE_TABLE`
- `PROFILER_EXCLUDE_TABLE`
- `PROFILER_SAMPLING_LIMIT`
- `PROFILER_CONCURRENCY`
- `PROFILER_STATS_DEPTH`
- `PROFILER_SEED`
- `PROFILER_CHECKPOINT_FILE`
- `PROFILER_RESUME`
- `PROFILER_FAIL_FAST`

Environment variables can be set in a `.env` file. See `.env.example` for the list of available variables and their default values.

## Data source inventory

`data_sources.json` must contain an array of objects with:

- `name`: logical source identifier
- `rel_path`: path relative to `--data-directory` (or absolute path)
- `ds_type`: `sqlite`, `duckdb`, `snowflake`, `databricks_sql`

Example:

```json
[
	{"name": "primary", "rel_path": "primary.db", "ds_type": "sqlite"},
  {"name": "warehouse", "rel_path": "warehouse.duckdb", "ds_type": "duckdb"},
  {
    "name": "Bakehouse DataBricks",
    "db": "samples.bakehouse",
    "ds_type": "databricks_sql",
    "cred_id": "databricks_sql_cred"
  }
]
```

## Output artifacts

- Per-source: `<run_id>__<source_slug>.json`
- Run summary: `<run_id>__summary.json`

Artifacts include:

- Effective runtime metadata snapshot
- Source -> table -> column hierarchy
- Row counts and column stats (`min`, `max`, `distinct_count`, `null_count`)
- Column physical type plus harmonized portable type
- Structured source/table errors

### Output schema notes

- Source artifact naming: `<run_id>__<source_slug>.json`
- Summary naming: `<run_id>__summary.json`
- Schema includes:
	- `columns[].harmonized_type`
	- `errors[].engine` when available

Harmonized types use a shared taxonomy:

- `integer`
- `number`
- `text`
- `boolean`
- `datetime`
- `date`
- `time`
- `binary`
- `unknown`

Deterministic ordering is enforced by sorted table names and stable JSON key ordering.

## Checkpoint and resume

- Each finished table is written to `<output-dir>/chunks/<run_id>/<source hash>/<table hash>.json` before the checkpoint marks it complete, so results survive `--fail-fast` or a crash.
- Each source artifact is written as soon as that source finishes. Its chunks are deleted once the artifact is written and the source is marked complete. Chunks of sources with failed tables are kept.
- `--resume` continues the checkpoint's run: it keeps the original `run_id`, profiles only failed or unfinished tables, and replaces the partial artifact and summary with complete ones. Timings in them cover the latest session; `tables[].profiled_at` shows when each table was profiled.
- Use the same `--output-dir` when resuming. A table whose chunk is missing or unreadable is profiled again, as is a completed source whose artifact is missing.
- Current include/exclude filters apply to the merged output.
- Resume fails if `sampling_limit`, `seed`, `stats_depth`, `distinct_count_mode` or `row_count_mode` changed, so one run never mixes settings.
- Starting without `--resume` replaces the checkpoint. Leftover chunks of an abandoned run can be deleted by hand.

## Tests

Run all tests:

```bash
uv run pytest
```

Run with coverage:

```bash
uv run pytest --cov=src --cov-report=term-missing
```


## AI Usage

The following files document the process and workflow:

- `.github/instructions/data-profiler-workflow.instructions.md`: Workflow and quality guardrails
- `docs/requirements/`: Detailed requirements for each phase
- `docs/plans/`: Implementation plans for each phase
- `docs/state.md`: Tracks the current implementation state
- `docs/deferred.md`: Tracks deferred and pending items throughout phased implementation

The following skills were used in the implementation:
- [Python Design Patterns](https://skills.sh/wshobson/agents/python-design-patterns)
- [Python Testing Patterns](https://skills.sh/wshobson/agents/python-testing-patterns)
- [Requirements Analysis](https://skills.sh/jwynia/agent-skills/requirements-analysis)

## Assumptions and constraints

- Supported engines: SQLite, DuckDB, Snowflake, Databricks SQL Warehouse.
- Internal tables are excluded (`sqlite_%`, `duckdb_%`).
- Sampling mode uses deterministic seeded ordering and `LIMIT` strategy.
- In sampled mode, `distinct_count` reflects sampled rows (not full-table exact cardinality).
- Checkpoint identity is engine-qualified (`<engine>:<source_name>`) and requires `schema_version=1`.
- Databricks assumptions: credential has SQL warehouse access, Unity Catalog metadata visibility is available for target catalog/schema, and sampled mode uses seeded `ORDER BY rand(seed)` strategy.
