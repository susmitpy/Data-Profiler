import pytest

from src.cli import build_effective_config, parse_cli_options
from src.config import DistinctCountMode, RowCountMode, StatsDepth


def test_cli_parsing_repeatable_filters() -> None:
    options = parse_cli_options(["--include-table", "a*", "--include-table", "b*"])
    assert options.include_table == ("a*", "b*")


def test_cli_rejects_invalid_concurrency() -> None:
    with pytest.raises(SystemExit):
        parse_cli_options(["--concurrency", "0"])


def test_merge_precedence_cli_over_env_over_defaults() -> None:
    options = parse_cli_options(
        [
            "--sampling-limit",
            "11",
            "--cred-store-file",
            "./cred-store-cli.json",
            "--stats-depth",
            "extended",
            "--distinct-count-mode",
            "approximate",
            "--row-count-mode",
            "estimated",
            "--sqlite-tuned-reads",
        ]
    )
    config = build_effective_config(
        options,
        env={
            "PROFILER_SAMPLING_LIMIT": "7",
            "PROFILER_CONCURRENCY": "3",
            "PROFILER_CRED_STORE_FILE": "./cred-store-env.json",
            "PROFILER_STATS_DEPTH": "basic",
            "PROFILER_DISTINCT_COUNT_MODE": "exact",
            "PROFILER_ROW_COUNT_MODE": "exact",
            "PROFILER_SQLITE_TUNED_READS": "false",
        },
    )

    assert config.sampling_limit == 11
    assert config.concurrency == 3
    assert config.cred_store_file == "./cred-store-cli.json"
    assert config.stats_depth == StatsDepth.EXTENDED
    assert config.distinct_count_mode == DistinctCountMode.APPROXIMATE
    assert config.row_count_mode == RowCountMode.ESTIMATED
    assert config.sqlite_tuned_reads is True


def test_env_only_precedence() -> None:
    options = parse_cli_options([])
    config = build_effective_config(
        options,
        env={
            "PROFILER_CONCURRENCY": "4",
            "PROFILER_DATA_DIRECTORY": "db",
            "PROFILER_CRED_STORE_FILE": "env_cred_store.json",
        },
    )

    assert config.concurrency == 4
    assert config.data_directory == "db"
    assert config.cred_store_file == "env_cred_store.json"


def test_invalid_stats_depth_from_env() -> None:
    options = parse_cli_options([])
    with pytest.raises(ValueError):
        build_effective_config(options, env={"PROFILER_STATS_DEPTH": "weird"})


def test_invalid_distinct_count_mode_from_env() -> None:
    options = parse_cli_options([])
    with pytest.raises(ValueError):
        build_effective_config(options, env={"PROFILER_DISTINCT_COUNT_MODE": "bad"})


def test_loads_dotenv_when_env_not_passed(tmp_path, monkeypatch) -> None:
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("PROFILER_DATA_DIRECTORY", raising=False)
    monkeypatch.delenv("PROFILER_DATA_SOURCES_FILE", raising=False)

    (tmp_path / ".env").write_text(
        "PROFILER_DATA_DIRECTORY=/tmp/db\n"
        "PROFILER_DATA_SOURCES_FILE=./data_sources.json\n"
        "PROFILER_CRED_STORE_FILE=./cred_store_override.json\n",
        encoding="utf-8",
    )

    options = parse_cli_options([])
    config = build_effective_config(options)

    assert config.data_directory == "/tmp/db"
    assert config.data_sources_file == "./data_sources.json"
    assert config.cred_store_file == "./cred_store_override.json"
