import argparse
import os
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

from src.config import (
    DistinctCountMode,
    RowCountMode,
    RuntimeConfig,
    StatsDepth,
    default_runtime_config,
)


@dataclass(frozen=True)
class CliOptions:
    data_sources_file: str | None
    data_directory: str | None
    cred_store_file: str | None
    output_dir: str | None
    include_table: tuple[str, ...] | None
    exclude_table: tuple[str, ...] | None
    sampling_limit: int | None
    concurrency: int | None
    stats_depth: StatsDepth | None
    distinct_count_mode: DistinctCountMode | None
    row_count_mode: RowCountMode | None
    seed: int | None
    sqlite_tuned_reads: bool | None
    checkpoint_file: str | None
    resume: bool | None
    fail_fast: bool | None


def _parse_non_negative_int(value: str) -> int:
    parsed = int(value)
    if parsed < 0:
        raise argparse.ArgumentTypeError("must be >= 0")
    return parsed


def _parse_positive_int(value: str) -> int:
    parsed = int(value)
    if parsed < 1:
        raise argparse.ArgumentTypeError("must be >= 1")
    return parsed


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Multi-engine data profiler")
    parser.add_argument("--data-sources-file")
    parser.add_argument("--data-directory")
    parser.add_argument("--cred-store-file")
    parser.add_argument("--output-dir")
    parser.add_argument("--include-table", action="append")
    parser.add_argument("--exclude-table", action="append")
    parser.add_argument("--sampling-limit", type=_parse_non_negative_int)
    parser.add_argument("--concurrency", type=_parse_positive_int)
    parser.add_argument(
        "--stats-depth", choices=[StatsDepth.BASIC.value, StatsDepth.EXTENDED.value]
    )
    parser.add_argument(
        "--distinct-count-mode",
        choices=[DistinctCountMode.EXACT.value, DistinctCountMode.APPROXIMATE.value],
    )
    parser.add_argument(
        "--row-count-mode",
        choices=[RowCountMode.EXACT.value, RowCountMode.ESTIMATED.value],
    )
    parser.add_argument("--seed", type=int)
    parser.add_argument("--sqlite-tuned-reads", action="store_true", default=None)
    parser.add_argument("--checkpoint-file")
    parser.add_argument("--resume", action="store_true", default=None)
    parser.add_argument("--fail-fast", action="store_true", default=None)
    return parser


def parse_cli_options(argv: Sequence[str] | None = None) -> CliOptions:
    args = build_parser().parse_args(argv)
    stats_depth = StatsDepth(args.stats_depth) if args.stats_depth else None
    distinct_count_mode = (
        DistinctCountMode(args.distinct_count_mode)
        if args.distinct_count_mode
        else None
    )
    row_count_mode = RowCountMode(args.row_count_mode) if args.row_count_mode else None
    include_table = (
        tuple(args.include_table) if args.include_table is not None else None
    )
    exclude_table = (
        tuple(args.exclude_table) if args.exclude_table is not None else None
    )
    return CliOptions(
        data_sources_file=args.data_sources_file,
        data_directory=args.data_directory,
        cred_store_file=args.cred_store_file,
        output_dir=args.output_dir,
        include_table=include_table,
        exclude_table=exclude_table,
        sampling_limit=args.sampling_limit,
        concurrency=args.concurrency,
        stats_depth=stats_depth,
        distinct_count_mode=distinct_count_mode,
        row_count_mode=row_count_mode,
        seed=args.seed,
        sqlite_tuned_reads=args.sqlite_tuned_reads,
        checkpoint_file=args.checkpoint_file,
        resume=args.resume,
        fail_fast=args.fail_fast,
    )


def _parse_env_bool(value: str | None) -> bool | None:
    if value is None:
        return None
    normalized = value.strip().lower()
    if normalized in {"1", "true", "yes", "on"}:
        return True
    if normalized in {"0", "false", "no", "off"}:
        return False
    raise ValueError(f"Invalid boolean environment value: {value}")


def _parse_env_int(value: str | None, *, min_value: int | None = None) -> int | None:
    if value is None:
        return None
    parsed = int(value)
    if min_value is not None and parsed < min_value:
        raise ValueError(f"Expected integer >= {min_value}, got {parsed}")
    return parsed


def _parse_dotenv_lines(content: str) -> dict[str, str]:
    values: dict[str, str] = {}
    for raw_line in content.splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        if "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        if not key:
            continue
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in {'"', "'"}:
            value = value[1:-1]
        values[key] = value
    return values


