import contextlib
import logging
import sys
from datetime import UTC, datetime
from pathlib import Path
from typing import TextIO

from src.cli import build_effective_config, parse_cli_options
from src.data_sources import load_data_sources
from src.persistence import persist_run_summary, persist_source_artifacts
from src.profiler import profile_sources

logger = logging.getLogger(__name__)


class _Tee:
    def __init__(self, *streams: TextIO) -> None:
        self._streams = streams

    def write(self, data: str) -> int:
        for stream in self._streams:
            stream.write(data)
        return len(data)

    def flush(self) -> None:
        for stream in self._streams:
            stream.flush()


def main():
    cli_options = parse_cli_options()
    config = build_effective_config(cli_options)
    run_id = datetime.now(tz=UTC).strftime("%Y%m%dT%H%M%SZ")
    logs_dir = Path(config.output_dir).resolve().parent / "logs"
    logs_dir.mkdir(parents=True, exist_ok=True)
    log_path = logs_dir / f"{run_id}.log"

    with log_path.open("w", encoding="utf-8") as log_file:
        stdout_tee = _Tee(sys.stdout, log_file)
        stderr_tee = _Tee(sys.stderr, log_file)
        with (
            contextlib.redirect_stdout(stdout_tee),
            contextlib.redirect_stderr(stderr_tee),
        ):
            logging.basicConfig(
                level=logging.INFO,
                format="%(asctime)s | %(levelname)s | %(name)s | %(message)s",
                stream=sys.stdout,
                force=True,
            )
            logger.info("Starting profiler run", extra={"run_id": run_id})
            print(f"Log file: {log_path}")
            sources, source_validation_errors = load_data_sources(
                data_sources_file=config.data_sources_file,
                data_directory=config.data_directory,
                cred_store_file=config.cred_store_file,
            )
            logger.info(
                "Loaded sources",
                extra={
                    "valid_sources": len(sources),
                    "source_validation_errors": len(source_validation_errors),
                },
            )

            if not sources:
                print(
                    "No valid sources found after validation. "
                    "Verify --data-sources-file and --data-directory."
                )

            source_artifacts, run_summary = profile_sources(
                sources=sources,
                source_validation_errors=source_validation_errors,
                config=config,
                run_id=run_id,
            )
            logger.info(
                "Profiling complete",
                extra={
                    "sources_profiled": run_summary.total_sources,
                    "tables_profiled": run_summary.total_tables_profiled,
                    "errors": run_summary.total_errors,
                },
            )

            persist_source_artifacts(config.output_dir, source_artifacts)
            summary_path = persist_run_summary(config.output_dir, run_summary)

            print(f"Run id: {run_id}")
            print(f"Sources profiled: {run_summary.total_sources}")
            print(f"Tables profiled: {run_summary.total_tables_profiled}")
            print(f"Total errors: {run_summary.total_errors}")
            print(f"Summary: {summary_path}")
            print(
                "Effective knobs: "
                f"sampling_limit={config.sampling_limit}, "
                f"concurrency={config.concurrency}, "
                f"stats_depth={config.stats_depth.value}, "
                f"distinct_count_mode={config.distinct_count_mode.value}, "
                f"row_count_mode={config.row_count_mode.value}, "
                f"sqlite_tuned_reads={config.sqlite_tuned_reads}, "
                f"cred_store_file={config.cred_store_file}, "
                f"output_dir={config.output_dir}"
            )


if __name__ == "__main__":
    main()
