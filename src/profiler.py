import logging
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import UTC, datetime
from fnmatch import fnmatch

from src.adapters.base import AdapterError, DatabaseAdapter
from src.adapters.factory import AdapterFactory
from src.checkpoint import CheckpointState, CheckpointStore
from src.config import RuntimeConfig
from src.models.data_source import DataSource
from src.models.profile import (
    ProfileError,
    RunSummaryArtifact,
    RuntimeMetadataSnapshot,
    SourceArtifact,
    SourceRunResult,
    SourceSummary,
)

logger = logging.getLogger(__name__)


def _matches_filters(
    table_name: str, include: tuple[str, ...], exclude: tuple[str, ...]
) -> bool:
    included = True
    if include:
        included = any(fnmatch(table_name, pattern) for pattern in include)
    excluded = any(fnmatch(table_name, pattern) for pattern in exclude)
    return included and not excluded


def _runtime_snapshot(config: RuntimeConfig) -> RuntimeMetadataSnapshot:
    return RuntimeMetadataSnapshot(
        include_table=config.include_table,
        exclude_table=config.exclude_table,
        sampling_limit=config.sampling_limit,
        concurrency=config.concurrency,
        stats_depth=config.stats_depth,
        distinct_count_mode=config.distinct_count_mode,
        row_count_mode=config.row_count_mode,
        seed=config.seed,
        sqlite_tuned_reads=config.sqlite_tuned_reads,
    )


def _profile_single_table(
    adapter: DatabaseAdapter,
    source: DataSource,
    table_name: str,
    config: RuntimeConfig,
):
    return adapter.get_table_profile(
        source=source,
        table_name=table_name,
        sampling_limit=config.sampling_limit,
        seed=config.seed,
        stats_depth=config.stats_depth,
        distinct_count_mode=config.distinct_count_mode,
    )