def _load_dotenv_candidates() -> dict[str, str]:
    merged: dict[str, str] = {}
    candidate_paths = [
        Path(__file__).resolve().parent / ".env",
        Path.cwd() / ".env",
    ]
    for path in candidate_paths:
        if not path.exists() or not path.is_file():
            continue
        merged.update(_parse_dotenv_lines(path.read_text(encoding="utf-8")))
    return merged


def load_env_overrides(env: dict[str, str] | None = None) -> dict[str, object]:
    if env is None:
        source: dict[str, str] = _load_dotenv_candidates()
        source.update(dict(os.environ))
    else:
        source = dict(env)

    include_raw = source.get("PROFILER_INCLUDE_TABLE")
    exclude_raw = source.get("PROFILER_EXCLUDE_TABLE")

    overrides: dict[str, object] = {}
    if source.get("PROFILER_DATA_SOURCES_FILE"):
        overrides["data_sources_file"] = source["PROFILER_DATA_SOURCES_FILE"]

    if source.get("PROFILER_DATA_DIRECTORY"):
        overrides["data_directory"] = source["PROFILER_DATA_DIRECTORY"]

    if source.get("PROFILER_CRED_STORE_FILE"):
        overrides["cred_store_file"] = source["PROFILER_CRED_STORE_FILE"]

    if source.get("PROFILER_OUTPUT_DIR"):
        overrides["output_dir"] = source["PROFILER_OUTPUT_DIR"]

    if include_raw:
        overrides["include_table"] = tuple(
            part.strip() for part in include_raw.split(",") if part.strip()
        )
    if exclude_raw:
        overrides["exclude_table"] = tuple(
            part.strip() for part in exclude_raw.split(",") if part.strip()
        )

    sampling_limit = _parse_env_int(source.get("PROFILER_SAMPLING_LIMIT"), min_value=0)
    if sampling_limit is not None:
        overrides["sampling_limit"] = sampling_limit

    concurrency = _parse_env_int(source.get("PROFILER_CONCURRENCY"), min_value=1)
    if concurrency is not None:
        overrides["concurrency"] = concurrency

    stats_depth = source.get("PROFILER_STATS_DEPTH")
    if stats_depth is not None:
        overrides["stats_depth"] = StatsDepth(stats_depth)

    distinct_count_mode = source.get("PROFILER_DISTINCT_COUNT_MODE")
    if distinct_count_mode is not None:
        overrides["distinct_count_mode"] = DistinctCountMode(distinct_count_mode)

    row_count_mode = source.get("PROFILER_ROW_COUNT_MODE")
    if row_count_mode is not None:
        overrides["row_count_mode"] = RowCountMode(row_count_mode)

    seed = _parse_env_int(source.get("PROFILER_SEED"))
    if seed is not None:
        overrides["seed"] = seed

    sqlite_tuned_reads = _parse_env_bool(source.get("PROFILER_SQLITE_TUNED_READS"))
    if sqlite_tuned_reads is not None:
        overrides["sqlite_tuned_reads"] = sqlite_tuned_reads

    if source.get("PROFILER_CHECKPOINT_FILE"):
        overrides["checkpoint_file"] = source["PROFILER_CHECKPOINT_FILE"]

    resume = _parse_env_bool(source.get("PROFILER_RESUME"))
    if resume is not None:
        overrides["resume"] = resume

    fail_fast = _parse_env_bool(source.get("PROFILER_FAIL_FAST"))
    if fail_fast is not None:
        overrides["fail_fast"] = fail_fast

    return overrides


def build_effective_config(
    cli_options: CliOptions, env: dict[str, str] | None = None
) -> RuntimeConfig:
    defaults = default_runtime_config().model_dump()
    effective: dict[str, object] = dict(defaults)
    effective.update(load_env_overrides(env))

    cli_values = {
        "data_sources_file": cli_options.data_sources_file,
        "data_directory": cli_options.data_directory,
        "cred_store_file": cli_options.cred_store_file,
        "output_dir": cli_options.output_dir,
        "include_table": cli_options.include_table,
        "exclude_table": cli_options.exclude_table,
        "sampling_limit": cli_options.sampling_limit,
        "concurrency": cli_options.concurrency,
        "stats_depth": cli_options.stats_depth,
        "distinct_count_mode": cli_options.distinct_count_mode,
        "row_count_mode": cli_options.row_count_mode,
        "seed": cli_options.seed,
        "sqlite_tuned_reads": cli_options.sqlite_tuned_reads,
        "checkpoint_file": cli_options.checkpoint_file,
        "resume": cli_options.resume,
        "fail_fast": cli_options.fail_fast,
    }
    for key, value in cli_values.items():
        if value is not None:
            effective[key] = value

    return RuntimeConfig.model_validate(effective)