def profile_sources(
    *,
    sources: list[DataSource],
    source_validation_errors: list[ProfileError],
    config: RuntimeConfig,
    run_id: str,
    adapter: DatabaseAdapter | None = None,
    adapter_factory: AdapterFactory | None = None,
) -> tuple[list[SourceArtifact], RunSummaryArtifact]:
    logger.info("Starting source profiling", extra={"sources": len(sources)})
    checkpoint_store = CheckpointStore(config.checkpoint_file)
    checkpoint = checkpoint_store.load() if config.resume else None
    if checkpoint is None:
        checkpoint = CheckpointState(run_id=run_id)
    adapter_factory = adapter_factory or AdapterFactory(config)

    run_started = datetime.now(tz=UTC)
    source_artifacts: list[SourceArtifact] = []
    run_errors: list[ProfileError] = []

    for source in sorted(sources, key=lambda item: item.name):
        source_key = source.identity_key
        if source_key in checkpoint.completed_sources:
            logger.info(
                "Skipping completed source from checkpoint",
                extra={"source_key": source_key},
            )
            continue

        logger.info(
            "Profiling source",
            extra={"source_name": source.name, "source_type": source.ds_type},
        )

        source_started = datetime.now(tz=UTC)
        artifact = SourceArtifact(
            run_id=run_id,
            source_name=source.name,
            source_type=source.ds_type,
            source_path=source.abs_path,
            started_at=source_started,
            metadata=_runtime_snapshot(config),
        )

        try:
            source_adapter = adapter or adapter_factory.get_adapter(source.ds_type)
            discovered = source_adapter.discover_tables(source)
            logger.info(
                "Discovered tables",
                extra={"source_name": source.name, "table_count": len(discovered)},
            )
        except AdapterError as exc:
            artifact.errors.append(
                ProfileError(
                    scope="source",
                    code=exc.code,
                    message=exc.message,
                    engine=source.ds_type,
                    source_name=source.name,
                )
            )
            artifact.summary = SourceSummary(errors_count=len(artifact.errors))
            source_artifacts.append(artifact)
            if config.fail_fast:
                break
            continue

        tables = [
            table
            for table in discovered
            if _matches_filters(table, config.include_table, config.exclude_table)
        ]
        completed_for_source = checkpoint.completed_tables.get(source_key, set())
        tables = [table for table in tables if table not in completed_for_source]
        logger.info(
            "Tables selected for profiling",
            extra={"source_name": source.name, "selected_tables": len(tables)},
        )

        table_results = []

        with ThreadPoolExecutor(max_workers=config.concurrency) as executor:
            future_map = {
                executor.submit(
                    _profile_single_table, source_adapter, source, table, config
                ): table
                for table in sorted(tables)
            }
            for future in as_completed(future_map):
                table = future_map[future]
                try:
                    table_profile = future.result()
                    table_results.append(table_profile)
                    logger.info(
                        "Profiled table",
                        extra={"source_name": source.name, "table_name": table},
                    )
                    checkpoint_store.mark_table_completed(checkpoint, source_key, table)
                    checkpoint_store.save(checkpoint)
                except AdapterError as exc:
                    artifact.errors.append(
                        ProfileError(
                            scope="table",
                            code=exc.code,
                            message=exc.message,
                            engine=source.ds_type,
                            source_name=source.name,
                            table_name=table,
                        )
                    )
                    if config.fail_fast:
                        raise
                except Exception as exc:
                    artifact.errors.append(
                        ProfileError(
                            scope="table",
                            code="unexpected_table_error",
                            message=str(exc),
                            engine=source.ds_type,
                            source_name=source.name,
                            table_name=table,
                        )
                    )
                    if config.fail_fast:
                        raise

        artifact.tables = sorted(table_results, key=lambda item: item.name)
        artifact.finished_at = datetime.now(tz=UTC)
        artifact.duration_ms = int(
            (artifact.finished_at - artifact.started_at).total_seconds() * 1000
        )
        artifact.summary = SourceSummary(
            tables_discovered=len(discovered),
            tables_profiled=len(artifact.tables),
            columns_profiled=sum(len(table.columns) for table in artifact.tables),
            errors_count=len(artifact.errors),
        )
        source_artifacts.append(artifact)
        logger.info(
            "Completed source profiling",
            extra={
                "source_name": source.name,
                "tables_profiled": artifact.summary.tables_profiled,
                "errors": artifact.summary.errors_count,
            },
        )
        checkpoint_store.mark_source_completed(checkpoint, source_key)
        checkpoint_store.save(checkpoint)

    summary_finished = datetime.now(tz=UTC)
    source_results = [
        SourceRunResult(
            source_name=artifact.source_name,
            success=len(artifact.errors) == 0,
            tables_profiled=artifact.summary.tables_profiled,
            errors_count=artifact.summary.errors_count,
        )
        for artifact in sorted(source_artifacts, key=lambda item: item.source_name)
    ]

    run_summary = RunSummaryArtifact(
        run_id=run_id,
        started_at=run_started,
        finished_at=summary_finished,
        duration_ms=int((summary_finished - run_started).total_seconds() * 1000),
        metadata=_runtime_snapshot(config),
        source_results=source_results,
        source_validation_errors=source_validation_errors,
        run_errors=run_errors,
        total_sources=len(sources),
        successful_sources=sum(1 for result in source_results if result.success),
        failed_sources=sum(1 for result in source_results if not result.success),
        total_tables_profiled=sum(
            artifact.summary.tables_profiled for artifact in source_artifacts
        ),
        total_columns_profiled=sum(
            artifact.summary.columns_profiled for artifact in source_artifacts
        ),
        total_errors=(
            len(source_validation_errors)
            + sum(len(artifact.errors) for artifact in source_artifacts)
            + len(run_errors)
        ),
    )

    logger.info(
        "Finished source profiling",
        extra={
            "total_sources": run_summary.total_sources,
            "total_tables_profiled": run_summary.total_tables_profiled,
            "total_errors": run_summary.total_errors,
        },
    )

    return source_artifacts, run_summary
